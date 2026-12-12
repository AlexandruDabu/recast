"""Stage 7: Claude Opus merges transcript + OCR + vision + shots into pitch / moments / suggestions.

The model never invents coordinates or speech timings: it references evidence ids
(static inventory items 'p1', frame objects 'f12.50#0') for boxes and transcript line ids
('L6') for speech; code turns those into exact boxes and sentence timings."""
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .. import llm, storage
from ..config import MODEL_PLANNER
from ..models import Moment, Pitch
from .stability import item_stability
from .transcribe import words_of

Lane = Literal["speech", "screen", "product", "logo", "text", "cta"]
Method = Literal["static", "planar", "text", "voice", "lipsync", "ai-video"]


class MMoment(BaseModel):
    id: str = Field(description="kebab-case, descriptive, unique (e.g. 'desk-set', 'sponsor-thanks')")
    lane: Lane
    title: str = Field(description="<= 6 words, English")
    detail: str = Field(description="1-2 sentences, English; quote speech verbatim in the original language")
    line_ids: list[str] = Field(description="speech/cta: transcript line ids covered (contiguous). [] for visual lanes")
    start: float = Field(description="visual lanes: seconds. speech/cta: ignored (computed from line_ids)")
    end: float
    box_refs: list[str] = Field(description="evidence ids whose boxes locate this moment (inventory 'p1'/'l2', "
                                            "frame objects 'f12.50#0'). [] if none / speech")
    methods: list[Method]
    difficulty: Literal["easy", "ok", "risky"]
    confidence: float
    links: list[str] = Field(description="ids of other moments that must stay consistent with this one")
    track_prompt: str = Field(description="moving (ai-video) product/screen moments: 2-3 word noun phrase for a video "
                                          "segmentation model, e.g. 'chips bag', 'phone'. '' otherwise")


class MPitch(BaseModel):
    format: str
    sponsor: str
    product: str
    claim: str
    cta: str
    audience: str
    language: str
    note: str = Field(description="cross-check findings (ASR vs visual conflicts, uncertainty); '' if none")


class MergeOut(BaseModel):
    pitch: MPitch
    moments: list[MMoment]
    suggestions: list[str]


