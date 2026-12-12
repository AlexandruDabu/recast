"""Recast backend (FastAPI). Run from repo root:
    .venv/bin/python -m uvicorn backend.app.main:app --port 8000 --reload
API + data shapes: docs/CONTRACT.md."""
import re
import shutil
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import health, jobs, storage
from .config import CORS_ORIGINS, PROJECTS_DIR
from .models import clean

app = FastAPI(title="Recast backend", version="1")
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(StarletteHTTPException)
async def http_err(_req, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_err(_req, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(x) for x in first.get("loc", []))
    return JSONResponse({"error": f"invalid request: {loc} {first.get('msg', '')}".strip()}, status_code=422)


@app.exception_handler(Exception)
async def any_err(_req, exc: Exception):
    return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)


@app.on_event("startup")
def _startup():
    n = jobs.recover_orphans()
    if n:
        print(f"[startup] marked {n} orphaned job(s) as interrupted", flush=True)


# ---------------- helpers ----------------

def _project_or_404(pid: str) -> dict:
    p = storage.load_project(pid)
    if not p:
        raise HTTPException(404, f"project '{pid}' not found")
    return p


def public_project(p: dict) -> dict:
    return {k: v for k, v in p.items() if not k.startswith("_")}


def _url_slug(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_\-]{6,})", url)
    if m:
        return f"yt-{m.group(1)}"
    host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0].split(".")[0]
    tail = [x for x in re.split(r"[/?#=&]", url) if x][-1]
    return _slug(f"{host}-{tail}")[:28]


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:32].strip("-")
    return s or "video"


async def _json(req: Request) -> dict:
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be a JSON object")
    return body


# ---------------- routes ----------------

@app.get("/api/health")
def get_health():
    return health.check()


@app.get("/api/projects")
def get_projects():
    return [public_project(p) for p in storage.list_projects()]


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    return public_project(_project_or_404(pid))


def _start_param(v) -> float | None:
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise HTTPException(400, "start must be a number of seconds")
    if f < 0:
        raise HTTPException(400, "start must be >= 0")
    return f


@app.post("/api/projects")
async def create_project(req: Request):
    """multipart file or JSON {url}; optional start (s): the clip kept is [start, start + MAX_SECONDS]."""
    from .analyzer.ingest import clip_range
    from .config import MAX_SECONDS
    from . import media
    ctype = req.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await req.form()
        f = form.get("file")
        if f is None or not hasattr(f, "filename"):
            raise HTTPException(400, "multipart field 'file' is required")
        start = _start_param(form.get("start"))
        name = Path(f.filename or "upload.mp4").name
        title = (form.get("title") or Path(name).stem).strip()
        pid = f"{_slug(title)}-{storage.new_id()[:6]}"
        p = storage.new_project(pid, title=title, source=f"upload: {name}", creator=str(form.get("creator") or ""))
        up = storage.project_dir(pid) / "upload" / name
        up.parent.mkdir(parents=True, exist_ok=True)
        with open(up, "wb") as out:
            shutil.copyfileobj(f.file, out, 1 << 20)
        try:
            dur = media.probe(up)["duration"]
        except Exception:  # noqa: BLE001
            dur = None
        if dur:
            s0, e0, capped = clip_range(dur, start)
            notice = (f"kept {s0:.2f}-{e0:.2f}s of {dur:.1f}s (clips are max {MAX_SECONDS:.0f}s"
                      + ("; send 'start' to pick another part)" if start is None else ")")) if capped else None
        else:
            notice = None
        job = jobs.spawn(jobs.Job("analyze", pid), "analyze", {"src": str(up), "start": start})
    else:
        body = await _json(req)
        url = (body.get("url") or "").strip()
        if not re.match(r"^https?://", url):
            raise HTTPException(400, "send multipart 'file' or JSON {url: 'https://...'}")
        start = _start_param(body.get("start"))
        pid = f"{_url_slug(url)}-{storage.new_id()[:6]}"
        p = storage.new_project(pid, title=body.get("title") or url, source=url, creator=body.get("creator") or "")
        job = jobs.spawn(jobs.Job("analyze", pid), "analyze", {"url": url, "start": start})
        notice = (f"clips are max {MAX_SECONDS:.0f}s: keeping " + (f"{start:.2f}-{start + MAX_SECONDS:.2f}s"
                  if start is not None else f"the first {MAX_SECONDS:.0f}s (send 'start' to pick another part)")
                  + " of the downloaded video")
    if notice:  # the worker's ingest stage logs the exact cut in the job log too
        storage.update_project(pid, notice=notice)
    p = storage.update_project(pid, status="analyzing")
    return {"project": public_project(p), "job": job.public(), "maxSeconds": MAX_SECONDS, "notice": notice}


@app.post("/api/projects/{pid}/analyze")
async def reanalyze(pid: str, req: Request):
    p = _project_or_404(pid)
    if not (storage.project_dir(pid) / "source.mp4").exists() and not p["source"].startswith("http"):
        raise HTTPException(409, "project has no source video")
    fresh = set(filter(None, (req.query_params.get("fresh") or "llm").split(",")))
    url = p["source"] if p["source"].startswith("http") else None
    job = jobs.spawn(jobs.Job("analyze", pid), "analyze", {"url": url, "fresh": sorted(fresh)})
    storage.update_project(pid, status="analyzing")
    return job.public()


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", job_id):
        raise HTTPException(404, "job not found")
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "job not found")
    return jobs.public(j)


@app.get("/api/projects/{pid}/jobs")
def list_jobs(pid: str):
    _project_or_404(pid)
    out = [storage.read_json(p) for p in (storage.project_dir(pid) / "jobs").glob("*.json")]
    out = [jobs.public(j) for j in out if j]
    out.sort(key=lambda j: j.get("createdAt", ""), reverse=True)
    return out


