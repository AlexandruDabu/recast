"""Stage 1: ffprobe meta, normalize to H.264 source.mp4, poster, audio."""
import shutil
from pathlib import Path

from .. import media, storage
from ..config import MAX_SECONDS


def clip_range(duration: float, start: float | None = None, end: float | None = None) -> tuple[float, float, bool]:
    """-> (start, end, capped): the part of a source we keep (at most MAX_SECONDS)."""
    s0 = max(0.0, min(float(start or 0.0), max(0.0, duration - 0.5)))
    e0 = duration if end is None else min(duration, float(end))
    e0 = min(e0, s0 + MAX_SECONDS)
    capped = start is not None or end is not None or duration > MAX_SECONDS + 0.05
    return round(s0, 3), round(max(e0, s0 + 0.5), 3), capped


def ingest(pdir: Path, src: Path, log, start: float | None = None, end: float | None = None) -> dict:
    """New sources are cut to [start, start + MAX_SECONDS] (first MAX_SECONDS when no start is given). The project's
    existing source.mp4 (re-analysis) is never cut again."""
    dst = pdir / "source.mp4"
    meta = media.probe(src)
    log(f"probe: {meta['width']}x{meta['height']} @ {meta['fps']}fps, {meta['duration']:.2f}s, {meta['vcodec']}")
    clip = None
    if src.resolve() != dst.resolve():
        s0, e0, capped = clip_range(meta["duration"], start, end)
        if capped:
            clip = {"start": s0, "end": e0, "sourceDuration": round(meta["duration"], 3)}
            why = "" if start is not None else f" (source is {meta['duration']:.1f}s, max {MAX_SECONDS:.0f}s per clip)"
            log(f"clip: keeping {s0:.2f}-{e0:.2f}s{why}")
            media.cut(src, dst, s0, e0 - s0)
        elif media.needs_normalize(meta, src):
            log(f"normalizing {meta['vcodec']} -> h264 (libx264 crf16)")
            media.normalize(src, dst)
        else:
            shutil.copyfile(src, dst)
    elif media.needs_normalize(meta, dst):
        tmp = pdir / "source.norm.mp4"
        log(f"normalizing {meta['vcodec']} -> h264 (libx264 crf16)")
        media.normalize(dst, tmp)
        tmp.replace(dst)
    meta = media.probe(dst)
    if clip:
        meta["clip"] = clip
    storage.write_json(pdir / "analysis" / "meta.json", meta)

    poster = pdir / "poster.jpg"
    if not poster.exists():
        media.frame_at(dst, min(2.0, meta["duration"] / 2), poster)
    if not (pdir / "audio.mp3").exists() and meta.get("acodec"):
        media.extract_audio(dst, pdir / "audio.mp3")
        log("audio extracted")
    return meta
