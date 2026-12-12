"""Speech mode "full": replace his ENTIRE vocal stem in a clip with a new dry vocal, then lip sync the whole clip.

Audio (build_audio_full):
  demucs vocals/bg over the whole clip; new vocal placed at its offset; per sentence a constant formant-preserving
  pitch lift towards his own F0 (capped); EQ, band limit, dynamics, room/echo and loudness matched to HIS stem;
  a continuous synthetic room-tone bed (the stem carried the room floor); short room-tone fades at both clip ends.
  out = bg + new + bed  (nothing of his voice is left)

Video (lipsync_full):
  face landmarks for every frame (streamed), one crop box for the clip, one lip-sync call (LatentSync, sync-2, ...),
  then a block-wise lower-face composite (48-frame blocks with context) with the same pieces as speech.py: landmark
  hull, colour offset, tone field, source skin detail restore. Crops live in on-disk memmaps (8 GB machine).

  python -m engine.speech_full --video clip.mp4 --vocal new.wav --offset -0.02 --alignment a.json \
      --model fal-ai/latentsync --out out.mp4 --work work/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf

from .speech import (CACHE, _blend, _edge_fade, _log, _lowpass, _mouth_shape, _noop, _sha_file, _shift, _st,
                     decode_audio, env_db, eq_match, f0_track, face_landmarks, load_env, lower_face_mask, lufs,
                     match_dynamics, restore_detail, room_match, room_tone, separate_vocals, source_cutoff,
                     tone_field)
from .video import YuvWriter, iter_yuv, probe, x264_settings, yuv420_to_rgb

PRICE_PER_S = {"fal-ai/latentsync": 0.005, "fal-ai/sync-lipsync": 0.7 / 60, "fal-ai/sync-lipsync/v2": 3.0 / 60,
               "fal-ai/sync-lipsync/v3": 8.0 / 60}


# ------------------------------------------------------------------ audio

def _median_f0(x: np.ndarray, sr: int, a: float, b: float) -> float:
    seg = x[max(0, int(a * sr)): int(b * sr)]
    if len(seg) < int(0.2 * sr):
        return float("nan")
    _, f = f0_track(seg, sr)
    f = f[np.isfinite(f)]
    return float(np.median(f)) if len(f) > 10 else float("nan")


def build_audio_full(video: Path, vocal: Path, work: Path, *, offset: float = 0.0, sentences: list[dict] | None = None,
                     win_start: float = 0.0, pitch_cap: float = 0.0, pitch_frac: float = 0.7, fade_in: float = 0.15,
                     fade_out: float = 0.2, room: float | None = None, progress=_noop) -> dict:
    """offset: clip time of the vocal's sample 0. sentences: alignment 'sentences' (windowStart/End in vocal time,
    origStart/End in source time); win_start: source time of the clip's t=0."""
    work.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    sr, ch = info.get("a_sample_rate") or 44100, info.get("a_channels") or 2
    mix = decode_audio(video, sr, ch)
    n = len(mix)
    _log(progress, 0.02, "separate", f"demucs vocals for the whole clip ({n / sr:.2f}s)")
    voc = separate_vocals(mix, sr, work / f"vocals_0_{n}.wav", progress)
    bg = mix - voc
    vm = voc.mean(1)
    new0 = decode_audio(vocal, sr, 1)[:, 0].astype(np.float64)
    new0 -= new0.mean()
    # place on the clip timeline
    new = np.zeros(n)
    i0 = int(round(offset * sr))
    s0, d0 = max(0, -i0), max(0, i0)
    k = min(len(new0) - s0, n - d0)
    new[d0:d0 + k] = new0[s0:s0 + k]
    # per-sentence pitch lift towards his own register (constant per sentence: Rubber Band with a varying shift
    # jumps between blocks = clicks)
    lifts = []
    if sentences:
        import pedalboard
        for s in sentences:
            a, b = s["windowStart"] + offset, s["windowEnd"] + offset          # clip time of the new sentence
            ha, hb = s["origStart"] - win_start, s["origEnd"] - win_start      # clip time of his sentence
            f_his, f_new = _median_f0(vm, sr, ha, hb), _median_f0(new, sr, a, b)
            gap = _st(f_his) - _st(f_new) if np.isfinite(f_his) and np.isfinite(f_new) else 0.0
            lift = float(np.clip(pitch_frac * gap, 0.0, pitch_cap)) if gap > 1.0 else 0.0
            row = {"slot": s.get("slot"), "his_f0": round(f_his, 1), "new_f0": round(f_new, 1), "gap_st": round(gap, 2),
                   "lift_st": round(lift, 2)}
            if lift > 0:
                p0, p1 = max(0, int((a - 0.08) * sr)), min(n, int((b + 0.15) * sr))
                seg = new[p0:p1].astype(np.float32)
                sh = pedalboard.time_stretch(seg[None], sr, stretch_factor=1.0, pitch_shift_in_semitones=lift,
                                             high_quality=True, preserve_formants=True)[0][:p1 - p0]
                sh = np.r_[sh, np.zeros(p1 - p0 - len(sh), np.float32)]
                fade = np.ones(p1 - p0)
                m = int(0.03 * sr)
                fade[:m] = np.linspace(0, 1, m)
                fade[-m:] = np.linspace(1, 0, m)
                new[p0:p1] = fade * sh + (1 - fade) * new[p0:p1]  # edges are silence (sentence pads)
                row["f0_after"] = round(_median_f0(new, sr, a, b), 1)
            lifts.append(row)
            _log(progress, 0.08, "voice", f"sentence {row['slot']}: his {row['his_f0']} Hz, new {row['new_f0']} Hz "
                                          f"-> lift {row['lift_st']:+.2f} st")
    # tone, band limit, dynamics, room: all against HIS stem over the clip
    new, bands = eq_match(new.astype(np.float32), voc, sr)
    fc = source_cutoff(mix, sr)
    if fc:
        new = _lowpass(new, sr, fc)
    new, dyn = match_dynamics(new, voc, sr)
    dry_n = len(new)
    # gate 0.2 dB (not 0.5): over a whole clip the tails are measured on ~50 word ends each, so a 0.5 dB longer
    # tail on his side is real; at 0.5 the decision flipped on a one-frame window shift
    new, room_info = room_match(new, voc, sr, wet=room, gate_db=0.2)
    new = np.asarray(new)[:n]
    if len(new) < n:
        new = np.r_[new, np.zeros(n - len(new), new.dtype)]
    l_ref, l_new = lufs(voc, sr), lufs(np.repeat(new[:, None], ch, 1), sr)
    gain_db = float(np.clip(l_ref - l_new, -18, 18))
    new = new * 10 ** (gain_db / 20)
    rms_ch = np.sqrt((voc.astype(np.float64) ** 2).mean(0) + 1e-12)
    new_st = new[:, None] * (rms_ch / rms_ch.mean())[None, :]
    bed, bed_info = room_tone(voc, sr, n, seed=1)
    out = bg + new_st + bed
    voc_out = new_st + bed
    # standalone clip: room-tone fade at both ends
    env = np.ones(n)
    a_, b_ = int(fade_in * sr), int(fade_out * sr)
    env[:a_] = 0.5 - 0.5 * np.cos(np.pi * np.arange(a_) / a_)
    env[n - b_:] = 0.5 + 0.5 * np.cos(np.pi * np.arange(b_) / b_)
    out *= env[:, None]
    voc_out *= env[:, None]
    peak = float(np.abs(out).max())
    if peak > 0.98:
        out = np.where(np.abs(out) > 0.9, np.sign(out) * (0.9 + 0.1 * np.tanh((np.abs(out) - 0.9) / 0.1)), out)
    sf.write(work / "mix_out.wav", out.astype(np.float32), sr, subtype="FLOAT")
    sf.write(work / "voc_out.wav", voc_out.astype(np.float32), sr, subtype="FLOAT")
    # where the new vocal is silent (mouth should rest): 10 ms env of the new voice
    t, d = env_db(new, sr, hop=0.01, win=0.03)
    quiet = d < d.max() - 35
    meta = {"mode": "full", "sr": sr, "channels": ch, "offset": offset, "pitch": lifts, "eq_db": bands,
            "source_cutoff_hz": round(fc) if fc else None, "dynamics": dyn, "room": room_info,
            "lufs_his": round(l_ref, 2), "lufs_new_before_gain": round(l_new, 2), "gain_db": round(gain_db, 2),
            "room_tone_bed": bed_info, "fades_s": [fade_in, fade_out], "peak": round(peak, 3),
            "dry_len": dry_n, "quiet_frac": round(float(quiet.mean()), 3),
            "quiet_mask_10ms": quiet.astype(int).tolist()}
    (work / "audio.json").write_text(json.dumps(meta, indent=1))
    _log(progress, 0.2, "voice", f"loudness his {l_ref:.1f} LUFS, new {l_new:.1f} -> gain {gain_db:+.1f} dB; room "
                                 f"wet {room_info.get('wet')}; bed {bed_info['bed_db']} dB")
    return meta


