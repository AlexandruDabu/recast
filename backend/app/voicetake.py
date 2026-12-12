"""Single-take window re-voice + speech-to-speech (round 7).

The sentence-by-sentence assembly (voicescript.py) can sound stitched / robotic, so here the WHOLE script of a window
is voiced in ONE request and placed on the window timeline as one piece:
  - preset "v3":     eleven_v3 + light audio tags ([excited] on the brand line, [casual] on the product line);
  - preset "v2live": eleven_multilingual_v2, stability 0.30 / similarity 0.85 / style 0.45 / speaker boost;
  - sts():           a human recording of the script converted to his voice (eleven_multilingual_sts_v2).
Each take is trimmed to its voiced span and starts at speechStart; sentence times come from the TTS character
alignment (ElevenLabs forced alignment for STS); Scribe checks the words came out right; pitch (median f0) and pace
are measured against his own delivery. No pitch shifting: a take more than MAX_ST semitones off his median is
rejected and more seeds are tried.
Output = voicescript's "full" mode: assets/<id>.wav (t=0 = window start) + <id>.alignment.json + <name>_script.json."""
import base64
import difflib
import json
import random
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from pydantic import BaseModel, Field

from . import director, storage, voice
from .config import FFMPEG
from .jobs import Job, JobFailed

SR = 44100
LEAD, TAIL = 0.03, 0.08
MAX_ST = 1.5          # max |median f0 - his median| in semitones (no pitch shifting: re-roll instead)
MIN_WORDS = 0.90      # Scribe letter-level match vs the script
PRESETS = {
    "v3": {"model": "eleven_v3", "settings": {"stability": 0.5}, "tags": ["[excited]", "[casual]", "[excited]"]},
    "v2live": {"model": "eleven_multilingual_v2", "tags": None,
               "settings": {"stability": 0.30, "similarity_boost": 0.85, "style": 0.45, "use_speaker_boost": True}},
}
PRESETS["minimax"] = {"model": "fal-ai/minimax/speech-2.8-hd", "provider": "minimax", "tags": None,
                      "settings": {"language_boost": "Romanian"}}
# MiniMax has no seed: each "seed" is a delivery variant (native speaking-rate + emotion; never pitch)
MINIMAX_VARIANTS = [(1.0, None), (1.0, "happy"), (1.06, "happy"), (1.06, None), (1.1, "surprised"), (1.1, "happy"),
                    (1.14, "happy"), (1.14, None), (1.03, "surprised")]
STS_MODEL = "eleven_multilingual_sts_v2"
STS_SETTINGS = {"stability": 0.5, "similarity_boost": 0.9, "style": 0.0, "use_speaker_boost": True}


def _post(url: str, **kw) -> httpx.Response:
    """ElevenLabs POST with backoff on 429 (Starter: 3 concurrent requests, TTS + STT + alignment together)."""
    import time
    for attempt in range(6):
        r = httpx.post(url, headers=voice._h(), timeout=httpx.Timeout(30, read=300), **kw)
        if r.status_code != 429:
            return r
        time.sleep(1.5 * (attempt + 1))
        for f in (kw.get("files") or {}).values():
            f[1].seek(0)
    return r


# ---------------------------------------------------------------- audio helpers
def _decode(data: bytes | Path) -> np.ndarray:
    args = [FFMPEG, "-v", "error", "-i", "-" if isinstance(data, bytes) else str(data), "-ac", "1", "-ar", str(SR),
            "-f", "f32le", "-"]
    out = subprocess.run(args, input=data if isinstance(data, bytes) else None, capture_output=True, timeout=120)
    if out.returncode:
        raise JobFailed(f"could not decode audio: {out.stderr[-200:].decode(errors='ignore')}")
    return np.frombuffer(out.stdout, np.float32).copy()


def _write(path: Path, x: np.ndarray):
    import soundfile as sf
    sf.write(path, x.astype(np.float32), SR, subtype="PCM_16")


def _refine(x: np.ndarray, a: float, b: float) -> tuple[float, float]:
    """Alignment edges are loose: snap to the energy envelope (-40 dB from the peak) near [a, b]."""
    w0, w1 = max(0, int((a - 0.2) * SR)), min(len(x), int((b + 0.3) * SR))
    hop = int(0.005 * SR)
    seg = x[w0:w1]
    if len(seg) <= 4 * hop:
        return a, b
    env = np.array([np.sqrt(np.mean(seg[i:i + 2 * hop] ** 2)) + 1e-9 for i in range(0, len(seg) - 2 * hop, hop)])
    db = 20 * np.log10(env)
    on = np.where(db > db.max() - 40)[0]
    return (w0 + on[0] * hop) / SR, (w0 + on[-1] * hop + 2 * hop) / SR


