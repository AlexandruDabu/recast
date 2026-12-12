"""Campaign negotiator (CONTRACT §7). One deal = one creator inside a campaign.

Who decides what
  code (budget.py)  every number: value, opening, walk-away, each concession, when to hold, when to close
  Opus              audience match from demographics (or an estimate from public stats) + the words of every message
  Sonnet            reads the creator's reply (intent, asked fee, pasted demographics) + plays the simulated creator

Flow
  discovery: outreach (no price, asks for audience data) -> awaiting_data -> [data | refusal] -> valuing -> offer
             -> negotiating -> agreed | declined.   Refusal (or a 2nd reply without data) -> estimate from public stats.
  direct:    valuing (estimate) -> outreach with the fee -> negotiating -> agreed | declined.
  stalled:   the budget can't cover this creator even at the fee floor (no message is sent; a budget PATCH reopens it).

Every number decision is logged as an internal note (kind valuation | approval | budget | strategy), shown to the
brand user only. Outgoing messages are checked in code: no price before the valuation, exactly the code's amount,
no titles / AI / formula talk, no template filler; one regeneration with a correction, then the guard is recorded."""
import json
import random
import re
import threading

from pydantic import BaseModel, Field

from .. import llm, storage
from ..config import MODEL_PLANNER, MODEL_VISION, PROJECTS_DIR
from . import budget as B
from . import campaigns as C
from . import deals as D

LANGS = {"ro": "Romanian", "en": "English", "es": "Spanish", "de": "German", "fr": "French", "it": "Italian",
         "pt": "Portuguese", "pl": "Polish", "hu": "Hungarian", "nl": "Dutch", "bg": "Bulgarian"}
COUNTRY_LANG = {"RO": "Romanian", "MD": "Romanian", "US": "English", "GB": "English", "UK": "English"}
NOUN = {"tiktok": "TikTok video", "instagram": "Instagram Reel", "youtube": "YouTube integration"}
# what creators tend to charge per 1k average views, by audience country (simulator only; RON = EUR x 5)
MARKET_CPM = {"RO": 8.0, "MD": 6.0, "US": 20.0, "GB": 16.0, "DE": 14.0, "FR": 13.0, "IT": 11.0, "ES": 10.0}
FX = {"EUR": 1.0, "USD": 1.08, "RON": 5.0}
MAX_AGENT_MESSAGES = 10
_DISCOVER = PROJECTS_DIR / "_discover"


# ======================================================================= model I/O

class AgePct(BaseModel):
    range: str = Field(description="age bracket as shown, e.g. '18-24'")
    pct: float


class CodePct(BaseModel):
    code: str = Field(description="ISO-3166 alpha-2 country code, e.g. 'RO'")
    pct: float


class NamePct(BaseModel):
    name: str
    pct: float


class DemoIn(BaseModel):
    ageRanges: list[AgePct]
    female: float | None
    male: float | None
    topCountries: list[CodePct]
    topCities: list[NamePct]
    avgViews: float | None = Field(description="average views per video, as a plain number (120k -> 120000)")
    avgReach: float | None
    notes: str = Field(description="anything else relevant they said about their audience; '' if nothing")


class ReadOut(BaseModel):
    sharedData: bool = Field(description="true if the message contains ANY audience numbers (age, gender, "
                                         "countries, cities, average views or reach)")
    demographics: DemoIn | None = Field(description="the numbers they shared, null if none")
    refusesData: bool = Field(description="true ONLY if they clearly say they won't share audience stats, at all or "
                                          "until they see an offer. Asking about the budget or details first, or "
                                          "promising to send them later, is NOT a refusal")
    priceIntent: str = Field(description="one of: none | accept | counter | decline. accept = they agree to the "
                                         "brand's latest fee; counter = they want a different fee (or name their "
                                         "rate); decline = they turn the collaboration down; none = no position on price")
    askFee: float | None = Field(description="the fee they ask for the WHOLE package in the campaign currency (if they "
                                             "quote per video, multiply by the number of videos); null if no number")
    questions: list[str] = Field(description="questions they asked that need an answer, short, in English")
    otherAsks: list[str] = Field(description="non-fee conditions they raise (dates, usage window, exclusivity, "
                                             "payment terms...), short, in English")
    summary: str = Field(description="one line, English: what they said")


class MatchOut(BaseModel):
    audienceMatch: int = Field(description="0-100: share of this audience that is the campaign's target audience")
    rationale: list[str] = Field(description="2-4 short bullets in English citing the numbers that drove the score")
    hook: str = Field(description="one short clause IN THE CREATOR'S LANGUAGE naming their strongest matching "
                                  "numbers, to quote in the offer (e.g. '68% of your audience is 18-34, mostly in "
                                  "Bucharest and Cluj'); '' if nothing specific")
    concerns: list[str] = Field(description="0-2 short bullets in English; [] if none")


class EstimateOut(BaseModel):
    demographics: DemoIn = Field(description="your best ESTIMATE of this creator's audience from the public signals")
    audienceMatch: int = Field(description="0-100 match vs the campaign audience, already discounted for uncertainty")
    rationale: list[str] = Field(description="2-4 short bullets in English: what the estimate rests on")
    hook: str = Field(description="one short clause IN THE CREATOR'S LANGUAGE about the audience their content "
                                  "clearly reaches, no precise stats (e.g. 'your food tests clearly land with young "
                                  "people in Romania')")
    concerns: list[str]


class WriteOut(BaseModel):
    subject: str = Field(description="subject line for a first message; '' for replies")
    text: str = Field(description="the message body, plain text, ready to send")
    note: str = Field(description="PRIVATE one-line note for the brand user (English): what this message is doing")


class SimOut(BaseModel):
    text: str


# ======================================================================= prompts

WRITER_SYSTEM = """You write the messages a brand's partnerships lead sends to a content creator during an influencer
campaign. You are that person: a real human with a busy inbox who actually watches this creator's videos and likes
them. Every message must read like you typed it yourself in a couple of minutes.

Voice
- Plain, warm, direct, a little informal. Short sentences. Contractions. Talk like a person, not like a company.
- Be specific: refer to one real thing from their videos (titles are given) the way a viewer would, not as a summary.
- 2-4 short paragraphs. No bullet lists, except a 2-3 line list of the deliverables in the first concrete offer, if
  it reads better that way. No headings, no bold, no markdown.
- Never use: "I hope this email finds you well", "hope you're doing well", "I wanted to reach out", "reaching out",
  "exciting opportunity", "we'd love to explore", "synergy", "leverage", "don't hesitate", "please find",
  "as per", "I trust", "kind regards", "best regards" (sign with just the name), exclamation marks in every line.
  Romanian equivalents are banned too ("sper că ești bine", "nu ezita", "cu stimă", "oportunitate unică").
- At most one emoji in the whole message, and only if the creator uses emoji.
- In an ongoing thread, write like a reply: often no greeting at all or just their name, never the same opener
  or the same closing question twice in a thread. Don't restate what they just told you back to them.

Money and how decisions are framed (hard rules)
- Use EXACTLY the amounts in MOVE, written exactly as given. Never invent a price, a range, a per-video split,
  a discount, a bonus, or a hint that there is more room, unless MOVE says so.
- When the number moves, it is because you checked on your side: you went back to the team, pushed for it
  internally, had a word with the people who sign off on budgets... vary the wording, never reuse a phrase already
  used in this thread. When you're at the limit, say so like a person ("honestly that's as far as we can go on
  this one"), without apologising three times.
- Never mention anyone's title or seniority (no CMO, CEO, director, boss, manager, head of, "my superior"), an AI,
  a model, a tool, a formula, a CPM, "walk-away", "budget cap", or how the number was calculated.
- Never claim facts you weren't given (dates, payment terms, legal clauses, other creators' fees). If asked about
  something you don't know, say you'll confirm it in the brief / contract.

Language
- Write in the LANGUAGE given. Romanian: natural colloquial Romanian as a Bucharest marketer writes to a creator,
  "tu" form, correct diacritics (ă, â, î, ș, ț), no word-for-word English calques. Words creators use are fine
  (colaborare, TikTok-uri, insights, reach, brief, story).
- Sign with your first name only (the first message may add " de la <brand>" / " @ <brand>")."""

