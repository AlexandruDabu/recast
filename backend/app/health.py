"""GET /api/health: keys present + cheap reachability calls. Never returns key material."""
import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from .config import ANTHROPIC_API_KEY, COBALT_API_URL, ELEVENLABS_API_KEY, FAL_KEY

_cache: dict = {"at": 0.0, "data": None}


def _anthropic() -> dict:
    if not ANTHROPIC_API_KEY:
        return {"ok": False, "error": "ANTHROPIC_API_KEY missing"}
    r = httpx.get("https://api.anthropic.com/v1/models?limit=1",
                  headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"}, timeout=8)
    return {"ok": r.status_code == 200, "status": r.status_code}


def _elevenlabs() -> dict:
    if not ELEVENLABS_API_KEY:
        return {"ok": False, "error": "ELEVENLABS_API_KEY missing"}
    r = httpx.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": ELEVENLABS_API_KEY}, timeout=8)
    if r.status_code != 200:
        return {"ok": False, "status": r.status_code}
    d = r.json()
    return {"ok": True, "tier": d.get("tier"), "voiceClone": bool(d.get("can_use_instant_voice_cloning")),
            "characters": f"{d.get('character_count')}/{d.get('character_limit')}"}


FAL_LOCKED_RE = re.compile(r"exhausted balance|user is locked", re.I)
FAL_BALANCE_MSG = "fal balance exhausted: top up at fal.ai/dashboard/billing, then run it again"


def fal_locked() -> str | None:
    """Zero-cost probe: a sync call with an empty body is rejected with 403 when the account is locked
    (exhausted balance) and with 422 (validation, nothing runs) when it is fine. -> lock reason or None."""
    r = httpx.post("https://fal.run/fal-ai/sync-lipsync/v3", headers={"Authorization": f"Key {FAL_KEY}"},
                   json={}, timeout=8)
    if r.status_code == 403 and FAL_LOCKED_RE.search(r.text):
        try:
            return r.json().get("detail") or r.text[:200]
        except ValueError:
            return r.text[:200]
    return None


def _fal() -> dict:
    if not FAL_KEY:
        return {"ok": False, "error": "FAL_KEY missing"}
    locked = fal_locked()
    if locked:
        return {"ok": False, "error": FAL_BALANCE_MSG, "detail": locked}
    r = httpx.get("https://api.fal.ai/v1/models/pricing?endpoint_id=fal-ai/flux/dev",
                  headers={"Authorization": f"Key {FAL_KEY}"}, timeout=8)
    return {"ok": r.status_code == 200, "status": r.status_code}


def _cobalt() -> dict:
    r = httpx.get(COBALT_API_URL + "/", timeout=4)
    v = (r.json().get("cobalt") or {}).get("version") if r.status_code == 200 else None
    return {"ok": r.status_code == 200, "version": v}


def check(max_age: float = 20.0) -> dict:
    if _cache["data"] and time.time() - _cache["at"] < max_age:
        return _cache["data"]
    fns = {"fal": _fal, "anthropic": _anthropic, "elevenlabs": _elevenlabs, "cobalt": _cobalt}

    def safe(fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": type(e).__name__}

    with ThreadPoolExecutor(4) as ex:
        res = dict(zip(fns, ex.map(safe, fns.values())))
    try:  # presence only: importing the engine (torch etc.) in the API process is not needed
        import importlib.util
        eng = {"ok": importlib.util.find_spec("engine.api") is not None}
    except Exception as e:  # noqa: BLE001
        eng = {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
    from .config import MAX_SECONDS
    data = {
        "maxSeconds": MAX_SECONDS,  # every clip (upload / URL import / demo) is cut to at most this length
        # core services required for analyze + director; cobalt is optional (yt-dlp fallback)
        "ok": all(res[k]["ok"] for k in ("anthropic", "elevenlabs", "fal")),
        "services": {k: v["ok"] for k, v in res.items()},
        "details": {**res, "engine": eng},
    }
    _cache.update(at=time.time(), data=data)
    return data
