"""HTTP routes for the growth features (CONTRACT §5). Errors -> {error} via main.py's handlers."""
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import scan
from .sources import SourceError

router = APIRouter()


async def _json(req: Request) -> dict:
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "body must be JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "body must be a JSON object")
    return body


# ---------------- scanner ----------------

@router.post("/api/scan")
async def post_scan(req: Request):
    body = await _json(req)
    urls = body.get("urls") or ([body["url"]] if body.get("url") else [])
    if isinstance(urls, str):
        urls = [urls]
    if not isinstance(urls, list) or not [u for u in urls if isinstance(u, str) and u.strip()]:
        raise HTTPException(400, "urls: at least one profile/channel or video URL is required")
    brief = (body.get("brief") or "").strip()
    if not brief:
        raise HTTPException(400, "brief is required")
    try:
        max_videos = int(body.get("maxVideos") or 6)
    except (TypeError, ValueError):
        raise HTTPException(400, "maxVideos must be a number")
    try:
        return await run_in_threadpool(scan.start, [u for u in urls if isinstance(u, str)], brief, max_videos)
    except SourceError as e:
        raise HTTPException(400, str(e))


@router.get("/api/scan")
def get_scans():
    return scan.list_reports()


@router.get("/api/scan/{scan_id}")
def get_scan(scan_id: str):
    r = scan.load_report(scan_id)
    if not r:
        raise HTTPException(404, f"scan '{scan_id}' not found")
    if r.get("status") == "running":
        from .. import jobs
        j = jobs.get(r.get("jobId") or "") or {}
        if j.get("status") == "error":  # worker died or failed before writing the report
            scan.on_error(scan_id)(None, j.get("error") or "scan job failed")
            raise HTTPException(409, f"scan failed: {j.get('error') or 'scan job failed'}")
        raise HTTPException(409, f"scan is still running (poll /api/jobs/{r.get('jobId')})")
    if r.get("status") == "error":
        raise HTTPException(409, f"scan failed: {r.get('error') or 'unknown error'}")
    return r


@router.post("/api/scan/{scan_id}/recast")
async def post_recast(scan_id: str, req: Request):
    from . import recast
    body = await _json(req)
    vid = (body.get("videoId") or "").strip()
    if not vid:
        raise HTTPException(400, "videoId is required")
    try:
        return await run_in_threadpool(recast.start, scan_id, vid, body.get("creator"), body.get("title"),
                                       body.get("start"), body.get("end"))
    except recast.RecastError as e:
        raise HTTPException(e.status, str(e))


# ---------------- negotiator ----------------

def _deal_call(fn, *args):
    from . import deals
    try:
        return deals.public(fn(*args))
    except deals.DealError as e:
        raise HTTPException(e.status, str(e))


@router.post("/api/deals")
async def post_deal(req: Request):
    from . import deals
    body = await _json(req)
    return await run_in_threadpool(_deal_call, deals.create, body)


@router.get("/api/deals")
def get_deals():
    from . import deals
    return [deals.public(d) for d in deals.list_deals()]


@router.get("/api/deals/{deal_id}")
def get_deal(deal_id: str):
    from . import deals
    d = deals.load(deal_id)
    if not d:
        raise HTTPException(404, f"deal '{deal_id}' not found")
    return deals.public(d)


@router.post("/api/deals/{deal_id}/reply")
async def post_deal_reply(deal_id: str, req: Request):
    from . import deals
    body = await _json(req)
    return await run_in_threadpool(_deal_call, deals.reply, deal_id, body.get("text") or "")


@router.post("/api/deals/{deal_id}/simulate")
async def post_deal_simulate(deal_id: str, req: Request):
    from . import deals
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        body = {}
    persona = body.get("persona") if isinstance(body, dict) else None
    return await run_in_threadpool(_deal_call, deals.simulate, deal_id, persona)
