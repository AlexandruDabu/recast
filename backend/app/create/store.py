"""Songs for Create (CONTRACT §8): projects/_create/<songId>/song.json (+ song.mp3, lyrics/analysis files,
renders/<renderId>/render.json). Jobs live in projects/_create/jobs/ (GET /api/jobs/{id} finds them)."""
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from .. import jobs, storage
from ..config import PROJECTS_DIR, ROOT

ROOT_DIR = PROJECTS_DIR / "_create"
JOB_PID = "_create"
_lock = threading.Lock()


def safe(sid: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,79}", sid or ""):
        raise KeyError(sid)
    return sid


def sdir(sid: str) -> Path:
    return ROOT_DIR / safe(sid)


def url(sid: str, rel: str) -> str:
    return f"/files/_create/{safe(sid)}/{rel}"


def slug(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40] or "song"


def load(sid: str) -> dict | None:
    try:
        return storage.read_json(sdir(sid) / "song.json")
    except KeyError:
        return None


def save(song: dict) -> dict:
    with _lock:
        storage.write_json(sdir(song["id"]) / "song.json", song)
    return song


def update(sid: str, **kw) -> dict:
    with _lock:
        s = storage.read_json(sdir(sid) / "song.json") or {}
        s.update(kw)
        storage.write_json(sdir(sid) / "song.json", s)
    return s


def renders(sid: str) -> list[dict]:
    out = [storage.read_json(f) for f in sorted((sdir(sid) / "renders").glob("*/render.json"))]
    return sorted([r for r in out if r], key=lambda r: r.get("createdAt", ""))


def save_render(sid: str, r: dict) -> dict:
    storage.write_json(sdir(sid) / "renders" / r["id"] / "render.json", r)
    return r


def public(song: dict) -> dict:
    s = {k: v for k, v in song.items() if not k.startswith("_")}
    cids = {c["id"] for c in song.get("concepts") or []}
    # a concept removed from song.json takes its renders off /create too (the files stay on disk)
    s["renders"] = [r for r in renders(song["id"]) if r.get("conceptId") in cids]
    return s


def list_songs() -> list[dict]:
    if not ROOT_DIR.exists():
        return []
    out = []
    for d in ROOT_DIR.iterdir():
        s = storage.read_json(d / "song.json") if d.is_dir() else None
        if s and s.get("id"):
            out.append(public(s))
    return sorted(out, key=lambda s: s.get("createdAt", ""), reverse=True)


def spawn(job: jobs.Job, task: str, params: dict) -> jobs.Job:
    """Detached worker (survives uvicorn --reload): python -m backend.app.create.worker <jobId>."""
    job.data["task"] = task
    job.data["params"] = params
    job.save()
    logf = open(job.path().with_suffix(".log"), "ab")
    proc = subprocess.Popen([sys.executable, "-m", "backend.app.create.worker", job.id], cwd=str(ROOT),
                            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                            env={**os.environ, "PYTHONUNBUFFERED": "1"})
    logf.close()
    threading.Thread(target=proc.wait, daemon=True).start()
    return job
