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
}


def seed(pid: str, fresh: set[str]):
    d = DEMOS[pid]
    p = storage.load_project(pid)
    if not p:
        p = storage.new_project(pid, d["title"], d["source"], d["creator"])
    else:
        p.update(title=d["title"], source=d["source"], creator=d["creator"])
        storage.save_project(p)
    src = CLIPS_DIR / d["clip"]
    have_source = (storage.project_dir(pid) / "source.mp4").exists()
    job = jobs.Job("analyze", pid)
    jobs.run(job, lambda j: pipeline.analyze(j, src=None if have_source and "all" not in fresh else src, fresh=fresh),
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
