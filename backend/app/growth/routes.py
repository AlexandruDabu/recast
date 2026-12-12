"""HTTP routes for the growth features (CONTRACT §5 scanner + deals, §7 campaigns). Errors -> {error} via main.py.
Deals with a `campaignId` are run by negotiator.py (campaign flow); older deals keep the §5 flow in deals.py."""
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
def get_deals(campaignId: str | None = None):
    from . import deals
    return [deals.public(d) for d in deals.list_deals() if not campaignId or d.get("campaignId") == campaignId]


@router.get("/api/deals/{deal_id}")
def get_deal(deal_id: str):
    from . import deals
    d = deals.load(deal_id)
    if not d:
        raise HTTPException(404, f"deal '{deal_id}' not found")
    return deals.public(d)


def _is_campaign_deal(deal_id: str) -> bool:
    from . import deals
    d = deals.load(deal_id)
    return bool(d and d.get("campaignId"))


@router.post("/api/deals/{deal_id}/reply")
async def post_deal_reply(deal_id: str, req: Request):
    from . import deals, negotiator
    body = await _json(req)
    fn = negotiator.reply if _is_campaign_deal(deal_id) else deals.reply
    return await run_in_threadpool(_deal_call, fn, deal_id, body.get("text") or "")


@router.post("/api/deals/{deal_id}/simulate")
async def post_deal_simulate(deal_id: str, req: Request):
    from . import deals
    try:
        body = await req.json()
    except Exception:  # noqa: BLE001
        body = {}
    persona = body.get("persona") if isinstance(body, dict) else None
    from . import negotiator
    fn = negotiator.simulate if _is_campaign_deal(deal_id) else deals.simulate
    return await run_in_threadpool(_deal_call, fn, deal_id, persona)


@router.post("/api/deals/{deal_id}/demographics")
async def post_deal_demographics(deal_id: str, req: Request):
    from . import negotiator
    body = await _json(req)
    if not _is_campaign_deal(deal_id):
        raise HTTPException(409, "demographics only apply to campaign deals")
    return await run_in_threadpool(_deal_call, negotiator.demographics, deal_id, body)


# ---------------- campaigns (CONTRACT §7) ----------------

def _campaign_call(fn, *args):
    from . import campaigns
    try:
        return campaigns.public(fn(*args))
    except campaigns.CampaignError as e:
        raise HTTPException(e.status, str(e))


@router.post("/api/campaigns")
async def post_campaign(req: Request):
    from . import campaigns
    body = await _json(req)
    return await run_in_threadpool(_campaign_call, campaigns.create, body)


@router.get("/api/campaigns")
def get_campaigns():
    from . import campaigns
    return [campaigns.public(c) for c in campaigns.list_campaigns()]


@router.get("/api/campaigns/{cid}")
def get_campaign(cid: str):
    from . import campaigns, deals
    c = campaigns.load(cid)
    if not c:
        raise HTTPException(404, f"campaign '{cid}' not found")
    ds = campaigns.deals_of(c)
    return {"campaign": campaigns.public(campaigns.with_spend(c, ds)), "deals": [deals.public(d) for d in ds]}


@router.patch("/api/campaigns/{cid}")
async def patch_campaign(cid: str, req: Request):
    from . import campaigns
    body = await _json(req)
    return await run_in_threadpool(_campaign_call, campaigns.patch, cid, body)


@router.post("/api/campaigns/{cid}/deals")
async def post_campaign_deal(cid: str, req: Request):
    from . import campaigns, negotiator
    body = await _json(req)
    try:
        return await run_in_threadpool(_deal_call, negotiator.create_deal, cid, body)
    except campaigns.CampaignError as e:
        raise HTTPException(e.status, str(e))