SIM_SYSTEM = """You play a content creator replying to a brand's partnership message, in a realistic rehearsal of
a negotiation. You are a real person, not an agency: busy, casual, typing between shoots. Write like creators really
write to brands: short, direct about money, friendly, sometimes a bit dry. No corporate tone, no bullet-point essays.
Don't repeat your earlier arguments word for word: people vary, get shorter, or just restate the number.
The DECISION for this reply (what you do and any number) is fixed: follow it exactly, but make it sound natural and
in character. Never mention that this is a simulation or a rehearsal. Reply in the language of the brand's message.
20-110 words. Sign with your first name or not at all."""

PERSONAS = {
    "busy": "Busy: manages deals alone between shoots. Short replies, gets to the point, may skip a question.",
    "high_anchor": "Knows their worth and opens high, mentioning recent brand work. Friendly but firm on value.",
    "reluctant_data": "A bit wary of sending stats before knowing the budget is serious. Shares when asked again.",
    "fast_yes": "Easygoing, likes the product, hates haggling. Says yes quickly to a fair offer.",
    "tough": "Experienced and negotiates hard. Doesn't send insights before seeing a number; states their rate "
             "up front. Polite, direct, a bit dry.",
}
PERSONA_FLOOR = {"fast_yes": 0.80, "busy": 0.95, "reluctant_data": 1.0, "high_anchor": 1.05, "tough": 1.15}
PERSONA_ANCHOR = {"fast_yes": 1.15, "busy": 1.35, "reluctant_data": 1.35, "high_anchor": 1.5, "tough": 1.4}

OUTREACH_SHAPES = ["Open with the thing you liked in one of their videos, then who you are, then the ask.",
                   "Open with who you are in half a sentence, then why them, then the ask in one or two sentences.",
                   "Very short: three small paragraphs, the data request as a single casual question.",
                   "Open with a quick reaction to a recent video, then the product, then the ask; end on something "
                   "light about their content."]
RAISE_HINTS = ["you went back to the team with their counter and got a bit more room",
               "you pushed for this one internally and got the OK for more",
               "you sat down with the team again and found some extra room",
               "you made the case for them on your side and it worked",
               "you looked at the numbers again with the team and could stretch"]
FINAL_HINTS = ["this is honestly as far as you can go this round",
               "that's the ceiling on your side for this campaign",
               "you can't stretch past this one, it's the top for this round",
               "that's really everything you could get approved this time"]

BANNED = [
    (r"\b(CMO|CEO|CFO|COO|VP)\b", "a job title"),
    (r"\b(my|our) (boss|manager|director|superior|head of)", "a boss/manager"),
    (r"\b(șeful|șefa|seful|sefa|șefii|sefii|directorul|directoarea|managerul meu|managera mea|superiorul)\b", "a boss/manager"),
    (r"\bhead of\b", "a job title"),
    (r"\b(as an AI|I'?m an AI|our (AI|model|algorithm)|the (model|algorithm))\b", "an AI/model"),
    (r"\b(algorithm|algoritm\w*|CPM|walk[- ]?away|budget cap|plafon\w*)\b", "a formula / cap / CPM"),
    (r"(hope (this|you('re| are))|sper că (ești|esti|e) bine|sper ca esti bine|finds you well)", "template opener"),
    (r"\b(reaching out|reach out|exciting opportunity|synergy|leverage|don'?t hesitate|nu ezita|oportunitate unică|"
     r"best regards|kind regards|cu stimă|cu drag,? echipa)\b", "template filler"),
]
_NUM = r"\d{1,3}(?:[.,   ]\d{3})+|\d+"
_MONEY = re.compile(
    rf"(?:€|\$|\bEUR|\bUSD|\bRON)\s?({_NUM})(?:[.,]\d{{1,2}})?(?!\d)"
    rf"|({_NUM})(?:[.,]\d{{1,2}})?\s?(?:de\s)?(?:€|\$|EUR\b|USD\b|RON\b|euro\b|eur\b|lei\b|dolari\b|dollars?\b)",
    re.I)


# ======================================================================= helpers

