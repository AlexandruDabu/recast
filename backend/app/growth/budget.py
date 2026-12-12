"""Budget brain for negotiator campaigns (CONTRACT §7). Pure, deterministic code: no LLM in here.

The LLM writes the words and judges audience match; every number a creator ever sees comes from these functions.

Model of value
  typicalViews = campaign.typicalViews, else median public avgViews of the campaign's creators, else 50k
  targetCpm    = budget / (creatorsTarget x videosPerCreator x typicalViews x TYPICAL_MATCH / 1000)
                 i.e. what we can pay per 1,000 ON-TARGET views if every creator were typical
  expected     = rawViews x audienceMatch x confidence        (on-target views per video)
  fairFee      = expected x videos x targetCpm / 1000
  walkAway     = min(feeRange[1], budget room, fairFee x VALUE_HEADROOM), never below the opening
  room         = budget - agreed - offers on the table in other open deals - reserve
  reserve      = feeRange[0] x creators still to sign after this one (not yet in any deal)
  opening      = max(feeRange[0], min(fairFee, walkAway) x OPENING_SHARE), rounded
  ladder       = opening + {60%, 90%, 100%} of (walkAway - opening): concessions shrink 60 / 30 / 10
"""
import math
import statistics

TYPICAL_MATCH = 0.70        # the audience match a "typical" creator in the plan has
ESTIMATE_CONFIDENCE = 0.85  # haircut when demographics are our estimate, not the creator's own insights
VALUE_HEADROOM = 1.25       # walk-away may go up to 125% of fair value (never above feeRange[1] or the room)
OPENING_SHARE = 0.80        # opening offer = 80% of fair value
LADDER = (0.60, 0.90, 1.00)  # cumulative share of (walkAway - opening) offered at raise 1, 2, 3
DEFAULT_TYPICAL_VIEWS = 50_000
SYMBOL = {"EUR": "€", "USD": "$", "GBP": "£"}


# ---------------- formatting ----------------

def money(x: float, cur: str) -> str:
    """English UI format: €2,400 / $2,400 / 12,000 RON."""
    n = f"{x:,.2f}" if abs(x) < 100 and round(x, 2) != round(x) else f"{int(round(x)):,}"
    return f"{SYMBOL[cur]}{n}" if cur in SYMBOL else f"{n} {cur}"


def money_local(x: float, cur: str, language: str) -> str:
    """How the amount should appear in a message written in `language`."""
    n = int(round(x))
    if language == "Romanian":
        s = f"{n:,}".replace(",", ".")
        return {"EUR": f"{s} €", "RON": f"{s} lei", "USD": f"{s} $"}.get(cur, f"{s} {cur}")
    return money(n, cur)


def kviews(x: float | None) -> str:
    if not x:
        return "?"
    return f"{x / 1e6:.1f}M" if x >= 1e6 else f"{x / 1e3:.0f}k"


def step(cur: str, x: float) -> int:
    if cur == "RON":
        return 100 if x < 20_000 else 500
    return 50 if x < 5_000 else 100


def nice(x: float, cur: str) -> float:
    s = step(cur, x)
    return float(round(x / s) * s)


def nice_down(x: float, cur: str) -> float:
    s = step(cur, x)
    return float(math.floor(x / s + 1e-9) * s)


# ---------------- campaign-level numbers ----------------

def is_open(d: dict) -> bool:
    return d.get("status") == "open"


def offer_on_table(d: dict) -> float | None:
    t = d.get("terms") or {}
    return float(t["fee"]) if t.get("fee") else None


def typical_views(c: dict, deals: list[dict]) -> float:
    if c.get("typicalViews"):
        return float(c["typicalViews"])
    vs = [float(d["profile"]["avgViews"]) for d in deals if (d.get("profile") or {}).get("avgViews")]
    return float(statistics.median(vs)) if vs else float(DEFAULT_TYPICAL_VIEWS)


