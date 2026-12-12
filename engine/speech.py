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
    import random
    for dev in (["mps"] if torch.backends.mps.is_available() else []) + ["cpu"]:
        try:
            random.seed(0)  # apply_model's shift is random: keep separation (and everything keyed on it) repeatable
            torch.manual_seed(0)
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


def eq_match(new: np.ndarray, ref: np.ndarray, sr: int, max_db: float = 9.0,
             profile: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """Shape `new` (n,) toward the smoothed long-term spectrum of `ref`. Linear-phase FIR. `profile`: audio whose
    spectrum stands for `new` (e.g. all takes of a single word, which alone is too short for a stable LTAS)."""
    from scipy.signal import fftconvolve, firwin2
    f, pr = _ltas(ref, sr)
    _, pn = _ltas(profile if profile is not None else new, sr)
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


def _edge_fade(x: np.ndarray, sr: int, fin: float, fout: float) -> np.ndarray:
    """Raised-cosine fade-in/out (s). TTS clips often start/end mid-waveform: a bare step there is a click."""
    x = x.copy()
    for n_, sl, up in ((int(fin * sr), slice(None, None), True), (int(fout * sr), slice(None, None), False)):
        n_ = min(n_, len(x) // 2)
        if n_ <= 1:
            continue
        r = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n_))).astype(np.float32)
        if up:
            x[:n_] *= r
        else:
            x[-n_:] *= r[::-1]
    return x


def source_cutoff(x: np.ndarray, sr: int) -> float | None:
    """Upper band limit of the source master (lossy codecs low-pass at ~15-17 kHz). None if full band."""
    from scipy.signal import welch
    m = x.mean(1) if x.ndim == 2 else x
    f, pw = welch(m, sr, nperseg=4096)
    d = 10 * np.log10(pw + 1e-20)
    ref = np.median(d[(f > 8000) & (f < 12000)])
    hi = np.where((f > 12000) & (d < ref - 30))[0]
    if not len(hi):
        return None
    # first frequency from which the spectrum stays below ref-30 dB
    for i in hi:
        if (d[i:][f[i:] < sr / 2 * 0.98] < ref - 30).mean() > 0.95:
            return float(f[i])
    return None


def _lowpass(x: np.ndarray, sr: int, fc: float) -> np.ndarray:
    from scipy.signal import butter, sosfiltfilt
    return sosfiltfilt(butter(8, min(fc, sr / 2 * 0.95), "lp", fs=sr, output="sos"), x).astype(np.float32)


def _levels(x: np.ndarray, sr: int, win: float = 0.01) -> np.ndarray:
    """10 ms RMS (dB) of the voiced frames (within 40 dB of the loudest)."""
    m = x.mean(1) if x.ndim == 2 else x
    k = int(win * sr)
    n = len(m) // k
    e = 20 * np.log10(np.sqrt((m[:n * k].reshape(n, k).astype(np.float64) ** 2).mean(1)) + 1e-9)
    return e[e > e.max() - 40]


def _crest(x: np.ndarray, sr: int) -> float:
    e = _levels(x, sr)
    return float(np.percentile(e, 95) - np.percentile(e, 50))


def match_dynamics(new: np.ndarray, ref: np.ndarray, sr: int) -> tuple[np.ndarray, dict]:
    """The source voice went through a mic chain with compression; TTS syllables are punchier (louder
    peaks over the same loudness), which reads as 'pops' over a quieter bed. Fit a gentle compressor
    (3 ms attack, 80 ms release) so the new line's 10 ms level spread (p95 - p50) matches the original's."""
    import pedalboard
    target, before = _crest(ref, sr), _crest(new, sr)
    best = (abs(before - target), 1.0, new)
    if before > target + 0.5:
        e = _levels(new, sr)
        thr = float(np.percentile(e, 60))
        for ratio in np.round(np.arange(1.1, 3.01, 0.1), 2):
            y = pedalboard.Compressor(threshold_db=thr, ratio=ratio, attack_ms=3.0, release_ms=80.0)(
                new[None].astype(np.float32), sr)[0]
            c = _crest(y, sr)
            if abs(c - target) < best[0]:
                best = (abs(c - target), ratio, y)
    _, ratio, y = best
    return y.astype(np.float32), {"crest_ref_db": round(target, 2), "crest_new_db": round(before, 2),
                                  "crest_out_db": round(_crest(y, sr), 2), "comp_ratio": float(ratio)}


def _tail_db(x: np.ndarray, sr: int) -> tuple[float, float, int]:
    """Word-end decay: at each offset (loud 20 ms, then >15 dB down within 60 ms) the level 30-80 ms later
    relative to the loud part. Returns (median relative level dB, median slope dB/s, count)."""
    m = x.mean(1) if x.ndim == 2 else x
    k = int(0.005 * sr)
    n = len(m) // k
    e = 20 * np.log10(np.sqrt((m[:n * k].reshape(n, k).astype(np.float64) ** 2).mean(1)) + 1e-9)
    hi = np.percentile(e, 90)
    rel, slopes = [], []
    i = 4
    while i < n - 18:
        lvl = e[i - 4:i].mean()
        if lvl > hi - 15 and e[i:i + 12].min() < lvl - 15:
            tail = e[i + 6:i + 16]
            rel.append(float(tail.mean() - lvl))
            slopes.append(float(np.polyfit(np.arange(len(tail)) * 0.005, tail, 1)[0]))
            i += 30
        else:
            i += 1
    if len(rel) < 3:
        return float("nan"), float("nan"), len(rel)
    return float(np.median(rel)), float(np.median(slopes)), len(rel)


def room_match(new: np.ndarray, ref: np.ndarray, sr: int, wet: float | None = None, room_s: float = 0.25,
               gate_db: float = 0.5):
    """Put the dry TTS into the mic's room: convolve with a synthetic IR (exponential-decay noise, RT60 and
    level estimated from the original vocals' word-end tails, 4 ms pre-delay, darker than the direct sound).
    wet=None: pick the wet level whose word-end tails match the original's."""
    from scipy.signal import butter, fftconvolve, sosfilt
    t_ref, s_ref, n_ref = _tail_db(ref, sr)
    t_new, _, n_new = _tail_db(new, sr)
    info = {"tail_ref_db": round(t_ref, 1), "tail_new_db": round(t_new, 1), "offsets": [n_ref, n_new]}
    # cloned voices already carry the room of the clone samples: only add room if the original's word ends
    # ring measurably longer than the new line's (>0.5 dB more tail at 30-80 ms); the wet search then matches it
    if wet is None and (not np.isfinite(t_ref) or not np.isfinite(t_new) or t_ref <= t_new + gate_db):
        info["wet"] = 0.0
        return new, info
    rt60 = float(np.clip(-60.0 / s_ref, 0.15, 0.7)) if np.isfinite(s_ref) and s_ref < -20 else 0.3
    rng = np.random.default_rng(0)
    L = int(min(room_s, rt60) * sr)
    tt = np.arange(L) / sr
    ir = rng.standard_normal(L) * np.exp(-6.91 * tt / rt60)
    ir = sosfilt(butter(1, 4500, "lp", fs=sr, output="sos"), ir)
    ir = np.r_[np.zeros(int(0.004 * sr)), ir]
    ir /= np.sqrt((ir ** 2).sum())
    pad = np.r_[new, np.zeros(len(ir), np.float32)]
    wetsig = fftconvolve(pad, ir)[:len(pad)].astype(np.float32)
    dry = pad

    def mixw(w):
        y = dry + w * wetsig
        return y * (np.sqrt((dry ** 2).mean()) / (np.sqrt((y ** 2).mean()) + 1e-12))

    if wet is None:
        best = (1e9, 0.0)
        for w in (0.02, 0.04, 0.06, 0.08, 0.1, 0.13, 0.16, 0.2, 0.25):
            tw = _tail_db(mixw(w)[:len(new)], sr)[0]
            if np.isfinite(tw) and abs(tw - t_ref) < best[0]:
                best = (abs(tw - t_ref), w)
        wet = best[1]
    y = mixw(wet)
    info.update({"wet": wet, "rt60_s": round(rt60, 3), "tail_out_db": round(_tail_db(y[:len(new)], sr)[0], 1)})
    return y.astype(np.float32), info


def hf_bursts(x: np.ndarray, sr: int, a: float | None = None, b: float | None = None, thr: float = 12.0,
              win: float = 0.005, ctx: float = 0.02, min_db: float = -70.0) -> list[dict]:
    """Clicks: 5 ms windows whose >6 kHz level is >= thr dB above the median of their +-20 ms neighbourhood
    (the two adjacent windows excluded), inside [a, b] (seconds, default: whole signal)."""
    from scipy.signal import butter, sosfiltfilt
    x = np.asarray(x, np.float64)
    x = x.mean(1) if x.ndim > 1 else x
    if len(x) < int(0.06 * sr):
        return []
    h = sosfiltfilt(butter(6, 6000, "hp", fs=sr, output="sos"), x)
    k, hop = int(round(ctx / win)), int(win * sr)
    nw = len(h) // hop
    lv = 20 * np.log10(np.sqrt((h[: nw * hop].reshape(nw, hop) ** 2).mean(1)) + 1e-12)
    a = 0.0 if a is None else a
    b = len(x) / sr if b is None else b
    out = []
    for i in range(k, nw - k):
        t = i * win
        if not (a <= t <= b - win) or lv[i] < min_db:
            continue
        nb = np.r_[lv[i - k:i - 1], lv[i + 2:i + k + 1]]
        ex = lv[i] - float(np.median(nb))
        if ex >= thr:
            out.append({"t": round(t, 4), "hf_db": round(float(lv[i]), 1), "excess_db": round(float(ex), 1),
                        "nb_db": round(float(np.median(nb)), 1)})
    return out


