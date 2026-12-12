"""Director: Claude Opus turns a chat request into an Edit Plan (PlanItem[]).

Code-side guarantees on top of the model:
- momentIds exist; `original` is the verbatim transcript text of the moment;
- every newLine fits the original duration within ±10% (estimated from the creator's syllables/sec);
  one automatic repair round if not;
- new risky items start disabled; `simulated` is never set."""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import llm, storage
from .config import MODEL_PLANNER
from .models import ChatMessage, PlanItem, clean

Method = Literal["static", "planar", "text", "voice", "lipsync", "ai-video"]


class DItem(BaseModel):
    id: str = Field(description="stable id: keep ids of items carried over from the current plan; new ones 'p<n>'")
    momentId: str
    change: str = Field(description="one human sentence: what changes in this moment (English)")
    newLine: str = Field(description="speech/cta only: the new spoken text, creator's language & tone. '' otherwise")
    asset_kind: Literal["none", "attach", "generate"]
    asset_label: str = Field(description="what asset is needed, e.g. 'Kaufland K-Classic dessert range hero still'")
    asset_id: str = Field(description="id of an attached asset from ASSETS if one fits, else ''")
    methods: list[Method]
    difficulty: Literal["easy", "ok", "risky"]
    enabled: bool


class DOut(BaseModel):
    reply: str = Field(description="short chat reply to the user (English unless they write otherwise), 1-4 sentences")
    log: list[str] = Field(description="3-5 short machine-style lines of what you did, e.g. 'map: 4 moments linked to sponsor'")
    clarify: bool = Field(description="true only if you must ask a question before planning")
    plan: list[DItem] = Field(description="the COMPLETE updated plan (carry over previous items unless changed/removed)")


SYSTEM = """You are the Director of Recast. The user (a marketer or the creator) asks for changes to a sponsored
video; you turn the request into an EDIT PLAN over the analyzed promo moments. The render engine executes the plan:
static plate swap, planar track, text re-render, voice (cloned creator voice) + lip sync, AI video edit.

RULES
1. Map the request to the right moments (by lane, time, links). Respect scope: if the user limits time ("only
   0:05-0:09") or lanes ("keep the voice"), touch nothing else. Never plan changes to non-brand content (e.g. a
   non-brand call to action) unless explicitly asked.
2. Keep linked lanes consistent: when the sponsor/product changes, change every linked moment (product <-> logo <->
   spoken sponsor lines <-> sponsor CTA) unless the user excludes some.
3. Spoken rewrites (speech/cta moments): newLine replaces the WHOLE moment's speech (the 'text' shown for that moment).
   Write it in the creator's language and tone (casual, his catch-phrases, same person/addressing), unless the user
   asks for another language. It MUST be speakable in the same duration at his own pace: match the original
   syllable count within ±10% (targets are given per moment). Keep untouched words identical (only swap what must
   change, e.g. just the brand name): a minimal edit is re-voiced word-for-word and is invisible. When the line
   really changes, it must connect with what he says right before and after (said_before / said_after): grammar,
   tone, connectors ("Așa că", "Și"), no repeated words across the join. Use the correct sponsor name even if ASR
   mis-heard it.
4. Methods/difficulty per moment come from the Promo Map; copy them unless the request changes the approach
   (e.g. 'voice only' -> drop lipsync). Handheld/deforming product swaps are risky: include them but set
   enabled=false and say why in the reply. Everything else enabled=true.
5. Assets: visual swaps need an asset. If the user attached assets (ASSETS list, 'attached this turn'), use them
   (asset_kind='attach', asset_id). Otherwise asset_kind='generate' with a precise label of what to generate.
   Speech items need no asset (voice is generated from newLine) -> asset_kind='none'.
6. Ask a clarifying question (clarify=true, plan = current plan unchanged) ONLY when the request is impossible to plan
   without it (e.g. 'swap the sponsor' with no target brand AND no attached asset). If a reasonable default exists,
   plan it and mention the assumption in the reply.
7. Out of scope requests (change clothes, add people, re-stage the scene): say so briefly, plan nothing for them.
8. reply: 1-3 sentences, concise, confident, no fluff. log: 3-5 terse machine-style lines (e.g. 'map: sponsor -> 4 linked moments',
   'rewrite: sponsor-thanks 31 syl (target 30 ±3)', 'risk: chips-bag ai-video -> disabled')."""


def _syll(text: str) -> int:
    """Vowel-group syllable estimate; English silent final -e handled when the text looks English."""
    from .voice import language_code
    en = language_code({}, text) == "en"
    n = 0
    for w in re.findall(r"[^\W\d_]+", text.lower()):
        k = len(re.findall(r"[aeiouăâîyàáèéìíòóùúäöüæøå]+", w))
        if en and k > 1 and w.endswith("e") and not w.endswith(("le", "ee")):
            k -= 1
        n += max(1, k) if k else 0
    return n


