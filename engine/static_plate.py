"""Static plate swap: edit ONE frame (the hero still), apply it to every frame of a locked-off shot.

Pipeline (each stage caches its output in a work dir):
  1. roi      decode the region of interest (bbox of the region mask + pad) of every frame to a memmap
  2. plate    clean plate P = per-pixel median of un-occupied samples (person removed) + full-frame plate.png
  3. occ      per-frame occluder alpha (known-background difference matting vs. P) split into
              "front" occluders (hand in front of products -> stay original) and
              "behind" occluders (host behind / seen through clear packaging -> hidden by the new product)
  4. comp     O = F + m*(1-o_front)*[ G*D + c*o_behind*(P + L - F) ]
                F frame, P plate, D = c*(H-P) the edit, c where the hero changed, m region matte,
                L smooth light residual of this frame, G per-pixel exposure gain.
              Untouched pixels stay bit-identical before encoding; the patch inherits the source's own
              temporal residual (its "live" grain / compression pops), so it never looks frozen or boiling.
  5. encode   libx264 mirroring the source (CRF/GOP/B-frames/color tags), original audio copied.
  6. qa       flicker in patch vs. same pixels in source, fidelity outside the patch, before/after PNGs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np

from .video import (YuvWriter, down2, iter_yuv, probe, read_frame_yuv, rgb_to_yuv420, to_u8, up2,
                    x264_settings, yuv420_to_rgb)

CHROMA_W = 1.5  # chroma weight in color distances (U/V differences matter: skin/jacket vs. packaging)


def _noop(frac, stage, line):
    pass


def _log(progress, frac, stage, line):
    print(f"[{stage} {frac:5.1%}] {line}", flush=True)
    if progress is not _noop and progress is not None:
        progress(frac, stage, line)


# ======================================================================= masks / roi

def boxes_to_mask(boxes, width: int, height: int, margin: float = 0.012, feather: float | None = None) -> np.ndarray:
    """Union of normalized boxes, dilated by `margin` (fraction of width), feathered. float32 0..1."""
    m = np.zeros((height, width), np.uint8)
    for b in boxes:
        if isinstance(b, dict):
            x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        else:
            x, y, w, h = b
        x0, y0 = int(round(x * width)), int(round(y * height))
        x1, y1 = int(round((x + w) * width)), int(round((y + h) * height))
        m[max(0, y0):min(height, y1), max(0, x0):min(width, x1)] = 255
    r = max(1, int(round(margin * width)))
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    f = feather if feather is not None else max(1.0, r / 2.5)
    out = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), f)
    return np.clip(out, 0, 1)


def boxes_mask_binary(boxes, width, height, erode: int = 0) -> np.ndarray:
    m = np.zeros((height, width), np.uint8)
    for b in boxes:
        x, y, w, h = (b["x"], b["y"], b["w"], b["h"]) if isinstance(b, dict) else b
        x0, y0 = int(round(x * width)), int(round(y * height))
        x1, y1 = int(round((x + w) * width)), int(round((y + h) * height))
        x0, y0, x1, y1 = x0 + erode, y0 + erode, x1 - erode, y1 - erode
        if x1 > x0 and y1 > y0:
            m[max(0, y0):min(height, y1), max(0, x0):min(width, x1)] = 1
    return m


def load_mask(path: Path, width: int, height: int) -> np.ndarray:
    m = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if m is None:
        raise FileNotFoundError(path)
    if m.ndim == 3:
        m = m[..., 3] if m.shape[2] == 4 else cv2.cvtColor(m, cv2.COLOR_BGR2GRAY)
    m = m.astype(np.float32) / (65535.0 if m.dtype == np.uint16 else 255.0)
    if m.shape != (height, width):
        m = cv2.resize(m, (width, height), interpolation=cv2.INTER_LINEAR)
    return np.clip(m, 0, 1)


def save_mask(path: Path, m: np.ndarray):
    cv2.imwrite(str(path), to_u8(np.clip(m, 0, 1) * 255))


def roi_from_mask(m: np.ndarray, pad: int = 48) -> tuple[int, int, int, int]:
    ys, xs = np.where(m > 0.01)
    if len(xs) == 0:
        raise ValueError("region mask is empty")
    H, W = m.shape
    x0 = max(0, xs.min() - pad) // 2 * 2
    y0 = max(0, ys.min() - pad) // 2 * 2
    x1 = min(W, (xs.max() + 1 + pad + 1) // 2 * 2)
    y1 = min(H, (ys.max() + 1 + pad + 1) // 2 * 2)
    return int(x0), int(y0), int(x1), int(y1)


def _key(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        if isinstance(p, np.ndarray):
            h.update(np.ascontiguousarray(p).tobytes())
        else:
            h.update(str(p).encode())
    return h.hexdigest()[:12]


def _video_sig(video: Path) -> str:
    st = os.stat(video)
    return f"{Path(video).resolve()}:{st.st_size}:{int(st.st_mtime)}"


# ======================================================================= stage 1: roi memmap

def extract_roi(video: Path, info: dict, roi, work: Path, progress=_noop) -> dict:
    """Decode the ROI of every frame into memmaps roi_Y/U/V.npy (T,h,w)."""
    x0, y0, x1, y1 = roi
    meta_p = work / "roi.json"
    key = _key(_video_sig(video), roi)
    if meta_p.exists():
        meta = json.loads(meta_p.read_text())
        if meta.get("key") == key:
            return meta
    W, H = info["width"], info["height"]
    h, w = y1 - y0, x1 - x0
    cap = info["nb_frames"] + 8
    mY = np.lib.format.open_memmap(work / "roi_Y.npy", "w+", np.uint8, (cap, h, w))
    mU = np.lib.format.open_memmap(work / "roi_U.npy", "w+", np.uint8, (cap, h // 2, w // 2))
    mV = np.lib.format.open_memmap(work / "roi_V.npy", "w+", np.uint8, (cap, h // 2, w // 2))
    t = 0
    for Y, U, V in iter_yuv(video, W, H):
        if t >= cap:
            break
        mY[t] = Y[y0:y1, x0:x1]
        mU[t] = U[y0 // 2:y1 // 2, x0 // 2:x1 // 2]
        mV[t] = V[y0 // 2:y1 // 2, x0 // 2:x1 // 2]
        t += 1
        if t % 100 == 0:
            _log(progress, 0.15 * t / info["nb_frames"], "plate", f"decoded {t} frames")
    for m in (mY, mU, mV):
        m.flush()
    del mY, mU, mV
    meta = {"key": key, "roi": list(roi), "T": t, "h": h, "w": w}
    meta_p.write_text(json.dumps(meta))
    return meta


def _open_roi(work: Path, T: int):
    Y = np.load(work / "roi_Y.npy", mmap_mode="r")[:T]
    U = np.load(work / "roi_U.npy", mmap_mode="r")[:T]
    V = np.load(work / "roi_V.npy", mmap_mode="r")[:T]
    return Y, U, V


def _dist(dY, dU, dV):
    """Color distance at luma resolution. dU/dV are already luma-res."""
    return np.sqrt(dY * dY + CHROMA_W * (dU * dU + dV * dV))


# ======================================================================= stage 2: plate

def build_plate(video: Path, region: np.ndarray, work: Path, info: dict | None = None, progress=_noop) -> dict:
    """Clean plate of the ROI (person removed) + full-frame plate.png. Cached in `work`."""
    work.mkdir(parents=True, exist_ok=True)
    info = info or probe(video)
    roi = roi_from_mask(region)
    meta = extract_roi(video, info, roi, work, progress)
    key = _key(meta["key"], "plate-v2")
    pmeta_p = work / "plate.json"
    if pmeta_p.exists() and (work / "plate.png").exists():
        pm = json.loads(pmeta_p.read_text())
        if pm.get("key") == key:
            return pm
    T = meta["T"]
    Ym, Um, Vm = _open_roi(work, T)
    x0, y0, x1, y1 = roi
    rm = region[y0:y1, x0:x1]

    step = max(1, T // 160)
    idx = np.arange(0, T, step)
    Ys = Ym[idx].astype(np.float32)
    Us = Um[idx].astype(np.float32)
    Vs = Vm[idx].astype(np.float32)
    medY, medU, medV = np.median(Ys, 0), np.median(Us, 0), np.median(Vs, 0)
    occ = np.zeros(Ys.shape, bool)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    for i in range(len(idx)):
        d = _dist(Ys[i] - medY, up2(Us[i] - medU, medY.shape), up2(Vs[i] - medV, medY.shape))
        o = cv2.GaussianBlur(d, (0, 0), 1.5) > 9
        occ[i] = cv2.dilate(o.astype(np.uint8), k) > 0
    occ_c = occ[:, 0::2, 0::2] | occ[:, 1::2, 1::2]
    PY = np.nanmedian(np.where(occ, np.nan, Ys), 0)
    PU = np.nanmedian(np.where(occ_c, np.nan, Us), 0)
    PV = np.nanmedian(np.where(occ_c, np.nan, Vs), 0)
    PY = np.where(np.isnan(PY), medY, PY).astype(np.float32)
    PU = np.where(np.isnan(PU), medU, PU).astype(np.float32)
    PV = np.where(np.isnan(PV), medV, PV).astype(np.float32)
    freq = occ.mean(0).astype(np.float32)
    in_region = rm > 0.5
    occ_frac = np.array([(o & in_region).sum() for o in occ]) / max(1, in_region.sum())
    ref_index = int(idx[int(np.argmin(occ_frac))])

    # temporal noise of the source in static, unoccupied pixels (decides whether we add live grain)
    diffs = []
    for i in range(1, min(T, 120)):
        a = Ym[i].astype(np.float32) - Ym[i - 1].astype(np.float32)
        d = np.abs(Ym[i].astype(np.float32) - PY)
        sel = d < 6
        if sel.sum() > 1000:
            diffs.append(np.median(np.abs(a[sel])) * 1.4826 / np.sqrt(2))
    sigma_t = float(np.median(diffs)) if diffs else 0.0
    # spatial (static) noise of the plate in flat areas
    hp = PY - cv2.GaussianBlur(PY, (0, 0), 1.0)
    grad = cv2.GaussianBlur(np.abs(cv2.Sobel(PY, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(PY, cv2.CV_32F, 0, 1)), (0, 0), 2)
    flat = grad < np.percentile(grad, 20)
    sigma_s = float(np.median(np.abs(hp[flat])) * 1.4826) if flat.sum() > 100 else 0.0

    np.save(work / "plate_Y.npy", PY)
    np.save(work / "plate_U.npy", PU)
    np.save(work / "plate_V.npy", PV)
    np.save(work / "occupancy.npy", freq)
    cv2.imwrite(str(work / "occupancy.png"), to_u8(np.clip(freq * 3, 0, 1) * 255))

    # full-frame plate: reference frame with the clean ROI pasted in
    W, H = info["width"], info["height"]
    FY, FU, FV = read_frame_yuv(video, ref_index, W, H)
    FY, FU, FV = FY.astype(np.float32), FU.astype(np.float32), FV.astype(np.float32)
    FY[y0:y1, x0:x1] = PY
    FU[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = PU
    FV[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = PV
    rgb = yuv420_to_rgb(FY, FU, FV)
    cv2.imwrite(str(work / "plate.png"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    save_mask(work / "region_mask.png", region)

    pm = {"key": key, "roi": list(roi), "T": T, "ref_index": ref_index,
          "ref_time": ref_index / info["fps"], "sigma_t": sigma_t, "sigma_s": sigma_s,
          "plate_png": str(work / "plate.png"), "region_mask": str(work / "region_mask.png"),
          "occupancy_png": str(work / "occupancy.png"), "sample_step": int(step)}
    pmeta_p.write_text(json.dumps(pm, indent=1))
    _log(progress, 0.2, "plate", f"clean plate built (ref frame {ref_index}, temporal noise {sigma_t:.2f}, "
                                 f"spatial noise {sigma_s:.2f})")
    return pm


def load_plate(work: Path):
    return (np.load(work / "plate_Y.npy"), np.load(work / "plate_U.npy"), np.load(work / "plate_V.npy"))


# ======================================================================= hero -> edit

def hero_to_roi(hero_png: Path, roi, width: int, height: int):
    bgr = cv2.imread(str(hero_png), cv2.IMREAD_COLOR)
    if bgr is None:
        raise FileNotFoundError(hero_png)
    if bgr.shape[:2] != (height, width):
        bgr = cv2.resize(bgr, (width, height), interpolation=cv2.INTER_AREA)
    x0, y0, x1, y1 = roi
    rgb = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)
    return rgb_to_yuv420(rgb)


def change_alpha(HY, HU, HV, PY, PU, PV, allowed: np.ndarray, thr: float = 7.0, min_area: int = 150,
                 close_px: int = 31) -> np.ndarray:
    """Soft alpha (luma res) of the new products' footprint: where the hero differs from the plate, inside
    `allowed`. A large closing fills concave bays where a new package happens to match the old background
    colour (e.g. navy box vs. dark jacket); those must still belong to the new package."""
    d = _dist(HY - PY, up2(HU - PU, PY.shape), up2(HV - PV, PY.shape))
    d = cv2.GaussianBlur(d, (0, 0), 1.5)
    ch = ((d > thr) & (allowed > 0.02)).astype(np.uint8)
    ch = cv2.morphologyEx(ch, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    ch = cv2.morphologyEx(ch, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(ch, 8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= min_area
    ch = keep[lab].astype(np.uint8)
    if close_px > 1:
        ch = cv2.morphologyEx(ch, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (close_px, close_px)))
        ch &= (allowed > 0.02).astype(np.uint8)
    ch = _fill_holes(ch, max_area=60000)
    ch = cv2.dilate(ch, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    c = cv2.GaussianBlur(ch.astype(np.float32), (0, 0), 1.6)
    return np.clip(c, 0, 1) * np.clip(allowed, 0, 1)


def _fill_holes(m: np.ndarray, max_area: int) -> np.ndarray:
    inv = (m == 0).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(inv, 4)
    h, w = m.shape
    out = m.copy()
    for i in range(1, n):
        x, y, ww, hh, a = st[i]
        if x == 0 or y == 0 or x + ww >= w or y + hh >= h:
            continue
        if a <= max_area:
            out[lab == i] = 1
    return out


# ======================================================================= stage 3: occlusion

def _masked_blur(x: np.ndarray, w: np.ndarray, sigma: float) -> np.ndarray:
    num = cv2.GaussianBlur(x * w, (0, 0), sigma)
    den = cv2.GaussianBlur(w, (0, 0), sigma)
    return num / np.maximum(den, 1e-3)


def occluder_alpha(FY, FU, FV, PY, PU, PV, t_lo=5.0, t_hi=12.0, light_sigma=24.0, t_strong=28.0):
    """Known-background difference matting.
    Returns (alpha float32 0..1, binary uint8, strong uint8 (opaque & very different), light residuals L)."""
    shp = PY.shape
    dY = FY - PY
    dU = up2(FU - PU, shp)
    dV = up2(FV - PV, shp)
    d0 = cv2.GaussianBlur(_dist(dY, dU, dV), (0, 0), 1.2)
    rough = cv2.dilate((d0 > t_hi).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
    w = 1.0 - rough.astype(np.float32)
    LY = _masked_blur(dY, w, light_sigma)
    LU = _masked_blur(dU, w, light_sigma)
    LV = _masked_blur(dV, w, light_sigma)
    rY, rU, rV = dY - LY, dU - LU, dV - LV
    d = cv2.GaussianBlur(_dist(rY, rU, rV), (0, 0), 1.2)
    weak = (d > t_lo).astype(np.uint8)
    strong = d > t_hi
    n, lab = cv2.connectedComponents(weak, connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[strong])] = True
    keep[0] = False
    m = keep[lab].astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= 40
    m = keep[lab].astype(np.uint8)
    m = _fill_holes(m, max_area=3000)
    if not m.any():
        return np.zeros(shp, np.float32), m, m, (LY, LU, LV)
    strong_m = ((d > t_strong) & (m > 0)).astype(np.uint8)
    # soft edge: alpha = projection of (F-P) onto (fg-P), fg propagated outward from the eroded core
    core = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))).astype(np.float32)
    band = (cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))) > 0) & (core == 0)
    fY = _masked_blur(rY, core, 3.0)
    fU = _masked_blur(rU, core, 3.0)
    fV = _masked_blur(rV, core, 3.0)
    num = rY * fY + CHROMA_W * (rU * fU + rV * fV)
    den = fY * fY + CHROMA_W * (fU * fU + fV * fV)
    a_band = np.clip(num / np.maximum(den, 1e-3), 0, 1)
    a_band = np.where(den < 64, m.astype(np.float32), a_band)  # fg ~ bg: fall back to binary
    alpha = np.where(core > 0, 1.0, np.where(band, a_band, 0.0)).astype(np.float32)
    alpha = np.maximum(alpha, m * 0.0)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 0.6)
    return np.clip(alpha, 0, 1), m, strong_m, (LY, LU, LV)


def compute_occlusion(work: Path, pm: dict, region: np.ndarray, boxes_bin: np.ndarray | None,
                      progress=_noop, see_through_freq: float = 0.04, min_front_px: int = 500) -> dict:
    """Per-frame occluder alpha + front mask memmaps (occ_alpha.npy, occ_front.npy). Cached.

    FRONT occluders (a hand in front of the products) stay original. Everything else that differs from the
    plate (host behind the desk, his reflection in / view through clear packaging) is BEHIND the products and
    gets covered by the new product. An occluder is front if it covers >= min_front_px "solid" product pixels
    (inside the product boxes, rarely changing over the clip) with a strong, opaque difference. The front label
    is then propagated forward and backward in time along overlapping blobs, so a hand entering the frame is
    front from its very first frame, not only once it covers a lot of product.
    """
    T = pm["T"]
    x0, y0, x1, y1 = pm["roi"]
    key = _key(pm["key"], "occ-v4", boxes_bin if boxes_bin is not None else "nobox", see_through_freq, min_front_px)
    meta_p = work / "occ.json"
    if meta_p.exists():
        om = json.loads(meta_p.read_text())
        if om.get("key") == key:
            return om
    PY, PU, PV = load_plate(work)
    Ym, Um, Vm = _open_roi(work, T)
    h, w = PY.shape
    A = np.lib.format.open_memmap(work / "occ_alpha.npy", "w+", np.uint8, (T, h, w))
    Fr = np.lib.format.open_memmap(work / "occ_front.npy", "w+", np.uint8, (T, h, w))
    Sg = np.lib.format.open_memmap(work / "occ_strong.npy", "w+", np.uint8, (T, h, w))
    freq = np.zeros((h, w), np.float32)
    for t in range(T):
        a, m, strong, _ = occluder_alpha(Ym[t].astype(np.float32), Um[t].astype(np.float32),
                                         Vm[t].astype(np.float32), PY, PU, PV)
        A[t] = to_u8(a * 255)
        Sg[t] = strong
        freq += m
        if t % 100 == 0:
            _log(progress, 0.2 + 0.2 * t / T, "occlusion", f"matted {t}/{T} frames")
    freq /= max(1, T)
    if boxes_bin is not None:
        bb = boxes_bin[y0:y1, x0:x1]
        bb = cv2.erode(bb, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        solid = (bb > 0) & (freq < see_through_freq)
    else:
        solid = np.zeros((h, w), bool)

    def comps(t):
        m = (A[t] > 25).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        return n, lab

    seed = np.zeros(T, bool)
    for t in range(T):
        Fr[t] = 0
        if not solid.any():
            continue
        hit = (Sg[t] > 0) & solid
        if hit.sum() < min_front_px:
            continue
        n, lab = comps(t)
        hits = np.bincount(lab[hit], minlength=n)
        front = np.zeros(n, bool)
        front[1:] = hits[1:] >= min_front_px
        if front.any():
            Fr[t] = front[lab].astype(np.uint8)
            seed[t] = True
    # temporal propagation along overlapping blobs (forward, then backward)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    for order in (range(1, T), range(T - 2, -1, -1)):
        for t in order:
            prev = t - 1 if order.step == 1 else t + 1
            if not Fr[prev].any():
                continue
            n, lab = comps(t)
            ov = np.bincount(lab[cv2.dilate(np.asarray(Fr[prev]), k) > 0], minlength=n)
            front = np.zeros(n, bool)
            front[1:] = ov[1:] > 0
            Fr[t] = np.maximum(np.asarray(Fr[t]), front[lab].astype(np.uint8))
    n_front = 0
    for t in range(T):
        f = np.asarray(Fr[t])
        if f.any():
            n_front += 1
            Fr[t] = (cv2.dilate(f, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) > 0) * 255
    A.flush(); Fr.flush(); Sg.flush()
    np.save(work / "occ_freq.npy", freq)
    cv2.imwrite(str(work / "occ_freq.png"), to_u8(np.clip(freq * 3, 0, 1) * 255))
    cv2.imwrite(str(work / "solid.png"), solid.astype(np.uint8) * 255)
    om = {"key": key, "front_frames": n_front, "front_seed_frames": int(seed.sum())}
    meta_p.write_text(json.dumps(om))
    _log(progress, 0.45, "occlusion", f"occlusion done ({n_front} frames with an occluder in front of the products)")
    return om


# ======================================================================= stage 4/5: composite + encode

class GrainStates:
    """Frozen grain that refreshes like the source's.

    Compressed static footage has no live grain: every frame carries a frozen noise 'state' (here std ~1-1.5 luma
    levels, slightly correlated) that only changes when the encoder refreshes blocks ('pops'). The clean plate is a
    median, so the hero is noise-free; left alone the new packs would look ~1.5 levels cleaner than everything
    around them. We give the new content its own frozen grain with the surroundings' std and spatial correlation,
    and refresh random 16x16 blocks exactly at the source's pop frames, refreshing the fraction of blocks that
    reproduces the mean change the original product pixels showed at that frame.
    """

    def __init__(self, shape, seed=99, corr_sigma=0.6, block=16):
        self.rng = np.random.default_rng(seed)
        self.shape = shape
        self.cs = corr_sigma
        self.block = block
        self.R = None
        self.sigma = 0.0

    def _field(self, sigma):
        n = self.rng.normal(0, 1, self.shape).astype(np.float32)
        if self.cs > 0:
            n = cv2.GaussianBlur(n, (0, 0), self.cs)
            n /= max(float(n.std()), 1e-6)
        return n * sigma

    def update(self, sigma: float, change: float | None):
        """sigma: grain std of the surroundings this frame; change: mean |dF| of the original product pixels
        vs. the previous frame (None on the first frame)."""
        if self.R is None:
            self.R = self._field(sigma)
            self.sigma = sigma
            return 1.0
        if change is None or change <= 0.08:
            return 0.0
        # 1.25: the final x264 pass absorbs part of a refresh (measured), compensate
        frac = float(np.clip(1.25 * change / (1.128 * max(sigma, 0.3)), 0, 1))
        h, w = self.shape
        b = self.block
        gh, gw = (h + b - 1) // b, (w + b - 1) // b
        pick = (self.rng.random((gh, gw)) < frac).astype(np.uint8)
        mask = cv2.resize(pick, (gw * b, gh * b), interpolation=cv2.INTER_NEAREST)[:h, :w] > 0
        self.R = np.where(mask, self._field(sigma), self.R)
        self.sigma = sigma
        return frac


class Compositor:
    """Per-frame compositing of a hero still into a locked-off shot (ROI planes, float32).

    O = F + m * (1 - o_front) * c * (V - B)
      V = P + L + R + G * (H - P)   new background layer: plate + smooth light residual L + grain/residual R
                                    + the edit with per-pixel exposure gain G
      B = F, blended towards P + L under a front occluder (so its soft edge stays matting-correct)
    Behind-occluders need no special case: V does not contain them, so the new opaque product hides them.
    """

    def __init__(self, work: Path, pm: dict, region: np.ndarray, hero_still: Path, W: int, H: int,
                 grain: str = "auto", progress=_noop):
        self.pm = pm
        x0, y0, x1, y1 = pm["roi"]
        self.PY, self.PU, self.PV = load_plate(work)
        HY, HU, HV = hero_to_roi(hero_still, pm["roi"], W, H)
        self.m = region[y0:y1, x0:x1].astype(np.float32)
        self.c = change_alpha(HY, HU, HV, self.PY, self.PU, self.PV, self.m)
        save_mask(work / "change_alpha.png", self.c)
        self.cc, self.mc = down2(self.c), down2(self.m)
        self.E = (HY - self.PY, HU - self.PU, HV - self.PV)
        self.sigma_t = pm["sigma_t"]
        self.k_res = 1.0 + 3.0 * self.sigma_t
        self.live_source = self.sigma_t > 0.35
        self.add_grain = (grain == "on") or (grain == "auto" and self.live_source)
        self.grain_state = None if self.live_source else GrainStates(self.PY.shape)
        self.PsY = cv2.GaussianBlur(self.PY, (0, 0), 24.0)
        self.pop_sel = self.c > 0.5
        self.rng = np.random.default_rng(1234)
        self.prevFY = None
        self.prev_o = None
        self.n_pops = 0
        _log(progress, 0.47, "composite",
             f"new footprint covers {float((self.c > 0.5).mean()):.1%} of ROI; source temporal noise "
             f"{self.sigma_t:.2f} -> " + ("live residual (clamped) + synthetic grain under occluders" if self.live_source
                                         else "frozen grain refreshed at the source's pop frames"))

    def _layer(self, F, P, E, L, o, G, cpl, mpl, o_f, s_f, Rst):
        if self.live_source:
            R = (1.0 - o) * np.clip(F - P - L, -self.k_res, self.k_res)
        else:
            R = Rst if Rst is not None else 0.0
        Vn = P + L + R + G * E
        B = F + s_f * (P + L - F)
        return F + mpl * (1.0 - o_f) * cpl * (Vn - B)

    def frame(self, FY, FU, FV, o, f):
        """FY/FU/FV float32 ROI planes; o occluder alpha (0..1); f front mask (0..1). Returns uint8 planes."""
        PY, PU, PV = self.PY, self.PU, self.PV
        c, m = self.c, self.m
        o_f = o * f
        s_f = (np.clip(cv2.GaussianBlur(np.clip(o_f * 4, 0, 1), (0, 0), 2.0) * 2, 0, 1) if f.any()
               else np.zeros_like(o))
        wgt = 1.0 - np.clip(cv2.dilate(o, np.ones((15, 15), np.uint8)), 0, 1)
        LY = _masked_blur(FY - PY, wgt, 24.0)
        wc = down2(wgt)
        LU = _masked_blur(FU - PU, wc, 12.0)
        LV = _masked_blur(FV - PV, wc, 12.0)
        G = np.clip((self.PsY + LY - 16) / np.maximum(self.PsY - 16, 4), 0.7, 1.4)
        Gc = down2(G)
        oc, o_fc, s_fc = down2(o), down2(o_f), down2(s_f)
        Rs = [None, None, None]
        if self.grain_state is not None:
            sur = (c < 0.05) & (o < 0.02) & (m > 0.02)
            rr = (FY - PY - LY)[sur]
            sig = float(np.clip(rr.std(), 0.0, 4.0)) if rr.size > 1000 else 1.0
            chg = None
            if self.prevFY is not None:
                sel = self.pop_sel & (o < 0.02) & (self.prev_o < 0.02)
                chg = float(np.mean(np.abs(FY - self.prevFY)[sel])) if sel.sum() > 500 else 0.0
            if self.grain_state.update(sig, chg) > 0 and chg is not None:
                self.n_pops += 1
            Rs = [self.grain_state.R, None, None]
        self.prevFY, self.prev_o = FY, o
        EY, EU, EV = self.E
        oY = self._layer(FY, PY, EY, LY, o, G, c, m, o_f, s_f, Rs[0])
        oU = self._layer(FU, PU, EU, LU, oc, Gc, self.cc, self.mc, o_fc, s_fc, Rs[1])
        oV = self._layer(FV, PV, EV, LV, oc, Gc, self.cc, self.mc, o_fc, s_fc, Rs[2])
        if self.add_grain:
            gY = m * c * o * (1 - o_f)
            if gY.max() > 0.01:
                oY += gY * self.rng.normal(0, self.sigma_t, gY.shape).astype(np.float32)
        return to_u8(oY), to_u8(oU), to_u8(oV)


def static_plate_swap(video: Path, hero_still: Path, region_mask: Path, out: Path, *,
                      work_dir: Path | None = None, boxes=None, progress=None, crf: float | None = None,
                      preset: str = "slow", qa: bool = True, qa_dir: Path | None = None,
                      qa_times: list[float] | None = None, grain: str = "auto",
                      frame_range: tuple[int, int] | None = None) -> Path:
    """Composite `hero_still` (full frame, products replaced) into every frame of `video` inside
    `region_mask`, keeping front occluders original. Writes `out` (mp4, audio copied). Returns `out`.

    opts: work_dir (cache: plate, occlusion), boxes (product boxes -> front/behind occluder logic),
          crf/preset (encode), qa (qa.json + before/after PNGs in qa_dir), grain ("auto"|"off"|"on"),
          frame_range (first, last+1) frames to composite; others pass through untouched.
    """
    progress = progress or _noop
    video, hero_still, region_mask, out = Path(video), Path(hero_still), Path(region_mask), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    W, H = info["width"], info["height"]
    work = Path(work_dir) if work_dir else out.parent / f"{out.stem}_work"
    work.mkdir(parents=True, exist_ok=True)
    region = load_mask(region_mask, W, H)
    t0 = time.time()
    pm = build_plate(video, region, work, info, progress)
    boxes_bin = boxes_mask_binary(boxes, W, H) if boxes else None
    compute_occlusion(work, pm, region, boxes_bin, progress)
    x0, y0, x1, y1 = pm["roi"]
    comp = Compositor(work, pm, region, hero_still, W, H, grain, progress)
    A = np.load(work / "occ_alpha.npy", mmap_mode="r")
    Fr = np.load(work / "occ_front.npy", mmap_mode="r")
    tmp_out = out.with_suffix(".tmp.mp4")
    writer = YuvWriter(tmp_out, info, audio_from=video, crf=crf, preset=preset, x264=x264_settings(video))
    T = pm["T"]
    f0, f1 = frame_range if frame_range else (0, T)
    try:
        for t, (Y, U, V) in enumerate(iter_yuv(video, W, H)):
            if f0 <= t < min(f1, T):
                Y, U, V = Y.copy(), U.copy(), V.copy()
                oY, oU, oV = comp.frame(Y[y0:y1, x0:x1].astype(np.float32),
                                        U[y0 // 2:y1 // 2, x0 // 2:x1 // 2].astype(np.float32),
                                        V[y0 // 2:y1 // 2, x0 // 2:x1 // 2].astype(np.float32),
                                        A[t].astype(np.float32) / 255, Fr[t].astype(np.float32) / 255)
                Y[y0:y1, x0:x1] = oY
                U[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = oU
                V[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = oV
            writer.write(Y, U, V)
            if t % 50 == 0:
                _log(progress, 0.5 + 0.4 * t / max(1, T), "composite", f"frame {t}/{T}")
    finally:
        writer.close()
    os.replace(tmp_out, out)
    _log(progress, 0.9, "encode", f"wrote {out.name} in {time.time() - t0:.0f}s"
                                  + (f"; new grain refreshed at {comp.n_pops} source pop frames" if comp.grain_state else ""))
    if qa:
        res = run_qa(video, out, work, pm, comp.c, qa_dir or (out.parent / f"{out.stem}_qa"), times=qa_times,
                     progress=progress)
        (work / "qa.json").write_text(json.dumps(res, indent=1))
    return out


def composite_still(video: Path, hero_still: Path, region_mask: Path, t: float, work_dir: Path, *,
                    boxes=None, progress=None) -> tuple[np.ndarray, np.ndarray]:
    """Fast single-frame composite for previews (no full occlusion pass). Returns (before_rgb, after_rgb)."""
    progress = progress or _noop
    info = probe(video)
    W, H = info["width"], info["height"]
    region = load_mask(region_mask, W, H)
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    pm = build_plate(video, region, work, info, progress)
    x0, y0, x1, y1 = pm["roi"]
    comp = Compositor(work, pm, region, hero_still, W, H)
    idx = min(max(0, int(round(t * info["fps"]))), pm["T"] - 1)
    Y, U, V = read_frame_yuv(video, idx, W, H)
    FY = Y[y0:y1, x0:x1].astype(np.float32)
    FU = U[y0 // 2:y1 // 2, x0 // 2:x1 // 2].astype(np.float32)
    FV = V[y0 // 2:y1 // 2, x0 // 2:x1 // 2].astype(np.float32)
    a, msk, strong, _ = occluder_alpha(FY, FU, FV, comp.PY, comp.PU, comp.PV)
    f = np.zeros_like(a)
    if boxes:
        bb = cv2.erode(boxes_mask_binary(boxes, W, H)[y0:y1, x0:x1], np.ones((11, 11), np.uint8)) > 0
        n, lab = cv2.connectedComponents((a > 0.1).astype(np.uint8), connectivity=8)
        hits = np.bincount(lab[(strong > 0) & bb], minlength=n)
        front = np.zeros(n, bool)
        front[1:] = hits[1:] >= 500
        f = cv2.dilate(front[lab].astype(np.uint8), np.ones((7, 7), np.uint8)).astype(np.float32)
    before = yuv420_to_rgb(Y.astype(np.float32), U.astype(np.float32), V.astype(np.float32))
    oY, oU, oV = comp.frame(FY, FU, FV, a, f)
    Y, U, V = Y.copy(), U.copy(), V.copy()
    Y[y0:y1, x0:x1] = oY
    U[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = oU
    V[y0 // 2:y1 // 2, x0 // 2:x1 // 2] = oV
    after = yuv420_to_rgb(Y.astype(np.float32), U.astype(np.float32), V.astype(np.float32))
    return before, after


# ======================================================================= stage 6: QA

def run_qa(src: Path, out: Path, work: Path, pm: dict, c: np.ndarray, qa_dir: Path,
           times: list[float] | None = None, progress=_noop) -> dict:
    """Flicker of the patch vs. the same pixels in the source, fidelity outside, before/after PNGs."""
    qa_dir.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    W, H = info["width"], info["height"]
    x0, y0, x1, y1 = pm["roi"]
    A = np.load(work / "occ_alpha.npy", mmap_mode="r")
    patch = c > 0.5
    outside = c < 0.01
    prevS = prevO = None
    prev_o = None
    fl_src, fl_out, fl_src_all, fl_out_all, mad_out = [], [], [], [], []
    for t, ((sY, _, _), (oY, _, _)) in enumerate(zip(iter_yuv(src, W, H), iter_yuv(out, W, H))):
        S = sY[y0:y1, x0:x1].astype(np.float32)
        O = oY[y0:y1, x0:x1].astype(np.float32)
        o = A[t] > 10 if t < len(A) else np.zeros(S.shape, bool)
        if prevS is not None:
            static = patch & ~o & ~prev_o
            if static.sum() > 100:
                fl_src.append(float(np.abs(S - prevS)[static].mean()))
                fl_out.append(float(np.abs(O - prevO)[static].mean()))
            fl_src_all.append(float(np.abs(S - prevS)[patch].mean()))
            fl_out_all.append(float(np.abs(O - prevO)[patch].mean()))
        mad_out.append(float(np.abs(S - O)[outside].mean()))
        prevS, prevO, prev_o = S, O, o
    res = {
        "flicker_patch_static_out": float(np.mean(fl_out)) if fl_out else 0.0,
        "flicker_patch_static_src": float(np.mean(fl_src)) if fl_src else 0.0,
        "flicker_patch_all_out": float(np.mean(fl_out_all)) if fl_out_all else 0.0,
        "flicker_patch_all_src": float(np.mean(fl_src_all)) if fl_src_all else 0.0,
        "flicker_patch_static_out_p99": float(np.percentile(fl_out, 99)) if fl_out else 0.0,
        "flicker_patch_static_src_p99": float(np.percentile(fl_src, 99)) if fl_src else 0.0,
        "outside_patch_mean_abs_diff": float(np.mean(mad_out)),
    }
    res["flicker_ratio"] = (res["flicker_patch_static_out"] + 0.02) / (res["flicker_patch_static_src"] + 0.02)
    # seam: gradient energy along the patch border, output vs. hero-free expectation is hard to define;
    # we report the excess of |O - S| right outside the patch (should be ~compression noise only)
    ring = (cv2.dilate(patch.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~patch & (c < 0.05)
    res["ring_px"] = int(ring.sum())
    # before / after stills
    if times is None:
        n = 6
        times = [round(info["duration"] * (i + 0.5) / n, 2) for i in range(n)]
        occ_frac = [float((np.asarray(A[t]) > 10)[patch].mean()) for t in range(0, len(A), 5)]
        if occ_frac and max(occ_frac) > 0:
            times.append(round(int(np.argmax(occ_frac)) * 5 / info["fps"], 2))
    export_before_after(src, out, times, pm["roi"], qa_dir, info)
    res["qa_dir"] = str(qa_dir)
    res["times"] = times
    (qa_dir / "qa.json").write_text(json.dumps(res, indent=1))
    _log(progress, 0.98, "qa", f"flicker patch out {res['flicker_patch_static_out']:.3f} vs src "
                               f"{res['flicker_patch_static_src']:.3f}; outside diff {res['outside_patch_mean_abs_diff']:.3f}")
    return res


def grab_rgb(video: Path, t: float, info: dict) -> np.ndarray:
    idx = int(round(t * info["fps"]))
    idx = min(max(0, idx), info["nb_frames"] - 1)
    Y, U, V = read_frame_yuv(video, idx, info["width"], info["height"])
    return yuv420_to_rgb(Y.astype(np.float32), U.astype(np.float32), V.astype(np.float32))


def export_before_after(src: Path, out: Path, times, roi, qa_dir: Path, info: dict):
    x0, y0, x1, y1 = roi
    for t in times:
        a = grab_rgb(src, t, info)
        b = grab_rgb(out, t, info)
        tag = f"t{t:06.2f}".replace(".", "_")
        cv2.imwrite(str(qa_dir / f"{tag}_before.png"), cv2.cvtColor(a, cv2.COLOR_RGB2BGR))
        cv2.imwrite(str(qa_dir / f"{tag}_after.png"), cv2.cvtColor(b, cv2.COLOR_RGB2BGR))
        za = cv2.resize(a[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        zb = cv2.resize(b[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        sep = np.full((za.shape[0], 8, 3), 255, np.uint8)
        cv2.imwrite(str(qa_dir / f"{tag}_zoom2x.png"), cv2.cvtColor(np.hstack([za, sep, zb]), cv2.COLOR_RGB2BGR))
        sa = cv2.resize(a, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        sb = cv2.resize(b, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        sep = np.full((sa.shape[0], 8, 3), 255, np.uint8)
        cv2.imwrite(str(qa_dir / f"{tag}_pair.jpg"), cv2.cvtColor(np.hstack([sa, sep, sb]), cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])


# ======================================================================= CLI

DEFAULT_G_BOXES = [(0.05, 0.69, 0.068, 0.165), (0.12, 0.695, 0.122, 0.16), (0.245, 0.565, 0.06, 0.28),
                   (0.047, 0.855, 0.195, 0.085), (0.047, 0.94, 0.195, 0.06), (0.245, 0.845, 0.095, 0.155)]


def _parse_boxes(s: str | None):
    if not s:
        return None
    if s == "G":
        return DEFAULT_G_BOXES
    p = Path(s)
    data = json.loads(p.read_text()) if p.exists() else json.loads(s)
    return [tuple(b) if isinstance(b, (list, tuple)) else b for b in data]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Static plate swap (edit one frame, apply to all).")
    ap.add_argument("--video", required=True, type=Path)
    ap.add_argument("--hero", type=Path, help="hero still: full frame with the products replaced")
    ap.add_argument("--mask", type=Path, help="region mask PNG (white = editable). Built from --boxes if missing")
    ap.add_argument("--boxes", help="JSON list of [x,y,w,h] normalized boxes (or a JSON file, or 'G')")
    ap.add_argument("--margin", type=float, default=0.012, help="mask dilation as fraction of width")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--plate-only", action="store_true", help="only build the clean plate + region mask")
    ap.add_argument("--crf", type=float)
    ap.add_argument("--preset", default="slow")
    ap.add_argument("--grain", default="auto", choices=["auto", "on", "off"])
    ap.add_argument("--qa-dir", type=Path)
    ap.add_argument("--qa-times", help="comma separated seconds for before/after stills")
    a = ap.parse_args(argv)
    info = probe(a.video)
    boxes = _parse_boxes(a.boxes)
    work = a.work or (Path(a.out).parent / f"{Path(a.out).stem}_work" if a.out else Path("projects/_engine/work"))
    work.mkdir(parents=True, exist_ok=True)
    mask_path = a.mask
    if mask_path is None or not Path(mask_path).exists():
        if not boxes:
            ap.error("need --mask or --boxes")
        m = boxes_to_mask(boxes, info["width"], info["height"], margin=a.margin)
        mask_path = mask_path or (work / "region_mask.png")
        save_mask(mask_path, m)
        print(f"region mask -> {mask_path}")
    if a.plate_only:
        pm = build_plate(a.video, load_mask(mask_path, info["width"], info["height"]), work, info)
        print(json.dumps(pm, indent=1))
        return
    if not a.hero or not a.out:
        ap.error("--hero and --out are required (or use --plate-only)")
    times = [float(x) for x in a.qa_times.split(",")] if a.qa_times else None
    static_plate_swap(a.video, a.hero, mask_path, a.out, work_dir=work, boxes=boxes, crf=a.crf, preset=a.preset,
                      qa_dir=a.qa_dir, qa_times=times, grain=a.grain)


if __name__ == "__main__":
    main()
