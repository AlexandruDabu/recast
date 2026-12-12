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
TAKES = 3
VOICE_V = 2         # generated audio from older delivery settings is regenerated at render time


def _sync_plan_line(pid: str, item_id: str, requested: str, final: str, fit: dict) -> None:
    """Reflect the fitted line in plan.json (only if that item still asks for the same line)."""
    plan = storage.load_list(pid, "plan.json")
    hit = False
    for it in plan:
        if it.get("id") == item_id and (it.get("newLine") or "").strip() in (requested, final):
            it["newLine"], it["fit"], hit = final, fit, True
    if hit:
        storage.save_list(pid, "plan.json", plan)


def _gen_voice(job: Job, p: dict, item: dict, m: dict, prompt: str | None) -> dict:
    """newLine -> cloned-voice audio that fits the moment's slot and sounds like him.

    Speed stays within voice.SPEED_MIN..SPEED_MAX (±8%); a line that can't fit at the cap is rewritten shorter by
    Claude (max FIT_REWRITES). Request stitching passes the real sentences before/after the slot. TAKES takes are
    generated; we keep the one that fits and whose pitch median/range is closest to the creator's original line.
    Settings, takes and the pick reason go on the asset and plan item as `fit`."""
    import random
    from concurrent.futures import ThreadPoolExecutor as Pool

    from . import director
    requested = (prompt or item.get("newLine") or "").strip()
    if not requested:
        raise JobFailed("plan item has no newLine to speak")
    job.progress(0.05, "voice", "preparing creator voice")
    vid, vname, cloned = voice.ensure_voice(p, job.log)
    slot = m["end"] - m["start"]
    prev, nxt = voice.stitch_context(p, m)
    ref = voice.reference_pitch(p, m)
    if ref:
        job.log(f"original line pitch: median {ref['f0Hz']:.0f} Hz, range {ref['rangeSt']:.1f} st ({ref['source']})")
    aid = storage.new_id("a")
    adir = _asset_dir(p["id"])
    out = adir / f"{aid}.mp3"
    text, rewrites = requested, 0
    rounds = []

    def one(k: int, speed: float, seed: int) -> dict:
        f = adir / f"_{aid}_r{rewrites}_t{k}.mp3"
        voice.tts(vid, text, f, language=voice.language_code(p, text), speed=speed, previous_text=prev,
                  next_text=nxt, seed=seed)
        d = media.probe_audio_duration(f)
        ps = voice.pitch_stats(f)
        return {"path": f, "take": k + 1, "seed": seed, "speed": round(speed, 3), "durationSec": round(d, 2),
                "ratio": round(d / max(slot, 0.01), 3), "f0Hz": ps and ps["f0Hz"], "rangeSt": ps and ps["rangeSt"],
                "pitchDist": voice.pitch_distance(ps, ref)}

    def rewrite(spoken: float) -> bool:
        nonlocal text, rewrites
        syl = director._syll(text)
        max_syl = max(3, int(syl * slot / spoken * (0.95 - 0.05 * rewrites)))
        job.progress(0.6 + 0.1 * rewrites, "fit", f"line can't fit at speed <= {voice.SPEED_MAX} "
                     f"({spoken:.2f}s for {slot:.2f}s) -> rewrite to <= {max_syl} syllables")
        try:
            new = director.shorten_line(p, m, text, max_syl, spoken, slot)
        except Exception as e:  # noqa: BLE001
            job.log(f"fit: rewrite failed ({type(e).__name__}: {str(e)[:120]})")
            return False
        if not new or new == text:
            return False
        text, rewrites = new, rewrites + 1
        job.log(f'fit #{rewrites}: "{new}"')
        return True

    while True:
        job.progress(0.3 + 0.1 * rewrites, "tts", f"speaking {len(text)} chars with {vname} (probe at speed 1.0)")
        probe = one(0, 1.0, random.randint(1, 2**31))
        natural = probe["durationSec"]
        best_case = natural / voice.SPEED_MAX
        if best_case > slot * FIT_TRIGGER and rewrites < FIT_REWRITES and rewrite(best_case):
            probe["path"].unlink(missing_ok=True)
            continue
        speed = 1.0 if abs(natural / slot - 1) <= 0.04 else max(voice.SPEED_MIN, min(voice.SPEED_MAX, natural / slot))
        job.progress(0.75, "tts", f"{TAKES} takes at speed {speed:.2f} (natural {natural:.2f}s, slot {slot:.2f}s)")
        seeds = [random.randint(1, 2**31) for _ in range(TAKES)]
        if speed == 1.0:
            takes = [probe] + list(Pool(TAKES).map(lambda k: one(k, 1.0, seeds[k]), range(1, TAKES)))
        else:
            probe["path"].unlink(missing_ok=True)
            takes = list(Pool(TAKES).map(lambda k: one(k, speed, seeds[k]), range(TAKES)))
        rounds.append(takes)
        for t in takes:
            job.log(f"take {t['take']}: {t['durationSec']:.2f}s (x{t['ratio']:.2f}), pitch {t['f0Hz']} Hz / "
                    f"{t['rangeSt']} st, dist {t['pitchDist']}")
        fitting = [t for t in takes if FIT_MIN <= t["ratio"] <= FIT_MAX]
        if not fitting and min(t["ratio"] for t in takes) > FIT_MAX and rewrites < FIT_REWRITES \
                and rewrite(min(t["durationSec"] for t in takes)):
            continue
        break

    takes = rounds[-1]
    fitting = [t for t in takes if FIT_MIN <= t["ratio"] <= FIT_MAX]
    if fitting:
        pick = min(fitting, key=lambda t: (t["pitchDist"] if t["pitchDist"] is not None else 99, abs(t["ratio"] - 1)))
        why = (f"take {pick['take']}/{len(takes)}: fits x{pick['ratio']:.2f}"
               + (f"; pitch {pick['f0Hz']:.0f} Hz / range {pick['rangeSt']:.1f} st vs original {ref['f0Hz']:.0f} Hz / "
                  f"{ref['rangeSt']:.1f} st (closest of {len(fitting)} fitting)" if ref and pick["f0Hz"] else ""))
    else:
        pick = min(takes, key=lambda t: abs(t["ratio"] - 1))
        why = f"take {pick['take']}/{len(takes)}: none fit, closest duration x{pick['ratio']:.2f}"
    pick["path"].replace(out)
    for rs in rounds:
        for t in rs:
            if t is not pick:
                t["path"].unlink(missing_ok=True)
    dur = pick["durationSec"]
    ratio = pick["ratio"]
    fit = {"v": VOICE_V, "ratio": ratio, "durationSec": dur, "slotSec": round(slot, 2), "rewrites": rewrites,
           "ok": ratio <= FIT_MAX, "pick": why,
           "voice": {"model": voice.TTS_MODEL, **voice.VOICE_SETTINGS, "speed": pick["speed"],
                     "stitching": {"previous": prev[-80:], "next": nxt[:80]}},
           "original": ref, "takes": [{k: t[k] for k in ("take", "durationSec", "ratio", "f0Hz", "rangeSt", "pitchDist",
                                                         "speed", "seed")} for t in takes]}
    job.log(f"picked {why}")
    a = {"id": aid, "projectId": p["id"], "kind": "audio", "source": "generated",
         "url": storage.files_url(p["id"], f"assets/{out.name}"),
         "label": f"{'Cloned' if cloned else 'Stock'} voice · {m['title']}", "forMomentId": m["id"],
         "planItemId": item["id"], "text": text, "durationSec": dur, "targetSec": round(slot, 2),
         "voice": vname, "fit": fit, "createdAt": storage.now_iso()}
    if text != requested:
        a["requestedText"] = requested
    storage.add_asset(p["id"], a)
    _sync_plan_line(p["id"], item["id"], requested, text, fit)
    return {"assetIds": [aid], "assetId": aid, "newLine": text, "fit": fit}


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
