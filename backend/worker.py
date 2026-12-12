"""Detached job worker: `python -m backend.worker <projectId> <jobId>`.
Spawned by backend.app.jobs.spawn(); reads task + params from the persisted Job and runs it."""
import os
import shutil
import sys
from pathlib import Path

from backend.app import jobs, storage


def _analyze(job: jobs.Job, params: dict):
    from backend.app.analyzer import pipeline
    src = Path(params["src"]) if params.get("src") else None
    try:
        return pipeline.analyze(job, src=src, url=params.get("url"), fresh=set(params.get("fresh") or []),
                                clip_start=params.get("start"), clip_end=params.get("end"))
    finally:
        if src is not None and src.parent.name == "upload":
            shutil.rmtree(src.parent, ignore_errors=True)


def _asset(job: jobs.Job, params: dict):
    from backend.app import assets
    p = storage.load_project(job.project_id)
    item = params["item"]
    m = next(x for x in p["moments"] if x["id"] == item["momentId"])
    if params["kind"] == "voice":
        return assets._gen_voice(job, p, item, m, params.get("prompt"))
    return assets._gen_images(job, p, item, m, params.get("prompt"))


def _voicescript(job: jobs.Job, params: dict):
    from backend.app import voicescript
    p = storage.load_project(job.project_id)
    return voicescript.build(job, p, float(params["start"]), float(params["end"]), params["brief"],
                             params.get("rules") or "", params.get("name") or "promo", params.get("speechEnd"),
                             params.get("script"), params.get("takes"), params.get("speechStart"))


def _voicetake(job: jobs.Job, params: dict):
    from backend.app import voicetake
    p = storage.load_project(job.project_id)
    return voicetake.take(job, p, params["script"], params.get("preset") or "v3", params.get("name"),
                          params.get("start"), params.get("end"), params.get("speechStart"), params.get("speechEnd"),
                          int(params.get("seeds") or 6), int(params.get("maxSeeds") or 15), params.get("voice"),
                          int(params.get("minOk") or 2))


def _voicests(job: jobs.Job, params: dict):
    from backend.app import voicetake
    p = storage.load_project(job.project_id)
    return voicetake.sts(job, p, Path(params["src"]), params["script"], params.get("name"), params.get("start"),
                         params.get("end"), params.get("speechStart"), params.get("speechEnd"),
                         params.get("removeNoise", True))


def _preview(job: jobs.Job, params: dict):
    from backend.app import render
    return render.run_preview(job, params["plan"])


def _render(job: jobs.Job, params: dict):
    from backend.app import render
    return render.run_render(job, params["plan"], params["renderId"])


TASKS = {"analyze": _analyze, "asset": _asset, "preview": _preview, "render": _render, "voicescript": _voicescript,
         "voicetake": _voicetake, "voicests": _voicests}


def main():
    pid, jid = sys.argv[1], sys.argv[2]
    job = jobs.Job.load(pid, jid)
    job.data["pid"] = os.getpid()
    task = job.data.get("task")
    params = job.data.get("params") or {}
    fn = TASKS[task]
    on_error = None
    if task == "analyze":
        from backend.app.analyzer import pipeline
        on_error = pipeline.on_error
    jobs.run(job, lambda j: fn(j, params), on_error=on_error, background=False)


if __name__ == "__main__":
    main()
