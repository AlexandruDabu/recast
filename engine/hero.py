"""Hero still: the clean reference frame with the products replaced, via a fal image-edit model.

make_hero_still(video, t, region_mask, prompt, refs, out) -> out (full-frame PNG)

Steps (cached on disk by a hash of all inputs, so we never pay twice for the same request):
  1. clean plate of the shot (engine.static_plate.build_plate, person removed) is the base image
  2. crop around the region with context, binary mask, send to the edit model (mask-aware models keep
     everything outside the mask), 2K output, N candidates
  3. per candidate: resize back, ECC-align to the plate on the untouched area, per-channel color
     match, softness match (calibrated on the untouched area, same content), static grain match
  4. keep the model's pixels only where it actually changed something inside the region (soft alpha);
     everywhere else the hero is the original plate, so the seam lies where both agree
  5. score candidates (alignment + preservation outside + amount of change), write the best to `out`
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import cv2
import httpx
import numpy as np

from . import load_env
from .static_plate import (DEFAULT_G_BOXES, boxes_to_mask, build_plate, change_alpha, load_mask, save_mask)
from .video import probe, rgb_to_yuv420, to_u8

DEFAULT_MODEL = "google/nano-banana-3/edit"
MASK_MODELS = {"google/nano-banana-3/edit", "openai/gpt-image-2.6/flare/edit", "openai/gpt-image-2.6/sunburst/edit"}

AURUM_PROMPT = (
    "Product replacement edit of one frame from a studio video. Replace ONLY the six dessert packages standing on "
    "the desk at the bottom-left (the Lidl 'Deluxe' products) with six packages from a fictional premium dessert "
    "brand called 'AURUM'. One-for-one swap: every new package exactly fills the footprint of the package it "
    "replaces (same position, size, height, angle, perspective and stacking). Products: top-left small cup pack -> "
    "AURUM 'DARK CHOCOLATE MOUSSE' cup pack; the wide twin pack next to it -> AURUM 'COCONUT PANNA COTTA' twin "
    "pack; the tall clear macaron tube -> a tall AURUM 'MACARONS' box with a window showing five macarons; the wide "
    "box -> AURUM 'SALTED CARAMEL CHEESECAKE'; the bottom box -> AURUM 'CREME BRULEE'; the clear dome box -> AURUM "
    "'PISTACHIO' cake box. All new packaging is OPAQUE printed cardboard: nothing behind a package shows through it, "
    "no plant leaves or stems in front of or through any package. Text: print only the wordmark AURUM and the short "
    "product name, in large clean correctly spelled letters; no other text, no small print, no text on lids. "
    "Design: deep navy cardboard with thin gold foil borders and gold lettering, a realistic appetizing photo of the "
    "dessert on each pack, one coherent product family. Photorealistic, same camera, same studio lighting, contact "
    "shadows, reflections, white balance and the same slight softness as the rest of the frame. Keep everything "
    "else exactly as it is: the plant wall, the desk, the person and the red box at the right."
)


def _sha(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        if isinstance(p, (bytes, bytearray)):
            h.update(p)
        elif isinstance(p, np.ndarray):
            h.update(np.ascontiguousarray(p).tobytes())
        else:
            h.update(str(p).encode())
    return h.hexdigest()[:16]


def _crop_box(region: np.ndarray, ctx: float = 1.6, min_side: int = 768):
    ys, xs = np.where(region > 0.02)
    H, W = region.shape
    bx0, bx1, by0, by1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    cw = max(min_side, int((bx1 - bx0) * ctx))
    ch = max(min_side, int((by1 - by0) * ctx))
    cw, ch = min(cw, W), min(ch, H)
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    x0 = int(np.clip(cx - cw / 2, 0, W - cw))
    y0 = int(np.clip(cy - ch / 2, 0, H - ch))
    return x0, y0, x0 + cw, y0 + ch


def _fal_edit(model: str, image_path: Path, mask_path: Path | None, refs: list[Path], prompt: str, n: int,
              seed: int | None) -> list[bytes]:
    load_env()
    import fal_client
    urls = [fal_client.upload_file(str(image_path))] + [fal_client.upload_file(str(r)) for r in refs]
    args: dict = {"prompt": prompt, "image_urls": urls, "num_images": n, "output_format": "png"}
    if model.startswith("google/nano-banana") or "gemini" in model or "nano-banana" in model:
        args.update({"resolution": "2K", "aspect_ratio": "auto", "thinking_level": "high"})
    elif model.startswith("openai/gpt-image"):
        args.update({"quality": "high", "image_size": "auto"})
    elif "seedream" in model:
        args.update({"image_size": "auto_2K"})
    elif "flux" in model:
        args.update({"resolution": "2k"})
    if seed is not None:
        args["seed"] = seed
    if mask_path is not None and model in MASK_MODELS:
        args["mask_url"] = fal_client.upload_file(str(mask_path))
    res = fal_client.subscribe(model, arguments=args, with_logs=False)
    out = []
    for im in res.get("images", []):
        r = httpx.get(im["url"], timeout=180)
        r.raise_for_status()
        out.append(r.content)
    return out


# ------------------------------------------------------------------ post-processing

def _align(cand: np.ndarray, base: np.ndarray, keep: np.ndarray):
    """ECC affine alignment of cand to base using pixels where keep>0. Returns (warped, cc, warp)."""
    g1 = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY).astype(np.float32)
    g2 = cv2.cvtColor(cand, cv2.COLOR_RGB2GRAY).astype(np.float32)
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    try:
        cc, warp = cv2.findTransformECC(g1, g2, warp, cv2.MOTION_AFFINE, crit, keep.astype(np.uint8), 5)
    except cv2.error:
        cc = 0.0
        warp = np.eye(2, 3, dtype=np.float32)
    h, w = base.shape[:2]
    out = cv2.warpAffine(cand, warp, (w, h), flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_REFLECT)
    return out, float(cc), warp


def _color_match(cand: np.ndarray, base: np.ndarray, keep: np.ndarray) -> np.ndarray:
    """Per-channel robust linear fit cand->base on the untouched area."""
    out = cand.astype(np.float32).copy()
    sel = keep > 0
    for ch in range(3):
        x = cand[..., ch][sel].astype(np.float32)
        y = base[..., ch][sel].astype(np.float32)
        a, b = np.polyfit(x, y, 1)
        r = y - (a * x + b)
        good = np.abs(r) < 2.5 * (np.median(np.abs(r)) * 1.4826 + 1)
        a, b = np.polyfit(x[good], y[good], 1)
        out[..., ch] = a * out[..., ch] + b
    return np.clip(out, 0, 255)


def _match_softness(cand: np.ndarray, base: np.ndarray, keep: np.ndarray):
    """Pick blur sigma (or mild sharpen) that best maps cand to base on the untouched (same-content) area."""
    sel = keep > 0
    best = (1e9, 0.0)
    b = base.astype(np.float32)
    for s in [-0.6, -0.3, 0.0, 0.3, 0.5, 0.7, 0.9, 1.1, 1.4, 1.8]:
        if s > 0:
            c = cv2.GaussianBlur(cand, (0, 0), s)
        elif s < 0:
            bl = cv2.GaussianBlur(cand, (0, 0), 1.0)
            c = cand + (-s) * 2 * (cand - bl)
        else:
            c = cand
        err = float(np.mean(np.abs(c - b)[sel]))
        if err < best[0]:
            best = (err, s)
    s = best[1]
    if s > 0:
        return cv2.GaussianBlur(cand, (0, 0), s), s, best[0]
    if s < 0:
        bl = cv2.GaussianBlur(cand, (0, 0), 1.0)
        return np.clip(cand + (-s) * 2 * (cand - bl), 0, 255), s, best[0]
    return cand, 0.0, best[0]


def _noise_level(img: np.ndarray) -> float:
    g = cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 1.0)
    grad = cv2.GaussianBlur(np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1)), (0, 0), 2)
    flat = grad < np.percentile(grad, 20)
    return float(np.median(np.abs(hp[flat])) * 1.4826)


def postprocess_candidate(raw_rgb: np.ndarray, base_crop: np.ndarray, region_crop: np.ndarray,
                          occupancy_crop: np.ndarray | None, boxes_crop: np.ndarray | None):
    h, w = base_crop.shape[:2]
    cand = cv2.resize(raw_rgb, (w, h), interpolation=cv2.INTER_AREA)
    keep = (cv2.dilate((region_crop > 0.02).astype(np.uint8), np.ones((15, 15), np.uint8)) == 0)
    if occupancy_crop is not None:
        keep &= occupancy_crop < 0.02  # the host moves there; not a reliable reference
    # robust: ignore pixels that differ a lot anyway (e.g. the host, if the model saw another reference frame)
    gd = np.abs(cv2.cvtColor(cand, cv2.COLOR_RGB2GRAY).astype(np.float32) -
                cv2.cvtColor(base_crop, cv2.COLOR_RGB2GRAY).astype(np.float32))
    keep &= cv2.GaussianBlur(gd, (0, 0), 3) < 25
    keep = keep.astype(np.uint8)
    aligned, cc, warp = _align(cand, base_crop, keep)
    colored = _color_match(aligned, base_crop, keep)
    soft, sigma, err = _match_softness(colored, base_crop.astype(np.float32), keep)
    # static grain: bring the patch's flat-area noise up to the source's (never down)
    n_src, n_c = _noise_level(base_crop), _noise_level(soft)
    if n_src > n_c + 0.15:
        rng = np.random.default_rng(7)
        soft = soft + rng.normal(0, np.sqrt(n_src ** 2 - n_c ** 2), soft.shape[:2])[..., None].astype(np.float32)
    soft = np.clip(soft, 0, 255)
    # where did the model actually change things (inside the allowed region)?
    allowed = region_crop.copy()
    if occupancy_crop is not None:
        host = (occupancy_crop > 0.15).astype(np.float32)
        if boxes_crop is not None:
            host *= (1 - boxes_crop.astype(np.float32))
        allowed *= 1 - cv2.GaussianBlur(host, (0, 0), 3)
    cY, cU, cV = rgb_to_yuv420(soft)
    bY, bU, bV = rgb_to_yuv420(base_crop)
    c = change_alpha(cY, cU, cV, bY, bU, bV, allowed)
    hero = base_crop.astype(np.float32) + c[..., None] * (soft - base_crop.astype(np.float32))
    resid = float(np.mean(np.abs(colored - base_crop.astype(np.float32))[keep > 0]))
    stats = {"ecc": cc, "warp": warp.tolist(), "outside_resid": resid, "soft_sigma": sigma,
             "soft_err": err, "noise_src": n_src, "noise_cand": n_c,
             "changed_frac_of_region": float((c > 0.5).sum() / max(1, (region_crop > 0.5).sum()))}
    return to_u8(hero), c, stats


def score(stats: dict) -> float:
    # well aligned, faithful outside, and actually replaced most of the region
    s = stats["ecc"] * 2 - stats["outside_resid"] / 5
    s += min(stats["changed_frac_of_region"], 0.7)
    return float(s)


# ------------------------------------------------------------------ candidate judge (Claude vision)

JUDGE_MODEL = "claude-opus-5-5"


def _jpeg_b64(img_rgb: np.ndarray, max_w: int = 1100) -> str:
    import base64
    h, w = img_rgb.shape[:2]
    if w > max_w:
        img_rgb = cv2.resize(img_rgb, (max_w, int(h * max_w / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    return base64.standard_b64encode(buf.tobytes()).decode("ascii")


def judge_candidates(base_crop: np.ndarray, cands: list[np.ndarray], change: str) -> dict | None:
    """Ask Claude (vision) which candidate would fool the creator. Returns {"best", "ranking", "notes"} or None."""
    load_env()
    if not os.environ.get("ANTHROPIC_API_KEY") or len(cands) < 2:
        return None
    try:
        import anthropic
    except ImportError:
        return None
    content: list = [{"type": "text", "text": "ORIGINAL frame crop (before the edit):"},
                     {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                  "data": _jpeg_b64(base_crop)}}]
    for i, c in enumerate(cands):
        content += [{"type": "text", "text": f"Candidate {i}:"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg_b64(c)}}]
    content.append({"type": "text", "text": (
        "You are the VFX supervisor on a product-replacement shot. These candidates replace the products in a "
        "frame of a creator's studio video; the creator himself will review the final video and must not notice "
        f"any edit. Requested change: {change}\n"
        "Rank the candidates, best first, by: (1) photorealism: looks like a real photo of real retail packaging "
        "sitting in this exact scene, same lighting direction, softness, shadows, perspective and scale; "
        "(2) no artifacts: garbled, misspelled or nonsense text, melted or warped shapes, duplicated objects, "
        "plant leaves or stems running across a package, halos or seams; (3) every new package sits on the "
        "footprint of the package it replaces; (4) it fulfils the requested change. Be strict about small text."
    )})
    schema = {"type": "object", "additionalProperties": False, "required": ["ranking", "notes"],
              "properties": {"ranking": {"type": "array", "items": {"type": "integer"}},
                             "notes": {"type": "array", "items": {"type": "string"}}}}
    try:
        client = anthropic.Anthropic()
        resp = client.beta.messages.create(
            model=JUDGE_MODEL, max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": content}])
        if resp.stop_reason == "refusal":
            return None
        text = next(b.text for b in resp.content if b.type == "text")
        data = json.loads(text)
        ranking = [int(i) for i in data.get("ranking", []) if 0 <= int(i) < len(cands)]
        if not ranking:
            return None
        return {"best": ranking[0], "ranking": ranking, "notes": data.get("notes", []), "model": resp.model}
    except Exception as e:  # noqa: BLE001 - the judge is optional; numeric score is the fallback
        print(f"[hero] judge unavailable ({type(e).__name__}: {str(e)[:120]})", flush=True)
        return None


# ------------------------------------------------------------------ external images -> hero

def register_to_plate(img_rgb: np.ndarray, plate_rgb: np.ndarray, region: np.ndarray):
    """Locate an image that shows (part of) this shot (e.g. an edited crop) in the plate.
    SIFT + RANSAC similarity on the untouched background. Returns (full-frame warped image, coverage mask, inliers)
    or None when it does not register."""
    g1 = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
    g2 = cv2.cvtColor(plate_rgb, cv2.COLOR_RGB2GRAY)
    sift = cv2.SIFT_create(nfeatures=6000)
    keep2 = ((region < 0.02) * 255).astype(np.uint8)
    k1, d1 = sift.detectAndCompute(g1, None)
    k2, d2 = sift.detectAndCompute(g2, keep2)
    if d1 is None or d2 is None or len(k1) < 20 or len(k2) < 20:
        return None
    matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(d1, d2, k=2)
    good = [m for m, n in (x for x in matches if len(x) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 25:
        return None
    src = np.float32([k1[m.queryIdx].pt for m in good])
    dst = np.float32([k2[m.trainIdx].pt for m in good])
    # full affine: image models often return a slightly different aspect ratio than the crop they were given
    M, inl = cv2.estimateAffine2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0, maxIters=5000)
    if M is None or inl is None or int(inl.sum()) < 20:
        return None
    sx, sy = np.hypot(M[0, 0], M[1, 0]), np.hypot(M[0, 1], M[1, 1])
    shear = abs(np.degrees(np.arctan2(M[1, 0], M[0, 0]) - np.arctan2(-M[0, 1], M[1, 1])))
    if not (0.05 < sx < 20 and 0.05 < sy < 20 and 0.9 < sx / sy < 1.1 and shear < 3):
        return None
    H, W = plate_rgb.shape[:2]
    warped = cv2.warpAffine(img_rgb, M, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    cover = cv2.warpAffine(np.full(img_rgb.shape[:2], 255, np.uint8), M, (W, H), flags=cv2.INTER_NEAREST) > 0
    # inside the frame: drop the resampled crop border; at the frame edge: allow a few replicated pixels
    edge = np.zeros((H, W), bool)
    edge[:8], edge[-8:], edge[:, :8], edge[:, -8:] = True, True, True, True
    core = cv2.erode(cover.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    fill = (cv2.dilate(cover.astype(np.uint8), np.ones((13, 13), np.uint8)) > 0) & edge
    return warped, core | fill, int(inl.sum())


def edit_mask_from_base(hero_full: np.ndarray, base_full: np.ndarray, cover: np.ndarray, region: np.ndarray,
                        thr: float = 14.0, min_area: int = 40) -> np.ndarray:
    """Where did the image model deliberately change its input? (hero vs the exact base crop it was given,
    both registered to the plate). Returns a feathered 0..1 mask. Everything else in the hero is the model
    re-rendering its frozen input (incl. people/objects that move in the real video) and must not be used."""
    sel = cover & (region < 0.02)
    off = np.median(base_full[sel].astype(np.float32) - hero_full[sel].astype(np.float32), 0) if sel.any() else 0
    hm = np.clip(hero_full.astype(np.float32) + off, 0, 255)
    d = np.abs(cv2.GaussianBlur(hm, (0, 0), 1.5) - cv2.GaussianBlur(base_full.astype(np.float32), (0, 0), 1.5)).max(2)
    m = ((d > thr) & cover & (region > 0.02)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros_like(m)
    for k in range(1, n):
        if st[k, cv2.CC_STAT_AREA] >= min_area:
            keep[lab == k] = 1
    keep = cv2.dilate(keep, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    return cv2.GaussianBlur(keep.astype(np.float32), (0, 0), 2.0) * (region > 0.02)


def hero_from_image(image: Path, video: Path, region_mask: Path, out: Path, *, work_dir: Path,
                    boxes=None, progress=None, base_image: Path | None = None) -> Path | None:
    """Turn an externally edited image of this shot (full frame or crop, e.g. a generated asset) into a hero
    still. Returns `out`, or None if the image does not register onto the shot (then it is a product reference)."""
    info = probe(video)
    W, H = info["width"], info["height"]
    region = load_mask(region_mask, W, H)
    pm = build_plate(video, region, Path(work_dir), info, progress or (lambda *a: None))
    plate = cv2.cvtColor(cv2.imread(pm["plate_png"]), cv2.COLOR_BGR2RGB)
    img = cv2.imread(str(image), cv2.IMREAD_COLOR)
    if img is None:
        return None
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    if img.shape[:2] == (H, W):
        warped, cover = img, np.ones((H, W), bool)
    else:
        reg = register_to_plate(img, plate, region)
        if reg is None:
            return None
        warped, cover, n_inl = reg
    x0, y0, x1, y1 = _crop_box(region)
    # the image must cover the solid part of the editable region; the feathered margin may fall back to the plate
    solid = region > 0.5
    if cover[solid].mean() < 0.995:
        return None
    raw_full = np.where(cover[..., None], warped, plate)
    edit_frac = None
    if base_image is not None and Path(base_image).exists():
        b = cv2.imread(str(base_image), cv2.IMREAD_COLOR)
        rb = register_to_plate(cv2.cvtColor(b, cv2.COLOR_BGR2RGB), plate, region) if b is not None else None
        if rb is not None:
            e = edit_mask_from_base(warped, rb[0], cover & rb[1], region)
            raw_full = (e[..., None] * raw_full.astype(np.float32) + (1 - e[..., None]) * plate).astype(np.uint8)
            edit_frac = float((e > 0.5).sum() / max(1, (region > 0.5).sum()))
            if progress:
                progress(0.5, "hero", f"model edit isolated against its base crop: {100 * edit_frac:.1f}% of the region")
    raw = raw_full[y0:y1, x0:x1]
    occ_full = None
    if (Path(work_dir) / "occupancy.npy").exists():
        rx0, ry0, rx1, ry1 = pm["roi"]
        occ_full = np.zeros((H, W), np.float32)
        occ_full[ry0:ry1, rx0:rx1] = np.load(Path(work_dir) / "occupancy.npy")
    from .static_plate import boxes_mask_binary
    boxes_full = boxes_mask_binary(boxes, W, H) if boxes else None
    hero_crop, c, stats = postprocess_candidate(
        raw, plate[y0:y1, x0:x1], region[y0:y1, x0:x1],
        occ_full[y0:y1, x0:x1] if occ_full is not None else None,
        boxes_full[y0:y1, x0:x1] if boxes_full is not None else None)
    full = plate.copy()
    full[y0:y1, x0:x1] = hero_crop
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), cv2.cvtColor(full, cv2.COLOR_RGB2BGR))
    (out.parent / f"{out.stem}.json").write_text(json.dumps({"source_image": str(image), "base_image": str(base_image),
                                                             "edit_frac": edit_frac, **stats}, indent=1))
    return out


# ------------------------------------------------------------------ main entry

def make_hero_still(video: Path, t: float | None, region_mask: Path, prompt: str, refs: list[Path], out: Path, *,
                    model: str = DEFAULT_MODEL, n: int = 3, seed: int | None = None, work_dir: Path | None = None,
                    boxes=None, progress=None, cache_dir: Path | None = None,
                    reuse_raw: list[Path] | None = None, judge: bool = True) -> Path:
    """Generate the hero still (full frame PNG, products replaced) for a locked-off shot. Returns `out`.

    `t` is informational: the base image is the clean plate (person removed) built from the whole shot.
    Candidates + metadata are written next to `out` (<out stem>_candidates/) and cached by input hash.
    """
    video, region_mask, out = Path(video), Path(region_mask), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    W, H = info["width"], info["height"]
    region = load_mask(region_mask, W, H)
    work = Path(work_dir) if work_dir else out.parent / f"{out.stem}_work"
    pm = build_plate(video, region, work, info, progress or (lambda *a: None))
    plate = cv2.cvtColor(cv2.imread(pm["plate_png"]), cv2.COLOR_BGR2RGB)
    occ_full = None
    occ_p = work / "occupancy.npy"
    if occ_p.exists():
        rx0, ry0, rx1, ry1 = pm["roi"]
        occ_full = np.zeros((H, W), np.float32)
        occ_full[ry0:ry1, rx0:rx1] = np.load(occ_p)
    boxes_full = None
    if boxes:
        from .static_plate import boxes_mask_binary
        boxes_full = boxes_mask_binary(boxes, W, H)

    x0, y0, x1, y1 = _crop_box(region)
    base_crop = plate[y0:y1, x0:x1].copy()
    region_crop = region[y0:y1, x0:x1]
    cand_dir = out.parent / f"{out.stem}_candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    base_p = cand_dir / "base_crop.png"
    mask_p = cand_dir / "mask_crop.png"
    cv2.imwrite(str(base_p), cv2.cvtColor(base_crop, cv2.COLOR_RGB2BGR))
    cv2.imwrite(str(mask_p), ((region_crop > 0.5) * 255).astype(np.uint8))

    ref_bytes = [Path(r).read_bytes() for r in refs]
    key = _sha(model, prompt, base_crop, (region_crop > 0.5), *ref_bytes, n, seed)
    cache = Path(cache_dir) if cache_dir else (Path(__file__).resolve().parent.parent / "projects" / "_engine" / "hero_cache")
    cache.mkdir(parents=True, exist_ok=True)
    raws = [Path(r) for r in reuse_raw] if reuse_raw else sorted(cache.glob(f"{key}_*.png"))
    if not raws:
        t0 = time.time()
        if progress:
            progress(0.05, "hero", f"generating {n} hero candidates with {model}")
        datas = _fal_edit(model, base_p, mask_p, [Path(r) for r in refs], prompt, n, seed)
        for i, d in enumerate(datas):
            (cache / f"{key}_{i}.png").write_bytes(d)
        (cache / f"{key}.json").write_text(json.dumps({"model": model, "prompt": prompt, "n": n, "seed": seed,
                                                        "video": str(video), "secs": time.time() - t0}, indent=1))
        raws = sorted(cache.glob(f"{key}_*.png"))
    if not raws:
        raise RuntimeError(f"{model} returned no images")

    results = []
    for i, rp in enumerate(raws):
        raw = cv2.cvtColor(cv2.imread(str(rp)), cv2.COLOR_BGR2RGB)
        hero_crop, c, stats = postprocess_candidate(
            raw, base_crop, region_crop,
            occ_full[y0:y1, x0:x1] if occ_full is not None else None,
            boxes_full[y0:y1, x0:x1] if boxes_full is not None else None)
        full = plate.copy()
        full[y0:y1, x0:x1] = hero_crop
        hp = cand_dir / f"hero_{i}.png"
        cv2.imwrite(str(hp), cv2.cvtColor(full, cv2.COLOR_RGB2BGR))
        cv2.imwrite(str(cand_dir / f"raw_{i}.png"), cv2.cvtColor(cv2.resize(raw, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))
        save_mask(cand_dir / f"change_{i}.png", c)
        side = np.hstack([base_crop, np.full((y1 - y0, 6, 3), 255, np.uint8), hero_crop])
        cv2.imwrite(str(cand_dir / f"compare_{i}.jpg"), cv2.cvtColor(side, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])
        stats["score"] = score(stats)
        stats["path"] = str(hp)
        stats["raw"] = str(rp)
        results.append(stats)
    best = max(range(len(results)), key=lambda k: results[k]["score"])
    verdict = None
    if judge and len(results) > 1:
        crops = [cv2.cvtColor(cv2.imread(r["path"]), cv2.COLOR_BGR2RGB)[y0:y1, x0:x1] for r in results]
        # never let the judge pick a candidate whose geometry failed
        ok = [k for k, r in enumerate(results) if r["ecc"] > 0.9]
        verdict = judge_candidates(base_crop, crops, prompt[:600])
        if verdict and verdict["best"] in ok:
            best = verdict["best"]
            if progress:
                progress(0.95, "hero", f"judge ({verdict.get('model')}) picked candidate {best}: "
                                       + "; ".join(verdict.get("notes", [])[:2])[:200])
    import shutil
    shutil.copyfile(results[best]["path"], out)
    meta = {"model": model, "prompt": prompt, "t": t, "ref_frame": pm["ref_index"], "crop": [x0, y0, x1, y1],
            "best": best, "judge": verdict, "candidates": results, "cache_key": key}
    (cand_dir / "hero.json").write_text(json.dumps(meta, indent=1))
    if progress:
        progress(1.0, "hero", f"hero still -> {out} (candidate {best}, score {results[best]['score']:.2f})")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate a hero still (products replaced) with a fal edit model")
    ap.add_argument("--video", required=True, type=Path)
    ap.add_argument("--mask", type=Path)
    ap.add_argument("--boxes", default=None, help="'G' or JSON list of [x,y,w,h]")
    ap.add_argument("--prompt", default=None, help="edit instruction (default: AURUM demo prompt)")
    ap.add_argument("--refs", nargs="*", default=[], type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--reuse-raw", nargs="*", type=Path, help="post-process these cached raw model outputs instead of calling fal")
    a = ap.parse_args(argv)
    info = probe(a.video)
    boxes = None
    if a.boxes:
        boxes = DEFAULT_G_BOXES if a.boxes == "G" else json.loads(a.boxes)
    mask = a.mask
    if mask is None or not mask.exists():
        if not boxes:
            ap.error("need --mask or --boxes")
        mask = mask or a.out.parent / f"{a.out.stem}_region_mask.png"
        save_mask(mask, boxes_to_mask(boxes, info["width"], info["height"]))
    make_hero_still(a.video, a.t, mask, a.prompt or AURUM_PROMPT, a.refs, a.out, model=a.model, n=a.n, seed=a.seed,
                    work_dir=a.work, boxes=boxes, progress=lambda f, s, l: print(f"[{s}] {l}", flush=True),
                    reuse_raw=a.reuse_raw)


if __name__ == "__main__":
    main()
