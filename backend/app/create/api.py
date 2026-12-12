"""Create router (CONTRACT §8): /api/create/songs*."""
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from .. import jobs, storage
from . import store

router = APIRouter(prefix="/api/create")


def _song_or_404(sid: str) -> dict:
    try:
        s = store.load(sid)
    except KeyError:
        s = None
    if not s:
        raise HTTPException(404, "song not found")
    return s


async def _json(req: Request) -> dict:
    try:
        b = await req.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "body must be JSON")
    if not isinstance(b, dict):
        raise HTTPException(400, "body must be a JSON object")
    return b


def new_song(sid: str, title: str, artist: str, brief: str = "", source: str = "") -> dict:
    s = {"id": sid, "title": title, "artist": artist, "createdAt": storage.now_iso(), "audio": store.url(sid, "song.mp3"),
         "duration": 0.0, "status": "analyzing", "brief": brief or "", "source": source, "concepts": []}
    store.sdir(sid).mkdir(parents=True, exist_ok=True)
    return store.save(s)


@router.get("/songs")
def list_songs():
    return store.list_songs()


@router.post("/songs")
async def create_song(req: Request):
    ctype = req.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await req.form()
        f = form.get("file")
        if f is None or not hasattr(f, "filename"):
            raise HTTPException(400, "multipart field 'file' is required")
        name = Path(f.filename or "song.mp3").name
        if Path(name).suffix.lower() not in (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".mp4", ".mov", ".webm"):
            raise HTTPException(400, "send an mp3, wav or m4a")
        title = str(form.get("title") or Path(name).stem).strip()
        artist = str(form.get("artist") or "").strip()
        sid = f"{store.slug(artist + ' ' + title)}-{storage.new_id()[:4]}"
        s = new_song(sid, title, artist, str(form.get("brief") or ""), f"upload: {name}")
        up = store.sdir(sid) / "upload" / name
        up.parent.mkdir(parents=True, exist_ok=True)
        with open(up, "wb") as out:
            shutil.copyfileobj(f.file, out, 1 << 20)
        params = {"songId": sid, "src": str(up)}
    else:
        b = await _json(req)
        url = (b.get("url") or "").strip()
        if not re.match(r"^https?://", url):
            raise HTTPException(400, "send multipart 'file' or JSON {url, title, artist, brief?}")
        title, artist = (b.get("title") or url).strip(), (b.get("artist") or "").strip()
        sid = f"{store.slug(artist + ' ' + (b.get('title') or 'song'))}-{storage.new_id()[:4]}"
        s = new_song(sid, title, artist, b.get("brief") or "", url)
        params = {"songId": sid, "url": url}
    job = jobs.Job("analyze", store.JOB_PID)
    job.data["songId"] = sid
    store.spawn(job, "analyze", params)
    s = store.update(sid, jobId=job.id)
    return {"song": store.public(s), "job": jobs.public(job.data)}


@router.get("/songs/{sid}")
def get_song(sid: str):
    return store.public(_song_or_404(sid))


@router.post("/songs/{sid}/concepts")
async def make_concepts(sid: str, req: Request):
    from . import concepts
    s = _song_or_404(sid)
    if s.get("status") != "ready":
        raise HTTPException(409, "song is not analysed yet")
    b = await _json(req)
    try:
        n = max(1, min(8, int(b.get("n") or 5)))
    except (TypeError, ValueError):
        raise HTTPException(400, "n must be a number")
    fm = b.get("formats") or None
    if fm and (not isinstance(fm, list) or any(x not in concepts.FORMATS for x in fm)):
        raise HTTPException(400, f"formats must be a list of {list(concepts.FORMATS)}")
    out = concepts.make(s, n, fm, b.get("brief"), b.get("scanIds") or [], b.get("discoverId"))
    return {"concepts": out}


@router.post("/songs/{sid}/render")
async def render_concept(sid: str, req: Request):
    from . import render
    s = _song_or_404(sid)
    b = await _json(req)
    cid = b.get("conceptId")
    c = next((x for x in s.get("concepts") or [] if x["id"] == cid), None)
    if not c:
        raise HTTPException(404, "concept not found")
    if c["format"] not in render.RENDERERS:
        raise HTTPException(400, f"format {c['format']} is not renderable yet (have {sorted(render.RENDERERS)})")
    if c.get("estCost", 0) > render.spend.MAX_PER_VIDEO:
        raise HTTPException(400, f"estimated ${c['estCost']:.2f} is above the ${render.spend.MAX_PER_VIDEO:.2f} cap")
    job = jobs.Job("render", store.JOB_PID)
    job.data["songId"] = sid
    rid = storage.new_id("v")
    r = store.save_render(sid, {"id": rid, "conceptId": cid, "status": "queued", "jobId": job.id,
                                "createdAt": storage.now_iso()})
    store.spawn(job, "render", {"songId": sid, "renderId": rid})
    return {"render": r, "job": jobs.public(job.data)}
