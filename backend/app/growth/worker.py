"""Detached worker for growth jobs (same pattern as backend/worker.py, which only knows the core tasks):
    python -m backend.app.growth.worker <projectId> <jobId>
Scans and recasts run here so they survive the uvicorn --reload restarts of :8000."""
import os
import subprocess
import sys
import threading

from backend.app import jobs
from backend.app.config import ROOT


def spawn(job: jobs.Job, task: str, params: dict) -> jobs.Job:
    job.data["task"] = task
    job.data["params"] = params
    job.save()
    logf = open(job.path().with_suffix(".log"), "ab")
    proc = subprocess.Popen([sys.executable, "-m", "backend.app.growth.worker", job.project_id, job.id], cwd=str(ROOT),
                            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    logf.close()
    threading.Thread(target=proc.wait, daemon=True).start()  # reap
    return job


def main():
    pid, jid = sys.argv[1], sys.argv[2]
    job = jobs.Job.load(pid, jid)
    job.data["pid"] = os.getpid()
    task, params = job.data.get("task"), job.data.get("params") or {}
    if task == "scan":
        from backend.app.growth import scan
        fn = lambda j: scan.run(j, params["scanId"], params["urls"], params["brief"], params["maxVideos"])  # noqa: E731
        on_error = scan.on_error(params["scanId"])
    elif task == "recast":
        from backend.app.analyzer import pipeline
        from backend.app.growth import recast
        fn = lambda j: recast.run(j, params)  # noqa: E731
        on_error = pipeline.on_error
    else:
        raise SystemExit(f"unknown growth task {task!r}")
    jobs.run(job, fn, on_error=on_error, background=False)


if __name__ == "__main__":
    main()
