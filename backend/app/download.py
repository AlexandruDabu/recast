"""Fetch a video by URL: cobalt first, yt-dlp fallback (cobalt returns empty files for YouTube)."""
import subprocess
from pathlib import Path
from typing import Callable

import httpx

from .config import COBALT_API_KEY, COBALT_API_URL, UVX


def _cobalt(url: str, out_dir: Path, log: Callable[[str], None]) -> tuple[Path, str] | None:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if COBALT_API_KEY:
        headers["Authorization"] = f"Api-Key {COBALT_API_KEY}"
    try:
        r = httpx.post(COBALT_API_URL + "/", json={"url": url, "videoQuality": "1080"}, headers=headers, timeout=30)
        data = r.json()
    except Exception as e:  # noqa: BLE001
        log(f"cobalt unreachable ({type(e).__name__})")
        return None
    status = data.get("status")
    if status not in ("tunnel", "redirect"):
        err = (data.get("error") or {}).get("code") if isinstance(data.get("error"), dict) else data.get("error")
        log(f"cobalt: {status} {err or ''}".strip())
        return None
    fname = data.get("filename") or "download.mp4"
    ext = Path(fname).suffix or ".mp4"
    dst = out_dir / f"download{ext}"
    log("cobalt: downloading tunnel")
    try:
        with httpx.stream("GET", data["url"], timeout=httpx.Timeout(30, read=300), follow_redirects=True) as resp:
            resp.raise_for_status()
            with open(dst, "wb") as f:
                for chunk in resp.iter_bytes(1 << 20):
                    f.write(chunk)
    except Exception as e:  # noqa: BLE001
        log(f"cobalt download failed ({type(e).__name__})")
        return None
    if dst.stat().st_size < 10_000:
        log(f"cobalt returned an empty file ({dst.stat().st_size} B)")
        dst.unlink(missing_ok=True)
        return None
    return dst, Path(fname).stem


def _ytdlp(url: str, out_dir: Path, log: Callable[[str], None]) -> tuple[Path, str]:
    log("yt-dlp: downloading")
    cmd = [UVX, "yt-dlp", "--no-playlist", "--no-progress",
           "-f", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
           "--merge-output-format", "mp4", "-o", str(out_dir / "download.%(ext)s"),
           "--print", "after_move:%(title)s", "--no-simulate", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {r.stderr.strip()[-400:]}")
    files = [p for p in out_dir.glob("download.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise RuntimeError("yt-dlp produced no file")
    title = (r.stdout.strip().splitlines() or ["video"])[-1]
    return files[0], title


def fetch(url: str, out_dir: Path, log: Callable[[str], None]) -> tuple[Path, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    got = _cobalt(url, out_dir, log)
    if got:
        return got
    return _ytdlp(url, out_dir, log)
