"""Full repaint of a moving object (the handheld chips bag) over a window, from chunked video-edit results.

  chunks  each chunk is a Kling O3 edit of an exact frame range of the SOURCE (<=15 s, overlapping); all chunks
          use the same reference images/element so the design is identical
  align   per chunk, Viterbi map source frame -> model frame on everything outside the object (Kling relabels
          25 fps as 24 and drops frames)
  seam    inside each overlap, switch chunks on the most motion-blurred frame (a design difference is invisible)
  correct per frame, on a crop around the object: ECC affine registration outside the object, colour offset on a
          ring, grain matched; the corrected model crop is kept in memory (8 GB machine: crops only)
  residue per frame, old-object colours left inside the mask (purple / white print) -> such frames are filled by
          warping the nearest good frame's object into the current mask (moments affine) + motion blur
  write   composite inside the feathered, dilated SAM mask over the BASE video (e.g. desk-swapped), window only

CLI: see projects/_engine/intro_hero/run_repaint.py
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .video import YuvWriter, iter_yuv, probe, rgb_to_yuv420, x264_settings, yuv420_to_rgb

LR = (480, 270)


class Sam:
    """SAM 3 track json (rle 'start len ...' over the row-major frame), decoded on demand with a small cache."""

    def __init__(self, path: Path, W: int, H: int):
        self.d = json.loads(Path(path).read_text())
        self.W, self.H = W, H
        self._c: dict = {}
        self.extra: dict = {}  # frame -> mask filled in where SAM lost the object (fill_mask_gaps)

    def __call__(self, i: int) -> np.ndarray:
        if i in self.extra:
            return self.extra[i]
        if i in self._c:
            return self._c[i]
        m = np.zeros(self.W * self.H, np.uint8)
        r = self.d["rle"][i] if 0 <= i < len(self.d["rle"]) else None
        if r:
            a = np.array(str(r).split(), np.int64).reshape(-1, 2)
            for s, ln in a:
                m[s:s + ln] = 1
        m = m.reshape(self.H, self.W)
        if len(self._c) > 48:
            self._c.pop(next(iter(self._c)))
        self._c[i] = m
        return m


def iter_frames(path: Path, W: int, H: int, size: tuple[int, int] | None = None, gray: bool = False):
    """Native frames of a video (no fps resampling), scaled to `size` (default W x H)."""
    w, h = size or (W, H)
    pf, ch = ("gray", 1) if gray else ("rgb24", 3)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h}:flags=lanczos",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", pf, "-"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)
    sz = w * h * ch
    while True:
        b = p.stdout.read(sz)
        if len(b) < sz:
            break
        yield np.frombuffer(b, np.uint8).reshape((h, w) if gray else (h, w, 3))
    p.stdout.close()
    p.wait()


def _viterbi(D: np.ndarray) -> list:
    """Monotonic source->model frame path: +1 per source frame free, repeat/skip costs pen; 'end' state = the model
    stopped early (source kept)."""
    n, m = D.shape
    fin = np.isfinite(D)
    typical = float(np.median(np.where(fin, D, np.inf).min(1)))
    pen, end_cost = 0.5 * typical, 1.5 * typical
    INF = 1e18
    Dc = np.where(fin, D, INF)
    cost = np.full((n, m + 1), INF)
    back = np.zeros((n, m + 1), np.int64)
    cost[0, :min(3, m)] = Dc[0, :min(3, m)]
    for i in range(1, n):
        prev = cost[i - 1]
        c1 = np.r_[INF, prev[:m - 1]]                 # jj-1 -> jj (advance)
        c0 = prev[:m] + pen                           # repeat
        c2 = np.r_[INF, INF, prev[:m - 2]] + pen      # skip one
        st = np.stack([c1, c0, c2])
        k = np.argmin(st, 0)
        cost[i, :m] = st[k, np.arange(m)] + Dc[i]
        back[i, :m] = np.arange(m) - np.array([1, 0, 2])[k]
        c, b = min((prev[m - 1], m - 1), (prev[m], m))
        cost[i, m], back[i, m] = c + end_cost, b
    j = int(np.argmin(cost[n - 1]))
    path = [j]
    for i in range(n - 1, 0, -1):
        j = int(back[i, j])
        path.append(j)
    path = path[::-1]
    return [None if q >= m else int(q) for q in path], typical


def align_chunk(result: Path, seg: Path, masks_lr: list[np.ndarray], W: int, H: int, band: int = 24) -> tuple[list, dict]:
    S = [f.astype(np.float32) for f in iter_frames(seg, W, H, LR, gray=True)]
    G = [f.astype(np.float32) for f in iter_frames(result, W, H, LR, gray=True)]
    n, m = len(S), len(G)
    keep = cv2.dilate(np.max(masks_lr, 0), np.ones((25, 25), np.uint8)) == 0
    D = np.full((n, m), np.inf)
    for i in range(n):
        jc = i * m / n
        for j in range(max(0, int(jc) - band), min(m, int(jc) + band + 1)):
            D[i, j] = float(np.abs(G[j] - S[i])[keep].mean())
    mp, typical = _viterbi(D)
    cost = [float(D[i, j]) if j is not None else None for i, j in enumerate(mp)]
    return mp, {"model_frames": m, "source_frames": n, "typical_cost": round(typical, 2),
                "uncovered": [i for i, v in enumerate(mp) if v is None], "cost": cost}


def _roi(mask: np.ndarray, margin: int):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    H, W = mask.shape
    return (max(0, int(xs.min()) - margin), max(0, int(ys.min()) - margin),
            min(W, int(xs.max()) + 1 + margin), min(H, int(ys.max()) + 1 + margin))


def residue(rgb: np.ndarray, mask: np.ndarray) -> dict:
    """Old-bag colours inside the (eroded) object mask: purple ink, white print (fractions of the mask)."""
    m = cv2.erode(mask, np.ones((7, 7), np.uint8)) > 0
    if m.sum() < 200:
        return {"purple": 0.0, "white": 0.0, "area": int(m.sum())}
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0][m], hsv[..., 1][m], hsv[..., 2][m]
    purple = (h >= 118) & (h <= 165) & (s > 60) & (v > 40)
    white = (s < 45) & (v > 185)
    return {"purple": round(float(purple.mean()), 4), "white": round(float(white.mean()), 4), "area": int(m.sum())}


def white_overlap(src: np.ndarray, gen: np.ndarray, mask: np.ndarray) -> float:
    """Old white print surviving: white in BOTH source and model at the same pixels (the new bag's silver crimp and
    foil highlights are white too, but not where the old logo/info panel was)."""
    m = cv2.erode(mask, np.ones((7, 7), np.uint8)) > 0
    if m.sum() < 200:
        return 0.0
    def wh(rgb):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        return (hsv[..., 1] < 45) & (hsv[..., 2] > 185)
    both = cv2.erode((wh(src) & wh(gen)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    return round(float(both[m].mean()), 4)


def _sharp(gray: np.ndarray, mask: np.ndarray) -> float:
    lap = cv2.Laplacian(gray.astype(np.float32), cv2.CV_32F)
    m = mask > 0
    return float(lap[m].var()) if m.sum() > 100 else 0.0


def mask_affine(mg: np.ndarray, mi: np.ndarray) -> np.ndarray | None:
    """Affine taking object mask g onto mask i (centroid, principal axes, per-axis spread), full-frame coords."""
    def mom(m):
        ys, xs = np.nonzero(m)
        if len(xs) < 200:
            return None
        c = np.array([xs.mean(), ys.mean()])
        ev, evec = np.linalg.eigh(np.cov(np.stack([xs - c[0], ys - c[1]])))
        return c, np.sqrt(np.maximum(ev[::-1], 1e-6)), evec[:, ::-1].copy()
    a, b = mom(mg), mom(mi)
    if a is None or b is None:
        return None
    (cg, sg, Eg), (ci, si, Ei) = a, b
    for k in range(2):
        if np.dot(Ei[:, k], Eg[:, k]) < 0:
            Ei[:, k] *= -1
    A = Ei @ np.diag(si / sg) @ Eg.T
    return np.hstack([A, (ci - A @ cg)[:, None]]).astype(np.float32)


def _motion_kernel(v: np.ndarray, shutter: float = 0.5) -> np.ndarray | None:
    L = float(np.hypot(*v)) * shutter
    if L < 1.5:
        return None
    n = int(np.ceil(L)) | 1
    k = np.zeros((n, n), np.float32)
    c = n // 2
    d = v / (np.hypot(*v) + 1e-9)
    for t in np.linspace(-L / 2, L / 2, 4 * n):
        k[int(round(c + t * d[1])), int(round(c + t * d[0]))] += 1
    return k / k.sum()


def fill_mask_gaps(source: Path, sam: Sam, F0: int, N: int, max_gap: int = 8, progress=print) -> list[int]:
    """SAM drops the object on fast blurred swings (selly-intro 600-601): those frames passed the SOURCE through
    = an old-bag flash. Interior gaps (<= max_gap frames, masks on both sides) get a mask warped from both
    neighbours with dense optical flow on the source (DIS, half res), union + close."""
    W, H = sam.W, sam.H
    has = [f for f in range(F0, F0 + N) if sam(f).any()]
    if not has:
        return []
    gaps = [f for f in range(has[0], has[-1] + 1) if not sam(f).any()]
    if not gaps:
        return []
    runs, cur = [], [gaps[0]]
    for f in gaps[1:]:
        if f == cur[-1] + 1:
            cur.append(f)
        else:
            runs.append(cur)
            cur = [f]
    runs.append(cur)
    runs = [r for r in runs if len(r) <= max_gap]
    need = sorted({f for r in runs for f in (r[0] - 1, *r, r[-1] + 1)})
    gray = {}
    lo, hi = need[0], need[-1]
    for i, pl in enumerate(iter_yuv(source, W, H, lo, hi - lo + 1)):
        if lo + i in need:
            gray[lo + i] = cv2.resize(pl[0], (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    gx, gy = np.meshgrid(np.arange(W // 2, dtype=np.float32), np.arange(H // 2, dtype=np.float32))
    filled = []
    for r in runs:
        a, b = r[0] - 1, r[-1] + 1
        ma = cv2.resize(sam(a), (W // 2, H // 2), interpolation=cv2.INTER_NEAREST)
        mb = cv2.resize(sam(b), (W // 2, H // 2), interpolation=cv2.INTER_NEAREST)
        for f in r:
            acc = np.zeros((H // 2, W // 2), np.uint8)
            for g, mg in ((a, ma), (b, mb)):
                fl = dis.calc(gray[f], gray[g], None)  # for each pixel of f: where it is in g
                acc |= cv2.remap(mg, gx + fl[..., 0], gy + fl[..., 1], cv2.INTER_NEAREST)
            acc = cv2.morphologyEx(acc, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
            sam.extra[f] = cv2.resize(acc, (W, H), interpolation=cv2.INTER_NEAREST)
            filled.append(f)
    progress(f"object mask lost by SAM in {len(filled)} frame(s) {filled}: filled by optical flow from neighbours")
    return filled


def repaint_window(source: Path, base: Path, sam_path: Path, F0: int, N: int, chunks: list[dict], out: Path, *,
                   qa_dir: Path, audio: Path | None = None, base_f0: int = 0, dilate: int = 13, margin: int = 110,
                   purple_thr: float = 0.01, white_thr: float = 0.05, force_fill: list[int] | None = None,
                   crf: float | None = 12, full: bool = False, progress=print) -> dict:
    """chunks: [{"f0", "n", "result", "seg"}] (source frame ranges, model result, the exact segment sent).
    base_f0: source frame number of the base video's frame 0 (a window clip of the same shot).
    full: write the whole base video (frames outside the window pass through as decoded YUV, base audio)."""
    info = probe(source)
    W, H, fps = info["width"], info["height"], info["fps"]
    sam = Sam(sam_path, W, H)
    qa_dir.mkdir(parents=True, exist_ok=True)
    mask_filled = fill_mask_gaps(source, sam, F0, N, progress=progress)
    # ---- 1. align every chunk
    for c in chunks:
        mlr = [cv2.resize(sam(c["f0"] + i), LR, interpolation=cv2.INTER_NEAREST) for i in range(c["n"])]
        c["map"], c["timing"] = align_chunk(Path(c["result"]), Path(c["seg"]), mlr, W, H)
        progress(f"aligned chunk {c['f0']}+{c['n']}: {c['timing']['model_frames']} model frames, typical cost "
                 f"{c['timing']['typical_cost']}, uncovered {len(c['timing']['uncovered'])}")
    chunks = sorted(chunks, key=lambda c: c["f0"])
    # ---- 2. owner chunk per window frame; seams on the most blurred overlap frame
    owner = {}
    sharp = {}
    for k, c in enumerate(chunks):
        lo = c["f0"]
        if k > 0:
            p = chunks[k - 1]
            ov = range(max(c["f0"] + 2, F0), min(p["f0"] + p["n"] - 2, F0 + N))
            for i, planes in enumerate(iter_yuv(source, W, H, ov.start, len(ov))):
                sharp[ov.start + i] = _sharp(planes[0], sam(ov.start + i))
            cand = [f for f in ov if p["map"][f - p["f0"]] is not None and c["map"][f - c["f0"]] is not None]
            lo = min(cand, key=lambda f: sharp[f]) if cand else c["f0"]
        for f in range(max(lo, F0), min(c["f0"] + c["n"], F0 + N)):
            owner[f] = k
    seams = sorted({f for f in owner if f - 1 in owner and owner[f] != owner[f - 1]})
    progress(f"seams at {seams} (overlap sharpness {[round(sharp[s], 1) for s in seams]})")
    # ---- 3. model crops (streamed, crops only)
    rois = {f: _roi(cv2.dilate(sam(f), np.ones((3, 3), np.uint8)), margin) for f in range(F0, F0 + N)}
    need: dict = {}
    for f in range(F0, F0 + N):
        k = owner.get(f)
        if k is None or rois[f] is None:
            continue
        j = chunks[k]["map"][f - chunks[k]["f0"]]
        if j is not None:
            need.setdefault((k, j), []).append(f)
    kcrop: dict = {}
    for k, c in enumerate(chunks):
        js = {j for (kk, j) in need if kk == k}
        if not js:
            continue
        for j, rgb in enumerate(iter_frames(Path(c["result"]), W, H)):
            if j in js:
                for f in need[(k, j)]:
                    x0, y0, x1, y1 = rois[f]
                    kcrop[f] = rgb[y0:y1, x0:x1].copy()
            if j > max(js):
                break
    progress(f"model crops for {len(kcrop)}/{N} frames")
    # ---- 4. correct (registration, colour) + residue, streaming the source
    kd = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate + 1, 2 * dilate + 1))
    kr = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate + 41, 2 * dilate + 41))
    warps, offs, res_src, res_gen, cc_l, cents = {}, {}, {}, {}, {}, {}
    for i, planes in enumerate(iter_yuv(source, W, H, F0, N)):
        f = F0 + i
        m = sam(f)
        ys, xs = np.nonzero(m)
        cents[f] = np.array([xs.mean(), ys.mean()]) if len(xs) else None
        if f not in kcrop:
            continue
        x0, y0, x1, y1 = rois[f]
        src = yuv420_to_rgb(*[p.copy() for p in planes])[y0:y1, x0:x1]
        mc = m[y0:y1, x0:x1]
        g = kcrop[f]
        out_m = (cv2.dilate(mc, kr) == 0).astype(np.uint8)
        wm = np.eye(2, 3, dtype=np.float32)
        cc = 0.0
        if out_m.sum() > 2000:
            try:
                cc, wm = cv2.findTransformECC(cv2.cvtColor(src, cv2.COLOR_RGB2GRAY).astype(np.float32),
                                              cv2.cvtColor(g, cv2.COLOR_RGB2GRAY).astype(np.float32), wm,
                                              cv2.MOTION_AFFINE, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5),
                                              out_m, 5)
            except cv2.error:
                cc, wm = 0.0, np.eye(2, 3, dtype=np.float32)
        warps[f], cc_l[f] = wm, cc
        al = cv2.warpAffine(g, wm, (x1 - x0, y1 - y0), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_REPLICATE)
        ring = (cv2.dilate(mc, kr) > 0) & (cv2.dilate(mc, kd) == 0)
        offs[f] = (np.median(src[ring].astype(np.float32) - al[ring].astype(np.float32), 0) if ring.sum() > 200
                   else np.zeros(3, np.float32))
        kcrop[f] = al
        res_src[f], res_gen[f] = residue(src, mc), residue(al, mc)
        res_gen[f]["diff_vs_src"] = float(np.abs(al.astype(np.float32) - src.astype(np.float32))[mc > 0].mean()) \
            if (mc > 0).sum() > 500 else 99.0
        res_gen[f]["white_on_old_print"] = white_overlap(src, al, mc)
    # smooth colour offsets in time
    fs = sorted(offs)
    offs_s = {f: np.median([offs[g] for g in fs if abs(g - f) <= 4], 0) for f in fs}
    for f in fs:
        kcrop[f] = np.clip(kcrop[f].astype(np.float32) + offs_s[f], 0, 255).astype(np.uint8)
    # grain: model renders are cleaner than the camera
    hp = lambda x: x - cv2.GaussianBlur(x, (0, 0), 1.0)  # noqa: E731
    def mad(img, m):
        v = hp(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32))[m > 0]
        return float(1.4826 * np.median(np.abs(v - np.median(v)))) if v.size > 200 else 0.0
    # ---- 5. bad frames: old-bag residue (vs what the source shows there) -> fill from the nearest good frame
    bad = set(force_fill or [])
    for f in fs:
        rg, rs = res_gen[f], res_src[f]
        if (rg["purple"] > purple_thr and rg["purple"] > 0.15 * rs["purple"]) or rg["white_on_old_print"] > white_thr:
            bad.add(f)
        if rg.get("diff_vs_src", 99.0) < 4.0:  # the model left the old object as it was in this frame
            bad.add(f)
    good = [f for f in fs if f not in bad]
    uncovered = [f for f in range(F0, F0 + N) if f not in kcrop and rois[f] is not None]
    bad |= set(uncovered)
    progress(f"old-bag residue in {len(bad) - len(uncovered)} frame(s), no model frame for {uncovered}: "
             f"{sorted(bad)}")
    # ---- 6. write: composite over the base, window only
    out.parent.mkdir(parents=True, exist_ok=True)
    if full:
        binfo = probe(base)
        w = YuvWriter(out, binfo, audio_from=base if binfo["has_audio"] else None, crf=crf, x264=x264_settings(source))
        if F0 - base_f0 > 0:
            for pl in iter_yuv(base, W, H, 0, F0 - base_f0):
                w.write(*pl)
    else:
        winfo = dict(info, nb_frames=N, has_audio=audio is not None)
        w = YuvWriter(out, winfo, audio_from=audio, crf=crf, x264=x264_settings(source))
    rng = np.random.default_rng(0)
    grain_src, grain_gen, fills = [], [], {}
    src_like = {}
    for i, (bp, sp) in enumerate(zip(iter_yuv(base, W, H, F0 - base_f0, N), iter_yuv(source, W, H, F0, N))):
        f = F0 + i
        if rois[f] is None or (f not in kcrop and f not in bad):
            w.write(*bp)
            continue
        frame = yuv420_to_rgb(*[p.copy() for p in bp]).astype(np.float32)
        x0, y0, x1, y1 = rois[f]
        mc = sam(f)[y0:y1, x0:x1]
        g = kcrop[f].astype(np.float32) if f in kcrop else frame[y0:y1, x0:x1].copy()
        if f in bad and good:
            gsrc = min(good, key=lambda q: abs(q - f))
            M = mask_affine(sam(gsrc), sam(f))
            if M is not None:
                gx0, gy0 = rois[gsrc][:2]
                T = np.vstack([M, [0, 0, 1]])
                Mr = (np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]]) @ T @ np.array([[1, 0, gx0], [0, 1, gy0], [0, 0, 1]]))[:2]
                gm = sam(gsrc)[gy0:rois[gsrc][3], gx0:rois[gsrc][2]].astype(np.float32)
                wg = cv2.warpAffine(kcrop[gsrc].astype(np.float32), Mr, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                    borderMode=cv2.BORDER_REPLICATE)
                wmk = cv2.warpAffine(gm, Mr, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
                prv, nxt = cents.get(f - 1), cents.get(f + 1)
                v = (nxt - prv) / 2 if prv is not None and nxt is not None else np.zeros(2)
                kern = _motion_kernel(v)
                if kern is not None:
                    wg = cv2.filter2D(wg, -1, kern)
                    wmk = cv2.filter2D(wmk, -1, kern)
                inside = cv2.GaussianBlur(np.clip(wmk, 0, 1), (0, 0), 2.0)[..., None]
                if f not in kcrop:  # nothing of the model at this frame: the warped object covers the dilated mask
                    inside = np.maximum(inside, cv2.GaussianBlur(cv2.dilate(mc, kd).astype(np.float32), (0, 0), 2.0)[..., None])
                g = inside * wg + (1 - inside) * g
                fills[f] = {"from": gsrc, "blur_px": round(float(np.hypot(*v)) * 0.5, 1)}
        md = cv2.dilate(mc, kd)
        a = cv2.GaussianBlur(md.astype(np.float32), (0, 0), 3.0)[..., None]
        if i % 10 == 0:
            src = yuv420_to_rgb(*[p.copy() for p in sp])[y0:y1, x0:x1]
            grain_src.append(mad(src, mc))
            grain_gen.append(mad(np.clip(g, 0, 255).astype(np.uint8), mc))
        add = float(np.sqrt(max(0.0, np.median(grain_src) ** 2 - np.median(grain_gen) ** 2))) if grain_src else 0.0
        if add > 0.3:
            g = g + cv2.GaussianBlur(rng.normal(0, add * 1.15, g.shape[:2]).astype(np.float32), (0, 0), 0.6)[..., None]
        roi = frame[y0:y1, x0:x1]
        frame[y0:y1, x0:x1] = roi + a * (g - roi)
        # QA gate input: does the object region still look like the SOURCE (= old object)?
        srgb = yuv420_to_rgb(*[p.copy() for p in sp])[y0:y1, x0:x1].astype(np.float32)
        inm = mc > 0
        if inm.sum() > 500:
            src_like[f] = round(float(np.abs(frame[y0:y1, x0:x1][inm] - srgb[inm]).mean()), 2)
        w.write(*rgb_to_yuv420(np.clip(frame + 0.5, 0, 255).astype(np.uint8)))
    if full:
        rest = binfo["nb_frames"] - (F0 - base_f0 + N)
        if rest > 0:
            for pl in iter_yuv(base, W, H, F0 - base_f0 + N, rest):
                w.write(*pl)
    w.close()
    qa = {"window": [F0, F0 + N], "seams": seams, "chunks": [{k: c[k] for k in ("f0", "n", "result")} | {
              "timing": {kk: vv for kk, vv in c["timing"].items() if kk != "cost"}} for c in chunks],
          "ecc_median": float(np.median(list(cc_l.values()))) if cc_l else None,
          "ecc_min": float(np.min(list(cc_l.values()))) if cc_l else None,
          "filled": {str(k): v for k, v in fills.items()}, "bad": sorted(bad), "mask_filled": mask_filled,
          "diff_vs_source": src_like,
          "source_like": sorted(f for f, d in src_like.items() if d < 4.0),
          "unpainted": sorted(f for f in range(F0, F0 + N) if rois[f] is not None and f not in kcrop and f not in bad),
          "grain_src": float(np.median(grain_src)) if grain_src else None,
          "grain_gen": float(np.median(grain_gen)) if grain_gen else None,
          "residue": {str(f): {"src": res_src[f], "gen": res_gen[f]} for f in fs}}
    (qa_dir / "qa.json").write_text(json.dumps(qa, indent=1))
    return qa