SYSTEM = """You are the Analyzer of Recast, a tool that re-targets sponsored creator videos (swap the sponsor/product,
rewrite spoken lines, localize) while keeping the shoot untouched. From the evidence below, build the PROMO MAP:
what is promoted, by whom, and EVERY promo moment, by lane. A downstream Director and render engine act on it, so
it must be precise, complete and honest.

LANES
- product: physical products/packaging in frame. logo: printed brand marks/wordmarks (on products, clothes, walls).
- screen: phone/laptop/TV screens showing an app/site. text: on-screen overlays/captions/titles/price text.
- speech: spoken brand mentions, sponsor disclosures, product pitches/claims.
- cta: calls to action (buy / visit / use code / tickets / link / "thanks to <sponsor>" sign-off reads).

RULES
1. Static items in a LOCKED shot (camera='locked'): ONE product moment for the whole static set, spanning the time they
   are visible (usually the whole shot), with box_refs to EACH promo product individually (not the group box; skip
   unbranded props/packages that are not part of the promotion). Put all the
   printed wordmarks/logos of that set in ONE logo moment (box_refs to the logo items) linked to the set.
2. Handheld / moving products (state 'handheld' or 'moving'): their own product moment spanning first..last appearance
   (mention gaps/leaving frame in detail), box_refs = the frame object at its FIRST clear appearance. Labels on a
   handheld flexible bag go in a separate logo moment linked to it.
3. Speech: one moment per contiguous promo passage (sponsor disclosure, product pitch/claim, thank-you). Use line_ids
   of the transcript sentences (exact sentence timings are computed from them). Quote the key words verbatim in
   'detail'. Calls to action and sign-off thank-yous to the sponsor go in the cta lane. Include a notable NON-brand call
   to action (e.g. "go to shows, buy tickets") as speech with lower confidence and say "non-brand, keep by default".
   Do not create moments for ordinary non-promo talk.
4. Links: connect everything that must change together when the sponsor/product changes: product <-> its logos <->
   spoken mentions of that sponsor/product <-> sponsor CTA. Make links symmetric.
5. Methods (routing table): static product/logo in a locked shot -> ["static"]. Flat rigid surface (screen, poster,
   rigid label) with camera/object motion -> ["planar"]. On-screen overlay text -> ["text"]. Speech/CTA with face
   visible -> ["voice","lipsync"]; voice-over without face -> ["voice"]. Handheld/deforming/3D-moving product and
   its labels -> ["ai-video"].
6. Difficulty (honest): static locked -> easy; planar or text -> ok (easy if large & clean); voice+lipsync with a
   frontal face -> ok; handheld flexible/deforming objects -> risky. Confidence 0-1 reflects evidence strength.
7. CROSS-CHECK speech against visuals. ASR mishears brand names (check 'uncertain ASR words'). If the transcript
   names a sponsor that conflicts with the packaging/brands on screen, trust the visual evidence plus your brand
   knowledge (e.g. private labels belong to retailers, like Kirkland -> Costco), put the likely sponsor in
   pitch.sponsor and explain the conflict in pitch.note with the timestamp (e.g. 'ASR heard "Kirkman" at 1:12; the
   packaging on screen is Costco's Kirkland range; flagged for review'). In speech moment details, write the
   mis-heard brand as '…' and mention the conflict. Also flag other likely ASR errors in names you notice.
8. Pitch (UI card; every field <= 70 chars, no parentheses): format (e.g. 'Sponsored reaction episode · outro'),
   sponsor ('Brand · range', just the most likely sponsor; uncertainty goes in note), product (what is shown, short),
   claim (main spoken promo claim, quoted, in English), cta (short), audience guess ('RO · 16–30 · comedy &
   entertainment' style), language (English name). note: <= 200 chars, only the most important cross-check finding
   (e.g. 'ASR heard "X" at 0:29. Cross-checked against the on-screen Y packaging; flagged for review.').
   Titles <= 6 words; details <= 2 sentences, in English (quotes stay in the original language).
9. suggestions: 3-4 short one-click requests a marketer would send to the Director FOR THIS VIDEO, in English (e.g.
   'Swap the sponsor to another brand', 'Replace the desk products with my product range', 'Make an English version',
   'Only change the spoken sponsor lines').
Order moments: product, logo, then speech/cta by time."""


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def _syll(text: str) -> int:
    return max(1, len(re.findall(r"[aeiouăâîyàáèéìíòóùúäöü]+", text.lower())))


