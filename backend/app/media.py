"""ffmpeg / ffprobe helpers."""
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from .config import FFMPEG, FFPROBE


def run(cmd: list[str], timeout: float | None = None) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} failed: {r.stderr.strip()[-600:]}")
    return r.stdout


def probe(path: Path) -> dict:
    out = run([FFPROBE, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)])
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise RuntimeError("no video stream found")
    fps = float(Fraction(v.get("avg_frame_rate") or v.get("r_frame_rate") or "25/1")) if (v.get("avg_frame_rate") or "0/0") != "0/0" else 25.0
    dur = float(data.get("format", {}).get("duration") or v.get("duration") or 0)
    return {
        "duration": round(dur, 3),
        "fps": round(fps, 3),
        "width": int(v["width"]),
        "height": int(v["height"]),
        "vcodec": v.get("codec_name"),
        "pix_fmt": v.get("pix_fmt"),
        "vbitrate": int(v.get("bit_rate") or 0),
        "color_space": v.get("color_space"),
        "acodec": a.get("codec_name") if a else None,
        "format": data.get("format", {}).get("format_name"),
        "rotation": _rotation(v),
    }


def _rotation(v: dict) -> int:
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(sd["rotation"])
    return int((v.get("tags") or {}).get("rotate", 0) or 0)


def needs_normalize(meta: dict, path: Path) -> bool:
    return not (
        meta["vcodec"] == "h264"
        and meta["pix_fmt"] in ("yuv420p", "yuvj420p")
        and path.suffix.lower() in (".mp4", ".m4v")
        and meta["acodec"] in (None, "aac", "mp3")
        and meta["rotation"] == 0
    )


def normalize(src: Path, dst: Path, crf: int = 16) -> None:
    """Re-encode to H.264 yuv420p + AAC mp4 (faststart) keeping resolution and fps."""
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
         "-c:v", "libx264", "-preset", "fast", "-crf", str(crf), "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)])


def cut(src: Path, dst: Path, start: float, dur: float, crf: int = 16) -> None:
    """Frame-accurate cut [start, start+dur] re-encoded to H.264 yuv420p + AAC mp4 (faststart)."""
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
         "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "fast", "-crf", str(crf),
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)])


def faststart_copy(src: Path, dst: Path) -> None:
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-map", "0", "-c", "copy", "-movflags", "+faststart", str(dst)])


def frame_at(video: Path, t: float, out: Path, width: int | None = None) -> Path:
    vf = ["-vf", f"scale={width}:-2"] if width else []
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1",
         *vf, "-q:v", "2", str(out)])
    return out


def extract_audio(video: Path, out: Path) -> Path:
    run([FFMPEG, "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "44100", "-b:a", "128k", str(out)])
    return out


def probe_audio_duration(path: Path) -> float:
    out = run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)])
    return round(float(out.strip() or 0), 3)
