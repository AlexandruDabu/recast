"""Replace a spoken line in a talking-head video: new audio spliced into the original soundtrack + lip sync.

    replace_speech(video, start, end, new_audio, out, lipsync=True) -> out

Audio (all intermediates in work_dir, each step cached on disk):
  1. source audio -> float wav; demucs (htdemucs) on a window around the line -> vocals; bg = mix - vocals
     (exact: bg + vocals == mix, so everything outside the crossfades is the original mix sample for sample)
  2. new line: trim silence, time-fit to the original speech span (pedalboard.time_stretch, <= 15%),
     EQ-match to the long-term spectrum of the original vocals, loudness-match (pyloudnorm), channel balance
  3. splice: cut points at the quietest instants of the original vocals near start/end, short raised-cosine
     crossfades: out = mix - w * vocals_orig + w * new   (room tone / music under the line stays original)
Video (lipsync=True):
  4. crop around the head for the window, send crop + vocals-only track to a fal lip-sync model (sync-3)
  5. composite ONLY the lower face (Apple Vision landmarks of source and result, hull, feathered) with a
     per-frame color offset and grain match, temporal ramps at the cut points; every other pixel is the source
  6. encode with source-matched x264 settings + AAC at the source bitrate
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import soundfile as sf

from . import REPO_ROOT, load_env
from .video import YuvWriter, aac_encoder, iter_yuv, probe, rgb_to_yuv420, x264_settings, yuv420_to_rgb

Progress = Callable[[float, str, str], None]
LIPSYNC_MODELS = ["fal-ai/sync-lipsync/v3", "fal-ai/sync-lipsync/v2/pro", "fal-ai/latentsync"]
CACHE = REPO_ROOT / "projects" / "_engine" / "lipsync_cache"


def _noop(*_a):
    pass


def _log(progress: Progress, frac: float, stage: str, line: str):
    print(f"[{stage} {100 * frac:.0f}%] {line}", flush=True)
    try:
        progress(frac, stage, line)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ audio io + analysis

def decode_audio(path: Path, sr: int, ch: int) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", str(ch), "-ar", str(sr),
                          "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, ch).copy()


def env_db(x: np.ndarray, sr: int, hop: float = 0.005, win: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
    """Short-time RMS level (dBFS) of a (n,) or (n,ch) signal, sampled every `hop` s. Returns (t, db)."""
    m = x.mean(1) if x.ndim == 2 else x
    k = max(1, int(win * sr))
    p = np.convolve(m.astype(np.float64) ** 2, np.ones(k) / k, mode="same")
    idx = np.arange(0, len(m), max(1, int(hop * sr)))
    return idx / sr, 10 * np.log10(p[idx] + 1e-12)


def _voiced_bounds(x: np.ndarray, sr: int, rel_db: float = 35.0) -> tuple[float, float]:
    t, d = env_db(x, sr)
    on = np.where(d > d.max() - rel_db)[0]
    if len(on) == 0:
        return 0.0, len(x) / sr
    return float(t[on[0]]), float(t[on[-1]])


def separate_vocals(mix: np.ndarray, sr: int, cache_wav: Path, progress: Progress = _noop) -> np.ndarray:
    """demucs htdemucs vocals stem for `mix` (n, ch). Cached as a float wav."""
    if cache_wav.exists():
        v, _ = sf.read(cache_wav, dtype="float32", always_2d=True)
        if len(v) == len(mix):
            return v
    import torch
    from demucs.apply import apply_model
    from demucs.audio import convert_audio
    from demucs.pretrained import get_model
    model = get_model("htdemucs")
    model.eval()
    x = torch.from_numpy(np.ascontiguousarray(mix.T))
    x = convert_audio(x, sr, model.samplerate, model.audio_channels)
    ref = x.mean(0)
    mu, sd = ref.mean(), ref.std() + 1e-8
    xn = (x - mu) / sd
    out = None
    for dev in (["mps"] if torch.backends.mps.is_available() else []) + ["cpu"]:
        try:
            with torch.no_grad():
                out = apply_model(model, xn[None], device=dev, shifts=1, split=True, overlap=0.25,
                                  progress=False)[0]
            break
        except Exception as e:  # noqa: BLE001 - some torch builds miss MPS ops; CPU is fine for seconds of audio
            _log(progress, 0.1, "separate", f"demucs on {dev} failed ({type(e).__name__}), retrying on cpu")
    if out is None:
        raise RuntimeError("demucs separation failed")
    voc = out[model.sources.index("vocals")] * sd + mu
    voc = convert_audio(voc.cpu(), model.samplerate, sr, mix.shape[1]).numpy().T
    voc = voc[: len(mix)]
    if len(voc) < len(mix):
        voc = np.pad(voc, ((0, len(mix) - len(voc)), (0, 0)))
    voc = voc.astype(np.float32)
    sf.write(cache_wav, voc, sr, subtype="FLOAT")
    return voc


def _ltas(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    from scipy.signal import welch
    m = x.mean(1) if x.ndim == 2 else x
    # only voiced 30 ms frames (speech, not pauses)
    t, d = env_db(m, sr, hop=0.03, win=0.03)
    keep = d > d.max() - 30
    hop = int(0.03 * sr)
    segs = [m[int(tt * sr): int(tt * sr) + hop] for tt, k in zip(t, keep) if k]
    v = np.concatenate(segs) if segs else m
    f, p = welch(v, sr, nperseg=4096)
    return f, p


def eq_match(new: np.ndarray, ref: np.ndarray, sr: int, max_db: float = 9.0) -> tuple[np.ndarray, dict]:
    """Shape `new` (n,) toward the smoothed long-term spectrum of `ref`. Linear-phase FIR."""
    from scipy.signal import fftconvolve, firwin2
    f, pr = _ltas(ref, sr)
    _, pn = _ltas(new, sr)
    g = 10 * np.log10((pr + 1e-14) / (pn + 1e-14))
    g -= np.median(g[(f > 300) & (f < 3000)])  # level is matched separately (LUFS)
    sm = np.empty_like(g)
    for i, fi in enumerate(f):  # 1/3-octave smoothing
        lo, hi = fi / 2 ** (1 / 6), fi * 2 ** (1 / 6)
        sel = (f >= lo) & (f <= hi)
        sm[i] = g[sel].mean() if sel.any() else g[i]
    sm = np.clip(sm, -max_db, max_db)
    taper = np.clip((f - 50) / 50, 0, 1) * np.clip((15500 - f) / 1500, 0, 1)
    sm *= taper
    gains = 10 ** (sm / 20)
    gains[0] = gains[1]
    fir = firwin2(2049, f, gains, fs=sr)
    y = fftconvolve(new, fir, mode="same").astype(np.float32)
    bands = {f"{int(b)}Hz": round(float(np.interp(b, f, sm)), 1) for b in (100, 250, 500, 1000, 2000, 4000, 8000, 12000)}
    return y, bands


def lufs(x: np.ndarray, sr: int) -> float:
    import pyloudnorm as pyln
    m = pyln.Meter(sr, block_size=min(0.4, len(x) / sr * 0.9))
    try:
        return float(m.integrated_loudness(x))
    except Exception:  # noqa: BLE001
        return float(np.mean(env_db(x, sr)[1]))


def _ramp(n: int, i0: float, i1: float) -> np.ndarray:
    """0 before i0, raised-cosine to 1 at i1."""
    idx = np.arange(n, dtype=np.float64)
    r = np.clip((idx - i0) / max(1.0, i1 - i0), 0, 1)
    return (0.5 - 0.5 * np.cos(np.pi * r)).astype(np.float32)


def build_audio(video: Path, start: float, end: float, new_audio: Path, work: Path, *, ctx: float = 3.0,
                xf: float = 0.03, room: float = 0.0, progress: Progress = _noop) -> dict:
    """Steps 1-3. Writes mix_out.wav (full length), voc_out.wav (vocals-only, full length), audio.json."""
    info = probe(video)
    sr = info.get("a_sample_rate") or 44100
    ch = info.get("a_channels") or 2
    mix = decode_audio(video, sr, ch)
    n = len(mix)
    w0, w1 = max(0, int((start - ctx) * sr)), min(n, int((end + ctx) * sr))
    win = mix[w0:w1]
    _log(progress, 0.05, "separate", f"demucs vocals for {w0 / sr:.2f}-{w1 / sr:.2f}s")
    voc_win = separate_vocals(win, sr, work / f"vocals_{w0}_{w1}.wav", progress)
    voc = np.zeros_like(mix)
    voc[w0:w1] = voc_win

    # cut points: quietest moment of the original vocals near start / end
    t, d = env_db(voc, sr, hop=0.002, win=0.02)

    def quietest(a, b):
        sel = (t >= a) & (t <= b)
        return float(t[sel][np.argmin(d[sel])]) if sel.any() else (a + b) / 2

    cut_l = quietest(start - 0.15, start + 0.08)
    cut_r = quietest(end - 0.08, end + 0.2)
    seg = voc[int(cut_l * sr): int(cut_r * sr)]
    v0, v1 = _voiced_bounds(seg, sr)
    v0, v1 = cut_l + v0, cut_l + v1

    # new line: mono, trimmed, fitted
    new = decode_audio(new_audio, sr, 1)[:, 0]
    a, b = _voiced_bounds(new, sr, rel_db=40)
    new = new[max(0, int((a - 0.03) * sr)): int((b + 0.08) * sr)]
    nd = len(new) / sr
    lead = 0.02
    v0 = max(v0, cut_l + xf / 2 + lead)
    avail = (cut_r - xf / 2 - 0.01) - v0
    span = v1 - v0
    target = nd
    if nd > avail:
        target = avail
    elif nd < 0.88 * span:
        target = 0.92 * span
    ratio = float(np.clip(target / nd, 1 / 1.15, 1.15))
    if abs(ratio - 1) > 0.01:
        import pedalboard
        new = pedalboard.time_stretch(new[None].astype(np.float32), sr, stretch_factor=1 / ratio,
                                      high_quality=True)[0]
    trimmed = 0.0
    if len(new) / sr > avail:  # still too long: start earlier, then trim with a fade as last resort
        v0 = max(cut_l + xf / 2 + 0.005, cut_r - xf / 2 - 0.01 - len(new) / sr)
        maxlen = int((cut_r - xf / 2 - 0.01 - v0) * sr)
        if len(new) > maxlen:
            trimmed = (len(new) - maxlen) / sr
            _log(progress, 0.2, "voice", f"WARNING new line is {trimmed:.2f}s too long for the slot even after "
                                        "15% speed-up; trimming the end (regenerate a shorter line)")
            k = int(0.04 * sr)
            new = new[:maxlen].copy()
            new[-k:] *= np.linspace(1, 0, k, dtype=np.float32)
    _log(progress, 0.2, "voice", f"new line {nd:.2f}s -> {len(new) / sr:.2f}s (x{ratio:.3f}); original speech "
                                f"{v0:.2f}-{v1:.2f}s, cuts {cut_l:.3f}/{cut_r:.3f}s")

    # match spectrum + loudness + channel balance to the original vocals of this line
    ref = voc[int(v0 * sr): int(v1 * sr)]
    new, bands = eq_match(new, ref, sr)
    if room > 0:
        import pedalboard
        new = pedalboard.Reverb(room_size=0.12, damping=0.7, wet_level=room, dry_level=1.0, width=0.0)(
            new[None], sr)[0]
    l_ref, l_new = lufs(ref, sr), lufs(np.repeat(new[:, None], ch, 1), sr)
    gain_db = float(np.clip(l_ref - l_new, -18, 18))
    new = new * 10 ** (gain_db / 20)
    rms_ch = np.sqrt((ref.astype(np.float64) ** 2).mean(0) + 1e-12)
    bal = rms_ch / rms_ch.mean()
    new_st = new[:, None] * bal[None, :].astype(np.float32)

    placed = np.zeros_like(mix)
    i0 = int(round(v0 * sr))
    placed[i0: i0 + len(new_st)] = new_st[: n - i0]
    wl = _ramp(n, (cut_l - xf / 2) * sr, (cut_l + xf / 2) * sr)
    wr = 1 - _ramp(n, (cut_r - xf / 2) * sr, (cut_r + xf / 2) * sr)
    w = (wl * wr)[:, None]
    out = mix - w * voc + w * placed
    voc_out = voc - w * voc + w * placed
    # the source master already peaks at 0 dBFS elsewhere: never rescale the whole track, only soft-limit the
    # new samples inside the replaced region if they would clip
    region = w[:, 0] > 0
    peak = float(np.abs(out[region]).max()) if region.any() else 0.0
    if peak > 0.98:
        seg_ = out[region]
        out[region] = np.where(np.abs(seg_) > 0.9, np.sign(seg_) * (0.9 + 0.1 * np.tanh((np.abs(seg_) - 0.9) / 0.1)), seg_)
    sf.write(work / "mix_out.wav", out.astype(np.float32), sr, subtype="FLOAT")
    sf.write(work / "voc_out.wav", voc_out.astype(np.float32), sr, subtype="FLOAT")

    # QA: residual original speech in the background under the new line (demucs bleed)
    bg = mix - voc
    s0, s1 = int(v0 * sr), int(v1 * sr)
    bg_speech = float(np.sqrt((bg[s0:s1] ** 2).mean() + 1e-12))
    pauses = np.concatenate([bg[max(0, w0): int((cut_l - 0.3) * sr)], bg[int((cut_r + 0.3) * sr): w1]])
    meta = {
        "sr": sr, "channels": ch, "start": start, "end": end, "cut_l": cut_l, "cut_r": cut_r,
        "orig_speech": [v0, v1], "new_dur_in": nd, "new_dur_out": len(new) / sr, "stretch": ratio, "trimmed_s": round(trimmed, 3),
        "eq_db": bands, "lufs_ref": round(l_ref, 2), "lufs_new_before_gain": round(l_new, 2),
        "gain_db": round(gain_db, 2), "channel_balance": [round(float(x), 3) for x in bal],
        "bg_under_line_db": round(20 * np.log10(bg_speech), 1),
        "voc_level_db": round(20 * np.log10(float(np.sqrt((ref ** 2).mean() + 1e-12))), 1),
        "peak_new_region": round(peak, 3), "xfade_ms": xf * 1000, "room": room,
    }
    if len(pauses) > sr // 4:
        meta["bg_in_pauses_db"] = round(20 * np.log10(float(np.sqrt((pauses ** 2).mean() + 1e-12))), 1)
    (work / "audio.json").write_text(json.dumps(meta, indent=1))
    _log(progress, 0.3, "voice", f"EQ {bands}; loudness {l_new:.1f} -> {l_ref:.1f} LUFS; "
                                f"bg under line {meta['bg_under_line_db']} dB vs pauses {meta.get('bg_in_pauses_db')} dB")
    return meta


# ------------------------------------------------------------------ face landmarks (Apple Vision)

_LM = ("faceContour", "outerLips", "innerLips", "nose", "noseCrest", "leftEye", "rightEye")


def face_landmarks(rgb: np.ndarray) -> dict | None:
    """Largest face: {"bbox": (x, y, w, h) px top-left, name: (k, 2) px} or None."""
    import objc
    import Vision
    from Foundation import NSData
    H, W = rgb.shape[:2]
    with objc.autorelease_pool():
        ok, buf = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_PNG_COMPRESSION, 1])
        data = NSData.dataWithBytes_length_(buf.tobytes(), len(buf))
        req = Vision.VNDetectFaceLandmarksRequest.alloc().init()
        h = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        ok, _ = h.performRequests_error_([req], None)
        res = list(req.results() or []) if ok else []
        if not res:
            return None
        f = max(res, key=lambda r: r.boundingBox().size.width * r.boundingBox().size.height)
        bb = f.boundingBox()
        bx, by, bw, bh = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
        out = {"bbox": (bx * W, (1 - by - bh) * H, bw * W, bh * H)}
        lm = f.landmarks()
        for name in _LM:
            r = getattr(lm, name)() if lm is not None else None
            if r is None:
                continue
            pts = r.normalizedPoints()
            out[name] = np.array([((bx + pts[i].x * bw) * W, (1 - (by + pts[i].y * bh)) * H)
                                  for i in range(r.pointCount())], np.float32)
        return out


def lower_face_points(lm: dict) -> np.ndarray | None:
    if lm is None or "faceContour" not in lm or "outerLips" not in lm:
        return None
    nose = lm.get("nose")
    y_cut = float(nose[:, 1].max()) if nose is not None else float(lm["outerLips"][:, 1].min()) - 0.1 * lm["bbox"][3]
    fc = lm["faceContour"]
    pts = [fc[fc[:, 1] >= y_cut - 0.02 * lm["bbox"][3]], lm["outerLips"]]
    if nose is not None:
        pts.append(nose[nose[:, 1] >= y_cut - 0.04 * lm["bbox"][3]])
    p = np.concatenate([q for q in pts if len(q)])
    return p if len(p) >= 3 else None


def lower_face_mask(shape, lms: list[dict | None], face_w: float, y_top: float) -> np.ndarray:
    """Feathered hull of the lower face (union over the given landmark sets) in crop coordinates."""
    H, W = shape
    m = np.zeros((H, W), np.uint8)
    for lm in lms:
        p = lower_face_points(lm)
        if p is not None:
            cv2.fillConvexPoly(m, cv2.convexHull(p.astype(np.int32)), 255)
    if not m.any():
        return m.astype(np.float32)
    d = max(3, int(0.07 * face_w))
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * d + 1, 2 * d + 1)))
    a = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), max(1.5, 0.045 * face_w))
    # never touch the eyes / upper nose: fade in below the nose bottom
    yy = np.arange(H, dtype=np.float32)[:, None]
    a *= np.clip((yy - y_top) / max(2.0, 0.06 * face_w), 0, 1)
    return a


# ------------------------------------------------------------------ fal lip sync

def _sha_file(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run_lipsync(video: Path, audio: Path, out: Path, key: str, model: str | None = None,
                progress: Progress = _noop) -> tuple[Path, str]:
    """fal lip-sync with fallbacks; result cached in projects/_engine/lipsync_cache/<model>_<key>.mp4."""
    import fal_client
    import httpx
    load_env()
    CACHE.mkdir(parents=True, exist_ok=True)
    models = [model] if model else LIPSYNC_MODELS
    for m in models:
        cp = CACHE / f"{m.replace('/', '_')}_{key}.mp4"
        if cp.exists():
            out.write_bytes(cp.read_bytes())
            _log(progress, 0.6, "lipsync", f"{m}: cached result")
            return out, m
    vurl = fal_client.upload_file(str(video))
    aurl = fal_client.upload_file(str(audio))
    last = None
    for m in models:
        try:
            _log(progress, 0.4, "lipsync", f"{m}: submitting ({video.stat().st_size / 1e6:.1f} MB crop)")
            t0 = time.time()
            res = fal_client.subscribe(m, arguments={"video_url": vurl, "audio_url": aurl, "sync_mode": "cut_off"},
                                       with_logs=False)
            url = res["video"]["url"]
            r = httpx.get(url, timeout=300, follow_redirects=True)
            r.raise_for_status()
            cp = CACHE / f"{m.replace('/', '_')}_{key}.mp4"
            cp.write_bytes(r.content)
            out.write_bytes(r.content)
            _log(progress, 0.6, "lipsync", f"{m}: done in {time.time() - t0:.0f}s")
            return out, m
        except Exception as e:  # noqa: BLE001
            last = e
            _log(progress, 0.4, "lipsync", f"{m} failed: {type(e).__name__}: {str(e)[:200]}")
    raise RuntimeError(f"all lip-sync models failed: {last}")


def _decode_rgb(path: Path, w: int, h: int) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={w}:{h}:flags=lanczos",
                          "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


# ------------------------------------------------------------------ main entry

def replace_speech(video: Path, start: float, end: float, new_audio: Path, out: Path, lipsync: bool = True, *,
                   work_dir: Path | None = None, progress: Progress | None = None, model: str | None = None,
                   pad: float = 0.4, crf: float | None = None, room: float = 0.0, qa_dir: Path | None = None) -> Path:
    progress = progress or _noop
    video, new_audio, out = Path(video), Path(new_audio), Path(out)
    work = Path(work_dir) if work_dir else out.parent / f"{out.stem}_work"
    work.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    W, H, fps = info["width"], info["height"], info["fps"]
    t_start = time.time()

    am = build_audio(video, start, end, new_audio, work, room=room, progress=progress)
    mix_wav = work / "mix_out.wav"
    qa: dict = {"audio": am}

    if not lipsync:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(mix_wav), "-map", "0:v:0",
                        "-map", "1:a:0", "-c:v", "copy", "-c:a", aac_encoder(), "-b:a",
                        f"{max(128, round((info.get('a_bitrate') or 192000) / 1000))}k",
                        "-movflags", "+faststart", str(out)], check=True)
        qa["av_offset_ms"] = av_offset_ms(out, mix_wav, am)
        (work / "qa.json").write_text(json.dumps(qa, indent=1))
        _log(progress, 1.0, "voice", f"voice replaced (video stream copied untouched) -> {out}")
        return out

    # ---- 4. crop + lip sync
    cut_l, cut_r = am["cut_l"], am["cut_r"]
    f0 = max(0, int(np.floor((cut_l - pad) * fps)))
    f1 = min(info["nb_frames"], int(np.ceil((cut_r + pad) * fps)))
    nF = f1 - f0
    _log(progress, 0.32, "face", f"tracking face in frames {f0}-{f1}")
    frames = [(Y.copy(), U.copy(), V.copy()) for Y, U, V in iter_yuv(video, W, H, start_frame=f0, n_frames=nF)]
    nF = len(frames)
    rgbs = [yuv420_to_rgb(*fr) for fr in frames]
    lms = [face_landmarks(r) for r in rgbs]
    ok = [l for l in lms if l is not None]
    if len(ok) < 0.8 * nF:
        raise RuntimeError(f"face found in only {len(ok)}/{nF} frames; lip sync needs a visible face")
    bbs = np.array([l["bbox"] for l in ok])
    fw = float(np.median(bbs[:, 2]))
    x0, y0 = bbs[:, 0].min(), bbs[:, 1].min()
    x1, y1 = (bbs[:, 0] + bbs[:, 2]).max(), (bbs[:, 1] + bbs[:, 3]).max()
    cx0 = int(max(0, x0 - 0.65 * fw)) // 16 * 16
    cy0 = int(max(0, y0 - 0.55 * fw)) // 16 * 16
    cx1 = min(W, int(np.ceil((x1 + 0.65 * fw) / 16)) * 16)
    cy1 = min(H, int(np.ceil((y1 + 0.75 * fw) / 16)) * 16)
    cw, chh = cx1 - cx0, cy1 - cy0
    crop_mp4 = work / "crop.mp4"
    voc_win = work / "voc_window.wav"
    sr = am["sr"]
    voc_full, _ = sf.read(work / "voc_out.wav", dtype="float32", always_2d=True)
    a0, a1 = int(round(f0 / fps * sr)), int(round((f0 + nF) / fps * sr))
    sf.write(voc_win, voc_full[a0:a1].mean(1), sr, subtype="PCM_16")
    h = hashlib.sha1()
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{cw}x{chh}",
                          "-r", f"{info['fps_num']}/{info['fps_den']}", "-i", "-", "-c:v", "libx264", "-preset", "medium",
                          "-crf", "10", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(crop_mp4)],
                         stdin=subprocess.PIPE)
    for r in rgbs:
        c = np.ascontiguousarray(r[cy0:cy1, cx0:cx1])
        h.update(c.tobytes())
        p.stdin.write(c.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("crop encode failed")
    h.update(open(voc_win, "rb").read())
    key = h.hexdigest()[:16]
    _log(progress, 0.38, "lipsync", f"crop {cw}x{chh} at ({cx0},{cy0}), {nF} frames, face {fw:.0f}px")
    raw_mp4, used = run_lipsync(crop_mp4, voc_win, work / "lipsync_raw.mp4", key, model, progress)
    res = _decode_rgb(raw_mp4, cw, chh)
    if abs(len(res) - nF) > 2:
        _log(progress, 0.62, "lipsync", f"result has {len(res)} frames vs {nF}; resampling by time")
    idx = np.clip(np.round(np.arange(nF) * len(res) / max(1, nF)).astype(int) if abs(len(res) - nF) > 2
                  else np.arange(nF), 0, len(res) - 1)

    # ---- 5. composite lower face
    _log(progress, 0.65, "composite", "compositing lower face (landmark hull, color + grain match)")
    t_fr = (f0 + np.arange(nF) + 0.5) / fps
    ramp_t = 0.06
    a_t = (np.clip((t_fr - (cut_l - ramp_t)) / (2 * ramp_t), 0, 1) * np.clip(((cut_r + ramp_t) - t_fr) / (2 * ramp_t), 0, 1))
    a_t = 0.5 - 0.5 * np.cos(np.pi * a_t)
    rng = np.random.default_rng(7)
    comp: list[tuple] = []
    offs, stats = [], []
    masks, lm_res = [], []
    for i in range(nF):
        src = rgbs[i][cy0:cy1, cx0:cx1]
        rr = res[idx[i]]
        lm_s = _shift(lms[i], cx0, cy0)
        lm_r = face_landmarks(rr)
        lm_res.append(lm_r)
        nose = (lm_s or lm_r or {}).get("nose")
        y_top = float(nose[:, 1].max()) - 0.02 * fw if nose is not None else 0.0
        A = lower_face_mask((chh, cw), [lm_s, lm_r], fw, y_top) * float(a_t[i])
        masks.append(A)
        # color: per-channel median offset where the model should not have changed anything
        far = cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.25 * fw) | 1,) * 2, np.uint8)) == 0
        ring = (cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.6 * fw) | 1,) * 2, np.uint8)) > 0) & far
        sel = ring if ring.sum() > 500 else far
        d = np.median(src[sel].astype(np.float32) - rr[sel].astype(np.float32), axis=0) if sel.any() else np.zeros(3)
        offs.append(d)
    offs = np.array(offs)
    k = 5
    offs_s = np.array([offs[max(0, i - k // 2): i + k // 2 + 1].mean(0) for i in range(nF)])
    for i in range(nF):
        A = masks[i]
        Y, U, V = frames[i]
        if A.max() <= 0.002:
            comp.append(None)
            continue
        src = rgbs[i][cy0:cy1, cx0:cx1]
        rr = np.clip(res[idx[i]].astype(np.float32) + offs_s[i][None, None, :], 0, 255)
        # grain: the model output is smoother than the camera; add the missing luma noise inside the mask
        # measured on SKIN only (lips/teeth are content, not noise), robust (MAD) high-pass statistic
        g = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY).astype(np.float32)
        gr = cv2.cvtColor(rr.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        lips = np.zeros(A.shape, np.uint8)
        for lm in (_shift(lms[i], cx0, cy0), lm_res[i]):
            if lm is not None and "outerLips" in lm:
                cv2.fillConvexPoly(lips, cv2.convexHull(lm["outerLips"].astype(np.int32)), 1)
        lips = cv2.dilate(lips, np.ones((int(0.12 * fw) | 1,) * 2, np.uint8)) > 0
        skin = (A > 0.6 * A.max()) & ~lips
        hp = lambda x: x - cv2.GaussianBlur(x, (0, 0), 1.0)  # noqa: E731
        mad = lambda x: 1.4826 * float(np.median(np.abs(x - np.median(x)))) if x.size > 200 else 0.0  # noqa: E731
        s_src, s_res = mad(hp(g)[skin]), mad(hp(gr)[skin])
        add = min(float(np.sqrt(max(0.0, s_src ** 2 - s_res ** 2))), 1.2)
        if add > 0.1:
            nz = cv2.GaussianBlur(rng.standard_normal(A.shape).astype(np.float32), (0, 0), 0.6)
            nz *= add / (float(hp(nz).std()) + 1e-6)  # calibrated: high-pass std of the added field == add
            rr = np.clip(rr + nz[..., None], 0, 255)
        stats.append({"frame": f0 + i, "alpha_max": round(float(A.max()), 3), "offset": [round(float(x), 2) for x in offs_s[i]],
                      "hp_std_src": round(s_src, 2), "hp_std_res": round(s_res, 2), "grain_added": round(add, 2)})
        Yr, Ur, Vr = rgb_to_yuv420(rr.astype(np.uint8))
        Ac = cv2.resize(A, (cw // 2, chh // 2), interpolation=cv2.INTER_AREA)
        Yo, Uo, Vo = Y.copy(), U.copy(), V.copy()
        ys, xs = slice(cy0, cy1), slice(cx0, cx1)
        ys2, xs2 = slice(cy0 // 2, cy1 // 2), slice(cx0 // 2, cx1 // 2)
        Yo[ys, xs] = np.clip(Y[ys, xs] + A * (Yr.astype(np.float32) - Y[ys, xs]) + 0.5, 0, 255).astype(np.uint8)
        Uo[ys2, xs2] = np.clip(U[ys2, xs2] + Ac * (Ur.astype(np.float32) - U[ys2, xs2]) + 0.5, 0, 255).astype(np.uint8)
        Vo[ys2, xs2] = np.clip(V[ys2, xs2] + Ac * (Vr.astype(np.float32) - V[ys2, xs2]) + 0.5, 0, 255).astype(np.uint8)
        comp.append((Yo, Uo, Vo))

    # ---- 6. encode full video
    _log(progress, 0.75, "assemble", "encoding")
    wri = YuvWriter(out, info, audio_from=mix_wav, crf=crf, x264=x264_settings(video))
    for fi, (Y, U, V) in enumerate(iter_yuv(video, W, H)):
        j = fi - f0
        if 0 <= j < nF and comp[j] is not None:
            wri.write(*comp[j])
        else:
            wri.write(Y, U, V)
    wri.close()

    qa.update({"lipsync_model": used, "crop": [cx0, cy0, cx1, cy1], "frames": [f0, f0 + nF], "face_w": fw,
               "result_frames": int(len(res)), "mean_color_offset": [round(float(x), 2) for x in offs.mean(0)],
               "grain_added_mean": round(float(np.mean([s["grain_added"] for s in stats])) if stats else 0, 2),
               "secs": round(time.time() - t_start, 1)})
    qa["av_offset_ms"] = av_offset_ms(out, mix_wav, am)
    (work / "qa.json").write_text(json.dumps(qa, indent=1))
    (work / "frames.json").write_text(json.dumps(stats, indent=0))
    export_qa(video, out, work, qa_dir or (work / "qa"), qa, rgbs, f0, [cx0, cy0, cx1, cy1], am)
    _log(progress, 1.0, "assemble", f"speech replaced + lip sync ({used}) -> {out}; A/V offset {qa['av_offset_ms']} ms")
    return out


def _shift(lm: dict | None, dx: float, dy: float) -> dict | None:
    if lm is None:
        return None
    o = {}
    for k, v in lm.items():
        if k == "bbox":
            o[k] = (v[0] - dx, v[1] - dy, v[2], v[3])
        else:
            o[k] = v - np.array([dx, dy], np.float32)
    return o


def av_offset_ms(out: Path, mix_wav: Path, am: dict) -> float:
    """Lag of the muxed (AAC) audio vs the intended mix around the new line, by cross-correlation."""
    from scipy.signal import correlate
    sr = am["sr"]
    ref, _ = sf.read(mix_wav, dtype="float32", always_2d=True)
    got = decode_audio(out, sr, ref.shape[1])
    a, b = int((am["cut_l"] - 0.5) * sr), int((am["cut_r"] + 0.5) * sr)
    r, g = ref[max(0, a):b].mean(1), got[max(0, a):b].mean(1)
    n = min(len(r), len(g))
    c = correlate(g[:n], r[:n], mode="full", method="fft")
    lag = int(np.argmax(c)) - (n - 1)
    return round(1000 * lag / sr, 1)


def export_qa(video: Path, out: Path, work: Path, qa_dir: Path, qa: dict, rgbs_src, f0: int, crop, am):
    """Before/after face crops (3x) at a few frames inside the line + full frame."""
    qa_dir.mkdir(parents=True, exist_ok=True)
    info = probe(out)
    W, H, fps = info["width"], info["height"], info["fps"]
    cx0, cy0, cx1, cy1 = crop
    v0, v1 = am["orig_speech"]
    ts = np.linspace(v0 + 0.3, v1 - 0.3, 4)
    for t in ts:
        f = int(t * fps)
        Y, U, V = next(iter_yuv(out, W, H, start_frame=f, n_frames=1))
        after = yuv420_to_rgb(Y, U, V)
        before = rgbs_src[f - f0] if 0 <= f - f0 < len(rgbs_src) else after
        b, a = before[cy0:cy1, cx0:cx1], after[cy0:cy1, cx0:cx1]
        z = lambda im: cv2.resize(im, None, fx=2, fy=2, interpolation=cv2.INTER_LANCZOS4)  # noqa: E731
        pair = np.concatenate([z(b), np.full((z(b).shape[0], 8, 3), 255, np.uint8), z(a)], 1)
        cv2.imwrite(str(qa_dir / f"t{t:06.2f}_face_pair.png"), cv2.cvtColor(pair, cv2.COLOR_RGB2BGR))
        cv2.imwrite(str(qa_dir / f"t{t:06.2f}_after_full.jpg"), cv2.cvtColor(after, cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 92])
    (qa_dir / "qa.json").write_text(json.dumps(qa, indent=1, default=str))


def main():
    ap = argparse.ArgumentParser(description="Replace a spoken line (+ lip sync) in a talking-head video")
    ap.add_argument("--video", required=True, type=Path)
    ap.add_argument("--start", required=True, type=float)
    ap.add_argument("--end", required=True, type=float)
    ap.add_argument("--audio", required=True, type=Path, help="new line (voice only)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--no-lipsync", action="store_true")
    ap.add_argument("--model", default=None, help=f"fal lip-sync endpoint (default tries {LIPSYNC_MODELS})")
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--qa-dir", type=Path, default=None)
    ap.add_argument("--room", type=float, default=0.0, help="light reverb wet level for the new line (0=off)")
    a = ap.parse_args()
    replace_speech(a.video, a.start, a.end, a.audio, a.out, lipsync=not a.no_lipsync, work_dir=a.work,
                   model=a.model, qa_dir=a.qa_dir, room=a.room)


if __name__ == "__main__":
    main()
