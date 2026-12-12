# backend: NOTES

FastAPI on :8000. API + shapes: `docs/CONTRACT.md` (implemented exactly; extra fields are additive only).

## Run
```bash
# from repo root
.venv/bin/python -m uvicorn backend.app.main:app --port 8000 --reload --reload-dir backend
.venv/bin/python -m backend.seed                      # (re)seed selly-outro + selly-intro (cached stages reused)
.venv/bin/python -m backend.seed selly-intro --fresh llm   # force vision+merge again (or: all, shots, frames, ocr)
```
Jobs (analyze / asset / preview / render) run in a **detached worker process** (`python -m backend.worker <pid> <jobId>`,
log in `projects/<id>/jobs/<jobId>.log`), so `--reload` restarts (any agent editing `backend/**/*.py`) don't kill them.
A job whose worker died is reported as `error` on the next GET. The Director call is synchronous (~15 s).

## Layout
- `app/main.py` routes (+ growth router `app/growth`, owned by the growth agent) · `jobs.py` Job persisted to
  `projects/<id>/jobs/<jobId>.json`, `spawn()` → `backend/worker.py` · `storage.py` JSON on disk · `llm.py` Claude wrapper
  (streaming + pydantic structured output + server-side refusal fallback)
- `app/analyzer/` pipeline stages, each writes to `projects/<id>/analysis/` and is skipped when cached:
  `ingest` (ffprobe, H.264 normalize, poster, audio) → `transcribe` (Scribe v2 unless transcript.json exists;
  sentence split identical to web fixtures) → `shots` (PySceneDetect + ORB/RANSAC camera motion: locked/slight-drift/moving)
  → `frames` (1 fps + shot starts, and a **median clean plate** per locked shot: the person averages away, the static set stays)
  → `ocr` (Apple Vision accurate, ro-RO+en-US, cross-frame text tracks) → `vision` (Opus on the clean plate =
  static inventory with pixel boxes, then a **zoomed-crop refinement pass** (Sonnet) for tight boxes; Sonnet frame batches
  for handheld/screens/overlays/face) → `merge` (Opus, structured output; references evidence ids for boxes and
  transcript line ids for speech, so coordinates/timings are never invented; pixel occlusion check vs plate;
  previous moment ids are reused on re-analysis so plans stay valid) → `track` (moving `ai-video` moments:
  fal SAM 3 video on the moment's segment only (±1 s; SAM 3 is billed per frame) + CSRT fill of interior gaps
  (no extrapolation past the last detection) → `Moment.track` (every frame), shared with the linked label/logo
  moment; the moment range is widened to the track. selly-intro reuses the orchestrator's paid SAM 3 run
  (`projects/_tracks/intro_chips_sam3.json`); result == `web/src/lib/fixtures/selly-intro.chips-track.json` (±0.013 in CSRT frames).
- Long videos: plates of locked shots are grouped by set (reaction videos cut back to the same camera), max 6
  inventories; frame vision subsampled to 90 frames.
- `app/director.py` Opus → `{reply, plan}`; code enforces: valid momentIds, `original` = verbatim transcript of the
  moment, newLine within ±10% syllables (one automatic repair round), new risky items disabled, never `simulated`.
- `app/assets.py` uploads + generate jobs: audio = cloned voice TTS fitted to the moment duration; images = 4 options
  from `fal-ai/nano-banana-pro/edit` conditioned on the original crop (clean plate for static sets). Image assets carry
  extra `region` (normalized crop rect in the frame) + `sourceCrop` URL for the engine.
- `app/voice.py` ElevenLabs instant voice clone from Demucs-cleaned speech of all projects of the same creator
  (~79 s for @selly), cached in `projects/<id>/voice.json` + `projects/_voices/<creator>.json` (no duplicates);
  stock voice fallback when `can_use_instant_voice_cloning` is false.
- `app/render.py` preview/render jobs → `engine.api.preview/render` (reloaded per job). Before calling the engine it
  voices every enabled speech/cta item with a newLine and sets `asset.assetId` (audio lives in backend). If
  `engine.api` is not importable the job fails with a clear message. Render records in `renders/<rid>/render.json`.

## Endpoints (all in CONTRACT §2) + extras
Extras (read-only helpers): `GET /api/projects/{id}/jobs`, `GET /api/projects/{id}/chat`, `GET /api/projects/{id}/plan`.
`POST /api/projects/{id}/analyze?fresh=llm|all|shots,frames,ocr` (default `llm` = re-run vision+merge+track, keep cheap stages).
`/api/health` → `{ok, services:{fal,anthropic,elevenlabs,cobalt: bool}, details:{..., engine}}`.

## Decisions / contract notes
- `services.*` are booleans (details in `details`). `ok` = anthropic+elevenlabs+fal (cobalt optional; yt-dlp fallback).
- Job `kind` for preview is `"render"` with extra `mode: "preview"` (contract has no preview kind).
- Generate result: `{assetIds, assetId}` (assetId = first option, kept for compatibility).
- Extra non-contract fields (safe to ignore): Project `createdAt`/`error`, Job `createdAt/startedAt/finishedAt/planItemId/mode`,
  Asset `createdAt/planItemId/region/sourceCrop/text/durationSec/targetSec/voice`, Render `jobId/error`.
- Director on a clarifying question returns the current plan unchanged (not an empty list) so the UI doesn't wipe it.
- Moment ids are kebab-case from Claude; stable across re-analysis (previous ids fed back to merge).

## Status
- Seeded: selly-outro, selly-intro (real pipeline; transcripts reused). Promo Maps match/exceed demo-data.ts:
  per-product tight boxes on the desk set, logos, sponsor/CTA speech with exact sentence timings, "Rider"→Lidl flagged,
  intro chips bag tracked per frame (900 keys).
- Voice clone created once: "Recast · @selly" (Starter plan). TTS duration within ~1% when the line fits.

- URL import tested end to end on the full episode (youtube NMRzdeCzjA0, 10:38): cobalt returned 0 B → yt-dlp
  fallback, 119 shots, 40 locked shots grouped into 6 sets, 11 moments: intro + outro reads, Club 99 banner in the
  reacted clips, "Rider" at 10:13 cross-checked against the intro's "Lidl". Project `yt-NMRzdeCzjA0-3ed04f`
  (delete it if it clutters the library). Its SAM 3 track ran on the whole video, before the segment-only fix.
- Growth/discover routers are included by main.py (guarded; a broken package only prints a warning).

## Open
- Engine `engine/api.py` not present yet → preview/render jobs fail cleanly until it lands.
- Long videos: the handheld-product moment can span a long range (the bag reappears), so SAM 3 still covers
  a long segment; splitting moments into appearances would make it cheaper.
- TTS speed is capped at 1.2× by ElevenLabs; lines that are too long for very fast originals (e.g. 1.8 s thank-you)
  come out longer; the Director keeps syllables within ±10% but the creator's 9 syl/s bursts can still overflow.
