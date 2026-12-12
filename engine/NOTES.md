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
| `ai_edit.py` | **AI video edit of a moving object** (stretch): cut segment, fal video-edit model with reference images (Kling O3 Pro, cached), temporal alignment, register/colour/grain, composite only inside the dilated SAM mask |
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
# 5. AI video edit of the handheld bag (stretch; Kling result cached in projects/_engine/bag/work)
./projects/_engine/bag/run_bag.sh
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

## Skin detail restore (lip-sync composite, round 2)
The lip-sync model regenerates fine detail. Moles under the lower lip faded, lips looked airbrushed, and the
high-pass correlation between source and sync output is only 0.04–0.49. `restore_detail()` in `speech.py`:
- **Texture** (pores, stubble, grain): frequency separation, using the source band below σ=1.5. It is warped onto
  the synced frame by a thin-plate spline through Vision landmark pairs (both sets temporally smoothed ±2 frames,
  crop border pinned). It applies everywhere on the lower-face skin except a feathered lips/mouth-opening and nose
  exclusion. Why σ=1.5: at σ=3 the source's expression folds (the smile line of an open mouth) ghosted onto a
  closed synced mouth, and fine texture is random enough that 1–2px warp error is invisible. Pure DIS optical flow
  was tried and failed where the jaw position differs (10–13px).
- **Moles:** tracked explicitly in the source. Detection is DoG σ1–σ3 local minima < -6 on skin. Linking is in
  face-normalised coordinates via a similarity from eyes/nose/contour, because the head moves ~200px in 5s.
  Fragments are merged and gaps interpolated. Each mole is mapped into the synced frame with the jaw warp, snapped
  to the model's own copy if one exists within 4px, smoothed over ±2 frames, then pasted with a wider band
  (σ=4, 6px feathered disc), fading in/out over 3 frames at track ends. Sponsor line: 10 tracks, 3.1 moles/frame.
- **Lips:** the fine band (σ=1) is boosted on the lips only, by the measured source/sync energy ratio (1.30 here,
  clamped to [1, 1.6]).
