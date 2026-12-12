"""Detached Discover worker: `python -m backend.app.discover.worker <jobId> <discoverId>` (spawned by api.py)."""
import os
import sys

from backend.app import jobs


def main():
    jid, did = sys.argv[1], sys.argv[2]
    job = jobs.Job.load("_discover", jid)
    job.data["pid"] = os.getpid()
    job.save()
    from backend.app.discover import pipeline
    jobs.run(job, lambda j: pipeline.run(j, did), background=False)


if __name__ == "__main__":
    main()
