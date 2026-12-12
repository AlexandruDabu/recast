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

from . import jobs, media, storage, voice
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


FIT_MAX = 1.10   # engine trims anything >15% over; we aim for <=10% over the slot
FIT_REWRITES = 2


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
    """newLine -> cloned-voice audio that fits the moment's slot.
    TTS (speed-fitted, max 1.2x); if still > slot x1.10, Claude rewrites the line shorter (tighter syllable target)
    and we re-speak, up to FIT_REWRITES times. The final ratio goes on the asset and the plan item as `fit`."""
    from . import director
    requested = (prompt or item.get("newLine") or "").strip()
    if not requested:
        raise JobFailed("plan item has no newLine to speak")
    job.progress(0.05, "voice", "preparing creator voice")
    vid, vname, cloned = voice.ensure_voice(p, job.log)
    slot = m["end"] - m["start"]
    tl = p.get("transcript", [])
    prev = " ".join(l["text"] for l in tl if l["end"] <= m["start"] + 0.05)[-300:]
    nxt = " ".join(l["text"] for l in tl if l["start"] >= m["end"] - 0.05)[:300]
    aid = storage.new_id("a")
    out = _asset_dir(p["id"]) / f"{aid}.mp3"
    job.progress(0.6, "tts", f"speaking {len(requested)} chars with {vname}")
    text = requested
    _, dur = voice.speak_fitted(vid, text, slot, out, job.log, language=voice.language_code(p, text),
                                previous_text=prev, next_text=nxt)
    job.log(f"audio {dur:.2f}s (slot {slot:.2f}s, x{dur / max(slot, 0.01):.2f})")
    rewrites = 0
    for k in range(FIT_REWRITES):
        if slot <= 0 or dur <= slot * FIT_MAX:
            break
        syl = director._syll(text)
        max_syl = max(3, int(syl * slot / dur * (0.95 - 0.05 * k)))
        job.progress(0.75 + 0.1 * k, "fit", f"line too long (x{dur / slot:.2f}) -> rewrite to <= {max_syl} syllables")
        try:
            new = director.shorten_line(p, m, text, max_syl, dur, slot)
        except Exception as e:  # noqa: BLE001
            job.log(f"fit: rewrite failed ({type(e).__name__}: {str(e)[:120]})")
            break
        if not new or new == text:
            break
        tmp = out.with_name(f"{aid}_fit{k + 1}.mp3")
        _, d2 = voice.speak_fitted(vid, new, slot, tmp, job.log, language=voice.language_code(p, new),
                                   previous_text=prev, next_text=nxt)
        rewrites += 1
        job.log(f'fit #{k + 1}: "{new}" -> {d2:.2f}s (x{d2 / slot:.2f})')
        if d2 < dur:
            tmp.replace(out)
            text, dur = new, d2
        else:
            tmp.unlink(missing_ok=True)
    ratio = round(dur / max(slot, 0.01), 3)
    fit = {"ratio": ratio, "durationSec": round(dur, 2), "slotSec": round(slot, 2), "rewrites": rewrites,
           "ok": ratio <= FIT_MAX}
    if text != requested:
        job.log(f"fit: final line x{ratio:.2f} after {rewrites} rewrite(s)")
    a = {"id": aid, "projectId": p["id"], "kind": "audio", "source": "generated",
         "url": storage.files_url(p["id"], f"assets/{out.name}"),
         "label": f"{'Cloned' if cloned else 'Stock'} voice · {m['title']}", "forMomentId": m["id"],
         "planItemId": item["id"], "text": text, "durationSec": round(dur, 2), "targetSec": round(slot, 2),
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
    return fal_client.subscribe(model, arguments=args, with_logs=False)


def _gen_images(job: Job, p: dict, item: dict, m: dict, prompt: str | None, n: int = 4) -> dict:
    if not FAL_KEY:
        raise JobFailed("FAL_KEY missing")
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