def target_cpm(c: dict, typ: float) -> float:
    per_video = c["budget"] / max(1, c["creatorsTarget"] * c["videosPerCreator"])
    return per_video / max(1.0, typ * TYPICAL_MATCH / 1000)


def room(c: dict, deals: list[dict], deal_id: str | None) -> dict:
    """Budget room for one deal: what is left once signed deals, other live offers and the reserve for creators
    not yet contacted are set aside. Deals still waiting for data count at the fee floor."""
    lo = float(c["feeRange"][0])
    agreed = [d for d in deals if d.get("status") == "agreed" and d["id"] != deal_id]
    others = [d for d in deals if is_open(d) and d["id"] != deal_id]
    agreed_sum = sum(float(d["terms"]["fee"]) for d in agreed)
    pending = sum(offer_on_table(d) or lo for d in others)
    slots = max(0, int(c["creatorsTarget"]) - len(agreed) - len(others) - 1)
    reserve = slots * lo
    free = c["budget"] - agreed_sum - pending
    return {"room": free - reserve, "free": free, "agreed": agreed_sum, "nAgreed": len(agreed), "pending": pending,
            "nOpen": len(others), "reserve": reserve, "slots": slots}


def room_text(r: dict, cur: str) -> str:
    parts = [f"{money(r['free'] + r['agreed'] + r['pending'], cur)} budget"]
    if r["nAgreed"]:
        parts.append(f"{money(r['agreed'], cur)} signed ({r['nAgreed']})")
    if r["nOpen"]:
        parts.append(f"{money(r['pending'], cur)} on the table in {r['nOpen']} other deal{'s' * (r['nOpen'] > 1)}")
    if r["slots"]:
        parts.append(f"{money(r['reserve'], cur)} kept for {r['slots']} creator{'s' * (r['slots'] > 1)} still to sign")
    return " − ".join(parts) + f" = {money(r['room'], cur)} room"


# ---------------- per-creator valuation ----------------

def raw_views(profile: dict, demo: dict | None) -> tuple[float | None, str]:
    if demo and demo.get("avgViews") and demo.get("source") == "creator":
        return float(demo["avgViews"]), "their own insights"
    if profile.get("avgViews"):
        return float(profile["avgViews"]), "public typical views of recent posts (pins and <7-day posts excluded, outliers trimmed)"
    if profile.get("followers"):
        return float(profile["followers"]) * 0.08, "8% of followers (no view data)"
    return None, "no view data"


def walk_away(c: dict, fair_raw: float, r: dict, floor_at: float = 0.0) -> tuple[float, str]:
    """(walkAway, what limits it). fair_raw = unrounded fair value (a creator worth less than the floor gets the
    floor and no headroom). floor_at = an offer already on the table: we never go back on it."""
    cur, lo, hi = c["currency"], float(c["feeRange"][0]), float(c["feeRange"][1])
    cands = {"the campaign fee ceiling": hi, "budget room": r["room"], "value": max(lo, fair_raw * VALUE_HEADROOM)}
    why = min(cands, key=cands.get)
    w = nice_down(cands[why], cur)
    if w < floor_at:
        return floor_at, "the offer already on the table"
    if w < lo:
        return w, "budget room" if why == "budget room" else why
    return w, why


