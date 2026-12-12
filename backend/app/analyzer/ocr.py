"""Stage 5: Apple Vision OCR (VNRecognizeTextRequest, accurate, ro-RO + en-US) on sampled
frames -> per-frame text + normalized top-left boxes, plus cross-frame "tracks"
(same text at ~same place) with first/last seen time."""
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import objc
import Quartz
import Vision
from Foundation import NSURL

from .. import storage

# resolve pyobjc lazy symbols once, up front (lazy lookup is not thread-safe)
_SRC_URL = Quartz.CGImageSourceCreateWithURL
_SRC_IMG = Quartz.CGImageSourceCreateImageAtIndex
_REQ = Vision.VNRecognizeTextRequest
_HANDLER = Vision.VNImageRequestHandler
_ACCURATE = Vision.VNRequestTextRecognitionLevelAccurate


def ocr_image(path: Path) -> list[dict]:
    with objc.autorelease_pool():
        url = NSURL.fileURLWithPath_(str(path))
        src = _SRC_URL(url, None)
        img = _SRC_IMG(src, 0, None) if src else None
        if img is None:
            return []
        req = _REQ.alloc().init()
        req.setRecognitionLevel_(_ACCURATE)
        req.setRecognitionLanguages_(["ro-RO", "en-US"])
        req.setUsesLanguageCorrection_(True)
        req.setMinimumTextHeight_(0.008)
        handler = _HANDLER.alloc().initWithCGImage_options_(img, None)
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            return []
        out = []
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            c = cands[0]
            bb = obs.boundingBox()  # normalized, origin bottom-left
            x, y, w, h = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
            out.append({
                "text": str(c.string()),
                "conf": round(float(c.confidence()), 3),
                "x": round(x, 4), "y": round(1.0 - y - h, 4), "w": round(w, 4), "h": round(h, 4),
            })
        return out


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def build_tracks(per_frame: list[dict], tol: float = 0.03) -> list[dict]:
    """Group identical text at ~the same place across frames."""
    tracks: list[dict] = []
    for fr in per_frame:
        for it in fr["items"]:
            key = _norm(it["text"])
            if not key:
                continue
            cx, cy = it["x"] + it["w"] / 2, it["y"] + it["h"] / 2
            tr = next((t for t in tracks if t["key"] == key and abs(t["cx"] - cx) < tol and abs(t["cy"] - cy) < tol), None)
            if tr is None:
                tr = {"key": key, "text": it["text"], "cx": cx, "cy": cy, "first": fr["t"], "last": fr["t"],
                      "n": 0, "boxes": [], "conf": 0.0}
                tracks.append(tr)
            tr["last"] = fr["t"]
            tr["n"] += 1
            tr["conf"] = max(tr["conf"], it["conf"])
            tr["boxes"].append((it["x"], it["y"], it["w"], it["h"]))
    out = []
    nframes = max(1, len(per_frame))
    for t in tracks:
        xs, ys, ws, hs = zip(*t["boxes"])
        med = lambda v: sorted(v)[len(v) // 2]  # noqa: E731
        out.append({
            "text": t["text"], "first": t["first"], "last": t["last"], "frames": t["n"],
            "presence": round(t["n"] / nframes, 2), "conf": round(t["conf"], 2),
            "box": {"x": round(med(xs), 4), "y": round(med(ys), 4), "w": round(med(ws), 4), "h": round(med(hs), 4)},
        })
    out.sort(key=lambda t: (-t["frames"], t["first"]))
    return out


def run_ocr(pdir: Path, frames: list[dict], log) -> dict:
    def one(fr):
        return {"t": fr["t"], "file": fr["file"], "items": ocr_image(pdir / fr["file"])}

    with ThreadPoolExecutor(max_workers=4) as ex:
        per_frame = list(ex.map(one, frames))
    plates = {}
    for shot in storage.read_json(pdir / "analysis" / "shots.json", []):
        if shot.get("plate"):
            plates[shot["id"]] = ocr_image(pdir / shot["plate"])
    tracks = build_tracks(per_frame)
    data = {"frames": per_frame, "tracks": tracks, "plates": plates}
    storage.write_json(pdir / "analysis" / "ocr.json", data)
    n = sum(len(f["items"]) for f in per_frame)
    log(f"OCR: {n} text boxes over {len(per_frame)} frames, {len(tracks)} distinct tracks")
    top = [t["text"] for t in tracks[:6]]
    if top:
        log("OCR top: " + " | ".join(top))
    return data