def declick(x: np.ndarray, sr: int, clicks: list[dict], win: float = 0.005) -> np.ndarray:
    """Pull each click's >6 kHz band down to its neighbourhood level (Hann-windowed), leaving the vowel alone."""
    from scipy.signal import butter, sosfiltfilt
    if not clicks:
        return x
    y = np.asarray(x, np.float64).copy()
    h = sosfiltfilt(butter(6, 6000, "hp", fs=sr, output="sos"), y, axis=0)
    for c in clicks:
        i0, i1 = max(0, int((c["t"] - 0.003) * sr)), min(len(y), int((c["t"] + win + 0.003) * sr))
        g = 10 ** (-(c["excess_db"]) / 20)
        wdw = np.hanning(i1 - i0 + 2)[1:-1]
        wdw = wdw[:, None] if y.ndim > 1 else wdw
        y[i0:i1] -= wdw * (1 - g) * h[i0:i1]
    return y.astype(np.asarray(x).dtype)


def room_tone(ref: np.ndarray, sr: int, n_out: int, seed: int = 0, nper: int = 2048, q: float = 10.0) -> tuple[np.ndarray, dict]:
    """Synthetic room tone matching the quietest frames (q-th percentile) of `ref` (the separated vocal stem, which
    is where demucs puts the room's noise floor): per-channel spectrum, level, and L/R coherence. (n_out, ch)."""
    from scipy.signal import stft, istft
    ref = np.asarray(ref, np.float64)
    ref = ref[:, None] if ref.ndim == 1 else ref
    ch = ref.shape[1]
    hop = nper // 4
    m = ref.mean(1)
    nfr = max(1, (len(m) - nper) // hop)
    e = np.array([np.mean(m[i * hop: i * hop + nper] ** 2) for i in range(nfr)])
    valid = e > 1e-14
    quiet = valid & (e <= np.percentile(e[valid], q))
    qi = np.where(quiet)[0]
    samp = np.concatenate([ref[i * hop: i * hop + nper] for i in qi], 0)
    lvl = np.sqrt((samp ** 2).mean(0) + 1e-20)
    coh = float(np.corrcoef(samp[:, 0], samp[:, -1])[0, 1]) if ch > 1 else 1.0
    rng = np.random.default_rng(seed)
    L = n_out + 2 * nper
    base = rng.standard_normal(L)
    bed = np.zeros((n_out, ch))
    for c in range(ch):
        _, _, X = stft(ref[:, c], sr, nperseg=nper, noverlap=nper - hop, boundary=None, padded=False)
        # quietest frames, per-bin MEDIAN power (x1/ln2 = mean of an exponential distribution): a per-bin mean
        # lets one low-level fricative/breath among them dominate the HF (+20 dB above 6 kHz, measured); minimum
        # statistics over all frames overestimate the LF (voice harmonics are present most of the time).
        # Checked on selly-outro: total and >6 kHz share within 1-2 dB of the real pause at 30.62-30.86
        P = np.median(np.abs(X[:, :nfr][:, quiet[: min(nfr, X.shape[1])]]) ** 2, axis=1) / np.log(2)
        nz = base if (coh > 0.9 or c == 0) else rng.standard_normal(L)
        _, _, N = stft(nz, sr, nperseg=nper, noverlap=nper - hop)
        Y = N * np.sqrt(P / ((np.abs(N) ** 2).mean(1) + 1e-30))[:, None]
        _, y = istft(Y, sr, nperseg=nper, noverlap=nper - hop)
        bed[:, c] = y[nper: nper + n_out]
    rms = np.sqrt((bed ** 2).mean(0) + 1e-20)
    return bed.astype(np.float32), {"bed_db": [round(float(20 * np.log10(v)), 1) for v in rms],
                                    "quiet_frames_db": [round(float(20 * np.log10(v)), 1) for v in lvl],
                                    "lr_coherence": round(coh, 3)}


def _bed_mix(mix, voc, placed, w, bed):
    """Crossfade the voice only: the original stem (voice + its room tone) fades out with w, the new voice fades in
    with w, and the synthetic room tone fades in power-complementary (wb^2 + (1-w)^2 = 1), so the floor never dips."""
    wb = np.sqrt(np.clip(1 - (1 - w) ** 2, 0, 1)) * (w > 0)
    return mix - w * voc + w * placed + wb * bed, voc - w * voc + w * placed + wb * bed


def build_audio(video: Path, start: float, end: float, new_audio: Path, work: Path, *, ctx: float = 3.0,
                xf: float = 0.03, room: float | None = None, progress: Progress = _noop) -> dict:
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
    new = new - float(new.mean())  # DC offset
    a, b = _voiced_bounds(new, sr, rel_db=40)
    new = new[max(0, int((a - 0.03) * sr)): int((b + 0.08) * sr)]
    # TTS clips can start/end mid-waveform (e.g. first sample 0.05): fade so the splice has no step/click
    new = _edge_fade(new, sr, 0.008, 0.012)
    nd = len(new) / sr
    lead = 0.02
    v0 = max(v0, cut_l + xf / 2 + lead)
    # never start the new voice within 100 ms of the previous original word (a 40 ms gap sounds cut)
    gw = word_gaps(voc, sr, start, end)
    prev_end = gw["prev_end"] if gw["prev_end"] < start + 0.05 else None
    prev_pause = None
    if prev_end is not None:
        v0 = max(v0, prev_end + 0.10)
        if gw["gap_l"] < 0.15:  # no real pause before the line: tell the caller where the previous one is
            tt, dd = env_db(voc, sr, hop=0.005, win=0.02)
            pk = float(dd[(tt >= start) & (tt <= end)].max())
            quiet_ = dd < pk - 20
            k = int(np.searchsorted(tt, prev_end))
            run_ = 0
            while k > 0:
                run_ = run_ + 1 if quiet_[k] else 0
                if run_ * 0.005 >= 0.15:
                    prev_pause = float(tt[k + run_ - 1])
                    break
                k -= 1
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
    # band limit: the source master is low-passed by its codec; TTS content above that is a tell
    fc = source_cutoff(mix[w0:w1], sr)
    if fc:
        new = _lowpass(new, sr, fc)
    new, dyn = match_dynamics(new, ref, sr)
    # room: auto (None) estimates IR + wet from the original's word-end tails; 0 = off; >0 = fixed wet
    room_info = {"wet": 0.0}
    if room is None or room > 0:
        dry_len = len(new)
        new, room_info = room_match(new, ref, sr, wet=room)
        # keep the reverb tail only while it still fits before the right cut (the crossfade ends it there)
        new = new[: max(dry_len, min(len(new), int((cut_r + xf / 2 - v0) * sr)))]
    new = _edge_fade(new, sr, 0.003, 0.02)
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
    b0, b1 = max(0, int((cut_l - xf) * sr)), min(n, int((cut_r + xf) * sr))
    bed = np.zeros_like(mix)
    bed[b0:b1], bed_info = room_tone(voc[w0:w1], sr, b1 - b0, seed=b0)
    out, voc_out = _bed_mix(mix, voc, placed, w, bed)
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
        "peak_new_region": round(peak, 3), "xfade_ms": xf * 1000, "room": room_info, "room_tone_bed": bed_info,
        "prev_word_end": prev_end, "prev_pause_end": prev_pause,
        "source_cutoff_hz": round(fc) if fc else None, "dynamics": dyn,
    }
    if len(pauses) > sr // 4:
        meta["bg_in_pauses_db"] = round(20 * np.log10(float(np.sqrt((pauses ** 2).mean() + 1e-12))), 1)
    (work / "audio.json").write_text(json.dumps(meta, indent=1))
    _log(progress, 0.3, "voice", f"EQ {bands}; loudness {l_new:.1f} -> {l_ref:.1f} LUFS; "
                                f"bg under line {meta['bg_under_line_db']} dB vs pauses {meta.get('bg_in_pauses_db')} dB")
    return meta


# ------------------------------------------------------------------ word mode (replace single words)