- **Grain synthesis** is skipped when the restore is on (the source's own grain comes back with the texture).
- **Verified:** 3x mouth strips at both cut points plus start/middle/end
  (`projects/_engine/speech/v3_cmp_a.png`, `v3_cmp_b.png`). Fine-band frame-to-frame change in the composited
  area: source 3.25, v2 3.19, v3 3.17, so no shimmer is added. Output: `projects/_engine/speech/sponsor_v3.mp4`.

## Speech audio: the "pop" and the voice tells (round 3)
- **The pop was a click at the splice start.** TTS clips can begin mid-waveform: `af5dedfbf43` ("Kaufland",
  used by `web/public/demo/selly-outro-aurum-voice.mp4` and sponsor_v3) has a first sample of 0.0486. It was
  placed with no fade, giving a step at 28.708s (LPC-residual impulse 49.9x the local level, a 0.064 sample
  step). The linear-phase EQ smeared it further. Fix: DC removal plus a raised-cosine fade (8 ms in, 12 ms out)
  on the raw clip, then 3/20 ms fades after processing. After: 1.6x and 0.009 (af5); 7.8x to 1.1x (a258).
- **The other flagged times (30.77, 30.85, 32.745) are the loudest syllables of the new line**
  ("AURUM", "material"), +16.5 dB over its median level, over a pause in the original. They are not clicks:
  the waveform is clean. The TTS has a wider level spread than the mic-compressed original (p95-p50 of 10 ms RMS:
  12.1 dB after EQ vs 10.7 dB). Fix: `match_dynamics`, a gentle compressor (3 ms/80 ms) whose ratio is searched
  so the spread matches (ratio 1.2 here). Those syllables drop to +14.1/+14.0/+12.5 dB, and LUFS matching is unchanged.
- **Band limit:** the source master is low-passed at 15.87 kHz by its codec, while the TTS had content up to 22 kHz.
  `source_cutoff()` measures it and the new line is low-passed there (8th-order Butterworth, zero phase).
- **Room:** `room=None` (default) measures word-end tails (level 30-80 ms after each offset) on the original
  vocals and on the new line. If the original rings >0.5 dB longer, it adds a synthetic-IR room (exponential
  noise, RT60 from the decay slope, 4 ms pre-delay, 4.5 kHz darker) and searches the wet level that matches the
  tails. The cloned voice already carries most of the room of Selly's own clone samples. Measured: AURUM line
  -14.3 vs -13.4 dB, so wet 0.08 (RT60 0.34 s) brings it to -13.4. Kaufland line -13.9 vs -13.5, so no room.
  `room=0` turns it off.
- `RECAST_NO_FAL=1` makes a lip-sync cache miss raise instead of calling fal (offline re-renders).
- Outputs in `projects/_engine/speech/`:
  - `sponsor_v4.mp4`: Kaufland line `af5`, same inputs as v3.
  - `outro_aurum_v4.mp4`: AURUM line `a258` on r530's desk-swapped video, room auto (wet 0.08).
  - `outro_aurum_v4_dry.mp4`: the same with no room (A/B).
  Both reuse the paid sync-3 results. r530's result was re-keyed from the old cache key after checking its crop is
  the same box and frames (only re-encode noise, mean 0.8 levels).
  Measure with `projects/_engine/speech/tools/pop_metrics.py label=file ...`: LPC-residual impulses, 10 ms RMS
  p95-p50, and the HF band above the codec cutoff.

## Speech preview + lip-sync cache
- `replace_speech(..., keyframe=t, keyframe_dir=d)` composites only ±12 frames around t, skips the encode and
  writes 2x lower-face `before.jpg`/`after.jpg`. `api.preview` returns these for `lipsync` items that have an
  audio asset (cached work dir `<project>/engine_cache/speech_<hash>`).
- `face_source`: the crop sent to lip sync always comes from the pristine project source (`render` passes it).
  The lip-sync cache key uses only deterministic inputs (crop pixels, the new line's file hash, slot, frames),
  so preview, render and re-renders share one fal result. The old key hashed separated vocals, and demucs'
  random shift made them differ per run, which caused one wasted fal call. Demucs is now also seeded.

## Edited images from the backend: isolate the real edit
Backend image assets are the model re-rendering a frozen base crop (`_src_<planItemId>.jpg`, saved next to the
asset). That frozen frame includes things that move in the real video (the host, and the chips bag behind and
beside the clear Prăjitură box in the intro). Comparing hero vs my plate marked all of that as "changed". In
intro r1 only the front-occluder classification kept frozen pixels off live video (that region was "front" in
all 936 frames), which is fragile. `hero_from_image(base_image=...)` registers the base too and keeps
model pixels only where hero ≠ base (blur 1.5, >14 levels, components ≥40px, closed and dilated, feathered).
Intro relabel: the edit was isolated to the six logo areas; the rest stays live source. `api` finds the base
automatically.

## Open issues / next
- Hero small print is still the weakest point. Big text is clean; tiny print looks "rendered" at 3x zoom.
- Untested: light changes over a static product (no light change in G or A).
- Long new lines that exceed the slot by >15% get trimmed with a warning. The backend should regenerate shorter text.

## Verified end to end (api.render, 43s G clip, `projects/_engine/api_e2e/run.py`)
Static AURUM swap (p1 + nested logos p2) + sponsor-thanks voice + sync-3 lip sync (p3) + planar item skipped (p4),
in 342s. Output `projects/_engine/api_e2e/renders/r1/output.mp4`: h264 1920x1080 bt709 + AAC 192k.
QA: flicker ratio 0.97, seam 0.14, A/V 0 ms.

## Verified: intro desk set (A clip, 37s, `projects/_engine/intro_e2e/run.py`)
Backend AURUM relabel (option 0 + its base crop `_src_p1.jpg`), static plate swap, in 79s with the plate and
occlusion cached. Output `projects/_engine/intro_e2e/renders/r2/output.mp4`. Patch flicker 0.041 vs source 0.045,
outside-patch change 0.32 levels. Hand and bag: the hand at 36.2-36.6s passes in front of the boxes and stays
live; the handheld bag passing behind the clear Prăjitură box (35.2-35.8s) is live through the plastic. No frozen
ghosts: in the dynamic strip x480-692, pixels differing >20 levels from the source are a constant 0.42% (just the
new labels). Strips: `occ2_a.png`, `occ2_b.png`, `occ2_c.png` in that folder. The model also replaced the "120 g"
weight on the slate box with AURUM (hero choice, not an engine artifact).

## AI video edit of the handheld bag (stretch, `ai_edit.py`)
- Model: `fal-ai/kling-video/o3/pro/video-to-video/edit` ($0.14/s), the top fal edit model that takes reference images. Refs:
  a nano-banana edit of frame 705 (the bag with an AURUM logo) and the desk hero's AURUM wordmark. Segment 27.0-30.2s
  (80 frames, the bag swings in, is held to camera, turns away).
- **Kling retimes:** it labels 25 fps as 24 and drops frames (73 returned for 80). Resampling with `fps=25` drifts
  by about 2 frames mid-clip (sharp bag over a motion-blurred source, a wrong pose at the end). `align_frames` matches
  every source frame to a model frame on everything outside the object (Viterbi, monotonic). Frames the model did
  not cover keep the source with a hard cut. Result: 1:1 map, one repeated frame, ECC 0.9995.
- Isolation (model vs source difference) keeps 19% of the bag mask: the logo area. Kling's bag otherwise matches
  the source, including motion blur.
- **Verdict:** convincing while the bag is held up (28.0-29.6s). The gold AURUM logo is printed on the bag,
  follows the folds and motion blur, and stays stable frame to frame. **Not invisible on the fast swings:** Kling
  only swaps the logo where it is readable. On the blurred, rotating frames (682-684 entry, 746-747 exit) its own
  output still has the white Deluxe script, and at 742-745 the gold letters are garbled by the blur. About 100 ms at
  each end, at 1x. Selly knows this bag; he could catch the white flash. Fix ideas, not done: propagate the logo
  patch from the nearest good frame by tracking it (with synthetic motion blur), or choose segments without fast
  swings. Files: `projects/_engine/bag/bag_kling.mp4` (full clip), `bag_kling_sbs.mp4` (1x src|out),
  `logo_strip.jpg`, `entry.jpg`, `exit2.jpg`.
