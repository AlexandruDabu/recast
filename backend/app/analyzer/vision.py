"""Stage 6: Claude vision.

(a) plate inventory: on each locked shot's median clean plate, list every static promo object
    (products, logos, printed text) with tight PIXEL boxes. Boxes are then refined with a zoomed
    crop pass (Claude is more precise on a 2x crop than on the full frame).
(b) frame batches (Sonnet): per sampled frame, the dynamic stuff: handheld products, screens,
    overlays/captions/CTA cards, face/mouth visibility, which static items are occluded.
All coordinates are requested in pixels and normalized here (see claude-api vision-coordinates)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import cv2
from pydantic import BaseModel, Field

from .. import llm, storage
from ..config import MODEL_PLANNER, MODEL_VISION

Category = Literal["product", "logo", "screen", "caption", "cta", "price", "brand_text", "other"]


class PxBox(BaseModel):
    x1: int
    y1: int
    x2: int
    y2: int


class PlateItem(BaseModel):
    id: str = Field(description="short id, e.g. 'p1'")
    label: str = Field(description="specific name as printed, e.g. 'Deluxe Cheesecake Salted Caramel box'")
    category: Category
    brand: str = Field(description="brand/sub-brand printed or clearly implied, '' if unknown")
    visible_text: str = Field(description="text printed on it, as read")
    box: PxBox
    shape: Literal["rigid_flat", "rigid_box", "jar_or_cup", "flexible_bag", "bottle_or_can", "other"]
    partly_hidden_by: str = Field(description="what overlaps it in this image ('' if fully visible)")


class PlateInventory(BaseModel):
    scene: str = Field(description="one sentence describing the set")
    items: list[PlateItem]
    group_box: PxBox = Field(description="box around ALL promo products together (the whole display)")


class FrameObject(BaseModel):
    label: str
    category: Category
    brand: str
    visible_text: str
    box: PxBox
    state: Literal["static_on_surface", "handheld", "worn", "overlay", "on_screen", "background", "moving"]
    shape: Literal["rigid_flat", "rigid_box", "jar_or_cup", "flexible_bag", "bottle_or_can", "screen", "text_overlay", "other"]
    matches_static_id: str = Field(description="id of the static inventory item this is, '' if not one of them")


class FrameDet(BaseModel):
    t: float
    objects: list[FrameObject] = Field(description="promo-relevant objects NOT already in the static inventory, "
                                                    "plus static items whose state changed (picked up, moved)")
    occluded_static_ids: list[str] = Field(description="static inventory ids that are hidden/covered in this frame")
    face_visible: bool
    mouth_visible: bool
    looking_at_camera: bool
    action: str = Field(description="what the person is doing, <= 12 words")


class FrameBatch(BaseModel):
    frames: list[FrameDet]


class Refined(BaseModel):
    found: bool
    box: PxBox


class RefineBatch(BaseModel):
    crops: list[Refined]


PLATE_SYSTEM = """You are the vision stage of a video ad analyzer. You get the median "clean plate" of a locked-off
camera shot (moving people are averaged away, so a smeared silhouette may remain; ignore it). List every STATIC
promotional object: each separate product/package, each printed brand logo/wordmark (one entry per printed instance,
category 'logo'), price tags, posters, screens. Do NOT list plants, furniture, laptops/electronics without visible
branding, or the smeared person.

Boxes are ABSOLUTE PIXEL coordinates (x1,y1 top-left, x2,y2 bottom-right) in the image as given (its size is stated).
Make boxes TIGHT to the object's visible outline (the package edges, not the surrounding area); include transparent
lids/sleeves that belong to the package. If objects are stacked, give each its own box; boxes may touch but should not
include the neighbour. OCR hints with exact pixel boxes are provided: printed text lies INSIDE its package, use it to
anchor and to read names correctly (OCR may misspell; fix obvious errors like 'Delixe' -> 'Deluxe')."""

FRAMES_SYSTEM = """You are the vision stage of a video ad analyzer. For each frame you get its timestamp, the OCR text
found on it (pixel boxes) and an inventory of STATIC objects already known for this shot (with ids). Report per frame:
- objects: promo-relevant things NOT in the static inventory (handheld products, products shown to camera, phone/laptop
  screens showing an app or site, on-screen captions/titles/lower-thirds, CTA cards, price/discount text, QR codes,
  worn logos) with TIGHT absolute pixel boxes; and static inventory items whose state changed (picked up/moved),
  with matches_static_id set.
