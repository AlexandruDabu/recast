"""Assets: uploads + generation jobs.

generate (POST /assets/generate {planItemId, prompt?, plan?}) -> Job, result {assetIds, assetId}:
- speech/cta items: 1 audio asset = newLine spoken in the creator's cloned voice (stock fallback), duration-fitted.
- visual items: 4 image options from fal (nano-banana-pro/edit) conditioned on the ORIGINAL crop of the moment
  (clean plate when available), so angle/light/layout match."""
import mimetypes
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import httpx

from . import health, jobs, media, storage, voice
from .config import FAL_KEY
from .jobs import Job, JobFailed
from .models import clean

IMAGE_MODEL = "fal-ai/nano-banana-pro/edit"
IMAGE_MODEL_FALLBACK = "fal-ai/nano-banana/edit"
KIND_BY_EXT = {".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image",
               ".svg": "logo", ".mp4": "video", ".mov": "video", ".webm": "video", ".m4v": "video",
               ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".aac": "audio", ".ogg": "audio"}


def _asset_dir(pid: str) -> Path:
    d = storage.project_dir(pid) / "assets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_upload(pid: str, f, label: str = "", for_moment=None) -> dict:
    name = Path(f.filename or "file").name
    ext = Path(name).suffix.lower() or (mimetypes.guess_extension(getattr(f, "content_type", "") or "") or "")
    aid = storage.new_id("a")
    dst = _asset_dir(pid) / f"{aid}{ext}"
    with open(dst, "wb") as out:
        shutil.copyfileobj(f.file, out, 1 << 20)
    kind = KIND_BY_EXT.get(ext, "image")
    if kind == "image" and re.search(r"logo|wordmark", f"{label} {name}", re.I):
        kind = "logo"
    a = {"id": aid, "projectId": pid, "kind": kind, "source": "upload",
         "url": storage.files_url(pid, f"assets/{dst.name}"), "label": label or Path(name).stem,
         "forMomentId": str(for_moment) if for_moment else None, "createdAt": storage.now_iso()}
    storage.add_asset(pid, clean(a))
    return clean(a)


def asset_paths(pid: str) -> dict[str, Path]:
    """assetId -> local file path (for the engine)."""
    out = {}
    for a in storage.load_assets(pid):
        rel = a["url"].split(f"/files/{pid}/", 1)[-1]
        out[a["id"]] = storage.project_dir(pid) / rel
    return out


# ---------------- generation ----------------

def start_generate(p: dict, plan_item_id: str, prompt: str | None, client_plan: list | None) -> dict:
    plan = storage.load_list(p["id"], "plan.json")
    item = next((x for x in plan if x.get("id") == plan_item_id), None)
    if item is None and isinstance(client_plan, list):
        item = next((x for x in client_plan if isinstance(x, dict) and x.get("id") == plan_item_id), None)
    if item is None:
        from fastapi import HTTPException
        raise HTTPException(404, f"plan item '{plan_item_id}' not found (send `plan` with the request)")
    moment = next((m for m in p["moments"] if m["id"] == item.get("momentId")), None)
    if moment is None:
        from fastapi import HTTPException
        raise HTTPException(400, f"plan item '{plan_item_id}' references unknown moment '{item.get('momentId')}'")
    job = Job("asset", p["id"])
    job.data["planItemId"] = plan_item_id
    kind = "voice" if moment["lane"] in ("speech", "cta") else "images"
    jobs.spawn(job, "asset", {"kind": kind, "item": item, "prompt": prompt})
    return job.public()


FIT_MAX = 1.10      # engine trims anything >15% over; we aim for <=10% over the slot
FIT_MIN = 0.85
FIT_TRIGGER = 1.05  # rewrite as soon as the line can't fit at the capped speed (don't lean on speed-up)
FIT_REWRITES = 2
TAKES_WORDS = 5
TAKES_SENTENCE = 3
VOICE_V = 3         # generated audio from older pipelines is regenerated at render time


def _sync_plan_line(pid: str, item_id: str, requested: str, final: str, extra: dict) -> None:
    """Reflect the voiced line (+ fit/replace) in plan.json if that item still asks for the same line."""
    plan = storage.load_list(pid, "plan.json")
    hit = False
    for it in plan:
        if it.get("id") == item_id and (it.get("newLine") or "").strip() in (requested, final):
            it["newLine"], hit = final, True
            it.update(extra)
    if hit:
        storage.save_list(pid, "plan.json", plan)


