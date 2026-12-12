"""Stage 3: shot boundaries (PySceneDetect) + camera-motion check per shot.

Camera motion = dominant (RANSAC) similarity transform of ORB features between samples
and the shot's first sample. The person moves, but the background has most features,
so the dominant motion is the camera's. Locked shot -> "static" method is viable."""
from pathlib import Path

import cv2
import numpy as np
from scenedetect import AdaptiveDetector, detect

from .. import storage


def _dominant_motion(a: np.ndarray, b: np.ndarray, orb) -> tuple[float, float, float] | None:
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    if len(m) < 20:
        return None
    pa = np.float32([ka[x.queryIdx].pt for x in m])
    pb = np.float32([kb[x.trainIdx].pt for x in m])
    M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=1.5)
    if M is None:
        return None
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    return float(M[0, 2]), float(M[1, 2]), scale


def detect_shots(video: Path, meta: dict, log) -> list[dict]:
    scenes = detect(str(video), AdaptiveDetector(), start_in_scene=True)
    shots = [{"start": round(s.get_seconds(), 3), "end": round(e.get_seconds(), 3)} for s, e in scenes]
    if not shots:
        shots = [{"start": 0.0, "end": meta["duration"]}]
    shots[-1]["end"] = max(shots[-1]["end"], meta["duration"])
    log(f"{len(shots)} shot(s)")
    return shots


def _sample_gray(video: Path, fps: float, step: float, W: int) -> dict[int, np.ndarray]:
    """Sequential decode (grab/retrieve) of one frame every `step` seconds -> {frame_idx: gray}."""
    cap = cv2.VideoCapture(str(video))
    every = max(1, int(round(step * fps)))
    out, i = {}, 0
    while cap.grab():
        if i % every == 1 or every == 1:
            ok, fr = cap.retrieve()
            if ok:
                out[i] = cv2.cvtColor(cv2.resize(fr, (W, int(fr.shape[0] * W / fr.shape[1]))), cv2.COLOR_BGR2GRAY)
        i += 1
    cap.release()
    return out


def camera_motion(video: Path, shots: list[dict], meta: dict, step: float = 0.5) -> None:
    fps = meta["fps"] or 25.0
    W = 640
    sc = meta["width"] / W  # px at analysis scale -> px at source scale
    orb = cv2.ORB_create(1500)
    samples = _sample_gray(video, fps, step, W)
    for shot in shots:
        idxs = [i for i in sorted(samples) if shot["start"] <= i / fps < shot["end"]]
        ref = None
        drifts, steps_, scales = [], [], []
        prev = None
        for i in idxs:
            g = samples[i]
            if ref is None:
                ref = g
            else:
                mo = _dominant_motion(ref, g, orb)
                if mo:
                    drifts.append(np.hypot(mo[0], mo[1]) * sc)
                    scales.append(abs(mo[2] - 1.0))
            if prev is not None:
                mo = _dominant_motion(prev, g, orb)
                if mo:
                    steps_.append(np.hypot(mo[0], mo[1]) * sc)
            prev = g
        max_drift = float(max(drifts) if drifts else 0.0)
        max_scale = float(max(scales) if scales else 0.0)
        med_step = float(np.median(steps_) if steps_ else 0.0)
        if max_drift < 3.0 and max_scale < 0.003:
            cam = "locked"
        elif med_step < 4.0 and max_drift < 25:
            cam = "slight-drift"
        else:
            cam = "moving"
        shot.update({"camera": cam, "maxDriftPx": round(max_drift, 2), "maxScaleDelta": round(max_scale, 4),
                     "medianStepPx": round(med_step, 2)})


def analyze_shots(pdir: Path, meta: dict, log) -> list[dict]:
    video = pdir / "source.mp4"
    shots = detect_shots(video, meta, log)
    camera_motion(video, shots, meta)
    for i, s in enumerate(shots):
        s["id"] = f"S{i}"
        log(f"shot {s['id']} {s['start']:.2f}-{s['end']:.2f}s camera={s['camera']} (drift {s['maxDriftPx']}px)")
    storage.write_json(pdir / "analysis" / "shots.json", shots)
    return shots
