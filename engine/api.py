"""Engine API called in-process by the backend (docs/CONTRACT.md section 4).

render(project_dir, plan, assets, out_dir, progress) -> dict    full render -> out_dir/output.mp4
preview(project_dir, plan, assets, out_dir, progress) -> list    key-frame before/after per moment

Supported now: plan items whose methods include "static" (products / logos / text standing still in a locked-off
shot). Static items that overlap in time are merged into ONE plate swap (one hero still for the union of their
boxes), so e.g. "replace the desk products" and "replace the logos on those products" stay consistent.
ai-video items (a moving object) go through engine.ai_video (SAM 3 track, nano-banana in-shot reference, chunked
Kling O3 edit, repaint inside the mask), after the static swaps and before speech. They cost money: fal is only
called when the item has confirmCost: true (else skipped with "needs cost confirmation (~$X)"); cached chunks are
reused either way. Items on linked moments (the bag and the label on it) are one repaint.
Speech items (voice / lipsync) go through engine.speech.replace_speech when an audio asset is attached;
Replace.mode "full" goes through engine.speech_full.replace_full (whole vocal stem + lip sync of the window).
Everything else (planar, text re-render) is skipped with a log line.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import traceback
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from .static_plate import (boxes_to_mask, build_plate, composite_still, load_mask, save_mask,
                           static_plate_swap)
from .video import probe

Progress = Callable[[float, str, str], None]
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


# ------------------------------------------------------------------ helpers

def _sub(progress: Progress, a: float, b: float) -> Progress:
    """Map a 0..1 sub-progress into [a, b] of the parent."""
    def f(frac, stage, line):
        try:
            progress(a + (b - a) * max(0.0, min(1.0, float(frac))), stage, line)
        except Exception:  # noqa: BLE001 - never let a UI callback kill a render
            pass
    return f


def _monotonic(progress: Progress) -> Progress:
    """The UI bar must never go backwards."""
    state = {"v": 0.0}

    def f(frac, stage, line):
        state["v"] = max(state["v"], float(frac or 0.0))
        try:
            progress(min(1.0, state["v"]), stage, line)
        except Exception:  # noqa: BLE001
            pass
    return f


def _say(progress: Progress, frac: float, stage: str, line: str):
    print(f"[engine {stage}] {line}", flush=True)
    try:
        progress(frac, stage, line)
    except Exception:  # noqa: BLE001
        pass


def _hash(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, default=str).encode())
    return h.hexdigest()[:12]


def _load_project(project_dir: Path) -> dict:
    return json.loads((Path(project_dir) / "project.json").read_text())


def _source(project_dir: Path) -> Path:
    src = Path(project_dir) / "source.mp4"
    if not src.exists():
        raise FileNotFoundError(f"{src} missing")
    return src


def _box_tuple(b: dict) -> tuple:
    return (float(b["x"]), float(b["y"]), float(b["w"]), float(b["h"]))


def _inside(inner: list, outer: list, tol: float = 0.01) -> bool:
    """Every inner box lies inside some outer box (with tolerance)."""
    for (x, y, w, h) in inner:
        if not any(x >= X - tol and y >= Y - tol and x + w <= X + W + tol and y + h <= Y + H + tol
                   for (X, Y, W, H) in outer):
            return False
    return True


def _static_groups(project: dict, items: list[dict], log) -> tuple[list[dict], list[dict]]:
    """Group enabled static plan items by overlapping time ranges. Returns (groups, skipped)."""
    moments = {m["id"]: m for m in project.get("moments", [])}
    cands, skipped = [], []
    for it in items:
        m = moments.get(it.get("momentId"))
        if "static" not in (it.get("methods") or []):
            continue
        if m is None or not m.get("boxes"):
            skipped.append({"id": it["id"], "reason": "static item without moment boxes"})
            log(f"skip {it['id']}: moment has no boxes")
            continue
        cands.append((it, m))
    cands.sort(key=lambda im: im[1]["start"])
    groups: list[dict] = []
    for it, m in cands:
        boxes = [_box_tuple(b) for b in m["boxes"]]
        g = next((g for g in groups if m["start"] < g["end"] and m["end"] > g["start"]), None)
        if g is None:
            g = {"items": [], "moments": [], "boxes": [], "labels": [], "start": m["start"], "end": m["end"],
                 "covered": []}
            groups.append(g)
        if g["boxes"] and _inside(boxes, g["boxes"]):
            g["covered"].append(it["id"])  # e.g. logos printed on packs that are replaced anyway
        else:
            g["boxes"] += boxes
            g["labels"] += [b.get("label", "") for b in m["boxes"]]
        g["items"].append(it)
        g["moments"].append(m)
        g["start"], g["end"] = min(g["start"], m["start"]), max(g["end"], m["end"])
    return groups, skipped


def build_prompt(changes: list[str], labels: list[str], has_refs: bool) -> str:
    what = "; ".join(l for l in labels if l) or "the products"
    return (
        "Product replacement edit of one frame from a studio video. Replace ONLY the products inside the editable "
        f"area ({what}). Requested change: {' '.join(c.strip() for c in changes if c)} "
        "One-for-one swap: every new package exactly fills the footprint of the package it replaces (same "
        "position, size, height, angle, perspective and stacking). All new packaging is OPAQUE printed cardboard: "
        "nothing behind a package shows through it, no plant leaves or stems in front of or through any package. "
        "Text: print only the brand and short product names in large, clean, correctly spelled letters; no small "
        "print, no text on lids. "
        + ("The reference images after the first image show the new products: copy their packaging design, "
           "colors and logo exactly. " if has_refs else "")
        + "Photorealistic: same camera, same studio lighting, contact shadows, reflections, white balance and the "
        "same slight softness as the rest of the frame. Keep everything else exactly as it is."
    )


def _group_assets(group: dict, assets: dict) -> tuple[list[Path], list[Path]]:
    imgs, audio = [], []
    for it in group["items"]:
        aid = (it.get("asset") or {}).get("assetId")
        p = Path(assets[aid]) if aid and aid in assets else None
        if p is None or not p.exists():
            continue
        if p.suffix.lower() in IMAGE_EXT:
            imgs.append(p)
        elif p.suffix.lower() in AUDIO_EXT:
            audio.append(p)
    return imgs, audio


def _prepare_group(project_dir: Path, src: Path, info: dict, group: dict, assets: dict, progress: Progress,
                   log) -> dict:
    """Region mask, plate work dir and hero still for one static group (all cached under engine_cache/)."""
    from .hero import hero_from_image, make_hero_still
    W, H = info["width"], info["height"]
    gkey = _hash(str(src), src.stat().st_size, sorted(group["boxes"]))
    cache = Path(project_dir) / "engine_cache" / f"static_{gkey}"
    work = cache / "work"
    work.mkdir(parents=True, exist_ok=True)
    mask_p = cache / "region_mask.png"
    if not mask_p.exists():
        save_mask(mask_p, boxes_to_mask(group["boxes"], W, H))
    region = load_mask(mask_p, W, H)
    _say(progress, 0.02, "plate", f"clean plate for {len(group['boxes'])} boxes "
                                  f"({', '.join(l for l in group['labels'] if l)[:120]})")
    build_plate(src, region, work, info, _sub(progress, 0.02, 0.25))

    imgs, _ = _group_assets(group, assets)
    hero, how = None, ""
    refs: list[Path] = []
    item_of = {}
    for it in group["items"]:
        aid = (it.get("asset") or {}).get("assetId")
        if aid and aid in assets:
            item_of[Path(assets[aid])] = it["id"]
    for p in imgs:
        # the backend keeps the exact crop it fed the image model next to the asset: _src_<planItemId>.jpg
        base = next((b for b in [p.parent / f"_src_{item_of.get(p, '')}.jpg", p.parent / f"_src_{item_of.get(p, '')}.png"]
                     if b.exists()), None)
        hp = cache / f"hero_from_{p.stem}{'_b' if base else ''}.png"
        if hp.exists():
            hero, how = hp, f"attached image {p.name} (registered onto the shot, cached)"
            break
        r = hero_from_image(p, src, mask_p, hp, work_dir=work, boxes=group["boxes"], base_image=base,
                            progress=progress)
        if r is not None:
            hero, how = r, f"attached image {p.name} registered onto the shot" + (
                f", edit isolated against {base.name}" if base else "")
            break
        refs.append(p)
    if hero is None:
        changes = [it.get("change", "") for it in group["items"]]
        prompt = build_prompt(changes, group["labels"], bool(refs))
        hkey = _hash(prompt, [str(r) for r in refs], sorted(group["boxes"]))
        hp = cache / f"hero_{hkey}.png"
        if hp.exists():
            hero, how = hp, "generated earlier (cached)"
        else:
            _say(progress, 0.3, "hero", "generating hero still (fal image edit, 3 candidates, Claude picks)")
            make_hero_still(src, None, mask_p, prompt, refs, hp, work_dir=work, boxes=group["boxes"], n=3,
                            progress=_sub(progress, 0.3, 0.95))
            hero, how = hp, f"generated ({len(refs)} reference image(s))"
    log(f"hero still: {how}")
    return {"cache": cache, "work": work, "mask": mask_p, "hero": hero, "how": how}


def _ai_groups(items: list[dict], moments: dict) -> list[list[dict]]:
    """ai-video items on the same object (linked moments, e.g. the bag + the label printed on it) -> one repaint.
    The first item with an attached/generated asset leads (its asset is the new product)."""
    ai = [it for it in items if "ai-video" in (it.get("methods") or []) and "static" not in (it.get("methods") or [])]
    groups: list[list[dict]] = []
    for it in ai:
        mid = it.get("momentId")
        links = set((moments.get(mid) or {}).get("links") or [])
        g = next((g for g in groups if any(o.get("momentId") in links or mid in set(
            (moments.get(o.get("momentId")) or {}).get("links") or []) for o in g)), None)
        if g is None:
            groups.append([it])
        else:
            g.append(it)
    for g in groups:
        g.sort(key=lambda it: 0 if (it.get("asset") or {}).get("assetId") else 1)
    return groups


def _ai_lead(g: list[dict]) -> dict:
    """One Kling run for the whole group: the lead item carries every item's requested change (the label text of
    p2 folded into the bag prompt of p1) and, when no image is attached, every item's product description for the
    generated packshot. Cost is confirmed if ANY item of the group confirmed it."""
    lead = dict(g[0], confirmCost=any(bool(it.get("confirmCost")) for it in g))
    changes = [str(it.get("change") or "").strip() for it in g]
    lead["change"] = " ".join(dict.fromkeys(c for c in changes if c))
    if not (lead.get("asset") or {}).get("assetId"):
        labels = [str((it.get("asset") or {}).get("label") or "").strip() for it in g
                  if not (it.get("asset") or {}).get("assetId")]
        labels = list(dict.fromkeys(x for x in labels if x))
        if labels:
            lead["asset"] = dict(lead.get("asset") or {"kind": "generate"}, label="; ".join(labels))
    if len(g) > 1:
        lead["aiVideo"] = {**{k: v for it in g[::-1] for k, v in (it.get("aiVideo") or {}).items()},
                           **(g[0].get("aiVideo") or {})}
    return lead


def _frame_range(group: dict, info: dict) -> tuple[int, int] | None:
    fps, n = info["fps"], info["nb_frames"]
    f0, f1 = int(round(group["start"] * fps)), int(round(group["end"] * fps))
    if f0 <= 1 and f1 >= n - 2:
        return None
    return max(0, f0), min(n, f1)


def _write_render_json(out_dir: Path, engine_res: dict):
    (out_dir / "engine.json").write_text(json.dumps(engine_res, indent=1, default=str))
    rj = out_dir / "render.json"
    try:
        cur = json.loads(rj.read_text()) if rj.exists() else None
    except Exception:  # noqa: BLE001
        cur = None
    if isinstance(cur, dict) and cur.get("id"):
        # backend-owned Render record: only add our fields, never clobber theirs
        cur.setdefault("qa", engine_res.get("qa"))
        cur["engine"] = {k: engine_res[k] for k in ("output", "applied", "skipped", "secs") if k in engine_res}
        rj.write_text(json.dumps(cur, indent=1, default=str))
    else:
        rj.write_text(json.dumps({"status": "done", "output": engine_res["output"], "qa": engine_res.get("qa"),
                                  "engine": engine_res}, indent=1, default=str))


# ------------------------------------------------------------------ render

def _speech_args(it: dict, m: dict, audio: Path, assets: dict) -> tuple:
    """(start, end, mode, span, audio) for replace_speech from PlanItem.replace (CONTRACT 4.1), else the moment."""
    rp = it.get("replace") or {}
    if not rp:
        return float(m["start"]), float(m["end"]), "sentence", None, audio
    mode = rp.get("mode") or "sentence"
    s0 = float(rp.get("speechStart", rp.get("start", m.get("start"))))
    s1 = float(rp.get("speechEnd", rp.get("end", m.get("end"))))
    span = (float(rp["start"]), float(rp["end"])) if "start" in rp and "end" in rp else None
    if mode == "words":
        takes = [Path(assets[t]) for t in (rp.get("takes") or []) if t in assets and Path(assets[t]).exists()]
        return s0, s1, mode, span, (takes or [audio])
    return s0, s1, mode, span, audio


def _speech_full(it: dict, audio: Path, current: Path, seg: Path, wd: Path, lips: bool, crf, progress) -> dict:
    """Replace.mode 'full': the asset is ONE dry vocal whose t=0 is replace.start (CONTRACT 4.1)."""
    import os
    from .speech_full import DEFAULT_LIPSYNC, replace_full
    rp = it.get("replace") or {}
    al = audio.parent / f"{audio.stem}.alignment.json"
    sents = json.loads(al.read_text()).get("sentences") if al.exists() else None
    model = rp.get("lipsyncModel") or os.environ.get("RECAST_LIPSYNC_MODEL") or DEFAULT_LIPSYNC
    q = replace_full(current, float(rp["start"]), float(rp["end"]), audio, seg, wd, sentences=sents, lipsync=lips,
                     model=model, crf=crf, progress=progress)
    au, ls = q["audio"], q.get("lipsync") or {}
    lifts = ", ".join(f"{p['slot']} {p['lift_st']:+.1f} st" for p in au.get("pitch") or [] if p.get("lift_st"))
    q["note"] = (f"speech {it['id']} (full): his whole vocal replaced over frames {q['window_frames'][0]}-"
                 f"{q['window_frames'][1]}" + (" (whole clip, room-tone fades)" if q["whole"] else "")
                 + f"; loudness {au['lufs_his']:.1f} LUFS ({au['gain_db']:+.1f} dB), room wet {au['room'].get('wet')}, "
                 f"bed {au['room_tone_bed']['bed_db'][0]} dB" + (f", pitch lift {lifts}" if lifts else "")
                 + (f"; lip sync {q['lipsync_model']} (~${ls.get('cost_usd', 0):.2f}, cached results are free)"
                    if lips else ""))
    return q


def render(project_dir: Path, plan: list[dict], assets: dict[str, Path], out_dir: Path,
           progress: Progress) -> dict:
    """Apply enabled PlanItems to source.mp4, write out_dir/output.mp4 (+ render.json, engine.json).
    Returns {"output", "qa": {flicker, seam, avSync, notes}, "applied", "skipped", "log"}."""
    t0 = time.time()
    progress = _monotonic(progress)
    project_dir, out_dir = Path(project_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = {k: Path(v) for k, v in (assets or {}).items()}
    lines: list[str] = []

    def log(line: str, frac: float | None = None, stage: str = "engine"):
        lines.append(line)
        _say(progress, frac if frac is not None else 0.0, stage, line)

    project = _load_project(project_dir)
    src = _source(project_dir)
    info = probe(src)
    items = [it for it in plan if it.get("enabled", True)]
    moments = {m["id"]: m for m in project.get("moments", [])}
    groups, skipped = _static_groups(project, items, lambda l: log(l, 0.01, "plan"))
    speech = [it for it in items if "static" not in (it.get("methods") or [])
              and ({"voice", "lipsync"} & set(it.get("methods") or []))]
    ai_groups = _ai_groups(items, moments)
    handled = ({it["id"] for g in groups for it in g["items"]} | {it["id"] for it in speech}
               | {it["id"] for g in ai_groups for it in g})
    for it in items:
        if it["id"] not in handled and not any(s["id"] == it["id"] for s in skipped):
            skipped.append({"id": it["id"], "reason": f"methods {it.get('methods')} not supported by the engine yet"})
            log(f"skip {it['id']} ({moments.get(it.get('momentId'), {}).get('title', it.get('momentId'))}): "
                f"methods {it.get('methods')} not supported yet", 0.01, "plan")

    n_steps = max(1, len(groups) + len(ai_groups) + len(speech))
    n_real = len(groups) + len(ai_groups) + len(speech)
    # intermediate passes are encoded near-losslessly; only the last pass uses the source-matched CRF
    crf_for = lambda k: None if k == n_real - 1 else 10.0  # noqa: E731
    current = src
    applied, qa_notes, qa_vals, speech_qa = [], [], [], []
    seg_dir = out_dir / "segments"
    seg_dir.mkdir(exist_ok=True)
    step = 0
    for gi, g in enumerate(groups):
        a, b = step / n_steps, (step + 1) / n_steps
        step += 1
        names = ", ".join(it["id"] for it in g["items"])
        log(f"static plate swap #{gi + 1}: items {names}"
            + (f" ({', '.join(g['covered'])} covered by the same swap)" if g["covered"] else ""), a, "plate")
        try:
            prep = _prepare_group(project_dir, current, probe(current), g, assets, _sub(progress, a, a + 0.35 * (b - a)), log)
            seg = seg_dir / f"static_{gi + 1}.mp4"
            static_plate_swap(current, prep["hero"], prep["mask"], seg, work_dir=prep["work"], boxes=g["boxes"],
                              crf=crf_for(step - 1),
                              progress=_sub(progress, a + 0.35 * (b - a), b), qa_dir=out_dir / "qa" / f"static_{gi + 1}",
                              frame_range=_frame_range(g, info))
            q = json.loads((prep["work"] / "qa.json").read_text())
            qa_vals.append(q)
            qa_notes.append(f"static #{gi + 1}: patch flicker {q['flicker_patch_static_out']:.3f} vs original "
                            f"{q['flicker_patch_static_src']:.3f}; outside-patch change {q['outside_patch_mean_abs_diff']:.2f} levels")
            current = seg
            applied += [{"id": it["id"], "method": "static", "hero": str(prep["hero"])} for it in g["items"]]
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            for it in g["items"]:
                skipped.append({"id": it["id"], "reason": f"static swap failed: {type(e).__name__}: {e}"[:300]})
            log(f"static swap #{gi + 1} FAILED: {type(e).__name__}: {str(e)[:200]}", a, "plate")

    for gi, g in enumerate(ai_groups):
        a, b = step / n_steps, (step + 1) / n_steps
        step += 1
        lead = _ai_lead(g)
        ids = ", ".join(it["id"] for it in g)
        m = moments.get(lead.get("momentId"), {})
        log(f"ai-video repaint #{gi + 1}: items {ids} ({m.get('title', lead.get('momentId'))})", a, "ai-video")
        try:
            from .ai_video import NeedsConfirmation, apply as ai_apply
            seg = seg_dir / f"aivideo_{gi + 1}.mp4"
            q = ai_apply(project_dir, src, current, lead, m, assets, seg, out_dir / "qa" / f"aivideo_{gi + 1}",
                         crf=crf_for(step - 1), progress=_sub(progress, a, b),
                         log=lambda l, a=a: log(l, a, "ai-video"))
            current = seg
            applied += [{"id": it["id"], "method": "ai-video", "leadItem": lead["id"]} for it in g]
            rq = q.get("repaint") or {}
            qa_notes.append(
                f"ai-video {ids}: {q['onscreen_s']:.1f}s on screen, estimate ~${q['estimate_usd']:.2f}; Kling cache "
                f"{q['cache_hit']} ({len(q['cached_chunks'])} cached chunk(s), {len(q['new_chunks'])} rendered, "
                f"spent ~${q.get('spent_usd', 0):.2f} this render); seams at {rq.get('seams')}, registration ECC median "
                f"{(rq.get('ecc_median') or 0):.3f}, {len(rq.get('filled') or {})} frame(s) filled from neighbours")
        except NeedsConfirmation as e:
            for it in g:
                skipped.append({"id": it["id"], "reason": str(e), "estimateUsd": e.estimate})
            log(f"skip {ids}: {e} (set confirmCost: true on the item to run it)", a, "ai-video")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            for it in g:
                skipped.append({"id": it["id"], "reason": f"ai-video failed: {type(e).__name__}: {e}"[:300]})
            log(f"ai-video #{gi + 1} FAILED: {type(e).__name__}: {str(e)[:200]}", a, "ai-video")

    for it in speech:
        a, b = step / n_steps, (step + 1) / n_steps
        step += 1
        m = moments.get(it.get("momentId"), {})
        aid = (it.get("asset") or {}).get("assetId")
        audio = Path(assets[aid]) if aid and aid in assets else None
        if audio is None or not audio.exists() or audio.suffix.lower() not in AUDIO_EXT:
            skipped.append({"id": it["id"], "reason": "speech item without an audio asset"})
            log(f"skip {it['id']}: no audio asset attached (backend generates the voice line)", a, "voice")
            continue
        try:
            from .speech import replace_speech
        except Exception as e:  # noqa: BLE001
            skipped.append({"id": it["id"], "reason": f"speech engine unavailable: {e}"})
            log(f"skip {it['id']}: speech engine not available yet", a, "voice")
            continue
        try:
            seg = seg_dir / f"speech_{it['id']}.mp4"
            lips = "lipsync" in (it.get("methods") or [])
            s0, s1, mode, span, new_audio = _speech_args(it, m, audio, assets)
            log(f"speech {it['id']} ({mode}): {s0:.2f}-{s1:.2f}s, lip sync {'on' if lips else 'off'}", a, "voice")
            wd = seg_dir / f"speech_{it['id']}_work"
            if mode == "full":
                q = _speech_full(it, audio, current, seg, wd, lips, crf_for(step - 1), _sub(progress, a, b))
                current = seg
                applied.append({"id": it["id"], "method": "voice+lipsync" if lips else "voice", "mode": "full"})
                speech_qa.append({"av_offset_ms": 0.0})
                qa_notes.append(q["note"])
                continue
            replace_speech(current, s0, s1, new_audio, seg, lipsync=lips,
                           progress=_sub(progress, a, b), work_dir=wd, crf=crf_for(step - 1),
                           qa_dir=out_dir / "qa" / f"speech_{it['id']}", face_source=src, mode=mode, span=span)
            current = seg
            applied.append({"id": it["id"], "method": "voice+lipsync" if lips else "voice"})
            sq = json.loads((wd / "qa.json").read_text())
            sa = sq["audio"]
            speech_qa.append(sq)
            if mode == "words":
                pj, bl = sa["pitch_join_st"], sq.get("blend") or {}
                qa_notes.append(f"speech {it['id']} (words): take {Path(sa['take']).name} at {sa['new_on']:.2f}-"
                                f"{sa['new_off']:.2f}s (x{sa['stretch']:.2f}), pitch joins {pj['start_st']:+.1f}/"
                                f"{pj['end_st']:+.1f} st vs his own {pj['orig_start_st']:+.1f}/{pj['orig_end_st']:+.1f}, "
                                f"gap to next word {sa['gap_after_new'] * 1000:.0f} ms (his {sa['gap_r'] * 1000:.0f})"
                                + (f", lip sync {sq.get('lipsync_model')} mouth delta at blend "
                                   f"{bl.get('mouth_delta_in_pct')}/{bl.get('mouth_delta_out_pct')}% face" if lips else "")
                                + (f"; WARNING {'; '.join(sa['warnings'])}" if sa.get("warnings") else ""))
            else:
                qa_notes.append(f"speech {it['id']}: new line {sa['new_dur_out']:.2f}s in a {sa['cut_r'] - sa['cut_l']:.2f}s "
                                f"slot (x{sa['stretch']:.2f}), loudness matched {sa['lufs_ref']:.1f} LUFS, "
                                + (f"lip sync {sq.get('lipsync_model')}, " if lips else "")
                                + f"A/V offset {sq.get('av_offset_ms')} ms"
                                + (f"; WARNING trimmed {sa['trimmed_s']:.2f}s" if sa.get("trimmed_s") else ""))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            skipped.append({"id": it["id"], "reason": f"speech failed: {type(e).__name__}: {e}"[:300]})
            log(f"speech {it['id']} FAILED: {type(e).__name__}: {str(e)[:200]}", a, "voice")

    out = out_dir / "output.mp4"
    if current == src:
        log("nothing was applied; output is a copy of the source", 0.99, "assemble")
    shutil.copyfile(current, out)
    qa = {
        "flicker": round(float(np.mean([q["flicker_ratio"] for q in qa_vals])), 3) if qa_vals else None,
        "seam": round(float(np.mean([q["outside_patch_mean_abs_diff"] for q in qa_vals])), 3) if qa_vals else None,
        "avSync": max([abs(float(q.get("av_offset_ms") or 0)) for q in speech_qa], default=0.0),
        "notes": qa_notes + [f"skipped {s['id']}: {s['reason']}" for s in skipped],
    }
    res = {"output": str(out), "qa": qa, "applied": applied, "skipped": skipped, "log": lines,
           "secs": round(time.time() - t0, 1)}
    _write_render_json(out_dir, res)
    _say(progress, 1.0, "done", f"render done in {res['secs']:.0f}s ({len(applied)} applied, {len(skipped)} skipped)")
    return res


# ------------------------------------------------------------------ preview

def preview(project_dir: Path, plan: list[dict], assets: dict[str, Path], out_dir: Path,
            progress: Progress) -> list[dict]:
    """Before/after key frame per changed moment (no full render). Returns [{momentId, before, after}] (paths)."""
    progress = _monotonic(progress)
    project_dir, out_dir = Path(project_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = {k: Path(v) for k, v in (assets or {}).items()}
    project = _load_project(project_dir)
    src = _source(project_dir)
    info = probe(src)
    items = [it for it in plan if it.get("enabled", True)]
    log = lambda l: _say(progress, 0.01, "preview", l)  # noqa: E731
    groups, _ = _static_groups(project, items, log)
    moments = {m["id"]: m for m in project.get("moments", [])}
    speech = []
    for it in items:
        meths = set(it.get("methods") or [])
        if "static" in meths:
            continue
        if "lipsync" in meths:
            speech.append(it)
        else:
            log(f"preview: {it['id']} ({it.get('methods')}) has no visual key frame, skipped")
    frames: list[dict] = []
    n_jobs = max(1, len(groups) + len(speech))
    for gi, g in enumerate(groups):
        a, b = gi / n_jobs, (gi + 1) / n_jobs
        try:
            prep = _prepare_group(project_dir, src, info, g, assets, _sub(progress, a, a + 0.85 * (b - a)), log)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            log(f"preview for {', '.join(it['id'] for it in g['items'])} failed: {type(e).__name__}: {str(e)[:200]}")
            continue
        pm = json.loads((prep["work"] / "plate.json").read_text())
        for it, m in zip(g["items"], g["moments"]):
            t = (m["start"] + m["end"]) / 2
            if m["end"] - m["start"] > 20:
                t = pm["ref_time"]  # long static moments: show the cleanest frame of the shot
            t = float(np.clip(t, 0, info["duration"] - 1.0 / info["fps"]))
            before, after = composite_still(src, prep["hero"], prep["mask"], t, prep["work"], boxes=g["boxes"])
            bp = out_dir / f"{m['id']}_before.jpg"
            ap = out_dir / f"{m['id']}_after.jpg"
            cv2.imwrite(str(bp), cv2.cvtColor(before, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])
            cv2.imwrite(str(ap), cv2.cvtColor(after, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92])
            frames.append({"momentId": m["id"], "before": str(bp), "after": str(ap), "t": round(t, 2)})
        _say(progress, b, "preview", f"key frame ready for {', '.join(it['momentId'] for it in g['items'])}")
    # speech: lip-synced mouth crop at the middle of the line (the lip-sync result is cached and reused by render)
    for si, it in enumerate(speech):
        a, b = (len(groups) + si) / n_jobs, (len(groups) + si + 1) / n_jobs
        m = moments.get(it.get("momentId"), {})
        aid = (it.get("asset") or {}).get("assetId")
        audio = Path(assets[aid]) if aid and aid in assets else None
        if audio is None or not audio.exists() or audio.suffix.lower() not in AUDIO_EXT:
            log(f"preview: {it['id']} has no audio asset yet, no speech key frame")
            continue
        try:
            from .speech import replace_speech
            wd = project_dir / "engine_cache" / f"speech_{_hash(it['momentId'], str(audio), audio.stat().st_size)}"
            s0, s1, mode, span, new_audio = _speech_args(it, m, audio, assets)
            if mode == "full":
                log(f"preview: {it['id']} is a full re-voice (whole-window lip sync is paid), no key frame; render it")
                continue
            t_mid = (s0 + s1) / 2
            kd = out_dir / f"{m['id']}_speech"
            import os
            pm = (it.get("replace") or {}).get("lipsyncModel") or os.environ.get("RECAST_PREVIEW_LIPSYNC_MODEL")
            pm = {"sync-2": "fal-ai/sync-lipsync/v2", "sync-3": "fal-ai/sync-lipsync/v3",
                  "latentsync": "fal-ai/latentsync"}.get(pm, pm)
            r = replace_speech(src, s0, s1, new_audio, wd / "unused.mp4", lipsync=True, work_dir=wd, model=pm,
                               progress=_sub(progress, a, b), keyframe=t_mid, keyframe_dir=kd, mode=mode, span=span)
            frames.append({"momentId": m["id"], "before": r["before"], "after": r["after"], "t": r["t"]})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            log(f"preview for {it['id']} failed: {type(e).__name__}: {str(e)[:200]}")
    return frames
