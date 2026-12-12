"""Analyze job: download? -> ingest -> transcribe -> shots -> frames -> OCR -> vision -> merge.
Every stage writes to projects/<id>/ (analysis/, frames/) and is skipped when its output already
exists, unless `fresh` asks for it. LLM stages (vision, merge) always re-run on an explicit re-analyze."""
from pathlib import Path

from .. import storage
from ..config import MAX_SECONDS
from ..jobs import Job, JobFailed
from . import frames as frames_mod
from . import ingest as ingest_mod
from . import merge as merge_mod
from . import ocr as ocr_mod
from . import shots as shots_mod
from . import transcribe as transcribe_mod
from . import vision as vision_mod


def analyze(job: Job, src: Path | None = None, url: str | None = None, fresh: set[str] | None = None,
            clip_start: float | None = None, clip_end: float | None = None) -> dict:
    pid = job.project_id
    pdir = storage.project_dir(pid)
    an = pdir / "analysis"
    an.mkdir(parents=True, exist_ok=True)
    fresh = fresh or set()
    every = "all" in fresh

    def stage(name: str, frac: float, line: str):
        job.progress(frac, name, line)

    prev_moments = (storage.load_project(pid) or {}).get("moments") or []
    storage.update_project(pid, status="analyzing")

    # 0. download
    if url and not (pdir / "source.mp4").exists():
        stage("download", 0.01, f"fetching {url}")
        from ..download import fetch
        try:
            src, title = fetch(url, pdir / "download", job.log)
        except Exception as e:  # noqa: BLE001
            raise JobFailed(f"download failed: {e}") from e
        p = storage.load_project(pid)
        if p and (not p.get("title") or p["title"] == url):
            storage.update_project(pid, title=title[:120])
        job.log(f"downloaded {src.name} ({src.stat().st_size / 1e6:.1f} MB)")

    # 1. ingest
    stage("ingest", 0.05, "probing + normalizing video")
    meta_path = an / "meta.json"
    if src is None and (pdir / "source.mp4").exists() and meta_path.exists() and not every:
        meta = storage.read_json(meta_path)
        job.log("ingest: cached")
    else:
        if src is None:
            src = pdir / "source.mp4"
            if not src.exists():
                raise JobFailed("no source video in project")
        meta = ingest_mod.ingest(pdir, src, job.log, clip_start, clip_end)
    storage.update_project(pid, duration=meta["duration"], fps=meta["fps"], width=meta["width"], height=meta["height"],
                           video=storage.files_url(pid, "source.mp4"), poster=storage.files_url(pid, "poster.jpg"))
    if meta.get("clip"):
        c = meta["clip"]
        storage.update_project(pid, clip=c, notice=f"kept {c['start']:.2f}-{c['end']:.2f}s of a {c['sourceDuration']:.1f}s "
                                                    f"source (clips are max {MAX_SECONDS:.0f}s)")
    if url or src and src.parent.name == "download":
        import shutil
        shutil.rmtree(pdir / "download", ignore_errors=True)

    # 2. transcribe
    stage("transcribe", 0.12, "speech-to-text (ElevenLabs Scribe v2, word timestamps)")
    lines, raw = transcribe_mod.transcribe(pdir, job.log)
    storage.update_project(pid, transcript=lines)
    job.log(f"transcript: {len(lines)} sentences")

    # 3. shots
    stage("shots", 0.22, "detecting shots + camera motion")
    shots = storage.read_json(an / "shots.json")
    if not shots or every or "shots" in fresh:
        shots = shots_mod.analyze_shots(pdir, meta, job.log)
    else:
        job.log(f"shots: cached ({len(shots)})")

    # 4. frames
    stage("frames", 0.3, "sampling frames (1 fps + shot starts) + clean plates")
    frames = storage.read_json(pdir / "frames" / "index.json")
    if not frames or every or "frames" in fresh or not all(s.get("plate") or s["end"] - s["start"] < 2 for s in shots):
        frames = frames_mod.sample_frames(pdir, meta, shots, job.log)
        shots = storage.read_json(an / "shots.json")
    else:
        job.log(f"frames: cached ({len(frames)})")

    # 5. OCR
    stage("ocr", 0.38, "Apple Vision OCR (ro-RO, en-US)")
    ocr = storage.read_json(an / "ocr.json")
    if not ocr or every or "ocr" in fresh or "frames" in fresh:
        ocr = ocr_mod.run_ocr(pdir, frames, job.log)
    else:
        job.log(f"OCR: cached ({len(ocr.get('tracks', []))} tracks)")

    # 6. vision
    stage("vision", 0.45, "Claude vision: static inventory on clean plates + frame batches")
    vis = storage.read_json(an / "vision.json")
    if not vis or every or "vision" in fresh or "llm" in fresh:
        vis = vision_mod.run_vision(pdir, frames, shots, ocr, job.log, progress=lambda: job.progress(0.55))
    else:
        job.log("vision: cached")

    # 7. merge
    stage("merge", 0.75, "Claude merges speech + OCR + vision + shots into the Promo Map")
    pm = merge_mod.merge(pdir, meta, lines, raw, shots, frames, ocr, vis, job.log, prev_moments=prev_moments)

    # 8. track moving objects (SAM 3 video + CSRT gap fill)
    stage("track", 0.88, "tracking moving objects (SAM 3 video + CSRT)")
    from . import track as track_mod
    n = track_mod.add_tracks(pdir, pid, meta, pm["moments"], job.log)
    for m in pm["moments"]:
        m.pop("_trackPrompt", None)
    storage.write_json(an / "promo_map.json", pm)
    job.log(f"track: {n} moment(s) tracked" if n else "track: no moving objects")

    p = storage.load_project(pid)
    p.update(pitch=pm["pitch"], moments=pm["moments"], suggestions=pm["suggestions"], status="analyzed")
    p.pop("error", None)
    storage.save_project(p)
    for m in pm["moments"]:
        job.log(f"found {m['lane']}: {m['title']} @ {m['start']:.1f}-{m['end']:.1f}s")
    return {"projectId": pid, "moments": len(pm["moments"])}


def on_error(job: Job, msg: str):
    p = storage.load_project(job.project_id)
    if p:
        p["status"] = "analyzed" if p.get("moments") else "error"
        p["error"] = msg[:500]
        storage.save_project(p)
