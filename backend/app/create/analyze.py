"""Song analysis for Create: song.mp3, timed lyrics (Scribe v2), beats/BPM (librosa), the hook (best 10-20 s by
chroma self-similarity + energy + lyric repetition) and mood/genre/language (Claude, quick look).
Every stage writes to projects/_create/<id>/ (scribe.json, features.json) so it can be re-run alone."""
import re
import subprocess
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from .. import media, storage
from ..config import FFMPEG, MODEL_VISION
from ..jobs import Job, JobFailed
from . import store

SR = 22050
HOOK_LENGTHS = (12.0, 15.0, 18.0)


def ingest(job: Job, sid: str, src: Path | None, url: str | None) -> Path:
    d = store.sdir(sid)
    out = d / "song.mp3"
    if url and not src:
        from ..download import fetch
        job.progress(0.03, "download", f"fetching {url}")
        src, title = fetch(url, d / "download", job.log)
        s = store.load(sid) or {}
        if not s.get("title") or s["title"] == url:
            store.update(sid, title=title[:120])
    if src and Path(src).resolve() != out.resolve():
        r = subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", "44100",
                            "-b:a", "192k", str(out)], capture_output=True, text=True, timeout=300)
        if r.returncode or not out.exists():
            raise JobFailed(f"could not read the audio: {r.stderr[-200:]}")
    if not out.exists():
        raise JobFailed("no song audio")
    dur = media.probe_audio_duration(out)
    store.update(sid, audio=store.url(sid, "song.mp3"), duration=round(dur, 2))
    job.log(f"audio: song.mp3 {dur:.1f}s")
    return out


# ---------------------------------------------------------------- lyrics
def lyrics(job: Job, sid: str, song: Path) -> tuple[list[dict], str | None, list[dict]]:
    from ..analyzer.transcribe import scribe
    d = store.sdir(sid)
    raw = storage.read_json(d / "scribe.json")
    if not raw:
        job.progress(0.15, "lyrics", "speech-to-text on the song (ElevenLabs Scribe v2, word timestamps)")
        raw = scribe(song, d / "scribe.json", job.log)
    words = [w for w in raw.get("words", []) if w.get("type") == "word" and w.get("text", "").strip()]
    lines, cur = [], []

    def flush():
        if cur:
            lines.append({"start": round(cur[0]["start"], 2), "end": round(cur[-1]["end"], 2),
                          "text": re.sub(r"\s+", " ", " ".join(w["text"].strip() for w in cur)).strip()})
            cur.clear()

    for w in words:
        if cur and (w["start"] - cur[-1]["end"] > 0.45 or len(cur) >= 8 or w["end"] - cur[0]["start"] > 4.2):
            flush()
        cur.append(w)
        if re.search(r"[.!?,;]$", w["text"].strip()) and len(cur) >= 3:
            flush()
    flush()
    job.log(f"lyrics: {len(words)} words in {len(lines)} lines ({raw.get('language_code')})")
    return lines, raw.get("language_code"), words


# ---------------------------------------------------------------- beats + hook
def _norm(t: str) -> str:
    return " ".join(re.findall(r"[a-zăâîșşțţ0-9]+", t.lower()))


