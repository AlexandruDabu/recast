"""Bridge guard: the only door from the internet to this laptop's backend.

cloudflared (public https URL) -> this guard on 127.0.0.1:8787 -> backend on 127.0.0.1:8000.
Every request must carry the shared secret in `x-recast-bridge` (the hosted site adds it server-side;
browsers never see it). Only /api/* and /files/* pass. Bodies and video byte ranges stream through.

Started by docs/scripts/bridge.sh. Alone:
  .venv/bin/python -m uvicorn --app-dir docs/scripts bridge_guard:app --host 127.0.0.1 --port 8787
"""
import hmac
import os
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[2]
SECRET = (ROOT / ".deploy/BRIDGE_SECRET.txt").read_text().strip()
BACKEND = os.environ.get("RECAST_BACKEND", "http://127.0.0.1:8000")
HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
    "transfer-encoding", "upgrade", "host", "x-recast-bridge", "cookie", "authorization",
}
client = httpx.AsyncClient(base_url=BACKEND, timeout=httpx.Timeout(300, connect=5))


async def forward(request: Request):
    if not hmac.compare_digest(request.headers.get("x-recast-bridge", ""), SECRET):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    path = request.url.path
    if path == "/__bridge":
        return JSONResponse({"ok": True})
    if not path.startswith(("/api/", "/files/")):
        return JSONResponse({"error": "not found"}, status_code=404)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP and not k.lower().startswith("cf-")}
    upstream = client.build_request(request.method, path, params=request.query_params, headers=headers, content=request.stream())
    try:
        r = await client.send(upstream, stream=True)
    except httpx.HTTPError as e:
        return JSONResponse({"error": f"backend unreachable on the laptop: {type(e).__name__}"}, status_code=502)
    out = {k: v for k, v in r.headers.items() if k.lower() not in HOP}
    return StreamingResponse(r.aiter_raw(), status_code=r.status_code, headers=out, background=BackgroundTask(r.aclose))


app = Starlette(routes=[Route("/{path:path}", forward, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])])