# ------------------------------------------------------------------ lip sync

def run_lipsync_model(crop: Path, audio: Path, model: str, key: str, out: Path, progress=_noop, seed: int = 7) -> Path:
    """One fal lip-sync call with the model's own arguments; cached in lipsync_cache."""
    import os
    CACHE.mkdir(parents=True, exist_ok=True)
    cp = CACHE / f"{model.replace('/', '_')}_{key}.mp4"
    if cp.exists():
        out.write_bytes(cp.read_bytes())
        _log(progress, 0.5, "lipsync", f"{model}: cached result")
        return out
    if os.environ.get("RECAST_NO_FAL"):
        raise RuntimeError(f"lip-sync cache miss ({model}, key {key}) and RECAST_NO_FAL is set")
    load_env()
    import fal_client
    import httpx

    def up(p):
        for k in range(5):
            try:
                return fal_client.upload_file(str(p))
            except (httpx.TimeoutException, httpx.NetworkError):
                if k == 4:
                    raise
                time.sleep(5 * (k + 1))
    args = {"video_url": up(crop), "audio_url": up(audio)}
    if "latentsync" in model:
        args.update({"guidance_scale": 1.5, "seed": seed})
    elif "sync-lipsync" in model:
        args.update({"sync_mode": "cut_off"})
        if model.endswith("/v2"):
            args["model"] = "lipsync-2"
    t0 = time.time()
    _log(progress, 0.3, "lipsync", f"{model}: submitting ({crop.stat().st_size / 1e6:.1f} MB crop)")
    res = fal_client.subscribe(model, arguments=args, with_logs=False)
    r = httpx.get(res["video"]["url"], timeout=600, follow_redirects=True)
    r.raise_for_status()
    cp.write_bytes(r.content)
    out.write_bytes(r.content)
    _log(progress, 0.5, "lipsync", f"{model}: done in {time.time() - t0:.0f}s")
    return out


