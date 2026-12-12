"""Pixel check for static inventory items: per sampled frame, compare the item's box against the
shot's clean plate. Big differences = occluded (hand/arm in front) or moved/picked up."""
from pathlib import Path

import cv2
import numpy as np


def _intervals(ts: list[float], gap: float = 1.6) -> list[list[float]]:
    out: list[list[float]] = []
    for t in sorted(ts):
        if out and t - out[-1][1] <= gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [[round(a - 0.5, 2), round(b + 0.5, 2)] for a, b in out]


def item_stability(pdir: Path, inventories: dict, frames: list[dict]) -> dict:
    """-> {shot_id: {item_id: {"changed": [[t0,t1],...], "diff_med": float}}}"""
    res: dict = {}
    for sid, inv in inventories.items():
        plate = cv2.imread(str(pdir / f"analysis/plate_{sid}.jpg"))
        if plate is None:
            continue
        pg = cv2.GaussianBlur(cv2.cvtColor(plate, cv2.COLOR_BGR2GRAY), (5, 5), 0).astype(np.float32)
        H, W = pg.shape
        fs = [f for f in frames if f["shot"] == sid]
        grays = {}
        for f in fs:
            im = cv2.imread(str(pdir / f["file"]))
            if im is None or im.shape[:2] != (H, W):
                continue
            grays[f["t"]] = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (5, 5), 0).astype(np.float32)
        out = {}
        for it in inv["items"]:
            n = it["norm"]
            x1, y1 = int(n["x"] * W), int(n["y"] * H)
            x2, y2 = max(x1 + 2, int((n["x"] + n["w"]) * W)), max(y1 + 2, int((n["y"] + n["h"]) * H))
            ref = pg[y1:y2, x1:x2]
            diffs = {t: float(np.mean(np.abs(g[y1:y2, x1:x2] - ref) > 18)) for t, g in grays.items()}
            if not diffs:
                continue
            changed = [t for t, d in diffs.items() if d > 0.06]  # >6% of the box pixels differ
            out[it["id"]] = {"changed": _intervals(changed),
                             "diff_med": round(float(np.median(list(diffs.values()))), 3)}
        res[sid] = out
    return res
