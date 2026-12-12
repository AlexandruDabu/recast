"""Tiny background job runner. Each Job is persisted to projects/<pid>/jobs/<jobId>.json
and rewritten on every progress update so the frontend can poll GET /api/jobs/{id}."""
import os
import subprocess
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import storage
from .config import PROJECTS_DIR, ROOT

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="job")
_lock = threading.Lock()
_index: dict[str, str] = {}  # jobId -> projectId


class JobFailed(Exception):
    """Raise inside a job for a clean, user-facing error message."""


class Job:
    def __init__(self, kind: str, project_id: str):
        self.data = {
            "id": storage.new_id("j"),
            "kind": kind,
            "projectId": project_id,
            "status": "queued",
            "progress": 0.0,
            "stage": "queued",
            "log": [],
            "createdAt": storage.now_iso(),
            "pid": os.getpid(),
        }
        with _lock:
            _index[self.id] = project_id
        self.save()

    @classmethod
    def load(cls, project_id: str, job_id: str) -> "Job":
        j = cls.__new__(cls)
        j.data = storage.read_json(storage.project_dir(project_id) / "jobs" / f"{job_id}.json")
        if not j.data:
            raise KeyError(job_id)
        return j

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def project_id(self) -> str:
        return self.data["projectId"]

    def path(self):
        return storage.project_dir(self.project_id) / "jobs" / f"{self.id}.json"

    def save(self):
        storage.write_json(self.path(), self.data)

    def progress(self, fraction: float | None = None, stage: str | None = None, line: str | None = None):
        if fraction is not None:
            self.data["progress"] = round(max(self.data["progress"], min(1.0, max(0.0, float(fraction)))), 3)
        if stage:
            self.data["stage"] = stage
        if line:
            self.data["log"].append(str(line)[:300])
            self.data["log"] = self.data["log"][-200:]
            print(f"[job {self.id} {self.data['stage']}] {line}", flush=True)
        self.save()

    def log(self, line: str):
        self.progress(line=line)

    def public(self) -> dict:
        return public(self.data)


def public(job: dict) -> dict:
    return {k: v for k, v in job.items() if k not in ("pid", "task", "params")}


def run(job: Job, fn: Callable[[Job], dict | None], on_error: Callable[[Job, str], None] | None = None,
        background: bool = True) -> Job:
    def _wrap():
        job.data["status"] = "running"
        job.data["startedAt"] = storage.now_iso()
        job.save()
        try:
            result = fn(job)
            if result is not None:
                job.data["result"] = result
            job.data["status"] = "done"
            job.data["progress"] = 1.0
            job.data["stage"] = "done"
        except Exception as e:  # noqa: BLE001
            msg = str(e) if isinstance(e, JobFailed) else f"{type(e).__name__}: {e}"
            job.data["status"] = "error"
            job.data["error"] = msg[:2000]
            job.data["log"].append(f"ERROR {msg[:280]}")
            if not isinstance(e, JobFailed):
                traceback.print_exc()
            if on_error:
                try:
                    on_error(job, msg)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
        job.data["finishedAt"] = storage.now_iso()
        job.save()

    if background:
        _pool.submit(_wrap)
    else:
        _wrap()
    return job


def spawn(job: Job, task: str, params: dict) -> Job:
    """Run a registered task (backend/worker.py) in a detached worker process, so the job survives
    uvicorn --reload restarts (other agents edit backend/ all the time)."""
    job.data["task"] = task
    job.data["params"] = params
    job.save()
    logf = open(job.path().with_suffix(".log"), "ab")
    proc = subprocess.Popen([sys.executable, "-m", "backend.worker", job.project_id, job.id], cwd=str(ROOT),
                            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    logf.close()  # the worker records its own pid in the job file (no write here: it would race the worker)
    threading.Thread(target=proc.wait, daemon=True).start()  # reap
    return job


def get(job_id: str) -> dict | None:
    pid = _index.get(job_id)
    path = storage.project_dir(pid) / "jobs" / f"{job_id}.json" if pid else None
    if not path or not path.exists():
        path = next(iter(PROJECTS_DIR.glob(f"*/jobs/{job_id}.json")), None)
    j = storage.read_json(path) if path else None
    if j and j.get("status") == "running" and j.get("task") and j.get("pid") != os.getpid() and not _alive(j.get("pid")):
        j2 = storage.read_json(path)  # re-read: the worker may have just finished
        if j2 and j2.get("status") == "running":
            j2.update(status="error", error="worker process died; see jobs/<id>.log")
            storage.write_json(path, j2)
            _settle_render(j2)
        j = j2 or j
    return j


def _settle_render(j: dict) -> None:
    """A render worker that died leaves its Render record 'running' and the project 'rendering': close both."""
    rid = (j.get("result") or {}).get("renderId")
    pid = j.get("projectId")
    if j.get("kind") != "render" or not pid:
        return
    if rid:
        rp = storage.project_dir(pid) / "renders" / rid / "render.json"
        r = storage.read_json(rp)
        if r and r.get("status") in ("queued", "running"):
            r.update(status="error", error=j.get("error"))
            storage.write_json(rp, r)
    p = storage.load_project(pid)
    if p and p.get("status") == "rendering":
        storage.update_project(pid, status="analyzed")


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def recover_orphans() -> int:
    """Jobs left queued/running by a dead process (e.g. uvicorn --reload) -> error."""
    n = 0
    for path in PROJECTS_DIR.glob("*/jobs/*.json"):
        j = storage.read_json(path)
        if not j or j.get("status") not in ("queued", "running"):
            continue
        if j.get("pid") == os.getpid() or _alive(j.get("pid")):
            continue
        j["status"] = "error"
        j["error"] = "interrupted (server restarted); re-run it"
        j.setdefault("log", []).append("ERROR interrupted (server restarted)")
        storage.write_json(path, j)
        p = storage.load_project(j["projectId"])
        if p and p.get("status") in ("analyzing", "rendering"):
            p["status"] = "analyzed" if p.get("moments") else "error"
            storage.save_project(p)
        n += 1
    return n
