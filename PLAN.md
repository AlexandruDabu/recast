# RECAST — Hackathon Master Plan

> Working name: **Recast** (alternatives: *Rerun*, *Remix*, *SwapCut*). Rename anytime.
> Format: 24 hours, solo (me + Claude Code). No code before the event, only this plan.
> Budget: own fal.ai account, so cost is not a blocker.

---

## 0. TL;DR

**One-liner:** *Shoot once, sell forever.* Recast takes a creator video you already licensed and remakes it to promote a different product, feature, or market. The visuals, the voice and the lip movements all change, and the result should look like it was never edited.

**What we build in 24h (priority order):**
1. **CORE: the Recast Studio.** Upload a video, pick what to change (product, screen, script, language), get a seamless new version.
2. **ADD-ON: Creator Fit Scanner.** Paste an Instagram/TikTok account and get "is this creator a fit for my brand?" with reasons.
3. **STRETCH (only if there's time left):** an AI Negotiator that drafts outreach and negotiation emails.

**Quality bar:** *"The video was never changed."* Speed doesn't matter for v1. Quality is everything.

---

## 1. Can we do this with Photoshop / After Effects instead of AI?

**Short answer: yes for the visuals, and often better than AI. No for the voice.**

This is how professional VFX artists already do product replacement:

| Technique | What it does | Looks real? | Automatable? |
|---|---|---|---|
| **Planar tracking + corner pin** (Mocha in After Effects, or OpenCV homography) | Tracks a flat surface (phone screen, can label, logo, billboard, bottle label) frame by frame and pins new content onto it | ✅ Excellent, the Hollywood standard for screen/label replacement | ✅ Fully, with OpenCV in Python. Partly with AE scripting |
| **Content-Aware Fill (AE) / video inpainting** | Removes an object from the video | ✅ Good on simple backgrounds | ✅ AE scripting or AI inpainting |
| **Color match, grain, blur, lighting** | Makes the inserted content take on the footage's look | ✅ This is what makes it "invisible" | ✅ Fully scriptable |
| **Changing a 3D product shape** (a can becomes a bottle) | — | ❌ Very hard classically | Needs AI (video-to-video with reference image) |
| **Changing what the creator SAYS** | — | ❌ Impossible classically, unless we only cut and reorder existing words | Needs AI (voice clone + lip sync) |

### Decision: **Hybrid pipeline, "VFX-first, AI only where needed"**
- **Flat surfaces** (app screens, labels, logos, posters): **classical planar tracking + compositing** in **Python + OpenCV + ffmpeg**. It's deterministic, pixel-perfect, free and fully scriptable, which suits Claude Code well.
- **3D object swaps**: **AI video editing** on fal (short segments only).
- **Speech**: **AI voice clone + AI lip sync**.
- Each segment gets the best tool for the job. The UI can show which method was used ("tracked composite" vs "AI regeneration"). That's a good story for judges: *we use AI only where classical VFX can't do the job.*

### Why not drive After Effects / Photoshop?
- Controlling the Mac GUI (computer use / clicking around) is **slow and fragile**. One popup breaks the run. Not for the demo path.
- AE scripting (ExtendScript run from the command line via AppleScript) and community Adobe MCP servers do exist, but they need a license and setup and are harder to debug in 24h.
- **OpenCV gives the same planar-tracking result**, and everything stays in code we control.
- **Optional upgrade:** if there's an After Effects license on this Mac, use AE **Content-Aware Fill** as a manual "polish pass" fallback for one hero clip. Decide before the event (see §13).

---

## 2. Use cases (ranked by how likely we are to nail them)

| # | Use case | Example | Method | Confidence |
|---|---|---|---|---|
| **A** | **App feature swap** | Creator shows feature X on the phone → now shows feature Y, and says "Y" | Planar track phone screen + new screen recording + voice + lip sync | 🟢 High. **Hero demo #1** |
| **B** | **Label / logo swap** | Cola → Mango Cola: same can, new label | Planar/cylindrical track the label + composite + voice + lip sync | 🟢 High. **Hero demo #2** |
| **C** | **Regional product placement** | 3-min music video, 1:32–1:37 Heineken → local beer for another country | Auto-detect brand segment → swap (B or D) on just those seconds | 🟡 Medium-high. **Hero demo #3** (wow factor) |
| **D** | **Full 3D product swap** | Can → bottle of a different shape | AI video-to-video with reference image, short segment | 🟠 Medium, quality varies. Show only if the result is great |
| **E** | **Localization** | Same video, now in Spanish/German with the creator's own voice and lips | Transcribe → translate → voice clone → lip sync | 🟢 High. **Safety-net wow** |
| **F** | **Variant factory** | 1 video → 5 ad variants (different hooks/features) for A/B tests | Batch of A/B/E | 🟢 If time allows; mostly UI |
| **G** | **Static set swap** | Creator at a desk, products standing on the table for the whole 10-min video → replace them with entirely different products for the whole video | "Edit one frame, apply to all" (see §2.1) | 🟢🟢 **Highest.** Easiest win + best "whole video changed" wow |

### 2.1 Use case G: Static set swap (products sitting on a table for the whole video)

**Key insight:** in studio-style videos the camera is on a tripod and the products on the table never move. That makes this the **easiest case, not the hardest**, because it's the same few pixels in every frame. So we **edit ONE perfect frame**, then apply it to all frames, only fixing the moments when something passes in front of the product.

**How it works:**
1. **Check the camera is locked:** compare background pixels across the video. If there's tiny shake, track it with a small planar track and move the patch with it.
2. **Pick a clean frame** where nothing covers the products.
3. **Mask the products** (segmentation, click on them in the UI).
4. **Make the hero still:** replace the products in that ONE frame with an **AI image edit** (fal, with reference photo of the new product), or by hand in Photoshop. Since it's one image, we can regenerate 20× and pick the perfect one, at near-zero cost. If the new product is smaller, the background behind it gets filled in the same still.
5. **Composite into every frame:**
   - **Occlusion:** where the person/arm/hand moves in front of the product area, keep the original pixels (per-frame person mask).
   - **Light follow:** measure brightness/color of a nearby untouched area of the table every frame and apply the same change to the patch (cameras auto-adjust exposure slightly; a "frozen" patch would give it away).
   - **Live grain:** add fresh noise every frame matching the footage. A patch with frozen noise is the #1 giveaway.
   - **Shadows/reflections** on the table come from the hero still, so they stay consistent.
6. **Interaction moments** (creator picks up or touches the table product): auto-detected and flagged on the timeline. Options: AI video edit on just those seconds, or trim them. Products **held in hand** (like a chip bag held up to the camera) are a different case: tracking + label swap (B) for rigid packaging, AI video edit (D) for floppy bags.

**Why it's a great hero demo:** a 10-minute video, every product on the table changed, works on real influencer formats (unboxings, reviews, podcasts with products on the desk), and it's cheap because there's 1 AI image call instead of 10 minutes of AI video.

---

## 3. The Recast pipeline (core architecture)

Each stage writes its results to disk, so any stage can be re-run without redoing the previous ones (important when iterating at 3 AM).

```
INPUT VIDEO
   │
   ├─▶ [1] INGEST ─ normalize (ffmpeg): fps, resolution, extract audio, extract frames
   │
   ├─▶ [2] UNDERSTAND
   │      ├─ transcript with word-level timestamps (speech-to-text)
   │      ├─ scene/shot cuts
   │      └─ "brand moments": where & when the product/logo/screen is visible
   │          (vision LLM on sampled frames → time ranges + bounding boxes)
   │
   ├─▶ [3] PLAN THE EDIT (LLM, "the Director")
   │      Input: transcript + brand moments + user's brief ("promote feature Y" / "Mango Cola" / "Spanish")
   │      Output: an EDIT PLAN (JSON): list of segments, each with
   │          { time range, type: screen|label|object|speech, method: classical|ai,
   │            new script line (same syllable length ±10%), asset to insert }
   │      → User reviews/edits the plan in the UI before rendering (human in the loop)
   │
   ├─▶ [4] VISUAL SWAP (per segment)
   │      ├─ CLASSICAL: user clicks 4 corners on frame 1 → planar track across the segment
   │      │     → warp new asset → occlusion mask (fingers over screen/label, via segmentation)
   │      │     → color match + light wrap + grain + motion blur → composite
   │      └─ AI: send short clip + reference image of the new product to fal video-edit model
   │            → get back segment → color-match back to original
   │
   ├─▶ [5] VOICE SWAP (per speech segment)
   │      ├─ clone creator's voice from the original audio
   │      ├─ generate the new line(s), matched to original duration
   │      ├─ mix: keep original room tone/music bed, replace only the changed words
   │      └─ LIP SYNC the face on those time ranges only
   │
   ├─▶ [6] ASSEMBLE ─ stitch segments into the original (frame-accurate), re-encode
   │      matching the original codec/bitrate (so the edit doesn't stand out in the compression)
   │
   └─▶ [7] QA ─ before/after slider, flicker check, A/V sync check
```

### 3.1 THE CORE FLOW: Analyze → Ask → Recast (the main user experience)

This is how the user experiences everything above. It must feel **magical and very polished**: upload a 20–25s promo video, the app **understands what it promotes and where**, and the user just **asks** for changes.

#### Step 1: ANALYZE → the "Promo Map"
On upload, the app automatically builds a **Promo Map**: everything that promotes something, with the exact moments.

**What it finds:**
- **The pitch:** what is being promoted (brand, app, product, specific feature), the main claim/benefit, the CTA ("download now", "link in bio"), target audience guess.
- **Promo moments**, each with time range + location in frame + type:
  - 🗣️ **Spoken:** sentences where the product/feature/claim is mentioned (from transcript)
  - 📱 **Screen:** phone/laptop screen showing the app (which screen/feature)
  - 📦 **Product:** physical product in hand / on table
  - 🏷️ **Logo / label:** brand marks on packaging, clothes, background
  - 🔤 **On-screen text:** TikTok/IG captions, title cards, price tags (**OCR**)
  - 🎬 **End card / CTA:** app store badge, logo outro

**How:** transcript (word timestamps) + OCR on frames + vision LLM on sampled frames (≈2 fps) + shot detection → Claude merges it all into one Promo Map. Each moment also gets the **recommended swap method** (static/planar/AI/text re-render/voice) and a **difficulty badge** (🟢 easy / 🟡 ok / 🔴 risky), so we're honest about what will look perfect.

**UI:** video player + **timeline with colored lanes** (Speech · Screen · Product · Logo · Text · CTA). Click a block → jumps to that moment, highlights the object in the frame. Top card: *"This video promotes **Notion's AI meeting notes** to students. Main claim: 'never take notes again'. CTA at 0:21."*

#### Step 2: ASK → chat with the Director
The user talks in plain language, next to the timeline:
- *"Make it promote the calendar feature instead."*
- *"Replace the chips with our new Paprika flavor"* + attaches a photo
- *"Swap everything to Coca-Cola Mango, same vibe, and make the CTA 'available in stores now'."*
- *"Only change 0:05–0:09."*
- *"Make a Spanish version."*

The Director (Claude):
1. Maps the request to **which promo moments change** (all related lanes automatically: screen + speech + captions + CTA stay consistent with each other).
2. **Asks back only when it really must** ("Do you have a screen recording of the calendar feature, or should I generate the screens?").
3. Produces the **Edit Plan**: a readable checklist, each row = moment + what changes + new script line + asset + method + difficulty. User can edit any line, toggle rows off, or chat more ("make the line shorter / funnier").

#### Step 3: ASSETS → attach OR generate
For every change the plan needs an asset. Two paths, per asset:
- **📎 User attaches:** product photo, logo, screen recording, screenshots, brand font/colors.
- **✨ AI creates** from the user's description (+ brand info the Director already knows):

| Asset needed | AI generation approach |
|---|---|
| Product packaging / label | Image gen/edit with reference (keep shape, change design), rendered at the **same angle & lighting** as the original frame |
| App screens | Generate UI screenshots of the feature in the app's style (colors/fonts taken from the original screens); animated via simple scroll/tap transitions |
| Logo / brand mark | From uploaded logo (preferred) or generated |
| New spoken lines | Claude rewrites the script (same length, creator's tone) → voice clone |
| On-screen captions / CTA | Re-rendered in the **same font style, color, position, animation** as the original (OCR gives position + style match) |

**Auto-prep for every asset (both paths):** background removal, perspective fit to the tracked surface, color/light match to the scene, resolution check. **Asset quality check:** a vision model compares asset vs. scene and warns ("your product photo is lit from the left, the scene from the right, generate a matching version?").

#### Step 4: PREVIEW → RECAST
- **Instant preview:** before full render, show **key frames** of each changed moment (cheap, seconds) so the user approves the look.
- **Recast:** full render with per-stage progress ("Tracking screen… Cloning voice… Lip sync… Assembling").
- **Result:** before/after slider, per-moment comparison, chat to fix specific bits ("the caption at 0:12 is too big") → re-render only that segment.

**Definition of "very well done":** detection finds every promo moment in our demo clips (no misses), the Director's plan makes sense on the first try, every changed lane stays consistent (screen, voice, captions and CTA all say the same new thing), and the user never needs to touch a timeline unless they want to.

### The "never changed" checklist (what makes it invisible)
- [ ] **Occlusion:** fingers/hands passing over the screen/label stay on top (segmentation mask).
- [ ] **Color match:** inserted content matches the footage's white balance, contrast and black levels.
- [ ] **Screen glow / reflections:** phones emit light; add slight glow + keep original reflections (overlay original at low opacity).
- [ ] **Motion blur:** blur the insert by how fast the tracked surface moves.
- [ ] **Grain/noise:** add matching noise; clean pixels in noisy footage give the edit away.
- [ ] **Edge feather:** 1–2px soft edges, no hard cut lines.
- [ ] **Compression match:** re-encode so the inserted area has the same compression artifacts.
- [ ] **Audio:** cloned voice has same room reverb; crossfade 20–50ms at word boundaries; keep background music continuous.
- [ ] **Script length:** new line same duration ±10%, so lip sync doesn't stretch.
- [ ] **No flicker:** smooth the tracking over time (temporal filter on corner points).

---

## 4. Tech stack

All of it runs **locally on the Mac** for the demo, since video processing is heavy and there's no time to debug deployment.

| Layer | Choice | Why |
|---|---|---|
| Backend / pipeline | **Python 3.12 + FastAPI** | OpenCV, ffmpeg, AI SDKs are all Python-native |
| Video | **ffmpeg** + **OpenCV** | Tracking, warping, compositing, encoding |
| Segmentation (occlusion masks) | SAM-style model (via fal or local) | Fingers/hands over the product |
| AI models | **fal.ai** (own key) | One account for video edit, lip sync, maybe voice |
| Voice | ElevenLabs (or a fal-hosted voice model, whichever wins research) | Best voice cloning quality |
| LLM ("the Director", fit scoring) | Claude via API | Edit plans, script rewriting, fit analysis |
| Frontend | **Next.js + Tailwind + shadcn/ui** | Fast to build, looks polished |
| Jobs | In-process background tasks + status polling | No queues/infra for a solo 24h build |
| Storage | Local folders per project (`projects/<id>/…`) | Zero setup, easy to inspect |
| Downloader (Feature 1) | cobalt (self-hosted or public instance) + **manual upload fallback** | Platforms can break downloads at any moment |

### AI model research (fill this in BEFORE the event, test each by hand in the fal playground)

| Need | Candidates to test (verify on fal.ai/models, names change fast) | Winner | Notes (speed, quality, max length) |
|---|---|---|---|
| Speech-to-text w/ word timestamps | Whisper variants, ElevenLabs Scribe | | |
| Vision: find brand moments | Claude vision / fal video-understanding models | | |
| Voice clone + TTS | ElevenLabs, fal-hosted voice clone models | | |
| Lip sync (video + new audio) | fal: Sync Lipsync 2 / 2 Pro, LatentSync, Kling LipSync | | |
| Video object swap w/ reference image | fal: Bernini-R Reference Edit Video, Kling O1/O3 video edit, Wan VACE | | |
| Image edit (hero stills, assets) | fal: FLUX Kontext / Gemini image / Seedream-style edit models | | |
| Video inpainting (object removal) | fal inpainting models, Wan VACE | | |
| Segmentation / tracking masks | fal: SAM 3 / SAM 3.1 video (text prompt → masks + tracks) | | |
| OCR | Apple Vision framework (local, free), PaddleOCR fallback | | |
| Voice/music separation | Demucs (local), ElevenLabs Voice Isolator | | |

Full toolbox per engine + compositor recipe: see `TASK3-RECAST-STUDIO.md` §5.5.

---

## 5. Product & UX (screens)

Style: dark, cinematic, "pro editing tool." First impression matters a lot for judges.

1. **Landing / dashboard:** "Shoot once. Sell forever." Buttons: *New Recast* · *Scan a creator*.
2. **Recast Studio (the main screen)**, implementing the core flow in §3.1
   - Upload video (or pick one from Creator Scanner) → analysis animation while the Promo Map builds.
   - Top: **"What this video promotes"** card (product, feature, claim, CTA, audience).
   - Left: video player + **timeline with lanes** (Speech · Screen · Product · Logo · Text · CTA), with difficulty badges on each block.
   - Right: **Director chat** (type requests, attach files) → **Edit Plan checklist** (editable lines, toggle rows, asset per row: 📎 attached or ✨ generated).
   - **Preview key frames** → **"Recast it"** → progress per stage.
3. **Result view:** **before/after slider** (drag across the video) + side-by-side + download. *This is the money shot of the demo.*
4. **Variant factory (stretch):** one source → grid of variants.
5. **Creator Fit Scanner:** paste handle(s) + describe brand/product/target audience → fit score 0–100, audience guess, content style, brand-safety flags, "why/why not", best-performing video examples. → "Send to Recast" / "Contact" (stretch).
6. **Consent & License panel** (small, but always visible): creator approval status, license terms, "AI-edited" label on exports.

---

## 6. Feature 1: Creator Fit Scanner (lite version)

- Input: account URL(s) + brand brief (product, target audience, values, country).
- Steps: fetch profile info + last ~5–10 videos (cobalt / scraping) → thumbnails + transcripts + video understanding → Claude scores fit against the brief.
- Output: **Fit score**, audience guess (age, interests, language/country), tone/style, brand-safety flags, reasons, top matching videos.
- **Fallback:** manual upload of a few videos + pasted bio. **Pre-cache 2–3 demo accounts** so the demo never depends on a live scrape.
- Time budget: **max 3 hours.** It's an add-on.

## 7. Feature 2: AI Negotiator (STRETCH, only after the core is frozen)

- Takes the Fit Scanner result + budget range → drafts outreach email → simulates or handles replies with negotiation rules (max budget, deliverables, usage rights **including Recast reuse rights**).
- Demo version: **chat-style simulation** in the UI (no real emails sent).
- Time budget: **max 2 hours**, or cut.

---

## 8. Ethics & consent (have answers ready, judges WILL ask)

- **"Isn't this a deepfake tool?"** → Recast only works on content the brand **licensed** from the creator. The creator **opts in to reuse rights** and **approves each new version**. Every reuse is logged and **pays the creator a royalty**. Ethics becomes the business model: creators earn money while they sleep.
- Exports are labeled **"AI-edited"** (visible watermark option + metadata).
- Demo uses **our own footage** (filmed by me), so there are no rights issues on stage.

---

## 9. 24-hour timeline

> Rule: **always have a working demo.** Freeze features at H20. Back up every good render the moment it exists.

| Hours | Goal | Done when… |
|---|---|---|
| **H0–H1** | Project setup: repo, Python backend skeleton, Next.js skeleton, `.env` with keys, CLAUDE.md from §12 | Both servers run, keys load |
| **H1–H4** | **Pipeline stages 1–2 = the Promo Map (§3.1 step 1):** ingest + transcript + OCR + vision detection → merged Promo Map | Upload any demo clip → correct Promo Map JSON (pitch, all moments, types, times) |
| **H4–H6** | **Static set swap (Use case G)** first: hero still + occlusion mask + light follow + live grain. It's the easiest win and builds the compositing engine everything else reuses | Hero clip #0: table products replaced for the whole video |
| **H6–H8** | **Classical visual swap (Use case A):** corner picking → planar tracking → composite (reuses G's compositor) → quality checklist (§3) | Hero clip #1: phone screen replaced, looks real |
| **H8–H11** | **Voice + lip sync (stage 5)** + Director LLM edit plan (stage 3) | Hero clip #1 fully recast: new screen + new spoken line, lips synced |
| **H11–H12** | 🍕 Break + **back up hero render #1** | Saved in `demo-backups/` |
| **H12–H14** | **Assets (§3.1 step 3):** attach + AI-generate (labels, app screens, captions) + auto-prep; **Use case B (label swap)** reusing the tracker; on-screen text re-render | Hero clip #2 made fully from a chat request + generated asset |
| **H14–H16** | **Frontend:** Studio: Promo Map timeline lanes, Director chat, Edit Plan checklist, key-frame preview, before/after slider | Analyze → Ask → Recast works end to end in the browser |
| **H16–H17** | 😴 Power nap (seriously) | — |
| **H17–H19** | **Use case E (localization)** reusing the voice pipeline + **C (music-video regional swap)** and/or **D (AI 3D swap)**, whichever looks better in testing + **Creator Fit Scanner lite** | Hero clip #3 + a translated version |
| **H19–H20** | Polish UI, loading states, Consent panel | Looks like a product |
| **🧊 H20** | **FEATURE FREEZE** | No new features. Only fixes |
| **H20–H22** | Negotiator **only if everything is green**; otherwise more polish + bug fixes | — |
| **H22–H23** | Record **backup demo video**; prepare pitch; pre-render every demo result | Demo works offline from backups |
| **H23–H24** | Rehearse pitch 3×, buffer for disasters | Ready |

---

## 10. Demo script (3 minutes)

1. **Hook (15s):** "Brands pay creators thousands for one video, then it's dead in 2 weeks. What if one shoot could promote every product you'll ever launch?"
2. **Live Recast (90s):** Upload a 20s app-promo clip → app says *"This promotes feature X, here are the 6 moments"*, with timeline lanes lighting up → type "promote the new Dark Mode feature instead" → Director asks nothing, generates the new screens itself → Edit Plan appears (new spoken line + new screens + new caption + CTA) → hit Recast (show progress) → **before/after slider**, which is the jaw-drop moment. *(Pre-rendered result ready in case generation is slow.)*
3. **Rapid fire (45s):** desk review video, every product on the table replaced for the whole video (scrub through the timeline to prove it) · Cola → Mango Cola label swap · same video in Spanish with the creator's own voice · music video beer swapped for a local brand at 1:32.
4. **Scanner (15s):** paste a creator → fit score for the brand.
5. **Business + ethics (15s):** creators license reuse and earn royalties on every recast. Market: dynamic product placement (already used by TV networks) made available to every brand.

---

## 11. Risks & fallbacks

| Risk | Fallback |
|---|---|
| AI 3D swap looks fake | Don't show D; A/B/C use classical tracking, which looks real |
| Lip sync looks off | Choose hero clips where the line changes while the face is turned / product in focus; or localization only on clean front-facing clip |
| fal generation is slow / fails on stage | Pre-rendered results + recorded backup video |
| Tracker drifts / flickers | Temporal smoothing; shorter segments; manual corner keyframes every N frames |
| Cobalt/scraping breaks | Manual upload + cached demo accounts |
| Fatigue at H18+ | Feature freeze at H20, no exceptions. Plan is written so Claude can drive |
| Running out of time | Cut order: Negotiator → Variant factory → Use case D → Scanner → Use case C |

---

## 12. Working agreement (me + Claude Code)

At H0, Claude turns this section into the project's `CLAUDE.md`:
- **Plan source of truth:** this file. Claude checks off timeline items as they're done.
- **Build one stage at a time**, test it on the real demo clips before moving on. Never "build everything then test."
- **Every stage writes results to disk** (`projects/<id>/stage_N/…`) so it can be re-run in isolation.
- **Quality over speed:** after each visual stage, render a before/after and look at it together.
- **Keep it simple:** no auth, no database, no deployment, no premature abstractions.
- **Secrets** only in `.env`, never committed.
- **Commit after every working milestone** so there's always a version to roll back to.
- When stuck >30 min on one thing → switch to the fallback from §11.

---

## 13. Pre-event checklist (NO CODE, all allowed)

### Research (do in fal playground / by hand)
- [ ] Fill the **AI model research table** in §4: test each candidate with a real clip, note quality, speed, max duration, price.
- [ ] Test lip sync on one of my own clips with a new audio line. Is it good enough?
- [ ] Test one AI 3D product swap. Decide: is use case D in or out?
- [ ] Check if cobalt works for IG + TikTok right now (or pick a self-host / alternative).
- [ ] Decide: do I have an **After Effects** license on this Mac? (yes → optional polish fallback, no → OpenCV only, which is fine)

### Shoot demo footage (myself, my rights, phone camera, good light)
Tips for **trackable footage**: steady-ish shots, product/screen clearly visible, not covered by hands too much, a few seconds where it's large in frame, face front-facing when speaking about the product.
- [ ] **Clip A (20–25s):** me holding a phone, talking about an app feature, screen visible and showing it. Make it a **real-style promo**: hook, feature shown on screen, spoken claim, on-screen caption, CTA end card. This is the main clip for the Analyze → Ask → Recast demo.
- [ ] Hand-test the Promo Map before the event: give Clip A's frames + transcript to Claude and check it lists every promo moment correctly.
- [ ] **Clip B (10–20s):** me holding a can/bottle, talking about it ("this cola is so refreshing…").
- [ ] **Clip C (30–60s):** "music video" style clip with a beer bottle clearly visible for ~5s in the middle.
- [ ] **Clip G (1–3 min):** me at a desk, camera on a tripod, 3–4 products standing on the table the whole time; talk, gesture, and once reach in front of a product (to test occlusion). Also photograph the replacement products from the same angle and light.
- [ ] Hand-test G before the event: take one frame, swap the products with a fal image edit model, and check that it looks real.
- [ ] Record 2–3 takes of each. Also record **60s of clean voice** (for voice cloning quality).
- [ ] Create the **replacement assets:** new app screen recording (feature Y), new label design (Mango Cola), local beer label/product photo.

### Accounts & keys
- [ ] fal.ai API key + credits loaded
- [ ] Anthropic API key (Claude for the Director + Scanner)
- [ ] ElevenLabs (or chosen voice provider) API key
- [ ] Check: Python 3.12, Node, ffmpeg installed on the Mac; enough free disk (30GB+)

### Pitch prep
- [ ] Final name + one-liner
- [ ] Pick 2–3 creator accounts for the Scanner demo
- [ ] Market numbers for the pitch (creator economy / UGC ad spend / product placement market): look up recent figures

---

## 14. Open questions
- Final product name?
- Use case D (AI 3D swap): in or out after testing?
- After Effects available: yes/no?
- Hackathon judging criteria (if they publish them, re-rank priorities against them)