def moment_text(p: dict, m: dict) -> str:
    lines = [l for l in p.get("transcript", []) if l["end"] > m["start"] + 0.05 and l["start"] < m["end"] - 0.05]
    return " ".join(l["text"] for l in lines)


def _context(p: dict, plan: list, assets: list, history: list, attached: list[str]) -> str:
    out = [f"PROJECT {p['id']}: {p['title']} by {p.get('creator') or '?'} ({p['duration']:.1f}s)",
           "PITCH: " + json.dumps(p["pitch"], ensure_ascii=False), "", "MOMENTS:"]
    for m in p["moments"]:
        row = {k: m[k] for k in ("id", "lane", "start", "end", "title", "detail", "methods", "difficulty") if k in m}
        if m.get("links"):
            row["links"] = m["links"]
        if m.get("boxes"):
            row["boxes"] = [b["label"] for b in m["boxes"]]
        if m["lane"] in ("speech", "cta"):
            txt = moment_text(p, m)
            dur = m["end"] - m["start"]
            syl = _syll(txt)
            row["text"] = txt
            from .voice import stitch_context
            row["said_before"], row["said_after"] = stitch_context(p, m)
            row["target"] = f"{dur:.2f}s, {syl} syllables ({syl / max(dur, 0.1):.1f} syl/s) -> newLine {int(syl * 0.9)}-{int(syl * 1.1)} syllables"
        out.append(json.dumps(row, ensure_ascii=False))
    out += ["", "FULL TRANSCRIPT (for tone/context):"]
    out += [f"[{l['start']:.2f}-{l['end']:.2f}] {l['text']}" for l in p.get("transcript", [])]
    out += ["", "CURRENT PLAN: " + (json.dumps(plan, ensure_ascii=False) if plan else "(empty)")]
    out += ["", "ASSETS:"]
    for a in assets:
        tag = " (attached this turn)" if a["id"] in attached else ""
        out.append(f"- {a['id']}: {a['kind']} '{a['label']}' source={a['source']}"
                   f"{' for ' + a['forMomentId'] if a.get('forMomentId') else ''}{tag}")
    if not assets:
        out.append("(none)")
    out += ["", "CHAT SO FAR:"]
    for h in history[-20:]:
        out.append(f"{h.get('role')}: {h.get('text')}")
    if not history:
        out.append("(new conversation)")
    return "\n".join(out)


def _check_lengths(p: dict, items: list[DItem]) -> list[str]:
    moments = {m["id"]: m for m in p["moments"]}
    problems = []
    for it in items:
        m = moments.get(it.momentId)
        if not m or m["lane"] not in ("speech", "cta") or not it.newLine.strip():
            continue
        orig = _syll(moment_text(p, m))
        new = _syll(it.newLine)
        if orig and abs(new - orig) / orig > 0.10:
            problems.append(f"{it.id} ({it.momentId}): newLine has {new} syllables, target {orig} "
                            f"(allowed {int(orig * 0.9 + 0.999)}-{int(orig * 1.1)}). "
                            f"{'Shorten' if new > orig else 'Lengthen'} it.")
    return problems


def _to_plan(p: dict, items: list[DItem], prev: list[dict], asset_ids: set[str]) -> list[dict]:
    moments = {m["id"]: m for m in p["moments"]}
    prev_ids = {x["id"]: x for x in prev}
    out, seen = [], set()
    for it in items:
        m = moments.get(it.momentId)
        if not m:
            continue
        pid = it.id if re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", it.id) else f"p{len(out) + 1}"
        while pid in seen:
            pid += "b"
        seen.add(pid)
        d = {"id": pid, "momentId": m["id"], "change": it.change, "methods": list(dict.fromkeys(it.methods)) or m["methods"],
             "difficulty": it.difficulty, "enabled": it.enabled}
        if m["lane"] in ("speech", "cta") and it.newLine.strip():
            d["original"] = moment_text(p, m)
            d["newLine"] = it.newLine.strip()
        if it.asset_kind != "none":
            a = {"kind": it.asset_kind, "label": it.asset_label or m["title"]}
            if it.asset_id and it.asset_id in asset_ids:
                a["assetId"] = it.asset_id
                a["kind"] = "attach"
            elif it.asset_kind == "attach":
                a["kind"] = "generate" if not it.asset_id else "attach"
            # keep a previously picked generated option
            old = prev_ids.get(pid, {}).get("asset") or {}
            if "assetId" not in a and old.get("assetId") and prev_ids[pid]["momentId"] == m["id"]:
                a["assetId"] = old["assetId"]
                a["kind"] = old.get("kind", a["kind"])
            d["asset"] = a
        if d["difficulty"] == "risky" and pid not in prev_ids:
            d["enabled"] = False
        PlanItem.model_validate(d)
        out.append(d)
    return out