def features(job: Job, sid: str, song: Path, lines: list[dict]) -> dict:
    import librosa
    job.progress(0.45, "beats", "beats, BPM, chroma self-similarity, energy (librosa)")
    y, sr = librosa.load(str(song), sr=SR, mono=True)
    dur = len(y) / sr
    hop = 512
    tempo, bf = librosa.beat.beat_track(y=y, sr=sr, hop_length=hop)
    bpm = float(np.atleast_1d(tempo)[0])
    beats = librosa.frames_to_time(bf, sr=sr, hop_length=hop)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    cb = librosa.util.sync(chroma, bf, aggregate=np.median)[:, 1:-1]  # one column per beat interval
    rb = librosa.util.sync(rms[None], bf, aggregate=np.mean)[0][1:-1]
    n = cb.shape[1]
    R = librosa.segment.recurrence_matrix(cb, width=9, mode="affinity", sym=True)
    rep = R.sum(axis=1)  # how strongly each beat's harmony comes back elsewhere in the song
    # lyric repetition: lines whose text comes back
    keys = [_norm(l["text"])[:28] for l in lines]
    counts = {k: sum(1 for k2 in keys if k and k2 and (k2.startswith(k[:16]) or k.startswith(k2[:16]))) for k in keys}
    cands = []
    for L in HOOK_LENGTHS:
        for i in range(0, max(0, n - 4), 2):
            t0 = float(beats[i])
            if t0 + L > dur - 1:
                break
            j = int(np.searchsorted(beats, t0 + L))
            if j >= len(beats) or j - i < 8:
                continue
            seg = slice(i, min(j, n))
            inside = [(l, counts[k]) for l, k in zip(lines, keys) if l["start"] >= t0 - 0.2 and l["end"] <= beats[j] + 0.3]
            span = float(beats[j]) - t0
            sung = sum(l["end"] - l["start"] for l, _ in inside) / span
            # lyric repetition weighted by sung time: real lines (>= 3 words) that come back elsewhere in the song
            lyr = sum((l["end"] - l["start"]) * (min(c, 4) - 1) / 3.0 for l, c in inside
                      if len(l["text"].split()) >= 3) / span
            cands.append({"start": round(t0, 2), "end": round(float(beats[j]), 2), "i": i, "j": j, "rep": float(rep[seg].mean()),
                          "energy": float(rb[seg].mean()), "lyr": float(lyr), "sung": float(sung), "lines": inside})
    if not cands:
        raise JobFailed("song too short for a 10-20 s hook")
    rmax = max(c["rep"] for c in cands) or 1.0
    emax = max(c["energy"] for c in cands) or 1.0
    lmax = max(c["lyr"] for c in cands) or 1.0
    for c in cands:
        c["score"] = 0.35 * c["rep"] / rmax + 0.25 * c["energy"] / emax + 0.40 * c["lyr"] / lmax \
            - 0.01 * abs((c["end"] - c["start"]) - 15.0)
        if c["sung"] < 0.45:  # mostly instrumental: not a hook for lyric videos
            c["score"] -= 0.3
        # start with the vocal: a lyric line should begin within a beat of the window start
        if not any(abs(l["start"] - c["start"]) < 0.6 for l, _ in c["lines"]):
            c["score"] -= 0.1
    best = max(cands, key=lambda c: c["score"])
    top_line = max(best["lines"], key=lambda x: (x[1], len(x[0]["text"]))) if best["lines"] else None
    erank = 100 * np.mean([c["energy"] <= best["energy"] for c in cands])
    why = (f"repeats the most in the song (chroma self-similarity {best['rep'] / rmax:.0%} of max), energy above "
           f"{erank:.0f}% of the track" + (f", '{top_line[0]['text']}' comes back {top_line[1]}x in the lyrics"
                                         if top_line and top_line[1] > 1 else ""))
    hook = {"start": best["start"], "end": best["end"], "why": why}
    feats = {"bpm": round(bpm, 1), "beats": [round(float(b), 3) for b in beats], "duration": round(dur, 2),
             "hook": hook, "energyCurve": [round(float(x), 4) for x in librosa.util.sync(rms[None], bf[::8])[0]],
             "centroidHz": round(float(librosa.feature.spectral_centroid(y=y, sr=sr).mean()), 0),
             "top": sorted([{k: c[k] for k in ("start", "end", "score", "rep", "energy", "lyr", "sung")} for c in cands],
                           key=lambda c: -c["score"])[:5]}
    storage.write_json(store.sdir(sid) / "features.json", feats)
    job.log(f"beats: {bpm:.0f} BPM, {len(beats)} beats; hook {hook['start']:.1f}-{hook['end']:.1f}s: {why}")
    return feats


# ---------------------------------------------------------------- mood / genre
class Look(BaseModel):
    genre: str = Field(description="main genre, short (e.g. 'Romanian pop', 'dance-pop', 'indie rock')")
    mood: list[str] = Field(description="3-5 mood words, lower case")
    language: str = Field(description="ISO 639-1 code of the lyrics")
    summary: str = Field(description="one sentence: what the song is about and its vibe")


def look(job: Job, song: dict, lines: list[dict], feats: dict) -> Look:
    from .. import llm
    job.progress(0.8, "mood", "Claude: mood + genre from the lyrics and features")
    txt = "\n".join([f"SONG: {song.get('title')} by {song.get('artist')}", f"BPM {feats['bpm']}, duration {feats['duration']}s, "
                     f"spectral centroid {feats['centroidHz']} Hz, hook {feats['hook']['start']}-{feats['hook']['end']}s",
                     "LYRICS (timed):", *[f"[{l['start']:.0f}] {l['text']}" for l in lines][:120]])
    out, _ = llm.structured(MODEL_VISION, "You tag songs for a short-video marketing tool. Be concrete and brief.",
                            [{"type": "text", "text": txt}], Look, effort="low", max_tokens=2000)
    return out


def run(job: Job, sid: str, src: Path | None = None, url: str | None = None) -> dict:
    store.update(sid, status="analyzing", jobId=job.id)
    song = ingest(job, sid, src, url)
    lines, lang, _ = lyrics(job, sid, song)
    feats = features(job, sid, song, lines)
    s = store.load(sid)
    lk = look(job, s, lines, feats)
    store.update(sid, status="ready", bpm=feats["bpm"], beats=feats["beats"], hook=feats["hook"], lyrics=lines,
                 mood=lk.mood, genre=lk.genre, language=lk.language or lang, summary=lk.summary)
    job.log(f"ready: {lk.genre}; {', '.join(lk.mood)}")
    return {"songId": sid, "hook": feats["hook"], "bpm": feats["bpm"]}


def on_error(job: Job, msg: str):
    sid = (job.data.get("params") or {}).get("songId")
    if sid:
        store.update(sid, status="failed", error=msg[:300])
