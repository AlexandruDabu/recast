"""Loose pieces of the OLD product outside its package (a purple Blue Chip in his free hand) -> the new product's colour.

Kling repaints only inside the package mask, so a chip held in the other hand keeps the old colour. After the
repaint, per frame of the window: old-chip-coloured blobs (magenta-brown: R-2G+B > 0, R > G, R > B, dark) outside
the (dilated) package mask that touch skin (held in a hand) are tracked by centroid continuity, cut to a disc
around their thickest point, grown a few px into chip-coloured rim pixels, and recoloured in Lab to the new
product's chip colour (sampled from golden/warm pixels of the repainted package, else a golden default) with a
motion-scaled feather. Generalised from the orchestrator's projects/_showcase/intro/fix_chip.py.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import os

import numpy as np

DEFAULT_LAB = (158.0, 140.0, 158.0)  # golden kettle chip (OpenCV Lab 0-255)
DISC, OPEN_K, RIM = 2.0, 9, 6


def _skin(bgr: np.ndarray) -> np.ndarray:
    ycc = cv2.cvtColor(bgr, cv2.COLOR_BGR2YCrCb)
    return ((ycc[..., 1] >= 135) & (ycc[..., 1] <= 180) & (ycc[..., 2] >= 85) & (ycc[..., 2] <= 135)
            & (ycc[..., 0] > 60)).astype(np.uint8)


def _candidates(bgr: np.ndarray) -> np.ndarray:
    f = bgr.astype(np.int16)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    v = f.max(2)
    magenta = (r - 2 * g + b) > 0.05 * v
    return ((v >= 24) & (v <= 92) & (r >= g + 3) & (r >= b + 8) & magenta).astype(np.uint8)


def chip_mask(bgr: np.ndarray, pkg: np.ndarray, prev: tuple | None) -> tuple[np.ndarray | None, tuple | None]:
    """Mask of the loose old-product piece (or None) + its centre."""
    cand = _candidates(bgr)
    cand[cv2.dilate(pkg, np.ones((31, 31), np.uint8)) > 0] = 0
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    skin = cv2.dilate(_skin(bgr), np.ones((25, 25), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(cand, 8)
    best, bscore = None, -1e9
    for k in range(1, n):
        area = st[k, cv2.CC_STAT_AREA]
        if area < 120 or area > 6000:
            continue
        comp = lab == k
        touch = float(skin[comp].mean())
        if prev is None and touch < 0.15:
            continue  # without a known centre the piece must be held in a hand
        d = np.hypot(cen[k][0] - prev[0], cen[k][1] - prev[1]) if prev is not None else 0.0
        if prev is not None and d > 140:
            continue
        score = area * (0.5 + touch) - 5 * d
        if score > bscore:
            best, bscore = k, score
    if best is None:
        return None, prev
    comp = (lab == best).astype(np.uint8) * 255
    comp = cv2.morphologyEx(comp, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    dt = cv2.distanceTransform(comp, cv2.DIST_L2, 5)
    _, rmax, _, (px, py) = cv2.minMaxLoc(dt)
    if rmax < 6:
        return None, prev
    disc = np.zeros_like(comp)
    cv2.circle(disc, (int(px), int(py)), int(rmax * DISC), 255, -1)
    comp = cv2.bitwise_and(comp, disc)
    comp = cv2.morphologyEx(comp, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (OPEN_K, OPEN_K)))
    if comp.max() == 0:
        return None, prev
    f = bgr.astype(np.int16)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    v = f.max(2)
    loose = ((v >= 14) & (v <= 110) & (r >= b + 2) & ((r - 2 * g + b) > 0.02 * v)).astype(np.uint8) * 255
    ring = cv2.dilate(comp, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * RIM + 1, 2 * RIM + 1)))
    comp = cv2.bitwise_or(comp, cv2.bitwise_and(ring, loose))
    cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(comp, cnts, -1, 255, -1)
    return comp, (px, py)


def target_colour(bgr: np.ndarray, pkg: np.ndarray) -> tuple[float, float, float]:
    """The new product's chip colour: warm golden pixels on the repainted package (median Lab), else default."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gold = (pkg > 0) & (hsv[..., 0] >= 10) & (hsv[..., 0] <= 30) & (hsv[..., 1] >= 70) & (hsv[..., 2] >= 130)
    if gold.sum() < 400:
        return DEFAULT_LAB
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[gold].astype(np.float32)
    return tuple(float(x) for x in np.median(lab, 0))