def chat(p: dict, message: str, attached: list[str], history: list | None) -> dict:
    pid = p["id"]
    plan = storage.load_list(pid, "plan.json")
    assets = storage.load_assets(pid)
    stored_chat = storage.load_list(pid, "chat.json")
    hist = history if isinstance(history, list) else stored_chat
    hist = [h for h in hist if isinstance(h, dict) and h.get("text")]
    ctx = _context(p, plan, assets, hist, attached)
    content = [{"type": "text", "text": ctx}, {"type": "text", "text": f"USER REQUEST: {message}"}]
    out, usage = llm.structured(MODEL_PLANNER, SYSTEM, content, DOut, effort="high", max_tokens=24000)
    problems = [] if out.clarify else _check_lengths(p, out.plan)
    repaired = False
    if problems:
        fix = [{"type": "text", "text": ctx},
               {"type": "text", "text": f"USER REQUEST: {message}"},
               {"type": "text", "text": "YOUR DRAFT: " + out.model_dump_json() + "\n\nLENGTH CHECK FAILED:\n- "
                + "\n- ".join(problems) + "\nReturn the full corrected output (same plan, fixed newLines)."}]
        try:
            out2, _ = llm.structured(MODEL_PLANNER, SYSTEM, fix, DOut, effort="medium", max_tokens=24000)
            if len(_check_lengths(p, out2.plan)) <= len(problems):
                out, repaired = out2, True
        except Exception as e:  # noqa: BLE001
            print(f"[director] repair failed: {e}", flush=True)
    new_plan = plan if out.clarify else _to_plan(p, out.plan, plan, {a["id"] for a in assets})
    log = [l for l in out.log if l.strip()][:5]
    if repaired:
        left = _check_lengths(p, [DItem(**{**_ditem_defaults(), **x}) for x in _plan_as_ditems(new_plan)])
        log = (log[:4] + [f"length: repaired newLines ({len(left)} still off)"])
    now = storage.now_iso()
    user_msg = {"id": storage.new_id("m"), "role": "user", "text": message, "at": now}
    reply = {"id": storage.new_id("m"), "role": "director", "text": out.reply.strip(), "at": storage.now_iso(), "log": log}
    ChatMessage.model_validate(reply)
    storage.save_list(pid, "chat.json", hist + [user_msg, reply])
    if not out.clarify:
        storage.save_list(pid, "plan.json", new_plan)
    print(f"[director] {pid}: {len(new_plan)} items, clarify={out.clarify}, repaired={repaired} "
          f"({usage['in']}+{usage['out']} tok)", flush=True)
    return {"reply": clean(reply), "plan": new_plan}


def _ditem_defaults() -> dict:
    return {"newLine": "", "asset_kind": "none", "asset_label": "", "asset_id": "", "change": ""}


def _plan_as_ditems(plan: list[dict]) -> list[dict]:
    return [{"id": x["id"], "momentId": x["momentId"], "change": x["change"], "newLine": x.get("newLine", ""),
             "methods": x["methods"], "difficulty": x["difficulty"], "enabled": x["enabled"]} for x in plan]


# ------------------------------------------------------------------ line fit (called after TTS, before render)

class Shorter(BaseModel):
    line: str = Field(description="the rewritten spoken line, nothing else")


SHORTEN_SYSTEM = """You tighten a spoken line in a creator's sponsored video so it fits its time slot when spoken
by his cloned voice. Rewrite the line SHORTER, at most the given number of syllables. Same language, same casual
tone and addressing, keep the brand/product names and the meaning (the call to action must survive). Drop filler
and secondary details first; keep the words that also appear in the original where possible. Output only the line."""


def shorten_line(p: dict, m: dict, line: str, max_syl: int, spoken: float, slot: float) -> str:
    """One LLM rewrite of `line` to <= max_syl syllables (it took `spoken` s for a `slot` s slot)."""
    tl = p.get("transcript", [])
    before = " ".join(l["text"] for l in tl if l["end"] <= m["start"] + 0.05)[-300:]
    after = " ".join(l["text"] for l in tl if l["start"] >= m["end"] - 0.05)[:200]
    txt = (f"CREATOR: {p.get('creator') or '?'}; video language: {p['pitch'].get('language') or '?'}\n"
           f"ORIGINAL LINE IN THE VIDEO ({slot:.2f}s): {moment_text(p, m)}\n"
           f"BEFORE: ...{before}\nAFTER: {after}...\n\n"
           f"LINE TO TIGHTEN ({_syll(line)} syllables, spoke in {spoken:.2f}s, slot is {slot:.2f}s): {line}\n"
           f"TARGET: at most {max_syl} syllables.")
    out, _ = llm.structured(MODEL_PLANNER, SHORTEN_SYSTEM, [{"type": "text", "text": txt}], Shorter,
                            effort="medium", max_tokens=4000)
    return out.line.strip().strip('"').strip()
