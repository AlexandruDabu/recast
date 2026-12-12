"""Stage 8 (after merge): per-frame tracks for MOVING moments (methods include 'ai-video').

1. fal-ai/sam-3/video-rle with a short noun-phrase prompt -> per-frame normalized [cx,cy,w,h] (rle '' = not found).
2. Interior gaps (object briefly lost) filled with OpenCV CSRT seeded from the last good box. No extrapolation
   before the first / after the last SAM detection (that's where the object is gone or mostly hidden).
3. -> Moment.track = [{t,x,y,w,h}] (normalized, top-left origin), every frame; linked moments on the same object
   (e.g. the label on the bag) get the same track.
Raw SAM 3 responses are cached in analysis/sam3_<prompt>.json (also reused from projects/_tracks/)."""
import re
import shutil
from pathlib import Path

import cv2

from .. import media, storage
from ..config import FAL_KEY, FFMPEG, PROJECTS_DIR

SAM3 = "fal-ai/sam-3/video-rle"
# pre-paid SAM 3 runs dropped in by the orchestrator: (project, prompt) -> file
KNOWN_RAW = {("selly-intro", "chips bag"): PROJECTS_DIR / "_tracks" / "intro_chips_sam3.json"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40]


def _segment(pdir: Path, meta: dict, m: dict) -> tuple[Path, float]:
    """SAM 3 is billed per frame: run it only on the moment's range (+1 s margin), not the whole video.
    Returns (video, t0). Moments covering ~the whole video use source.mp4 directly."""
    dur = meta["duration"]
    a, b = max(0.0, m["start"] - 1.0), min(dur, m["end"] + 1.0)
    if b - a >= 0.9 * dur:
        return pdir / "source.mp4", 0.0
    fps = meta["fps"] or 25.0
    a = round(a * fps) / fps  # frame-aligned start
    seg = pdir / "analysis" / f"seg_{m['id']}_{a:.2f}_{b:.2f}.mp4"
    if not seg.exists():
        media.run([FFMPEG, "-y", "-v", "error", "-ss", f"{a:.3f}", "-i", str(pdir / "source.mp4"), "-t", f"{b - a:.3f}",
                   "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(seg)])
    return seg, a


def sam3_raw(pdir: Path, pid: str, prompt: str, video: Path, log) -> dict:
    tag = "" if video.name == "source.mp4" else "_" + video.stem
    cache = pdir / "analysis" / f"sam3_{_slug(prompt)}{tag}.json"
    raw = storage.read_json(cache)
    if raw and raw.get("boxes"):
        log(f"track: SAM 3 '{prompt}' cached")
        return raw
    known = KNOWN_RAW.get((pid, prompt)) if not tag else None
    if known and known.exists():
        shutil.copyfile(known, cache)
        log(f"track: SAM 3 '{prompt}' reused from {known.parent.name}/{known.name}")
        return storage.read_json(cache)
    if not FAL_KEY:
        raise RuntimeError("FAL_KEY missing")
    import fal_client
    log(f"track: running SAM 3 video on {video.name} ('{prompt}')")
    url = fal_client.upload_file(str(video))
    raw = fal_client.subscribe(SAM3, arguments={"video_url": url, "prompt": prompt, "detection_threshold": 0.4},
                               with_logs=False)
    storage.write_json(cache, raw)
    return raw


def fill_track(video: Path, raw: dict, fps: float, W: int, H: int, log, t0: float = 0.0) -> list[dict]:
    boxes = raw.get("boxes") or []
    rle = raw.get("rle") or [""] * len(boxes)
    good = {i: b for i, (b, r) in enumerate(zip(boxes, rle)) if r and b and len(b) == 4 and b[2] > 0 and b[3] > 0}
    if not good:
        return []
    first, last = min(good), max(good)
    gaps = [i for i in range(first, last + 1) if i not in good]
    filled: dict[int, list[float]] = {}
    if gaps:
        gapset = set(gaps)
        scale = 960 / W
        cap = cv2.VideoCapture(str(video))
        tracker, i, prev = None, 0, None
        while cap.grab():
            if i > last:
                break
            if i in gapset or (i + 1) in gapset:
                ok, fr = cap.retrieve()
                if ok:
                    small = cv2.resize(fr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                    if i in gapset:
                        if tracker is None and prev is not None:
                            pb = good.get(i - 1) or filled.get(i - 1)
                            if pb:
                                cx, cy, w, h = pb
                                bx = (int((cx - w / 2) * W * scale), int((cy - h / 2) * H * scale),
                                      max(4, int(w * W * scale)), max(4, int(h * H * scale)))
                                tracker = cv2.TrackerCSRT.create()
                                tracker.init(prev, bx)
                        if tracker is not None:
                            ok2, (x, y, w, h) = tracker.update(small)
                            if ok2 and w > 0 and h > 0:
                                filled[i] = [(x + w / 2) / (W * scale), (y + h / 2) / (H * scale), w / (W * scale), h / (H * scale)]
                    else:
                        tracker = None
                    prev = small
            else:
                tracker = None
            i += 1
        cap.release()
        log(f"track: SAM 3 found {len(good)} frames; CSRT filled {len(filled)}/{len(gaps)} gap frames")
    out = []
    for i in range(first, last + 1):
        b = good.get(i) or filled.get(i)
        if not b:
            continue
        cx, cy, w, h = b
        x, y = max(0.0, cx - w / 2), max(0.0, cy - h / 2)
        w, h = min(w, 1 - x), min(h, 1 - y)
        out.append({"t": round(t0 + i / fps, 2), "x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)})
    return out


def _prompt_for(m: dict) -> str:
    if m.get("_trackPrompt"):
        return m["_trackPrompt"]
    t = m["title"].lower()
    for noun in ("bag", "bottle", "can", "box", "phone", "jar", "cup", "pack", "package", "carton", "tube", "bar"):
        if re.search(rf"\b{noun}\b", t):
            words = re.findall(r"[a-z]+", t)
            k = words.index(noun) if noun in words else len(words) - 1
            return " ".join(w for w in words[max(0, k - 1):k + 1] if w not in ("handheld", "deluxe", "the"))
    return re.sub(r"\b(handheld|held|deluxe)\b", "", t).strip() or "product"


def _parent_track(pid: str, m: dict, meta: dict, log) -> list[dict] | None:
    """A cut of another project (project.clipOf = {project, offset}) reuses that project's track (shifted), so the
    10 s demo cuts need no SAM 3 call."""
    p = storage.load_project(pid) or {}
    c = p.get("clipOf")
    if not c:
        return None
    parent = storage.load_project(c["project"]) or {}
    off, dur = float(c["offset"]), meta["duration"]
    best, best_n = None, 0
    for pm in parent.get("moments", []):
        if pm.get("lane") != m["lane"] or not pm.get("track"):
            continue
        keys = [{**k, "t": round(k["t"] - off, 3)} for k in pm["track"] if off - 1e-3 <= k["t"] <= off + dur + 1e-3]
        if len(keys) > best_n:
            best, best_n = (pm["id"], keys), len(keys)
    if not best:
        return None
    log(f"track: {m['id']} reuses {c['project']}/{best[0]} ({best_n} keys, shifted by -{off:.2f}s)")
    return best[1]


def add_tracks(pdir: Path, pid: str, meta: dict, moments: list[dict], log) -> int:
    moving = [m for m in moments if "ai-video" in m.get("methods", []) and m["lane"] in ("product", "screen")]
    by_id = {m["id"]: m for m in moments}
    n = 0
    for m in moving:
        prompt = _prompt_for(m)
        inherited = _parent_track(pid, m, meta, log)
        if inherited:
            m["track"] = inherited
            m["start"] = round(min(m["start"], inherited[0]["t"]), 2)
            m["end"] = round(min(meta["duration"], max(m["end"], inherited[-1]["t"] + 1.0 / meta["fps"])), 2)
            n += 1
            for lid in m.get("links", []):
                lm = by_id.get(lid)
                if lm and lm["lane"] == "logo" and "ai-video" in lm.get("methods", []) and "track" not in lm:
                    lm["track"], lm["start"], lm["end"] = inherited, m["start"], m["end"]
                    n += 1
            continue
        if (storage.load_project(pid) or {}).get("clipOf"):
            log(f"track: {m['id']}: no matching track in the parent project; skipping SAM 3 for a demo cut")
            continue
        try:
            video, t0 = _segment(pdir, meta, m)
            raw = sam3_raw(pdir, pid, prompt, video, log)
            track = fill_track(video, raw, meta["fps"], meta["width"], meta["height"], log, t0=t0)
        except Exception as e:  # noqa: BLE001
            log(f"track: {m['id']} failed ({type(e).__name__}: {str(e)[:120]})")
            continue
        if not track:
            log(f"track: SAM 3 found nothing for '{prompt}'")
            continue
        m["track"] = track
        # the track is frame-accurate: widen the moment to cover it
        m["start"] = round(min(m["start"], track[0]["t"]), 2)
        m["end"] = round(min(meta["duration"], max(m["end"], track[-1]["t"] + 1.0 / meta["fps"])), 2)
        n += 1
        log(f"track: {m['id']} '{prompt}' {len(track)} keys {track[0]['t']:.2f}-{track[-1]['t']:.2f}s")
        for lid in m.get("links", []):  # the label/logo on the same moving object
            lm = by_id.get(lid)
            if lm and lm["lane"] == "logo" and "ai-video" in lm.get("methods", []) and "track" not in lm:
                lm["track"] = track
                lm["start"], lm["end"] = m["start"], m["end"]
                n += 1
                log(f"track: {lid} shares the {m['id']} track")
    for m in moments:
        m.pop("_trackPrompt", None)
    return n
