# engine/ — video engine notes

Pixel and audio work for Recast. The backend calls `engine.api` in-process (CONTRACT §4). Every stage writes to disk
and can be re-run alone. Scratch and test outputs go in `projects/_engine/`.

## Modules
| file | what |
|---|---|
| `video.py` | probe, x264 SEI parse, YUV420 frame reader, `YuvWriter` (source-matched x264 + color tags, copies or AAC-encodes audio), BT.709 conversions |
| `static_plate.py` | **static plate swap** (products/logos in a locked-off shot): clean plate, occlusion matting, compositor, QA |
| `hero.py` | `make_hero_still` (fal image edit, n candidates, post-process, Claude vision judge, on-disk cache), `hero_from_image` (register an edited crop/full frame onto the shot) |
| `speech.py` | `replace_speech`: demucs split, sentence or words splice (take pick, room-tone bed), fal lip sync, lower-face composite |
| `ai_edit.py` | **AI video edit of a moving object** (stretch): cut segment, fal video-edit model with reference images (Kling O3 Pro, cached), temporal alignment, register/colour/grain, composite only inside the dilated SAM mask |
| `repaint.py` | **full repaint of a moving object over a window** from chunked Kling edits (same element refs per chunk): per-chunk Viterbi alignment, seam on the most blurred overlap frame, crop-only registration/colour/grain, old-colour residue check with fill from the nearest good frame (moments affine + motion blur), composite over a separate base video, window-only output |
| `speech_full.py` | speech mode **full**: whole vocal stem replaced (per-sentence pitch lift, EQ/band/dynamics/echo/LUFS matched to his stem, continuous room-tone bed, end fades), whole-clip lip sync (LatentSync / sync-2 / sync-3, model-specific args) with a block-wise, memmap-backed lower-face composite (detail restore + tone field) |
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
#    words mode (only "Rider" -> "AURUM"): --start/--end = the original word, several takes, best is picked
.venv/bin/python -m engine.speech --mode words --video projects/selly-outro/renders/r8e5bd88ecc/segments/static_1.mp4 \
  --start 30.22 --end 30.50 --audio projects/selly-outro/assets/a6241cd207c.wav projects/selly-outro/assets/a7a76249414.wav \
  --face-source projects/selly-outro/source.mp4 --out projects/_engine/speech/w.mp4 --work projects/_engine/speech/w_work   # or ./projects/_engine/speech/run_word_v2.sh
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

## Speech: words mode + room tone (round 4)
`PlanItem.replace` (CONTRACT 4.1) is routed by `api._speech_args`. `mode="words"` sends `speechStart/End` as
start/end, `[start, end]` as the span and all `takes`. Sentence mode keeps the old path.
- **Gaps** (`word_gaps`): use the demucs vocal envelope. If the minimum near the word boundary is >20 dB under the
  word's peak, it is a real pause and runs to the end of the quiet part. Otherwise it is co-articulation and
  only the dip counts. selly-outro: "la|Rider" is co-articulated (dip -29 dB at 30.20); the pause after runs
  30.53-30.87.
- **Take choice**: pitch contour shape vs the original word's own F0 edges (YIN `f0_track`/`f0_edges`, 120 ms),
  plus 0.3x the register offset, plus duration (>5 % stretch) and gap penalties, plus 10 per HF click in the raw take
  (`hf_bursts`: a 5 ms >6 kHz window >=12 dB over its +-20 ms neighbourhood). The log has the deltas vs the
  neighbours and vs the original word.
- **Pitch**: one constant formant-preserving shift toward the original register (only if >=0.3 st). Never a
  per-sample shift array: pedalboard/Rubber Band then jumps between blocks. Measured sample steps of 0.44 meant
  audible clicks inside the vowel (r8e5bd88ecc 30.2856) and a quiet first 20 ms of the word.
