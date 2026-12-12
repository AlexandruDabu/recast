# engine/ — video engine notes

Pixel and audio work for Recast. The backend calls `engine.api` in-process (CONTRACT §4). Every stage writes to disk
and can be re-run alone. Scratch and test outputs go in `projects/_engine/`.

## Modules
| file | what |
|---|---|
| `video.py` | probe, x264 SEI parse, YUV420 frame reader, `YuvWriter` (source-matched x264 + color tags, copies or AAC-encodes audio), BT.709 conversions |
| `static_plate.py` | **static plate swap** (products/logos in a locked-off shot): clean plate, occlusion matting, compositor, QA |
| `hero.py` | `make_hero_still` (fal image edit, n candidates, post-process, Claude vision judge, on-disk cache), `hero_from_image` (register an edited crop/full frame onto the shot) |
| `speech.py` | `replace_speech`: demucs split, fitted/EQ/loudness-matched splice, fal lip sync, lower-face composite |
| `api.py` | `render()` / `preview()` for the backend |

## How to run
```bash
# 1. hero still (fal, cached in projects/_engine/hero_cache; Claude picks the best of n)
.venv/bin/python -m engine.hero --video clips/G_outro_desk.mp4 --boxes G --work projects/_engine/static_plate/work_g43 \
  --out projects/_engine/static_plate/hero43_nb3/hero.png --n 4
# 2. static plate swap + QA (before/after PNGs, flicker metric)
.venv/bin/python -m engine.static_plate --video clips/G_outro_desk.mp4 --hero projects/_engine/static_plate/hero43_nb3/hero_pick0.png \
  --mask projects/_engine/static_plate/work_g43/region_mask.png --boxes G --work projects/_engine/static_plate/work_g43 \
  --out projects/_engine/static_plate/g43_final.mp4 --qa-dir projects/_engine/static_plate/g43_final_qa
# 3. speech replacement + lip sync (sync-3 result cached in projects/_engine/lipsync_cache)
.venv/bin/python -m engine.speech --video clips/G_outro_desk.mp4 --start 28.76 --end 33.16 \
  --audio projects/selly-outro/assets/af5dedfbf43.mp3 --out projects/_engine/speech/sponsor_v2.mp4 \
  --work projects/_engine/speech/work_sponsor --qa-dir projects/_engine/speech/sponsor_v2_qa   # --no-lipsync = audio only
# 4. API end to end (what the backend does)
.venv/bin/python projects/_engine/api_e2e/run.py
```

## api.py behaviour
- **Static items** (`"static" in methods`) that overlap in time are merged into one plate swap. A moment whose boxes
  all sit inside boxes already being replaced (e.g. `deluxe-logos` inside `deluxe-desk-set`) is "covered" by the
  same hero and isn't composited twice.
