"""Stage 1: ffprobe meta, normalize to H.264 source.mp4, poster, audio."""
import shutil
from pathlib import Path

from .. import media, storage


def ingest(pdir: Path, src: Path, log) -> dict:
    dst = pdir / "source.mp4"
    meta = media.probe(src)
    log(f"probe: {meta['width']}x{meta['height']} @ {meta['fps']}fps, {meta['duration']:.2f}s, {meta['vcodec']}")
    if src.resolve() != dst.resolve():
        if media.needs_normalize(meta, src):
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
    storage.write_json(pdir / "analysis" / "meta.json", meta)

    poster = pdir / "poster.jpg"
    if not poster.exists():
        media.frame_at(dst, min(2.0, meta["duration"] / 2), poster)
    if not (pdir / "audio.mp3").exists() and meta.get("acodec"):
        media.extract_audio(dst, pdir / "audio.mp3")
        log("audio extracted")
    return meta
