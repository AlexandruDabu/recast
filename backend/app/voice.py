"""Creator voice: ElevenLabs instant voice clone (default) with stock-voice fallback, + duration-matched TTS.

Clone sample: the creator's speech from every project of the same creator (sentence ranges from the transcript),
cleaned with Demucs (vocals stem), concatenated (~60s+). The voice_id is cached in projects/<id>/voice.json and
per creator in projects/_voices/<creator>.json so we never create duplicates."""
import re
import subprocess
import sys
from pathlib import Path

import httpx

from . import media, storage
from .config import ELEVENLABS_API_KEY, FFMPEG, PROJECTS_DIR

API = "https://api.elevenlabs.io/v1"
STOCK_VOICE = ("JBFqnCBsd6RMkjVDRZzb", "George (stock multilingual)")  # ElevenLabs premade voice
TTS_MODEL = "eleven_multilingual_v2"
LANG = {"ron": "ro", "romanian": "ro", "eng": "en", "english": "en"}


def _h() -> dict:
    return {"xi-api-key": ELEVENLABS_API_KEY}


def subscription() -> dict:
    r = httpx.get(f"{API}/user/subscription", headers=_h(), timeout=15)
    r.raise_for_status()
    return r.json()


def _creator_key(p: dict) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (p.get("creator") or p["id"]).lower()).strip("-") or p["id"]


def _voice_exists(voice_id: str) -> bool:
    try:
        return httpx.get(f"{API}/voices/{voice_id}", headers=_h(), timeout=15).status_code == 200
    except httpx.HTTPError:
        return False


def _clean_speech(p: dict, work: Path, log) -> Path | None:
    """Demucs vocals of this project's audio, cut to transcript sentences -> speech.wav."""
    pdir = storage.project_dir(p["id"])
    audio = pdir / "audio.mp3"
    if not audio.exists() or not p.get("transcript"):
        return None
    out = work / f"{p['id']}_speech.wav"
    if out.exists():
        return out
    vocals = work / "htdemucs" / "audio" / "vocals.wav"
    if not vocals.exists():
        log(f"demucs: isolating vocals of {p['id']}")
        r = subprocess.run([sys.executable, "-m", "demucs.separate", "--two-stems", "vocals", "-n", "htdemucs",
                            "-o", str(work), str(audio)], capture_output=True, text=True, timeout=900)
        if r.returncode != 0 or not vocals.exists():
            log(f"demucs failed ({r.stderr.strip()[-160:]}); using raw audio")
            vocals = audio
    ranges = [(max(0, l["start"] - 0.08), l["end"] + 0.12) for l in p["transcript"] if l["end"] - l["start"] > 0.6]
    sel = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in ranges) or "1"
    media.run([FFMPEG, "-y", "-v", "error", "-i", str(vocals), "-af",
               f"aselect='{sel}',asetpts=N/SR/TB,loudnorm=I=-18:TP=-2", "-ac", "1", "-ar", "44100", str(out)])
    return out


def ensure_voice(p: dict, log) -> tuple[str, str, bool]:
    """-> (voice_id, voice_name, cloned)."""
    pdir = storage.project_dir(p["id"])
    key = _creator_key(p)
    shared = PROJECTS_DIR / "_voices" / f"{key}.json"
    for cache in (pdir / "voice.json", shared):
        v = storage.read_json(cache)
        if v and v.get("voice_id") and _voice_exists(v["voice_id"]):
            log(f"voice: reusing cloned voice '{v['name']}' ({cache.parent.name}/{cache.name})")
            storage.write_json(pdir / "voice.json", v)
            return v["voice_id"], v["name"], True
    try:
        sub = subscription()
        can_clone = bool(sub.get("can_use_instant_voice_cloning"))
    except httpx.HTTPError as e:
        can_clone = False
        log(f"voice: subscription check failed ({type(e).__name__})")
    if not can_clone:
        log(f"voice: instant voice cloning not available on this ElevenLabs plan -> stock voice {STOCK_VOICE[1]}")
        return STOCK_VOICE[0], STOCK_VOICE[1], False

    work = PROJECTS_DIR / "_voices" / key
    work.mkdir(parents=True, exist_ok=True)
    same = [x for x in storage.list_projects() if _creator_key(x) == key and x.get("transcript")] or [p]
    files = []
    total = 0.0
    for x in same:
        (work / x["id"]).mkdir(exist_ok=True)
        f = _clean_speech(x, work / x["id"], log)
        if f:
            d = media.probe_audio_duration(f)
            files.append(f)
            total += d
    if not files:
        log("voice: no clean speech available -> stock voice")
        return STOCK_VOICE[0], STOCK_VOICE[1], False
    log(f"voice: cloning '{p.get('creator') or p['id']}' from {total:.0f}s of clean speech ({len(files)} file(s))")
    name = f"Recast · {p.get('creator') or p['id']}"
    mf = [("files", (f.name, open(f, "rb"), "audio/wav")) for f in files]
    try:
        r = httpx.post(f"{API}/voices/add", headers=_h(), files=mf,
                       data={"name": name, "remove_background_noise": "false",
                             "description": f"Instant clone for Recast ({p.get('creator') or p['id']}), {total:.0f}s"},
                       timeout=180)
    finally:
        for _, (_, fh, _) in mf:
            fh.close()
    if r.status_code >= 400:
        log(f"voice: clone failed HTTP {r.status_code}: {r.text[:160]} -> stock voice")
        return STOCK_VOICE[0], STOCK_VOICE[1], False
    vid = r.json()["voice_id"]
    rec = {"voice_id": vid, "name": name, "creator": p.get("creator"), "seconds": round(total, 1),
           "projects": [x["id"] for x in same], "createdAt": storage.now_iso()}
    storage.write_json(shared, rec)
    storage.write_json(pdir / "voice.json", rec)
    log(f"voice: cloned -> {name}")
    return vid, name, True