- **Hero source, in order:** (1) an attached/generated image that registers onto the shot (full frame, or a crop
  such as the backend's `_gen_images` output; SIFT+RANSAC full affine, because image models return a slightly
  different aspect ratio (2432×1760 for a 739×538 crop). Then the same post-process as generated heroes. Tested on
  the backend's Kaufland assets: ECC 1.0, outside residual 0.56);
  (2) otherwise images become fal references; (3) `make_hero_still` with a prompt built from the change text and
  box labels. Everything is cached in `<project>/engine_cache/static_<hash>/`.
- **Speech items** (`voice`/`lipsync` without `static`) need an audio asset (backend voices it). They go through
  `replace_speech` (lip sync only if `lipsync` is in methods).
- **Everything else** (planar, ai-video, text) is skipped with a log line and a `qa.notes` entry.
- Steps chain on the video. Intermediate passes use CRF 10; the last uses source-matched CRF (≤16).
- Writes `out_dir/output.mp4`, `engine.json`, and per-step QA images in `out_dir/qa/`. If the backend already
  wrote `render.json`, the engine only adds `engine` (and `qa` if missing), non-destructively. Returns
  `{output, qa:{flicker, seam, avSync, notes}, applied, skipped, log, secs}`. Progress is monotonic.
- `preview()` returns `[{momentId, before, after, t}]` JPGs (cleanest frame for long static moments, midpoint
  otherwise). Speech items have no key frame yet.

## Findings / decisions (static plate)
- Source (YouTube rip re-encoded): x264 crf14, 25 fps, bt709/tv, chroma left. **Static pixels are frozen**
  (temporal noise 0.00) except "pops" (small refreshes) at some frames. Each frame carries a frozen grain
  state (std ~1–1.5 luma).
  -> The new patch gets a frozen grain field (`GrainStates`) that refreshes random 16px blocks exactly at the
  source's pop frames. QA: patch flicker 0.042 vs original 0.045 (43s); 0.043 vs 0.052 (12s).
- **Color tag fix:** untagged rawvideo made new ffmpeg convert colorspace (+4.8 luma). Raw input is now tagged with
  the source's properties. Untouched pixels differ only by the re-encode (0.25 mean abs).
- Clean plate = masked temporal median (host removed) + occupancy. Occluders come from difference matting against
  the plate. **Front vs behind:** a blob counts as "front" only if it covers ≥500 strong-diff pixels of solid
  (opaque, rarely occluded) product area. Reflections on clear plastic and the host seen through the clear box
  are "behind" and get hidden by the new opaque packs. G clip: 0 front frames.
- Composite in YUV420: `O = F + m(1−o_f)c(V−B)` with light residual L, exposure gain G and grain R. A change
  alpha with 31px closing fills bays where the new box color ≈ old background.
- **Model:** `google/nano-banana-3/edit` (mask_url, 2K, thinking high). `openai/gpt-image-2.6/flare/edit` was
  rejected (ignores footprints, seams). Prompt: one-for-one swap, OPAQUE packs, no stems through packs, only big
  brand + product names (small print is where AI tells show).
- **Judge:** Claude (`claude-opus-5-5`, structured JSON, server-side refusal fallback) ranks candidates for
  photorealism and garbled text; it is limited to candidates whose geometry passed (ECC>0.9). It caught a mirrored
  "AURUM" artifact and garbled lid text that the numeric score missed. Falls back to the numeric score if
  unavailable.

## Findings / decisions (speech)
- Demucs htdemucs on a ±3s window; `bg = mix − vocals` makes reconstruction exact. Bleed: bg under the line
  −46.0 dB vs −45.9 dB in pauses (none).
- Cuts at the quietest vocal instants near start/end, 30 ms raised-cosine crossfades. The new line is placed at
  the original speech onset, time-fitted only when needed (≤15%, pedalboard), EQ-matched (1/3-oct smoothed LTAS,
  linear-phase FIR, ±9 dB) and LUFS-matched.
  Measured on sponsor-thanks: bands within ~1 dB, loudness −21.2 vs −21.1 LUFS, dynamics p95−p50 10.5 vs 9.9 dB,
  pitch median 136 vs 130 Hz. Outside the line the AAC re-encode differs by −64.6 dB RMS. A/V offset 0 ms.
- **The source master already peaks at 0 dBFS.** Never normalize the whole track; only soft-limit inside the
  replaced region.
- Lip sync: `fal-ai/sync-lipsync/v3` (sync-3; fallbacks v2/pro, latentsync). We send a head crop (784×592)
  plus a vocals-only track, and composite back only a feathered lower-face hull (Vision landmarks of source and
  result, so a lower jaw is covered) below the nose. Per-frame color offset is measured where the model shouldn't
  change anything; grain is matched on skin only, excluding lips. Temporal ramps sit at the cut points; frame-to-
  frame change at the boundaries equals the source's (no pops).

## Open issues / next
- Hero small print is still the weakest point. Big text is clean; tiny print looks "rendered" at 3x zoom.
- Lip sync softens tiny skin details (two small moles near the chin fade during the line). Fine at 1x; a
  detail-restore pass (high-frequency transfer from source outside the lips) would fix it.
- Untested: host *in front of* products (A clip ~0:24); light changes over a static product (no light change in G).
- Speech preview key frames are not implemented (preview covers static only).
- Long new lines that exceed the slot by >15% get trimmed with a warning. The backend should regenerate shorter text.

## Verified end to end (api.render, 43s G clip, `projects/_engine/api_e2e/run.py`)
Static AURUM swap (p1 + nested logos p2) + sponsor-thanks voice + sync-3 lip sync (p3) + planar item skipped (p4),
in 342s. Output `projects/_engine/api_e2e/renders/r1/output.mp4`: h264 1920x1080 bt709 + AAC 192k.
QA: flicker ratio 0.97, seam 0.14, A/V 0 ms.