@app.post("/api/projects/{pid}/director")
async def director_chat(pid: str, req: Request):
    from . import director
    p = _project_or_404(pid)
    body = await _json(req)
    msg = (body.get("message") or "").strip()
    if not msg:
        raise HTTPException(400, "message is required")
    if p.get("status") not in ("analyzed", "rendering") or not p.get("moments"):
        raise HTTPException(409, f"project is not analyzed yet (status={p.get('status')})")
    return director.chat(p, msg, body.get("assetIds") or [], body.get("history"))


@app.get("/api/projects/{pid}/chat")
def get_chat(pid: str):
    _project_or_404(pid)
    return storage.load_list(pid, "chat.json")


@app.get("/api/projects/{pid}/plan")
def get_plan(pid: str):
    _project_or_404(pid)
    return storage.load_list(pid, "plan.json")


@app.post("/api/projects/{pid}/assets")
async def upload_asset(pid: str, req: Request):
    from . import assets
    _project_or_404(pid)
    form = await req.form()
    f = form.get("file")
    if f is None or not hasattr(f, "filename"):
        raise HTTPException(400, "multipart field 'file' is required")
    return assets.save_upload(pid, f, label=str(form.get("label") or ""), for_moment=form.get("forMomentId"))


@app.get("/api/projects/{pid}/assets")
def get_assets(pid: str):
    _project_or_404(pid)
    return [clean(a) for a in storage.load_assets(pid) if not a.get("takeOf")]  # alternate voice takes stay internal


@app.post("/api/projects/{pid}/voice/script")
async def voice_script(pid: str, req: Request):
    """New script for a window, voiced in the creator's clone -> Job (kind asset) -> result {assetId, audio, script,
    qa, planItem}. Body: {start, end, brief, rules?, name?, speechStart?, speechEnd?, script?: {slot: text}, takes?}."""
    from .jobs import Job
    p = _project_or_404(pid)
    body = await _json(req)
    try:
        t0, t1 = float(body["start"]), float(body["end"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "start and end (seconds) are required")
    if not (0 <= t0 < t1 <= p["duration"] + 0.05) or not (body.get("brief") or "").strip():
        raise HTTPException(400, "need 0 <= start < end <= duration and a brief")
    job = Job("asset", pid)
    job.data["mode"] = "voicescript"
    jobs.spawn(job, "voicescript", {"start": t0, "end": min(t1, p["duration"]), "brief": body["brief"],
                                    "rules": body.get("rules") or "", "name": body.get("name") or "promo",
                                    "speechEnd": body.get("speechEnd"), "script": body.get("script"),
                                    "takes": body.get("takes"), "speechStart": body.get("speechStart")})
    return job.public()


@app.post("/api/projects/{pid}/voice/take")
async def voice_take(pid: str, req: Request):
    """One TTS take of a whole window script (no per-sentence assembly), several seeds, ranked against his real
    delivery -> Job (kind asset). Body: {script: "<name of an existing <name>_script.json>", preset: "v3"|"v2live",
    name?, start?, end?, speechStart?, speechEnd?, seeds?, voice?: "<_voices key, e.g. selly_v2>"}."""
    from .jobs import Job
    from .voicetake import PRESETS
    _project_or_404(pid)
    body = await _json(req)
    script = (body.get("script") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", script) or not (storage.project_dir(pid) / f"{script}_script.json").exists():
        raise HTTPException(400, "script must name an existing <name>_script.json of this project")
    if (body.get("preset") or "v3") not in PRESETS:
        raise HTTPException(400, f"preset must be one of {sorted(PRESETS)}")
    job = Job("asset", pid)
    job.data["mode"] = "voicetake"
    jobs.spawn(job, "voicetake", {k: body.get(k) for k in ("script", "preset", "name", "start", "end", "speechStart",
                                                           "speechEnd", "seeds", "maxSeeds", "voice", "minOk")})
    return job.public()


@app.post("/api/projects/{pid}/assets/generate")
async def generate_asset(pid: str, req: Request):
    from . import assets
    p = _project_or_404(pid)
    body = await _json(req)
    if not body.get("planItemId"):
        raise HTTPException(400, "planItemId is required")
    return assets.start_generate(p, body["planItemId"], body.get("prompt"), body.get("plan"))


@app.post("/api/projects/{pid}/preview")
async def preview(pid: str, req: Request):
    from . import render
    p = _project_or_404(pid)
    body = await _json(req)
    return render.start(p, body.get("plan"), kind="preview")


@app.post("/api/projects/{pid}/render")
async def do_render(pid: str, req: Request):
    from . import render
    p = _project_or_404(pid)
    body = await _json(req)
    return render.start(p, body.get("plan"), kind="render")


@app.get("/api/projects/{pid}/renders")
def get_renders(pid: str):
    _project_or_404(pid)
    return storage.list_renders(pid)


# growth agent (Creator Scanner + Negotiator, CONTRACT §5): /api/scan*, /api/deals*
try:
    from .growth import router as growth_router
    app.include_router(growth_router)
except Exception as e:  # noqa: BLE001  (any error in another agent's package must not take the API down)
    print("growth router not loaded:", repr(e), flush=True)

# discover agent (creator search, CONTRACT §6)
try:
    from .discover import router as discover_router
    app.include_router(discover_router)
except Exception as e:  # noqa: BLE001
    print("discover router not loaded:", repr(e), flush=True)

# Create (CONTRACT §8): generated short videos for an artist's song
try:
    from .create import router as create_router
    app.include_router(create_router)
except Exception as e:  # noqa: BLE001
    print("create router not loaded:", repr(e), flush=True)

app.mount("/files", StaticFiles(directory=str(PROJECTS_DIR), follow_symlink=False), name="files")