# Delivery: cloned voices sound synthetic when sped up, so speed stays within ±8% and long lines get rewritten.
VOICE_SETTINGS = {"stability": 0.4, "similarity_boost": 0.9, "style": 0.2, "use_speaker_boost": True}
SPEED_MIN, SPEED_MAX = 0.92, 1.08


MAX_CONCURRENT = 3  # ElevenLabs Starter: 3 concurrent requests


def _post_tts(url: str, body: dict):
    """POST with backoff on 429 (concurrency/rate limit); drops language_code once if the model rejects it."""
    import time
    for attempt in range(6):
        r = httpx.post(url, headers=_h(), json=body, timeout=120)
        if r.status_code == 429:
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code >= 400 and "language_code" in body:
            body = {k: v for k, v in body.items() if k != "language_code"}
            continue
        break
    if r.status_code >= 400:
        raise RuntimeError(f"TTS HTTP {r.status_code}: {r.text[:200]}")
    return r


def tts(voice_id: str, text: str, out: Path, *, language: str = "", speed: float = 1.0,
        previous_text: str = "", next_text: str = "", seed: int | None = None) -> Path:
    body = {"text": text, "model_id": TTS_MODEL,
            "voice_settings": {**VOICE_SETTINGS, "speed": round(max(SPEED_MIN, min(SPEED_MAX, speed)), 3)}}
    if language:
        body["language_code"] = language
    if previous_text:  # request stitching: prosody continues the real sentence before / after the slot
        body["previous_text"] = previous_text[-400:]
    if next_text:
        body["next_text"] = next_text[:400]
    if seed is not None:
        body["seed"] = int(seed)
    r = _post_tts(f"{API}/text-to-speech/{voice_id}?output_format=mp3_44100_128", body)
    out.write_bytes(r.content)
    return out


