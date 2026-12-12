# backend: NOTES

FastAPI on :8000. API + shapes: `docs/CONTRACT.md` (implemented exactly; extra fields are additive only).

## Run
```bash
# from repo root
.venv/bin/python -m uvicorn backend.app.main:app --port 8000 --reload --reload-dir backend
.venv/bin/python -m backend.seed                      # (re)seed all demos (cached stages reused)
.venv/bin/python -m backend.seed selly-promo selly-thanks   # the 10 s demo cuts (cut from clips/ into the project)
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
- **Voice: what gets re-voiced** (`lines.plan` + `assets._gen_voice`, used by generate and by render). Sets
  `PlanItem.replace` (CONTRACT §1 + §4.1) and `fit`:
  - **words** mode when original and newLine differ in one short span (≤4 words → ≤5, ≥60% unchanged): word diff
    on transcript.json timings; span = inter-word gaps around the changed words (selly-outro: "Rider" → "AURUM",
    span 30.16–30.88, onset 30.22). TTS says only the new words with request stitching (`previous_text` = previous
    sentence + this sentence up to the span, `next_text` = the rest + next sentence), 5 takes.
  - **sentence** mode otherwise: span from a real pause (≥150 ms) before to one after, extending over one adjacent
    short sentence (≤3 s, re-voiced verbatim) per side; onset ≥100 ms after his previous word. Speed within ±8%;
    Claude rewrites shorter (max 2) if it can't fit at 1.08; 3 takes. The Director now sees `said_before/after`
    per line and is told to keep untouched words identical (→ words mode) or connect grammatically.
  - Takes: `/with-timestamps` TTS, trimmed (alignment + energy) to 30 ms lead / 60 ms tail, WAV mono 44.1 kHz.
    Score = pitch continuity at the joins (his median f0 250 ms before/after the span vs the take's first/last
    third) + closeness to his original words' pitch; the pick must fit the gap. Takes are assets with `takeOf`
    (hidden from `GET /assets`), ranked in `replace.takes`; settings: `eleven_multilingual_v2` stability 0.4,
    similarity 0.9, style 0.2, speaker boost. Mode, span, context, takes and pick go in `fit` and `qa.notes`.
  - Older audio (no `fit.v` 3) is regenerated at render time.
- **Window re-voice / promo script** (`app/voicescript.py`, `POST /api/projects/{id}/voice/script` {start, end,
  brief, rules?, name?, speechEnd?, script?, takes?} → Job, task `voicescript`): his speech in the window split into
  slots at his real pauses (≥0.29 s; slots <0.8 s merge into the one before); Opus writes one line per slot from the
  brief at the clone's natural pace (6.7 syl/s), with visual cues (product held up = tracked box centre in the upper
  45%); per slot: probe at speed 1.0, rewrite shorter if it can't fit, 3 takes (max 3 concurrent, 429 backoff),
  stitched to the previous two / next NEW lines; pick = fits + pitch continuity with the previous line + closeness
  to his pitch + no rushing (rate ≤ his ×1.05). Assembly: each line starts at his original onset, level −20 dBFS
  active RMS ± his own per-sentence dynamics (±3 dB). Writes `assets/<id>.wav` (dry, mono 44.1 kHz, t=0 = window
  start), `assets/<id>.alignment.json`, `<name>_script.json/.txt` (incl. plan item `replace.mode "full"`).
  `voicescript.remix(job, p, name, {slot: runAssetId})` re-assembles from the kept picked takes of earlier runs.
  selly-intro promo (14.90–30.65): final vocal `a00d004bab7`.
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

## 10 s clips (round 6)
- `config.MAX_SECONDS = 10`; `GET /api/health` → `maxSeconds`. `POST /api/projects` (multipart field or JSON) takes an
  optional `start` (s): ingest cuts [start, start+10] (frame-accurate re-encode, `media.cut`). Without `start`, a source
  longer than 10 s keeps the first 10 s. Response carries `maxSeconds` + `notice`; the project gets `clip`
  `{start,end,sourceDuration}` + `notice`; the job log has `clip: keeping a-b s`. Re-analysis never cuts again.
- Demo cuts (seed.py DEMOS with `start/end/clipOf`): `selly-promo` = A_intro_chips 20.64-30.64,
  `selly-thanks` = G_outro_desk 27.30-33.30. `clipOf {project, offset}` makes the track stage reuse the parent's
  SAM 3 track (shifted), never a new SAM 3 call. voice.json copied from `projects/_voices/selly.json`.
  `DEMO_ORDER` puts them first in `/api/projects`; the long projects stay on disk.
- 10 s promo vocal for selly-intro window 20.64-30.64: asset `ab39cdd5336` (promo10_script.json/.txt). New
  `speechStart` on `/voice/script` skips his sentence tail at the window start; `remix()` takes `window`,
  `take_name` and `"assetId:slot"` refs to reuse takes across runs.
- Same vocal also registered in `selly-promo` (asset `ab39cdd5336`, replace full 0-10 s, speech 0.90-9.47,
  `projects/selly-promo/promo10_script.json`, planItem on moment `deluxe-range-pitch`).
- Seeded results: selly-promo = 5 moments (desk dessert set + logos static; handheld chips bag + its label tracked,
  251 keys reused from selly-intro; speech "deluxe-range-pitch" 0-9.98). selly-thanks = 4 moments (dessert stack +
  logos static; "Deci susțineți industria asta." 0.08-1.42; Lidl thank-you CTA 1.48-5.82). Frames and word times
  match the parents (cut verified by pixel diff ~1/255 and transcript offsets).

## Natural single-take voice (round 7) — `app/voicetake.py`
- `POST /api/projects/{id}/voice/take` {script: "<name>" of an existing <name>_script.json, preset: v3 | v2live |
  minimax, voice?: "selly_v2", name?, speechStart?, speechEnd?, seeds?} -> one TTS request for the WHOLE window
  script per seed (no per-sentence stitching), trimmed and placed at speechStart. Sentence times come from the
  char alignment (or ElevenLabs forced alignment). Scribe word check. Ranked against his real 10 s: letter-level
  word match, median-F0 gap (<= 1.5 st or rejected: no pitch shift), F0 std (flat = robotic), syllable-rate std,
  mean pace. Writes assets/<id>.wav + .alignment.json + .takes.json (every seed) + <name>_script.json.
- eleven_v3 IGNORES `speed` (same seed gives identical audio) and speaks the clone at ~0.8x his pace, so scripts
  for one 8.6 s take must be <= ~44 syllables (`promo10s` = promo10 trimmed; `promo10h` = rewritten in his own
  words by `his_words_script`). [excited] often pushes F0 +2-5 st: most rejections are "too high".
- Clone v2 "Recast · @selly v2" (`projects/_voices/selly_v2.json`): his transcript lines ranked by Demucs vocal
  vs residual level, 15/18 lines kept, 0.3 s gaps, -18 LUFS (77.6 s). v1 kept. v2 gave more usable takes.
- `review()` -> web/public/demo/review/voice-1..3.mp3 + voices.json (dry take at -19.9 LUFS over his no_vocals
  stem, nothing else). STS (`sts()`, eleven_multilingual_sts_v2) works on our plan; no endpoint yet (on hold).
- MiniMax (fal voice-clone speech-02-hd + speech-2.8-hd, language_boost Romanian) is wired as preset "minimax"
  but not run: fal is locked again ("Exhausted balance").

## Create (round 8, CONTRACT §8) — `app/create/`
- Router `/api/create/songs*` (api.py), detached worker `python -m backend.app.create.worker <jobId>` (jobs in
  `projects/_create/jobs/`), data `projects/_create/<songId>/` (song.json, song.mp3, scribe.json, features.json,
  renders/<id>/{render.json, video.mp4, poster.jpg, contact.jpg, captions.ass, parts}).
- analyze.py: Scribe lyrics -> lines (gap 0.45 s / 8 words / 4.2 s); librosa beats + BPM; hook = best 12/15/18 s
  window on the beat grid by chroma self-similarity (recurrence matrix) 0.35 + energy 0.25 + lyric repetition
  weighted by sung time 0.40, minus instrumental windows (< 45% sung) and windows not starting with a vocal line.
  First version picked "Mhm mhm" + instrumental (filler repetition): fixed by the sung-time weighting.
  Claude sonnet tags genre/mood/language.
- concepts.py: Claude opus, N concepts across formats; backend snaps clips/cuts to bars, captions to beats
  (±0.12 s), shots <= 4 s for pov-lyric, reaction = 4 s talk + <= 8 s drop (one Veo clip), estCost from fal prices.
- spend.py: price from `api.fal.ai/v1/models/pricing` before every call (cached 1 h, 429 backoff), per-video cap
  RECAST_CREATE_MAX_USD (4), total cap RECAST_CREATE_TOTAL_USD (10, all Create renders), ledger
  `projects/_create/spend.json`; parallel calls reserve first. Render cost = ledger sum for that render.
- render.py: pov-lyric (Veo 3.1 lite t2v 4 s shots, $0.80), reaction (nano-banana-pro still $0.15 + Veo 3.1 fast
  i2v talk 4 s $0.60 + Veo 3.1 lite i2v drop 8 s $0.40 = $1.15; the spoken-line caption is re-timed from Scribe on
  the talk clip), singing-ugc (still + OmniHuman v2 $0.105/s). ASS captions (Avenir Next bold, hook line top box,
  lyrics lower-middle with pop-in; safe margins: top 170 px, bottom 400 px, right 110 px of 720x1280). Generated
  clips on disk are reused on a re-run (re-edit costs $0).
- Demo song `motans-poem` = The Motans feat. Irina Rimes "POEM" (most-viewed official video, ~82.9M; local demo only,
  `python -m backend.app.create.seed`). Hook 56.0-71.3 s (the chorus "Fii poezie-n viața mea ..."), 123 BPM.

## Create fun formats (round 9) — skit / chaos-hook / caught-dancing
- Done: formats in concepts (Claude writes only the jokes; lyric captions come from the timed lyrics via
  `fun_caps`/`lyric_caps`; whole-song lyrics are sent so drops are real), renderers in render.py, CONTRACT §8
  Format union + `drop` + `Render.sync`. Total cap default 14 USD. Second song `motans-jackpot` (The Motans
  "Jackpot", 33.8M views; drop "trei, doi, unu, bum" at 55.5 s; `python -m backend.app.create.seed motans-jackpot`).
- Proofs (web/public/demo/create/): motans-poem-skit ($1.30, 13.8 s), motans-jackpot-chaos-hook ($1.30, 14.0 s),
  motans-jackpot-caught-dancing ($1.55, 12.0 s). Create ledger total $8.20.
- chaos-hook sync: freeze starts at frame 156 (5.200 s), song downbeat measured at 5.184 s (-0.5 frame, OK).
- LEFT / known issues (no fal needed to fix, re-edits reuse the cached clips):
  1. chaos-hook impact detection uses the crash SOUND; Veo's audio lags, so the freeze shows the TV already on the
     floor. Use visual impact instead (frame-difference spike / object motion) and freeze one frame before it.
  2. chaos-hook prompt said "phone footage, handheld from a doorway" and Veo drew a phone with fake camera UI in
     frame: prompts must say "the footage itself, no phone or camera UI visible".
  3. cats differ between the chaos and couch shots (t2v twice): generate one still and use i2v for both.
  4. caught-dancing contact sheet not reviewed yet (rendered OK, 12.0 s); singing-ugc blocked by OmniHuman v2
     content check (partner_validation_failed).
  5. ffmpeg 9 has no -vsync (use -fps_mode); librosa can't read mp4 (extract wav first) — both fixed.

## Create round 10 — real-speed UGC, one video at a time (user approves each)
- Bake-off cancelled by the user after the 2 first-frame stills ($0.30, renderId "bakeoff",
  `projects/_create/bakeoff/{cat,dad}.jpg`, tool `python -m backend.app.create.bakeoff`). No bake-off videos made.
- Models on fal now (pricing API + model pages): Sora 2 = DEPRECATED on fal (no price, not callable);
  Seedance 2.5 i2v $0.0214/1k tokens (~$0.22/s 480p, $0.47/s 720p, $1.16/s 1080p); Kling v4 i2v $0.157/s 720p,
  $0.235/s 1080p; Veo 3.1 standard $0.20/s no audio, $0.40/s with audio; MiniMax H3 $0.05/s. The pricing API gives
  one price per endpoint (Kling: the 720p rate): keep `KLING_RES = "720p"` or the estimate is wrong.
- cat-v2 (first video): concept `ccatzoom01` on motans-jackpot ("pisica mea după ce iese din litieră"), render
  `v92411e8185`, Kling v4 i2v 8 s 720p from the bakeoff cat still = $1.26. Picture pick: frame 139 of 24 fps
  (5.792 s, cat airborne over the couch arm) -> output frame 174; song from 49.705 s so "bum" (onset 55.497 s) lands
  on it: measured audio onset in the final file 5.793 s (1 ms). Freeze 2 beats (0.976 s), punch-in. 8.98 s, 1080x1920,
  -14 LUFS. Remotion edit ~40-120 s. Out: web/public/demo/create/cat-v2.mp4 (+ -contact.jpg, -drop.jpg, .jpg).
- Code: `render.chaos_hook_v2` (concept `v: 2`), `_kling`, `_still_cached`, `visual_moment` (Claude vision coarse +
  fine pick, motion curve logged in qa/moment.json; re-edits reuse the pick), `song_hit` (onset peak),
  `create/remotion.py` (`lyric_captions` with Scribe word timings, drop word starts ON the drop frame, merges a
  countdown, skips half sentences; `render` = CLI, ffmpeg/libass fallback `_v2_ffmpeg`). `run()` skips the libass
  burn when the renderer set `_finished`.
- Create ledger: $9.76 of $14.00.
- What I'd change on cat-v2: during the run the cat is tiny near the window (2.5-5 s), so a closer framing or a
  shorter run; the close-up cat at the end reads lighter/browner than the grey tabby at the start; the freeze frame
  is motion-blurred (real, but less crisp).

## Create round 10b — US UGC (one video at a time; the user approves each)
- Direction: aesthetic US TikTok, English lowercase on-screen text, no Romanian karaoke; song stays motans-jackpot
  ("bum" onset 55.497 s is the drop), end card "Jackpot · The Motans". cat-v2 was rejected; the cat concept is dropped.
- New formats in render.py: `cut_drop` (two Veo 3.1 standard i2v shots, still B = nano-banana-pro/edit of still A for
  the same people, hard cut on the drop) and `reveal` (Veo 3.1 first-last-frame, drop on the steepest brightness
  rise). Both edit in Remotion (`--concurrency=2`: 8 GB laptop), libass only as a fallback. `_img_cached` keeps
  generated stills + their fal URL. spend.Meter.run(rate=...) bills Veo without audio at $0.20/s (pricing API lists
  the with-audio $0.40; both logged). RECAST_CREATE_TOTAL_USD default is now 20.
- us-3-grwm (video 3, done first on the user's order): concept `cus3grwm01`, render `v5930c516a0`. Stills: A t2i,
  then 2 edits (tried a front view; the edit model keeps the mirror composition, v3 = closer, mirror fills the frame),
  B = edit of the first A. Shots A/B 6 s each, used 4.5 + 4.5 s. Cut at 4.500 s = frame 135; measured song drop in the
  final file 4.502 s. 9.0 s, 1080x1920, -14 LUFS. Cost $3.00 (4 stills $0.60 + 2 x $1.20). Out:
  web/public/demo/create/us-3-grwm.mp4 (+ -contact.jpg, -drop.jpg, .jpg).
- Drive (video 1, `reveal`) is coded but paused: no fal call made for it yet.
- Create ledger: $12.76 of $20.00.

## Create round 10c — US UGC batch of 4 (user approved all at once)
- Rules applied: no white flash (DROP_FX = hard cut + punch 1.04, no shake); mirror stills from text with the phone
  in hand; shot B still = edit of shot A still; no readable/garbled text; gentle real-time motion; lowercase US text.
- New renderers: `moment` (one Veo std 8 s shot, drop on the frame picked from the picture) and `talk-drop` (Veo std
  WITH audio for his line, Scribe -> spoken karaoke captions, knob frame picked from the picture after the speech,
  song ducked x0.14 under the voice and swelling to full on the cut). `cut_drop` gained `secs` per shot and `hookAll`.
  Remotion + QA sheets run under a file lock (`remotion.local_lock`, projects/_create/local.lock): one at a time.
- Concepts + stills: `python -m backend.app.create.us_batch stills [outfit aux caught recommend]`, then
  `... us_batch render [keys]` (render ids in projects/_create/batch4.json).
  - outfit v7039a913ab: stills OK (mirror selfie, phone visible, same room). Ready for video.
  - recommend v488af97ba2: stills OK after a text-removal edit (console/visor labels gone; B's visor is down).
  - aux vb0de17d81e and caught v788ac77649: first stills rejected (aux looked staged/stock; caught had a fake camera
    UI + black bars), prompts rewritten; the regeneration hit fal "Exhausted balance" (old stills kept as *_v1).
- STOPPED on fal "Exhausted balance" (2026-12-12). Ledger $14.11 of $35. No video calls made in this batch.
- Resumed after the top-up; all four rendered, then fal locked again (ledger $24.56 of $35). Published to
  web/public/demo/create/ (each with -contact.jpg, -drop.jpg, .jpg poster):
  - ugc-1-outfit.mp4 (v7039a913ab) $2.30, cut 3.600 s = frame 108 on "bum".
  - ugc-3-aux.mp4 (vb0de17d81e) $3.00, cut 4.600 s = frame 138; B trimmed to 3.8 s ($0 re-edit: the take turns posed late).
  - ugc-4-caught.mp4 (v788ac77649) $1.90, drop on the shimmy (frame 59); `ugc-4-caught-alt.mp4` puts it on his look
    to camera (frame 97, video_alt.mp4 / props_alt.json / sync_alt.json). User: "too hard" -> concept removed from
    song.json, files kept. `store.public()` now hides renders whose concept is gone.
  - ugc-6-recommend.mp4 (v488af97ba2) $4.60, speech ends 6.12 s, knob cut 6.200 s (measured onset 6.200 s);
    hook moved after the drop (it covered his face); voice loudnorm'd (speech -16.4 LUFS, drop -10.2 LUFS).
- /create order (createdAt of the last done render, ties broken by 1 s): recommend, aux, outfit, grwm.
- User verdict on the batch: people look "TOO PERFECT, too AI". PAUSED (budget) before any v2 work. Brief for when
  it resumes (no prompts written yet, no fal calls made):
  - Look rules: ordinary faces, real skin (texture, blemishes, shine), imperfect hair, everyday clothes, light
    makeup even "after"; phone front camera / mirror selfie, ugly mixed light (overhead bulb, lamp, phone flash),
    slight overexposure, soft focus, mild noise, cluttered rooms; no cinematic light, no shallow depth of field.
    Put this in the still prompts; pass `look: "phone"` in the Remotion props (web/remotion/types.ts).
  - ugc-1-outfit-v2: keep shot A ($0). New B = nano-banana-pro/edit of still A (same face/room, less glam 10pm look),
    Kling v4 i2v (full-body motion): one natural 360 spin then the "foot pop", phone up in the mirror, 5-6 s. Cut 3.6 s.
  - us-3-grwm-v2: two ordinary friends in a small cluttered bathroom, one holding the phone in the mirror, harsh light,
    mascara + laughing (Veo 3.1, faces); after the drop the same two walking a real night street, phone-height, shaky,
    streetlight/shop light. Captions kept. Hard cut, no flash. Cap $5 each, one retry if visibly broken.

## Open
- Long videos: the handheld-product moment can span a long range (the bag reappears), so SAM 3 still covers
  a long segment; splitting moments into appearances would make it cheaper.
- TTS speed is capped at 1.2× by ElevenLabs; for very fast originals the line-fit loop rewrites shorter (2 tries);
  if it still overflows, `fit.ok=false` and the engine trims (warning in qa.notes).