def _memmap(path: Path, n: int, h: int, w: int, mode: str = "w+"):
    return np.lib.format.open_memmap(path, mode=mode, dtype=np.uint8, shape=(n, h, w, 3))


def lipsync_full(video: Path, voc_wav: Path, out: Path, work: Path, *, model: str = "fal-ai/latentsync",
                 audio_for_out: Path | None = None, detail: bool = True, block: int = 48, ctx: int = 4,
                 crf: float = 14, qa_frames: list[int] | None = None, progress=_noop) -> dict:
    info = probe(video)
    W, H, fps = info["width"], info["height"], info["fps"]
    N = info["nb_frames"]
    work.mkdir(parents=True, exist_ok=True)
    # 1. landmarks, every frame (streamed)
    lm_path = work / "landmarks_src.json"
    if lm_path.exists():
        lms = [None if x is None else {k: np.array(v) if k != "bbox" else tuple(v) for k, v in x.items()}
               for x in json.loads(lm_path.read_text())]
    else:
        lms = [face_landmarks(yuv420_to_rgb(*[p.copy() for p in pl])) for pl in iter_yuv(video, W, H)]
        lm_path.write_text(json.dumps([None if x is None else {k: (np.asarray(v).tolist()) for k, v in x.items()}
                                       for x in lms]))
    N = len(lms)
    ok = [l for l in lms if l is not None]
    if len(ok) < 0.9 * N:
        raise RuntimeError(f"face in only {len(ok)}/{N} frames")
    bbs = np.array([l["bbox"] for l in ok])
    fw = float(np.median(bbs[:, 2]))
    x0, y0 = bbs[:, 0].min(), bbs[:, 1].min()
    x1, y1 = (bbs[:, 0] + bbs[:, 2]).max(), (bbs[:, 1] + bbs[:, 3]).max()
    cx0 = int(max(0, x0 - 0.5 * fw)) // 16 * 16
    cy0 = int(max(0, y0 - 0.45 * fw)) // 16 * 16
    cx1 = min(W, int(np.ceil((x1 + 0.5 * fw) / 16)) * 16)
    cy1 = min(H, int(np.ceil((y1 + 0.6 * fw) / 16)) * 16)
    cw, chh = cx1 - cx0, cy1 - cy0
    _log(progress, 0.05, "face", f"{N} frames, face {fw:.0f}px, crop {cw}x{chh} at ({cx0},{cy0})")
    # 2. source crops -> memmap + crop.mp4 (deterministic key)
    src_mm = work / "src_crops.npy"
    crop_mp4 = work / "crop.mp4"
    if not (src_mm.exists() and crop_mp4.exists()):
        S = _memmap(src_mm, N, chh, cw)
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{cw}x{chh}",
                              "-r", f"{info['fps_num']}/{info['fps_den']}", "-i", "-", "-c:v", "libx264", "-preset",
                              "medium", "-crf", "10", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(crop_mp4)],
                             stdin=subprocess.PIPE)
        for i, pl in enumerate(iter_yuv(video, W, H)):
            c = np.ascontiguousarray(yuv420_to_rgb(*[q.copy() for q in pl])[cy0:cy1, cx0:cx1])
            S[i] = c
            p.stdin.write(c.tobytes())
        p.stdin.close()
        p.wait()
        S.flush()
        del S
    S = np.load(src_mm, mmap_mode="r")
    # LatentSync works in 16-frame batches and silently DROPS the remainder (394 -> 384, 250 -> 240 frames): send a
    # crop padded to a multiple of 16 with mirrored frames (continuous motion) + silence, keep the first N frames
    n_send, send_mp4 = N, crop_mp4
    if "latentsync" in model and N % 16:
        n_send = int(np.ceil(N / 16)) * 16
        send_mp4 = work / f"crop_pad{n_send}.mp4"
        if not send_mp4.exists():
            p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                                  f"{cw}x{chh}", "-r", f"{info['fps_num']}/{info['fps_den']}", "-i", "-", "-c:v",
                                  "libx264", "-preset", "medium", "-crf", "10", "-pix_fmt", "yuv420p", "-movflags",
                                  "+faststart", str(send_mp4)], stdin=subprocess.PIPE)
            for i in list(range(N)) + [N - 2 - k for k in range(n_send - N)]:
                p.stdin.write(np.ascontiguousarray(S[max(0, i)]).tobytes())
            p.stdin.close()
            p.wait()
    # mono 16-bit lip-sync audio of exactly the sent length
    v, sr = sf.read(voc_wav, dtype="float32", always_2d=True)
    v = v.mean(1)[: int(round(N / fps * sr))]
    v = np.r_[v, np.zeros(max(0, int(round(n_send / fps * sr)) - len(v)), np.float32)]
    a_wav = work / "voc_sync.wav"
    sf.write(a_wav, v, sr, subtype="PCM_16")
    key = hashlib.sha1((_sha_file(send_mp4) + _sha_file(a_wav) + model).encode()).hexdigest()[:16]
    raw = run_lipsync_model(send_mp4, a_wav, model, key, work / f"lipsync_{model.replace('/', '_')}.mp4", progress)
    # 3. result crops -> memmap (time-resampled if the model returned a different frame count)
    res_mm = work / f"res_{key}.npy"
    if not res_mm.exists():
        tmp = work / f"res_tmp_{key}.npy"
        frames_r = []
        R = None
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(raw), "-vf", f"scale={cw}:{chh}:flags=lanczos",
                              "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        R = _memmap(tmp, N + 64, chh, cw)
        m = 0
        while True:
            b = p.stdout.read(cw * chh * 3)
            if len(b) < cw * chh * 3 or m >= N + 64:
                break
            R[m] = np.frombuffer(b, np.uint8).reshape(chh, cw, 3)
            m += 1
        p.wait()
        # frame i of the result IS frame i of the crop (sync models keep the fps; a short result is a truncation,
        # never a time-stretch: stretching put the lips of frame i-7 on frame i). Only a different fps is resampled.
        if m < N:
            _log(progress, 0.5, "lipsync", f"WARNING {model} returned {m}/{N} frames; the last {N - m} keep the "
                                           "nearest result frame")
        idx = np.arange(N) if m >= 0.8 * N else np.round(np.arange(N) * m / N).astype(int)
        idx = np.clip(idx, 0, m - 1)
        Rf = _memmap(res_mm, N, chh, cw)
        for i in range(N):
            Rf[i] = R[idx[i]]
        Rf.flush()
        del R, Rf
        tmp.unlink()
        frames_r.append(m)
    R = np.load(res_mm, mmap_mode="r")
    lmr_path = work / f"landmarks_res_{key}.json"
    if lmr_path.exists():
        lm_res = [None if x is None else {k: np.array(v) if k != "bbox" else tuple(v) for k, v in x.items()}
                  for x in json.loads(lmr_path.read_text())]
    else:
        lm_res = [face_landmarks(np.ascontiguousarray(R[i])) for i in range(N)]
        lmr_path.write_text(json.dumps([None if x is None else {k: np.asarray(v).tolist() for k, v in x.items()}
                                        for x in lm_res]))
    lm_s = [_shift(l, cx0, cy0) if l is not None else None for l in lms]
    # 4. block-wise composite + streamed encode
    _log(progress, 0.6, "composite", f"lower face over {N} frames in blocks of {block}")
    w = YuvWriter(out, info, audio_from=audio_for_out or video, crf=crf, x264=x264_settings(video))
    qa_rows, offs_all, shapes = [], {}, []
    for b0 in range(0, N, block):
        b1 = min(N, b0 + block)
        c0, c1 = max(0, b0 - ctx), min(N, b1 + ctx)
        rng_ = range(c0, c1)
        masks, offs, tones = {}, {}, {}
        for i in rng_:
            src, rr = np.asarray(S[i]), np.asarray(R[i])
            ls, lr = lm_s[i], lm_res[i]
            nose = (ls or lr or {}).get("nose")
            y_top = float(nose[:, 1].max()) - 0.02 * fw if nose is not None else 0.0
            A = lower_face_mask((chh, cw), [ls, lr], fw, y_top)
            masks[i] = A
            far = cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.25 * fw) | 1,) * 2, np.uint8)) == 0
            ring = (cv2.dilate((A > 0.003).astype(np.uint8), np.ones((int(0.6 * fw) | 1,) * 2, np.uint8)) > 0) & far
            cs = ring if ring.sum() > 500 else far
            offs[i] = np.median(src[cs].astype(np.float32) - rr[cs].astype(np.float32), 0) if cs.any() else np.zeros(3)
        offs_s = {i: np.mean([offs[j] for j in range(i - 2, i + 3) if j in offs], 0) for i in rng_}
        for i in rng_:
            region = cv2.dilate((masks[i] > 0.05).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            rr_o = np.clip(np.asarray(R[i]).astype(np.float32) + offs_s[i][None, None, :], 0, 255)
            tones[i] = tone_field(np.asarray(S[i]), rr_o, [lm_s[i], lm_res[i]], fw, region)
        tones_s = {i: np.mean([tones[j] for j in range(i - 1, i + 2) if j in tones], 0) for i in rng_}
        corr = [offs_s[i][None, None, :] + tones_s[i] for i in rng_]
        if detail:
            outs, dstats = restore_detail([np.asarray(S[i]) for i in rng_], [np.asarray(R[i]) for i in rng_],
                                          [lm_s[i] for i in rng_], [lm_res[i] for i in rng_], fw, offsets=corr)
        else:
            outs = [np.clip(np.asarray(R[i]).astype(np.float32) + c, 0, 255).astype(np.uint8) for i, c in zip(rng_, corr)]
            dstats = {}
        for i in range(b0, b1):
            offs_all[i] = offs_s[i]
            a = _mouth_shape(lm_s[i], fw)
            r_ = _mouth_shape(lm_res[i], fw)
            shapes.append([None if a is None else a.tolist(), None if r_ is None else r_.tolist()])
        qa_rows.append({"block": [b0, b1], **{k: dstats.get(k) for k in ("lip_gain", "moles_per_frame", "mole_tracks")}})
        comp = {i: outs[i - c0] for i in range(b0, b1)}
        for i, pl in enumerate(iter_yuv(video, W, H, b0, b1 - b0)):
            f = b0 + i
            w.write(*_blend(pl, comp[f], masks[f], cx0, cy0, cx1, cy1))
        _log(progress, 0.6 + 0.38 * b1 / N, "composite", f"frames {b0}-{b1}")
    w.close()
    qa = {"model": model, "key": key, "frames": N, "crop": [cx0, cy0, cw, chh], "face_px": round(fw), "blocks": qa_rows,
          "cost_usd": round(PRICE_PER_S.get(model, 0) * n_send / fps, 3), "mouth_shapes_pct": shapes,
          "color_offset_median": np.median(np.array(list(offs_all.values())), 0).tolist()}
    (work / f"qa_{model.replace('/', '_')}.json").write_text(json.dumps(qa))
    return qa


# ------------------------------------------------------------------ whole pipeline (api.render, Replace.mode "full")

LIPSYNC_MODELS = {"latentsync": "fal-ai/latentsync", "sync-2": "fal-ai/sync-lipsync/v2",
                  "sync-3": "fal-ai/sync-lipsync/v3"}
DEFAULT_LIPSYNC = "sync-3"  # best quality (user decision, round 5); latentsync / sync-2 for cheap tests


def replace_full(video: Path, start: float, end: float, vocal: Path, out: Path, work: Path, *,
                 sentences: list[dict] | None = None, lipsync: bool = True, model: str = DEFAULT_LIPSYNC,
                 crf: float | None = None, xf: float = 0.05, progress=_noop) -> dict:
    """Replace.mode 'full' on a whole video: the vocal's t=0 is `start`. The window [start, end] (frame-exact) is
    re-voiced and lip-synced on its own, then spliced back with an equal-power crossfade of `xf` s inside each
    window edge (the edges are pauses by contract). A window that is the whole video is treated as a standalone
    cut: room-tone fades at both ends instead of crossfades. Returns qa (audio meta + lip sync qa)."""
    model = LIPSYNC_MODELS.get(model, model)
    info = probe(video)
    W, H, fps, N = info["width"], info["height"], info["fps"], info["nb_frames"]
    f0, f1 = max(0, int(round(start * fps))), min(N, int(round(end * fps)))
    whole = f0 <= 1 and f1 >= N - 1
    if whole:
        f0, f1 = 0, N
    t0 = f0 / fps
    wd = Path(work) / f"full_{f0}_{f1}"  # landmarks / crops / demucs caches are per window
    wd.mkdir(parents=True, exist_ok=True)
    if whole:
        sub = Path(video)
    else:
        sub = wd / "window.mov"  # PCM audio: no extra AAC generation before separation
        if not sub.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-filter_complex",
                            f"[0:v]trim=start_frame={f0}:end_frame={f1},setpts=PTS-STARTPTS[v];"
                            f"[0:a]atrim=start={t0:.6f}:end={f1 / fps:.6f},asetpts=PTS-STARTPTS[a]",
                            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "slow", "-crf", "9",
                            "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", info["color_space"],
                            "-color_primaries", info["color_primaries"], "-color_trc", info["color_transfer"],
                            "-c:a", "pcm_s16le", str(sub)], check=True)
    _log(progress, 0.01, "voice", f"full re-voice of frames {f0}-{f1} ({(f1 - f0) / fps:.2f}s)"
                                  + (" = the whole clip" if whole else ""))
    meta = build_audio_full(sub, vocal, wd, offset=start - t0, sentences=sentences, win_start=t0,
                            fade_in=0.15 if whole else 0.0, fade_out=0.2 if whole else 0.0, progress=progress)
    win_out = Path(out) if whole else wd / "window_out.mp4"
    if lipsync:
        lq = lipsync_full(sub, wd / "voc_out.wav", win_out, wd, model=model, audio_for_out=wd / "mix_out.wav",
                          crf=(crf if crf is not None else 14) if whole else 10, progress=progress)
    else:
        lq = None
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(sub), "-i", str(wd / "mix_out.wav"), "-map", "0:v:0",
                        "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", str(win_out)], check=True)
    if not whole:
        # audio: original outside, the new mix inside, equal-power crossfades just inside the window edges
        sr, ch = meta["sr"], meta["channels"]
        orig = decode_audio(video, sr, ch).astype(np.float64)
        new, _ = sf.read(wd / "mix_out.wav", dtype="float64", always_2d=True)
        i0 = int(round(t0 * sr))
        k = min(len(new), len(orig) - i0)
        w = np.ones(k)
        m = min(int(xf * sr), k // 4)
        ramp = np.sin(0.5 * np.pi * (np.arange(m) + 0.5) / m)
        w[:m], w[k - m:] = ramp, ramp[::-1]
        seg = orig[i0:i0 + k]
        orig[i0:i0 + k] = new[:k] * w[:, None] + seg * np.sqrt(np.maximum(0, 1 - w ** 2))[:, None]
        aw = wd / "spliced_audio.wav"
        sf.write(aw, orig.astype(np.float32), sr, subtype="FLOAT")
        wr = YuvWriter(Path(out), info, audio_from=aw, crf=crf, x264=x264_settings(video))
        parts = ([iter_yuv(video, W, H, 0, f0)] if f0 > 0 else []) + [iter_yuv(win_out, W, H, 0, f1 - f0)] + (
            [iter_yuv(video, W, H, f1, N - f1)] if f1 < N else [])
        for it in parts:
            for pl in it:
                wr.write(*pl)
        wr.close()
    qa = {"mode": "full", "window_frames": [f0, f1], "whole": whole, "audio": {k: v for k, v in meta.items()
                                                                            if k != "quiet_mask_10ms"},
          "lipsync": None if lq is None else {k: v for k, v in lq.items() if k not in ("mouth_shapes_pct", "blocks")},
          "lipsync_model": model if lipsync else None}
    (wd / "qa.json").write_text(json.dumps(qa, indent=1, default=str))
    return qa


def main():
    ap = argparse.ArgumentParser(description="Replace the whole vocal of a clip + lip sync it")
    ap.add_argument("--video", required=True, type=Path)
    ap.add_argument("--vocal", required=True, type=Path)
    ap.add_argument("--offset", type=float, default=0.0, help="clip time of the vocal's first sample")
    ap.add_argument("--alignment", type=Path)
    ap.add_argument("--win-start", type=float, default=0.0, help="source time of the clip's t=0")
    ap.add_argument("--model", default="fal-ai/latentsync")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--no-lipsync", action="store_true")
    a = ap.parse_args()
    pr = lambda f, s, m: print(f"[{s} {100 * f:.0f}%] {m}", flush=True)  # noqa: E731
    sents = json.loads(a.alignment.read_text())["sentences"] if a.alignment else None
    build_audio_full(a.video, a.vocal, a.work, offset=a.offset, sentences=sents, win_start=a.win_start, progress=pr)
    if a.no_lipsync:
        return
    lipsync_full(a.video, a.work / "voc_out.wav", a.out, a.work, model=a.model, audio_for_out=a.work / "mix_out.wav",
                 progress=pr)


if __name__ == "__main__":
    main()