def build_evidence(meta, lines, raw, shots, frames, ocr, vis, stab) -> str:
    out = []
    out.append(f"VIDEO: {meta['duration']:.2f}s, {meta['width']}x{meta['height']} @ {meta['fps']}fps")
    out.append("SHOTS: " + "; ".join(
        f"{s['id']} {s['start']:.2f}-{s['end']:.2f}s camera={s.get('camera', '?')}" for s in shots))
    out.append(f"\nTRANSCRIPT (ElevenLabs Scribe, language={raw.get('language_code', '?')}); id [start-end] (dur, syll/s) text:")
    for i, l in enumerate(lines):
        dur = l["end"] - l["start"]
        out.append(f"L{i} [{l['start']:.2f}-{l['end']:.2f}] ({dur:.1f}s, {_syll(l['text']) / max(dur, 0.1):.1f} syl/s) {l['text']}")
    unc = [f"\"{w['text']}\"@{w['start']:.2f}s(logprob {w['logprob']:.2f})" for w in words_of(raw) if w.get("logprob", 0) < -0.3]
    out.append("Uncertain ASR words: " + (", ".join(unc) if unc else "none"))

    out.append("\nOCR TRACKS (Apple Vision; text, seen first-last, share of frames, normalized box x,y,w,h):")
    for t in ocr.get("tracks", [])[:50]:
        b = t["box"]
        out.append(f"- \"{t['text']}\" {t['first']:.1f}-{t['last']:.1f}s ({int(t['presence'] * 100)}%) "
                   f"[{b['x']:.3f},{b['y']:.3f},{b['w']:.3f},{b['h']:.3f}]")

    invs = vis.get("inventories") or {}
    for sid, inv in invs.items():
        if inv.get("sameSetAs"):
            continue  # printed once with its representative shot
        same = [k for k, v in invs.items() if v.get("sameSetAs") == sid]
        shots_txt = f"shot {sid}" + (f" (same set also in shots {', '.join(same)})" if same else "")
        out.append(f"\nSTATIC INVENTORY on clean plate of {shots_txt} ({inv['scene']}); id: label | category | brand | "
                   f"shape | normalized box | pixel-change check vs plate:")
        for it in inv["items"]:
            n = it["norm"]
            st = (stab.get(sid) or {}).get(it["id"], {})
            ch = st.get("changed") or []
            chs = ("partly covered/changed at " + ", ".join(f"{a:.1f}-{b:.1f}s" for a, b in ch)) if ch else "unchanged all shot"
            out.append(f"- {it['id']}: {it['label']} | {it['category']} | {it['brand'] or '?'} | {it['shape']} | "
                       f"[{n['x']:.3f},{n['y']:.3f},{n['w']:.3f},{n['h']:.3f}] | {chs}"
                       + (f" | text: {it['visible_text'][:80]}" if it.get("visible_text") else ""))

    out.append("\nFRAME OBSERVATIONS (Claude vision per sampled frame; objects have evidence ids f<t>#<k>):")
    for fd in vis.get("frames", []):
        objs = []
        for k, o in enumerate(fd["objects"]):
            n = o["norm"]
            objs.append(f"f{fd['t']:.2f}#{k} {o['state']} {o['shape']} {o['category']} '{o['label']}'"
                        f"{' brand=' + o['brand'] if o['brand'] else ''}"
                        f"{' =' + o['matches_static_id'] if o['matches_static_id'] else ''}"
                        f" [{n['x']:.3f},{n['y']:.3f},{n['w']:.3f},{n['h']:.3f}]")
        occ = ",".join(fd.get("occluded_static_ids") or [])
        out.append(f"t={fd['t']:.2f} face={'Y' if fd['face_visible'] else 'N'} mouth={'Y' if fd['mouth_visible'] else 'N'} "
                   f"cam={'Y' if fd['looking_at_camera'] else 'N'} | {fd['action']}"
                   + (f" | occluded: {occ}" if occ else "") + (" | " + "; ".join(objs) if objs else ""))
    return "\n".join(out)


def _box_lookup(vis: dict) -> dict[str, dict]:
    lut = {}
    for inv in (vis.get("inventories") or {}).values():
        for it in inv["items"]:
            lut[it["id"]] = {"label": it["label"], "brand": it.get("brand", ""), "inventory": True, **it["norm"]}
    for fd in vis.get("frames", []):
        for k, o in enumerate(fd["objects"]):
            lut[f"f{fd['t']:.2f}#{k}"] = {"label": o["label"], "brand": o.get("brand", ""), **o["norm"]}
    return lut


def _short_label(label: str) -> str:
    s = re.sub(r"^(Deluxe )", "", label)
    s = re.sub(r"\b(box|pack|package|logo|wordmark)\b", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" -·") or label