def f0_track(x: np.ndarray, sr: int, fmin: float = 70.0, fmax: float = 400.0, hop: float = 0.01,
             win: float = 0.04, thr: float = 0.15) -> tuple[np.ndarray, np.ndarray]:
    """YIN pitch track (Hz, NaN where unvoiced) of a mono/stereo signal. Returns (t, f0)."""
    from scipy.signal import resample_poly
    m = (x.mean(1) if x.ndim == 2 else x).astype(np.float64)
    s_ = 16000
    m = resample_poly(m, s_, sr)
    N, Hh, tmin, tmax = int(win * s_), int(hop * s_), int(s_ / fmax), int(s_ / fmin)
    nfft = 1 << int(np.ceil(np.log2(N + tmax + 1)))
    ts, f0 = [], []
    for i in range(0, max(0, len(m) - N - tmax), Hh):
        fr = m[i:i + N + tmax]
        a = fr[:N]
        if np.sqrt((a ** 2).mean()) < 1e-4:
            ts.append((i + N / 2) / s_)
            f0.append(np.nan)
            continue
        r = np.fft.irfft(np.fft.rfft(a, nfft).conj() * np.fft.rfft(fr, nfft), nfft)[:tmax + 1]
        c = np.cumsum(fr ** 2)
        e_tau = c[np.arange(tmax + 1) + N - 1] - np.r_[0, c[:tmax]]
        d = (a ** 2).sum() + e_tau - 2 * r
        d[0] = 0
        cm = d[1:] * np.arange(1, tmax + 1) / np.maximum(np.cumsum(d[1:]), 1e-12)
        cm = np.r_[1.0, cm]
        cand = np.where(cm[tmin:tmax] < thr)[0]
        if not len(cand):
            ts.append((i + N / 2) / s_)
            f0.append(np.nan)
            continue
        tau = tmin + cand[0]
        while tau + 1 < tmax and cm[tau + 1] < cm[tau]:
            tau += 1
        if 1 <= tau < tmax:
            a_, b_, c_ = cm[tau - 1], cm[tau], cm[tau + 1]
            den = a_ - 2 * b_ + c_
            tau = tau + (0.5 * (a_ - c_) / den if abs(den) > 1e-12 else 0.0)
        ts.append((i + N / 2) / s_)
        f0.append(s_ / tau)
    return np.array(ts), np.array(f0)


def _st(hz: float) -> float:
    return float(12 * np.log2(hz / 100.0)) if hz and np.isfinite(hz) else float("nan")


def f0_edges(x: np.ndarray, sr: int, a: float, b: float, ctx_win: float = 0.12, offset: float = 0.0) -> tuple[float, float]:
    """Median F0 (Hz) of the first and of the last `ctx_win` seconds of voiced (pitched) frames in [a, b]."""
    i0, i1 = max(0, int((a - offset - 0.03) * sr)), int((b - offset + 0.03) * sr)
    if i1 - i0 < int(0.08 * sr):
        return float("nan"), float("nan")
    t, f = f0_track(x[i0:i1], sr, thr=0.25)
    t = t + (i0 / sr + offset)
    ok = (t >= a) & (t <= b) & np.isfinite(f)
    v = f[ok]
    k = max(3, int(round(ctx_win / 0.01)))
    if len(v) < 3:
        return float("nan"), float("nan")
    return float(np.median(v[:k])), float(np.median(v[-k:]))


def word_gaps(voc: np.ndarray, sr: int, start: float, end: float, margin_db: float = 4.0) -> dict:
    """Original word [start, end] (transcript times) refined on the vocal stem. Words are often co-articulated (no
    silence between them), so each boundary is the envelope minimum near the transcript time, and the "gap" is the
    run of frames within `margin_db` of that minimum. Returns the word's onset/offset, the previous word's end and
    the next word's start (cuts may only go inside the gaps)."""
    t, d = env_db(voc, sr, hop=0.002, win=0.02)

    peak = float(d[(t >= start) & (t <= end)].max())

    def run(a, b):
        sel = np.where((t >= a) & (t <= b))[0]
        im = int(sel[np.argmin(d[sel])])
        # a real pause drops >20 dB under the word's peak: the gap is everything below that; words that run
        # together only dip: the gap is the dip (+margin)
        thr = peak - 20.0 if float(d[im]) < peak - 20.0 else float(d[im]) + margin_db
        lo = hi = im
        lim = int(0.6 / 0.002)
        while lo > 0 and d[lo - 1] < thr and im - lo < lim:
            lo -= 1
        while hi < len(d) - 1 and d[hi + 1] < thr and hi - im < lim:
            hi += 1
        return lo, hi, float(d[im])

    l0, l1, dl = run(start - 0.10, start + 0.02)
    r0, r1, dr = run(end - 0.05, end + 0.25)
    return {"prev_end": float(t[l0]), "w_on": float(t[l1]), "w_off": float(t[r0]), "next_on": float(t[r1]),
            "gap_l": float(t[l1] - t[l0]), "gap_r": float(t[r1] - t[r0]), "gap_db": [round(dl, 1), round(dr, 1)]}