def value(c: dict, deal: dict, match: int, demo: dict | None, deals: list[dict]) -> dict:
    """Numbers for one creator. Returns the Valuation numeric fields + bookkeeping (all deterministic)."""
    cur, lo = c["currency"], float(c["feeRange"][0])
    videos = int(deal.get("videos") or c["videosPerCreator"])
    src = (demo or {}).get("source") or "estimate"
    rv, rv_basis = raw_views(deal.get("profile") or {}, demo)
    typ = typical_views(c, deals)
    cpm = target_cpm(c, typ)
    conf = 1.0 if src == "creator" else ESTIMATE_CONFIDENCE
    expected = (rv or 0) * match / 100 * conf
    fair_raw = expected * videos * cpm / 1000
    fair = max(lo, nice(fair_raw, cur))
    r = room(c, deals, deal["id"])
    walk, limit = walk_away(c, fair_raw, r)
    # below fair AND below the walk-away (when the ceiling or the budget caps us under fair value)
    opening = min(max(lo, nice(min(fair, walk) * OPENING_SHARE, cur)), walk)
    return {"audienceMatch": int(match), "expectedViews": round(expected) if rv else None, "rawViews": rv,
            "rawViewsBasis": rv_basis, "videos": videos, "fairFee": fair, "fairRaw": round(fair_raw, 2),
            "openingOffer": opening, "walkAway": walk, "walkLimit": limit, "targetCpm": round(cpm, 2),
            "typicalViews": round(typ), "confidence": conf, "source": src, "room": r,
            "belowFloor": fair_raw < lo, "noRoom": walk < lo}


def valuation_note(c: dict, v: dict, handle: str) -> str:
    cur = c["currency"]
    src = "from their own insights" if v["source"] == "creator" else "estimated from public stats, lower confidence"
    s = (f"Value for {handle}: {v['audienceMatch']}% audience match ({src}), ~{kviews(v['expectedViews'])} on-target "
         f"views/video x {v['videos']} (raw ~{kviews(v['rawViews'])}, {v['rawViewsBasis']}) at our target "
         f"{money(v['targetCpm'], cur)} per 1k on-target views → fair {money(v['fairFee'], cur)}, opening "
         f"{money(v['openingOffer'], cur)}, walk-away {money(v['walkAway'], cur)} (set by {v['walkLimit']}).")
    if v["belowFloor"]:
        s += f" Their value is under our {money(c['feeRange'][0], cur)} floor, so we offer the floor and hold."
    return s


# ---------------- concessions ----------------

def next_offer(v: dict, last: float, raises: int, ask: float | None, cur: str) -> tuple[float | None, str]:
    """Our next number after a counter. Returns (offer, kind): kind = raise | final | meet | None (at walk-away)."""
    opening, walk = float(v["openingOffer"]), float(v["walkAway"])
    if last >= walk:
        return None, "hold"
    k = min(raises, len(LADDER) - 1)
    target = opening + LADDER[k] * (walk - opening)
    target = walk if LADDER[k] >= 1.0 else min(walk, max(last + step(cur, last), nice_down(target, cur)))
    if ask is not None and ask <= walk:
        close_enough = ask - target <= max(0.05 * ask, step(cur, ask))
        if ask <= target or close_enough:
            return float(ask), "meet"
    return float(target), ("final" if target >= walk else "raise")


# ---------------- campaign spend ----------------

def spend(c: dict, deals: list[dict]) -> dict:
    agreed = [d for d in deals if d.get("status") == "agreed"]
    live = [d for d in deals if is_open(d)]
    agreed_sum = sum(float(d["terms"]["fee"]) for d in agreed)
    pending = sum(offer_on_table(d) or 0.0 for d in live)
    videos = sum(int(d.get("videos") or c["videosPerCreator"]) for d in agreed)
    views = 0.0
    for d in agreed:
        rv = (d.get("valuation") or {}).get("rawViews")
        if rv:
            views += float(rv) * int(d.get("videos") or c["videosPerCreator"])
    typ = typical_views(c, deals)
    return {"agreed": agreed_sum, "inNegotiation": pending, "remaining": c["budget"] - agreed_sum - pending,
            "agreedCreators": len(agreed), "agreedVideos": videos,
            "costPerVideo": round(agreed_sum / videos, 2) if videos else None,
            "projectedViews": round(views) if views else None,
            "cpm": round(agreed_sum / views * 1000, 2) if views else None,
            # additive
            "openDeals": len(live),
            "exposure": sum(float((d.get("valuation") or {}).get("walkAway") or offer_on_table(d) or 0) for d in live),
            "typicalViews": round(typ), "targetCpm": round(target_cpm(c, typ), 2)}
