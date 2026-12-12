"""Stage 4: sample analysis frames (~1 fps + shot starts) and a median "clean plate"
per locked shot (moving people average out, static set stays)."""
from pathlib import Path

import cv2
import numpy as np

from .. import storage


def sample_frames(pdir: Path, meta: dict, shots: list[dict], log, rate: float = 1.0) -> list[dict]:
    video = pdir / "source.mp4"
    fdir = pdir / "frames"
    fdir.mkdir(exist_ok=True)
    fps = meta["fps"] or 25.0
    nframes = int(meta["duration"] * fps)
    want: dict[int, str] = {}
    t = 0.5 / rate
    while t < meta["duration"] - 0.05:
        want[int(round(t * fps))] = "sample"
        t += 1.0 / rate
    for s in shots:
        want.setdefault(min(nframes - 1, int(round((s["start"] + 0.3) * fps))), "shot-start")

    # plates: 25 evenly spaced frames per shot, accumulated at half res
    plate_idx: dict[str, list[int]] = {}
    for s in shots:
        if s["end"] - s["start"] < 2.0:
            continue
        a, b = int(s["start"] * fps) + 2, int(s["end"] * fps) - 2
        plate_idx[s["id"]] = sorted(set(np.linspace(a, b, num=min(25, b - a), dtype=int).tolist()))
    plate_last = {ids[-1]: k for k, ids in plate_idx.items()}
    plate_frames: dict[str, list[np.ndarray]] = {k: [] for k in plate_idx}
    plate_lookup = {i: k for k, ids in plate_idx.items() for i in ids}

    # keep analysis images inside Claude's no-resize limits (long edge <= 1920 here)
    scale = min(1.0, 1920 / max(meta["width"], meta["height"]))

    def shrink(img):
        return img if scale >= 1.0 else cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    out = []
    cap = cv2.VideoCapture(str(video))
    i = 0
    while cap.grab():
        need_sample = i in want
        need_plate = i in plate_lookup
        if need_sample or need_plate:
            ok, fr = cap.retrieve()
            if ok:
                if need_sample:
                    tt = round(i / fps, 2)
                    name = f"f_{tt:08.2f}.jpg"
                    cv2.imwrite(str(fdir / name), shrink(fr), [cv2.IMWRITE_JPEG_QUALITY, 92])
                    shot = next((s["id"] for s in shots if s["start"] <= tt < s["end"]), shots[-1]["id"])
                    out.append({"t": tt, "file": f"frames/{name}", "shot": shot, "kind": want[i]})
                if need_plate:
                    plate_frames[plate_lookup[i]].append(shrink(fr))
        if i in plate_last:  # shot finished: median -> plate, free memory
            sid = plate_last[i]
            frs = plate_frames.pop(sid, [])
            if len(frs) >= 5:
                med = np.median(np.stack(frs), axis=0).astype(np.uint8)
                name = f"analysis/plate_{sid}.jpg"
                cv2.imwrite(str(pdir / name), med, [cv2.IMWRITE_JPEG_QUALITY, 94])
                next(s for s in shots if s["id"] == sid)["plate"] = name
        i += 1
    cap.release()
    out.sort(key=lambda f: f["t"])
    storage.write_json(fdir / "index.json", out)
    storage.write_json(pdir / "analysis" / "shots.json", shots)
    log(f"{len(out)} frames sampled, {sum(1 for s in shots if s.get('plate'))} clean plate(s)")
    return out
