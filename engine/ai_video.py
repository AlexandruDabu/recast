"""PlanItem method "ai-video" (a moving object, e.g. the handheld bag) -> full repaint (engine.repaint), from api.render.

  window   PlanItem.aiVideo.start/end (source s), else the moment; trimmed to where the object is on screen
  track    SAM 3 masks: engine cache, else the backend's analysis/sam3_<prompt>*.json, else fal SAM 3 on the window
  refs     nano-banana-pro in-shot references: the frame where the object is biggest repainted into the item's asset
           (Kling @Element1 frontal) and the most different-looking frame (its back) repainted into the same
           product (element reference); the asset itself is @Image1; aiVideo.refAssetIds go into the element too
  chunks   Kling O3 Pro edit, <=10 s chunks overlapping 12 frames, all with the same reference; cached by
           (source window, reference bytes, prompt) with a COVER lookup: chunks rendered earlier for any window of
           the same source/reference/prompt are reused, only uncovered spans are rendered
  repaint  align, register, colour, residue fill, composite inside the dilated SAM mask over the current video

Cost guard: fal is only called when the item has confirmCost: true. Estimate = $0.14/s x on-screen seconds (Kling
bills every rendered second; chunks only cover the on-screen span). Without confirmation the item is skipped with
"needs cost confirmation (~$X)"; cached chunks are used either way (a fully cached item renders without it).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import cv2
import numpy as np

from .video import iter_yuv, probe, yuv420_to_rgb

KLING_PER_S = 0.14
MAX_CHUNK_S, MIN_CHUNK_S, OVERLAP = 10.0, 3.0, 12
MIN_OVERLAP = 6  # repaint picks the seam inside the overlap (needs a few frames)
REF_PROMPT = (
    "Repaint the {noun} in this photo into the product shown in the second image. Keep EXACTLY the same shape, size, "
    "outline, folds, crinkles, highlights and reflections, the perspective and the position, and keep the hand, "
    "fingers, person and background unchanged. Copy the new product's colours, logo, text and artwork exactly from "
    "the second image; nothing of the old product's colours or print may remain. Photorealistic, same lighting, "
    "camera, sharpness and grain as the photo.")
KLING_PROMPT = (
    "@Video1 shows {what}. Replace this {noun} in every frame with @Element1, the new product whose design is shown "
    "in @Image1. Requested change: {change} The new {noun} has exactly the same size, shape, folds and position as "
    "the original and follows exactly the same motion, rotation, motion blur and position in the hand. Nothing of "
    "the original {noun}'s colours or print may remain in any frame, including fast motion and when it is turned "
    "sideways or shows its back. Keep everything else identical: the hands, fingers and jewellery, the person, the "
    "face and mouth, the background, framing, lighting and timing.")


class NeedsConfirmation(Exception):
    def __init__(self, estimate: float, what: str):
        super().__init__(f"needs cost confirmation (~${estimate:.2f}): {what}")
        self.estimate = estimate


def _sha_bytes(*parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
    return h.hexdigest()[:16]


def _file_sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:16]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40]


def track_prompt(m: dict, av: dict) -> str:
    """Short SAM 3 noun phrase (same rule as the backend's analyzer/track.py, so its cached runs are found)."""
    if av.get("trackPrompt"):
        return av["trackPrompt"]
    t = (m.get("title") or "product").lower()
    for noun in ("bag", "bottle", "can", "box", "phone", "jar", "cup", "pack", "package", "carton", "tube", "bar"):
        if re.search(rf"\b{noun}\b", t):
            words = re.findall(r"[a-z]+", t)
            k = words.index(noun) if noun in words else len(words) - 1
            return " ".join(w for w in words[max(0, k - 1):k + 1] if w not in ("handheld", "deluxe", "the"))
    return re.sub(r"\b(handheld|held|deluxe)\b", "", t).strip() or "product"


# ------------------------------------------------------------------ window + track

def window(it: dict, m: dict, info: dict) -> tuple[int, int]:
    """(F0, N) source frames for the item: aiVideo.start/end, else the moment (clamped to the video)."""
    av = it.get("aiVideo") or {}
    fps, nb = info["fps"], info["nb_frames"]
    a = float(av.get("start", m.get("start", 0.0)))
    b = float(av.get("end", m.get("end", info["duration"])))
    f0, f1 = max(0, int(round(a * fps))), min(nb, int(round(b * fps)))
    return f0, max(0, f1 - f0)


def _rle_nonempty(r) -> bool:
    return bool(r) and bool(str(r).strip())


def find_track(project_dir: Path, info: dict, prompt: str, F0: int, N: int) -> Path | None:
    """A SAM 3 track json indexed by SOURCE frame that covers [F0, F0+N): engine cache first, then the backend's
    analysis/sam3_<prompt>[_seg_...].json (segment runs are re-indexed onto the source timeline)."""
    nb, fps = info["nb_frames"], info["fps"]
    cache = Path(project_dir) / "engine_cache" / "aivideo"
    for p in sorted(cache.glob(f"track_{_slug(prompt)}*.json")):
        d = json.loads(p.read_text())
        a, b = d.get("covers", [0, len(d["rle"])])
        if a <= F0 and F0 + N <= b and len(d["rle"]) == nb:
            return p
    for p in sorted((Path(project_dir) / "analysis").glob(f"sam3_{_slug(prompt)}*.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:  # noqa: BLE001
            continue
        rle = d.get("rle") or []
        mseg = re.search(r"_seg_.*_(\d+\.\d+)_(\d+\.\d+)$", p.stem)
        off = int(round(float(mseg.group(1)) * fps)) if mseg else 0
        if not mseg and len(rle) != nb:
            continue
        if off <= F0 and F0 + N <= off + len(rle):
            full = [""] * nb
            for i, r in enumerate(rle):
                if 0 <= off + i < nb:
                    full[off + i] = r or ""
            cache.mkdir(parents=True, exist_ok=True)
            out = cache / f"track_{_slug(prompt)}_{off}_{off + len(rle)}.json"
            out.write_text(json.dumps({"rle": full, "covers": [off, off + len(rle)], "from": str(p)}))
            return out
    return None


def run_sam3(project_dir: Path, src: Path, info: dict, prompt: str, F0: int, N: int, log) -> Path:
    """fal SAM 3 video on the window only (billed per frame), normalized onto the source timeline."""
    from .ai_edit import cut_segment, load_env
    cache = Path(project_dir) / "engine_cache" / "aivideo"
    cache.mkdir(parents=True, exist_ok=True)
    seg = cut_segment(src, F0, N, cache / f"sam_seg_{F0}_{N}.mp4")
    load_env()
    import fal_client
    log(f"ai-video: SAM 3 '{prompt}' on frames {F0}-{F0 + N}")
    raw = fal_client.subscribe("fal-ai/sam-3/video-rle", arguments={
        "video_url": fal_client.upload_file(str(seg)), "prompt": prompt, "detection_threshold": 0.4}, with_logs=False)
    full = [""] * info["nb_frames"]
    for i, r in enumerate(raw.get("rle") or []):
        if F0 + i < len(full):
            full[F0 + i] = r or ""
    out = cache / f"track_{_slug(prompt)}_{F0}_{F0 + N}.json"
    out.write_text(json.dumps({"rle": full, "covers": [F0, F0 + N], "from": "fal-ai/sam-3/video-rle"}))
    return out


def visible_frames(track: Path | None, m: dict, info: dict, F0: int, N: int) -> list[int]:
    """Frames of the window where the object is on screen: SAM masks, else the moment's track keys."""
    if track is not None:
        rle = json.loads(Path(track).read_text())["rle"]
        return [f for f in range(F0, F0 + N) if f < len(rle) and _rle_nonempty(rle[f])]
    fps = info["fps"]
    keys = {int(round(k["t"] * fps)) for k in (m.get("track") or [])}
    if keys:
        return [f for f in range(F0, F0 + N) if f in keys]
    return list(range(F0, F0 + N))


# ------------------------------------------------------------------ chunks + cache

def plan_chunks(a: int, b: int, fps: float, nb: int) -> list[tuple[int, int]]:
    """(f0, n) chunks covering frames [a, b] (inclusive): <= MAX_CHUNK_S each, >= MIN_CHUNK_S, OVERLAP frames."""
    mx, mn = int(MAX_CHUNK_S * fps), int(np.ceil(MIN_CHUNK_S * fps))
    L = b - a + 1
    if L < mn:
        a = max(0, min(a - (mn - L) // 2, nb - mn))
        L = min(mn, nb - a)
    k = max(1, int(np.ceil((L - OVERLAP) / (mx - OVERLAP))))
    size = int(np.ceil((L + (k - 1) * OVERLAP) / k))
    out, s = [], a
    for _ in range(k):
        n = min(size, a + L - s)
        out.append((s, n))
        s += n - OVERLAP
    return out


class KlingCache:
    """engine_cache/aivideo/kling_index.json: [{src, f0, n, ref, prompt, model, result, seg}]."""

    def __init__(self, project_dir: Path):
        self.dir = Path(project_dir) / "engine_cache" / "aivideo"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "kling_index.json"
        self.rows = json.loads(self.path.read_text()) if self.path.exists() else []

    def add(self, row: dict):
        self.rows = [r for r in self.rows if not all(r[k] == row[k] for k in ("src", "f0", "n", "ref", "prompt", "model"))]
        self.rows.append(row)
        self.path.write_text(json.dumps(self.rows, indent=1))

    def cover(self, src: str, ref: str, prompt: str, model: str, a: int, b: int) -> tuple[list[dict], list[tuple[int, int]]]:
        """Cached chunks chaining over [a, b] (each overlapping the previous by >= MIN_OVERLAP) + uncovered spans."""
        rows = [r for r in self.rows if (r["src"], r["ref"], r["prompt"], r["model"]) == (src, ref, prompt, model)
                and Path(r["result"]).exists() and Path(r["seg"]).exists()]
        end = lambda r: r["f0"] + r["n"]  # noqa: E731  (exclusive)
        got, gaps, need = [], [], a
        while need <= b:
            lo = need if not (got or gaps) else need - MIN_OVERLAP
            c = [r for r in rows if r["f0"] <= lo and end(r) - 1 >= need]
            if c:
                r = max(c, key=end)
                got.append(r)
                need = end(r)
                continue
            later = [r for r in rows if need < r["f0"] <= b]
            if not later:
                gaps.append((need, b))
                break
            r0 = max([r for r in later if r["f0"] == min(x["f0"] for x in later)], key=end)
            gaps.append((need, min(b, r0["f0"] + MIN_OVERLAP + 1)))  # the new chunk runs into r0
            got.append(r0)
            need = end(r0)
        return got, gaps


# ------------------------------------------------------------------ reference

REF_MODEL = "fal-ai/nano-banana-pro/edit"  # $0.15 / image (nano-banana-3's fal price is not published)
REF_PRICE = 0.15
SAM3_PER_FRAME = 0.005 / 16
BACK_PROMPT = (
    "The first photo shows the {noun} from another side (its back or a side view) in the same video. Repaint it into "
    "the SAME new product as in the second image (its front, already repainted in this video), whose artwork is "
    "shown in the third image: same base colour, material and finish. The back is simple: a small logo, a few lines "
    "of small text and a small barcode, in the product's colours. Keep EXACTLY the same shape, size, outline, folds, "
    "crinkles, highlights, perspective and position, and keep the hand, fingers, person and background unchanged. "
    "Nothing of the old product's colours or print may remain. Photorealistic, same lighting, camera, sharpness and "
    "grain as the photo.")


def _aspect(image: Path) -> str:
    """nano-banana-pro 'auto' followed the packshot (3:4) and re-framed the shot: force the frame's own ratio."""
    im = cv2.imread(str(image))
    r = im.shape[1] / im.shape[0] if im is not None else 16 / 9
    opts = {"16:9": 16 / 9, "9:16": 9 / 16, "4:3": 4 / 3, "3:4": 3 / 4, "1:1": 1.0, "21:9": 21 / 9}
    return min(opts, key=lambda k: abs(opts[k] - r))


def _nb_edit(image: Path, refs: list[Path], prompt: str) -> bytes:
    from .ai_edit import load_env
    load_env()
    import fal_client
    import httpx
    urls = [fal_client.upload_file(str(x)) for x in [image, *refs]]
    res = fal_client.subscribe(REF_MODEL, arguments={"prompt": prompt, "image_urls": urls, "num_images": 1,
                                                     "output_format": "png", "resolution": "2K",
                                                     "aspect_ratio": _aspect(image), "seed": 7}, with_logs=False)
    ims = res.get("images") or []
    if not ims:
        raise RuntimeError(f"{REF_MODEL} returned no image")
    r = httpx.get(ims[0]["url"], timeout=180, follow_redirects=True)
    r.raise_for_status()
    return r.content


def packshot(project_dir: Path, desc: str, allow_fal: bool, log, spend: list | None = None) -> Path | None:
    """Studio packshot of the new product from its description (nano-banana-pro text-to-image, cached)."""
    prompt = ("Studio product packshot on a plain light grey background: ONE single product, front view only (no "
              "back view, no second item), upright, the whole product visible, sharp correctly spelled print, "
              f"photorealistic. Product: {desc}")
    out = Path(project_dir) / "engine_cache" / "aivideo" / f"packshot_{_sha_bytes(prompt)}.png"
    if out.exists():
        log(f"ai-video: product packshot (cached) for '{desc[:60]}'")
        return out
    if not allow_fal:
        return None
    from .ai_edit import load_env
    load_env()
    import fal_client
    import httpx
    log(f"ai-video: no product image attached: generating a packshot for '{desc[:60]}' (~$0.15)")
    res = fal_client.subscribe("fal-ai/nano-banana-pro", arguments={
        "prompt": prompt, "num_images": 1, "output_format": "png", "resolution": "2K", "aspect_ratio": "3:4",
        "seed": 7}, with_logs=False)
    r = httpx.get(res["images"][0]["url"], timeout=180, follow_redirects=True)
    r.raise_for_status()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    if spend is not None:
        spend.append(("product packshot", REF_PRICE))
    return out


def _pick_frames(src: Path, info: dict, track: Path | None, vis: list[int]) -> tuple[int, int | None]:
    """Front = the biggest view of the object; back = the visible frame whose colours (hue/sat histogram inside
    the mask) differ most from the front, among frames showing >= half that size (None: it never turns)."""
    if track is None:
        return vis[len(vis) // 2], None
    W, H = info["width"], info["height"]
    rle = json.loads(Path(track).read_text())["rle"]

    def area(f):
        a = np.array(str(rle[f]).split(), np.int64).reshape(-1, 2)
        return int(a[:, 1].sum()) if len(a) else 0
    areas = {f: area(f) for f in vis}
    front = max(vis, key=lambda f: areas[f])
    cands = [f for f in vis[::2] if areas[f] >= 0.5 * areas[front]] + [front]
    from .repaint import Sam
    sam = Sam(track, W, H)
    hists = {}
    want = set(cands)
    for i, pl in enumerate(iter_yuv(src, W, H, min(want), max(want) - min(want) + 1)):
        f = min(want) + i
        if f not in want:
            continue
        rgb = yuv420_to_rgb(*[q.copy() for q in pl])
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        h = cv2.calcHist([hsv], [0, 1], sam(f), [30, 16], [0, 180, 0, 256])
        hists[f] = cv2.normalize(h, h).flatten()
    sim = {f: float(cv2.compareHist(hists[front], hists[f], cv2.HISTCMP_CORREL)) for f in hists if f != front}
    if not sim:
        return front, None
    back = min(sim, key=sim.get)
    return front, (back if sim[back] < 0.8 else None)


def make_references(project_dir: Path, src: Path, info: dict, track: Path | None, vis: list[int], asset: Path,
                    noun: str, allow_fal: bool, log, spend: list | None = None) -> tuple[Path | None, Path | None]:
    """In-shot references (cached): front = the biggest view of the object repainted into the asset; back = the
    most different-looking view repainted into the same product (given the new front). (None, _) = needs fal."""
    W, H = info["width"], info["height"]
    cache = Path(project_dir) / "engine_cache" / "aivideo"
    cache.mkdir(parents=True, exist_ok=True)
    fpick = cache / f"frames_{_sha_bytes(_file_sha(src), Path(track).name if track else '', min(vis), max(vis))}.json"
    if fpick.exists():
        front_f, back_f = json.loads(fpick.read_text())
    else:
        front_f, back_f = _pick_frames(src, info, track, vis)
        fpick.write_text(json.dumps([front_f, back_f]))

    def frame_png(f):
        pth = cache / f"frame_{f}.png"
        if not pth.exists():
            rgb = yuv420_to_rgb(*[q.copy() for q in next(iter_yuv(src, W, H, f, 1))])
            cv2.imwrite(str(pth), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        return pth
    fprompt = REF_PROMPT.format(noun=noun)
    out_f = cache / f"ref_{_sha_bytes(_file_sha(src), front_f, asset.read_bytes(), fprompt, REF_MODEL)}.png"
    if not out_f.exists():
        if not allow_fal:
            return None, None
        log(f"ai-video: front reference: frame {front_f} repainted into {asset.name} ({REF_MODEL}, ~$0.15)")
        out_f.write_bytes(_nb_edit(frame_png(front_f), [asset], fprompt))
        if spend is not None:
            spend.append(("front reference", REF_PRICE))
    else:
        log(f"ai-video: front reference from frame {front_f} (cached)")
    if back_f is None:
        return out_f, None
    bprompt = BACK_PROMPT.format(noun=noun)
    out_b = cache / f"refback_{_sha_bytes(_file_sha(src), back_f, out_f.read_bytes(), asset.read_bytes(), bprompt, REF_MODEL)}.png"
    if not out_b.exists():
        if not allow_fal:
            return None, None
        log(f"ai-video: back reference: frame {back_f} repainted into the same product (~$0.15)")
        out_b.write_bytes(_nb_edit(frame_png(back_f), [out_f, asset], bprompt))
        if spend is not None:
            spend.append(("back reference", REF_PRICE))
    else:
        log(f"ai-video: back reference from frame {back_f} (cached)")
    return out_f, out_b


def ref_key(asset: Path, frontal: Path, extra: list[Path]) -> str:
    return _sha_bytes(asset.read_bytes(), frontal.read_bytes(), *[p.read_bytes() for p in extra])


# ------------------------------------------------------------------ the stage

def _parent(project_dir: Path, src: Path) -> tuple[Path, Path, int]:
    """Projects cut from a longer one (project.json clipOf {project, offset}) work in the PARENT's frame numbers, so
    its SAM tracks, references and Kling chunks are reused. Returns (cache project dir, source, frame offset)."""
    try:
        co = json.loads((Path(project_dir) / "project.json").read_text()).get("clipOf") or {}
    except Exception:  # noqa: BLE001
        co = {}
    pdir = Path(project_dir).parent / str(co.get("project", ""))
    if co.get("project") and (pdir / "source.mp4").exists():
        info = probe(src)
        return pdir, pdir / "source.mp4", int(round(float(co.get("offset", 0)) * info["fps"]))
    return Path(project_dir), Path(src), 0


def _shift_moment(m: dict, dt: float) -> dict:
    return dict(m, track=[dict(k, t=k["t"] + dt) for k in (m.get("track") or [])])


def estimate(project_dir: Path, src: Path, it: dict, m: dict) -> dict:
    """On-screen seconds + $ estimate for an ai-video item (no fal calls)."""
    info = probe(src)
    av = it.get("aiVideo") or {}
    F0, N = window(it, m, info)
    pdir, psrc, off = _parent(project_dir, src)
    pinfo = probe(psrc) if off or pdir != Path(project_dir) else info
    track = find_track(pdir, pinfo, track_prompt(m, av), F0 + off, N)
    vis = visible_frames(track, _shift_moment(m, off / info["fps"]), pinfo, F0 + off, N)
    secs = len(vis) / info["fps"]
    return {"window": [F0, F0 + N], "onscreen_s": round(secs, 2), "estimate_usd": round(KLING_PER_S * secs, 2),
            "track": str(track) if track else None}


def apply(project_dir: Path, src: Path, current: Path, it: dict, m: dict, assets: dict, out: Path, qa_dir: Path, *,
          crf: float | None = None, progress=None, log=print) -> dict:
    """Repaint the item's object over `current` (full length) -> out. Raises NeedsConfirmation when fal would be
    needed and the item lacks confirmCost: true. Returns qa (estimate, cache hits, chunk list, repaint qa)."""
    from .ai_edit import DEFAULT_MODEL, cut_segment, run_video_edit
    from .repaint import repaint_window
    say = (lambda f, s, l: progress(f, s, l)) if progress else (lambda f, s, l: None)
    cinfo = probe(src)
    av = it.get("aiVideo") or {}
    confirmed = bool(it.get("confirmCost"))
    F0, N = window(it, m, cinfo)
    if N <= 0:
        raise RuntimeError("empty ai-video window")
    # from here on: frame numbers of the cache project's source (the parent for a clipOf project)
    child_dir = Path(project_dir)
    project_dir, src, off = _parent(child_dir, src)
    info = probe(src) if project_dir != child_dir else cinfo
    fps, nb = info["fps"], info["nb_frames"]
    F0 += off
    m = _shift_moment(m, off / fps)
    if off:
        log(f"ai-video: {child_dir.name} is a clip of {project_dir.name} (+{off} frames): reusing its tracks/chunks")
    prompt_sam = track_prompt(m, av)
    noun = prompt_sam.split()[-1] if prompt_sam else "product"
    track = find_track(project_dir, info, prompt_sam, F0, N)
    vis = visible_frames(track, m, info, F0, N)
    secs = len(vis) / fps
    est = round(KLING_PER_S * secs, 2)
    qa: dict = {"window": [F0 - off, F0 - off + N], "source_frame_offset": off, "onscreen_s": round(secs, 2),
                "estimate_usd": est, "confirmed": confirmed}
    spend: list = []
    if not vis:
        raise RuntimeError(f"'{prompt_sam}' is not on screen in frames {F0}-{F0 + N}")
    a, b = min(vis), max(vis)
    if track is None:
        if not confirmed:
            raise NeedsConfirmation(round(est + 2 * REF_PRICE + SAM3_PER_FRAME * N, 2),
                                    f"SAM 3 track + 2 references + Kling for {secs:.1f}s on screen")
        track = run_sam3(project_dir, src, info, prompt_sam, F0, N, log)
        spend.append(("SAM 3 track", round(SAM3_PER_FRAME * N, 3)))
        qa["sam3_frames"] = N
        vis = visible_frames(track, m, info, F0, N)
        a, b = min(vis), max(vis)
    # reference: item asset (image) + optional extra reference assets
    aid = (it.get("asset") or {}).get("assetId")
    asset = Path(assets[aid]) if aid and aid in assets else None
    if asset is None or not asset.exists() or asset.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        # no picture of the new product yet (asset kind "generate" not generated): make a packshot from the label
        desc = ((it.get("asset") or {}).get("label") or it.get("change") or "").strip()
        if not desc:
            raise RuntimeError("ai-video item without an image asset or a description of the new product")
        asset = packshot(project_dir, desc, confirmed, log, spend)
        if asset is None:
            raise NeedsConfirmation(round(est + 3 * REF_PRICE, 2), f"product packshot + 2 references (~$"
                                    f"{3 * REF_PRICE:.2f}) + Kling for {secs:.1f}s on screen (~${est:.2f})")
    extra = [Path(assets[x]) for x in (av.get("refAssetIds") or []) if x in assets and Path(assets[x]).exists()]
    frontal, back = make_references(project_dir, src, info, track, vis, asset, noun, confirmed, log, spend)
    extra = ([back] if back is not None else []) + extra
    if frontal is None:
        raise NeedsConfirmation(round(est + 2 * REF_PRICE, 2), f"2 in-shot references (~${2 * REF_PRICE:.2f}) + "
                                f"Kling for {secs:.1f}s on screen (~${est:.2f})")
    prompt = av.get("prompt") or KLING_PROMPT.format(what=(m.get("detail") or m.get("title") or "a person").rstrip("."),
                                                     noun=noun, change=(it.get("change") or "").strip())
    rk, pk, sk = ref_key(asset, frontal, extra), _sha_bytes(prompt), _file_sha(src)
    kc = KlingCache(project_dir)
    got, gaps = kc.cover(sk, rk, pk, DEFAULT_MODEL, a, b)
    new_chunks = [c for (ga, gb) in gaps for c in plan_chunks(max(0, ga - (OVERLAP if ga > a else 0)),
                                                               min(nb - 1, gb + (OVERLAP if gb < b else 0)), fps, nb)]
    pay = round(KLING_PER_S * sum(n for _, n in new_chunks) / fps, 2)
    spend.extend(("Kling chunk %d+%d" % c, round(KLING_PER_S * c[1] / fps, 2)) for c in new_chunks)
    qa.update({"cached_chunks": [[r["f0"], r["n"]] for r in got], "new_chunks": [list(c) for c in new_chunks],
               "to_pay_usd": pay, "cache_hit": "full" if not new_chunks else ("partial" if got else "none")})
    log(f"ai-video {it['id']}: {secs:.1f}s on screen (frames {a}-{b}), estimate ~${est:.2f}; cache "
        f"{qa['cache_hit']} ({len(got)} cached chunk(s)" + (f", {len(new_chunks)} to render ~${pay:.2f}" if new_chunks else "")
        + ")")
    if new_chunks and not confirmed:
        raise NeedsConfirmation(pay, f"{len(new_chunks)} Kling chunk(s), {secs:.1f}s on screen")
    kdir = kc.dir / "kling"
    kdir.mkdir(parents=True, exist_ok=True)
    elements = [{"frontal": frontal, "refs": extra}]
    for j, (f0, n) in enumerate(new_chunks):
        say(0.1 + 0.5 * j / max(1, len(new_chunks)), "ai-video", f"Kling chunk {f0}+{n} ({n / fps:.1f}s)")
        seg = cut_segment(src, f0, n, kdir / f"seg_{f0}_{n}.mp4")
        res = run_video_edit(seg, [asset], prompt, kdir, DEFAULT_MODEL, elements=elements,
                             progress=lambda f, s_, l, j=j: say(0.1 + 0.5 * (j + f) / len(new_chunks), "ai-video",
                                                                f"ai-video: {l}"))
        row = {"src": sk, "f0": f0, "n": n, "ref": rk, "prompt": pk, "model": DEFAULT_MODEL, "result": str(res),
               "seg": str(seg)}
        kc.add(row)
        got.append(row)
    chunks = [{"f0": r["f0"], "n": r["n"], "seg": r["seg"], "result": r["result"]}
              for r in sorted(got, key=lambda r: r["f0"])]
    # repaint only where the object is (plus the chunk coverage), over the full current video
    W0 = max(F0, min(c["f0"] for c in chunks))
    W1 = min(F0 + N, max(c["f0"] + c["n"] for c in chunks))
    say(0.65, "ai-video", f"repaint frames {W0}-{W1} over the current video")
    rq = repaint_window(src, current, track, W0, W1 - W0, chunks, out, qa_dir=qa_dir, base_f0=off, full=True, crf=crf,
                        white_thr=float(av.get("whiteThr", 0.25)),  # new products may be white where the old print was
                        progress=lambda l: log(f"ai-video: {l}"))
    # loose pieces of the old product outside the package (a purple chip in the other hand) -> new colour
    if av.get("loosePieces", True):
        from .loose import fix_loose_pieces
        from .repaint import Sam
        sam_l = Sam(track, info["width"], info["height"])
        kd_l = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (27, 27))
        tmp = out.with_name(out.stem + "_loose.mp4")
        lq = fix_loose_pieces(out, tmp, lambda i: cv2.dilate(sam_l(i + off), kd_l), F0 - off, N, crf=crf,
                              progress=lambda l: log(f"ai-video: {l}"))
        qa["loose_pieces"] = lq
        if lq.get("n"):
            tmp.replace(out)
    qa["spent_usd"] = round(sum(c for _, c in spend), 2)
    # QA gate: no frame inside the item's range may still show the old object (source pixels in the object region)
    stale = sorted(set(rq.get("source_like") or []) | set(rq.get("unpainted") or []))
    qa["qa_gate"] = {"source_like_frames": stale, "mask_filled": rq.get("mask_filled")}
    if stale:
        (qa_dir / "ai_video.json").write_text(json.dumps(qa | {"repaint": {k: v for k, v in rq.items()
                                                                          if k != "residue"}}, indent=1, default=str))
        raise RuntimeError(f"QA gate: {len(stale)} frame(s) still show the old object in its region "
                           f"(clip frames {[f - off for f in stale][:12]}); output not used")
    qa["spend"] = spend
    qa.update({"repaint": {k: v for k, v in rq.items() if k not in ("residue",)}, "prompt": prompt,
               "frontal": str(frontal), "back": str(back) if back else None})
    (qa_dir / "ai_video.json").write_text(json.dumps(qa, indent=1, default=str))
    return qa
