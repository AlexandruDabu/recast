"""Discover HTTP routes (CONTRACT §6). The job runs in a detached worker process (`python -m
backend.app.discover.worker`) so uvicorn --reload restarts don't kill a running search."""
import os
import subprocess
import sys

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from .. import jobs, storage
from ..config import ROOT
from . import common as C
from .schemas import DiscoverQuery

router = APIRouter()
JOB_PID = "_discover"  # jobs live in projects/_discover/jobs/<jobId>.json (GET /api/jobs/{id} finds them)


def _path(did: str):
    try:
        return C.DISCOVER_DIR / f"{storage.safe_id(did)}.json"
    except KeyError:
        raise HTTPException(404, "discover result not found")


def _fresh(res: dict) -> dict:
    """If the worker died mid-run, report the result as errored instead of 'running' forever."""
    if res.get("status") == "running" and res.get("jobId"):
        j = jobs.get(res["jobId"])
        if j and j.get("status") == "error":
            res["status"] = "error"
            res["error"] = j.get("error") or "job failed"
    return res


@router.post("/api/discover")
async def create_discover(req: Request):
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "body must be JSON")
    try:
        q = DiscoverQuery.model_validate(body).model_dump()
    except ValidationError as e:
        first = e.errors()[0]
        raise HTTPException(422, f"invalid query: {'.'.join(str(x) for x in first['loc'])} {first['msg']}")
    did = storage.new_id("d")
    job = jobs.Job("discover", JOB_PID)
    job.data["discoverId"] = did
    res = {"id": did, "createdAt": storage.now_iso(), "query": q, "status": "running", "searchQueries": [],
           "funnel": {"searched": 0, "candidates": 0, "enriched": 0, "matched": 0}, "creators": [], "rejected": [],
           "jobId": job.id}
    storage.write_json(_path(did), res)
    job.data["task"] = "discover"
    job.data["params"] = {"discoverId": did}
    job.save()
    logf = open(job.path().with_suffix(".log"), "ab")
    proc = subprocess.Popen([sys.executable, "-m", "backend.app.discover.worker", job.id, did], cwd=str(ROOT),
                            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                            env={**os.environ, "PYTHONUNBUFFERED": "1"})
    logf.close()
    import threading
    threading.Thread(target=proc.wait, daemon=True).start()
    return {"discoverId": did, "job": jobs.public(job.data)}


@router.get("/api/discover")
def list_discover():
    out = []
    for p in C.DISCOVER_DIR.glob("d*.json"):
        r = storage.read_json(p)
        if not r or "query" not in r:
            continue
        r = _fresh(r)
        r["creators"] = r.get("creators", [])[:5]
        r["rejectedCount"] = len(r.get("rejected", []))
        r["rejected"] = []
        out.append(r)
    out.sort(key=lambda r: r.get("createdAt", ""), reverse=True)
    return out


@router.get("/api/discover/{did}")
def get_discover(did: str):
    r = storage.read_json(_path(did))
    if not r:
        raise HTTPException(404, "discover result not found")
    return _fresh(r)
