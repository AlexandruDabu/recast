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


def tts(voice_id: str, text: str, out: Path, *, language: str = "", speed: float = 1.0,
        previous_text: str = "", next_text: str = "") -> Path:
    body = {"text": text, "model_id": TTS_MODEL,
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.9, "style": 0.25, "use_speaker_boost": True,
                               "speed": round(max(0.7, min(1.2, speed)), 3)}}
    if language:
        body["language_code"] = language
    if previous_text:
        body["previous_text"] = previous_text[-400:]
    if next_text:
        body["next_text"] = next_text[:400]
    r = httpx.post(f"{API}/text-to-speech/{voice_id}?output_format=mp3_44100_128", headers=_h(), json=body, timeout=120)
    if r.status_code >= 400 and "language_code" in body:
        body.pop("language_code")
        r = httpx.post(f"{API}/text-to-speech/{voice_id}?output_format=mp3_44100_128", headers=_h(), json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"TTS HTTP {r.status_code}: {r.text[:200]}")
    out.write_bytes(r.content)
    return out


def speak_fitted(voice_id: str, text: str, target: float, out: Path, log, **kw) -> tuple[Path, float]:
    """TTS, then one speed-corrected retry if the duration misses the target by >6%."""
    tts(voice_id, text, out, **kw)
    d = media.probe_audio_duration(out)
    if target > 0 and abs(d - target) / target > 0.06:
        speed = max(0.7, min(1.2, d / target))
        log(f"tts: {d:.2f}s vs target {target:.2f}s -> retry at speed {speed:.2f}")
        tts(voice_id, text, out, speed=speed, **kw)
        d = media.probe_audio_duration(out)
    return out, d


def language_code(p: dict, text: str) -> str:
    t = f" {text.lower()} "
    if re.search(r"[ăâîșțşţ]", t) or sum(w in t for w in (" și ", " că ", " pentru ", " de la ", " mai ", " este ")) >= 2:
        return "ro"
    if sum(w in t for w in (" the ", " and ", " to ", " you ", " for ", " this ", " is ")) >= 2:
        return "en"
    return LANG.get((p.get("pitch", {}).get("language") or "").lower(), "")