def finalize(out: MergeOut, lines: list[dict], meta: dict, vis: dict) -> dict:
    dur = meta["duration"]
    lut = _box_lookup(vis)
    moments: list[dict] = []
    seen = set()
    for m in out.moments:
        mid = re.sub(r"[^a-z0-9\-]+", "-", m.id.lower()).strip("-") or "moment"
        while mid in seen:
            mid += "-2"
        seen.add(mid)
        start, end = m.start, m.end
        if m.lane in ("speech", "cta") and m.line_ids:
            idx = sorted(int(x[1:]) for x in m.line_ids if re.fullmatch(r"L\d+", x) and int(x[1:]) < len(lines))
            if idx:
                start, end = lines[idx[0]]["start"], lines[idx[-1]]["end"]
        start = max(0.0, min(dur, float(start)))
        end = max(start, min(dur, float(end)))
        refs = list(m.box_refs)
        if m.lane == "product":  # in a branded set, unbranded inventory items are props, not promo products
            branded = [r for r in refs if lut.get(r, {}).get("brand")]
            if branded:
                refs = [r for r in refs if lut.get(r, {}).get("brand") or not lut.get(r, {}).get("inventory")]
        boxes = []
        for ref in refs:
            b = lut.get(ref)
            if b and b["w"] > 0 and b["h"] > 0:
                boxes.append({"label": _short_label(b["label"]), "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"]})
        d = {"id": mid, "lane": m.lane, "start": round(start, 2), "end": round(end, 2), "title": m.title,
             "detail": m.detail, "methods": list(dict.fromkeys(m.methods)), "difficulty": m.difficulty,
             "confidence": round(max(0.0, min(1.0, m.confidence)), 2)}
        if boxes:
            d["boxes"] = boxes
        d["_links"] = m.links
        d["_orig_id"] = m.id
        if m.track_prompt.strip():
            d["_trackPrompt"] = m.track_prompt.strip().lower()
        moments.append(d)
    # links: map original ids -> final ids, drop unknown, make symmetric
    idmap = {m["_orig_id"]: m["id"] for m in moments}
    ids = {m["id"] for m in moments}
    for m in moments:
        m["links"] = [idmap.get(x, x) for x in m.pop("_links") if idmap.get(x, x) in ids and idmap.get(x, x) != m["id"]]
    for m in moments:
        for other in m["links"]:
            o = next(x for x in moments if x["id"] == other)
            if m["id"] not in o["links"]:
                o["links"].append(m["id"])
    for m in moments:
        m.pop("_orig_id")
        if not m["links"]:
            m.pop("links")
        Moment.model_validate({k: v for k, v in m.items() if not k.startswith("_")})
    pitch = out.pitch.model_dump()
    if not pitch.get("note"):
        pitch.pop("note", None)
    Pitch.model_validate(pitch)
    return {"pitch": pitch, "moments": moments, "suggestions": out.suggestions[:4]}


def merge(pdir: Path, meta, lines, raw, shots, frames, ocr, vis, log, prev_moments: list | None = None) -> dict:
    stab = item_stability(pdir, vis.get("inventories") or {}, frames)
    storage.write_json(pdir / "analysis" / "stability.json", stab)
    evidence = build_evidence(meta, lines, raw, shots, frames, ocr, vis, stab)
    if prev_moments:  # keep ids stable across re-analysis (plans/chat reference them)
        evidence += "\n\nPREVIOUS MAP (reuse these exact ids for moments that are the same thing):\n" + "\n".join(
            f"- {m['id']}: {m['lane']} {m['start']:.2f}-{m['end']:.2f}s {m['title']}" for m in prev_moments)
    (pdir / "analysis" / "evidence.txt").write_text(evidence, encoding="utf-8")
    content = [{"type": "text", "text": evidence}]
    # one look at the clean plate / a mid frame grounds the pitch
    shot0 = next((s for s in shots if s.get("plate")), None)
    if shot0:
        content.insert(0, llm.image_block(pdir / shot0["plate"]))
        content.insert(0, {"type": "text", "text": f"Clean plate of shot {shot0['id']} (for context):"})
    if frames:
        mid = frames[len(frames) // 2]
        content.insert(0, llm.image_block(pdir / mid["file"]))
        content.insert(0, {"type": "text", "text": f"Frame at t={mid['t']:.2f}s (for context):"})
    content.append({"type": "text", "text": "Build the Promo Map now."})
    out, usage = llm.structured(MODEL_PLANNER, SYSTEM, content, MergeOut, effort="high", max_tokens=32000)
    log(f"merge: {len(out.moments)} moments ({usage['model']}, {usage['in']}+{usage['out']} tok)")
    storage.write_json(pdir / "analysis" / "merge_raw.json", out.model_dump())
    pm = finalize(out, lines, meta, vis)
    storage.write_json(pdir / "analysis" / "promo_map.json", pm)
    if pm["pitch"].get("note"):
        log(f"note: {pm['pitch']['note'][:200]}")
    return pm