def _semi(a: float | None, b: float | None) -> float | None:
    return abs(voice.st(a) - voice.st(b)) if a and b else None


def _score(t: dict, joins: dict, orig: dict | None, words_mode: bool) -> float:
    """Lower is better: pitch continuity at the joins + closeness to his original pitch (semitones)."""
    parts = []
    jb, ja = _semi(t.get("f0Start"), joins.get("beforeHz")), _semi(t.get("f0End"), joins.get("afterHz"))
    if jb is not None:
        parts.append(jb)
    if ja is not None:
        parts.append(0.5 * ja)
    if orig and t.get("medSt") is not None:
        parts.append(abs(t["medSt"] - orig["medSt"]) + (0 if words_mode else 0.5 * abs(t["rangeSt"] - orig["rangeSt"])))
    return round(sum(parts), 2) if parts else 99.0


def _gen_voice(job: Job, p: dict, item: dict, m: dict, prompt: str | None) -> dict:
    """newLine -> cloned-voice audio for exactly the span that changes (CONTRACT §4.1, PlanItem.replace).

    words mode: only the changed words (e.g. the brand) are spoken, stitched to his words before/after, TAKES_WORDS
    takes; sentence mode: the rewritten line (+ adjacent short sentences to reach real pauses), speed within ±8%,
    Claude rewrites shorter if it can't fit, TAKES_SENTENCE takes. Takes are timestamp-trimmed WAVs; the pick is the
    take that fits with the best pitch continuity at the joins and pitch closest to his original words."""
    import random
    from concurrent.futures import ThreadPoolExecutor as Pool

    from . import director, lines
    requested = (prompt or item.get("newLine") or "").strip()
    if not requested:
        raise JobFailed("plan item has no newLine to speak")
    rp = lines.plan(p, m, requested)
    if rp is None:
        raise JobFailed("newLine is identical to what he says: nothing to re-voice")
    words_mode = rp["mode"] == "words"
    job.progress(0.05, "voice", f"{rp['mode']} mode: '{rp['original'][:60]}' -> '{rp['text'][:60]}' "
                                f"(span {rp['start']:.2f}-{rp['end']:.2f}s)")
    vid, vname, cloned = voice.ensure_voice(p, job.log)
    ref_audio = voice.reference_audio(p)
    joins = {"beforeHz": voice.median_hz(ref_audio, rp["start"] - 0.25, rp["start"]),
             "afterHz": voice.median_hz(ref_audio, rp["end"], rp["end"] + 0.25)}
    orig = voice.reference_pitch(p, m, rp["speechStart"], rp["speechEnd"])
    job.log(f"his pitch: {joins['beforeHz']} Hz before the span, {joins['afterHz']} Hz after, "
            f"{orig and orig['f0Hz']} Hz on '{rp['original'][:40]}'")
    adir = _asset_dir(p["id"])
    orig_len = rp["speechEnd"] - rp["speechStart"]
    # words: the new words may use his pause after the brand; sentence: his speech length of the span
    slot = (rp["end"] - 0.05 - rp["speechStart"]) if words_mode else orig_len
    # ratio = new voice length / his original words (words mode) or / the slot (sentence mode)
    line, text, rewrites = requested, rp["text"], 0
    lang = voice.language_code(p, requested)

    def one(speed: float) -> dict:
        tid = storage.new_id("a")
        seed = random.randint(1, 2**31)
        r = voice.tts_timed(vid, text, adir / f"{tid}.wav", language=lang, speed=speed, previous_text=rp["before"],
                            next_text=rp["after"], seed=seed)
        ps = voice.pitch_stats(r["path"]) or {}
        t = {"id": tid, "path": r["path"], "seed": seed, "speed": round(speed, 3), "durationSec": r["durationSec"],
             "voiceSec": r["voiceSec"], "ratio": round(r["voiceSec"] / max(orig_len if words_mode else slot, 0.01), 3),
             **{k: ps.get(k) for k in ("f0Hz", "medSt", "rangeSt", "f0Start", "f0End")}}
        t["score"] = _score(t, joins, orig, words_mode)
        return t

    def rewrite(spoken: float) -> bool:
        nonlocal line, text, rewrites
        syl_line = director._syll(line)
        fixed = director._syll(rp.get("prefix", "") + " " + rp.get("suffix", ""))
        budget = (director._syll(text)) * slot / spoken * (0.95 - 0.05 * rewrites) - fixed
        max_syl = max(3, int(min(budget, syl_line - 1)))
        job.progress(0.4 + 0.1 * rewrites, "fit", f"line can't fit at speed <= {voice.SPEED_MAX} ({spoken:.2f}s for "
                     f"{slot:.2f}s) -> rewrite to <= {max_syl} syllables")
        try:
            new = director.shorten_line(p, m, line, max_syl, spoken, slot)
        except Exception as e:  # noqa: BLE001
            job.log(f"fit: rewrite failed ({type(e).__name__}: {str(e)[:120]})")
            return False
        if not new or new == line:
            return False
        line, rewrites = new, rewrites + 1
        text = " ".join(x for x in (rp.get("prefix", ""), line, rp.get("suffix", "")) if x)
        job.log(f'fit #{rewrites}: "{new}"')
        return True

    rounds, speed = [], 1.0
    while True:
        if words_mode:
            job.progress(0.3, "tts", f"{TAKES_WORDS} takes of '{text}' stitched to '...{rp['before'][-30:]}' / "
                                     f"'{rp['after'][:30]}...'")
            with Pool(voice.MAX_CONCURRENT) as ex:
                takes = list(ex.map(lambda _: one(1.0), range(TAKES_WORDS)))
            if not any(t["voiceSec"] <= slot for t in takes) and not rounds:
                rounds.append(takes)
                speed = voice.SPEED_MAX
                job.log(f"no take fits the {slot:.2f}s gap -> retry at speed {speed}")
                with Pool(voice.MAX_CONCURRENT) as ex:
                    takes = list(ex.map(lambda _: one(speed), range(TAKES_WORDS)))
            rounds.append(takes)
            break
        job.progress(0.3 + 0.1 * rewrites, "tts", f"probe at speed 1.0 ({len(text)} chars)")
        probe = one(1.0)
        natural = probe["voiceSec"]
        if natural / voice.SPEED_MAX > slot * FIT_TRIGGER and rewrites < FIT_REWRITES and rewrite(natural / voice.SPEED_MAX):
            rounds.append([probe])
            continue
        speed = 1.0 if abs(natural / slot - 1) <= 0.04 else max(voice.SPEED_MIN, min(voice.SPEED_MAX, natural / slot))
        job.progress(0.7, "tts", f"{TAKES_SENTENCE} takes at speed {speed:.2f} (natural {natural:.2f}s, slot {slot:.2f}s)")
        n = TAKES_SENTENCE - (1 if speed == 1.0 else 0)
        with Pool(min(n, voice.MAX_CONCURRENT)) as ex:
            takes = ([probe] if speed == 1.0 else []) + list(ex.map(lambda _: one(speed), range(n)))
        if speed != 1.0:
            rounds.append([probe])
        rounds.append(takes)
        if all(t["ratio"] > FIT_MAX for t in takes) and rewrites < FIT_REWRITES and \
                rewrite(min(t["voiceSec"] for t in takes)):
            continue
        break

    takes = rounds[-1]
    for t in takes:
        job.log(f"take {takes.index(t) + 1}: {t['voiceSec']:.2f}s (x{t['ratio']:.2f}), f0 {t['f0Start']}->{t['f0End']} Hz "
                f"(median {t['f0Hz']}), score {t['score']}")
    fits = (lambda t: t["voiceSec"] <= slot) if words_mode else (lambda t: FIT_MIN <= t["ratio"] <= FIT_MAX)
    ok_takes = [t for t in takes if fits(t)]
    ranked = sorted(ok_takes, key=lambda t: (t["score"], abs(t["ratio"] - 1))) + \
        sorted([t for t in takes if not fits(t)], key=lambda t: abs(t["ratio"] - 1))
    pick = ranked[0]
    k = takes.index(pick) + 1
    jtxt = (f"joins {joins['beforeHz']}->{pick['f0Start']} Hz / {pick['f0End']}->{joins['afterHz']} Hz"
            if joins["beforeHz"] or joins["afterHz"] else "no voiced join reference")
    why = (f"take {k}/{len(takes)}: {pick['voiceSec']:.2f}s " + ("fits the gap" if fits(pick) else "NONE FIT, closest")
           + f"; {jtxt}; pitch {pick['f0Hz']} Hz vs his {orig and orig['f0Hz']} Hz; score {pick['score']} "
           f"(best of {len(ok_takes)} fitting)")
    for rs in rounds[:-1]:
        for t in rs:
            t["path"].unlink(missing_ok=True)
    dur, ratio = pick["voiceSec"], pick["ratio"]
    replace = {k2: rp[k2] for k2 in ("mode", "start", "end", "speechStart", "speechEnd", "original", "before", "after")}
    replace.update(text=text, takes=[t["id"] for t in ranked], joins=joins)
    fit = {"v": VOICE_V, "mode": rp["mode"], "ratio": ratio, "durationSec": round(dur, 2), "slotSec": round(slot, 2),
           "rewrites": rewrites, "ok": fits(pick), "pick": why,
           "span": {k2: rp[k2] for k2 in ("start", "end", "speechStart", "speechEnd")},
           "voice": {"model": voice.TTS_MODEL, **voice.VOICE_SETTINGS, "speed": pick["speed"],
                     "stitching": {"previous": rp["before"][-120:], "next": rp["after"][:120]}},
           "original": orig, "takes": [{k2: t[k2] for k2 in ("id", "voiceSec", "ratio", "f0Hz", "f0Start", "f0End",
                                                              "score", "speed", "seed")} for t in takes]}
    job.log(f"picked {why}")
    label = f"{'Cloned' if cloned else 'Stock'} voice · {m['title']}"
    for t in takes:
        a = {"id": t["id"], "projectId": p["id"], "kind": "audio", "source": "generated",
             "url": storage.files_url(p["id"], f"assets/{t['path'].name}"), "forMomentId": m["id"],
             "planItemId": item["id"], "durationSec": t["durationSec"], "targetSec": round(slot, 2), "voice": vname,
             "voiceSec": t["voiceSec"], "f0Hz": t["f0Hz"], "f0Start": t["f0Start"], "f0End": t["f0End"],
             "createdAt": storage.now_iso()}
        if t is pick:
            a.update(label=label, text=line, spoken=text, fit=fit, replace=replace)
            if line != requested:
                a["requestedText"] = requested
        else:
            a.update(label=f"{label} (take {takes.index(t) + 1})", takeOf=pick["id"], spoken=text)
        storage.add_asset(p["id"], a)
    _sync_plan_line(p["id"], item["id"], requested, line, {"fit": fit, "replace": replace})
    return {"assetIds": [pick["id"]], "assetId": pick["id"], "newLine": line, "fit": fit, "replace": replace}


