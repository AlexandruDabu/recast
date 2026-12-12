"""Stage 2: ElevenLabs Scribe v2 (word-level) unless transcript.json already exists,
then sentence-level TranscriptLine[]."""
import re
from pathlib import Path

import httpx

from .. import storage
from ..config import ELEVENLABS_API_KEY

SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"
_END = re.compile(r"[.?!…]+[\"”»')\]]*$")


def scribe(audio: Path, out: Path, log) -> dict:
    if not ELEVENLABS_API_KEY:
        raise RuntimeError("ELEVENLABS_API_KEY missing")
    log("scribe_v2: uploading audio")
    with open(audio, "rb") as f:
        r = httpx.post(
            SCRIBE_URL,
            headers={"xi-api-key": ELEVENLABS_API_KEY},
            data={"model_id": "scribe_v2", "timestamps_granularity": "word", "tag_audio_events": "false"},
            files={"file": (audio.name, f, "audio/mpeg")},
            timeout=httpx.Timeout(30, read=900),
        )
    if r.status_code >= 400:
        raise RuntimeError(f"Scribe HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    storage.write_json(out, data)
    return data


def words_of(raw: dict) -> list[dict]:
    return [w for w in raw.get("words", []) if w.get("type") == "word" and w.get("text", "").strip()]


def to_lines(raw: dict, max_gap: float = 1.5) -> list[dict]:
    """Split word tokens into sentences on terminal punctuation (or a long pause)."""
    lines: list[dict] = []
    cur: list[dict] = []
    tokens = [t for t in raw.get("words", []) if t.get("type") in ("word", "spacing")]

    def flush():
        ws = [t for t in cur if t["type"] == "word"]
        if ws:
            text = "".join(t["text"] for t in cur).strip()
            text = re.sub(r"\s+", " ", text)
            lines.append({"start": round(ws[0]["start"], 2), "end": round(ws[-1]["end"], 2), "text": text})
        cur.clear()

    prev_end = None
    for t in tokens:
        if t["type"] == "word" and prev_end is not None and t["start"] - prev_end > max_gap and cur:
            flush()
        cur.append(t)
        if t["type"] == "word":
            prev_end = t["end"]
            if _END.search(t["text"].strip()):
                flush()
    flush()
    return lines


def transcribe(pdir: Path, log) -> tuple[list[dict], dict]:
    raw_path = pdir / "transcript.json"
    raw = storage.read_json(raw_path)
    if raw and raw.get("words"):
        log(f"transcript.json exists ({len(words_of(raw))} words, lang={raw.get('language_code')}): reusing")
    else:
        audio = pdir / "audio.mp3"
        if not audio.exists():
            log("no audio track: empty transcript")
            return [], {}
        raw = scribe(audio, raw_path, log)
        log(f"scribe: {len(words_of(raw))} words, lang={raw.get('language_code')}")
    lines = to_lines(raw)
    storage.write_json(pdir / "analysis" / "transcript_lines.json", lines)
    return lines, raw
