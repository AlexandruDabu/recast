"""POST /api/scan/{id}/recast: cut the sponsored segment of a scanned video out of the full-quality source and
open it as a normal Recast project (same path as an upload: storage.new_project + analyzer.pipeline.analyze)."""
import shutil
from pathlib import Path

from .. import jobs, media, storage
from ..analyzer import transcribe as tr
from ..config import FFMPEG
from . import scan, sources

MIN_LEN, MAX_LEN, PAD = 20.0, 45.0, 1.5


class RecastError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def clip_window(seg: dict, words: list[dict], dur: float, lines: list[dict] | None = None) -> tuple[float, float]:
    """Sponsor segment padded to MIN_LEN..MAX_LEN seconds. Cut points prefer sentence boundaries (transcript lines)
    near the padded points, else the nearest pause between words, so the clip never starts/ends mid-word."""
    a, b = seg["start"] - PAD, seg["end"] + PAD
    if b - a > MAX_LEN:
        b = a + MAX_LEN
    if b - a < MIN_LEN:
        extra = MIN_LEN - (b - a)
        a, b = a - extra / 2, b + extra / 2
    if a < 0:
        a, b = 0.0, min(dur, b - a) if dur else b - a
    if dur and b > dur:
        a, b = max(0.0, a - (b - dur)), dur
    gaps = [(words[i]["end"], words[i + 1]["start"]) for i in range(len(words) - 1)] if words else []
    # sentence boundaries as (end of previous line, start of next line) gaps
    sgaps = [(lines[i]["end"], lines[i + 1]["start"]) for i in range(len(lines or []) - 1)]
    if a > 0.5:
        near = [g for g in sgaps if a - 3.0 <= g[1] <= a + 1.5 and g[1] - a < MAX_LEN - MIN_LEN]
        near = near or [g for g in gaps if a - 2.5 <= g[1] <= a + 1.0]
        if near:
            g = min(near, key=lambda g: abs(g[1] - a) - 0.5 * min(1.0, g[1] - g[0]))
            a = max(0.0, g[1] - min(0.3, (g[1] - g[0]) / 2))
    if not dur or b < dur - 0.5:
        near = [g for g in sgaps if b - 1.5 <= g[0] <= b + 3.0 and g[0] - a <= MAX_LEN + 3]
        near = near or [g for g in gaps if b - 1.0 <= g[0] <= b + 2.5]
        if near:
            g = min(near, key=lambda g: abs(g[0] - b) - 0.5 * min(1.0, g[1] - g[0]))
            b = g[0] + min(0.3, (g[1] - g[0]) / 2)
    return round(a, 2), round(min(b, dur) if dur else b, 2)


def ensure_hq(rec: dict, log) -> Path:
    """Full-quality source in the video cache (downloaded once, reused by later recasts)."""
    vdir = scan.VCACHE / rec["key"]
    hq = vdir / "hq.mp4"
    if hq.exists() and hq.stat().st_size > 100_000:
        log("full-quality source: cached")
        return hq
    m = rec["meta"]
    if m["platform"] == "youtube":
        return sources.download_hq(m["url"], hq, log)
    sources.fetch_short(m["url"], m["platform"], vdir, log)
    return hq


def cut(src: Path, a: float, b: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    media.run([FFMPEG, "-y", "-v", "error", "-ss", f"{a:.3f}", "-i", str(src), "-t", f"{b - a:.3f}",
               "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium", "-crf", "16",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], timeout=1800)
    return out


def start(scan_id: str, video_id: str, creator: str | None = None, title: str | None = None,
          start_s: float | None = None, end_s: float | None = None) -> dict:
    from ..main import _slug, public_project  # reuse the upload path's helpers (lazy: main imports us)

    rep = scan.load_report(scan_id)
    if not rep:
        raise RecastError(404, f"scan '{scan_id}' not found")
    if rep.get("status") != "done":
        raise RecastError(409, f"scan is not finished (status={rep.get('status')})")
    v = next((x for x in rep.get("videos", []) if x["id"] == video_id), None)
    if not v:
        raise RecastError(404, f"video '{video_id}' is not in scan {scan_id}")
    rec = storage.read_json(scan.VCACHE / video_id / "video.json")
    if not rec:
        raise RecastError(409, f"cached analysis for {video_id} is missing; re-run the scan")
    seg = v.get("sponsorAt")
    if start_s is not None and end_s is not None and 0 <= float(start_s) < float(end_s):
        seg = {"start": float(start_s), "end": float(end_s)}  # caller picked another segment
    if not seg:
        raise RecastError(409, "no timestamped sponsor segment in this video: nothing to re-sponsor")
    raw = storage.read_json(scan.VCACHE / video_id / "transcript.json") or {}
    lines = storage.read_json(scan.VCACHE / video_id / "lines.json") or []
    a, b = clip_window(seg, tr.words_of(raw), float(v["duration"] or 0), lines)

    who = rep.get("name") or rep.get("handle") or "creator"
    title = (title or f"{who} // {v.get('sponsor') or 'sponsored'} @ {scan.mmss(a)}").strip()[:120]
    pid = f"{_slug(title)}-{storage.new_id()[:6]}"
    source = f"{v['url'].split('://', 1)[-1].removeprefix('www.')} @ {scan.mmss(a)}"
    p = storage.new_project(pid, title=title, source=source, creator=creator or rep.get("handle") or "")
    p["_scan"] = {"scanId": scan_id, "videoId": video_id, "start": a, "end": b, "sponsorAt": seg}
    p["status"] = "analyzing"  # set before the worker starts writing to project.json
    storage.save_project(p)
    job = jobs.Job("analyze", pid)
    from .worker import spawn
    spawn(job, "recast", {"projectId": pid, "videoId": video_id, "start": a, "end": b, "title": v["title"]})
    return {"project": public_project(p), "job": job.public()}


def run(j: jobs.Job, params: dict) -> dict:
    """Worker side: full-quality source -> precise cut -> the normal analyze pipeline."""
    from ..analyzer import pipeline
    pid, a, b = j.project_id, float(params["start"]), float(params["end"])
    rec = storage.read_json(scan.VCACHE / params["videoId"] / "video.json")
    j.progress(0.01, "download", f"recast clip {scan.mmss(a)}-{scan.mmss(b)} ({b - a:.0f}s) of '{params.get('title', '')[:60]}'")
    hq = ensure_hq(rec, j.log)
    clip = cut(hq, a, b, storage.project_dir(pid) / "download" / "clip.mp4")
    j.log(f"cut {b - a:.1f}s at full quality")
    try:
        return pipeline.analyze(j, src=clip)
    finally:
        shutil.rmtree(storage.project_dir(pid) / "download", ignore_errors=True)
