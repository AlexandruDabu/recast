"""JSON-on-disk storage. Layout: docs/CONTRACT.md §3."""
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PROJECTS_DIR

_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


def safe_id(pid: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,80}", pid or ""):
        raise KeyError(pid)
    return pid


def project_dir(pid: str) -> Path:
    return PROJECTS_DIR / safe_id(pid)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------- projects ----------

def load_project(pid: str) -> dict | None:
    try:
        return read_json(project_dir(pid) / "project.json")
    except KeyError:
        return None


def save_project(p: dict) -> dict:
    with _lock:
        write_json(project_dir(p["id"]) / "project.json", p)
    return p


def update_project(pid: str, **fields) -> dict:
    with _lock:
        p = load_project(pid) or {}
        p.update(fields)
        return save_project(p)


DEMO_ORDER = ("selly-promo", "selly-thanks", "selly-outro", "selly-intro")  # demo clips lead the list (10 s cuts first)


def list_projects() -> list[dict]:
    out = []
    for d in PROJECTS_DIR.iterdir():
        p = read_json(d / "project.json") if d.is_dir() else None
        if p:
            out.append(p)
    out.sort(key=lambda p: p.get("createdAt", ""), reverse=True)  # then newest first
    out.sort(key=lambda p: DEMO_ORDER.index(p["id"]) if p.get("id") in DEMO_ORDER else len(DEMO_ORDER))
    return out


def files_url(pid: str, rel: str) -> str:
    return f"/files/{pid}/{rel}"


def empty_pitch() -> dict:
    return {"format": "", "sponsor": "", "product": "", "claim": "", "cta": "", "audience": "", "language": ""}


def new_project(pid: str, title: str, source: str, creator: str = "") -> dict:
    d = project_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    p = {
        "id": pid,
        "title": title,
        "creator": creator,
        "source": source,
        "video": files_url(pid, "source.mp4"),
        "poster": files_url(pid, "poster.jpg"),
        "duration": 0.0,
        "fps": 0.0,
        "width": 0,
        "height": 0,
        "status": "uploaded",
        "pitch": empty_pitch(),
        "moments": [],
        "transcript": [],
        "suggestions": [],
        "createdAt": now_iso(),
    }
    return save_project(p)


# ---------- chat / plan / assets / renders ----------

def load_list(pid: str, name: str) -> list:
    return read_json(project_dir(pid) / name, []) or []


def save_list(pid: str, name: str, items: list) -> None:
    with _lock:
        write_json(project_dir(pid) / name, items)


def load_assets(pid: str) -> list[dict]:
    return read_json(project_dir(pid) / "assets" / "assets.json", []) or []


def add_asset(pid: str, asset: dict) -> dict:
    with _lock:
        items = load_assets(pid)
        items.append(asset)
        write_json(project_dir(pid) / "assets" / "assets.json", items)
    return asset


def list_renders(pid: str) -> list[dict]:
    rdir = project_dir(pid) / "renders"
    out = []
    if rdir.exists():
        for d in rdir.iterdir():
            r = read_json(d / "render.json")
            if r:
                out.append(r)
    out.sort(key=lambda r: r.get("version", 0))  # oldest first: the web takes .at(-1) as the latest
    return out


def save_render(pid: str, render: dict) -> dict:
    write_json(project_dir(pid) / "renders" / render["id"] / "render.json", render)
    return render