def build_audio_words(video: Path, start: float, end: float, takes: list[Path], work: Path, *, ctx: float = 3.0,
                      xf: float = 0.015, room: float | None = None, max_stretch: float = 0.05, ctx_win: float = 0.12,
                      pitch_match: bool = True, max_shift: float = 3.0, span: tuple[float, float] | None = None,
                      progress: Progress = _noop) -> dict:
    """Word-level splice: replace only the original word(s) [start, end]. Picks the take whose F0 at its start/end
    best continues the neighbouring original words, places its onset on the original onset (<= 5% stretch), cuts
    only inside the inter-word gaps with short crossfades. Writes mix_out.wav, voc_out.wav, audio.json."""
    info = probe(video)
    sr = info.get("a_sample_rate") or 44100
    ch = info.get("a_channels") or 2
    mix = decode_audio(video, sr, ch)
    n = len(mix)
    w0, w1 = max(0, int((start - ctx) * sr)), min(n, int((end + ctx) * sr))
    _log(progress, 0.05, "separate", f"demucs vocals for {w0 / sr:.2f}-{w1 / sr:.2f}s")
    voc = np.zeros_like(mix)
    voc[w0:w1] = separate_vocals(mix[w0:w1], sr, work / f"vocals_{w0}_{w1}.wav", progress)
    g = word_gaps(voc, sr, start, end)
    w_on, w_off, prev_end, next_on = g["w_on"], g["w_off"], g["prev_end"], g["next_on"]
    # left cut: quietest point of the original vocals in the gap before the word
    t, d = env_db(voc, sr, hop=0.001, win=0.01)
    warn = []

    def quiet(a, b):
        sel = (t >= a) & (t <= b)
        return float(t[sel][np.argmin(d[sel])]) if sel.any() else None

    xf_l = float(np.clip(0.8 * g["gap_l"], 0.006, xf))
    cut_l = quiet(prev_end + xf_l / 2, w_on - xf_l / 2 - 0.002)
    if cut_l is None:
        cut_l, xf_l = w_on - 0.004, 0.006
        warn.append(f"no gap before the word ({g['gap_l'] * 1000:.0f} ms): cut 4 ms before its onset")
    if span is not None:
        cut_l = max(cut_l, span[0] + xf_l / 2)
    # where the new word becomes audible: words that run together (gap < 60 ms, e.g. "la Rider") have no pause,
    # so the new word starts at the crossfade centre and the two voices overlap there (no hole between them);
    # after a real pause, at the original word's audible onset (first 2 ms frame within 20 dB of its peak)
    if g["gap_l"] < 0.06:
        on_target, onset_rule = cut_l, "coarticulated: at the left crossfade centre"
    else:
        sel_w = (t >= w_on - 0.01) & (t <= w_off)
        pk_w = float(d[sel_w].max())
        on_target = float(t[sel_w][np.argmax(d[sel_w] >= pk_w - 20)])
        onset_rule = "after a pause: at the original word's audible onset"
    D0 = w_off - on_target
    vm = voc.mean(1)
    # pitch context: last voiced 120 ms of the previous word, first of the next one, the original word's own edges
    f_prev = f0_edges(vm, sr, prev_end - 0.3, prev_end, ctx_win)[1]
    f_next = f0_edges(vm, sr, next_on, next_on + 0.35, ctx_win)[0]
    f_wa, f_wb = f0_edges(vm, sr, w_on, w_off, ctx_win)

    rows, clips = [], []
    for p in takes:
        y = decode_audio(Path(p), sr, 1)[:, 0]
        y = y - float(y.mean())
        a, b = _voiced_bounds(y, sr, rel_db=40)
        s0_ = max(0, int((a - 0.02) * sr))
        seg = _edge_fade(y[s0_: int((b + 0.06) * sr)], sr, 0.005, 0.02)
        clicks = hf_bursts(seg, sr, a - s0_ / sr + 0.005, b - s0_ / sr)
        L = b - a
        need = D0 / max(L, 1e-3)
        r = float(np.clip(need, 1 - max_stretch, 1 + max_stretch))
        fa, fb = f0_edges(y, sr, a, b, ctx_win)
        d_s, d_e = _st(fa) - _st(f_prev), _st(fb) - _st(f_next)
        # vs the original word at the same spot: Selly's own joins are the natural target (e.g. a stressed brand
        # name rises over "la"); a global offset is corrected afterwards, the contour shape is not
        o_s, o_e = _st(fa) - _st(f_wa), _st(fb) - _st(f_wb)
        shape = abs(o_e - o_s) if np.isfinite(o_s) and np.isfinite(o_e) else 6.0
        offset = abs(0.5 * (o_s + o_e)) if np.isfinite(o_s) and np.isfinite(o_e) else 6.0
        gap_after = next_on - (w_on + L * r)
        dur_pen = 20 * max(0.0, abs(np.log(need)) - np.log(1 + max_stretch))
        gap_pen = 10 * max(0.0, 0.6 * g["gap_r"] - gap_after) if g["gap_r"] > 0.1 else 0.0
        score = shape + 0.3 * offset + dur_pen + gap_pen + 10.0 * len(clicks)  # a click in the take: reject
        rows.append({"take": str(p), "dur": round(L, 3), "stretch_needed": round(need, 3), "stretch": round(r, 3),
                     "clicks": clicks,
                     "f0_start_hz": round(fa, 1), "f0_end_hz": round(fb, 1), "d_start_st": round(d_s, 2),
                     "d_end_st": round(d_e, 2), "d_vs_orig_word_st": [round(o_s, 2), round(o_e, 2)],
                     "f0_hz": [fa, fb],
                     "gap_after": round(gap_after, 3), "score": round(score, 2)})
        clips.append(seg)
    best = int(np.argmin([r_["score"] for r_ in rows]))
    for i, r_ in enumerate(rows):
        _log(progress, 0.12, "voice", f"take {Path(r_['take']).name}: {r_['dur']:.2f}s (x{r_['stretch_needed']:.2f}), "
                                     f"pitch vs neighbours {r_['d_start_st']:+.1f}/{r_['d_end_st']:+.1f} st, vs original "
                                     f"word {r_['d_vs_orig_word_st'][0]:+.1f}/{r_['d_vs_orig_word_st'][1]:+.1f} st, "
                                     f"{len(r_['clicks'])} click(s), "
                                     f"score {r_['score']:.2f}{'  <- chosen' if i == best else ''}")
    ch_row, new = rows[best], clips[best]
    r = ch_row["stretch"]
    fa, fb = ch_row.pop("f0_hz")
    for r_ in rows:
        r_.pop("f0_hz", None)
    # pitch: one constant, formant-preserving shift towards the original word's register (the take was picked for
    # its contour shape). Not a per-sample shift curve: pedalboard/Rubber Band then jumps between processing blocks
    # (sample steps of 0.4 = audible clicks inside the vowel)
    shift = 0.0
    if pitch_match and all(np.isfinite(_st(v)) for v in (fa, fb, f_wa, f_wb)):
        shift = float(np.clip(0.5 * ((_st(f_wa) - _st(fa)) + (_st(f_wb) - _st(fb))), -max_shift, max_shift))
        shift = shift if abs(shift) >= 0.3 else 0.0
    if abs(r - 1) > 0.005 or shift:
        import pedalboard
        new = pedalboard.time_stretch(new[None].astype(np.float32), sr, stretch_factor=1 / r,
                                      pitch_shift_in_semitones=shift, high_quality=True, preserve_formants=True)[0]

    # tone: EQ (profile = all takes, a single word is too short), band limit, dynamics vs the original word
    ref = voc[int((w_on - 1.5) * sr): int((next_on + 1.5) * sr)]
    gapz = np.zeros(int(0.25 * sr), np.float32)
    profile = np.concatenate([np.r_[c, gapz] for c in clips])
    new, bands = eq_match(new, ref, sr, profile=profile)
    fc = source_cutoff(mix[w0:w1], sr)
    if fc:
        new = _lowpass(new, sr, fc)
    word_ref = voc[int(w_on * sr): int(w_off * sr)]
    dyn = match_dynamics(new, word_ref, sr)[1] if D0 >= 0.2 else {"skipped": "word too short"}
    if D0 >= 0.2:
        new = match_dynamics(new, word_ref, sr)[0]
    room_info = {"wet": 0.0}
    if room is None or room > 0:
        prof_eq, _ = eq_match(profile, ref, sr, profile=profile)
        _, est = room_match(prof_eq, ref, sr, wet=room)  # tails measured on all takes (several word ends)
        wet = est.get("wet", 0.0)
        if wet > 0:
            dry_len = len(new)
            new, room_info = room_match(new, ref, sr, wet=wet)
            room_info.update({k: est[k] for k in ("tail_ref_db", "tail_new_db") if k in est})
            new = new[: dry_len + int(0.2 * sr)]
        else:
            room_info = est
    new = _edge_fade(new, sr, 0.003, 0.03)
    na0, nb0 = _voiced_bounds(new, sr, rel_db=40)
    post_clicks = hf_bursts(new, sr, na0 + 0.005, nb0)
    if post_clicks:
        new = declick(new, sr, post_clicks)
        warn.append(f"de-clicked {len(post_clicks)} HF burst(s) after processing at "
                    + ", ".join(f"{c['t'] - na0:.3f}s" for c in post_clicks) + " into the word")
    # level: RMS over the voiced span of each word (LUFS is meaningless on 0.3 s)
    na0, nb0 = _voiced_bounds(new, sr, rel_db=30)
    rms_new = float(np.sqrt((new[int(na0 * sr): int(nb0 * sr)].astype(np.float64) ** 2).mean() + 1e-12))
    rms_old = float(np.sqrt((word_ref.astype(np.float64) ** 2).mean() + 1e-12))
    gain_db = float(np.clip(20 * np.log10(rms_old / rms_new), -18, 18))
    new = new * 10 ** (gain_db / 20)
    rms_ch = np.sqrt((word_ref.astype(np.float64) ** 2).mean(0) + 1e-12)
    bal = rms_ch / rms_ch.mean()
    new_st = new[:, None] * bal[None, :].astype(np.float32)

    # placement: the new word's audible onset (first 2 ms frame within 20 dB of its peak) on the target
    na, nb = _voiced_bounds(new, sr, rel_db=40)
    te, de = env_db(new.astype(np.float64), sr, hop=0.002, win=0.01)
    na_aud = float(te[np.argmax(de >= de.max() - 20)])
    off0 = on_target - na_aud
    i0 = int(round(off0 * sr))
    new_on, new_off = off0 + na, off0 + nb
    placed = np.zeros_like(mix)
    placed[max(0, i0): i0 + len(new_st)] = new_st[max(0, -i0): n - i0]
    # right cut: as early as possible once both the new word and the old word's decay are down at the pause
    # floor, so the rest of the pause (room, breath) is Selly's own
    lo_r = max(new_off + 0.05, w_off + 0.02)
    xf_r = float(np.clip(0.5 * (next_on - lo_r), 0.006, xf))
    sel = (t >= lo_r) & (t <= next_on - xf_r / 2 - 0.01)
    cut_r = None
    if sel.any():
        floor = float(np.percentile(d[sel], 20))
        below = np.where(sel & (d < floor + 6.0))[0]
        cut_r = float(t[below[0]]) + xf_r / 2 if len(below) else quiet(lo_r, next_on - xf_r / 2 - 0.01)
    if cut_r is None:
        cut_r, xf_r = next_on - 0.006, 0.006
        warn.append("new word runs into the next one: cut 6 ms before it")
    if span is not None:  # the caller's gap-to-gap span: every change stays inside it
        cut_r = min(cut_r, span[1] - xf_r / 2)
        if new_off > span[1] - 0.05:
            warn.append(f"new word ends {new_off:.3f}s, later than span end - 50 ms ({span[1] - 0.05:.3f}s)")
    wl = _ramp(n, (cut_l - xf_l / 2) * sr, (cut_l + xf_l / 2) * sr)
    wr = 1 - _ramp(n, (cut_r - xf_r / 2) * sr, (cut_r + xf_r / 2) * sr)
    w = (wl * wr)[:, None]
    # room tone: the vocal stem carries the room's floor; the clean take does not -> continuous synthetic bed
    b0, b1 = max(0, int((cut_l - xf_l) * sr)), min(n, int((cut_r + xf_r) * sr))
    bed = np.zeros_like(mix)
    bed[b0:b1], bed_info = room_tone(voc[w0:w1], sr, b1 - b0, seed=b0)
    out, voc_out = _bed_mix(mix, voc, placed, w, bed)
    region = w[:, 0] > 0
    peak = float(np.abs(out[region]).max()) if region.any() else 0.0
    if peak > 0.98:
        seg_ = out[region]
        out[region] = np.where(np.abs(seg_) > 0.9, np.sign(seg_) * (0.9 + 0.1 * np.tanh((np.abs(seg_) - 0.9) / 0.1)), seg_)
    sf.write(work / "mix_out.wav", out.astype(np.float32), sr, subtype="FLOAT")
    sf.write(work / "voc_out.wav", voc_out.astype(np.float32), sr, subtype="FLOAT")
    out_clicks = hf_bursts(out, sr, cut_l - 0.03, cut_r + 0.03)
    if out_clicks:
        warn.append(f"HF bursts in the output around the word: {[c['t'] for c in out_clicks]}")
    # measured joins on the result (what the listener hears)
    vo = voc_out.mean(1)
    na_, nb_ = f0_edges(vo, sr, new_on, new_off, ctx_win)
    joins = {"start_st": round(_st(na_) - _st(f_prev), 2), "end_st": round(_st(nb_) - _st(f_next), 2),
             "orig_start_st": round(_st(f_wa) - _st(f_prev), 2), "orig_end_st": round(_st(f_wb) - _st(f_next), 2)}
    meta = {"mode": "words", "sr": sr, "channels": ch, "start": start, "end": end, **g,
            "cut_l": cut_l, "cut_r": cut_r, "xfade_ms": [round(xf_l * 1000, 1), round(xf_r * 1000, 1)],
            "new_on": new_on, "new_off": new_off, "gap_after_new": round(next_on - new_off, 3),
            "orig_speech": [w_on, w_off], "take": ch_row["take"], "takes": rows, "stretch": r,
            "pitch_shift_st": round(shift, 2), "onset_target": round(on_target, 4), "onset_rule": onset_rule,
            "post_clicks": post_clicks, "output_clicks": out_clicks, "room_tone_bed": bed_info,
            "f0_context_hz": {"prev_end": round(f_prev, 1), "next_start": round(f_next, 1),
                              "orig_word": [round(f_wa, 1), round(f_wb, 1)]},
            "pitch_join_st": joins, "eq_db": bands, "source_cutoff_hz": round(fc) if fc else None,
            "dynamics": dyn, "room": room_info, "gain_db": round(gain_db, 2),
            "channel_balance": [round(float(x), 3) for x in bal], "peak_new_region": round(peak, 3), "warnings": warn,
            "new_dur_out": round(new_off - new_on, 3)}
    (work / "audio.json").write_text(json.dumps(meta, indent=1))
    _log(progress, 0.3, "voice", f"word {Path(ch_row['take']).name} at {new_on:.3f}-{new_off:.3f}s (orig {w_on:.3f}-"
                                f"{w_off:.3f}), cuts {cut_l:.3f}/{cut_r:.3f}s, gap to next word {next_on - new_off:.3f}s "
                                f"(orig {g['gap_r']:.3f}), pitch joins {joins['start_st']:+.1f}/{joins['end_st']:+.1f} st "
                                f"(original word {joins['orig_start_st']:+.1f}/{joins['orig_end_st']:+.1f})")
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


