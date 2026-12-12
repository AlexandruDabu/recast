"""Preview / render jobs -> engine.api (CONTRACT §4), in-process in a background thread.

Before calling the engine, enabled speech/cta items with a newLine get their audio generated here
(cloned creator voice, duration-fitted) and attached as planItem.asset.assetId; audio lives in the backend."""
import shutil
import traceback
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from . import assets as assets_mod
from . import jobs, storage, voice
from .jobs import Job, JobFailed
from .models import PlanItem


def _engine():
    try:
        import importlib

        import engine.api as api
        importlib.reload(api)  # pick up engine edits without restarting the backend
        return api
    except Exception as e:  # noqa: BLE001
        raise JobFailed(f"render engine not available yet (engine.api import failed: {type(e).__name__}: {e})") from e


def _validate_plan(p: dict, plan) -> list[dict]:
    if plan is None:
        plan = storage.load_list(p["id"], "plan.json")
    if not isinstance(plan, list):
        raise HTTPException(400, "plan must be a list of PlanItem")
    mids = {m["id"] for m in p["moments"]}
    out = []
    for it in plan:
        try:
            PlanItem.model_validate(it)
        except ValidationError as e:
            bad = ", ".join(f"{'.'.join(str(x) for x in er['loc'])} ({er['type']})" for er in e.errors()[:5])
            raise HTTPException(400, f"invalid plan item {it.get('id', '?') if isinstance(it, dict) else '?'}: {bad}")
        if it["momentId"] not in mids:
            raise HTTPException(400, f"plan item {it['id']} references unknown moment {it['momentId']}")
        out.append(it)
    if not any(i.get("enabled") for i in out):
        raise HTTPException(400, "plan has no enabled items")
    return out


def _ensure_voice_assets(job: Job, p: dict, plan: list[dict], frac0: float, frac1: float) -> None:
    moments = {m["id"]: m for m in p["moments"]}
    todo = [it for it in plan if it.get("enabled") and it.get("newLine") and moments[it["momentId"]]["lane"] in ("speech", "cta")]
    have = {a["id"]: a for a in storage.load_assets(p["id"])}
    for k, it in enumerate(todo):
        aid = (it.get("asset") or {}).get("assetId")
        if aid and have.get(aid, {}).get("kind") == "audio":
            continue
        cached = next((a for a in have.values() if a.get("kind") == "audio" and a.get("planItemId") == it["id"]
                       and a.get("text") == it["newLine"]), None)
        if cached:
            it["asset"] = {"kind": "generate", "label": cached["label"], "assetId": cached["id"]}
            continue
        job.progress(frac0 + (frac1 - frac0) * k / max(1, len(todo)), "voice", f"voicing {it['momentId']}")
        res = assets_mod._gen_voice(job, p, it, moments[it["momentId"]], None)
        a = next(x for x in storage.load_assets(p["id"]) if x["id"] == res["assetId"])
        it["asset"] = {"kind": "generate", "label": a["label"], "assetId": a["id"]}


def _url(pid: str, path: str | Path, copy_dir: Path) -> str:
    path = Path(path)
    pdir = storage.project_dir(pid).resolve()
    try:
        rel = path.resolve().relative_to(pdir)
    except ValueError:
        copy_dir.mkdir(parents=True, exist_ok=True)
        dst = copy_dir / path.name
        shutil.copyfile(path, dst)
        rel = dst.resolve().relative_to(pdir)
    return storage.files_url(pid, str(rel))


def start(p: dict, plan, kind: str) -> dict:
    if p.get("status") not in ("analyzed", "rendering"):
        raise HTTPException(409, f"project is not analyzed (status={p.get('status')})")
    plan = _validate_plan(p, plan)
    pid = p["id"]
    job = Job("render", pid)
    job.data["mode"] = kind
    if kind == "preview":
        jobs.spawn(job, "preview", {"plan": plan})
        return job.public()
    renders = storage.list_renders(pid)
    rid = storage.new_id("r")
    render = {"id": rid, "projectId": pid, "version": (max((r.get("version", 0) for r in renders), default=0) + 1),
              "status": "queued", "plan": plan, "createdAt": storage.now_iso(), "jobId": job.id}
    storage.save_render(pid, render)
    job.data["result"] = {"renderId": rid}
    jobs.spawn(job, "render", {"plan": plan, "renderId": rid})
    return job.public()


def run_preview(j: Job, plan: list[dict]) -> dict:
    pid = j.project_id
    p = storage.load_project(pid)
    api = _engine()
    _ensure_voice_assets(j, p, plan, 0.02, 0.3)
    out_dir = storage.project_dir(pid) / "renders" / "previews" / j.id
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = api.preview(storage.project_dir(pid), plan, assets_mod.asset_paths(pid), out_dir,
                         lambda f, st, line: j.progress(0.3 + 0.7 * f, st, line))
    res = [{"momentId": fr["momentId"], "before": _url(pid, fr["before"], out_dir),
            "after": _url(pid, fr["after"], out_dir)} for fr in frames or []]
    return {"frames": res}


def run_render(j: Job, plan: list[dict], rid: str) -> dict:
    pid = j.project_id
    p = storage.load_project(pid)
    render = storage.read_json(storage.project_dir(pid) / "renders" / rid / "render.json")
    render["status"] = "running"
    storage.save_render(pid, render)
    storage.update_project(pid, status="rendering")
    try:
        api = _engine()
        _ensure_voice_assets(j, p, plan, 0.02, 0.2)
        render["plan"] = plan
        out_dir = storage.project_dir(pid) / "renders" / rid
        res = api.render(storage.project_dir(pid), plan, assets_mod.asset_paths(pid), out_dir,
                         lambda f, st, line: j.progress(0.2 + 0.8 * f, st, line)) or {}
        out = Path(res.get("output") or out_dir / "output.mp4")
        if not out.exists():
            raise JobFailed(f"engine finished but {out.name} is missing")
        render.update(status="done", output=_url(pid, out, out_dir))
        if res.get("qa"):
            render["qa"] = res["qa"]
        return {"renderId": rid, "output": render["output"]}
    except Exception as e:
        render.update(status="error", error=str(e)[:500])
        if not isinstance(e, JobFailed):
            traceback.print_exc()
        raise
    finally:
        storage.save_render(pid, render)
        storage.update_project(pid, status="analyzed")
