"""AI video edit of a moving object (e.g. the handheld chips bag), composited back only inside its SAM mask.

Pipeline (each stage cached on disk under work_dir):
  1. cut the exact frame range [f0, f0+n) from the source (lossless-ish x264 crf 10)
  2. send it to a fal video-edit model that takes reference images (default Kling O3 Pro edit), cached by
     content hash so a re-run never pays twice
  3. decode the result at the source fps/size; per frame: affine-register to the source (ECC on everything
     outside the object), colour-match on a ring around the object, add back missing grain
  4. alpha = feathered, dilated SAM mask; optionally restricted to where the model really changed the object
     (isolate=True: hero-vs-source difference, so the real bag crinkles/hand stay source pixels)
  5. write the full clip: untouched frames pass through as decoded YUV, the segment gets the composite

CLI (dry run without fal: --result points at any video to use as the "model output"):
  .venv/bin/python -m engine.ai_edit --video clips/A_intro_chips.mp4 --sam projects/_tracks/intro_chips_sam3_filled.json \
      --start 27.0 --dur 4.0 --ref projects/_engine/bag/ref_aurum_wordmark.png --prompt "..." --out out.mp4
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .video import YuvWriter, iter_yuv, probe, rgb_to_yuv420, x264_settings, yuv420_to_rgb

DEFAULT_MODEL = "fal-ai/kling-video/o3/pro/video-to-video/edit"


def load_env():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / ".env.local")


def _sha(*parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
    return h.hexdigest()[:16]


def load_sam_masks(path: Path, f0: int, n: int, W: int, H: int) -> list[np.ndarray]:
    """SAM 3 track json: rle[i] = 'start len start len ...' over the row-major flattened frame."""
    d = json.loads(Path(path).read_text())
    out = []
    for i in range(f0, f0 + n):
        m = np.zeros(W * H, np.uint8)
        r = d["rle"][i] if i < len(d["rle"]) else None
        if r:
            a = np.array([int(x) for x in str(r).split()], np.int64).reshape(-1, 2)
            for s, l in a:
                m[s:s + l] = 1
        out.append(m.reshape(H, W))
    return out


def cut_segment(video: Path, f0: int, n: int, out: Path) -> Path:
    if out.exists():
        return out
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", f"select=between(n\\,{f0}\\,{f0 + n - 1}),setpts=PTS-STARTPTS",
                    "-fps_mode", "passthrough", "-an", "-c:v", "libx264", "-crf", "10", "-preset", "slow",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], check=True)
    return out


def _submit_wait(model: str, args: dict, progress, seg: Path, expect_s_per_s: float = 70.0,
                 pending: Path | None = None) -> dict:
    """fal submit + status polling, so the job log shows a heartbeat ("kling: rendering 3m10s (~40%)"); the %
    is time-based (a 10 s Kling O3 edit takes ~10 min, ~70 s per input second)."""
    import time
    import fal_client
    from .video import probe as _probe
    h = None
    if pending is not None and pending.exists():  # a paid request from a run that died: fetch it, don't pay again
        try:
            h = fal_client.sync_client.get_handle(model, json.loads(pending.read_text())["request_id"])
            h.status(with_logs=False)
            if progress:
                progress(0.1, "ai-edit", "resuming the earlier request (already paid)")
        except Exception:  # noqa: BLE001
            h = None
    if h is None:
        h = fal_client.submit(model, arguments=args)
        if pending is not None:
            pending.write_text(json.dumps({"request_id": h.request_id, "model": model}))
    expect = max(60.0, expect_s_per_s * float(_probe(seg)["duration"]))
    t0, last, name = time.time(), -1e9, model.split("/")[1].split("-")[0]
    while True:
        st = h.status(with_logs=False)
        kind = type(st).__name__
        el = time.time() - t0
        if kind == "Completed":
            break
        if progress and el - last >= 20:
            last = el
            if kind == "Queued":
                progress(0.1, "ai-edit", f"{name}: queued (position {getattr(st, 'position', '?')}), {el:.0f}s")
            else:
                pct = min(95, int(100 * el / expect))
                progress(0.1 + 0.8 * pct / 100, "ai-edit", f"{name}: rendering {int(el // 60)}m{int(el % 60):02d}s (~{pct}%)")
        time.sleep(5)
    if progress:
        progress(0.9, "ai-edit", f"{name}: done in {time.time() - t0:.0f}s")
    return h.get()


def run_video_edit(seg: Path, refs: list[Path], prompt: str, out_dir: Path, model: str = DEFAULT_MODEL,
                   progress=None, elements: list[dict] | None = None) -> Path:
    """elements (Kling): [{"frontal": Path, "refs": [Path, ...]}] -> @Element1..; refs -> @Image1.."""
    elements = elements or []
    el_bytes = [Path(e["frontal"]).read_bytes() + b"".join(Path(r).read_bytes() for r in e.get("refs", []))
                for e in elements]
    key = _sha(seg.read_bytes(), *[Path(r).read_bytes() for r in refs], prompt, model, *el_bytes)
    out = out_dir / f"{model.replace('/', '_')}_{key}.mp4"
    if out.exists():
        if progress:
            progress(0.5, "ai-edit", f"cached {model} result")
        return out
    load_env()
    import time
    import fal_client
    import httpx
    _upload = fal_client.upload_file

    class fal_client:  # noqa: N801  (uploads retried: a connect timeout must not fail the stage)
        @staticmethod
        def upload_file(path):
            for k in range(5):
                try:
                    return _upload(path)
                except (httpx.TimeoutException, httpx.NetworkError):
                    if k == 4:
                        raise
                    time.sleep(5 * (k + 1))
        subscribe = staticmethod(__import__("fal_client").subscribe)
    if progress:
        progress(0.1, "ai-edit", f"uploading segment + {len(refs)} reference(s) to {model}")
    args: dict = {"prompt": prompt, "video_url": fal_client.upload_file(str(seg))}
    urls = [fal_client.upload_file(str(r)) for r in refs]
    if "kling-video" in model:
        args.update({"image_urls": urls or None, "keep_audio": False})
        if elements:
            args["elements"] = [{"frontal_image_url": fal_client.upload_file(str(e["frontal"])),
                                 "reference_image_urls": [fal_client.upload_file(str(r)) for r in e.get("refs", [])]}
                                for e in elements]
    elif "wan/v2.7" in model:
        args.update({"reference_image_url": urls[0] if urls else None, "resolution": "1080p", "audio_setting": "origin"})
    else:  # happy-wan / happy-horse style
        args.update({"reference_image_urls": urls, "resolution": "1080p"})
    out_dir.mkdir(parents=True, exist_ok=True)
    res = _submit_wait(model, {k: v for k, v in args.items() if v is not None}, progress, seg,
                       pending=out_dir / f"{out.stem}.pending.json")
    url = (res.get("video") or {}).get("url") or (res.get("videos") or [{}])[0].get("url")
    r = httpx.get(url, timeout=600, follow_redirects=True)
    r.raise_for_status()
    out_dir.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    (out_dir / f"{out.stem}.json").write_text(json.dumps({"model": model, "prompt": prompt, "refs": [str(x) for x in refs],
                                                          "elements": [{"frontal": str(e["frontal"]),
                                                                        "refs": [str(r) for r in e.get("refs", [])]}
                                                                       for e in elements],
                                                          "segment": str(seg)}, indent=1))
    return out


def decode_rgb(path: Path, W: int, H: int) -> list[np.ndarray]:
    """All native frames of the model output (no fps resampling: models relabel 25 fps as 24 and drop frames)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={W}:{H}:flags=lanczos",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         check=True, capture_output=True).stdout
    k = len(raw) // (W * H * 3)
    return [np.frombuffer(raw, np.uint8, W * H * 3, i * W * H * 3).reshape(H, W, 3) for i in range(k)]


