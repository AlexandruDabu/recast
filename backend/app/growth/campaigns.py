"""Negotiator campaigns (CONTRACT §7): one influencer budget spent across N creators.
Storage: projects/_campaigns/<id>.json. Deals stay in projects/_deals/ with `campaignId` set.
`spend` is always recomputed from the deals (never trusted from disk). PATCH logs every change and re-caps the
walk-away of every open deal (they pick it up on their next turn)."""
import threading
from pathlib import Path

from .. import storage
from ..config import PROJECTS_DIR
from . import budget
from . import deals as deals_mod

CAMPAIGNS = PROJECTS_DIR / "_campaigns"
APPROACHES = ("discovery", "direct")
CURRENCIES = ("EUR", "USD", "RON")
STATUSES = ("draft", "running", "paused", "done")
_lock = threading.RLock()


class CampaignError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def path(cid: str) -> Path:
    return CAMPAIGNS / f"{storage.safe_id(cid)}.json"


def load(cid: str) -> dict | None:
    try:
        return storage.read_json(path(cid))
    except KeyError:
        return None


def get(cid: str) -> dict:
    c = load(cid)
    if not c:
        raise CampaignError(404, f"campaign '{cid}' not found")
    return c


def save(c: dict) -> dict:
    c["updatedAt"] = storage.now_iso()
    storage.write_json(path(c["id"]), c)
    return c


def deals_of(c: dict) -> list[dict]:
    out = [deals_mod.load(i) for i in c.get("dealIds") or []]
    return [d for d in out if d]


def with_spend(c: dict, deals: list[dict] | None = None) -> dict:
    deals = deals if deals is not None else deals_of(c)
    c["spend"] = budget.spend(c, deals)
    c["cost"] = {"usd": round(sum(deals_mod.cost_usd(d) for d in deals), 4)}  # additive: Claude spend
    return c


def list_campaigns() -> list[dict]:
    out = [storage.read_json(p) for p in CAMPAIGNS.glob("*.json")] if CAMPAIGNS.exists() else []
    out = [with_spend(c) for c in out if c]
    out.sort(key=lambda c: c.get("createdAt", ""), reverse=True)
    return out


# ---------------- validation ----------------

def _num(body: dict, key: str, kind=float, required: bool = True, lo: float | None = None):
    if body.get(key) is None:
        if required:
            raise CampaignError(400, f"{key} is required")
        return None
    try:
        v = kind(body[key])
    except (TypeError, ValueError):
        raise CampaignError(400, f"{key} must be a number")
    if lo is not None and v < lo:
        raise CampaignError(400, f"{key} must be >= {lo:g}")
    return v