# ------------------------------------------------------------------ skin detail restore

_WARP_NAMES = ("faceContour", "outerLips", "nose", "noseCrest", "leftEye", "rightEye")


def _smooth_landmarks(lms: list[dict | None], radius: int = 2) -> list[dict | None]:
    """Temporal mean of landmark positions over +-radius frames (Vision jitters by 1-2 px)."""
    out = []
    for i, lm in enumerate(lms):
        if lm is None:
            out.append(None)
            continue
        o = dict(lm)
        for n in _WARP_NAMES:
            if n not in lm:
                continue
            acc = [lms[j][n] for j in range(max(0, i - radius), min(len(lms), i + radius + 1))
                   if lms[j] is not None and n in lms[j] and len(lms[j][n]) == len(lm[n])]
            o[n] = np.mean(acc, 0).astype(np.float32)
        out.append(o)
    return out


def landmark_map(lm_s: dict | None, lm_r: dict | None, shape, step: int = 8):
    """Dense map result-pixel -> source-pixel (thin-plate spline through landmark pairs, crop border fixed)."""
    from scipy.interpolate import RBFInterpolator
    H, W = shape
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    if lm_s is None or lm_r is None:
        return gx, gy
    pr, ps = [], []
    for n in _WARP_NAMES:
        if n in lm_s and n in lm_r and len(lm_s[n]) == len(lm_r[n]):
            pr.append(lm_r[n])
            ps.append(lm_s[n])
    if not pr:
        return gx, gy
    pr, ps = np.concatenate(pr), np.concatenate(ps)
    bx, by = np.linspace(0, W - 1, 9), np.linspace(0, H - 1, 7)
    border = np.array([(x, 0) for x in bx] + [(x, H - 1) for x in bx] + [(0, y) for y in by]
                      + [(W - 1, y) for y in by], np.float32)
    rbf = RBFInterpolator(np.concatenate([pr, border]), np.concatenate([ps - pr, np.zeros_like(border)]),
                          kernel="thin_plate_spline", smoothing=2.0)
    yy, xx = np.mgrid[0:H:step, 0:W:step]
    d = rbf(np.stack([xx.ravel(), yy.ravel()], 1).astype(np.float64)).reshape(xx.shape + (2,)).astype(np.float32)
    return (gx + cv2.resize(d[..., 0], (W, H), interpolation=cv2.INTER_LINEAR),
            gy + cv2.resize(d[..., 1], (W, H), interpolation=cv2.INTER_LINEAR))