def align_frames(gen: list[np.ndarray], src_path: Path, f0: int, n: int, masks: list[np.ndarray]) -> tuple[list, dict]:
    """Map every source frame to the model frame showing the same instant, by matching everything outside the
    object (the model must not change it). Monotonic; source frames the model did not cover get None."""
    from .video import iter_yuv
    info = probe(src_path)
    W, H = info["width"], info["height"]
    sm = lambda rgb: cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (480, 270), interpolation=cv2.INTER_AREA).astype(np.float32)
    S = [sm(yuv420_to_rgb(*[p.copy() for p in planes])) for planes in iter_yuv(src_path, W, H, f0, n)]
    G = [sm(g) for g in gen]
    union = np.max([cv2.resize(m, (480, 270), interpolation=cv2.INTER_NEAREST) for m in masks], 0)
    keep = cv2.dilate(union, np.ones((25, 25), np.uint8)) == 0
    D = np.array([[np.abs(g - s_)[keep].mean() for g in G] for s_ in S])
    typical = float(np.median(D.min(1)))
    # Viterbi over a monotonic path: +1 per source frame is free, repeat/skip a model frame costs `pen`;
    # state "end" (the model stopped early) keeps the source for the remaining frames at a fixed cost.
    m, pen = len(G), 0.5 * typical
    end_cost = typical + pen  # a held model frame must beat a typical match to be used
    INF = 1e18
    cost = np.full((n, m + 1), INF)
    back = np.zeros((n, m + 1), np.int64)
    cost[0, :min(3, m)] = D[0, :min(3, m)]
    for i in range(1, n):
        for jj in range(m):
            cands = [(cost[i - 1, jj - 1] if jj >= 1 else INF, jj - 1), (cost[i - 1, jj] + pen, jj),
                     (cost[i - 1, jj - 2] + pen if jj >= 2 else INF, jj - 2)]
            c, b = min(cands)
            cost[i, jj], back[i, jj] = c + D[i, jj], b
        c, b = min((cost[i - 1, m - 1], m - 1), (cost[i - 1, m], m))
        cost[i, m], back[i, m] = c + end_cost, b
    j = int(np.argmin(cost[n - 1]))
    path = [j]
    for i in range(n - 1, 0, -1):
        j = int(back[i, j])
        path.append(j)
    path = path[::-1]
    out = [None if q == m else int(q) for q in path]
    return out, {"map": out, "typical_cost": round(typical, 2), "uncovered": [i for i, v in enumerate(out) if v is None]}


