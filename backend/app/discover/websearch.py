"""TikTok / Instagram candidates via Claude + the Anthropic web search server tool (used when APIFY_TOKEN is
missing). Claude only proposes handles; a handle is kept only if it literally appears in the search results /
fetched pages / citations of that same response (so nothing is invented), and the pipeline then verifies it
against the platform itself."""
import json
import re

from .. import llm
from . import common as C

TOOLS = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 6}]

SYSTEM = """You find REAL social media creator accounts using web search. Search articles, rankings, agency rosters,
news and lists (e.g. "top TikTokeri români food", "influenceri culinari România TikTok") and the platform pages
themselves. Only report handles you actually saw written in a search result or page (never guess or construct a
handle from a person's name). Prefer active creators who post in the requested language and country.
Final answer: ONLY a JSON array inside a ```json fenced block, each item:
{"platform": "tiktok"|"instagram", "handle": "exact handle without @", "name": "display name",
 "sourceUrl": "the page where you saw it", "note": "why they fit, max 12 words, no numbers"}"""


def _corpus(blocks) -> str:
    """Everything the search tool returned (urls, titles, page text, citations) as one lowercase string."""
    parts = []
    for b in blocks:
        t = getattr(b, "type", "")
        if t == "text":
            for c in getattr(b, "citations", None) or []:
                parts.append(f"{getattr(c, 'url', '')} {getattr(c, 'title', '')} {getattr(c, 'cited_text', '')}")
        else:
            try:
                parts.append(json.dumps(b.model_dump(mode="json"), ensure_ascii=False))
            except Exception:  # noqa: BLE001
                parts.append(str(b))
    return "\n".join(parts).lower()


def find_handles(query: dict, plan_queries: dict[str, list[str]], platforms: list[str], want: int = 25,
                 log=lambda s: None) -> tuple[list[dict], int, dict]:
    """Returns (hits, searches_used, usage). hits: [{platform, handle, name, sourceUrl, note}] (all seen in results)."""
    plats = [p for p in platforms if p in ("tiktok", "instagram")]
    if not plats:
        return [], 0, {}
    ideas = "\n".join(f"- {p}: " + "; ".join(plan_queries.get(p, [])[:6]) for p in plats)
    user = (f"Find up to {want} creator accounts on {', '.join(plats)} for this brief.\n"
            f"Product/brand: {query.get('product')}\nAudience: {query.get('audience')}\n"
            f"Country: {query.get('country')}  Languages: {', '.join(query.get('languages') or [])}\n"
            f"Follower range wanted: {query.get('followers')}\nAvoid: {', '.join(query.get('exclude') or []) or '-'}\n"
            f"Search ideas:\n{ideas}\n"
            "Return a mix of mid-size and larger creators. JSON only at the end.")
    messages = [{"role": "user", "content": user}]
    blocks_all = []
    resp = None
    for _ in range(4):  # pause_turn resumes
        with llm.client().beta.messages.stream(
            model=C.MODEL_WEB, max_tokens=16000, system=SYSTEM, messages=messages, tools=TOOLS,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        ) as s:
            resp = s.get_final_message()
        blocks_all.extend(resp.content)
        if resp.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": resp.content})
    if resp is None or resp.stop_reason == "refusal":
        return [], 0, {}
    usage = {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens,
             "cache_read": resp.usage.cache_read_input_tokens or 0}
    used = 0
    try:
        used = int(getattr(getattr(resp.usage, "server_tool_use", None), "web_search_requests", 0) or 0)
    except (TypeError, ValueError):
        pass
    text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
    m = re.findall(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.S) or re.findall(r"(\[\s*\{.*\}\s*\])", text, re.S)
    try:
        items = json.loads(m[-1]) if m else []
    except json.JSONDecodeError:
        items = []
    corpus = _corpus(blocks_all)
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        plat = it.get("platform")
        h = str(it.get("handle") or "").strip().lstrip("@").strip("/")
        if plat not in plats or not re.fullmatch(r"[A-Za-z0-9_.]{2,30}", h) or (plat, h.lower()) in seen:
            continue
        if h.lower() not in corpus:
            log(f"web: dropped @{h} ({plat}): not present in the search results")
            continue
        seen.add((plat, h.lower()))
        out.append({"platform": plat, "handle": h, "name": it.get("name") or h,
                    "sourceUrl": it.get("sourceUrl"), "note": (it.get("note") or "")[:120]})
    return out, used, usage