- occluded_static_ids: static items covered (e.g. by a hand or arm) in this frame.
- face_visible / mouth_visible / looking_at_camera and a short action.
Boxes are absolute pixels in the frame as given (size stated per frame). Be literal: only what is visible."""

REFINE_SYSTEM = """You tighten bounding boxes. Each image is a zoomed crop around one object; the object's name is given.
Return the TIGHT box of exactly that object (its physical outline incl. lid/sleeve) in ABSOLUTE PIXELS of THAT crop
image (its size is stated). If it is not visible, found=false."""


def _ocr_hint(items: list[dict], W: int, H: int, limit: int = 60) -> str:
    rows = []
    for it in items[:limit]:
        x1, y1 = int(it["x"] * W), int(it["y"] * H)
        x2, y2 = int((it["x"] + it["w"]) * W), int((it["y"] + it["h"]) * H)
        rows.append(f'"{it["text"]}" [{x1},{y1},{x2},{y2}]')
    return "; ".join(rows) if rows else "(none)"


def _norm_box(b: PxBox | dict, W: int, H: int, ox: int = 0, oy: int = 0, s: float = 1.0) -> dict:
    d = b.model_dump() if isinstance(b, BaseModel) else b
    x1 = ox + min(d["x1"], d["x2"]) / s
    x2 = ox + max(d["x1"], d["x2"]) / s
    y1 = oy + min(d["y1"], d["y2"]) / s
    y2 = oy + max(d["y1"], d["y2"]) / s
    x1, x2 = max(0, min(W, x1)), max(0, min(W, x2))
    y1, y2 = max(0, min(H, y1)), max(0, min(H, y2))
    return {"x": round(x1 / W, 4), "y": round(y1 / H, 4), "w": round((x2 - x1) / W, 4), "h": round((y2 - y1) / H, 4)}


def plate_inventory(pdir: Path, shot: dict, ocr_items: list[dict], log) -> dict:
    img = cv2.imread(str(pdir / shot["plate"]))
    H, W = img.shape[:2]
    content = [
        {"type": "text", "text": f"Clean plate of shot {shot['id']} ({shot['start']:.1f}-{shot['end']:.1f}s), image size {W}x{H}px."},
        llm.image_block(pdir / shot["plate"]),
        {"type": "text", "text": "OCR hints (text [x1,y1,x2,y2] px): " + _ocr_hint(ocr_items, W, H)},
    ]
    inv, usage = llm.structured(MODEL_PLANNER, PLATE_SYSTEM, content, PlateInventory, effort="high", max_tokens=16000)
    log(f"plate {shot['id']}: {len(inv.items)} static items ({usage['model']}, {usage['in']}+{usage['out']} tok)")
    items = [i.model_dump() for i in inv.items]
    items = refine_boxes(pdir / shot["plate"], items, log)
    for it in items:
        it["norm"] = _norm_box(it["box"], W, H)
    return {"shot": shot["id"], "scene": inv.scene, "size": [W, H], "items": items,
            "group": _norm_box(inv.group_box, W, H)}


def refine_boxes(image_path: Path, items: list[dict], log, margin: float = 0.35, target: int = 900) -> list[dict]:
    """Zoomed second look per object: crop box+margin, upscale to ~target px, ask for the tight box."""
    img = cv2.imread(str(image_path))
    H, W = img.shape[:2]
    crops, metas = [], []
    tmp = image_path.parent / "_crops"
    tmp.mkdir(exist_ok=True)
    for i, it in enumerate(items):
        b = it["box"]
        bw, bh = max(4, b["x2"] - b["x1"]), max(4, b["y2"] - b["y1"])
        x1 = int(max(0, b["x1"] - bw * margin)); x2 = int(min(W, b["x2"] + bw * margin))
        y1 = int(max(0, b["y1"] - bh * margin)); y2 = int(min(H, b["y2"] + bh * margin))
        crop = img[y1:y2, x1:x2]
        s = min(3.0, target / max(crop.shape[:2]))
        crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
        p = tmp / f"crop_{i}.jpg"
        cv2.imwrite(str(p), crop, [cv2.IMWRITE_JPEG_QUALITY, 93])
        crops.append((p, crop.shape[1], crop.shape[0], it["label"]))
        metas.append((x1, y1, s))
    if not crops:
        return items
    content = []
    for k, (p, cw, ch, label) in enumerate(crops):
        content.append({"type": "text", "text": f"Crop {k}: '{label}', size {cw}x{ch}px."})
        content.append(llm.image_block(p))
    content.append({"type": "text", "text": f"Return exactly {len(crops)} entries in crop order."})
    try:
        res, usage = llm.structured(MODEL_VISION, REFINE_SYSTEM, content, RefineBatch, effort="medium", max_tokens=8000)
    except Exception as e:  # noqa: BLE001
        log(f"box refine skipped ({e})")
        return items
    n_ok = 0
    for it, r, (x1, y1, s) in zip(items, res.crops, metas):
        if not r.found:
            continue
        nb = {"x1": int(x1 + r.box.x1 / s), "y1": int(y1 + r.box.y1 / s),
              "x2": int(x1 + r.box.x2 / s), "y2": int(y1 + r.box.y2 / s)}
        ob = it["box"]
        # accept only sane refinements (same object: big overlap with the coarse box)
        ix = max(0, min(nb["x2"], ob["x2"]) - max(nb["x1"], ob["x1"]))
        iy = max(0, min(nb["y2"], ob["y2"]) - max(nb["y1"], ob["y1"]))
        inter = ix * iy
        area_n = max(1, (nb["x2"] - nb["x1"]) * (nb["y2"] - nb["y1"]))
        area_o = max(1, (ob["x2"] - ob["x1"]) * (ob["y2"] - ob["y1"]))
        if inter / min(area_n, area_o) > 0.6 and 0.4 < area_n / area_o < 2.0:
            it["coarse_box"] = ob
            it["box"] = nb
            n_ok += 1
    log(f"refined {n_ok}/{len(items)} boxes with zoomed crops")
    return items


def frame_batches(pdir: Path, frames: list[dict], ocr_frames: dict[float, list[dict]], inventories: dict,
                  log, batch: int = 6, max_frames: int = 90) -> list[dict]:
    if len(frames) > max_frames:  # long videos: evenly subsample, keep shot starts
        keep = {f["t"] for f in frames if f["kind"] == "shot-start"}
        step = len(frames) / max_frames
        keep |= {frames[int(i * step)]["t"] for i in range(max_frames)}
        frames = [f for f in frames if f["t"] in keep]
    batches = [frames[i:i + batch] for i in range(0, len(frames), batch)]

    def inv_text(shot_id: str) -> str:
        inv = inventories.get(shot_id)
        if not inv:
            return "(no static inventory for this shot)"
        return "; ".join(f'{it["id"]}={it["label"]} [{it["box"]["x1"]},{it["box"]["y1"]},{it["box"]["x2"]},{it["box"]["y2"]}]'
                         for it in inv["items"])

    first = cv2.imread(str(pdir / frames[0]["file"])) if frames else None
    H, W = first.shape[:2] if first is not None else (1080, 1920)

    def one(fs: list[dict]) -> list[dict]:
        content = []
        for f in fs:
            content.append({"type": "text", "text": (
                f"Frame t={f['t']:.2f}s (shot {f['shot']}), {W}x{H}px. Static inventory: {inv_text(f['shot'])}. "
                f"OCR: {_ocr_hint(ocr_frames.get(f['t'], []), W, H, 40)}")})
            content.append(llm.image_block(pdir / f["file"]))
        content.append({"type": "text", "text": f"Return exactly {len(fs)} frames, same order, t copied from above."})
        res, usage = llm.structured(MODEL_VISION, FRAMES_SYSTEM, content, FrameBatch, effort="medium", max_tokens=16000)
        out = []
        for f, fd in zip(fs, res.frames):
            d = fd.model_dump()
            d["t"] = f["t"]
            for o in d["objects"]:
                o["norm"] = _norm_box(o["box"], W, H)
            out.append(d)
        log(f"vision t={fs[0]['t']:.1f}-{fs[-1]['t']:.1f}s: {sum(len(d['objects']) for d in out)} objects")
        return out

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for r in ex.map(one, batches):
            results.extend(r)
    results.sort(key=lambda d: d["t"])
    return results


def _plate_groups(pdir: Path, shots: list[dict], max_groups: int = 6, thr: float = 14.0) -> list[list[dict]]:
    """Group locked shots whose clean plates show the same set (reaction videos cut back to the same camera
    many times), so the static inventory is computed once per set. Longest sets first, capped."""
    cands = [s for s in shots if s.get("plate") and s.get("camera") in ("locked", "slight-drift")
             and s["end"] - s["start"] >= 2.0]
    groups: list[tuple[object, list[dict]]] = []
    for s in cands:
        img = cv2.imread(str(pdir / s["plate"]), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        th = cv2.resize(img, (96, 54), interpolation=cv2.INTER_AREA).astype("float32")
        for rep, members in groups:
            if float(abs(th - rep).mean()) < thr:
                members.append(s)
                break
        else:
            groups.append((th, [s]))
    out = sorted((m for _, m in groups), key=lambda m: -sum(x["end"] - x["start"] for x in m))
    return out[:max_groups]


def run_vision(pdir: Path, frames: list[dict], shots: list[dict], ocr: dict, log, progress=None) -> dict:
    inventories = {}
    groups = _plate_groups(pdir, shots)
    if len(groups) > 1 or any(len(g) > 1 for g in groups):
        log(f"clean plates: {sum(len(g) for g in groups)} locked shots -> {len(groups)} distinct set(s)")
    for g in groups:
        rep = max(g, key=lambda x: x["end"] - x["start"])
        inv = plate_inventory(pdir, rep, ocr.get("plates", {}).get(rep["id"], []), log)
        for s in g:
            inventories[s["id"]] = {**inv, "shot": s["id"], "sameSetAs": rep["id"] if s is not rep else None}
    if progress:
        progress()
    ocr_frames = {f["t"]: f["items"] for f in ocr.get("frames", [])}
    dets = frame_batches(pdir, frames, ocr_frames, inventories, log)
    data = {"inventories": inventories, "frames": dets}
    storage.write_json(pdir / "analysis" / "vision.json", data)
    return data