def _smooth(arr: np.ndarray, r: int) -> np.ndarray:
    out = np.empty_like(arr)
    for i in range(len(arr)):
        out[i] = np.median(arr[max(0, i - r):i + r + 1], 0)
    return out


def _hp_std(img: np.ndarray, m: np.ndarray) -> float:
    g = img.astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 1.0)
    v = hp[m > 0]
    return float(1.4826 * np.median(np.abs(v - np.median(v)))) if v.size > 50 else 0.0


def composite(video: Path, f0: int, n: int, gen: list[np.ndarray], masks: list[np.ndarray], out: Path, *,
              isolate: bool = True, dilate: int = 15, iso_thr: float = 18.0, qa_dir: Path | None = None,
              progress=None) -> dict:
    info = probe(video)
    W, H = info["width"], info["height"]
    src = [yuv420_to_rgb(*[p.copy() for p in planes]) for planes in iter_yuv(video, W, H, f0, n)]
    covered = np.array([g is not None for g in gen], np.float32)
    gen = [g if g is not None else src[i] for i, g in enumerate(gen)]
    # frames the model did not cover keep the source (hard cut: the model only stops early once the object has
    # left the view it was asked to edit; a cross-fade would bring the old object back for several frames)
    ramp = covered
    k_d = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate + 1, 2 * dilate + 1))
    k_r = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate + 41, 2 * dilate + 41))
    # 1) registration: ECC affine on half-res luma, outside the (dilated) object
    warps, ccs = [], []
    for i in range(n):
        m_out = (cv2.dilate(masks[i], k_r) == 0).astype(np.uint8)
        a = cv2.resize(cv2.cvtColor(src[i], cv2.COLOR_RGB2GRAY), (W // 2, H // 2)).astype(np.float32)
        b = cv2.resize(cv2.cvtColor(gen[i], cv2.COLOR_RGB2GRAY), (W // 2, H // 2)).astype(np.float32)
        wm = np.eye(2, 3, dtype=np.float32)
        try:
            cc, wm = cv2.findTransformECC(a, b, wm, cv2.MOTION_AFFINE,
                                          (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-5),
                                          cv2.resize(m_out, (W // 2, H // 2), interpolation=cv2.INTER_NEAREST), 5)
        except cv2.error:
            cc = 0.0
        wm[:, 2] *= 2
        warps.append(wm.ravel())
        ccs.append(cc)
    warps = _smooth(np.array(warps), 3)
    al = [cv2.warpAffine(g, w.reshape(2, 3), (W, H), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_REPLICATE) for g, w in zip(gen, warps)]
    # 2) colour: per-channel median offset on a ring around the object, smoothed in time
    offs = []
    for i in range(n):
        ring = (cv2.dilate(masks[i], k_r) > 0) & (cv2.dilate(masks[i], k_d) == 0)
        offs.append(np.median(src[i][ring].astype(np.float32) - al[i][ring].astype(np.float32), 0) if ring.any()
                    else np.zeros(3, np.float32))
    offs = _smooth(np.array(offs), 5)
    # 3) alpha
    alphas, iso_fracs = [], []
    for i in range(n):
        md = cv2.dilate(masks[i], k_d)
        a = cv2.GaussianBlur(md.astype(np.float32), (0, 0), 3.0)
        if isolate:
            g = np.clip(al[i].astype(np.float32) + offs[i], 0, 255)
            d = np.abs(cv2.GaussianBlur(g, (0, 0), 1.5) - cv2.GaussianBlur(src[i].astype(np.float32), (0, 0), 1.5)).max(2)
            e = ((d > iso_thr) & (md > 0)).astype(np.uint8)
            e = cv2.morphologyEx(e, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
            cn, lab, st, _ = cv2.connectedComponentsWithStats(e, connectivity=8)
            keep = np.isin(lab, [j for j in range(1, cn) if st[j, cv2.CC_STAT_AREA] >= 80]).astype(np.uint8)
            keep = cv2.dilate(keep, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
            iso_fracs.append(float(keep.sum() / max(1, masks[i].sum())))
            a = a * cv2.GaussianBlur(keep.astype(np.float32), (0, 0), 3.0)
        alphas.append(a)
    if isolate:  # temporal max over ±1 frame so the patch outline does not boil
        alphas = [np.max(alphas[max(0, i - 1):i + 2], 0) for i in range(n)]
    # 4) grain: add back what the model's (usually cleaner) render lacks
    gs = [_hp_std(cv2.cvtColor(s, cv2.COLOR_RGB2GRAY), masks[i]) for i, s in enumerate(src[::10])]
    gg = [_hp_std(cv2.cvtColor(g, cv2.COLOR_RGB2GRAY), masks[i * 10]) for i, g in enumerate(al[::10])]
    add = float(np.sqrt(max(0.0, np.median(gs) ** 2 - np.median(gg) ** 2)))
    rng = np.random.default_rng(0)
    comp = []
    for i in range(n):
        g = np.clip(al[i].astype(np.float32) + offs[i], 0, 255)
        if add > 0.3:
            g = g + cv2.GaussianBlur(rng.normal(0, add * 1.15, (H, W)).astype(np.float32), (0, 0), 0.6)[..., None]
        comp.append(src[i].astype(np.float32) + ramp[i] * alphas[i][..., None] * (g - src[i].astype(np.float32)))
    # 5) write the full clip
    w = YuvWriter(out, info, audio_from=video, x264=x264_settings(video))
    for j, planes in enumerate(iter_yuv(video, W, H)):
        if f0 <= j < f0 + n:
            w.write(*rgb_to_yuv420(np.clip(comp[j - f0] + 0.5, 0, 255).astype(np.uint8)))
        else:
            w.write(*planes)
    w.close()
    qa = {"frames": [f0, f0 + n], "ecc_median": float(np.median(ccs)), "ecc_min": float(np.min(ccs)),
          "shift_px_max": float(np.abs(warps[:, [2, 5]]).max()), "color_offset_median": np.median(offs, 0).tolist(),
          "grain_src": float(np.median(gs)), "grain_gen": float(np.median(gg)), "grain_added": add,
          "isolate": isolate, "isolated_frac_of_mask": float(np.median(iso_fracs)) if iso_fracs else None}
    if qa_dir:
        qa_dir = Path(qa_dir)
        qa_dir.mkdir(parents=True, exist_ok=True)
        (qa_dir / "qa.json").write_text(json.dumps(qa, indent=1))
        rows = []
        for i in (0, n // 2, n - 1):
            ys, xs = np.where(cv2.dilate(masks[i], k_r) > 0)
            if not len(xs):
                continue
            x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
            tiles = [src[i][y0:y1, x0:x1], np.clip(al[i][y0:y1, x0:x1].astype(np.float32) + offs[i], 0, 255).astype(np.uint8),
                     np.clip(comp[i][y0:y1, x0:x1], 0, 255).astype(np.uint8),
                     cv2.cvtColor((alphas[i][y0:y1, x0:x1] * 255).astype(np.uint8), cv2.COLOR_GRAY2RGB)]
            s = 420 / tiles[0].shape[0]
            rows.append(np.concatenate([cv2.resize(t, None, fx=s, fy=s) for t in tiles], 1))
        wmax = max(r.shape[1] for r in rows)
        rows = [cv2.copyMakeBorder(r, 0, 4, 0, wmax - r.shape[1], cv2.BORDER_CONSTANT) for r in rows]
        cv2.imwrite(str(qa_dir / "src_gen_comp_alpha.jpg"), cv2.cvtColor(np.concatenate(rows, 0), cv2.COLOR_RGB2BGR))
    return qa


def edit_segment(video: Path, sam: Path, start: float, dur: float, refs: list[Path], prompt: str, out: Path, *,
                 work_dir: Path, model: str = DEFAULT_MODEL, result: Path | None = None, isolate: bool = True,
                 progress=None) -> dict:
    info = probe(video)
    W, H, fps = info["width"], info["height"], info["fps"]
    f0, n = int(round(start * fps)), int(round(dur * fps))
    work_dir.mkdir(parents=True, exist_ok=True)
    seg = cut_segment(video, f0, n, work_dir / f"seg_{f0}_{n}.mp4")
    if result is None:
        result = run_video_edit(seg, refs, prompt, work_dir, model, progress)
    native = decode_rgb(result, W, H)
    masks = load_sam_masks(sam, f0, n, W, H)
    mp, tinfo = align_frames(native, video, f0, n, masks)
    gen = [native[j] if j is not None else None for j in mp]
    qa = composite(video, f0, n, gen, masks, out, isolate=isolate, qa_dir=out.parent / f"{out.stem}_qa", progress=progress)
    qa["result"] = str(result)
    qa["timing"] = {"native_frames": len(native), **tinfo}
    return qa


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--sam", type=Path, required=True)
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--dur", type=float, default=4.0)
    ap.add_argument("--ref", type=Path, action="append", default=[])
    ap.add_argument("--prompt", default="")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--result", type=Path, default=None, help="use this video as the model output (dry run)")
    ap.add_argument("--no-isolate", action="store_true")
    a = ap.parse_args(argv)
    qa = edit_segment(a.video, a.sam, a.start, a.dur, a.ref, a.prompt, a.out, work_dir=a.work or a.out.parent / "work",
                      model=a.model, result=a.result, isolate=not a.no_isolate,
                      progress=lambda f, s, m: print(f"[{s} {100 * f:.0f}%] {m}", flush=True))
    print(json.dumps(qa, indent=1))


if __name__ == "__main__":
    main()