_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def _lock(deal_id: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(deal_id, threading.Lock())


def _note(d: dict, kind: str, text: str):
    d.setdefault("internal", []).append({"at": storage.now_iso(), "kind": kind, "text": text})


def _use(d: dict, usage: dict, step: str):
    d.setdefault("usage", []).append({**{k: usage.get(k, 0) for k in ("model", "in", "out", "cache_read")}, "step": step})


def _handle(d: dict) -> str:
    return (d.get("profile") or {}).get("handle") or d["creator"]


def _money_in_text(text: str) -> list[float]:
    out = []
    for m in _MONEY.finditer(text):
        raw = m.group(1) or m.group(2)
        out.append(float(re.sub(r"[.,   ]", "", raw)))
    return out


def _language(c: dict, profile: dict) -> str:
    lang = (c.get("language") or "").strip()
    if lang:
        return LANGS.get(lang.lower(), lang)
    if profile.get("language"):
        return LANGS.get(str(profile["language"]).lower()[:2], "English")
    return COUNTRY_LANG.get(str(profile.get("country") or "").upper(), "English")


def _deliverables(c: dict, d: dict) -> list[str]:
    n = int(d.get("videos") or c["videosPerCreator"])
    noun = NOUN.get((d.get("profile") or {}).get("platform") or "", "video")
    return [f"{n} {noun}{'s' if n > 1 else ''}"]


def _usage_months(usage: str) -> int:
    m = re.search(r"(\d+)\s*(day|zile|month|lun)", usage or "", re.I)
    if not m:
        return 0
    n = int(m.group(1))
    return max(1, round(n / 30)) if m.group(2).lower() in ("day", "zile") else n


def _terms(c: dict, d: dict, fee: float) -> dict:
    royalty = float(c.get("maxRoyaltyPct") or 0) if c.get("allowRecast") else 0.0
    return {"fee": float(fee), "currency": c["currency"], "deliverables": _deliverables(c, d),
            "usageMonths": _usage_months(c.get("usage", "")), "recastReuse": bool(c.get("allowRecast")) and royalty > 0,
            "royaltyPct": royalty, "exclusivityDays": 0, "conditions": [], "usage": c.get("usage", "")}


def _limits(c: dict, d: dict) -> dict:
    """§5 DealLimits kept filled for older UIs: target = opening, max = this creator's walk-away."""
    v = d.get("valuation") or {}
    return {"currency": c["currency"], "targetFee": float(v.get("openingOffer") or c["feeRange"][0]),
            "maxFee": float(v.get("walkAway") or c["feeRange"][1]), "deliverables": _deliverables(c, d),
            "usageMonths": _usage_months(c.get("usage", "")), "recastReuse": bool(c.get("allowRecast")),
            "maxRoyaltyPct": float(c.get("maxRoyaltyPct") or 0)}


def _peers(c: dict, d: dict) -> list[dict]:
    """All deals of the campaign, with THIS deal's in-memory state (it may not be saved/attached yet)."""
    return [x for x in C.deals_of(c) if x["id"] != d["id"]] + [d]


def _offer(d: dict) -> float:
    return float((d.get("terms") or {}).get("fee") or 0)


def _neg(d: dict) -> dict:
    return d.setdefault("_neg", {"raises": 0, "holds": 0, "nudges": 0, "asks": [], "vague": 0, "offers": []})


def _creator_asks(d: dict) -> list[float]:
    return [float(a) for a in _neg(d)["asks"]]


# ======================================================================= creator profile

def _discover_hit(discover_id: str, handle: str) -> tuple[dict | None, dict | None]:
    try:
        r = storage.read_json(_DISCOVER / f"{storage.safe_id(discover_id)}.json")
    except KeyError:
        return None, None
    if not r:
        return None, None
    h = handle.lstrip("@").lower()
    for hit in r.get("creators") or []:
        if hit.get("handle", "").lower() == h:
            return hit, r
    return None, r


def _profile(body: dict) -> dict:
    handle = (body.get("handle") or "").strip()
    creator = (body.get("creator") or "").strip()
    if not handle and creator:
        m = re.search(r"@([\w.\-]+)", creator)
        handle = m.group(1) if m else ""
    p = {"handle": f"@{handle.lstrip('@')}" if handle else None, "platform": body.get("platform"), "name": None,
         "url": None, "followers": None, "avgViews": None, "engagement": None, "country": body.get("country"),
         "language": body.get("language"), "tags": [], "why": None, "reasons": [], "risks": [], "audienceEst": None,
         "pastSponsors": [], "bio": None, "recent": [], "discoverId": body.get("discoverId"),
         "scanId": body.get("scanId"), "note": body.get("note")}
    if body.get("discoverId") and handle:
        hit, res = _discover_hit(body["discoverId"], handle)
        if res is None:
            raise D.DealError(404, f"discover result '{body['discoverId']}' not found")
        if hit is None:
            raise D.DealError(404, f"@{handle.lstrip('@')} is not in discover result {body['discoverId']}")
        q = res.get("query") or {}
        p.update({"platform": hit.get("platform"), "name": hit.get("name"), "url": hit.get("url"),
                  "followers": hit.get("followers"), "avgViews": hit.get("avgViews"),
                  "engagement": hit.get("engagement"), "country": hit.get("country") or q.get("country"),
                  "language": hit.get("language") or (q.get("languages") or [None])[0], "tags": hit.get("tags") or [],
                  "why": hit.get("why"), "reasons": hit.get("reasons") or [], "risks": hit.get("risks") or [],
                  "audienceEst": hit.get("audienceEst"), "pastSponsors": hit.get("pastSponsors") or [],
                  "bio": hit.get("bio"), "avatar": hit.get("avatar"),
                  "recent": [{"title": x.get("title"), "views": x.get("views")} for x in (hit.get("recent") or [])[:8]]})
    if body.get("scanId") and not body.get("discoverId"):  # deep scan: same typical-views rule as Discover
        from . import scan as scan_mod
        r = scan_mod.load_report(str(body["scanId"]))
        if r and r.get("status") == "done":
            p.update({"platform": p["platform"] or (r["platform"] if r.get("platform") != "mixed" else None),
                      "name": r.get("name"), "followers": r.get("followers"),
                      "avgViews": r.get("typicalViews") or r.get("medianViews"),
                      "language": p["language"] or r.get("language"), "pastSponsors": r.get("pastSponsors") or [],
                      "recent": [{"title": v.get("title"), "views": v.get("views")} for v in (r.get("videos") or [])[:8]]})
    for k in ("followers", "avgViews"):
        if body.get(k) is not None:
            try:
                p[k] = float(body[k])
            except (TypeError, ValueError):
                raise D.DealError(400, f"{k} must be a number")
    p["platform"] = p["platform"] or "tiktok"
    return p


def _profile_text(d: dict) -> str:
    p = d.get("profile") or {}
    rows = [f"CREATOR: {d['creator']} on {p.get('platform')}" + (f" ({p['url']})" if p.get("url") else "")]
    if p.get("followers"):
        rows.append(f"followers: {int(p['followers']):,}")
    if p.get("avgViews"):
        rows.append(f"typical views on recent posts (public; pins and under-7-day posts excluded): {int(p['avgViews']):,}")
    if p.get("engagement"):
        rows.append(f"engagement: {p['engagement']}%")
    if p.get("country") or p.get("language"):
        rows.append(f"country: {p.get('country') or '?'}, language: {p.get('language') or '?'}")
    if p.get("tags"):
        rows.append(f"content: {', '.join(p['tags'])}")
    if p.get("why"):
        rows.append(f"why we picked them: {p['why']}")
    for r in p.get("reasons") or []:
        rows.append(f"- {r}")
    if p.get("audienceEst"):
        rows.append(f"our earlier audience guess: {p['audienceEst']}")
    if p.get("pastSponsors"):
        rows.append(f"brands they worked with: {', '.join(p['pastSponsors'])}")
    if p.get("bio"):
        rows.append(f"bio: {p['bio'][:200]!r}")
    if p.get("recent"):
        rows.append("recent videos (title, views):")
        rows += [f"- {x['title']!r}" + (f" ({int(x['views']):,} views)" if x.get("views") else "") for x in p["recent"]]
    if p.get("note"):
        rows.append(f"note from the brand user: {p['note']}")
    return "\n".join(rows)


def _campaign_text(c: dict, d: dict) -> str:
    rows = [f"BRAND: {c['brand']}", f"PRODUCT: {c['product']}", f"WHO WE WANT TO REACH: {c['audience']}",
            f"DELIVERABLES for this creator: {', '.join(_deliverables(c, d))}", f"USAGE RIGHTS: {c.get('usage')}"]
    if c.get("allowRecast") and c.get("maxRoyaltyPct"):
        rows.append(f"RECAST REUSE: we also ask the right to re-sponsor their video later with an AI edit they approve "
                    f"each time; they earn {c['maxRoyaltyPct']:g}% of every reuse.")
    rows.append(f"YOU ARE: {c['senderName']}, partnerships at {c['brand']}")
    return "\n".join(rows)


def _thread(d: dict, me: str) -> str:
    if not d["messages"]:
        return "THREAD: (empty)"
    out = ["THREAD (oldest first):"]
    for m in d["messages"]:
        who = me if m["from"] == "agent" else "CREATOR"
        out.append(f"--- {who}:\n{m['text']}")
    return "\n".join(out)


# ======================================================================= LLM steps

def _read(d: dict, c: dict, text: str) -> ReadOut:
    content = (f"CAMPAIGN CURRENCY: {c['currency']}. PACKAGE: {', '.join(_deliverables(c, d))}.\n"
               f"BRAND'S LATEST FEE ON THE TABLE: {B.money(_offer(d), c['currency']) if _offer(d) else 'none yet'}\n\n"
               + _thread(d, "BRAND") + "\n\nRead the CREATOR's latest message (the last one above) and extract it.")
    out, usage = llm.structured(MODEL_VISION, "You extract structured facts from a creator's reply in a brand "
                                "partnership thread. Be literal: only what they actually wrote. Percentages as "
                                "numbers 0-100.", content, ReadOut, effort="low", max_tokens=6000)
    _use(d, usage, "read")
    if out.priceIntent not in ("none", "accept", "counter", "decline"):
        out.priceIntent = "none"
    return out


def _demo_dict(x: DemoIn | dict, source: str) -> dict:
    x = x.model_dump() if isinstance(x, BaseModel) else dict(x)
    g = None
    if x.get("female") is not None or x.get("male") is not None:
        g = {"female": float(x.get("female") or 0), "male": float(x.get("male") or 0)}
        if x.get("other"):
            g["other"] = float(x["other"])
    elif isinstance(x.get("gender"), dict):
        g = {k: float(v) for k, v in x["gender"].items() if v is not None}
    return {"source": source,
            "ageRanges": [{"range": str(a["range"]), "pct": float(a["pct"])} for a in x.get("ageRanges") or []],
            "gender": g,
            "topCountries": [{"code": str(a["code"]).upper()[:2], "pct": float(a["pct"])} for a in x.get("topCountries") or []],
            "topCities": [{"name": str(a["name"]), "pct": float(a["pct"])} for a in x.get("topCities") or []],
            "avgViews": float(x["avgViews"]) if x.get("avgViews") else None,
            "avgReach": float(x["avgReach"]) if x.get("avgReach") else None,
            "notes": x.get("notes") or ""}


def _useful(demo: dict | None) -> bool:
    return bool(demo and (demo.get("ageRanges") or demo.get("gender") or demo.get("topCountries") or demo.get("avgViews")))


def _breakdown(demo: dict | None) -> bool:
    """Real audience insights = at least one breakdown, not just a view count dropped in passing."""
    return bool(demo and (demo.get("ageRanges") or demo.get("gender") or demo.get("topCountries")))


def _match_context(c: dict, d: dict) -> str:
    return (f"CAMPAIGN AUDIENCE WANTED: {c['audience']}\nPRODUCT: {c['product']}\nLANGUAGE OF THE CREATOR: "
            f"{d['language']}\n\n" + _profile_text(d))


MATCH_SYSTEM = """You judge how well a creator's audience matches a brand campaign's target audience. Score
audienceMatch 0-100 as roughly the share of their viewers who are the people the campaign wants: multiply the share in
the target country/region by the share in the target age band, then adjust a little for gender/interest relevance.
Calibration: 90+ = almost everyone is the target; 70 = a clear majority; 50 = about half; 30 = mostly off-target.
Cite the actual numbers in the rationale. The hook is written in the creator's language, warm and concrete, using
their real numbers exactly (no rounding that changes them)."""


def _judge(d: dict, c: dict) -> MatchOut:
    demo = d["demographics"]
    content = _match_context(c, d) + "\n\nTHEIR AUDIENCE INSIGHTS (shared by the creator):\n" + \
        json.dumps({k: v for k, v in demo.items() if k != "source"}, ensure_ascii=False)
    out, usage = llm.structured(MODEL_PLANNER, MATCH_SYSTEM, content, MatchOut, effort="medium", max_tokens=8000)
    _use(d, usage, "valuation")
    out.audienceMatch = max(0, min(100, int(out.audienceMatch)))
    return out


def _estimate(d: dict, c: dict) -> EstimateOut:
    content = _match_context(c, d) + ("\n\nThe creator has NOT shared audience insights. Estimate their audience "
                                      "from the public signals above (country, language, content, past sponsors, "
                                      "views). Be conservative: when unsure, assume a broader audience. avgViews = "
                                      "the public average if given.")
    out, usage = llm.structured(MODEL_PLANNER, MATCH_SYSTEM, content, EstimateOut, effort="medium", max_tokens=8000)
    _use(d, usage, "estimate")
    out.audienceMatch = max(0, min(100, int(out.audienceMatch)))
    return out


def _check(text: str, allowed: set[float], must: float | None, no_money: bool) -> list[str]:
    bad = []
    for pat, what in BANNED:
        m = re.search(pat, text, re.I)
        if m:
            bad.append(f"mentions {what} ({m.group(0)!r}); remove it")
    amounts = _money_in_text(text)
    if no_money and [a for a in amounts if a not in allowed]:
        bad.append("contains a price, fee, budget or amount; this message must not name any amount")
    elif not no_money:
        if must is not None and must not in amounts:
            bad.append("the offer amount from MOVE is missing or written differently; write it exactly as given")
        extra = [a for a in amounts if a not in allowed]
        if extra:
            bad.append(f"names amounts that are not in MOVE ({', '.join(f'{a:g}' for a in extra)}); use only MOVE's amounts")
    if re.search(r"\*\*|^#+ |^\s*[-•]\s.*\n\s*[-•]\s.*\n\s*[-•]\s.*\n\s*[-•]\s", text, re.M):
        bad.append("uses markdown or a long bullet list; write plain short paragraphs")
    return bad


def _used_elsewhere(c: dict, d: dict, move: str) -> str:
    """Openings of what 'you' already wrote to OTHER creators in this campaign for the same kind of move, so this
    thread doesn't read like a template next to them."""
    seen = []
    for x in C.deals_of(c):
        if x["id"] == d["id"]:
            continue
        for m in x.get("messages") or []:
            if m["from"] == "agent" and m.get("move") == move:
                seen.append(" ".join(m["text"].split())[:220])
    if not seen:
        return ""
    return ("\n\nYOU ALREADY WROTE THESE TO OTHER CREATORS for the same step. Don't reuse their sentences, "
            "structure or phrasings; this one must read fresh:\n" + "\n".join(f"- {t}..." for t in seen[-6:]))


def _opener(text: str) -> str:
    w = re.findall(r"[\w']+", text.lower())
    return " ".join(w[:1])


def _write(d: dict, c: dict, move: str, brief: str, *, must: float | None, allowed: set[float],
           no_money: bool) -> tuple[WriteOut, list[str]]:
    me = f"YOU ({c['senderName']}, {c['brand']})"
    first = not any(m["from"] == "agent" for m in d["messages"])
    content = "\n\n".join([
        _campaign_text(c, d), _profile_text(d), f"LANGUAGE: {d['language']}", _thread(d, me),
        f"MOVE ({move}):\n{brief}" + _used_elsewhere(c, d, move),
        ("This is the FIRST message: include a short subject line." if first else
         "This is a reply in an existing thread: subject ''. Don't re-introduce yourself or the brand."),
        "Write the message now."])
    out, usage = llm.structured(MODEL_PLANNER, WRITER_SYSTEM, content, WriteOut, effort="medium", max_tokens=8000)
    _use(d, usage, f"write:{move}")
    prev = next((m["text"] for m in reversed(d["messages"]) if m["from"] == "agent"), None)

    def check(o: WriteOut) -> list[str]:
        b = _check(o.text + "\n" + o.subject, allowed, must, no_money)
        if prev and _opener(o.text) == _opener(prev):
            b.append(f"starts the same way as your previous message ({_opener(prev)!r}...); open differently, "
                     f"e.g. straight with the point")
        return b

    bad = check(out)
    guard: list[str] = []
    if bad:
        retry = content + "\n\nCORRECTION: your draft broke rules: " + "; ".join(bad) + ". Rewrite it.\n\nYOUR DRAFT:\n" + out.text
        out2, usage = llm.structured(MODEL_PLANNER, WRITER_SYSTEM, retry, WriteOut, effort="medium", max_tokens=8000)
        _use(d, usage, f"rewrite:{move}")
        bad2 = check(out2)
        out = out2
        guard = ["regenerated: " + "; ".join(bad)] + (["still: " + "; ".join(bad2)] if bad2 else [])
    return out, guard


def _send(d: dict, c: dict, move: str, brief: str, *, fee: float | None = None, must: float | None = None,
          extra_allowed: tuple = (), no_money: bool = False):
    """Write + append one agent message. fee = the offer this message puts on the table (terms)."""
    allowed = {float(x) for x in (*_creator_asks(d), *extra_allowed) if x}
    if fee:
        allowed.add(float(fee))
    out, g = _write(d, c, move, brief, must=must if must is not None else fee, allowed=allowed, no_money=no_money)
    first_subject = next((m.get("subject") for m in d["messages"] if m.get("subject")), None)
    subject = (out.subject or "").strip() if not first_subject else f"Re: {first_subject}"
    msg = {"id": storage.new_id("m"), "from": "agent", "subject": subject or f"{c['brand']} x {_handle(d)}",
           "text": out.text.strip(), "note": out.note.strip(), "move": move, "at": storage.now_iso()}
    if fee:
        msg["terms"] = _terms(c, d, fee)
        d["terms"] = msg["terms"]
        _neg(d)["offers"].append(float(fee))
    if g:
        msg["guard"] = g
    d["messages"].append(msg)
    return msg


# ======================================================================= decisions

def _L(d: dict, c: dict, x: float) -> str:
    return B.money_local(x, c["currency"], d["language"])


def _ask_ack(d: dict, c: dict, offer: float) -> str:
    asks = [a for a in _creator_asks(d) if a > offer]
    if not asks:
        return ""
    return (f"\nThey mentioned {_L(d, c, asks[-1])} for the package. Acknowledge it in passing, without apologising "
            f"or arguing, and say this is where you landed for this package.")


def _questions(read: ReadOut | None) -> str:
    if not read:
        return ""
    qs = list(read.questions) + [f"(they raised) {x}" for x in read.otherAsks]
    return ("\nAlso answer briefly what they asked/raised: " + " | ".join(qs)) if qs else ""


def _pick(options: list[str], d: dict, k: int) -> str:
    return options[(sum(map(ord, d["id"])) + k) % len(options)]


def _value_and_offer(d: dict, c: dict, read: ReadOut | None, source: str):
    """Valuation (LLM match + code numbers), then the first concrete offer (or stall / meet their ask)."""
    d["stage"] = "valuing"
    D.save(d)
    cur = c["currency"]
    if source == "creator":
        mo = _judge(d, c)
    else:
        mo = _estimate(d, c)
        d["demographics"] = _demo_dict(mo.demographics, "estimate")
    v = B.value(c, d, mo.audienceMatch, d["demographics"], _peers(c, d))
    d["valuation"] = {"audienceMatch": v["audienceMatch"], "expectedViews": v["expectedViews"],
                      "fairFee": v["fairFee"], "openingOffer": v["openingOffer"], "walkAway": v["walkAway"],
                      "rationale": list(mo.rationale) + [f"concern: {x}" for x in mo.concerns] + [
                          f"{v['videos']} videos x ~{B.kviews(v['expectedViews'])} on-target views at "
                          f"{B.money(v['targetCpm'], cur)}/1k → fair {B.money(v['fairFee'], cur)}",
                          f"walk-away set by {v['walkLimit']}"],
                      # additive
                      "source": v["source"], "confidence": v["confidence"], "rawViews": v["rawViews"],
                      "rawViewsBasis": v["rawViewsBasis"], "targetCpm": v["targetCpm"],
                      "typicalViews": v["typicalViews"], "fairRaw": v["fairRaw"], "walkLimit": v["walkLimit"],
                      "hook": mo.hook, "at": storage.now_iso()}
    d["limits"] = _limits(c, d)
    _note(d, "valuation", B.valuation_note(c, v, _handle(d)))
    _note(d, "budget", "Budget room for this deal: " + B.room_text(v["room"], cur) + ".")
    if v["noRoom"]:
        d["stage"] = "stalled"
        _note(d, "budget", f"Can't make {_handle(d)} an offer: room {B.money(v['room']['room'], cur)} is under the "
                           f"{B.money(c['feeRange'][0], cur)} floor. Stalled until budget frees up or settings change.")
        return
    opening, walk = v["openingOffer"], v["walkAway"]
    lad = [B.next_offer(d["valuation"], opening, k, None, cur)[0] for k in range(3)]
    if walk > opening:
        _note(d, "strategy", f"Opening at {B.money(opening, cur)} leaves {B.money(walk - opening, cur)} to concede in "
                             f"shrinking steps: {' → '.join(B.money(x, cur) for x in lad if x)}.")
    else:
        _note(d, "strategy", f"Opening at {B.money(opening, cur)} is also our limit: no room to concede.")
    asks = _creator_asks(d)
    if asks and asks[-1] <= opening:
        fee = max(float(c["feeRange"][0]), asks[-1])
        _note(d, "approval", f"{_handle(d)} asked {B.money(fee, cur)}, under our opening → approved as is.")
        _agree(d, c, fee, "meet", read)
        return
    data_line = (f"Personalise it with their audience data: use this (rephrase naturally, keep its numbers exact): "
                 f"\"{mo.hook}\", and say plainly that this is exactly who {c['brand']} is after. Thank them for "
                 f"sending the numbers." if source == "creator" else
                 f"They didn't share insights{' (or not yet)' if not (read and read.refusesData) else ''}; fine, "
                 f"don't push. Base it on what's public: {mo.hook or 'the kind of audience their content reaches'} "
                 f"(no precise stats). Don't explain how you got to the number. Say that if they send their insights "
                 f"later you're happy to look at it again.")
    first = not any(m["from"] == "agent" for m in d["messages"])
    if first:  # direct approach: the outreach IS the offer
        brief = (f"First message, direct approach. Introduce yourself and {c['brand']} in one line and what the product "
                 f"is (concrete, no hype). Say why them: one real thing from their recent videos. Then the concrete "
                 f"proposal: {', '.join(_deliverables(c, d))}, {c.get('usage')}, fee {_L(d, c, opening)} for the "
                 f"package. Confident, plain. Ask if it works for them or what they'd need. Do NOT ask for audience "
                 f"stats. 80-150 words.")
    else:
        brief = (f"Make your first concrete offer. {data_line}\nProposal: {', '.join(_deliverables(c, d))}, "
                 f"{c.get('usage')}" + (", Recast reuse with the royalty in CAMPAIGN" if c.get("allowRecast") else "")
                 + f", fee {_L(d, c, opening)} for the whole package. Never justify the number with a calculation "
                 f"or with their view counts." + _ask_ack(d, c, opening)
                 + _questions(read) + "\n70-140 words.")
    _send(d, c, "offer", brief, fee=opening)
    d["stage"] = "offer"


def _agree(d: dict, c: dict, fee: float, how: str, read: ReadOut | None):
    cur = c["currency"]
    if how == "meet":
        brief = (f"They asked for {_L(d, c, fee)}. You checked on your side and you can do it: confirm "
                 f"{_L(d, c, fee)} for the package ({', '.join(_deliverables(c, d))}, {c.get('usage')}). "
                 f"Next steps: you'll send the brief and the contract. Glad, not over the top." + _questions(read)
                 + " 30-90 words.")
    else:
        brief = (f"They accepted {_L(d, c, fee)}. Confirm the deal in a sentence ({', '.join(_deliverables(c, d))}, "
                 f"{c.get('usage')}, {_L(d, c, fee)}). Next steps: you'll send the brief and the contract (no dates "
                 f"unless they gave some). Glad, not over the top." + _questions(read) + " 30-80 words.")
    _send(d, c, "confirm" if how != "meet" else "meet", brief, fee=fee)
    d["stage"], d["status"] = "agreed", "agreed"
    t = d["terms"]
    d["license"] = {"creator": d["creator"], "brand": d["brand"], "terms": t, "signedAt": storage.now_iso(),
                    "approvals": [f"{d['brand']} approves the script and final cut before publishing",
                                  f"Usage: {c.get('usage')}"]
                    + ([D.APPROVALS, f"Every recast pays the creator a {t['royaltyPct']:g}% royalty"]
                       if t.get("recastReuse") else [])
                    + ["Draft: not binding until both parties sign the contract"]}
    v = d.get("valuation") or {}
    sp = B.spend(c, _peers(c, d))
    videos = int(d.get("videos") or c["videosPerCreator"])
    views = (v.get("rawViews") or 0) * videos
    _note(d, "budget", f"Signed {_handle(d)} at {B.money(fee, cur)} for {videos} videos "
                       f"({B.money(fee / videos, cur)}/video" + (f", ~{B.kviews(views)} projected views, CPM "
                       f"{B.money(fee / views * 1000, cur)}" if views else "") + f"). Campaign now: "
                       f"{B.money(sp['agreed'], cur)} signed ({sp['agreedCreators']}/{c['creatorsTarget']} creators), "
                       f"{B.money(sp['remaining'], cur)} not committed.")


def _close(d: dict, c: dict, why: str, read: ReadOut | None):
    ask = _creator_asks(d)[-1] if _creator_asks(d) else None
    if why == "declined":
        brief = "They turned it down. Close warmly and briefly: thank them, no hard feelings, you'd love to work " \
                "together on a future campaign. No new offer, no amounts. 25-70 words."
    else:
        brief = (f"They still want {_L(d, c, ask)} and you can't get there. Close warmly and briefly: thank them, say "
                 f"you get it, no hard feelings, you'd love to work together on a future campaign. Don't make a new "
                 f"offer. 25-70 words.")
    _send(d, c, "close", brief, no_money=False, must=None, extra_allowed=tuple(_neg(d)["offers"]))
    d["stage"], d["status"] = "declined", "walked"
    _note(d, "strategy", f"Closed with {_handle(d)}: " + ("they declined." if why == "declined" else
                         f"they want {B.money(ask, c['currency'])}, we're at our limit of "
                         f"{B.money(_offer(d), c['currency'])}. Budget stays free for the next creator."))


def _recheck_walk(d: dict, c: dict):
    """Budget moves while we negotiate (others sign, settings change): refresh this deal's walk-away first."""
    v = d["valuation"]
    cur = c["currency"]
    r = B.room(c, _peers(c, d), d["id"])
    walk, limit = B.walk_away(c, v.get("fairRaw") or v["fairFee"], r, floor_at=_offer(d))
    if walk != v["walkAway"]:
        _note(d, "budget", f"Re-checked the walk-away for {_handle(d)}: {B.money(v['walkAway'], cur)} → "
                           f"{B.money(walk, cur)} (now set by {limit}; {B.room_text(r, cur)}).")
        v["walkAway"], v["walkLimit"] = walk, limit
        d["limits"] = _limits(c, d)
    return r


def _negotiate(d: dict, c: dict, read: ReadOut):
    cur = c["currency"]
    neg = _neg(d)
    offer = _offer(d)
    ask = read.askFee if read.priceIntent in ("counter", "accept") and read.askFee else None
    if read.priceIntent == "accept" and (ask is None or abs(ask - offer) < 1):
        _note(d, "strategy", f"{_handle(d)} accepted {B.money(offer, cur)}.")
        _agree(d, c, offer, "accept", read)
        return
    if ask is not None and ask <= offer:
        _note(d, "approval", f"{_handle(d)} asked {B.money(ask, cur)}, not above our offer → approved as is.")
        _agree(d, c, ask, "meet", read)
        return
    if read.priceIntent == "counter" and ask is None:
        if neg["vague"] == 0:
            neg["vague"] += 1
            _send(d, c, "ask_number", f"They pushed back on {_L(d, c, offer)} without naming a figure. Don't move. "
                                      f"Ask lightly what number they had in mind for the package." + _questions(read)
                  + " 25-60 words.", must=None, extra_allowed=(offer,))
            d["stage"] = "negotiating"
            return
        ask = offer * 1.3  # second vague push: treat as a normal counter
    if read.priceIntent == "none":
        _send(d, c, "answer", f"They didn't counter the fee. Answer what they asked using only facts in CAMPAIGN; the "
                              f"proposal stays {_L(d, c, offer)}." + _questions(read) + " 30-90 words.",
              must=None, extra_allowed=(offer,))
        d["stage"] = "negotiating"
        return
    # counter with a number above our offer
    r = _recheck_walk(d, c)
    v = d["valuation"]
    nxt, kind = B.next_offer(v, offer, neg["raises"], ask, cur)
    if kind == "hold":
        neg["holds"] += 1
        if neg["holds"] >= 2:
            _close(d, c, "gap", read)
            return
        _note(d, "strategy", f"{_handle(d)} still at {B.money(ask, cur)}, {B.money(ask - v['walkAway'], cur)} over our "
                             f"walk-away {B.money(v['walkAway'], cur)}. Holding at {B.money(offer, cur)}; not asking "
                             f"for more headroom.")
        _send(d, c, "hold", f"They still want {_L(d, c, ask)}; you're already at your limit ({_L(d, c, offer)}). Don't "
                            f"move on money. Say honestly that {_L(d, c, offer)} is as far as you can go this time, "
                            f"show you get where they're coming from, and if natural offer ONE non-money thing "
                            f"(flexible posting dates, full creative freedom on the concept, or a box of {c['brand']} "
                            f"products). Keep the door open." + _questions(read) + " 40-90 words.", fee=offer)
        d["stage"] = "negotiating"
        return
    delta = nxt - offer
    after = f"after {r['nAgreed']} signed" if r["nAgreed"] else "with nothing signed yet"
    if kind == "meet":
        _note(d, "approval", f"Asked for +{B.money(delta, cur)} for {_handle(d)} to meet their {B.money(ask, cur)} → "
                             f"approved (walk-away {B.money(v['walkAway'], cur)}; budget room {after}: "
                             f"{B.money(r['room'], cur)}).")
        _agree(d, c, ask, "meet", read)
        return
    neg["raises"] += 1
    if kind == "final":
        _note(d, "approval", f"Asked for the last +{B.money(delta, cur)} for {_handle(d)} (they countered at "
                             f"{B.money(ask, cur)}) → approved up to {B.money(nxt, cur)}. That's the ceiling for "
                             f"this creator ({v.get('walkLimit')}); budget room {after}: {B.money(r['room'], cur)}.")
        brief = (f"They countered at {_L(d, c, ask)}. Framing: {_pick(FINAL_HINTS, d, neg['raises'])}. You went back "
                 f"once more and got to {_L(d, c, nxt)} (from {_L(d, c, offer)}). Make it clear, warmly and plainly, "
                 f"that this is as far as you can go. Ask if you can lock it in." + _questions(read) + " 40-100 words.")
    else:
        _note(d, "approval", f"Asked for +{B.money(delta, cur)} headroom for {_handle(d)} (they countered at "
                             f"{B.money(ask, cur)}) → approved up to {B.money(nxt, cur)}. Budget room {after}: "
                             f"{B.money(r['room'], cur)}.")
        brief = (f"They countered at {_L(d, c, ask)}. Framing: {_pick(RAISE_HINTS, d, neg['raises'])}. New fee "
                 f"{_L(d, c, nxt)} for the package (up from {_L(d, c, offer)}). Don't say it's final, don't do any "
                 f"split-the-difference maths. Restate the package in a few words." + _questions(read)
                 + " 40-100 words.")
    _send(d, c, kind, brief, fee=nxt, extra_allowed=(offer,))
    d["stage"] = "negotiating"


def _agent_turn(d: dict, c: dict, read: ReadOut | None = None):
    """Answer the creator's latest message."""
    last = d["messages"][-1]
    if read is None:
        read = _read(d, c, last["text"])
        last["read"] = read.model_dump()
    neg = _neg(d)
    if read.askFee and read.priceIntent in ("counter", "accept", "none") and read.askFee not in neg["asks"]:
        neg["asks"].append(float(read.askFee))
    if read.sharedData and read.demographics and _breakdown(_demo_dict(read.demographics, "creator")):
        new = _demo_dict(read.demographics, "creator")
        if not d.get("demographics") or d["demographics"].get("source") != "creator":
            d["demographics"] = new
            if d.get("valuation"):  # they shared data after we valued them on an estimate: re-value, keep the offer
                _revalue(d, c)
    if sum(1 for m in d["messages"] if m["from"] == "agent") >= MAX_AGENT_MESSAGES:
        d["stage"] = "stalled"
        _note(d, "strategy", "Thread is long with no agreement; stalled for a human to decide.")
        return
    if read.priceIntent == "decline":
        _close(d, c, "declined", read)
        return
    if not _offer(d):  # no number on the table yet: get data, value, offer
        demo = d.get("demographics") or {}
        if demo.get("source") == "creator":
            _value_and_offer(d, c, read, "creator")
        elif demo.get("source") == "estimate":  # valued before on an estimate but stalled on budget
            _value_and_offer(d, c, read, "estimate")
        elif read.refusesData or neg["nudges"] >= 1:
            if read.refusesData:
                _note(d, "strategy", f"{_handle(d)} won't share insights before a number: valuing from public stats "
                                     f"(lower confidence, {int(B.ESTIMATE_CONFIDENCE * 100)}% weight on views).")
            _value_and_offer(d, c, read, "estimate")
        else:
            neg["nudges"] += 1
            _send(d, c, "nudge_data",
                  "They replied without sharing audience data. Answer what they asked, briefly and honestly. If they "
                  "asked about budget or rate: say you'd rather make them a number that's actually based on their "
                  "audience than throw out a generic rate, and you'll come back with a concrete figure as soon as you "
                  "have the stats. Then ask again, lightly, for the same audience numbers (age, women/men, top "
                  "countries and cities, average views); screenshots are fine. No amounts." + _questions(read)
                  + " 40-100 words.", no_money=True)
            d["stage"] = "awaiting_data"
        return
    _negotiate(d, c, read)


def _revalue(d: dict, c: dict):
    cur = c["currency"]
    old = dict(d["valuation"])
    mo = _judge(d, c)
    v = B.value(c, d, mo.audienceMatch, d["demographics"], _peers(c, d))
    walk = max(v["walkAway"], _offer(d))
    d["valuation"].update({"audienceMatch": v["audienceMatch"], "expectedViews": v["expectedViews"],
                           "fairFee": v["fairFee"], "walkAway": walk, "fairRaw": v["fairRaw"],
                           "source": "creator", "confidence": 1.0, "rawViews": v["rawViews"],
                           "rawViewsBasis": v["rawViewsBasis"], "walkLimit": v["walkLimit"], "hook": mo.hook,
                           "rationale": list(mo.rationale) + [f"concern: {x}" for x in mo.concerns]})
    d["limits"] = _limits(c, d)
    _note(d, "valuation", f"Re-valued {_handle(d)} with their own insights: match {old['audienceMatch']}% → "
                          f"{v['audienceMatch']}%, fair {B.money(old['fairFee'], cur)} → {B.money(v['fairFee'], cur)}, "
                          f"walk-away {B.money(old['walkAway'], cur)} → {B.money(walk, cur)}.")


# ======================================================================= simulated creator

def _sim(d: dict, c: dict, persona: str | None = None) -> dict:
    s = d.get("_sim")
    if not s or (persona in PERSONAS and s.get("persona") != persona):
        rnd = random.Random(d["id"])
        p = d.get("profile") or {}
        pers = persona if persona in PERSONAS else rnd.choice(list(PERSONAS))
        rv = float(p.get("avgViews") or (p.get("followers") or 300_000) * 0.08)
        cpm = MARKET_CPM.get(str(p.get("country") or "").upper(), 12.0)  # in EUR
        if c["currency"] == "USD" and not p.get("country"):
            cpm = MARKET_CPM["US"]
        market = rv / 1000 * int(d.get("videos") or c["videosPerCreator"]) * cpm * FX.get(c["currency"], 1.0)
        market *= rnd.uniform(0.85, 1.2)
        s = {"persona": pers, "market": round(market), "floor": B.nice(market * PERSONA_FLOOR[pers], c["currency"]),
             "anchor": B.nice(market * PERSONA_ANCHOR[pers], c["currency"]), "lastAsk": None, "askedFirst": False,
             "triedFloor": False, "counters": 0, "extra": None}
        d["_sim"] = s
    if persona and persona not in PERSONAS:
        s["extra"] = persona
    return s


def _sim_decide(d: dict, c: dict, s: dict) -> tuple[str, str]:
    """(intent, instruction) for the simulated creator's next reply. Code decides, Sonnet only writes."""
    cur = c["currency"]
    p = d.get("profile") or {}
    L = lambda x: _L(d, c, x)  # noqa: E731
    videos = int(d.get("videos") or c["videosPerCreator"])
    pers = s["persona"]
    if not _offer(d):  # no number from the brand yet (discovery)
        if pers == "tough":
            s["lastAsk"] = s["anchor"]
            return "refuse_data", (f"Politely decline to send insights before seeing a concrete offer (you only share "
                                   f"stats once there's a real proposal). State your rate for the {videos}-video "
                                   f"package: {L(s['anchor'])}.")
        if pers == "reluctant_data" and not s["askedFirst"]:
            s["askedFirst"] = True
            return "question", ("Don't share stats yet. Ask, a bit warily, what budget they have in mind and what "
                                "exactly they'd need from you before you go pull the numbers.")
        share = (f"Share your audience insights as if copied from your {p.get('platform')} analytics (or describe "
                 f"the screenshot you attach): age split in brackets (18-24, 25-34, 35-44, 45+) with %, women/men %, "
                 f"top 3 countries with %, " + ("" if pers == "busy" else "top 2-3 cities with %, ") +
                 f"average views per video over the last 30 days. Realistic for a {p.get('country') or ''} creator in "
                 f"{', '.join(p.get('tags') or ['lifestyle'])}; our earlier guess was '{p.get('audienceEst')}' "
                 f"(you may differ). Average views within ±25% of {int(p.get('avgViews') or 50000):,}. "
                 f"Each group sums to ~100.")
        if pers == "busy":
            share += " Terse, like a quick list typed on the phone."
        if pers == "high_anchor":
            s["lastAsk"] = s["anchor"]
            share += f" Also state your rate for the {videos}-video package: {L(s['anchor'])}."
        return "share_data", share
    offer = _offer(d)
    last_move = next((m.get("move") for m in reversed(d["messages"]) if m["from"] == "agent"), None)
    step = B.step(cur, offer)
    if offer >= s["floor"]:
        if pers == "fast_yes" or last_move in ("final", "hold") or s["counters"] >= 1 or offer >= s["floor"] * 1.15:
            return "accept", f"Accept their offer of {L(offer)} clearly (restate the amount) and ask about next steps."
    elif last_move in ("final", "hold"):
        if offer >= s["floor"] * 0.92:
            return "accept", (f"Accept {L(offer)}, a bit reluctantly (it's under what you usually charge, but you like "
                              f"the product). Restate the amount. Ask about next steps.")
        if last_move == "hold" or s["triedFloor"]:
            return "decline", (f"Decline politely: {L(offer)} is too far from what you charge. Leave the door open for "
                               f"a future collab.")
        s["triedFloor"], s["lastAsk"] = True, s["floor"]
        s["counters"] += 1
        return "counter", f"Tell them the lowest you can go for the package is {L(s['floor'])}. Firm but friendly."
    last = s["lastAsk"]
    ask = s["anchor"] if last is None else max(s["floor"], B.nice(last - (last - offer) * random.Random(
        d["id"] + str(s["counters"])).uniform(0.3, 0.5), cur))
    ask = max(ask, offer + step)
    s["lastAsk"] = ask
    s["counters"] += 1
    return "counter", (f"Counter at {L(ask)} for the whole package. Justify it briefly in your own way (engagement, "
                       f"production time, what similar brands paid). You may raise one practical point (posting "
                       f"dates, how long they can use the content). Don't accept their number.")


def _simulate_reply(d: dict, c: dict, persona: str | None):
    s = _sim(d, c, persona)
    intent, instruction = _sim_decide(d, c, s)
    p = d.get("profile") or {}
    content = "\n\n".join([
        f"YOU ARE: {d['creator']}, {p.get('platform')} creator" + (f", {int(p['followers']):,} followers" if
                                                                   p.get("followers") else "")
        + (f", ~{int(p['avgViews']):,} average views" if p.get("avgViews") else "")
        + f". Content: {', '.join(p.get('tags') or [])}. Country: {p.get('country') or '?'}.",
        "Recent videos: " + "; ".join(repr(x["title"]) for x in (p.get("recent") or [])[:5]),
        f"PERSONALITY: {PERSONAS[s['persona']]}" + (f" Also: {s['extra']}" if s.get("extra") else ""),
        f"LANGUAGE: the brand writes in {d['language']}; reply in it."
        + (" Romanian creators often type casually, sometimes without diacritics." if d["language"] == "Romanian" else ""),
        _thread(d, f"BRAND ({c['senderName']})").replace("CREATOR:", "YOU:"),
        f"YOUR DECISION FOR THIS REPLY ({intent}): {instruction}",
        "Write your reply now."])
    out, usage = llm.structured(MODEL_VISION, SIM_SYSTEM, content, SimOut, effort="low", max_tokens=4000)
    _use(d, usage, "simulate")
    d["messages"].append({"id": storage.new_id("m"), "from": "creator", "text": out.text.strip(), "simulated": True,
                          "intent": intent, "persona": s["persona"], "at": storage.now_iso()})


# ======================================================================= public API

def _campaign_for(d: dict) -> dict:
    c = C.get(d["campaignId"])
    if c["status"] in ("paused", "done"):
        raise D.DealError(409, f"campaign is {c['status']}: resume it (PATCH status=running) to continue")
    return c


def _open(deal_id: str) -> dict:
    d = D.load(deal_id)
    if not d:
        raise D.DealError(404, f"deal '{deal_id}' not found")
    if d["status"] != "open":
        raise D.DealError(409, f"deal is closed (status={d['status']}, stage={d.get('stage')})")
    return d


def create_deal(cid: str, body: dict) -> dict:
    c = C.get(cid)
    if c["status"] in ("paused", "done"):
        raise D.DealError(409, f"campaign is {c['status']}")
    profile = _profile(body)
    creator = (body.get("creator") or "").strip()
    if not creator:
        name, h = profile.get("name"), profile.get("handle")
        creator = f"{name} ({h})" if name and h and name.lstrip("@").lower() != h.lstrip("@").lower() else (h or name or "")
    if not creator:
        raise D.DealError(400, "creator (or handle) is required")
    for x in C.deals_of(c):
        if profile.get("handle") and (x.get("profile") or {}).get("handle", "").lower() == profile["handle"].lower():
            raise D.DealError(409, f"{profile['handle']} already has a deal in this campaign ({x['id']})")
    d = {"id": storage.new_id("d"), "createdAt": storage.now_iso(), "campaignId": cid, "scanId": body.get("scanId"),
         "creator": creator, "brand": c["brand"], "brief": c["product"], "profile": profile,
         "videos": int(body.get("videos") or c["videosPerCreator"]), "status": "open", "stage": "outreach",
         "demographics": None, "valuation": None, "internal": [], "messages": [], "license": None}
    d["language"] = _language(c, profile)
    d["terms"] = {**_terms(c, d, 0), "fee": 0}
    d["limits"] = _limits(c, d)
    with _lock(d["id"]):
        if c["approach"] == "direct":
            _note(d, "strategy", "Direct approach: price from public stats, fee in the first message.")
            _value_and_offer(d, c, None, "estimate")
        else:
            _send(d, c, "outreach", (
                f"First message, discovery approach. Shape: {_pick(OUTREACH_SHAPES, d, 0)} Introduce yourself and {c['brand']} in one line and what the "
                f"product is (from PRODUCT: concrete, no hype). Say why them: one real thing from their recent videos. "
                f"Say you're putting together a small group of creators for this, {', '.join(_deliverables(c, d))} "
                f"each. Do NOT mention any price, fee, budget or range. Ask them casually for a quick look at their "
                f"audience before you put a proposal together: age split, women/men, top countries and cities, "
                f"average views on recent videos (in your own words, not like a form); screenshots are fine. Say why, "
                f"in a few words: you want to make them an offer that fits their audience rather than a generic "
                f"rate. "
                f"70-140 words."), no_money=True)
            d["stage"] = "awaiting_data"
            _note(d, "strategy", f"Discovery approach: no price yet, asked {_handle(d)} for audience insights.")
        D.save(d)
    C.attach_deal(cid, d["id"])
    return d


def demographics(deal_id: str, body: dict) -> dict:
    with _lock(deal_id):
        d = _open(deal_id)
        c = _campaign_for(d)
        demo = _demo_dict(body, body.get("source") if body.get("source") in ("creator", "estimate") else "creator")
        if not _useful(demo):
            raise D.DealError(400, "demographics need at least one of ageRanges, gender, topCountries, avgViews")
        d["demographics"] = demo
        bits = []
        if demo["ageRanges"]:
            bits.append("age " + ", ".join(f"{a['range']} {a['pct']:g}%" for a in demo["ageRanges"]))
        if demo["gender"]:
            bits.append(f"women {demo['gender'].get('female', 0):g}% / men {demo['gender'].get('male', 0):g}%")
        if demo["topCountries"]:
            bits.append("countries " + ", ".join(f"{a['code']} {a['pct']:g}%" for a in demo["topCountries"]))
        if demo["topCities"]:
            bits.append("cities " + ", ".join(f"{a['name']} {a['pct']:g}%" for a in demo["topCities"]))
        if demo["avgViews"]:
            bits.append(f"avg views {int(demo['avgViews']):,}")
        d["messages"].append({"id": storage.new_id("m"), "from": "creator", "kind": "data", "at": storage.now_iso(),
                              "text": "[Audience insights shared: " + "; ".join(bits) + "]"})
        if d.get("valuation"):
            _revalue(d, c)
        else:
            _value_and_offer(d, c, None, "creator")
        return D.save(d)


def reply(deal_id: str, text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise D.DealError(400, "text is required")
    with _lock(deal_id):
        d = _open(deal_id)
        c = _campaign_for(d)
        d["messages"].append({"id": storage.new_id("m"), "from": "creator", "text": text, "at": storage.now_iso()})
        D.save(d)
        _agent_turn(d, c)
        return D.save(d)


def simulate(deal_id: str, persona: str | None = None) -> dict:
    with _lock(deal_id):
        d = _open(deal_id)
        c = _campaign_for(d)
        if not d["messages"]:  # direct deal stalled on budget before the first message: try again
            _value_and_offer(d, c, None, "estimate")
            return D.save(d)
        if d["messages"][-1]["from"] == "agent":
            _simulate_reply(d, c, persona)
            D.save(d)
        _agent_turn(d, c)  # also resumes a turn that failed or stalled after the creator's message
        return D.save(d)


def recap(c: dict, old: dict, summary: str):
    """Campaign settings changed: refresh every open deal's walk-away (and videos for deals not yet valued)."""
    cur = c["currency"]
    for d0 in sorted(C.deals_of(c), key=lambda x: x.get("createdAt", "")):
        if d0.get("status") != "open":
            continue
        with _lock(d0["id"]):
            d = D.load(d0["id"])
            if not d or d.get("status") != "open":
                continue
            if not d.get("valuation"):
                if old.get("videosPerCreator") != c["videosPerCreator"] and d.get("videos") == old.get("videosPerCreator"):
                    d["videos"] = c["videosPerCreator"]
                    _note(d, "budget", f"Settings changed ({summary}): package is now {d['videos']} videos.")
                    d["limits"] = _limits(c, d)
                    D.save(d)
                continue
            v = d["valuation"]
            peers = _peers(c, d)
            cpm = round(B.target_cpm(c, B.typical_views(c, peers)), 2)
            if v.get("targetCpm") and abs(cpm - v["targetCpm"]) > 0.005:
                k = cpm / v["targetCpm"]
                old_fair = v["fairFee"]
                v["fairRaw"] = round((v.get("fairRaw") or v["fairFee"]) * k, 2)
                v["fairFee"] = max(float(c["feeRange"][0]), B.nice(v["fairRaw"], cur))
                _note(d, "valuation", f"Settings changed ({summary}): target {B.money(v['targetCpm'], cur)} → "
                                      f"{B.money(cpm, cur)} per 1k on-target views, so {_handle(d)} is now worth "
                                      f"{B.money(old_fair, cur)} → {B.money(v['fairFee'], cur)}.")
                v["targetCpm"] = cpm
            r = B.room(c, peers, d["id"])
            walk, limit = B.walk_away(c, v.get("fairRaw") or v["fairFee"], r, floor_at=_offer(d))
            if walk == v["walkAway"]:
                _note(d, "budget", f"Settings changed ({summary}): walk-away for {_handle(d)} stays "
                                   f"{B.money(walk, cur)} ({B.room_text(r, cur)}).")
            else:
                txt = (f"Settings changed ({summary}): walk-away for {_handle(d)} {B.money(v['walkAway'], cur)} → "
                       f"{B.money(walk, cur)} (set by {limit}; {B.room_text(r, cur)}).")
                if limit == "the offer already on the table":
                    txt += f" We honour the {B.money(_offer(d), cur)} already offered but won't go higher."
                _note(d, "budget", txt)
                v["walkAway"], v["walkLimit"] = walk, limit
            if d.get("stage") == "stalled" and walk >= c["feeRange"][0] and not _offer(d):
                d["stage"] = "valuing"
                _note(d, "budget", "Room is back above the floor: the next turn will make an offer.")
            d["limits"] = _limits(c, d)
            D.save(d)
