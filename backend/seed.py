"""Seed the two demo projects through the real analyze pipeline (reuses existing transcript.json).

    .venv/bin/python -m backend.seed                 # both, reuse cached stages
    .venv/bin/python -m backend.seed selly-outro     # one
    .venv/bin/python -m backend.seed --fresh llm     # re-run vision + merge (or: all, shots, frames, ocr)
"""
import argparse
import time

from backend.app import jobs, storage
from backend.app.analyzer import pipeline
from backend.app.config import CLIPS_DIR

DEMOS = {
    "selly-outro": dict(clip="G_outro_desk.mp4", title="Selly Show // reaction outro", creator="@selly",
                        source="youtube.com/watch?v=NMRzdeCzjA0 @ 09:44"),
    "selly-intro": dict(clip="A_intro_chips.mp4", title="Selly Show // sponsored intro", creator="@selly",
                        source="youtube.com/watch?v=NMRzdeCzjA0 @ 00:00"),
    # 10 s demo cuts (clips are max 10 s); clipOf lets the track stage reuse the parent's frame-accurate track
    "selly-promo": dict(clip="A_intro_chips.mp4", start=20.64, end=30.64, title="Selly Show // sponsor read (10s)",
                        creator="@selly", source="youtube.com/watch?v=NMRzdeCzjA0 @ 00:20.6",
                        clipOf={"project": "selly-intro", "offset": 20.64}),
    "selly-thanks": dict(clip="G_outro_desk.mp4", start=27.30, end=33.30, title="Selly Show // sponsor thanks (6s)",
                         creator="@selly", source="youtube.com/watch?v=NMRzdeCzjA0 @ 10:11.3",
                         clipOf={"project": "selly-outro", "offset": 27.30}),
}


def seed(pid: str, fresh: set[str]):
    d = DEMOS[pid]
    p = storage.load_project(pid)
    if not p:
        p = storage.new_project(pid, d["title"], d["source"], d["creator"])
    else:
        p.update(title=d["title"], source=d["source"], creator=d["creator"])
        storage.save_project(p)
    if d.get("clipOf"):
        storage.update_project(pid, clipOf=d["clipOf"])
    shared = storage.PROJECTS_DIR / "_voices" / "selly.json"  # the creator's cloned voice (no new clone)
    if d["creator"] == "@selly" and shared.exists() and not (storage.project_dir(pid) / "voice.json").exists():
        storage.write_json(storage.project_dir(pid) / "voice.json", storage.read_json(shared))
    src = CLIPS_DIR / d["clip"]
    have_source = (storage.project_dir(pid) / "source.mp4").exists()
    job = jobs.Job("analyze", pid)
    jobs.run(job, lambda j: pipeline.analyze(j, src=None if have_source and "all" not in fresh else src, fresh=fresh,
                                             clip_start=d.get("start"), clip_end=d.get("end")),
             on_error=pipeline.on_error, background=False)
    print(f"== {pid}: {job.data['status']} {job.data.get('error', '')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*", default=list(DEMOS))
    ap.add_argument("--fresh", default="")
    a = ap.parse_args()
    fresh = set(filter(None, a.fresh.split(",")))
    for i, pid in enumerate(a.ids):
        seed(pid, fresh)
        time.sleep(0.01)