- **Placement**: the new word's audible onset (-20 dB from its peak). Co-articulated joins: at the left
  crossfade centre, so the voices overlap and no hole opens. After a real pause: at the original word's audible
  onset. Contract says "never earlier than start + 0.10"; for words mode that would put a pause where Selly
  has none, so it is applied in sentence mode only.
- **Room tone bed** (`room_tone`, both modes): demucs puts the room's noise floor into the vocal stem
  (bg = mix - voc is -59 dB with nothing above 6 kHz). Swapping in a clean take therefore removed the floor
  (r8e5: -51 dB broadband / -79 dB >6 kHz at 30.205-30.235). Now a synthetic bed runs under the whole replaced
  span: shaped noise with the per-bin median spectrum of the vocal stem's quietest 10 % frames, mono when
  L/R coherence >0.9. It fades in power-complementary to the original stem (`_bed_mix`): only the voice is
  crossfaded, the floor never dips. The spectrum matches the real pause within 1-2 dB (total and >6 kHz share).
- **Lip sync**: only new word +-0.25 s. The blend in and out is a 4-frame raised cosine (`_word_blend`), placed
  where synced and source mouth shapes agree best (inner opening + width + height, % face width).
- **Tone field** (`tone_field`, both modes): sync-3 re-renders the lower face warmer (+4 R/G, -1 B in the
  word window), and a single offset from outside the face missed it. Now a smooth correction field is estimated
  on flat skin inside the blend region (no lips, no edges) and filled across the mouth by normalized convolution.
  Residual is within +-1.8 levels, with no hue cast.
- Sentence mode: the new voice never starts within 100 ms of the previous word (r9b6: 40 ms). If there is no
  >=150 ms pause before the line, `prev_pause_end` in audio.json says where the last real one is.
- Result `projects/_engine/speech/outro_word_v2.mp4` (drop-in for r8e5bd88ecc/output.mp4). At 30.205-30.235
  it reads -18.6 dB broadband / -55.4 dB >6 kHz (source -22.4 / -52.8; r8e5 -51.1 / -79.4). No HF bursts in
  29.5-31.5 except the source's own consonants. Pitch joins are +1.08/-1.77 st (Selly's own "Rider"
  +1.51/-2.06). Outside the cuts: AAC noise only. Tool: `projects/_engine/speech/tools/join_metrics.py`.
- outro_word_v1.mp4 (my mp3 takes, varying pitch curve) is superseded: it has the Rubber Band clicks.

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

## Round 5: intro promo (bag repaint + full re-voice) and ai-video in api.render
- **Bag repaint** (`repaint.py`, scratch `projects/_engine/intro_hero/`): 2 Kling O3 chunks (373+213, 575+192) with the
  same element (front_1 + back_0 refs, nano-banana) composited over desk_v2: 0% purple left, seam at 577 (blurred
  swing), frame 372 filled from 373. White-residue check gave false positives on the silver crimp: threshold 0.05
  for AURUM, 0.25 in the generic path.
- **Speech full** (`speech_full.py`): demucs over the clip, whole vocal replaced, pitch lift (<=2 st, 0.7 x gap) per
  sentence, EQ/band/dynamics/room (gate 0.2 dB)/LUFS matched to HIS stem, room-tone bed, fades only for a whole-clip
  window. `replace_full()` = api entry: cuts the window (PCM .mov), re-voices, lip-syncs, splices back.
- **LatentSync drops the last N % 16 frames** (394 -> 384, 250 -> 240). The old code time-STRETCHED the short
  result over the clip = lips from up to 7 frames earlier = warped/shrunk mouth, cheek seams (frames 110/170 of
  promo10, rejected by QA). Fix: send the crop padded to a multiple of 16 (mirrored frames + silence), map result
  frame i to frame i; resample only if a model changes fps (>20 % frame-count difference).