def tts_timed(voice_id: str, text: str, out_wav: Path, *, language: str = "", speed: float = 1.0,
              previous_text: str = "", next_text: str = "", seed: int | None = None,
              lead: float = 0.03, tail: float = 0.06) -> dict:
    """TTS via /with-timestamps; trims the audio to the spoken characters (lead/tail pads) and writes mono WAV.
    -> {path, durationSec, voiceSec, rawSec}"""
    import base64

    import numpy as np
    import soundfile as sf
    body = {"text": text, "model_id": TTS_MODEL,
            "voice_settings": {**VOICE_SETTINGS, "speed": round(max(SPEED_MIN, min(SPEED_MAX, speed)), 3)}}
    if language:
        body["language_code"] = language
    if previous_text:
        body["previous_text"] = previous_text[-400:]
    if next_text:
        body["next_text"] = next_text[:400]
    if seed is not None:
        body["seed"] = int(seed)
    url = f"{API}/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128"
    d = _post_tts(url, body).json()
    mp3 = out_wav.with_suffix(".src.mp3")
    mp3.write_bytes(base64.b64decode(d["audio_base64"]))
    sr = 44100
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(mp3), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, timeout=60).stdout
    mp3.unlink(missing_ok=True)
    x = np.frombuffer(raw, np.float32).copy()
    al = d.get("alignment") or d.get("normalized_alignment") or {}
    chars = al.get("characters") or []
    cs, ce = al.get("character_start_times_seconds") or [], al.get("character_end_times_seconds") or []
    spoken = [i for i, c in enumerate(chars) if c.strip() and c not in ".,!?;:\"'"]
    a = cs[spoken[0]] if spoken else 0.0
    b = ce[spoken[-1]] if spoken else len(x) / sr
    # alignment edges are loose (unstitched clips report the silence too): refine with the energy envelope
    w0, w1 = max(0, int((a - 0.15) * sr)), min(len(x), int((b + 0.25) * sr))
    hop = int(0.005 * sr)
    seg = x[w0:w1]
    if len(seg) > 4 * hop:
        env = np.array([np.sqrt(np.mean(seg[i:i + 2 * hop] ** 2)) + 1e-9 for i in range(0, len(seg) - 2 * hop, hop)])
        db = 20 * np.log10(env)
        on = np.where(db > db.max() - 40)[0]
        a, b = (w0 + on[0] * hop) / sr, (w0 + on[-1] * hop + 2 * hop) / sr
    i0, i1 = max(0, int((a - lead) * sr)), min(len(x), int((b + tail) * sr))
    y = x[i0:i1] - float(x[i0:i1].mean()) if i1 > i0 else x
    nf_in, nf_out = min(len(y) // 4, int(0.005 * sr)), min(len(y) // 4, int(0.012 * sr))
    if nf_in:
        y[:nf_in] *= np.linspace(0, 1, nf_in, dtype=np.float32)
    if nf_out:
        y[-nf_out:] *= np.linspace(1, 0, nf_out, dtype=np.float32)
    sf.write(out_wav, y.astype(np.float32), sr, subtype="PCM_16")
    return {"path": out_wav, "durationSec": round(len(y) / sr, 3), "voiceSec": round(float(b - a), 3),
            "rawSec": round(len(x) / sr, 3)}


def speak_fitted(voice_id: str, text: str, target: float, out: Path, log, **kw) -> tuple[Path, float]:
    """TTS, then one speed-corrected retry (within SPEED_MIN..SPEED_MAX) if the duration misses by >4%."""
    tts(voice_id, text, out, **kw)
    d = media.probe_audio_duration(out)
    if target > 0 and abs(d - target) / target > 0.04:
        speed = max(SPEED_MIN, min(SPEED_MAX, d / target))
        log(f"tts: {d:.2f}s vs target {target:.2f}s -> retry at speed {speed:.2f}")
        tts(voice_id, text, out, speed=speed, **kw)
        d = media.probe_audio_duration(out)
    return out, d


def stitch_context(p: dict, m: dict) -> tuple[str, str]:
    """(previous_text, next_text): the transcript sentence(s) right before the slot and the one right after."""
    tl = p.get("transcript", [])
    before = [l["text"] for l in tl if l["end"] <= m["start"] + 0.05]
    prev = before[-1] if before else ""
    if before and len(prev) < 60 and len(before) > 1:
        prev = before[-2] + " " + prev
    after = [l["text"] for l in tl if l["start"] >= m["end"] - 0.05]
    return prev, (after[0] if after else "")


# ------------------------------------------------------------------ pitch (YIN, numpy only)

def _pcm(path: Path, t0: float | None = None, t1: float | None = None, sr: int = 16000):
    import numpy as np
    cmd = [FFMPEG, "-v", "error"]
    if t0 is not None:
        cmd += ["-ss", f"{t0:.3f}"]
    if t1 is not None:
        cmd += ["-t", f"{max(0.05, t1 - (t0 or 0)):.3f}"]
    cmd += ["-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=120)
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def pitch_track(path: Path, t0: float | None = None, t1: float | None = None):
    """-> (times s relative to t0, f0 Hz) of voiced frames. YIN, 40 ms window, 10 ms hop, 65-400 Hz."""
    import numpy as np
    sr, W, hop, tmin, tmax = 16000, 640, 160, 16000 // 400, 16000 // 65
    x = _pcm(path, t0, t1, sr)
    if len(x) < W + tmax + hop:
        return np.zeros(0), np.zeros(0)
    n = (len(x) - W - tmax) // hop
    idx = np.arange(n) * hop
    rms = np.array([np.sqrt(np.mean(x[i:i + W] ** 2)) for i in idx])
    gate = 0.12 * np.percentile(rms, 95)
    taus = np.arange(1, tmax + 1)
    ts, f0 = [], []
    for i, e in zip(idx, rms):
        if e < gate:
            continue
        fr = x[i:i + W + tmax]
        seg = fr[:W]
        d = np.array([np.sum((seg - fr[t:t + W]) ** 2) for t in taus])
        cm = d * taus / np.maximum(np.cumsum(d), 1e-12)
        cand = np.where(cm[tmin - 1:] < 0.15)[0]
        if not len(cand):
            continue
        k = cand[0] + tmin - 1
        while k + 1 < len(cm) and cm[k + 1] < cm[k]:
            k += 1
        if 0 < k < len(cm) - 1:  # parabolic interpolation
            a, b, c = cm[k - 1], cm[k], cm[k + 1]
            off = 0.5 * (a - c) / max(a - 2 * b + c, 1e-12)
        else:
            off = 0.0
        ts.append((i + W / 2) / sr)
        f0.append(sr / (taus[k] + off))
    return np.array(ts), np.array(f0)


def st(hz: float | None) -> float | None:
    import math
    return 12 * math.log2(hz / 100.0) if hz else None


def pitch_stats(path: Path, t0: float | None = None, t1: float | None = None) -> dict | None:
    """Median f0 (Hz), range (p90-p10, semitones) and f0 at the first/last 250 ms of voicing."""
    import numpy as np
    ts, f0 = pitch_track(path, t0, t1)
    if len(f0) < 6:
        return None
    s = 12 * np.log2(f0 / 100.0)
    hz = lambda v: round(float(100 * 2 ** (v / 12)), 1)  # noqa: E731
    w = min(0.25, max(0.05, (ts[-1] - ts[0]) / 3))  # short words: first/last third
    head, tail = s[ts <= ts[0] + w], s[ts >= ts[-1] - w]
    return {"f0Hz": hz(np.median(s)), "medSt": round(float(np.median(s)), 2),
            "rangeSt": round(float(np.percentile(s, 90) - np.percentile(s, 10)), 2), "voiced": len(f0),
            "f0Start": hz(np.median(head)), "f0End": hz(np.median(tail))}


def median_hz(path: Path, t0: float, t1: float) -> float | None:
    """Median f0 of the voiced frames in [t0, t1] (None if (almost) unvoiced)."""
    import numpy as np
    _, f0 = pitch_track(path, max(0.0, t0), t1)
    return round(float(np.median(f0)), 1) if len(f0) >= 3 else None


def pitch_distance(a: dict | None, ref: dict | None) -> float | None:
    if not a or not ref:
        return None
    return round(abs(a["medSt"] - ref["medSt"]) + 0.5 * abs(a["rangeSt"] - ref["rangeSt"]), 2)


def reference_audio(p: dict) -> Path:
    """The creator's isolated vocals for this project if the clone step left them (Demucs), else the raw audio."""
    vocals = PROJECTS_DIR / "_voices" / _creator_key(p) / p["id"] / "htdemucs" / "audio" / "vocals.wav"
    return vocals if vocals.exists() else storage.project_dir(p["id"]) / "audio.mp3"


def reference_pitch(p: dict, m: dict, t0: float | None = None, t1: float | None = None) -> dict | None:
    """Pitch stats of the creator's original speech in [t0, t1] (default: the moment), cached per range."""
    t0 = m["start"] if t0 is None else t0
    t1 = m["end"] if t1 is None else t1
    pdir = storage.project_dir(p["id"])
    cache = pdir / "analysis" / f"pitch_{m['id']}_{t0:.2f}_{t1:.2f}.json"
    got = storage.read_json(cache)
    if got:
        return got.get("stats")
    src = reference_audio(p)
    stats = pitch_stats(src, t0, t1)
    if stats:
        stats["source"] = "demucs vocals" if src.suffix == ".wav" else "raw audio"
    storage.write_json(cache, {"stats": stats})
    return stats


def language_code(p: dict, text: str) -> str:
    t = f" {text.lower()} "
    if re.search(r"[ăâîșțşţ]", t) or sum(w in t for w in (" și ", " că ", " pentru ", " de la ", " mai ", " este ")) >= 2:
        return "ro"
    if sum(w in t for w in (" the ", " and ", " to ", " you ", " for ", " this ", " is ")) >= 2:
        return "en"
    return LANG.get((p.get("pitch", {}).get("language") or "").lower(), "")
