# Task 3: Recast Studio, Full Overview

> The main product. Feature 1 (Creator Fit Scanner) and Feature 2 (Negotiator) are add-ons around it.
> Companion to `PLAN.md` (timeline, risks, checklists live there). This file is the **product + architecture** deep-dive.

---

## 1. What it is (one paragraph)

Recast Studio takes a finished promotional video (UGC ad, influencer review, app promo, music video) and **turns it into a new ad** for a different product, feature, flavor, market or language. It **understands** what the video promotes and when, lets the user **ask** for changes in plain language, **creates or accepts** the assets needed, and **re-renders** only what must change: visuals, voice, lip movements, captions, CTA. The result should look and sound like the original shoot. Creators license their videos for reuse and get paid per recast.

---

## 2. What the user can actually DO

### 🔍 Understand
- Upload a video (or import one from the Creator Fit Scanner).
- Instantly see **what it promotes**: brand, product, feature, main claim, CTA, audience guess.
- See **every promo moment** on a timeline, by lane: Speech · Screen · Product · Logo/Label · On-screen text · CTA. Each moment has a difficulty badge (🟢/🟡/🔴).
- Click any moment → jump there; the object is highlighted in the frame.
- Read the full transcript and click a word to jump to it.

### ✏️ Change (by chatting with the Director)
- **Swap the product**: "Make it Mango Cola" (label swap, static table swap, or AI 3D swap).
- **Swap the app feature**: "Promote the calendar feature instead" (new screens + new spoken line + new caption).
- **Swap the brand entirely**: "Turn this into an ad for our energy drink" (all lanes at once).
- **Change only part of it**: "Only change 0:05–0:09", "Keep the voice, change only the visuals."
- **Change the words**: "Make the claim '50% less sugar'", "Make the CTA 'available at Lidl'."
- **Localize**: "Spanish version", "German version for Austria, swap the beer for a local brand."
- **Remove**: "Remove the logo on the shirt", "Remove the price tag."
- **Tweak**: "Make the line shorter / funnier / more Gen Z", "Bigger caption", "Use our brand font."

### 🎨 Create assets
- **Attach**: product photos, logos, screen recordings, screenshots, brand font/colors.
- **Generate with AI**: packaging/labels, app screens in the app's style, captions in the original style, new spoken lines in the creator's voice.
- **Auto-prep**: background removal, perspective fit, light/color match, quality warnings.
- **Regenerate / pick**: each generated asset comes in 3–4 options, and the user picks one.

### 🎛️ Control
- **Edit Plan checklist**: every change is a row (moment · what changes · new line · asset · method · difficulty). The user can edit text inline, toggle rows on/off, or swap an asset.
- **Key-frame preview** of each change in seconds, before the full render.
- **Fix by chat after render**: "the caption at 0:12 is too big" re-renders only that segment.
- **Manual override (pro mode)**: drag the 4 corners of a tracked surface, nudge the time range of a moment.

### 📦 Output
- **Before/after slider**, side-by-side, per-moment comparison.
- **Versions**: every recast is saved as a version of the source (v1 Mango, v2 Spanish, v3 Lidl CTA…).
- **Variant factory (stretch)**: one request → N variants ("5 different hooks", "every flavor we sell").
- **Export** MP4 in the original resolution/aspect ratio, with an "AI-edited" label (visible or metadata only).
- **License panel**: creator consent status + royalty per export.

---

## 3. Who uses it, and how (user stories)

**A. App marketer, "new feature launch"**
Has 10 UGC videos promoting their app's AI notes feature. Launches calendar sync. Uploads one video → *"Promote calendar sync instead"* → Director generates calendar screens in the app's style, rewrites the spoken line, updates caption + CTA → preview → recast. Repeats for all 10 with the same request. Launch campaign in an afternoon, no new shoot.

**B. CPG brand manager, "new flavor"**
Cola UGC from 2 years ago performs great. New Mango flavor launches. Uploads video + Mango can photo → *"Make it Mango"* → label swap on the can in hand, static swap of the cans on the table, line "so refreshing" → "that mango hit is unreal" → recast.

**C. Agency, "localization"**
One English review video for 6 EU markets. *"Make German, Spanish and Romanian versions, and swap the store CTA to the local retailer."* → 3 versions, creator's own cloned voice, lip-synced, local CTA.

**D. Music label / media, "regional product placement"**
3-min music video, beer brand on screen at 1:32 for 5s. *"For the Romanian release, replace the beer with Ursus."* → only those 5s are touched.

**E. Retail reviewer content, "static desk swap"**
10-min desk review with products on the table. *"Replace all table products with our brand's range"* → one hero still, applied across the whole video.