def _fee_range(raw) -> list[float]:
    try:
        lo, hi = float(raw[0]), float(raw[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise CampaignError(400, "feeRange must be [min, max]")
    if lo <= 0 or hi < lo:
        raise CampaignError(400, "feeRange must satisfy 0 < min <= max")
    return [lo, hi]


def _settings(body: dict, partial: bool) -> dict:
    out: dict = {}
    req = not partial

    def text(key, default=None):
        if key in body:
            v = str(body[key] or "").strip()
            if not v and default is None:
                raise CampaignError(400, f"{key} must not be empty")
            out[key] = v or default
        elif req:
            if default is None:
                raise CampaignError(400, f"{key} is required")
            out[key] = default

    text("brand")
    text("name", (body.get("brand") or "").strip() + " campaign" if body.get("brand") else None)
    text("product")
    text("audience")
    text("usage", "organic posts + 30 days paid usage")
    text("senderName", "Ana")
    if "language" in body:
        out["language"] = (str(body.get("language") or "").strip() or None)
    if "approach" in body or req:
        a = body.get("approach") or "discovery"
        if a not in APPROACHES:
            raise CampaignError(400, f"approach must be one of {APPROACHES}")
        out["approach"] = a
    if "currency" in body or req:
        cur = str(body.get("currency") or "EUR").upper()
        if cur not in CURRENCIES:
            raise CampaignError(400, f"currency must be one of {CURRENCIES}")
        out["currency"] = cur
    if "status" in body or req:
        s = body.get("status") or "draft"
        if s not in STATUSES:
            raise CampaignError(400, f"status must be one of {STATUSES}")
        out["status"] = s
    for key, kind, lo in (("budget", float, 1), ("creatorsTarget", int, 1), ("videosPerCreator", int, 1)):
        if key in body or req:
            out[key] = _num(body, key, kind, True, lo)
    if "feeRange" in body or req:
        if body.get("feeRange") is None:
            raise CampaignError(400, "feeRange is required")
        out["feeRange"] = _fee_range(body["feeRange"])
    if "maxRoyaltyPct" in body or req:
        v = _num(body, "maxRoyaltyPct", float, False, 0) or 0.0
        if v > 100:
            raise CampaignError(400, "maxRoyaltyPct must be within 0..100")
        out["maxRoyaltyPct"] = v
    if "allowRecast" in body or req:
        out["allowRecast"] = bool(body.get("allowRecast", False))
    if "typicalViews" in body:  # additive: override the "typical creator" views used for the target CPM
        out["typicalViews"] = _num(body, "typicalViews", float, False, 1)
    return out


def _check(c: dict):
    lo, hi = c["feeRange"]
    if lo > c["budget"]:
        raise CampaignError(400, "feeRange[0] is above the whole budget")
    if lo * c["creatorsTarget"] > c["budget"]:
        raise CampaignError(400, f"budget can't sign {c['creatorsTarget']} creators even at the fee floor "
                                 f"({budget.money(lo, c['currency'])} each)")


# ---------------- CRUD ----------------

def create(body: dict) -> dict:
    s = _settings(body, partial=False)
    now = storage.now_iso()
    c = {"id": storage.new_id("c"), **s, "createdAt": now, "updatedAt": now, "dealIds": [], "spend": {}, "log": [
        {"at": now, "change": f"created: {budget.money(s['budget'], s['currency'])} for {s['creatorsTarget']} creators x "
                              f"{s['videosPerCreator']} videos, fee range {budget.money(s['feeRange'][0], s['currency'])}"
                              f"–{budget.money(s['feeRange'][1], s['currency'])}, {s['approach']}"}]}
    _check(c)
    with _lock:
        save(c)
    return with_spend(c, [])


def _fmt(v) -> str:
    if isinstance(v, list):
        return "–".join(_fmt(x) for x in v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def patch(cid: str, body: dict) -> dict:
    with _lock:
        c = get(cid)
        s = _settings(body, partial=True)
        changes = [(k, c.get(k), v) for k, v in s.items() if c.get(k) != v]
        if not changes:
            return with_spend(c)
        old = dict(c)
        c.update(s)
        _check(c)
        now = storage.now_iso()
        for k, a, b in changes:
            c.setdefault("log", []).append({"at": now, "change": f"{k} {_fmt(a)} → {_fmt(b)}"})
        save(c)
    money_keys = {"budget", "feeRange", "creatorsTarget", "videosPerCreator", "typicalViews"}
    if money_keys & {k for k, _, _ in changes}:
        from . import negotiator
        summary = ", ".join(f"{k} {_fmt(a)} → {_fmt(b)}" for k, a, b in changes if k in money_keys)
        negotiator.recap(c, old, summary)
    return with_spend(get(cid))


def attach_deal(cid: str, deal_id: str) -> dict:
    with _lock:
        c = get(cid)
        if deal_id not in c["dealIds"]:
            c["dealIds"].append(deal_id)
        if c["status"] == "draft":
            c["status"] = "running"
            c.setdefault("log", []).append({"at": storage.now_iso(), "change": "status draft → running"})
        return save(c)


def public(c: dict) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_")}