def _source_crop(p: dict, m: dict, out: Path) -> tuple[Path, dict]:
    """Crop of the moment's boxes (+margin) from the clean plate (or a frame) -> (path, normalized region)."""
    pdir = storage.project_dir(p["id"])
    shots = storage.read_json(pdir / "analysis" / "shots.json", []) or []
    mid_t = (m["start"] + m["end"]) / 2
    shot = next((s for s in shots if s["start"] <= mid_t < s["end"] and s.get("plate")), None)
    boxes = m.get("boxes") or []
    if shot and "static" in m.get("methods", []):
        img = cv2.imread(str(pdir / shot["plate"]))
    else:
        t = m["start"] + min(0.5, (m["end"] - m["start"]) / 2)
        if m.get("track"):  # moving object: use its clearest (largest) tracked view
            k = max(m["track"], key=lambda k: k["w"] * k["h"])
            t, boxes = k["t"], [{"label": m["title"], **{c: k[c] for c in "xywh"}}]
        media.frame_at(pdir / "source.mp4", t, out.with_suffix(".full.jpg"))
        img = cv2.imread(str(out.with_suffix(".full.jpg")))
    H, W = img.shape[:2]
    if boxes:
        x1 = min(b["x"] for b in boxes); y1 = min(b["y"] for b in boxes)
        x2 = max(b["x"] + b["w"] for b in boxes); y2 = max(b["y"] + b["h"] for b in boxes)
        mx, my = (x2 - x1) * 0.12 + 0.01, (y2 - y1) * 0.12 + 0.01
        x1, y1, x2, y2 = max(0, x1 - mx), max(0, y1 - my), min(1, x2 + mx), min(1, y2 + my)
    else:
        x1, y1, x2, y2 = 0, 0, 1, 1
    crop = img[int(y1 * H):int(y2 * H), int(x1 * W):int(x2 * W)]
    cv2.imwrite(str(out), crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return out, {"x": round(x1, 4), "y": round(y1, 4), "w": round(x2 - x1, 4), "h": round(y2 - y1, 4)}


def _fal_run(model: str, args: dict) -> dict:
    import fal_client
    try:
        return fal_client.subscribe(model, arguments=args, with_logs=False)
    except Exception as e:  # noqa: BLE001
        if health.FAL_LOCKED_RE.search(str(e)):
            raise JobFailed(health.FAL_BALANCE_MSG) from e
        raise


def _gen_images(job: Job, p: dict, item: dict, m: dict, prompt: str | None, n: int = 4) -> dict:
    if not FAL_KEY:
        raise JobFailed("FAL_KEY missing")
    if health.fal_locked():
        raise JobFailed(health.FAL_BALANCE_MSG)
    import fal_client
    pid = p["id"]
    adir = _asset_dir(pid)
    job.progress(0.05, "crop", f"cropping original {m['title']} for conditioning")
    src, region = _source_crop(p, m, adir / f"_src_{item['id']}.jpg")
    job.progress(0.15, "upload", "uploading reference crop to fal")
    ref_urls = [fal_client.upload_file(str(src))]
    attached = (item.get("asset") or {}).get("assetId")
    paths = asset_paths(pid)
    if attached and attached in paths and paths[attached].suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        ref_urls.append(fal_client.upload_file(str(paths[attached])))
        job.log("using the attached asset as a second reference")
    labels = ", ".join(b["label"] for b in (m.get("boxes") or [])[:8])
    want = (prompt or (item.get("asset") or {}).get("label") or item.get("change") or "").strip()
    instr = (
        f"Image 1 is a crop from a video frame showing: {m['title']}" + (f" ({labels})" if labels else "") + ". "
        f"Task: {want}. Edit image 1 so the products/branding become the new ones while keeping EXACTLY the same "
        "composition, framing, camera angle, perspective, object sizes and positions, lighting, shadows, reflections, "
        "background and image grain. Packaging must look like real retail packaging with crisp, correctly spelled "
        "text. Do not add or remove objects. Output the full edited crop at the same aspect ratio."
        + (" Image 2 is the reference for the new product/brand look." if len(ref_urls) > 1 else "")
    )
    args = {"prompt": instr, "image_urls": ref_urls, "num_images": n, "output_format": "png", "resolution": "2K"}
    job.progress(0.25, "generate", f"{IMAGE_MODEL}: {n} options")
    try:
        res = _fal_run(IMAGE_MODEL, args)
    except JobFailed:
        raise
    except Exception as e:  # noqa: BLE001
        job.log(f"{IMAGE_MODEL} failed ({type(e).__name__}: {str(e)[:120]}); trying {IMAGE_MODEL_FALLBACK}")
        args.pop("resolution", None)
        res = _fal_run(IMAGE_MODEL_FALLBACK, args)
    imgs = [im["url"] for im in (res.get("images") or []) if im.get("url")]
    if not imgs:
        raise JobFailed("image model returned no images")
    job.progress(0.85, "download", f"saving {len(imgs)} option(s)")

    def dl(url: str) -> str:
        aid = storage.new_id("a")
        ext = ".png" if ".png" in url.split("?")[0] else ".jpg"
        dst = adir / f"{aid}{ext}"
        with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
            r.raise_for_status()
            with open(dst, "wb") as f:
                for ch in r.iter_bytes(1 << 20):
                    f.write(ch)
        return aid, dst

    with ThreadPoolExecutor(4) as ex:
        saved = list(ex.map(dl, imgs))
    kind = "logo" if m["lane"] == "logo" else "image"
    ids = []
    for k, (aid, dst) in enumerate(saved):
        a = {"id": aid, "projectId": pid, "kind": kind, "source": "generated",
             "url": storage.files_url(pid, f"assets/{dst.name}"),
             "label": f"{(item.get('asset') or {}).get('label') or m['title']} · option {k + 1}",
             "forMomentId": m["id"], "planItemId": item["id"], "region": region,
             "sourceCrop": storage.files_url(pid, f"assets/{src.name}"), "createdAt": storage.now_iso()}
        storage.add_asset(pid, a)
        ids.append(aid)
    return {"assetIds": ids, "assetId": ids[0]}