---

## 4. Screen-by-screen walkthrough

1. **Library**: grid of source videos + their versions. "New Recast" button. Each card shows the license status.
2. **Upload → Analyzing**: progress animation with live findings popping in ("Found product: Blue Chips · Found 3 spoken mentions · Found CTA at 0:21"). Takes ~30–60s, so we make the wait feel like part of the experience.
3. **Studio** (main screen)
   - **Top:** "What this video promotes" card.
   - **Center:** video player with object highlight overlays.
   - **Bottom:** multi-lane timeline + transcript strip.
   - **Right panel:** Director chat → Edit Plan checklist under it.
4. **Asset drawer** (opens from a plan row): attached vs. generated tabs, 3–4 generated options, auto-prep result, quality warnings.
5. **Preview**: for each plan row, before/after key frame pair. Approve all → Recast.
6. **Rendering**: stage-by-stage progress per segment (Tracking → Compositing → Voice → Lip sync → Assembling), with thumbnails appearing as segments finish.
7. **Result**: before/after slider, per-moment compare, "fix by chat", export, save as version.

Design: dark, cinematic, pro-tool feel (think video editor meets chat). Smooth transitions. The timeline lanes lighting up during analysis is a signature moment.

---

## 5. How I'd build it

### 5.1 Architecture

```
┌──────────────────────────── FRONTEND (Next.js + Tailwind + shadcn) ───────────────────────────┐
│  Library · Studio (player, lanes, transcript) · Director chat · Edit Plan · Asset drawer ·    │
│  Preview · Render progress · Before/after slider                                              │
└───────────────▲──────────────────────────────────────────────────────────────▲───────────────┘
                │ REST (projects, plans, assets, renders)        status polling │ / streaming chat
┌───────────────┴──────────────────────── BACKEND (Python, FastAPI) ───────────┴───────────────┐
│  API layer ── Job runner (background tasks, one job per stage, status + logs on disk)         │
│                                                                                               │
│  ┌─ ANALYZER ─────────┐  ┌─ DIRECTOR (Claude agent) ─┐  ┌─ ASSET STUDIO ──────────────────┐   │
│  │ ingest, transcript │  │ chat + tools → Edit Plan  │  │ attach, AI generate, auto-prep, │   │
│  │ OCR, vision, shots │  │ script rewrite, routing   │  │ quality check                   │   │
│  │ → Promo Map        │  └───────────────────────────┘  └─────────────────────────────────┘   │
│  └────────────────────┘                                                                       │
│  ┌─ SWAP ENGINES (one per method) ───────────────────────────────────────────────────────┐   │
│  │ Static set · Planar track · Text re-render · AI video edit · Voice · Lip sync          │   │
│  └───────────────────────────────┬───────────────────────────────────────────────────────┘   │
│                    ┌─ COMPOSITOR (shared quality layer) ─┐   ┌─ ASSEMBLER ─┐  ┌─ QA ─┐        │
│                    │ occlusion, light follow, color,     │ → │ stitch, mix │→ │checks│        │
│                    │ grain, blur, feather                │   │ re-encode   │  └──────┘        │
│                    └─────────────────────────────────────┘   └─────────────┘                  │
└───────────────────────────────────────────┬───────────────────────────────────────────────────┘
                                            │
        fal.ai (video edit, lip sync, segmentation, image gen/edit) · ElevenLabs (voice) ·
        Claude API (Director, vision, Promo Map) · ffmpeg + OpenCV (local)
        Storage: local folders per project
```

### 5.2 The engines

