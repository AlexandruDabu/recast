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
- **Voice delivery + line fit** (`assets._gen_voice`, used by generate and by render). Sped-up clones sound
  synthetic, so: speed capped to 0.92–1.08; a probe at speed 1.0 measures the natural duration and if the line can't
  fit at 1.08 (> slot ×1.05) `director.shorten_line` (Opus) rewrites it shorter first (max 2 rewrites). Settings:
  `eleven_multilingual_v2` (v3 has no request stitching), stability 0.4, similarity 0.9, style 0.2, speaker boost;
  `previous_text`/`next_text` = the transcript sentence(s) right before / after the slot. 3 takes (random seeds) →
  keep the one that fits (x0.85–1.10) and whose pitch median + range (numpy YIN, `voice.pitch_stats`) is closest to
  the creator's original line (Demucs vocals from the clone step; cached in `analysis/pitch_<moment>.json`).
  `fit: {v:2, ratio, durationSec, slotSec, rewrites, ok, pick, voice{model, settings, speed, stitching}, original,
  takes[]}` goes on the audio asset, the plan item (render plan + plan.json; `newLine` = what is spoken) and a
  `line fit …` line in `qa.notes`. Audio from older settings (no `fit.v` 2) is regenerated at render time.
- **fal balance**: `health.fal_locked()` is a zero-cost probe (sync call with an empty body: 403 "Exhausted balance"
  when locked, 422 otherwise); `/api/health` shows `services.fal=false` with the reason. Image generation checks it
  first; preview/render watch the engine's log lines and on the first "Exhausted balance" mark job + render as
  error `fal balance exhausted: …` and stop the worker (no fallback-model loop). A dead render worker also closes its
  Render record and resets the project status.
- `app/render.py` preview/render jobs → `engine.api.preview/render` (reloaded per job). Before calling the engine it
  voices every enabled speech/cta item with a newLine and sets `asset.assetId` (audio lives in backend; a generated
  audio is reused only if it is for the same line and fitted). If `engine.api` is not importable the job fails with a
  clear message. Render records in `renders/<rid>/render.json`: CONTRACT fields + `jobId`, `engine{applied,skipped,secs}`.
- `GET /api/projects` lists the demo projects first (selly-outro, selly-intro), then newest first.

## Endpoints (all in CONTRACT §2) + extras
Extras (read-only helpers): `GET /api/projects/{id}/jobs`, `GET /api/projects/{id}/chat`, `GET /api/projects/{id}/plan`.
`POST /api/projects/{id}/analyze?fresh=llm|all|shots,frames,ocr` (default `llm` = re-run vision+merge+track, keep cheap stages).
`/api/health` → `{ok, services:{fal,anthropic,elevenlabs,cobalt: bool}, details:{..., engine}}`.

## Decisions / contract notes
- `services.*` are booleans (details in `details`). `ok` = anthropic+elevenlabs+fal (cobalt optional; yt-dlp fallback).
- Job `kind` for preview is `"render"` with extra `mode: "preview"` (contract has no preview kind).
- Generate result: `{assetIds, assetId}` (assetId = first option, kept for compatibility).
- Extra non-contract fields (safe to ignore): Project `createdAt`/`error`, Job `createdAt/startedAt/finishedAt/planItemId/mode`,
  Asset `createdAt/planItemId/region/sourceCrop/text/requestedText/durationSec/targetSec/voice/fit`,
  PlanItem `fit`, Render `jobId/error/engine`.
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
- E2E through the API like the UI (Director → generate → pick option → POST /render → poll → GET /renders):
  selly-outro "make it AURUM instead of Lidl, keep Beach Please" → r530d356e19 (desk set + logos static swap, thank-you
  line voice + lip sync, fit x0.95) in 10.5 min; selly-intro desk-set only → r1592e14943 (static) in 6.7 min.
  `GET /renders` is oldest first (the web takes `.at(-1)` as latest).
- Final selly-outro render with the round-3 voice + engine splice fix: r9b6e0bc075 (v3, 3 min, lip sync from the
  engine cache; bit-identical to v2 rc09c323bb4).
- Line fit tested: intro 1.8 s thank-you x1.26 → one rewrite → x1.01 (7 s); outro Untold CTA fits at x0.97 with no rewrite.

## Open
- Long videos: the handheld-product moment can span a long range (the bag reappears), so SAM 3 still covers
  a long segment; splitting moments into appearances would make it cheaper.
- TTS speed is capped at 1.2× by ElevenLabs; for very fast originals the line-fit loop rewrites shorter (2 tries);
  if it still overflows, `fit.ok=false` and the engine trims (warning in qa.notes).