- **track_moles crash**: `list.remove(dict)` compared numpy arrays -> remove by identity.
- **ai-video in api.render** (`ai_video.py`, CONTRACT 4.2): SAM track from the backend's analysis (or fal SAM 3),
  front/back in-shot refs (nano-banana-pro, $0.15 each), Kling chunks <=10 s, cover-lookup cache, clipOf projects
  work in the parent's frames (selly-promo frame i = selly-intro frame 516+i), cost guard `confirmCost`, Kling
  heartbeat lines in the job log, interrupted Kling requests resumed from `<result>.pending.json`.
- fal prices checked with the pricing API: Kling O3 $0.14/s, nano-banana-pro $0.15/img, LatentSync $0.005/s,
  sync-2 $3/min, SAM 3 video $0.005/16 frames; nano-banana-3 reports "1 unit" (unknown) -> not used for refs any more.
- **Old-bag flash (promo10 frames 84-85 = source 600-601):** SAM 3 lost the bag on a blurred swing, the composite
  passed the frame through. `repaint.fill_mask_gaps` now warps the neighbours' masks into interior gaps (<= 8 frames)
  with DIS optical flow; frames where Kling left the object as it was (< 4 levels from the source in the mask) go to
  the fill path; `ai_video` fails the item (QA gate) if any frame in the range still matches the source.
- **Known case: loose pieces of the old product** outside the package (a purple Blue Chip in his free hand, promo10
  frames 0-27). Kling only repaints inside the package mask. `loose.py` (generalised from the orchestrator's
  fix_chip.py) tracks a MOVING magenta-brown blob outside the package (static desk items with the same colour are
  rejected; a track that stops moving is cut), recolours it in Lab to the new bag's chip colour. Runs as an ai-video
  post-step (`aiVideo.loosePieces`, default on). Not handled: pieces of other colours (biscuits, drinks).
- **Lip sync choice (promo10, same audio, same frames):** LatentSync (fixed) clean but soft (lip HF 0.89), sync-2
  crisp (1.18) but mouth half open in pauses (6.4 % face), sync-3 closest to him (0.91, pauses 2.3 %, speaking 4.6 vs
  his 4.5). sync-3 is the render default (user decision); sync-2 via `replace.lipsyncModel` / preview env.
- **Pitch lift off by default** (`pitch_cap` 0): the formant-preserving shift sounded robotic to the user.
- nano-banana-pro with aspect_ratio "auto" followed the PACKSHOT's 3:4 and re-framed the shot (bag 2x bigger):
  references now force the frame's own aspect ratio.

### Studio bag swap (ai-video), how to run it (round 5 end state)
1. Open selly-promo in the Studio, Plan tab (or ask the Director: "replace the chips bag in his hand with <product>").
2. On the `blue-chips-bag` row, give the item a product image: **generate** (packshot) or the paperclip to upload one.
   (No image means the engine makes a text-to-image packshot from the `change` text, +$0.15.)
3. Switch the row **on**. The amber line shows the estimate (~$1.39 for 9.9 s); switching on sets `confirmCost: true`.
   Leave the desk rows on or off as wanted (on means the bag is composited over the static-swap result).
4. Press **RECAST**. The job log shows `ai-video: kling: rendering 3m10s (~40%)` heartbeats.
- Cost per NEW product: Kling ~$1.40 (one ≤10 s chunk) + nano-banana-pro refs $0.30 (+$0.15 packshot) = ~$1.70-1.85.
  The same product/prompt again: $0 (Kling + refs cached by source window, ref bytes, prompt).
- Time: new product ~16 min (Kling ~12 min incl. queue, then repaint + loose pieces ~2-3 min); cached ~2-3 min.
- Tested: CRUNCHO (green sour-cream & onion bag), `projects/_engine/api_test/cruncho/output.mp4`. No purple left in
  the bag region (residue 0 frames), hands intact, flash frames 84-85 filled (SAM mask gap 600-601), QA gate clean,
  loose chip in frames 0-27 recoloured to the new chip colour.
