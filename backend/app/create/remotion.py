"""The Create edit layer (CONTRACT §8.1): write props.json into the render folder and call the Remotion CLI in web/.
Every src in the props is relative to the render folder (--public-dir). Raises JobFailed if the CLI fails, so the
caller can fall back to the ffmpeg/libass path."""
import contextlib
import fcntl
import json
import shutil
import subprocess
import time
from pathlib import Path

from ..config import ROOT
from ..jobs import JobFailed

WEB = ROOT / "web"
LOCK = ROOT / "projects" / "_create" / "local.lock"


@contextlib.contextmanager
def local_lock(log=None):
    """One heavy local step (Remotion, ffmpeg sheets) at a time across all render workers (8 GB laptop)."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as fh:
        t = time.time()
        fcntl.flock(fh, fcntl.LOCK_EX)
        if log and time.time() - t > 1:
            log(f"local: waited {time.time() - t:.0f}s for the local lock")
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def speech_captions(words: list[dict], end: float, max_words: int = 4) -> list[dict]:
    """TikTok-style spoken captions (karaoke words) from Scribe words: chunks of <= max_words, split after , . ? !"""
    out, cur = [], []
    for w in words:
        if w["start"] >= end:
            break
        cur.append(w)
        if len(cur) >= max_words or w["text"].rstrip()[-1:] in ",.?!":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    caps = []
    for i, g in enumerate(out):
        nxt = out[i + 1][0]["start"] if i + 1 < len(out) else end
        e = round(min(nxt, g[-1]["end"] + 0.35, end), 3)
        caps.append({"text": " ".join(w["text"] for w in g), "start": round(g[0]["start"], 3), "end": e,
                     "style": "lyric", "words": [{"text": w["text"], "start": round(w["start"], 3),
                                                  "end": round(min(w["end"], e), 3)} for w in g]})
    return caps


def words_for(scribe_words: list[dict], s0: float, s1: float) -> list[dict]:
    """Scribe words inside [s0, s1] of the song (the song's own clock)."""
    return [w for w in scribe_words if w.get("type", "word") == "word" and s0 - 0.05 <= w["start"] < s1]


def lyric_captions(lines: list[dict], words: list[dict], s0: float, length: float, drop_song: float | None = None,
                   min_start: float = 0.0, max_words: int = 7) -> list[dict]:
    """Karaoke captions on the OUTPUT timeline (song time - s0) with per-word timings.

    Lines follow the timed lyrics; tiny lines (a countdown "Trei, / doi, / unu,") are merged, the word that lands on
    the drop starts its own caption, long lines are split. Lines that start before min_start are skipped (no half
    lines at the very start)."""
    used: set[int] = set()
    per_line: list[list[dict]] = []
    for i, ln in enumerate(lines):
        lw = [w for w in words if ln["start"] - 0.02 <= w["start"] < ln["end"] and id(w) not in used]
        used.update(id(w) for w in lw)
        if ln["start"] - s0 < min_start or ln["start"] - s0 >= length - 0.25:
            continue
        if i and lines[i - 1]["start"] - s0 < min_start and ln["start"] - lines[i - 1]["end"] < 0.3:
            continue  # the second half of a sentence that started before the video ("...nu mă / mai opresc acum")
        lw = [w for w in lw if w["start"] - s0 < length - 0.25]
        if lw:
            per_line.append(lw)
    out: list[list[dict]] = []
    cur: list[dict] = []

    def flush():
        if cur:
            out.append(list(cur))
            cur.clear()

    for i, lw in enumerate(per_line):
        for w in lw:
            on_drop = drop_song is not None and abs(w["start"] - drop_song) < 0.12
            gap = (w["start"] - cur[-1]["end"]) if cur else 0
            if on_drop or len(cur) >= max_words or gap > 1.1:
                flush()
            cur.append(w)
            if on_drop:
                flush()
        nxt = per_line[i + 1] if i + 1 < len(per_line) else []
        if not (len(cur) <= 2 and 0 < len(nxt) <= 2):  # only tiny lines merge with a tiny next line (a countdown)
            flush()
    flush()
    caps = []
    for i, grp in enumerate(out):
        start = round(grp[0]["start"] - s0, 3)
        if drop_song is not None and abs(grp[0]["start"] - drop_song) < 0.12:
            start = round(drop_song - s0, 3)  # the drop word appears ON the drop frame, never a frame early
            grp[0] = dict(grp[0], start=drop_song)
        nxt = (out[i + 1][0]["start"] - s0) if i + 1 < len(out) else length
        end = round(min(nxt, grp[-1]["end"] - s0 + 0.45, length), 3)
        caps.append({"text": " ".join(w["text"] for w in grp), "start": max(0.0, start), "end": end, "style": "lyric",
                     "words": [{"text": w["text"], "start": round(w["start"] - s0, 3),
                                "end": round(min(w["end"] - s0, end), 3)} for w in grp]})
    return caps


def render(props: dict, rd: Path, log, out_name: str = "video.mp4", timeout: int = 900,
           props_name: str = "props.json") -> Path:
    props_path = rd / props_name
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=1))
    out = rd / out_name
    npx = shutil.which("npx") or "npx"
    cmd = [npx, "remotion", "render", "remotion/index.tsx", "UgcEdit", str(out), f"--props={props_path}",
           f"--public-dir={rd}", "--log=error", "--concurrency=2"]
    with local_lock(log):
        t = time.time()
        log(f"remotion: rendering {props['duration']:.2f}s edit ({len(props['shots'])} shots, "
            f"{len(props['captions'])} captions)")
        r = subprocess.run(cmd, cwd=WEB, capture_output=True, text=True, timeout=timeout)
    if r.returncode or not out.exists():
        raise JobFailed(f"remotion render failed: {(r.stderr or r.stdout)[-400:]}")
    log(f"remotion: wrote {out.name} in {time.time() - t:.0f}s")
    return out
