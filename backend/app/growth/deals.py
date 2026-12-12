"""AI Negotiator (CONTRACT §5): an agent that negotiates FOR THE BRAND with a creator. Drafts only: no email is
ever sent. Hard caps (fee <= maxFee, royaltyPct <= maxRoyaltyPct) are enforced here in code, not by the prompt:
an over-cap offer is regenerated once with a correction, then clamped (terms and the number in the text).
Storage: projects/_deals/<dealId>.json."""
import re
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .. import llm, storage
from ..config import MODEL_PLANNER, MODEL_VISION, PROJECTS_DIR
from . import scan as scan_mod

DEALS = PROJECTS_DIR / "_deals"
APPROVALS = "Creator approves every recast before release"
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


class DealError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def _lock(deal_id: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(deal_id, threading.Lock())


def path(deal_id: str) -> Path:
    return DEALS / f"{storage.safe_id(deal_id)}.json"


def load(deal_id: str) -> dict | None:
    try:
        return storage.read_json(path(deal_id))
    except KeyError:
        return None


def save(d: dict) -> dict:
    storage.write_json(path(d["id"]), d)
    return d


def list_deals() -> list[dict]:
    out = [storage.read_json(p) for p in DEALS.glob("*.json")] if DEALS.exists() else []
    out = [d for d in out if d]
    out.sort(key=lambda d: d.get("createdAt", ""), reverse=True)
    return out


# ---------------- validation ----------------

def parse_limits(raw) -> dict:
    if not isinstance(raw, dict):
        raise DealError(400, "limits is required")
    try:
        lim = {
            "currency": str(raw.get("currency") or "EUR").upper()[:3],
            "targetFee": float(raw["targetFee"]),
            "maxFee": float(raw["maxFee"]),
            "deliverables": [str(x) for x in (raw.get("deliverables") or []) if str(x).strip()],
            "usageMonths": int(raw.get("usageMonths") or 0),
            "recastReuse": bool(raw.get("recastReuse", True)),
            "maxRoyaltyPct": float(raw.get("maxRoyaltyPct") or 0),
        }
    except (KeyError, TypeError, ValueError) as e:
        raise DealError(400, f"invalid limits: {e}")
    if lim["targetFee"] <= 0 or lim["maxFee"] <= 0:
        raise DealError(400, "limits.targetFee and limits.maxFee must be > 0")
    if lim["maxFee"] < lim["targetFee"]:
        raise DealError(400, "limits.maxFee must be >= limits.targetFee")
    if not 0 <= lim["maxRoyaltyPct"] <= 100:
        raise DealError(400, "limits.maxRoyaltyPct must be within 0..100")
    if not lim["deliverables"]:
        lim["deliverables"] = ["1 YouTube integration (60-90s)"]
    return lim


def _lang_of(text: str) -> str:
    t = text.lower()
    if re.search(r"[ăâîșşțţ]", t) or len(re.findall(r"\b(și|si|pentru|este|să|sa|cu|un|o|din|care|vrem|noastre?)\b", t)) >= 4:
        return "Romanian"
    return "English"


# ---------------- model I/O ----------------

class ATerms(BaseModel):
    fee: float
    deliverables: list[str]
    usageMonths: int
    recastReuse: bool
    royaltyPct: float
    exclusivityDays: int
    conditions: list[str] = Field(description="side conditions on the table beyond the fields above, short, e.g. "
                                              "'max 5 recasts in year one', 'written approval per recast'; [] if none")


class AgentOut(BaseModel):
    subject: str = Field(description="email subject; '' to reuse the thread subject")
    text: str = Field(description="the email body, plain text, ready to send, signed by the brand's partnerships team")
    terms: ATerms = Field(description="the complete offer this email puts on the table")
    note: str = Field(description="PRIVATE reasoning for the brand user (never sent): why these terms, what you expect next")
    status: Literal["open", "agreed", "walked"] = Field(
        description="agreed ONLY if the creator explicitly accepted these exact terms; walked only when ending talks")


AGENT_SYSTEM = """You are a sponsorship negotiator working FOR A BRAND. You write emails to a creator (or their
manager) to close a paid partnership. You are friendly, specific, concise and commercially sharp.

Hard rules (enforced by code, never test them):
- Never offer a fee above MAX FEE or a royalty above MAX ROYALTY. Never reveal those maximums or that you have a cap.
- Open near the TARGET FEE and concede in small steps, trading concessions (e.g. more fee for a longer usage window,
  fewer revisions, a 2nd deliverable). Do not jump to the max.
- If Recast reuse is required, the terms always include recastReuse=true with a royalty. Pitch it as passive income
  for the creator: every time the brand re-sponsors their video with Recast (an AI edit that swaps the sponsor in an
  existing video) they earn the royalty again; the creator approves every recast before release.
- If the creator insists on more than MAX FEE / MAX ROYALTY after you have moved, walk away politely (status
  "walked") and leave the door open.
- Set status "agreed" only when the creator's latest message explicitly accepts the exact terms you restate. When
  agreeing, confirm the final terms and next steps (contract draft, brief, dates).
- Use only facts from the CREATOR SCAN (real video titles, real past sponsors, real numbers). Never invent stats.
- Emails are drafts the user will send themselves. Plain text, no markdown. Sign as "<brand> Partnerships".
- Keep it short: first email 120-200 words, replies 60-150 words."""


class CreatorOut(BaseModel):
    text: str = Field(description="the reply email body, plain text, signed with your role")
    intent: Literal["counter", "accept", "decline"]


CREATOR_SYSTEM = """You play the manager of a creator replying to a brand's sponsorship email. Be realistic, warm but
tough: you know the creator's real numbers (given below) and their worth. Negotiation habits: anchor clearly above
the brand's offer at first (30-60% higher), push on the usage-rights window (paid usage/whitelisting costs extra),
on exclusivity, and on the Recast reuse royalty (ask for a higher percentage, approval rights, a cap on the number
of recasts). Concede gradually across rounds. If the brand's latest offer is fair and close to your last ask, accept
it explicitly, restating the fee, royalty and usage window. Decline only if the offer is insulting after several
rounds. Never invent statistics beyond those provided. Plain text, 50-130 words, same language as the brand's
email, sign with your role (e.g. "Management, <creator>")."""


def _fmt_money(x: float, cur: str) -> str:
    return f"{cur} {x:,.0f}"


def _terms_text(t: dict) -> str:
    return (f"fee {_fmt_money(t['fee'], t['currency'])}; deliverables: {', '.join(t['deliverables'])}; "
            f"paid usage {t['usageMonths']} months; exclusivity {t['exclusivityDays']} days; "
            + (f"Recast reuse YES with {t['royaltyPct']:g}% royalty per reuse" if t["recastReuse"] else "Recast reuse NO")
            + (f"; conditions: {'; '.join(t['conditions'])}" if t.get("conditions") else ""))


def _scan_context(scan_id: str | None) -> str:
    if not scan_id:
        return "CREATOR SCAN: none (no scan attached; do not cite any stats)."
    r = scan_mod.load_report(scan_id)
    if not r or r.get("status") != "done":
        return "CREATOR SCAN: unavailable (do not cite any stats)."
    rows = [f"CREATOR SCAN of {r.get('name') or r['handle']} ({r['handle']}, {r['platform']})",
            f"followers: {r['followers']:,}" if r.get("followers") is not None else "followers: not reported",
            (f"typical views per video: {r['typicalViews']:,} (pinned and under-7-day posts excluded, outliers trimmed)"
             if r.get("typicalViews") is not None else
             f"median views per video: {r['medianViews']:,}" if r.get("medianViews") is not None else "typical views: unknown"),
            f"fit score for this brief: {r['score']}/100. verdict: {r['verdict']}",
            f"style: {', '.join(r.get('style') or [])}",
            f"past sponsors seen: {', '.join(r.get('pastSponsors') or []) or 'none found'}"]
    if r.get("rate"):
        rt = r["rate"]
        label = "likely asking price (market rate)" if r.get("value") else "estimated fair rate"
        rows.append(f"{label}: {rt['currency']} {rt['low']:,}-{rt['high']:,} ({rt['basis']})")
    if r.get("value"):
        vt = r["value"]
        rows.append(f"what the views are worth to the brand: {vt['currency']} {vt['low']:,}-{vt['high']:,} ({vt['basis']})")
    rows.append("recent videos:")
    for v in r.get("videos", [])[:8]:
        rows.append(f"- \"{v['title']}\" ({v['views']:,} views)" if v.get("views") is not None else f"- \"{v['title']}\"")
        if v.get("sponsor"):
            rows[-1] += f" [sponsored by {v['sponsor']}]"
    rc = {x["videoId"]: x["why"] for x in r.get("recast", [])}
    for v in r.get("videos", []):
        if v["id"] in rc:
            rows.append(f"recast candidate: \"{v['title']}\" ({v.get('sponsor')}): {rc[v['id']]}")
    return "\n".join(rows)


def _thread_text(d: dict) -> str:
    if not d["messages"]:
        return "THREAD: (empty: write the first outreach email)"
    out = ["THREAD (oldest first):"]
    for m in d["messages"]:
        who = "BRAND (you)" if m["from"] == "agent" else "CREATOR SIDE"
        out.append(f"--- {who}{' [subject: ' + m['subject'] + ']' if m.get('subject') else ''}\n{m['text']}")
        if m["from"] == "agent" and m.get("terms"):
            out.append(f"(terms on the table: {_terms_text(m['terms'])})")
    return "\n".join(out)


def _agent_brief(d: dict) -> str:
    lim = d["limits"]
    cur = lim["currency"]
    rows = [f"BRAND: {d['brand']}", f"BRAND BRIEF: {d['brief']}", f"CREATOR: {d['creator']}",
            f"TARGET FEE: {_fmt_money(lim['targetFee'], cur)}   MAX FEE (secret, hard cap): {_fmt_money(lim['maxFee'], cur)}",
            f"DELIVERABLES wanted: {', '.join(lim['deliverables'])}",
            f"PAID USAGE wanted: {lim['usageMonths']} months",
            (f"RECAST REUSE: required. MAX ROYALTY (secret, hard cap): {lim['maxRoyaltyPct']:g}% per reuse"
             if lim["recastReuse"] else "RECAST REUSE: not part of this deal (recastReuse=false, royaltyPct=0)"),
            f"LANGUAGE: write in {d.get('language') or 'English'}; if the creator side writes in another language, "
            f"answer in theirs."]
    return "\n".join(rows)


def _violations(t: ATerms, lim: dict) -> list[str]:
    v = []
    if t.fee > lim["maxFee"]:
        v.append(f"fee {t.fee:g} is above the hard cap {lim['maxFee']:g}")
    if lim["recastReuse"] and t.royaltyPct > lim["maxRoyaltyPct"]:
        v.append(f"royaltyPct {t.royaltyPct:g} is above the hard cap {lim['maxRoyaltyPct']:g}")
    return v


def _num_variants(x: float) -> list[str]:
    n = int(round(x))
    return sorted({f"{n:,}", f"{n:,}".replace(",", "."), f"{n:,}".replace(",", " "), str(n)}, key=len, reverse=True)


def _clamp(out: AgentOut, lim: dict) -> tuple[AgentOut, list[str]]:
    """Last line of defence: force terms (and any over-cap number in the text) under the caps."""
    fixed = []
    text = out.text
    if out.terms.fee > lim["maxFee"]:
        for s in _num_variants(out.terms.fee):
            text = re.sub(rf"(?<![\d.,]){re.escape(s)}(?!\d|[.,\u00a0 ]\d)", f"{int(lim['maxFee']):,}", text)
        fixed.append(f"fee clamped {out.terms.fee:g} -> {lim['maxFee']:g}")
        out.terms.fee = lim["maxFee"]
    if out.terms.royaltyPct > lim["maxRoyaltyPct"]:
        text = re.sub(rf"(?<![\d.]){re.escape(f'{out.terms.royaltyPct:g}')}\s?%", f"{lim['maxRoyaltyPct']:g}%", text)
        fixed.append(f"royalty clamped {out.terms.royaltyPct:g}% -> {lim['maxRoyaltyPct']:g}%")
        out.terms.royaltyPct = lim["maxRoyaltyPct"]
    out.text = text
    return out, fixed


def _agent_turn(d: dict) -> dict:
    """One agent message (first outreach or answer to the latest creator message), caps enforced in code."""
    lim = d["limits"]
    content = _agent_brief(d) + "\n\n" + _scan_context(d.get("scanId")) + "\n\n" + _thread_text(d) + \
        "\n\nWrite the brand's next email now."
    out, usage = llm.structured(MODEL_PLANNER, AGENT_SYSTEM, content, AgentOut, effort="high", max_tokens=8000)
    guard = []
    bad = _violations(out.terms, lim)
    if bad:
        guard.append("over cap: " + "; ".join(bad) + " -> regenerated")
        retry = content + ("\n\nCORRECTION: your draft broke a hard cap (" + "; ".join(bad) +
                           "). Rewrite the email with terms within the caps.")
        out, usage = llm.structured(MODEL_PLANNER, AGENT_SYSTEM, retry, AgentOut, effort="high", max_tokens=8000)
        if _violations(out.terms, lim):
            out, fixed = _clamp(out, lim)
            guard += fixed
    t = out.terms
    if lim["recastReuse"]:
        t.recastReuse = True
        if t.royaltyPct <= 0:
            t.royaltyPct = round(lim["maxRoyaltyPct"] / 2, 1)
            guard.append("royalty missing -> set to half the cap")
    else:
        t.recastReuse, t.royaltyPct = False, 0.0
    t.fee = round(max(0.0, t.fee), 2)
    has_creator = any(m["from"] == "creator" for m in d["messages"])
    status = out.status if has_creator else "open"
    terms = {"fee": t.fee, "currency": lim["currency"], "deliverables": t.deliverables or lim["deliverables"],
             "usageMonths": max(0, t.usageMonths), "recastReuse": t.recastReuse,
             "royaltyPct": round(max(0.0, t.royaltyPct), 2), "exclusivityDays": max(0, t.exclusivityDays),
             "conditions": [c.strip() for c in t.conditions if c.strip()][:8]}
    first_subject = next((m.get("subject") for m in d["messages"] if m.get("subject")), None)
    subject = out.subject.strip() or (f"Re: {first_subject}" if first_subject else f"{d['brand']} x {d['creator']}")
    if first_subject and not subject.lower().startswith("re:"):
        subject = f"Re: {first_subject}"
    msg = {"id": storage.new_id("m"), "from": "agent", "subject": subject, "text": out.text.strip(), "terms": terms,
           "note": out.note.strip(), "at": storage.now_iso()}
    if guard:
        msg["guard"] = guard  # additive: what the code-level cap enforcement did
    d["messages"].append(msg)
    d["terms"] = terms
    d["status"] = status
    d.setdefault("usage", []).append({k: usage[k] for k in ("model", "in", "out")})
    if status == "agreed":
        d["license"] = {"creator": d["creator"], "brand": d["brand"], "terms": terms, "signedAt": storage.now_iso(),
                        "approvals": _approvals(terms, d)}
    return msg


def _approvals(t: dict, d: dict) -> list[str]:
    a = [APPROVALS, f"{d['brand']} approves the script and final cut before publishing"]
    a += [c for c in t.get("conditions") or [] if c.lower() not in {x.lower() for x in a}]
    if t["recastReuse"]:
        a.append(f"Every recast pays the creator a {t['royaltyPct']:g}% royalty and is disclosed as a paid partnership")
    if t["usageMonths"]:
        a.append(f"Paid usage / whitelisting limited to {t['usageMonths']} months")
    a.append("Draft license: not binding until both parties sign the contract")
    return a


# ---------------- public API ----------------

def create(body: dict) -> dict:
    creator = (body.get("creator") or "").strip()
    brand = (body.get("brand") or "").strip()
    brief = (body.get("brief") or "").strip()
    if not creator or not brand:
        raise DealError(400, "creator and brand are required")
    lim = parse_limits(body.get("limits"))
    scan_id = body.get("scanId") or None
    if scan_id:
        r = scan_mod.load_report(scan_id)
        if not r:
            raise DealError(404, f"scan '{scan_id}' not found")
        brief = brief or r.get("brief", "")
    if not brief:
        raise DealError(400, "brief is required")
    d = {"id": storage.new_id("d"), "createdAt": storage.now_iso(), "scanId": scan_id, "creator": creator,
         "brand": brand, "brief": brief, "limits": lim, "status": "open",
         "terms": {"fee": lim["targetFee"], "currency": lim["currency"], "deliverables": lim["deliverables"],
                   "usageMonths": lim["usageMonths"], "recastReuse": lim["recastReuse"], "royaltyPct": 0.0,
                   "exclusivityDays": 0},
         "messages": [], "license": None, "language": body.get("language") or _lang_of(brief)}
    _agent_turn(d)
    return save(d)


def _open_deal(deal_id: str) -> dict:
    d = load(deal_id)
    if not d:
        raise DealError(404, f"deal '{deal_id}' not found")
    if d["status"] != "open":
        raise DealError(409, f"deal is closed (status={d['status']})")
    return d


def reply(deal_id: str, text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise DealError(400, "text is required")
    with _lock(deal_id):
        d = _open_deal(deal_id)
        d["messages"].append({"id": storage.new_id("m"), "from": "creator", "text": text, "at": storage.now_iso()})
        save(d)
        _agent_turn(d)
        return save(d)


def simulate(deal_id: str, persona: str | None = None) -> dict:
    with _lock(deal_id):
        d = _open_deal(deal_id)
        rounds = sum(1 for m in d["messages"] if m["from"] == "creator") + 1
        who = persona or f"the manager of {d['creator']} (talent management)"
        content = (f"YOU ARE: {who}\nCREATOR: {d['creator']}\nBRAND: {d['brand']}\nNEGOTIATION ROUND: {rounds} "
                   "(by round 3-4 move toward a deal if the offer is reasonable)\n\n"
                   + _scan_context(d.get("scanId")) + "\n\n" + _thread_text(d)
                   + "\n\nWrite the creator side's reply to the brand's latest email.")
        out, usage = llm.structured(MODEL_VISION, CREATOR_SYSTEM, content, CreatorOut, effort="medium", max_tokens=4000)
        d["messages"].append({"id": storage.new_id("m"), "from": "creator", "text": out.text.strip(), "simulated": True,
                              "intent": out.intent, "at": storage.now_iso()})
        d.setdefault("usage", []).append({k: usage[k] for k in ("model", "in", "out")})
        save(d)
        _agent_turn(d)
        return save(d)


PRICES = {"claude-opus-5-5": (4.0, 20.0, 0.20), "claude-sonnet-5-5": (2.0, 10.0, 0.10)}  # $/MTok in, out, cache read


def cost_usd(d: dict) -> float:
    total = 0.0
    for u in d.get("usage") or []:
        m = next((v for k, v in PRICES.items() if str(u.get("model", "")).startswith(k)), (4.0, 20.0, 0.20))
        total += (u.get("in", 0) * m[0] + u.get("out", 0) * m[1] + u.get("cache_read", 0) * m[2]) / 1e6
    return total


_STAGE_OF = {"open": "negotiating", "agreed": "agreed", "walked": "declined"}


def public(d: dict) -> dict:
    out = {k: v for k, v in d.items() if k != "usage" and not k.startswith("_")}
    out.setdefault("stage", _STAGE_OF.get(d.get("status"), "negotiating"))  # §7 fields for pre-campaign deals
    out.setdefault("internal", [])
    out["cost"] = {"usd": round(cost_usd(d), 4)}  # additive: Claude spend on this deal
    return out