- Loose-piece detector (`loose.py`): a held piece = an old-colour blob outside the pack, not on the head (Vision face
  box + hair above), that moves EVERY frame (median step >= 8 px), cut at its first 5-frame static run; every track
  scoring >= 60 % of the best is recoloured (selly-promo has TWO held chips: frames 0-27 and 101-138, both fixed in the CRUNCHO render).
  `RECAST_LOOSE_DEBUG=1` prints the candidate list. Small leftovers: a dark rim on the chip edge in frame 0, and the
  motion-blurred chip leaving the frame at 27.
- Spend this round (fal): sync-2 $0.50, LatentSync probes ~$0.10, sync-3 x2 $2.67, CRUNCHO Kling $1.40 + refs $0.30
  (+ earlier nano-banana probes). Failed calls (storage 403, exhausted balance) were not billed.

## Round 6
- **Director-made ai-video items** (render r69429b297e: p1 bag → Chio, p2 label text, both `asset.kind: generate`
  without an image): `api._ai_lead` merges a group into ONE Kling run; the lead carries every item's `change`
  (label text folded into the bag prompt) and, without an image, all items' asset labels for the packshot. The
  packshot prompt now asks for ONE product, front view only (the Director's label said "front and back packshots").
  p1/p2 were `enabled: false` in the user's render (UI issue, the orchestrator fixes RECAST warnings).
- Sentence-mode speech keys lip sync on the PRISTINE source crop (`face_source=src`), so re-rendering with a bag
  swap reuses the cached sync-3 result ($0): confirmed on the Chio run.
- Voice identity experiments (stopped by user decision; kept for reference, `projects/_engine/vc/`):
  resemblyzer sim (standard / held-out intro) and ECAPA (standard / held-out); his outro vs intro = 0.978 / 0.93.
  | candidate | sim | held-out | ECAPA | held-out | words |
  | ElevenLabs v3 take S1 (clone v2) | 0.929 | 0.926 | 0.599 | 0.612 | 0.96 |
  | Seed-VC v1 speech (22 kHz), ref = 27 s outro vocals | 0.947 | 0.932 | 0.784 | 0.738 | 1.00 |
  | MiniMax clone + speech-02-hd (Romanian boost) | 0.931 | 0.922 | 0.645 | 0.591 | 1.00 |
  | Chatterbox HD S2S | 0.907 | 0.893 | 0.703 | 0.664 | 1.00 |
  The user heard Seed-VC as "still robotic"; chosen voices are ElevenLabs takes #2/#3. Seed-VC needs a separate
  venv (`projects/_engine/vc/.venv`, torchaudio save patched to soundfile, F0 float32 on MPS).
- Laptop has 8 GB RAM: run heavy local jobs one at a time, `OMP_NUM_THREADS=3`.
- Round 6 renders (all full mode on `promo_bag10_fixed.mp4`, pitch lift off, sync-3, -19.8 LUFS), runner
  `projects/_engine/intro_hero/run_promo_v2.py VOCAL ALIGNMENT|- OFFSET MODEL OUT` (OFFSET = clip time of the vocal's
  sample 0; raw takes placed so speech starts ~0.9 s like his):
  - chio-bag.mp4 (Director plan r69429b297e, $1.85, lip sync from cache), promo-final-v3a (voice #3 a55b1e54067),
    promo-final-v3b (voice #2 seed 317909288 at 0.87 s; the user's Romanian pick), promo-final-en (line A, clone
    "Recast · @selly", eleven_v3 seed 842922994 at 0.77 s; takes + scorer in `intro_hero/en_takes/`).
  - Romanian R1 (comparison only): takes in `intro_hero/ro_takes/`, pick seed 11 (sim 0.912, Scribe 100 %); audio
    built in `speech_v2_ro_11/`, sync-3 NOT run (fal balance exhausted). Resume: `run_promo_v2.py
    projects/_engine/intro_hero/ro_takes/ro_11.wav - 0.82 fal-ai/sync-lipsync/v3 promo10_ro.mp4`.