def _trim(x: np.ndarray, a: float, b: float) -> np.ndarray:
    i0, i1 = max(0, int((a - LEAD) * SR)), min(len(x), int((b + TAIL) * SR))
    y = x[i0:i1] - float(x[i0:i1].mean())
    nf_in, nf_out = min(len(y) // 4, int(0.005 * SR)), min(len(y) // 4, int(0.015 * SR))
    if nf_in:
        y[:nf_in] *= np.linspace(0, 1, nf_in, dtype=np.float32)
    if nf_out:
        y[-nf_out:] *= np.linspace(1, 0, nf_out, dtype=np.float32)
    return y


def _rms_db(x: np.ndarray) -> float:
    w = int(0.03 * SR)
    if len(x) < w:
        return -90.0
    fr = np.array([np.sqrt(np.mean(x[i:i + w] ** 2)) for i in range(0, len(x) - w, w // 2)])
    act = fr[fr > fr.max() * 0.1] if fr.max() > 0 else fr
    return float(20 * np.log10(np.sqrt(np.mean(act ** 2)) + 1e-9))


def _norm_words(t: str) -> list[str]:
    t = re.sub(r"\[[^\]]*\]", " ", t.lower())
    return re.findall(r"[a-zăâîșşțţ0-9]+", t)


def _word_match(said: str, script: str) -> float:
    """Letter-level match of what Scribe heard vs the script (robust to hyphen / spacing differences)."""
    a, b = "".join(_norm_words(said)), "".join(_norm_words(script))
    return round(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(), 3) if b else 0.0


def _scribe(wav: Path) -> tuple[str, list[dict]]:
    """Scribe v2 on a take -> (text, words with start/end)."""
    mp3 = wav.with_suffix(".scribe.mp3")
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(wav), "-b:a", "128k", str(mp3)], check=True, timeout=60)
    try:
        with open(mp3, "rb") as f:
            r = _post(f"{voice.API}/speech-to-text", data={"model_id": "scribe_v2", "tag_audio_events": "false",
                                                           "timestamps_granularity": "word"},
                      files={"file": (mp3.name, f, "audio/mpeg")})
    finally:
        mp3.unlink(missing_ok=True)
    if r.status_code >= 400:
        return "", []
    d = r.json()
    words = [w for w in d.get("words", []) if w.get("type") == "word" and w.get("text", "").strip()]
    return d.get("text") or "", words


def rate_std(words: list[dict], n: int = 3) -> float | None:
    """Std of the syllable rate over consecutive n-word groups (pace variation; robotic = even)."""
    rates = []
    for i in range(0, len(words) - n + 1):
        g = words[i:i + n]
        dur = g[-1]["end"] - g[0]["start"]
        if dur > 0.15:
            rates.append(sum(director._syll(w["text"]) for w in g) / dur)
    return round(float(np.std(rates)), 2) if len(rates) >= 3 else None


def f0_std(path: Path, t0: float | None = None, t1: float | None = None) -> float | None:
    """Std of the voiced f0 track in semitones (intonation movement; robotic = flat)."""
    _, f0 = voice.pitch_track(path, t0, t1)
    return round(float(np.std(12 * np.log2(np.asarray(f0) / 100.0))), 2) if len(f0) >= 10 else None


# ---------------------------------------------------------------- script + his reference
def load_script(p: dict, script_name: str) -> dict:
    doc = storage.read_json(storage.project_dir(p["id"]) / f"{script_name}_script.json")
    if not doc or not doc.get("sentences"):
        raise JobFailed(f"no {script_name}_script.json with sentences in {p['id']}")
    return doc


def his_reference(p: dict, S: list[dict]) -> dict:
    """His own delivery over the script's slots: median f0, range, pace (syllables per second of speech)."""
    ref = voice.reference_audio(p)
    a, b = S[0]["origStart"], S[-1]["origEnd"]
    ps = voice.pitch_stats(ref, a, b) or {}
    syl = sum(director._syll(s["original"]) for s in S)
    dur = sum(s["origEnd"] - s["origStart"] for s in S)
    per = [{"slot": s["slot"], "f0Hz": voice.median_hz(ref, s["origStart"], s["origEnd"]),
            "rate": round(director._syll(s["original"]) / max(0.1, s["origEnd"] - s["origStart"]), 2)} for s in S]
    tw = [w for w in (storage.read_json(storage.project_dir(p["id"]) / "transcript.json") or {}).get("words", [])
          if w.get("type") == "word" and a - 0.05 <= w["start"] and w["end"] <= b + 0.6]
    return {"f0Hz": ps.get("f0Hz"), "rangeSt": ps.get("rangeSt"), "rate": round(syl / max(dur, 0.1), 2),
            "f0StdSt": f0_std(ref, a, b), "rateStd": rate_std(tw), "sentences": per, "span": [a, b]}


# ---------------------------------------------------------------- one take
def _tts_full(voice_id: str, parts: list[str], preset: dict, seed: int, language: str, speed: float | None,
              tags: list[str] | None = None):
    """One request for the whole script. -> (audio, [(start, end) per sentence], tagged text)."""
    tags = (tags if tags is not None else preset.get("tags")) or []
    text, ranges = "", []
    for i, s in enumerate(parts):
        tag = tags[i] if i < len(tags) and tags[i] else ""
        if text:
            text += " "
        if tag:
            text += tag + " "
        ranges.append((len(text), len(text) + len(s)))
        text += s
    settings = dict(preset["settings"])
    if speed and preset["model"] != "eleven_v3":
        settings["speed"] = round(max(voice.SPEED_MIN, min(voice.SPEED_MAX, speed)), 3)
    body = {"text": text, "model_id": preset["model"], "voice_settings": settings, "seed": int(seed)}
    if language:
        body["language_code"] = language
    d = voice._post_tts(f"{voice.API}/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128",
                        body).json()
    x = _decode(base64.b64decode(d["audio_base64"]))
    al = d.get("alignment") or d.get("normalized_alignment") or {}
    chars, cs, ce = al.get("characters") or [], al.get("character_start_times_seconds") or [], \
        al.get("character_end_times_seconds") or []
    if "".join(chars) != text:  # alignment is per input character; fall back to forced alignment if it is not
        return x, None, text
    out = []
    for i0, i1 in ranges:
        idx = [i for i in range(i0, i1) if chars[i].isalnum()]
        out.append((cs[idx[0]], ce[idx[-1]]) if idx else (None, None))
    return x, out, text


def minimax_voice(key: str = "selly_minimax", sample_key: str = "selly_v2", log=print) -> dict:
    """MiniMax voice clone on fal (speech-02-hd) from the same clean sample as the ElevenLabs v2 clone; cached."""
    import fal_client
    from . import assets, health
    f = storage.PROJECTS_DIR / "_voices" / f"{key}.json"
    rec = storage.read_json(f)
    if rec and rec.get("voice_id"):
        return rec
    if health.fal_locked():
        raise JobFailed(health.FAL_BALANCE_MSG)
    src = storage.read_json(storage.PROJECTS_DIR / "_voices" / f"{sample_key}.json") or {}
    sample = Path(src.get("sample") or "")
    if not sample.exists():
        raise JobFailed(f"no clean sample ({sample_key})")
    url = fal_client.upload_file(str(sample))
    out = assets._fal_run("fal-ai/minimax/voice-clone", {"audio_url": url, "model": "speech-02-hd",
                                                          "noise_reduction": False, "need_volume_normalization": True})
    rec = {"voice_id": out["custom_voice_id"], "name": "Recast · @selly (MiniMax)", "provider": "minimax",
           "sample": str(sample), "seconds": src.get("seconds"), "createdAt": storage.now_iso()}
    storage.write_json(f, rec)
    log(f"minimax: cloned {rec['voice_id']} from {sample.name}")
    return rec


def _minimax_full(voice_id: str, parts: list[str], variant: tuple[float, str | None]) -> tuple[np.ndarray, None, str]:
    from . import assets
    text = " ".join(parts)
    vs = {"voice_id": voice_id, "speed": variant[0], "vol": 1.0, "pitch": 0}
    if variant[1]:
        vs["emotion"] = variant[1]
    out = assets._fal_run(PRESETS["minimax"]["model"], {"prompt": text, "voice_setting": vs,
                                                         "language_boost": "Romanian", "output_format": "url"})
    data = httpx.get(out["audio"]["url"], timeout=120).content
    return _decode(data), None, f"{text}  [speed {variant[0]}, emotion {variant[1] or 'auto'}]"


def forced_align(wav: Path, parts: list[str]) -> list[tuple[float, float]]:
    """ElevenLabs forced alignment of the plain script on an audio file -> (start, end) per sentence."""
    text = " ".join(parts)
    with open(wav, "rb") as f:
        r = _post(f"{voice.API}/forced-alignment", data={"text": text}, files={"file": (wav.name, f, "audio/wav")})
    if r.status_code >= 400:
        raise JobFailed(f"forced alignment HTTP {r.status_code}: {r.text[:200]}")
    chars = r.json().get("characters") or []
    if "".join(c["text"] for c in chars) != text:
        raise JobFailed("forced alignment returned other characters than the script")
    out, pos = [], 0
    for s in parts:
        idx = [i for i in range(pos, pos + len(s)) if chars[i]["text"].isalnum()]
        out.append((chars[idx[0]]["start"], chars[idx[-1]]["end"]) if idx else (None, None))
        pos += len(s) + 1
    return out


def measure(x: np.ndarray, spans: list[tuple[float, float]], parts: list[str], work: Path, tag: str,
            his: dict, budget: float) -> dict:
    """Trim to the voiced span, measure fit, pitch, pace and the words (Scribe). Writes work/<tag>.wav."""
    a0 = min(s[0] for s in spans if s[0] is not None)
    b0 = max(s[1] for s in spans if s[1] is not None)
    a, b = _refine(x, a0, b0)
    y = _trim(x, a, b)
    off = a - LEAD if a - LEAD > 0 else 0.0  # time of y[0] in x
    path = work / f"{tag}.wav"
    _write(path, y)
    sents = []
    for (s0, s1), txt in zip(spans, parts):
        s0 = max(a, s0 if s0 is not None else a)
        s1 = min(b, s1 if s1 is not None else b)
        f0 = voice.median_hz(path, s0 - off, s1 - off)
        sents.append({"text": txt, "t0": round(float(s0 - a), 3), "t1": round(float(s1 - a), 3), "f0Hz": f0,
                      "rate": round(director._syll(txt) / max(0.1, s1 - s0), 2)})
    ps = voice.pitch_stats(path) or {}
    a, b = float(a), float(b)
    voiced = round(b - a, 3)
    speech = sum(s["t1"] - s["t0"] for s in sents)
    rate = round(sum(director._syll(t) for t in parts) / max(0.1, speech), 2)
    gap = abs(voice.st(ps["f0Hz"]) - voice.st(his["f0Hz"])) if ps.get("f0Hz") and his.get("f0Hz") else 99.0
    said, sw = _scribe(path)
    words = _word_match(said, " ".join(parts))
    m = {"path": str(path), "voiceSec": voiced, "fits": voiced <= budget + 0.02, "f0Hz": ps.get("f0Hz"),
         "rangeSt": ps.get("rangeSt"), "gapSt": round(gap, 2), "f0StdSt": f0_std(path), "rate": rate,
         "rateStd": rate_std(sw), "rateVsHis": round(rate / max(his["rate"], 0.1), 2), "words": words,
         "heard": said, "sentences": sents, "db": round(_rms_db(y), 1)}
    m["fits"] = bool(m["fits"])
    m["ok"] = bool(m["fits"] and gap <= MAX_ST and words >= MIN_WORDS)
    m["score"] = score(m, his)
    return m


def score(m: dict, his: dict) -> float:
    """Lower = closer to his real delivery: word accuracy, median f0 distance, intonation movement (f0 std, flat =
    robotic), pace-variation (syllable-rate std), mean pace; +5 if it doesn't fit."""
    f0v = abs((m.get("f0StdSt") or 0) - (his.get("f0StdSt") or 0))
    rv = abs(np.log(max(m.get("rateStd") or 0.1, 0.1) / max(his.get("rateStd") or 0.1, 0.1)))
    return round(float((1 - m["words"]) * 20 + m["gapSt"] + 1.0 * f0v + 2.0 * rv + 3 * abs(1 - m["rateVsHis"])
                 + (0 if m["fits"] else 5)), 3)


# ---------------------------------------------------------------- write the window asset (same as voicescript)
def write_asset(job: Job, p: dict, t0: float, t1: float, speech_start: float, doc: dict, pick: dict, name: str,
                his: dict, voice_meta: dict, note: str) -> dict:
    import soundfile as sf
    pid = p["id"]
    pdir = storage.project_dir(pid)
    adir = pdir / "assets"
    S = doc["sentences"]
    y, _ = sf.read(pick["path"], dtype="float32")
    y = y * 10 ** ((-20.0 - pick["db"]) / 20)  # same dry level as the voicescript assets
    n = int(round((t1 - t0) * SR))
    track = np.zeros(n, np.float32)
    i0 = max(0, int(round((speech_start - t0 - LEAD) * SR)))
    i1 = min(n, i0 + len(y))
    track[i0:i1] = y[: i1 - i0]
    if i1 - i0 < len(y):
        job.log(f"WARNING the take runs past the window end by {(len(y) - (i1 - i0)) / SR:.2f}s (cut)")
    peak = float(np.abs(track).max())
    if peak > 0.95:
        track *= 0.95 / peak
    aid = storage.new_id("a")
    out = adir / f"{aid}.wav"
    _write(out, track)
    on0 = i0 / SR + LEAD
    align = []
    for s, m, hs in zip(S, pick["sentences"], his["sentences"]):
        ws, we = on0 + m["t0"], on0 + m["t1"]
        align.append({"slot": s["slot"], "text": s["text"], "gloss": s.get("gloss", ""), "original": s["original"],
                      "origStart": s["origStart"], "origEnd": s["origEnd"], "start": round(t0 + ws, 3),
                      "end": round(t0 + we, 3), "windowStart": round(ws, 3), "windowEnd": round(we, 3),
                      "levelDb": -20.0, "rate": m["rate"], "hisRate": hs["rate"], "f0Hz": m["f0Hz"],
                      "hisF0Hz": hs["f0Hz"], "speed": voice_meta.get("speed") or 1.0, "rewrites": 0, "takes": []})
    qa = {"mode": "single take", "f0Hz": pick["f0Hz"], "hisF0Hz": his["f0Hz"], "gapSt": pick["gapSt"],
          "rangeSt": pick["rangeSt"], "hisRangeSt": his["rangeSt"], "rate": pick["rate"], "hisRate": his["rate"],
          "rateVsHis": pick["rateVsHis"], "words": pick["words"], "heard": pick["heard"],
          "voiceSec": pick["voiceSec"], "notes": []}
    full_text = " ".join(a["text"] for a in align)
    alignment = {"projectId": pid, "window": {"start": t0, "end": t1, "duration": round(t1 - t0, 3)},
                 "sampleRate": SR, "voice": voice_meta, "sentences": align, "qa": qa, "note": note}
    storage.write_json(adir / f"{aid}.alignment.json", alignment)
    replace = {"mode": "full", "start": t0, "end": t1, "speechStart": align[0]["start"], "speechEnd": align[-1]["end"],
               "text": full_text, "original": " ".join(s["original"] for s in S), "before": "", "after": "",
               "takes": [aid], "joins": {"beforeHz": None, "afterHz": None},
               "alignment": storage.files_url(pid, f"assets/{aid}.alignment.json")}
    asset = {"id": aid, "projectId": pid, "kind": "audio", "source": "generated",
             "url": storage.files_url(pid, f"assets/{out.name}"),
             "label": f"{voice_meta.get('label', 'Cloned voice')} · {name} {t0:.2f}-{t1:.2f}s",
             "durationSec": round(t1 - t0, 3), "voice": voice_meta.get("name"), "window": {"start": t0, "end": t1},
             "alignment": replace["alignment"], "text": full_text, "replace": replace, "createdAt": storage.now_iso()}
    storage.add_asset(pid, asset)
    item = {**(doc.get("planItem") or {}), "id": f"v-{name}",
            "change": f"Re-voice {t0:.2f}-{t1:.2f}s with the {name} take ({voice_meta.get('label', 'cloned voice')})",
            "newLine": full_text, "asset": {"kind": "generate", "label": asset["label"], "assetId": aid},
            "replace": replace}
    new_doc = {"projectId": pid, "name": name, "createdAt": storage.now_iso(), "from": doc.get("name"),
               "window": alignment["window"], "assetId": aid, "audio": asset["url"], "audioPath": str(out),
               "alignmentPath": str(adir / f"{aid}.alignment.json"),
               "sentences": [{k: a[k] for k in ("slot", "text", "gloss", "original", "origStart", "origEnd", "start",
                                                "end", "rate", "hisRate", "f0Hz", "hisF0Hz")} for a in align],
               "voice": voice_meta, "qa": qa, "planItem": item, "note": note}
    storage.write_json(pdir / f"{name}_script.json", new_doc)
    txt = [f"{name} · {p['title']} · window {t0:.2f}-{t1:.2f}s (t=0 at {t0:.2f}) · {note}", ""]
    for a in align:
        txt += [f"[{a['start']:.2f}-{a['end']:.2f}] (window {a['windowStart']:.2f}-{a['windowEnd']:.2f}) {a['text']}",
                f"    EN: {a['gloss']}", f"    f0 {a['f0Hz']} Hz vs his {a['hisF0Hz']}; {a['rate']} syl/s vs his "
                f"{a['hisRate']}", ""]
    (pdir / f"{name}_script.txt").write_text("\n".join(txt))
    job.log(f"wrote {out.name}: speech {align[0]['windowStart']:.2f}-{align[-1]['windowEnd']:.2f}s (window), "
            f"f0 {pick['f0Hz']} vs his {his['f0Hz']} Hz ({pick['gapSt']} st), pace x{pick['rateVsHis']}, "
            f"words {pick['words']}")
    return {"assetId": aid, "assetIds": [aid], "audio": asset["url"], "script": new_doc["sentences"], "qa": qa,
            "planItem": item}


def _window(doc: dict, start, end, speech_start, speech_end) -> tuple[float, float, float, float]:
    w = doc.get("window") or {}
    t0 = float(start if start is not None else w["start"])
    t1 = float(end if end is not None else w["end"])
    ss = float(speech_start if speech_start is not None else doc["sentences"][0]["origStart"])
    se = float(speech_end if speech_end is not None else min(t1, doc["sentences"][-1]["origEnd"]))
    return t0, t1, ss, se


# ---------------------------------------------------------------- jobs
def _voice(p: dict, voice_key: str | None, log) -> tuple[str, str, bool]:
    if voice_key:  # e.g. "selly_v2" -> projects/_voices/selly_v2.json
        v = storage.read_json(storage.PROJECTS_DIR / "_voices" / f"{voice_key}.json")
        if not v:
            raise JobFailed(f"no voice {voice_key}")
        return v["voice_id"], v["name"], True
    return voice.ensure_voice(p, log)


def take(job: Job, p: dict, script_name: str, preset_name: str, name: str | None = None, start=None, end=None,
         speech_start=None, speech_end=None, seeds: int = 6, max_seeds: int = 15, voice_key: str | None = None,
         min_ok: int = 2) -> dict:
    """The whole script of <script_name>_script.json in ONE TTS request per seed; keeps the best take."""
    preset = PRESETS[preset_name]
    doc = load_script(p, script_name)
    S = doc["sentences"]
    tags = [s.get("tag") or "" for s in S] if preset.get("tags") and any(s.get("tag") for s in S) else None
    t0, t1, ss, se = _window(doc, start, end, speech_start, speech_end)
    budget = se - ss
    name = name or f"{script_name}-{preset_name}"
    parts = [s["text"] for s in S]
    if preset.get("provider") == "minimax":
        mrec = minimax_voice(log=job.log)
        vid, vname, cloned = mrec["voice_id"], mrec["name"], True
        max_seeds = min(max_seeds, len(MINIMAX_VARIANTS))
    else:
        vid, vname, cloned = _voice(p, voice_key, job.log)
    lang = voice.language_code(p, " ".join(parts))
    his = his_reference(p, S)
    job.log(f"{name}: {vname} {preset['model']} {preset['settings']}, tags {tags or preset.get('tags')}; speech {ss - t0:.2f}-"
            f"{se - t0:.2f}s of the window ({budget:.2f}s); his f0 {his['f0Hz']} Hz, range {his['rangeSt']} st, "
            f"{his['rate']} syl/s")
    work = storage.project_dir(p["id"]) / "assets" / f"_{name}_takes"
    work.mkdir(parents=True, exist_ok=True)
    rng = random.Random()
    tried: list[dict] = []
    speed = None

    def one(seed: int) -> dict:
        if preset.get("provider") == "minimax":
            x, spans, tagged = _minimax_full(vid, parts, MINIMAX_VARIANTS[seed])
        else:
            x, spans, tagged = _tts_full(vid, parts, preset, seed, lang, speed, tags)
        tag = f"seed{seed}"
        if spans is None:
            raw = work / f"{tag}.raw.wav"
            _write(raw, x)
            spans = forced_align(raw, parts)
            raw.unlink(missing_ok=True)
        m = measure(x, spans, parts, work, tag, his, budget)
        m.update(seed=seed, speed=speed or 1.0, text=tagged)
        return m

    while len(tried) < max_seeds:
        k = min(seeds if not tried else 3, max_seeds - len(tried))
        batch = (list(range(len(tried), len(tried) + k)) if preset.get("provider") == "minimax"
                 else [rng.randrange(1, 2 ** 31) for _ in range(k)])
        with ThreadPoolExecutor(voice.MAX_CONCURRENT) as ex:
            res = list(ex.map(one, batch))
        for m in res:
            job.log(f"  seed {m['seed']}: {m['voiceSec']}s (budget {budget:.2f}) f0 {m['f0Hz']} Hz ({m['gapSt']} st) "
                    f"f0 std {m['f0StdSt']} st (his {his['f0StdSt']}), rate std {m['rateStd']} (his {his['rateStd']}), "
                    f"x{m['rateVsHis']} pace, words {m['words']} -> "
                    f"{'ok' if m['ok'] else 'rejected'} score {m['score']}")
        tried += res
        ok = [m for m in tried if m["ok"]]
        if len(ok) >= min_ok or (ok and len(tried) >= seeds):
            break
        if preset["model"] != "eleven_v3" and not any(m["fits"] for m in tried) and (speed or 1.0) < voice.SPEED_MAX:
            longest = min(m["voiceSec"] for m in tried)
            speed = min(voice.SPEED_MAX, round((speed or 1.0) * longest / budget + 0.01, 3))
            job.log(f"  none fits: speed {speed}")
        job.progress(min(0.9, len(tried) / max_seeds), "voice", f"{len(ok)} usable of {len(tried)} takes")
    ok = sorted([m for m in tried if m["ok"]], key=lambda m: m["score"])
    pick = ok[0] if ok else min(tried, key=lambda m: m["score"])
    if not ok:
        job.log(f"WARNING no take met every check (fit, |f0 gap| <= {MAX_ST} st, words >= {MIN_WORDS}); "
                f"using the best of {len(tried)}")
    meta = {"name": vname, "cloned": cloned, "model": preset["model"], **preset["settings"], "seed": pick["seed"],
            "speed": pick["speed"], "tags": tags or preset.get("tags"), "text": pick["text"], "mode": "single take",
            "label": f"{'Cloned' if cloned else 'Stock'} voice {preset['model']}"}
    note = (f"one {preset['model']} take of the whole script (seed {pick['seed']}, best of {len(tried)}; "
            f"{len(ok)} passed fit/pitch/words checks); no pitch shift")
    res = write_asset(job, p, t0, t1, ss, doc, pick, name, his, meta, note)
    storage.write_json(storage.project_dir(p["id"]) / "assets" / f"{res['assetId']}.takes.json",
                       {"name": name, "his": his, "budget": budget, "takes": tried, "picked": pick["seed"]})
    res["takes"] = [{k: m.get(k) for k in ("seed", "voiceSec", "f0Hz", "gapSt", "f0StdSt", "rateStd", "rateVsHis",
                                             "words", "ok", "score", "path", "text", "heard")} for m in tried]
    res["his"] = his
    return res


def sts(job: Job, p: dict, src: Path, script_name: str, name: str | None = None, start=None, end=None,
        speech_start=None, speech_end=None, remove_noise: bool = True) -> dict:
    """A human recording of the script -> his voice (speech-to-speech) -> same window asset + alignment."""
    doc = load_script(p, script_name)
    S = doc["sentences"]
    t0, t1, ss, se = _window(doc, start, end, speech_start, speech_end)
    budget = se - ss
    name = name or f"{script_name}-sts"
    parts = [s["text"] for s in S]
    vid, vname, cloned = voice.ensure_voice(p, job.log)
    his = his_reference(p, S)
    work = storage.project_dir(p["id"]) / "assets" / f"_{name}_takes"
    work.mkdir(parents=True, exist_ok=True)
    inp = work / "input.wav"
    _write(inp, _decode(src))
    job.progress(0.2, "voice", f"speech-to-speech ({STS_MODEL}) on {src.name}")
    with open(inp, "rb") as f:
        r = _post(f"{voice.API}/speech-to-speech/{vid}?output_format=mp3_44100_128",
                  files={"audio": ("input.wav", f, "audio/wav")},
                  data={"model_id": STS_MODEL, "remove_background_noise": "true" if remove_noise else "false",
                        "voice_settings": json.dumps(STS_SETTINGS)})
    if r.status_code >= 400:
        raise JobFailed(f"speech-to-speech HTTP {r.status_code}: {r.text[:200]}")
    x = _decode(r.content)
    conv = work / "converted.wav"
    _write(conv, x)
    job.progress(0.6, "voice", "forced alignment + checks")
    spans = forced_align(conv, parts)
    m = measure(x, spans, parts, work, "sts", his, budget)
    m.update(seed=None, speed=1.0, text=" ".join(parts))
    job.log(f"sts: {m['voiceSec']}s (budget {budget:.2f}) f0 {m['f0Hz']} Hz ({m['gapSt']} st) range {m['rangeSt']} st, "
            f"x{m['rateVsHis']} pace, words {m['words']} ({m['heard'][:120]})")
    if not m["fits"]:
        job.log(f"WARNING the recording is {m['voiceSec'] - budget:.2f}s longer than the {budget:.2f}s speech window: "
                f"the end is cut; record it a little faster")
    meta = {"name": vname, "cloned": cloned, "model": STS_MODEL, **STS_SETTINGS, "removeNoise": remove_noise,
            "mode": "speech-to-speech", "input": src.name, "label": f"{'Cloned' if cloned else 'Stock'} voice STS"}
    note = f"human recording converted with {STS_MODEL}; timing and pitch contour are the recording's (no pitch shift)"
    res = write_asset(job, p, t0, t1, ss, doc, m, name, his, meta, note)
    res["check"] = {k: m[k] for k in ("voiceSec", "fits", "f0Hz", "gapSt", "rangeSt", "rateVsHis", "words", "heard")}
    return res


# ---------------------------------------------------------------- review mix
def preview_mix(p: dict, dry: np.ndarray, t0: float, t1: float, out: Path, lufs: float = -19.9) -> dict:
    """A dry vocal on the window timeline, loudness-matched to `lufs` (integrated; his own vocal stem measures
    -19.8 LUFS there), over his background stem (Demucs no_vocals) for [t0, t1]. Nothing else: no EQ, room,
    compression or pitch change."""
    import pyloudnorm as pyln
    import soundfile as sf
    g = lufs - pyln.Meter(SR).integrated_loudness(dry)
    dry = dry * 10 ** (g / 20)
    bg_src = voice.reference_audio(p).with_name("no_vocals.wav")
    raw = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(bg_src),
                          "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, timeout=60).stdout
    bg = np.frombuffer(raw, np.float32).reshape(-1, 2)
    n = min(len(bg), len(dry))
    mix = bg[:n] + dry[:n, None]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.wav")
    sf.write(tmp, mix, SR, subtype="FLOAT")
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(tmp), "-c:a", "libmp3lame", "-b:a", "192k", str(out)],
                   check=True, timeout=60)
    tmp.unlink(missing_ok=True)
    return {"voiceGainDb": round(float(g), 2), "voiceLufs": lufs, "peak": round(float(np.abs(mix).max()), 3)}