**1. Analyzer → Promo Map**
- Ingest: normalize fps/resolution, extract audio, extract frames (all frames for compositing, ~2 fps samples for analysis).
- Signals: transcript with word timestamps · OCR on sampled frames · vision LLM on samples (objects, screens, logos, what's being shown) · shot boundaries · face tracking (for lip sync) · camera-motion check (static vs moving, which decides static vs planar engine).
- Claude merges signals into the **Promo Map**: the pitch summary + list of moments (time range, lane, bounding box, description, linked moments e.g. "spoken mention of Blue Chips ↔ chips bag on screen", recommended method, difficulty).
- Refinement: for each moment, find exact start/end frames by tracking the object outward from the sampled frames.

**2. Director (Claude as a tool-using agent)**
- Context it always has: the Promo Map, transcript, current Edit Plan, available assets, brand info from the chat.
- Tools it can call (described here, built at the event):
  - *read moments* (filter by lane/time)
  - *propose / update Edit Plan rows*
  - *rewrite a line* (with a duration target in seconds, the creator's tone, language)
  - *request an asset from the user* (asks in chat with an upload button)
  - *generate an asset* (calls Asset Studio)
  - *preview a moment* (renders key frame)
  - *start render*
- Rules: keep all lanes consistent; ask only when necessary; respect difficulty (warns on 🔴 moments and offers alternatives like trimming); never change moments outside the user's requested scope.

**3. Asset Studio**
- Attach path: upload → classify (product photo / logo / screen recording / screenshot / font) → auto-prep.
- Generate path: per asset type (see PLAN.md §3.1 table), always conditioned on **the original frame** so angle, lighting and style match. Returns 3–4 options.
- Auto-prep: background removal, perspective fit to the tracked surface, color/light match.
- Quality check: vision model compares asset vs. scene and warns about mismatched lighting, low resolution or wrong angle.

**4. Swap engines (routing table)**

| Moment | Condition | Engine | Quality |
|---|---|---|---|
| Product/logo on table, camera static | object never moves | **Static set** (hero still + per-frame compositing) | 🟢🟢 |
| Phone screen, rigid label, poster, billboard | flat surface, any camera motion | **Planar track** + corner pin | 🟢 |
| On-screen caption / price / CTA card | text overlay | **Text re-render** (inpaint old text, render new in matched style) | 🟢 |
| Spoken mention | face visible | **Voice** + **Lip sync** | 🟡🟢 |
| Spoken mention | face not visible (voiceover) | **Voice** only | 🟢 |
| Product held in hand, floppy bag, 3D shape change | non-planar | **AI video edit** (short segment, reference image) | 🟡/🔴 |
| Logo removal | anywhere | Inpainting (static: once; moving: AI video inpaint) | 🟢/🟡 |

**5. Compositor (shared quality layer, used by all visual engines)**
Occlusion masks (hands/person in front stay on top) · light follow (match per-frame exposure/color drift) · color match · screen glow & reflections · motion blur from track velocity · live grain · edge feather · temporal smoothing. This layer is what makes edits look untouched, so we build it once and do it well.

**6. Assembler + QA**
- Stitch changed segments into the original frames, frame-accurate; audio mix (replace only changed words, crossfades, keep music/room tone); re-encode matching original codec/bitrate.
- Automatic QA: flicker score on patched regions, edge-seam check, A/V sync check, lip-sync confidence. Low scores show up as warnings in the Result view.

### 5.3 Data model (conceptual)

| Entity | Holds |
|---|---|
| **Project** | source video, license/consent info, list of versions |
| **Promo Map** | pitch summary + list of Moments |
| **Moment** | id, lane, time range, bounding box/track, description, linked moments, method, difficulty |
| **Chat** | Director conversation history |
| **Edit Plan** | list of Plan Items + status (draft/approved) |
| **Plan Item** | moment ref, change description, new line (if speech), asset ref, method, enabled on/off |
| **Asset** | type, source (attached/generated), original file, prepped file, quality warnings |
| **Render** | version id, per-segment job states, output file, QA scores |

Job states per segment: `queued → running → done | failed` (with logs), so the UI can show exact progress and retry a single segment.

### 5.4 Storage layout (conceptual)
One folder per project: source + normalized video, frames, analysis outputs (transcript, OCR, Promo Map), chat, edit plans, assets (original + prepped), per-render segment outputs, final exports. Every stage writes to disk so it can be re-run alone.

### 5.5 The toolbox: what makes each change seamless

**Golden rule: AI generates the pixels, classical VFX makes them belong.** Every AI output goes through our own compositor (OpenCV) before it touches the final video. Raw AI output is never pasted in directly.

> Model names checked Dec 2026 against fal.ai; they change fast, so re-test in the playground before the event.

#### Foundation (local on the Mac, free)
| Tool | Used for |
|---|---|
| **ffmpeg / ffprobe** | Decode to frames, extract audio, read original codec/bitrate/color space, re-encode to match exactly |
| **OpenCV + NumPy** | Tracking, warping, compositing, color match, grain, blur, Poisson blending |
| **PySceneDetect** | Shot cut detection (re-start tracking per shot) |
| **Apple Vision framework** (via PyObjC) | OCR of on-screen text with positions; free, fast and very accurate on Mac. Fallback: PaddleOCR / EasyOCR |

#### Per engine
| Engine | Tools | Seamless tricks |
|---|---|---|
| **Analyzer** | Claude vision on sampled frames + Apple Vision OCR + ElevenLabs Scribe or Whisper (word timestamps) + PySceneDetect + **SAM 3 / 3.1 video** (fal) to get exact object masks/tracks from a text prompt like "chips bag" | Exact start/end frames by tracking the object outward from detections |
| **Static set swap** | **Image edit model on fal** (FLUX Kontext / Gemini image / Seedream-style, pick in testing) for the one hero still; Photoshop Generative Fill as manual fallback | Per-frame occlusion (SAM 3 "person" mask), light follow, live grain, shadow kept from hero still |
| **Planar track** | OpenCV: feature points (ORB/SIFT) + homography (RANSAC) + optical flow (Lucas-Kanade) for frame-to-frame stability; SAM 3 mask to keep tracking only on the surface | One-Euro/Kalman smoothing on the 4 corners (no jitter), motion blur from corner velocity, screen glow + original reflections overlaid at low opacity |
| **Text re-render** | Inpaint old text (static: one image inpaint; moving: video inpaint), render new text with **Pillow/Skia**; Claude vision picks the closest Google Font + color + stroke/shadow | Same position/animation per frame (from OCR boxes), same compression softness |
| **AI video edit** (3D/held products) | fal: **Bernini-R Reference Edit Video**, **Kling O1/O3 video edit**, **Wan VACE**, all taking a reference image | Only short segments; output is color-matched, then **only the masked product region** is composited back onto the original (keeps the face, background and grain 100% original) |
| **Voice** | **ElevenLabs** voice clone (professional clone from the 60s sample) + TTS; **Demucs** or ElevenLabs Voice Isolator to separate voice from music | Replace only the changed words; match loudness (pyloudnorm), EQ + room reverb (Spotify **pedalboard**); 20–50ms crossfades; music bed untouched |
| **Lip sync** | fal: **Sync Lipsync 2 / 2 Pro** (best quality, video-to-video), **LatentSync** / **Kling LipSync** as cheaper fallback | Lip sync only the changed seconds (+ a few frames of padding), then composite **only the mouth/lower face** back with a feathered mask so the rest of the frame stays original |
| **Asset prep** | fal background removal (BiRefNet-style), image edit model to relight/re-angle assets to match the frame | Vision check: lighting direction, angle, resolution |
| **Director** | Claude (Opus for planning/chat, Sonnet for fast batch vision) | Keeps every lane consistent |

#### The compositor recipe (applied to every changed region)
1. **Mask**: SAM 3 mask of the region, minus occluders (hands, person), **feathered 1–3px**.
2. **Color match**: Reinhard color transfer in LAB from the surrounding original pixels → insert.
3. **Light follow**: per-frame brightness/color drift measured on a nearby untouched patch → applied to the insert.
4. **Motion blur**: directional blur along the tracked motion vector.
5. **Grain**: measure noise in flat areas of the original, generate fresh matching noise every frame.
6. **Blend**: alpha blend inside, **Poisson blending** (OpenCV seamlessClone) on the edges where lighting differs.
7. **Encode**: same codec, pixel format, color space and similar bitrate as the source (ffprobe → ffmpeg), so the new region gets the same compression artifacts.

#### Optional (only if After Effects is on the Mac)
Mocha planar tracking + AE Content-Aware Fill as a **manual polish pass** on one hero clip. Not in the automated pipeline: driving the GUI with computer use is too slow and fragile for 24h.

---

## 6. Hackathon scope: v1 vs. later

| ✅ In the 24h build | 🔮 Later (mention in pitch as roadmap) |
|---|---|
| Analyzer + Promo Map with lanes | Brand kits (fonts, colors, products saved per brand) |
| Director chat + Edit Plan | Batch: same request across 50 videos |
| Static set, Planar, Text re-render, Voice, Lip sync engines | Team approvals, creator approval flow in-app |
| AI video edit for one segment type (if testing goes well) | API for agencies / ad platforms |
| Asset attach + generate (labels, screens, captions) | Auto A/B performance loop (recast → test → learn) |
| Key-frame preview, render, before/after, versions | Real-time preview, cloud rendering |
| Localization | Royalty payments to creators |
| Manual corner override | Full timeline editor |

---

## 7. Edge cases to handle (or at least message nicely)

- **No face visible during speech** → voice only, no lip sync.
- **Several products in one frame** → Promo Map lists each separately; the user picks which to swap.
- **New line is much longer than the old one** → Director rewrites shorter, or warns that the speech will be stretched.
- **Hand fully covers the product for a while** → occlusion keeps the hand; nothing to swap during those frames.
- **Fast camera motion / cuts** → segments split at shot boundaries; tracker re-initialized per shot.
- **Music under speech** → separate voice from music before replacing words (source separation), then remix.
- **Unsupported request** ("make him wear a red hoodie") → Director says it's out of scope for v1 instead of producing a bad result.