def recolour(bgr: np.ndarray, m: np.ndarray, tgt: tuple, speed: float = 0.0) -> np.ndarray:
    alpha = cv2.GaussianBlur(m, (0, 0), 1.1 + min(speed, 40.0) * 0.12).astype(np.float32) / 255.0
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    sel = m > 0
    L = lab[..., 0]
    lm, ls = L[sel].mean(), max(L[sel].std(), 4.0)
    k = min(30.0 / ls, 3.2)
    new = lab.copy()
    new[..., 0] = np.clip(tgt[0] + (L - lm) * k, 0, 255)
    new[..., 1] = tgt[1] + (lab[..., 1] - lab[..., 1][sel].mean()) * 0.4
    new[..., 2] = tgt[2] + (lab[..., 2] - lab[..., 2][sel].mean()) * 0.4
    out = cv2.cvtColor(np.clip(new, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR).astype(np.float32)
    a = alpha[..., None]
    return (bgr.astype(np.float32) * (1 - a) + out * a).round().astype(np.uint8)


def _face_zone(bgr: np.ndarray) -> tuple | None:
    """Head box (face + hair above it): lips and dark-brown hair share the old purple-brown colour and move."""
    from .speech import face_landmarks
    small = cv2.resize(bgr, (bgr.shape[1] // 2, bgr.shape[0] // 2), interpolation=cv2.INTER_AREA)
    lm = face_landmarks(cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
    if lm is None:
        return None
    x, y, w, h = (2 * v for v in lm["bbox"])
    return x - 0.3 * w, y - 0.8 * h, x + 1.3 * w, y + 1.15 * h


def _components(bgr: np.ndarray, pkg: np.ndarray) -> list[dict]:
    cand = _candidates(bgr)
    cand[cv2.dilate(pkg, np.ones((31, 31), np.uint8)) > 0] = 0
    fz = _face_zone(bgr)
    if fz is not None:
        x0, y0, x1, y1 = (int(round(v)) for v in fz)
        cand[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 0
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    f = bgr.astype(np.float32)
    mg = (f[..., 2] - 2 * f[..., 1] + f[..., 0]) / (f.max(2) + 1)
    n, lab, st, cen = cv2.connectedComponentsWithStats(cand, 8)
    out = []
    for k in range(1, n):
        a = st[k, cv2.CC_STAT_AREA]
        if 300 <= a <= 6000:
            comp = lab == k
            out.append({"c": cen[k].copy(), "a": int(a), "mg": float(mg[comp].mean())})
    return out


def find_piece_track(frames_bgr_pkg, max_link: float = 140.0) -> dict[int, tuple]:
    """Link old-colour blobs over the frames; the loose piece is the blob track that MOVES (desk items and
    background don't) and is strongly magenta. Returns {frame: centre}."""
    tracks: list[dict] = []
    for i, (bgr, pkg) in frames_bgr_pkg:
        comps = _components(bgr, pkg)
        used = set()
        for tr in tracks:
            li = max(tr["pts"])
            if not 0 < i - li <= 2:
                continue
            best, bd = None, max_link
            for j, c in enumerate(comps):
                d = float(np.hypot(*(c["c"] - tr["pts"][li])))
                if j not in used and d < bd and 0.33 < c["a"] / tr["a"] < 3:
                    best, bd = j, d
            if best is not None:
                used.add(best)
                tr["pts"][i] = comps[best]["c"]
                tr["a"] = comps[best]["a"]
                tr["mg"].append(comps[best]["mg"])
        for j, c in enumerate(comps):
            if j not in used:
                tracks.append({"pts": {i: c["c"]}, "a": c["a"], "mg": [c["mg"]]})
    def moving_part(pts: dict) -> list[int]:
        # a piece that stops moving has been handed off to something static (the linker jumped onto a desk item
        # that shares its colour): end the track at the first 5-frame static run (all within 10 px) that starts
        # after it has moved >= 40 px. (A piece held still at the start is still the piece.)
        ks = sorted(pts)
        P = np.array([pts[k] for k in ks])
        moved = False
        for s_ in range(len(ks)):
            moved = moved or float(np.hypot(*(P[s_] - P[0]))) >= 40
            if moved and s_ + 5 <= len(ks) and s_ >= 5:
                w = P[s_:s_ + 5]
                if float(np.linalg.norm(w - np.median(w, 0), axis=1).max()) < 10:
                    return ks[:s_]
        return ks

    def moving_stats(t: dict):
        ks = moving_part(t["pts"])
        P = np.array([t["pts"][k] for k in ks])
        if len(ks) < 5:
            return ks, 0.0, 0.0
        return (ks, float(np.linalg.norm(P - P[0], axis=1).max()),
                float(np.median(np.linalg.norm(np.diff(P, axis=0), axis=1))))

    # candidates: tracks that MOVE every frame. A held piece moves every frame (median step ~20 px on
    # selly-intro); desk items the linker hops between have a median step ~0 even when the hops add up.
    cands = []
    for tr in tracks:
        if len(tr["pts"]) < 8:
            continue
        ks, motion, step = moving_stats(tr)
        if motion < 40 or step < 8 or len(ks) < 8:
            continue
        sc = step * len(ks) * max(0.0, float(np.mean(tr["mg"][:len(ks)])))
        cands.append((sc, id(tr), tr, ks, step))
    cands.sort(key=lambda c: -c[0])
    if os.environ.get("RECAST_LOOSE_DEBUG"):
        print("loose candidates (score, first, last, step, n):",
              [(round(c[0], 1), c[3][0], c[3][-1], round(c[4], 1), len(c[3])) for c in cands[:8]], flush=True)
    if not cands:
        return {}
    # The piece can be picked up more than once (selly-intro: frames 0-27 and 101-138): keep every candidate that
    # scores >= 60 % of the best and does not overlap a piece already taken. Weaker movers (hand shadows, the
    # edge of the pack) score ~1/3 of a real piece.
    pts: dict = {}
    taken: set = set()
    for sc, _, tr, ks, _ in cands:
        if sc < 0.6 * cands[0][0] or id(tr) in taken or any(k in pts for k in ks):
            continue
        taken.add(id(tr))
        base = {i: tr["pts"][i] for i in ks}
        pts.update(base)
        # the piece often splits into 2 blobs (finger across it) or the linker loses it for a frame: add the
        # other MOVING tracks that run next to it (<= 100 px at a shared / adjacent frame). One pass against
        # this track only: chaining would walk onto desk items.
        for t in tracks:
            if id(t) in taken or len(t["pts"]) < 5:
                continue
            ks2, motion2, step2 = moving_stats(t)
            if len(ks2) < 5 or motion2 < 40 or step2 < 8:
                continue
            if any(float(np.hypot(*(t["pts"][k] - base[k + d]))) <= 100
                   for k in ks2 for d in (0, -1, 1) if k + d in base):
                taken.add(id(t))
                for k in ks2:
                    pts.setdefault(k, t["pts"][k])
    return {i: tuple(pts[i]) for i in sorted(pts)}


def fix_loose_pieces(video: Path, out: Path, pkg_mask, f_first: int, n: int, *, crf: float | None = None,
                     progress=print) -> dict:
    """video: full clip after the repaint; pkg_mask(i) -> uint8 mask of the package at clip frame i (or None).
    Frames [f_first, f_first+n) are searched for a moving old-colour piece; only its track is recoloured."""
    from .video import YuvWriter, iter_yuv, probe, rgb_to_yuv420, x264_settings, yuv420_to_rgb
    info = probe(video)
    W, H = info["width"], info["height"]
    n = min(n, info["nb_frames"] - f_first)

    def frames():
        for i, pl in enumerate(iter_yuv(video, W, H, f_first, n)):
            pk = pkg_mask(f_first + i)
            yield f_first + i, (cv2.cvtColor(yuv420_to_rgb(*[p.copy() for p in pl]), cv2.COLOR_RGB2BGR),
                                np.zeros((H, W), np.uint8) if pk is None else pk)
    track = find_piece_track(frames())
    if not track:
        progress("loose pieces: no moving old-colour piece found")
        return {"frames": None, "n": 0}
    lo, hi = min(track), max(track)
    w = YuvWriter(out, info, audio_from=video if info["has_audio"] else None, crf=crf, x264=x264_settings(video))
    hit, tgt, prev = [], None, None
    for i, pl in enumerate(iter_yuv(video, W, H)):
        near = [k for k in (i, i - 1, i + 1, i - 2, i + 2) if k in track]
        if not lo <= i <= hi or not near:
            w.write(*pl)
            prev = None if not near else prev
            continue
        bgr = cv2.cvtColor(yuv420_to_rgb(*[p.copy() for p in pl]), cv2.COLOR_RGB2BGR)
        pkg = pkg_mask(i)
        pkg = np.zeros((H, W), np.uint8) if pkg is None else pkg
        if tgt is None and pkg.sum() > 2000:
            tgt = target_colour(bgr, pkg)
        c = track[i] if i in track else (prev if prev is not None else track[near[0]])
        m, p2 = chip_mask(bgr, pkg, c) if c is not None else (None, None)
        if m is None:
            w.write(*pl)
            continue
        speed = float(np.hypot(p2[0] - prev[0], p2[1] - prev[1])) if prev is not None else 0.0
        g = recolour(bgr, m, tgt or DEFAULT_LAB, speed)
        prev = p2
        hit.append(i)
        w.write(*rgb_to_yuv420(cv2.cvtColor(g, cv2.COLOR_BGR2RGB)))
    w.close()
    res = {"frames": [hit[0], hit[-1]] if hit else None, "n": len(hit),
           "target_lab": [round(x, 1) for x in (tgt or DEFAULT_LAB)]}
    progress(f"loose pieces: recoloured {len(hit)} frame(s)" + (f" ({hit[0]}-{hit[-1]})" if hit else "")
             + f" to Lab {res['target_lab']}")
    return res
