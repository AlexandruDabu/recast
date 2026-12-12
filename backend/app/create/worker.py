"""Detached Create worker: `python -m backend.app.create.worker <jobId>` (spawned by store.spawn)."""
import os
import sys
from pathlib import Path

from backend.app import jobs


def main():
    job = jobs.Job.load("_create", sys.argv[1])
    job.data["pid"] = os.getpid()
    job.save()
    task, prm = job.data["task"], job.data.get("params") or {}
    if task == "analyze":
        from backend.app.create import analyze
        jobs.run(job, lambda j: analyze.run(j, prm["songId"], Path(prm["src"]) if prm.get("src") else None, prm.get("url")),
                 on_error=analyze.on_error, background=False)
    elif task == "render":
        from backend.app.create import render
        jobs.run(job, lambda j: render.run(j, prm["songId"], prm["renderId"]), on_error=render.on_error,
                 background=False)
    else:
        job.data.update(status="error", error=f"unknown task {task}")
        job.save()


if __name__ == "__main__":
    main()