def _dog(g: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(g, (0, 0), 1.0) - cv2.GaussianBlur(g, (0, 0), 3.0)


def _skin_region(lm: dict, shape, fw: float) -> tuple[np.ndarray, np.ndarray]:
    """(lower-face skin mask, lips+nose exclusion) in the landmark's coordinates."""
    m = np.zeros(shape, np.uint8)
    fc, ny = lm["faceContour"], float(lm["nose"][:, 1].max())
    cv2.fillConvexPoly(m, cv2.convexHull(np.concatenate([fc[fc[:, 1] > ny - 0.1 * fw], lm["outerLips"]]).astype(np.int32)), 1)
    ex = np.zeros(shape, np.uint8)
    cv2.fillConvexPoly(ex, cv2.convexHull(lm["outerLips"].astype(np.int32)), 1)
    cv2.fillConvexPoly(ex, cv2.convexHull(lm["nose"].astype(np.int32)), 1)
    ex = cv2.dilate(ex, np.ones((int(0.05 * fw) | 1,) * 2, np.uint8))
    return (cv2.erode(m, np.ones((9, 9), np.uint8)) > 0) & (ex == 0), ex > 0


def _face_sim(lm: dict, ref: dict) -> np.ndarray | None:
    """Similarity transform frame -> reference face (eyes, nose, nose crest, face contour)."""
    a, b = [], []
    for n in ("leftEye", "rightEye", "nose", "noseCrest", "faceContour"):
        if n in lm and n in ref and len(lm[n]) == len(ref[n]):
            a.append(lm[n])
            b.append(ref[n])
    if not a:
        return None
    M, _ = cv2.estimateAffinePartial2D(np.concatenate(a), np.concatenate(b), method=cv2.LMEDS)
    return M


def _apply(M: np.ndarray, p: np.ndarray) -> np.ndarray:
    return (M[:, :2] @ np.asarray(p, np.float32).T).T + M[:, 2]


def track_moles(grays: list[np.ndarray], lms: list[dict | None], fw: float, thr: float = -6.0,
                link: float = 5.0, min_len: int = 10, merge_gap: int = 12) -> list[dict]:
    """Persistent small dark blobs (moles) on the lower face of the SOURCE frames.
    Detections are linked in face-normalized coordinates (the head moves a lot), fragments of the same mole
    are merged across short gaps, gaps are interpolated in face space. Returns tracks [{i: (x, y) frame px}]."""
    ref = next((l for l in lms if l is not None and "nose" in l), None)
    if ref is None:
        return []
    Ms, per = [], []
    for g, lm in zip(grays, lms):
        M = _face_sim(lm, ref) if lm is not None and "nose" in lm else None
        Ms.append(M)
        if M is None:
            per.append(np.zeros((0, 2), np.float32))
            continue
        d = _dog(g)
        skin, _ = _skin_region(lm, g.shape, fw)
        mn = (d == cv2.erode(d, np.ones((7, 7), np.float32))) & (d < thr) & skin
        ys, xs = np.where(mn)
        per.append(_apply(M, np.stack([xs, ys], 1).astype(np.float32)) if len(xs) else np.zeros((0, 2), np.float32))
    tracks: list[dict] = []
    for i, pts in enumerate(per):
        used = set()
        for tr in tracks:
            last_i = max(tr)
            if not (0 < i - last_i <= 3) or not len(pts):
                continue
            dist = np.hypot(*(pts - tr[last_i]).T)
            j = int(np.argmin(dist))
            if dist[j] <= link and j not in used:
                tr[i] = pts[j]
                used.add(j)
        for j in range(len(pts)):
            if j not in used:
                tracks.append({i: pts[j]})
    # merge fragments of the same mole (non-overlapping in time, close in face space)
    tracks = [t for t in tracks if len(t) >= 3]
    tracks.sort(key=lambda t: min(t))
    merged = True
    while merged:
        merged = False
        for a in tracks:
            for b in tracks:
                if a is b or min(b) <= max(a) or min(b) - max(a) > merge_gap:
                    continue
                if np.hypot(*(b[min(b)] - a[max(a)])) <= link * 1.5:
                    a.update(b)
                    tracks = [t for t in tracks if t is not b]  # identity: list.remove compares numpy arrays
                    merged = True
                    break
            if merged:
                break
    out = []
    for tr in tracks:
        if len(tr) < min_len:
            continue
        ks = sorted(tr)
        full = {}
        for a, b in zip(ks[:-1], ks[1:]):
            for k in range(a, b):
                u = (k - a) / (b - a)
                full[k] = (1 - u) * tr[a] + u * tr[b]
        full[ks[-1]] = tr[ks[-1]]
        fr = {}
        for k, q in full.items():  # back to frame pixels
            if Ms[k] is None:
                continue
            Mi = cv2.invertAffineTransform(Ms[k])
            fr[k] = _apply(Mi, q[None])[0].astype(np.float32)
        if len(fr) >= min_len:
            out.append(fr)
    return out


def restore_detail(srcs: list[np.ndarray], ress: list[np.ndarray], lms_s: list, lms_r: list, fw: float, *,
                   offsets: np.ndarray | None = None, sigma_tex: float = 1.5, sigma_mole: float = 4.0,
                   progress: Progress = _noop) -> tuple[list, dict]:
    """Put the SOURCE's own skin detail back onto the lip-synced lower face (frequency separation).
    - texture (pores, stubble, grain): band < sigma_tex, warped by a temporally smoothed landmark TPS, everywhere
      on the skin except the lips/mouth opening (and nose), feathered
    - moles: tracked in the source, mapped into the synced frame (snapped to the model's own copy when it kept
      one), pasted with a wider band (< sigma_mole) so they keep their full contrast
    srcs/ress: uint8 RGB crops (same size); offsets: per-frame RGB color offset added to the result first.
    Returns (uint8 outputs, stats)."""
    # offsets: per-frame RGB offset (3,) or a full correction field (H, W, 3)
    off = ((lambda i: np.asarray(offsets[i], np.float32).reshape((-1, 3))[None] if np.ndim(offsets[i]) == 1
            else np.asarray(offsets[i], np.float32)) if offsets is not None else (lambda i: 0.0))
    res_f = lambda i: np.clip(ress[i].astype(np.float32) + off(i), 0, 255)  # noqa: E731
    n = len(srcs)
    H, W = srcs[0].shape[:2]
    ls, lr = _smooth_landmarks(lms_s), _smooth_landmarks(lms_r)
    grays = [cv2.cvtColor(s, cv2.COLOR_RGB2GRAY).astype(np.float32) for s in srcs]
    tracks = track_moles(grays, lms_s, fw)
    _log(progress, 0.66, "detail", f"{len(tracks)} mole track(s) in the source")
    gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    r_m = max(4, int(round(0.028 * fw)))  # mole disc radius (~6 px at a 217 px face)
    maps, pos = [], [dict() for _ in tracks]
    for i in range(n):
        mx, my = landmark_map(ls[i], lr[i], (H, W))
        maps.append((mx, my))
        gr = cv2.cvtColor(res_f(i).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        dr = _dog(gr)
        for t, tr in enumerate(tracks):
            if i not in tr:
                continue
            ps = tr[i]
            pr = ps.copy()
            for _ in range(4):  # invert the map by fixed-point iteration
                xi, yi = int(np.clip(round(pr[0]), 0, W - 1)), int(np.clip(round(pr[1]), 0, H - 1))
                pr = ps - np.array([mx[yi, xi] - xi, my[yi, xi] - yi], np.float32)
            # snap to the model's own copy of the mole if it kept one nearby
            x0, y0 = int(round(pr[0])) - 4, int(round(pr[1])) - 4
            if 0 <= x0 and 0 <= y0 and x0 + 9 <= W and y0 + 9 <= H:
                win = dr[y0:y0 + 9, x0:x0 + 9]
                k = np.unravel_index(np.argmin(win), win.shape)
                if win[k] < -5:
                    pr = np.array([x0 + k[1], y0 + k[0]], np.float32)
            pos[t][i] = pr
    for t in range(len(tracks)):  # temporal smoothing of target positions
        ks = sorted(pos[t])
        sm = {k: np.mean([pos[t][j] for j in range(k - 2, k + 3) if j in pos[t]], 0) for k in ks}
        pos[t] = sm
    # lips: the model renders them smoother than the camera; boost the fine band to the source's energy
    def lip_mask(lm):
        m = np.zeros((H, W), np.uint8)
        cv2.fillConvexPoly(m, cv2.convexHull(lm["outerLips"].astype(np.int32)), 1)
        inn = np.zeros((H, W), np.uint8)
        if "innerLips" in lm:
            cv2.fillConvexPoly(inn, cv2.convexHull(lm["innerLips"].astype(np.int32)), 1)
        return (cv2.erode(m, np.ones((5, 5), np.uint8)) > 0) & ~(cv2.dilate(inn, np.ones((5, 5), np.uint8)) > 0)
    e_s, e_r = [], []
    for i in range(0, n, 4):
        if lms_s[i] is None or lms_r[i] is None or "outerLips" not in lms_s[i] or "outerLips" not in lms_r[i]:
            continue
        gr = cv2.cvtColor(res_f(i).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
        ms, mr = lip_mask(lms_s[i]), lip_mask(lms_r[i])
        if ms.sum() > 50 and mr.sum() > 50:
            e_s.append(float((grays[i] - cv2.GaussianBlur(grays[i], (0, 0), 1.0))[ms].std()))
            e_r.append(float((gr - cv2.GaussianBlur(gr, (0, 0), 1.0))[mr].std()))
    lip_gain = float(np.clip(np.median(e_s) / max(1e-3, np.median(e_r)), 1.0, 1.6)) if e_s else 1.0
    outs, nm = [], []
    disc_k = (2 * r_m + 1, 2 * r_m + 1)
    for i in range(n):
        src, rr = srcs[i].astype(np.float32), res_f(i)
        mx, my = maps[i]
        out = rr.copy()
        if lms_s[i] is not None and lr[i] is not None and "nose" in lr[i] and "nose" in lms_s[i]:
            # texture band: source high-pass with lips/nose and mole discs removed, warped onto the result
            skin_s, ex_s = _skin_region(lms_s[i], (H, W), fw)
            keep_s = np.ones((H, W), np.float32)
            keep_s[ex_s] = 0
            for t, tr in enumerate(tracks):
                if i in tr:
                    cv2.circle(keep_s, (int(round(tr[i][0])), int(round(tr[i][1]))), r_m, 0, -1)
            keep_s = cv2.GaussianBlur(keep_s, (0, 0), 1.5)
            hp_s = np.clip(src - cv2.GaussianBlur(src, (0, 0), sigma_tex), -12, 12) * keep_s[..., None]
            hp_w = cv2.remap(hp_s, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            skin_r, ex_r = _skin_region(lr[i], (H, W), fw)
            wt = cv2.GaussianBlur((skin_r | (cv2.dilate(skin_r.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0)
                                   & ~ex_r).astype(np.float32), (0, 0), 0.03 * fw)
            wt *= 1 - cv2.GaussianBlur(ex_r.astype(np.float32), (0, 0), 0.02 * fw)
            hp_r = out - cv2.GaussianBlur(out, (0, 0), sigma_tex)
            out = out + wt[..., None] * (hp_w - hp_r)
        if lip_gain > 1.02 and lr[i] is not None and "outerLips" in lr[i]:
            lm_ = cv2.GaussianBlur(lip_mask(lr[i]).astype(np.float32), (0, 0), 1.5)
            out = out + (lip_gain - 1) * lm_[..., None] * (out - cv2.GaussianBlur(out, (0, 0), 1.0))
        # moles: replace the < sigma_mole band in a small disc with the source mole, translated
        lo_out = cv2.GaussianBlur(out, (0, 0), sigma_mole)
        src_hp = src - cv2.GaussianBlur(src, (0, 0), sigma_mole)
        placed = 0
        for t, tr in enumerate(tracks):
            if i not in tr or i not in pos[t]:
                continue
            ps, pr = tr[i], pos[t][i]
            disc = np.zeros((H, W), np.float32)
            cv2.circle(disc, (int(round(pr[0])), int(round(pr[1]))), r_m, 1.0, -1)
            disc = cv2.GaussianBlur(disc, disc_k, r_m / 2.5)
            # fade in/out at track ends so short tracks never pop
            disc *= min(1.0, (i - min(tr) + 1) / 3.0, (max(tr) - i + 1) / 3.0)
            M = np.float32([[1, 0, pr[0] - ps[0]], [0, 1, pr[1] - ps[1]]])
            sh = cv2.warpAffine(src_hp, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            out = out + disc[..., None] * ((lo_out + sh) - out)
            placed += 1
        nm.append(placed)
        outs.append(np.clip(out + 0.5, 0, 255).astype(np.uint8))
    return outs, {"mole_tracks": len(tracks), "moles_per_frame": round(float(np.mean(nm)) if nm else 0, 2),
                  "lip_gain": round(lip_gain, 3),
                  "sigma_tex": sigma_tex, "sigma_mole": sigma_mole, "mole_radius": r_m}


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
    import os
    if os.environ.get("RECAST_NO_FAL"):
        raise RuntimeError(f"lip-sync cache miss (key {key}) and RECAST_NO_FAL is set")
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
                   pad: float = 0.4, crf: float | None = None, room: float | None = None, qa_dir: Path | None = None,
                   detail: bool = True, face_source: Path | None = None, keyframe: float | None = None,
                   keyframe_dir: Path | None = None, mode: str = "sentence", word_pad: float = 0.25,
                   ramp_frames: int = 4, span: tuple[float, float] | None = None):
    """Returns `out`; with `keyframe` (seconds) it only composites around that frame and returns
    {"before", "after", "t"} mouth-crop JPGs in keyframe_dir (no encode). `face_source` (default: video) is the
    video whose face pixels are sent to lip sync: pass the pristine project source so preview and render share
    the cached lip-sync result.
    mode="words": replace only the word(s) [start, end] (transcript times); `new_audio` may be a list of takes
    (best pitch/duration fit is chosen); lip sync covers the new word +- `word_pad` s and blends in/out over
    `ramp_frames` frames where the synced and source mouth shapes agree best."""
    progress = progress or _noop
    takes = [Path(x) for x in new_audio] if isinstance(new_audio, (list, tuple)) else [Path(new_audio)]
    video, new_audio, out = Path(video), takes[0], Path(out)
    work = Path(work_dir) if work_dir else out.parent / f"{out.stem}_work"
    work.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    W, H, fps = info["width"], info["height"], info["fps"]
    t_start = time.time()

    if mode == "words":
        am = build_audio_words(video, start, end, takes, work, room=room, span=span, progress=progress)
        new_audio = Path(am["take"])
    else:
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
    if mode == "words":  # only the changed word +- word_pad
        pad = word_pad
        f0 = max(0, int(np.floor((am["new_on"] - word_pad) * fps)))
        f1 = min(info["nb_frames"], int(np.ceil((max(am["new_off"], am["w_off"]) + word_pad) * fps)))
    else:
        f0 = max(0, int(np.floor((cut_l - pad) * fps)))
        f1 = min(info["nb_frames"], int(np.ceil((cut_r + pad) * fps)))
    nF = f1 - f0
    _log(progress, 0.32, "face", f"tracking face in frames {f0}-{f1}")
    fsrc = Path(face_source) if face_source else video
    face_frames = [(Y.copy(), U.copy(), V.copy()) for Y, U, V in iter_yuv(fsrc, W, H, start_frame=f0, n_frames=nF)]
    nF = len(face_frames)
    rgbs = [yuv420_to_rgb(*fr) for fr in face_frames]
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
    # key on deterministic inputs only (pristine crop pixels, the new line's file, the slot), never on separated
    # audio samples, so preview and render (and re-renders) share one fal result
    h.update(_sha_file(new_audio).encode())
    h.update(f"{start:.3f}:{end:.3f}:{f0}:{nF}:{pad}".encode() + (b":words" if mode == "words" else b""))
    key = h.hexdigest()[:16]
    _log(progress, 0.38, "lipsync", f"crop {cw}x{chh} at ({cx0},{cy0}), {nF} frames, face {fw:.0f}px")
    raw_mp4, used = run_lipsync(crop_mp4, voc_win, work / "lipsync_raw.mp4", key, model, progress)
    res = _decode_rgb(raw_mp4, cw, chh)
    if abs(len(res) - nF) > 2:
        _log(progress, 0.62, "lipsync", f"result has {len(res)} frames vs {nF}; resampling by time")
    idx = np.clip(np.round(np.arange(nF) * len(res) / max(1, nF)).astype(int) if abs(len(res) - nF) > 2
                  else np.arange(nF), 0, len(res) - 1)

    # ---- 5. composite lower face
    _log(progress, 0.65, "composite", "compositing lower face (landmark hull, color match, source detail)")
    if keyframe is not None:  # preview: only the frames around the key frame
        kf = int(np.clip(round(keyframe * fps) - f0, 0, nF - 1))
        sel = list(range(max(0, kf - 12), min(nF, kf + 13)))
    else:
        sel = list(range(nF))
    if fsrc == video:
        frames = face_frames
    elif keyframe is not None:
        frames = {kf: next(iter_yuv(video, W, H, start_frame=f0 + kf, n_frames=1))}
    else:
        frames = [(Y.copy(), U.copy(), V.copy()) for Y, U, V in iter_yuv(video, W, H, start_frame=f0, n_frames=nF)]
    t_fr = (f0 + np.arange(nF) + 0.5) / fps
    lm_res = {i: face_landmarks(res[idx[i]]) for i in sel}
    blend_qa: dict = {}
    if mode == "words" and keyframe is None:
        a_t, blend_qa = _word_blend(lms, lm_res, fw, cx0, cy0, f0, fps, nF, am, ramp_frames)
    elif mode == "words":
        a_t = np.ones(nF)
    else:
        ramp_t = 0.06
        a_t = (np.clip((t_fr - (cut_l - ramp_t)) / (2 * ramp_t), 0, 1) * np.clip(((cut_r + ramp_t) - t_fr) / (2 * ramp_t), 0, 1))
        a_t = 0.5 - 0.5 * np.cos(np.pi * a_t)
    rng = np.random.default_rng(7)
    comp: dict = {}
    offs, stats = {}, []
    masks = {}
    for i in sel:
        src = rgbs[i][cy0:cy1, cx0:cx1]
        rr = res[idx[i]]
        lm_s = _shift(lms[i], cx0, cy0)
        lm_r = lm_res[i]
        nose = (lm_s or lm_r or {}).get("nose")
        y_top = float(nose[:, 1].max()) - 0.02 * fw if nose is not None else 0.0
        A = lower_face_mask((chh, cw), [lm_s, lm_r], fw, y_top) * float(a_t[i])
        masks[i] = A
        # color: per-channel median offset where the model should not have changed anything
        far = cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.25 * fw) | 1,) * 2, np.uint8)) == 0
        ring = (cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.6 * fw) | 1,) * 2, np.uint8)) > 0) & far
        cs = ring if ring.sum() > 500 else far
        offs[i] = np.median(src[cs].astype(np.float32) - rr[cs].astype(np.float32), axis=0) if cs.any() else np.zeros(3)
    offs_s = {i: np.mean([offs[j] for j in range(i - 2, i + 3) if j in offs], 0) for i in sel}
    tones, tone_stats = {}, []
    for i in sel:
        if masks[i].max() <= 0.002:
            continue
        region = cv2.dilate((masks[i] > 0.05 * masks[i].max()).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        rr_o = np.clip(res[idx[i]].astype(np.float32) + offs_s[i][None, None, :], 0, 255)
        tones[i] = tone_field(rgbs[i][cy0:cy1, cx0:cx1], rr_o, [_shift(lms[i], cx0, cy0), lm_res[i]], fw, region)
    tones = {i: np.mean([tones[j] for j in range(i - 1, i + 2) if j in tones], 0) for i in tones}
    for i in sorted(tones):
        m_ = masks[i] > 0.5 * masks[i].max()
        tone_stats.append([round(float(x), 2) for x in (tones[i][m_].mean(0) if m_.any() else np.zeros(3))])
    restored, dstats = None, {}
    if detail:
        rl, dstats = restore_detail([rgbs[i][cy0:cy1, cx0:cx1] for i in sel], [res[idx[i]] for i in sel],
                                    [_shift(lms[i], cx0, cy0) for i in sel], [lm_res[i] for i in sel], fw,
                                    offsets=[offs_s[i][None, None, :] + tones.get(i, 0.0) for i in sel],
                                    progress=progress)
        restored = dict(zip(sel, rl))
    for i in (sel if keyframe is None else [kf]):
        A = masks[i]
        if A.max() <= 0.002:
            continue
        src = rgbs[i][cy0:cy1, cx0:cx1]
        if restored is not None:  # source skin detail restored: its own grain came with it
            rr = restored[i]
            stats.append({"frame": f0 + i, "alpha_max": round(float(A.max()), 3),
                          "offset": [round(float(x), 2) for x in offs_s[i]], "grain_added": 0.0})
            comp[i] = _blend(frames[i], rr, A, cx0, cy0, cx1, cy1)
            continue
        rr = np.clip(res[idx[i]].astype(np.float32) + offs_s[i][None, None, :] + tones.get(i, 0.0), 0, 255)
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
        comp[i] = _blend(frames[i], rr, A, cx0, cy0, cx1, cy1)

    if keyframe is not None:
        kd = Path(keyframe_dir or work)
        kd.mkdir(parents=True, exist_ok=True)
        before = rgbs[kf]
        after = yuv420_to_rgb(*comp[kf]) if kf in comp else yuv420_to_rgb(*frames[kf])
        lm = lms[kf] or {"bbox": (cx0 + cw / 2 - fw / 2, cy0 + chh / 2 - fw / 2, fw, fw)}
        bx, by, bw_, bh_ = lm["bbox"]
        mx_, my_ = (lm["outerLips"].mean(0) if "outerLips" in lm else (bx + bw_ / 2, by + 0.75 * bh_))
        hw, hh = int(0.75 * fw), int(0.55 * fw)
        x0_, y0_ = int(np.clip(mx_ - hw, 0, W - 2 * hw)), int(np.clip(my_ - 0.8 * hh, 0, H - 2 * hh))
        outp = {}
        for name, im in (("before", before), ("after", after)):
            z = cv2.resize(im[y0_:y0_ + 2 * hh, x0_:x0_ + 2 * hw], None, fx=2, fy=2, interpolation=cv2.INTER_LANCZOS4)
            pth = kd / f"{name}.jpg"
            cv2.imwrite(str(pth), cv2.cvtColor(z, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 93])
            outp[name] = str(pth)
        outp["t"] = round((f0 + kf + 0.5) / fps, 2)
        _log(progress, 1.0, "preview", f"speech key frame at {outp['t']}s ({used})")
        return outp

    # ---- 6. encode full video
    _log(progress, 0.75, "assemble", "encoding")
    wri = YuvWriter(out, info, audio_from=mix_wav, crf=crf, x264=x264_settings(video))
    for fi, (Y, U, V) in enumerate(iter_yuv(video, W, H)):
        j = fi - f0
        if j in comp:
            wri.write(*comp[j])
        else:
            wri.write(Y, U, V)
    wri.close()

    qa.update({"lipsync_model": used, "crop": [cx0, cy0, cx1, cy1], "frames": [f0, f0 + nF], "face_w": fw,
               "result_frames": int(len(res)),
               "mean_color_offset": [round(float(x), 2) for x in np.mean(list(offs.values()), 0)],
               "grain_added_mean": round(float(np.mean([s["grain_added"] for s in stats])) if stats else 0, 2),
               "detail": dstats, "mode": mode, "blend": blend_qa, "tone_mean_rgb_per_frame": tone_stats,
               "secs": round(time.time() - t_start, 1)})
    qa["av_offset_ms"] = av_offset_ms(out, mix_wav, am)
    (work / "qa.json").write_text(json.dumps(qa, indent=1))
    (work / "frames.json").write_text(json.dumps(stats, indent=0))
    export_qa(video, out, work, qa_dir or (work / "qa"), qa, rgbs, f0, [cx0, cy0, cx1, cy1], am)
    _log(progress, 1.0, "assemble", f"speech replaced + lip sync ({used}) -> {out}; A/V offset {qa['av_offset_ms']} ms")
    return out


def _blend(frame, rr: np.ndarray, A: np.ndarray, cx0: int, cy0: int, cx1: int, cy1: int):
    """Alpha-blend an RGB crop into a YUV420 frame (luma at full res, chroma with a 2x2-averaged alpha)."""
    Y, U, V = frame
    Yr, Ur, Vr = rgb_to_yuv420(np.clip(rr, 0, 255).astype(np.uint8))
    Ac = cv2.resize(A, ((cx1 - cx0) // 2, (cy1 - cy0) // 2), interpolation=cv2.INTER_AREA)
    Yo, Uo, Vo = Y.copy(), U.copy(), V.copy()
    ys, xs = slice(cy0, cy1), slice(cx0, cx1)
    ys2, xs2 = slice(cy0 // 2, cy1 // 2), slice(cx0 // 2, cx1 // 2)
    Yo[ys, xs] = np.clip(Y[ys, xs] + A * (Yr.astype(np.float32) - Y[ys, xs]) + 0.5, 0, 255).astype(np.uint8)
    Uo[ys2, xs2] = np.clip(U[ys2, xs2] + Ac * (Ur.astype(np.float32) - U[ys2, xs2]) + 0.5, 0, 255).astype(np.uint8)
    Vo[ys2, xs2] = np.clip(V[ys2, xs2] + Ac * (Vr.astype(np.float32) - V[ys2, xs2]) + 0.5, 0, 255).astype(np.uint8)
    return Yo, Uo, Vo


def _mouth_shape(lm: dict | None, fw: float) -> np.ndarray | None:
    """Mouth opening, width and outer height as % of face width."""
    if lm is None or "innerLips" not in lm or "outerLips" not in lm:
        return None
    il, ol = lm["innerLips"], lm["outerLips"]
    return 100 * np.array([np.ptp(il[:, 1]), np.ptp(ol[:, 0]), np.ptp(ol[:, 1])]) / fw


def _word_blend(lms, lm_res, fw, cx0, cy0, f0, fps, nF, am, R):
    """Per-frame blend weight for word mode: 0 -> raised-cosine ramp (R frames) -> 1 over the new word -> ramp -> 0.
    Each ramp sits in the margin around the word where the synced mouth is closest to the source mouth (the audio
    there is the original, so both should say the same thing), so there is no pop in mouth shape."""
    dm = np.full(nF, np.nan)
    for i in range(nF):
        a = _mouth_shape(_shift(lms[i], cx0, cy0) if lms[i] is not None else None, fw)
        b = _mouth_shape(lm_res.get(i), fw)
        if a is not None and b is not None:
            dm[i] = float(abs(a[0] - b[0]) + 0.5 * abs(a[1] - b[1]) + 0.5 * abs(a[2] - b[2]))
    k_on = int(np.floor(am["new_on"] * fps)) - f0          # first frame of the new word
    k_off = int(np.ceil(max(am["new_off"], am["w_off"]) * fps)) - f0  # first frame after it
    R = max(2, min(R, k_on, nF - k_off))
    fill = np.nanmax(dm) if np.isfinite(dm).any() else 0.0
    d = np.where(np.isfinite(dm), dm, fill)
    s_in = min(range(0, max(1, k_on - R + 1)), key=lambda s_: d[s_:s_ + R].mean())
    s_out = min(range(k_off, max(k_off + 1, nF - R + 1)), key=lambda s_: d[s_:s_ + R].mean())
    w = np.zeros(nF)
    up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(1, R + 1) / (R + 1)))
    w[s_in:s_in + R] = up
    w[s_in + R:s_out] = 1.0
    w[s_out:s_out + R] = up[::-1]
    qa = {"ramp_in_frames": [f0 + s_in, f0 + s_in + R - 1], "ramp_out_frames": [f0 + s_out, f0 + s_out + R - 1],
          "mouth_delta_in_pct": round(float(d[s_in:s_in + R].mean()), 2),
          "mouth_delta_out_pct": round(float(d[s_out:s_out + R].mean()), 2),
          "mouth_delta_word_pct": round(float(np.nanmean(dm[max(0, k_on):k_off])) if k_off > k_on else 0.0, 2),
          "mouth_delta_per_frame": [None if not np.isfinite(x) else round(float(x), 2) for x in dm]}
    return w, qa


def tone_field(src: np.ndarray, res: np.ndarray, lms: list, fw: float, region: np.ndarray, clip: float = 12.0) -> np.ndarray:
    """Smooth RGB correction (H, W, 3) that brings the model's low-frequency skin tone back to the source's.
    The lip-sync model regenerates the lower face slightly warmer/flatter than the camera; a single offset measured
    outside the face cannot fix that. Estimated on flat skin inside `region` (not lips/mouth, not edges such as the
    jaw line), interpolated over the mouth by normalized convolution, so the mouth content stays the model's."""
    H, W = src.shape[:2]
    s32, r32 = src.astype(np.float32), res.astype(np.float32)
    mouth = np.zeros((H, W), np.uint8)
    for lm in lms:
        if lm is not None and "outerLips" in lm:
            cv2.fillConvexPoly(mouth, cv2.convexHull(lm["outerLips"].astype(np.int32)), 1)
    mouth = cv2.dilate(mouth, np.ones((int(0.12 * fw) | 1,) * 2, np.uint8)) > 0
    g = lambda im: cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY).astype(np.float32), (0, 0), 1.5)  # noqa: E731
    grad = lambda x: np.hypot(cv2.Sobel(x, cv2.CV_32F, 1, 0), cv2.Sobel(x, cv2.CV_32F, 0, 1))  # noqa: E731
    flat = np.exp(-np.maximum(grad(g(src)), grad(g(res))) / 25.0)
    w = (region & ~mouth).astype(np.float32) * flat
    d = np.clip(s32 - r32, -2 * clip, 2 * clip)
    def ncon(sg):  # normalized convolution: weighted local mean of the difference, and the local weight
        wb = cv2.GaussianBlur(w, (0, 0), sg)[..., None]
        return cv2.GaussianBlur(d * w[..., None], (0, 0), sg) / np.maximum(wb, 1e-4), wb
    fine, wf = ncon(0.08 * fw)    # where there is skin nearby
    coarse, _ = ncon(0.2 * fw)    # fills across the mouth and where the region has no flat skin
    k = np.clip(wf / 0.3, 0, 1)
    return np.clip(fine * k + coarse * (1 - k), -clip, clip)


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
    ap.add_argument("--audio", required=True, type=Path, nargs="+",
                    help="new line (voice only); words mode: one or more takes of the new word(s)")
    ap.add_argument("--mode", choices=["sentence", "words"], default="sentence",
                    help="words: --start/--end are the original word(s) to replace (transcript times)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--no-lipsync", action="store_true")
    ap.add_argument("--model", default=None, help=f"fal lip-sync endpoint (default tries {LIPSYNC_MODELS})")
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--qa-dir", type=Path, default=None)
    ap.add_argument("--room", type=float, default=None,
                    help="room match wet level for the new line (default: auto from the original's word-end tails; 0=off)")
    ap.add_argument("--no-detail", action="store_true", help="skip the source skin-detail restore")
    ap.add_argument("--face-source", type=Path, default=None,
                    help="pristine source for the lip-sync crop when --video is an already-edited render")
    a = ap.parse_args()
    replace_speech(a.video, a.start, a.end, a.audio if a.mode == "words" else a.audio[0], a.out,
                   lipsync=not a.no_lipsync, work_dir=a.work, model=a.model, qa_dir=a.qa_dir, room=a.room,
                   detail=not a.no_detail, face_source=a.face_source, mode=a.mode)


if __name__ == "__main__":
    main()