def review(p: dict, names: list[str], out_dir: Path, n: int = 3, t0: float = 20.64, t1: float = 30.64,
           speech_start: float = 21.54) -> dict:
    """Rank every take of the given voicetake runs (assets/*.takes.json) and write the top n as preview mixes
    voice-1..n.mp3 + voices.json (metrics, script, English gloss) into out_dir."""
    import soundfile as sf
    adir = storage.project_dir(p["id"]) / "assets"
    rows, his = [], None
    for f in sorted(adir.glob("*.takes.json")):
        d = storage.read_json(f)
        if d.get("name") not in names:
            continue
        aid = f.name.split(".")[0]
        al = storage.read_json(adir / f"{aid}.alignment.json") or {}
        doc = storage.read_json(storage.project_dir(p["id"]) / f"{d['name']}_script.json") or {}
        src = load_script(p, doc.get("from")) if doc.get("from") else doc
        his = d["his"]
        for t in d["takes"]:
            rows.append({**t, "run": d["name"], "voice": (al.get("voice") or {}).get("name"),
                         "model": (al.get("voice") or {}).get("model"), "script": src.get("name"),
                         "assetId": aid if t["seed"] == d["picked"] else None,
                         "lines": [{"slot": s["slot"], "text": s["text"], "gloss": s.get("gloss", ""),
                                    "tag": s.get("tag", "")} for s in src["sentences"]]})
    rows.sort(key=lambda r: (not r["ok"], r["score"]))
    # the best take of each script first (so both scripts are heard), then the rest by score
    best = {}
    for r in rows:
        best.setdefault(r["script"], r)
    chosen = list(best.values())[:n]
    chosen += [r for r in rows if r not in chosen][: n - len(chosen)]
    chosen.sort(key=lambda r: (not r["ok"], r["score"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    top = []
    for i, r in enumerate(chosen, 1):
        y, _ = sf.read(r["path"], dtype="float32")
        dry = np.zeros(int(round((t1 - t0) * SR)), np.float32)
        i0 = int(round((speech_start - t0 - LEAD) * SR))
        dry[i0:i0 + len(y)] = y[: len(dry) - i0]
        mp3 = out_dir / f"voice-{i}.mp3"
        mix = preview_mix(p, dry, t0, t1, mp3)
        top.append({"rank": i, "file": f"/demo/review/{mp3.name}", **{k: r.get(k) for k in (
            "run", "voice", "model", "script", "seed", "assetId", "ok", "score", "voiceSec", "f0Hz", "gapSt",
            "f0StdSt", "rateStd", "rateVsHis", "words", "heard", "text", "lines")}, "mix": mix})
    doc = {"projectId": p["id"], "window": {"start": t0, "end": t1, "speechStart": speech_start},
           "his": his, "ranking": "lower score = closer to his real 10 s: (1-words)*20 + |median f0 gap| st + "
           "|f0 std - his| st + 2*|ln(rate std / his)| + 3*|1 - pace/his| (+5 if it does not fit); no pitch shift",
           "top": top, "all": [{k: r.get(k) for k in ("run", "voice", "seed", "ok", "score", "voiceSec", "f0Hz",
                                                       "gapSt", "f0StdSt", "rateStd", "rateVsHis", "words")}
                                for r in rows], "createdAt": storage.now_iso()}
    storage.write_json(out_dir / "voices.json", doc)
    return doc


# ---------------------------------------------------------------- script in his own words
class HLine(BaseModel):
    slot: str = Field(description="slot id, same as the input")
    text: str = Field(description="the line as he would say it, Romanian, no audio tags inside")
    gloss: str = Field(description="short English gloss")
    tag: str = Field(description="one eleven_v3 audio tag for the line's delivery, e.g. [excited], [casual], "
                                 "[laughs], [amused], [curious]; or empty")


class HScript(BaseModel):
    lines: list[HLine]
    note: str = Field(description="one sentence: which of his habits the script uses")


HIS_WORDS_SYSTEM = """You rewrite a 10-second sponsor read so it sounds exactly like this Romanian YouTuber talking
off the cuff, not like ad copy. You get his real transcripts (his fillers, rhythm, slang, how he addresses viewers)
and the current script (same slots, same facts).

Rules:
- His words: reuse his own habits from the transcripts (e.g. "dragi prieteni", "frate"/"frățior", "băi", "pe bune",
  "ați înțeles ce zic?", "așa", "mai premium", "nu sunt chiar ... alea obișnuite"), short spoken clauses, a little
  self-correction or aside is fine. No marketing phrasing ("gama premium", "descoperiți", "acum disponibil").
- Same slots in the same order, same facts: the brand AURUM is named in the FIRST line (the holiday range
  "AURUM Sărbători" or "de la AURUM ... de sărbători"); the SECOND line is the black-truffle-and-sea-salt chips
  (he holds the bag up while saying it); the THIRD line ends the clip on a punchy, complete sentence.
- Length: the whole thing is spoken in ONE breath-group take of at most 8.6 s with natural pauses, so stay within
  the syllable budgets given (total <= the total budget). Fewer words beat rushing.
- Punctuation drives the delivery (commas, "..." for a beat, "!" for energy, "?" for his rhetorical questions).
- Pick one light eleven_v3 audio tag per line for the delivery ([excited], [casual], [laughs], [amused] ...), or none.
- Only the brief's facts: no retailer, price, URL or promo code."""


def his_words_script(p: dict, src_name: str, new_name: str, ref_projects: list[str], extra: str = "",
                     budgets: dict | None = None) -> dict:
    """Rewrite <src_name>_script.json in the creator's own spoken style -> <new_name>_script.json (same slots)."""
    from . import llm
    from .config import MODEL_PLANNER
    doc = load_script(p, src_name)
    S = doc["sentences"]
    refs = []
    for rid in ref_projects:
        t = storage.read_json(storage.project_dir(rid) / "transcript.json") or {}
        if t.get("text"):
            refs.append(f"--- {rid} ---\n{t['text'][:7000]}")
    budgets = budgets or {"A": (10, 13), "B": (20, 25), "C": (9, 12)}
    rows = [f"slot {s['slot']}: current \"{s['text']}\" ({director._syll(s['text'])} syl; EN: {s.get('gloss', '')}); "
            f"budget {budgets.get(s['slot'], (8, 14))[0]}-{budgets.get(s['slot'], (8, 14))[1]} syllables" for s in S]
    txt = "\n".join(["HIS TRANSCRIPTS (style reference):", *refs, "", "BRIEF:", doc.get("brief") or "",
                     "", "CURRENT SCRIPT (rewrite each line in his words):", *rows,
                     f"TOTAL BUDGET: <= {sum(budgets.get(s['slot'], (8, 14))[1] for s in S)} syllables", extra])
    out, _ = llm.structured(MODEL_PLANNER, HIS_WORDS_SYSTEM, [{"type": "text", "text": txt}], HScript, effort="high",
                            max_tokens=16000)
    got = {l.slot: l for l in out.lines}
    new = dict(doc)
    new["name"] = new_name
    new["from"] = src_name
    new["note"] = out.note
    new["sentences"] = [{**s, "text": got[s["slot"]].text.strip(), "gloss": got[s["slot"]].gloss.strip(),
                         "tag": got[s["slot"]].tag.strip()} for s in S]
    for k in ("assetId", "audio", "audioPath", "alignmentPath", "qa"):
        new.pop(k, None)
    storage.write_json(storage.project_dir(p["id"]) / f"{new_name}_script.json", new)
    return new


# ---------------------------------------------------------------- cleaner clone sample (v2)
def clone_clean(projects: list[str], key: str, name: str, min_snr: float = 18.5, log=print) -> dict:
    """IVC from only his cleanest lines: Demucs vocals vs the Demucs residual (music / room) under each transcript
    line; lines with vocal-to-residual >= min_snr dB, 0.3 s gaps, one loudness. -> projects/_voices/<key>.json"""
    import soundfile as sf
    rows, chunks = [], []
    gap = np.zeros(int(0.3 * SR), np.float32)
    for pid in projects:
        d = storage.PROJECTS_DIR / "_voices" / key.split("_")[0] / pid / "htdemucs" / "audio"
        v = _decode(d / "vocals.wav")
        b = _decode(d / "no_vocals.wav")
        for l in (storage.load_project(pid) or {}).get("transcript", []):
            i0, i1 = int(max(0, l["start"] - 0.08) * SR), int((l["end"] + 0.12) * SR)
            if l["end"] - l["start"] < 0.6:
                continue
            snr = 20 * np.log10((np.sqrt(np.mean(v[i0:i1] ** 2)) + 1e-9) / (np.sqrt(np.mean(b[i0:i1] ** 2)) + 1e-9))
            rows.append({"project": pid, "start": l["start"], "end": l["end"], "snr": round(float(snr), 1)})
            if snr >= min_snr:
                chunks += [v[i0:i1], gap]
    if not chunks:
        raise JobFailed("no clean lines")
    x = np.concatenate(chunks)
    import pyloudnorm as pyln
    x = x * 10 ** ((-18.0 - pyln.Meter(SR).integrated_loudness(x)) / 20)
    x = np.clip(x, -0.98, 0.98)
    work = storage.PROJECTS_DIR / "_voices" / key
    work.mkdir(parents=True, exist_ok=True)
    sample = work / "sample.wav"
    sf.write(sample, x, SR, subtype="PCM_16")
    secs = round(len(x) / SR, 1)
    kept = [r for r in rows if r["snr"] >= min_snr]
    log(f"clone sample: {len(kept)}/{len(rows)} lines with >= {min_snr} dB over the residual, {secs}s")
    with open(sample, "rb") as f:
        r = _post(f"{voice.API}/voices/add", files={"files": (sample.name, f, "audio/wav")},
                  data={"name": name, "remove_background_noise": "false",
                        "description": f"Recast IVC from his cleanest {secs}s (Demucs vocals, residual-ranked)"})
    if r.status_code >= 400:
        raise JobFailed(f"clone failed HTTP {r.status_code}: {r.text[:200]}")
    rec = {"voice_id": r.json()["voice_id"], "name": name, "creator": "@" + key.split("_")[0], "seconds": secs,
           "projects": projects, "minSnrDb": min_snr, "lines": kept, "sample": str(sample),
           "createdAt": storage.now_iso()}
    storage.write_json(storage.PROJECTS_DIR / "_voices" / f"{key}.json", rec)
    return rec
