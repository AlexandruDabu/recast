"""Preview / render jobs -> engine.api (CONTRACT §4), in-process in a background thread.

Before calling the engine, enabled speech/cta items with a newLine get their audio generated here
(cloned creator voice, duration-fitted) and attached as planItem.asset.assetId; audio lives in the backend."""
import os
import shutil
import traceback
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from . import assets as assets_mod
from . import health, jobs, storage, voice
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


def _audio_usable(a: dict | None, it: dict) -> bool:
    """An audio asset can voice this item: uploads always; generated ones must be for this exact line and fitted."""
    if not a or a.get("kind") != "audio":
        return False
    if a.get("source") != "generated":
        return True
    if (it.get("newLine") or "").strip() not in (a.get("text"), a.get("requestedText")):
        return False
    # generated with older delivery settings (fast speed-up, no takes) -> regenerate
    return (a.get("fit") or {}).get("v", 1) >= assets_mod.VOICE_V


def _use_audio(it: dict, a: dict) -> None:
    it["asset"] = {"kind": "generate", "label": a["label"], "assetId": a["id"]}
    if a.get("source") == "generated" and a.get("text"):
        it["newLine"] = a["text"]  # what is actually heard (may be the fitted rewrite)
    for k in ("fit", "replace"):
        if a.get(k):
            it[k] = a[k]


def _ensure_voice_assets(job: Job, p: dict, plan: list[dict], frac0: float, frac1: float) -> None:
    moments = {m["id"]: m for m in p["moments"]}
    todo = [it for it in plan if it.get("enabled") and it.get("newLine") and moments[it["momentId"]]["lane"] in ("speech", "cta")]
    have = {a["id"]: a for a in storage.load_assets(p["id"])}
    for k, it in enumerate(todo):
        it["newLine"] = it["newLine"].strip()
        a = have.get((it.get("asset") or {}).get("assetId"))
        if not _audio_usable(a, it):
            a = next((x for x in reversed(list(have.values())) if x.get("planItemId") == it["id"]
                      and not x.get("takeOf") and _audio_usable(x, it)), None)
        if a is None:
            job.progress(frac0 + (frac1 - frac0) * k / max(1, len(todo)), "voice", f"voicing {it['momentId']}")
            res = assets_mod._gen_voice(job, p, it, moments[it["momentId"]], None)
            a = next(x for x in storage.load_assets(p["id"]) if x["id"] == res["assetId"])
        _use_audio(it, a)
        if it.get("fit"):
            f, r = it["fit"], it.get("replace") or {}
            job.log(f"voice {it['id']} ({f.get('mode', 'sentence')}): '{r.get('text', it['newLine'])[:60]}' "
                    f"{f['durationSec']:.2f}s (x{f['ratio']:.2f} of {'his words' if f.get('mode') == 'words' else 'the slot'}), "
                    f"{len(r.get('takes') or [])} take(s), {f['rewrites']} rewrite(s)")


def _fit_notes(plan: list[dict]) -> list[str]:
    out = []
    for it in plan:
        f = it.get("fit") if it.get("enabled") else None
        if not f:
            continue
        r = it.get("replace") or {}
        v = f.get("voice") or {}
        if r:
            line = (f"voice {it['id']} ({r['mode']} mode): '{r['original'][:60]}' -> '{r['text'][:80]}' at "
                    f"{r['speechStart']:.2f}s, span {r['start']:.2f}-{r['end']:.2f}s; stitched to "
                    f"'...{r['before'][-40:]}' / '{r['after'][:40]}...'")
        else:
            line = f"voice {it['id']}: {f['durationSec']:.2f}s in a {f['slotSec']:.2f}s slot (x{f['ratio']:.2f})"
        if f.get("rewrites"):
            line += f"; {f['rewrites']} rewrite(s) to fit"
        if v:
            line += (f"; {v['model']} stability {v['stability']} similarity {v['similarity_boost']} style {v['style']}"
                     f" speaker boost {'on' if v['use_speaker_boost'] else 'off'}, speed {v['speed']:.2f}")
        if f.get("pick"):
            line += f"; backend ranking: {f['pick']}" + ("; the engine re-picks by pitch at the joins" if r.get("mode") == "words" else "")
        if not f.get("ok", True):
            line += " (STILL LONG)"
        out.append(line)
    return out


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


def _fal_guard(j: Job, render: dict | None, frac0: float, span: float):
    """Engine progress callback that stops the whole worker on the first fal 'Exhausted balance' line
    (the engine would otherwise try every fallback model and finish with the item skipped)."""
    def cb(f, st, line):
        if line and health.FAL_LOCKED_RE.search(str(line)):
            _abort_fal(j, render)
        j.progress(frac0 + span * f, st, line)
    return cb


def _abort_fal(j: Job, render: dict | None):
    pid = j.project_id
    msg = health.FAL_BALANCE_MSG
    try:
        if render is not None:
            render.update(status="error", error=msg)
            storage.save_render(pid, render)
        storage.update_project(pid, status="analyzed")
        j.data.update(status="error", error=msg, stage="error", finishedAt=storage.now_iso())
        j.data["log"].append(f"ERROR {msg}")
        j.save()
        print(f"[render] {j.id}: {msg} -> worker stopped", flush=True)
    finally:
        os._exit(3)  # engine runs in-process: stop it now, the job + render records are already final


def _fal_skips(res: dict) -> bool:
    return any(health.FAL_LOCKED_RE.search(str(s.get("reason", ""))) for s in (res or {}).get("skipped") or [])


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
                         _fal_guard(j, None, 0.3, 0.7))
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
                         _fal_guard(j, render, 0.2, 0.8)) or {}
        if _fal_skips(res):
            raise JobFailed(health.FAL_BALANCE_MSG)
        out = Path(res.get("output") or out_dir / "output.mp4")
        if not out.exists():
            raise JobFailed(f"engine finished but {out.name} is missing")
        render.update(status="done", output=_url(pid, out, out_dir))
        qa = dict(res.get("qa") or {})
        qa["notes"] = _fit_notes(plan) + list(qa.get("notes") or [])
        render["qa"] = {k: v for k, v in qa.items() if v is not None}
        render["engine"] = {k: res[k] for k in ("applied", "skipped", "secs") if k in res}
        return {"renderId": rid, "output": render["output"]}
    except Exception as e:
        render.update(status="error", error=str(e)[:500])
        if not isinstance(e, JobFailed):
            traceback.print_exc()
        raise
    finally:
        storage.save_render(pid, render)
        storage.update_project(pid, status="analyzed")
