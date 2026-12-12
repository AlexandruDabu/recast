# CONTRACT — shared shapes & interfaces (v1)

Source of truth between `web/`, `backend/`, `engine/`. TypeScript mirror: `web/src/lib/types.ts`.
Change only via the orchestrator. All JSON is camelCase. Times are **seconds (float)**. Boxes are **normalized 0–1** in frame coords.

## 1. Data shapes

```ts
type Lane = "speech" | "screen" | "product" | "logo" | "text" | "cta";
type Difficulty = "easy" | "ok" | "risky";
type Method = "static" | "planar" | "text" | "voice" | "lipsync" | "ai-video";
type Box = { label: string; x: number; y: number; w: number; h: number };

type Moment = {
  id: string; lane: Lane; start: number; end: number;
  title: string; detail: string;
  methods: Method[]; difficulty: Difficulty; confidence: number; // 0–1
  boxes?: Box[];          // where it is in frame (static items: one set; moving: first appearance)
  track?: TrackKey[];     // MOVING objects (handheld products etc.): per-frame box, sparse; gaps = not visible
  links?: string[];       // ids of moments that must stay consistent
};
type TrackKey = { t: number; x: number; y: number; w: number; h: number }; // normalized, top-left origin, t in seconds
type TranscriptLine = { start: number; end: number; text: string };
type Pitch = { format; sponsor; product; claim; cta; audience; language: string; note?: string };

type Project = {
  id: string; title: string; creator: string; source: string;
  video: string;          // URL the browser can load, e.g. "/files/selly-outro/source.mp4"
  poster: string;         // e.g. "/files/selly-outro/poster.jpg"
  duration: number; fps: number; width: number; height: number;
  status: "uploaded" | "analyzing" | "analyzed" | "rendering" | "error";
  pitch: Pitch; moments: Moment[]; transcript: TranscriptLine[];
  suggestions: string[];  // 3–4 one-click Director prompts
  clip?: { start: number; end: number; sourceDuration: number };  // the part of the uploaded/fetched source kept
  notice?: string;        // e.g. "kept 0.00-10.00s of 38.4s (clips are max 10s; ...)"
  clipOf?: { project: string; offset: number };  // demo cuts: parent project + offset (seconds)
};

type PlanItem = {
  id: string; momentId: string;
  change: string;         // human sentence: what changes
  original?: string;      // original spoken text (speech/cta)
  newLine?: string;       // new spoken text (speech/cta), same duration ±10%
  asset?: { kind: "attach" | "generate"; label: string; assetId?: string };  // assetId = the option the user picked
  methods: Method[]; difficulty: Difficulty; enabled: boolean;
  replace?: Replace;      // speech/cta: exactly which audio span the engine replaces (set by the backend, see §4.1)
  fit?: object;           // backend voice report (duration ratio, settings, takes, pick reason); display only
};
type Replace = {
  mode: "words" | "sentence" | "full";   // words: only the changed words; sentence: a rewritten line;
                                // full: ALL his speech in [start, end] is replaced by one new dry vocal track
  start: number; end: number;   // source seconds, gap to gap: end of his previous word -> start of his next word.
                                // Crossfades and any change to his audio stay inside [start, end].
  speechStart: number; speechEnd: number;  // his original words being replaced (inside [start, end])
  text: string;                 // exactly what the new audio says (words mode: only the new words, e.g. "AURUM")
  original: string;             // his words inside the span (e.g. "Rider")
  before: string; after: string;// his words right before / after the span (TTS request stitching context)
  takes: string[];              // audio assetIds, best first by the backend's pick; asset.assetId === takes[0]
  joins: { beforeHz: number | null; afterHz: number | null };  // his median f0 in the ~250 ms before start / after end
};
type ChatMessage = { id; role: "director" | "user"; text; at: string; log?: string[]; simulated?: boolean };

type Job = {
  id: string; kind: "analyze" | "render" | "asset";
  projectId: string; status: "queued" | "running" | "done" | "error";
  progress: number;       // 0–1
  stage: string;          // e.g. "transcribe", "vision", "plate", "lipsync", "assemble"
  log: string[];          // short human lines, newest last
  result?: any;           // e.g. { renderId } or { assetId }
  error?: string;
};
type Asset = { id: string; projectId: string; kind: "image" | "video" | "audio" | "logo";
  source: "upload" | "generated"; url: string; label: string; forMomentId?: string };
type Render = { id: string; projectId: string; version: number; status: Job["status"];
  output?: string /* URL */; plan: PlanItem[]; createdAt: string;
  qa?: { flicker?: number; seam?: number; avSync?: number; notes?: string[] } };
```

## 2. HTTP API (backend, FastAPI on :8000; web proxies `/api/*` and `/files/*`)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/health` | | `{ ok, maxSeconds: 10, services: { fal, anthropic, elevenlabs, cobalt } }` |
| GET | `/api/projects` | | `Project[]` |
| GET | `/api/projects/{id}` | | `Project` |
| POST | `/api/projects` | multipart `file` **or** JSON `{ url }` (cobalt / yt-dlp); optional `start` (s) | `{ project: Project, job: Job, maxSeconds, notice }` (analyze job started). **Clips are max 10 s**: the source is cut to [start, start+10] (first 10 s without `start`); `notice` says what was kept |
| POST | `/api/projects/{id}/voice/take` | `{ script, preset: "v3"\|"v2live"\|"minimax", voice?, name?, speechStart?, speechEnd?, seeds? }` | `Job` → result `{ assetId, audio, script, qa, planItem, takes[], his }`: ONE take of a whole window script per seed, best by closeness to his delivery (§4.1 "full") |
| POST | `/api/projects/{id}/voice/script` | `{ start, end, brief, rules?, name?, speechStart?, speechEnd?, script?, takes? }` | `Job` → result `{ assetId, audio, script, qa, planItem }` (window re-voice, §4.1 "full") |
| POST | `/api/projects/{id}/analyze` | | `Job` (re-run analysis) |
| GET | `/api/jobs/{jobId}` | | `Job` (poll every ~1s) |
| POST | `/api/projects/{id}/director` | `{ message: string, assetIds?: string[], history?: ChatMessage[] }` | `{ reply: ChatMessage, plan: PlanItem[] }` |
| POST | `/api/projects/{id}/assets` | multipart `file`, `label?`, `forMomentId?` | `Asset` |
| POST | `/api/projects/{id}/assets/generate` | `{ planItemId, prompt?, plan? }` | `Job` → result `{ assetIds: string[] }` (3–4 options for images; 1 for audio). `{ assetId }` still accepted |
| GET | `/api/projects/{id}/assets` | | `Asset[]` |
| POST | `/api/projects/{id}/preview` | `{ plan: PlanItem[] }` | `Job` → result `{ frames: [{ momentId, before, after }] }` (URLs) |
| POST | `/api/projects/{id}/render` | `{ plan: PlanItem[] }` | `Job` → result `{ renderId }` |
| GET | `/api/projects/{id}/renders` | | `Render[]`, **oldest first** (web takes `.at(-1)` as latest) |
| GET | `/files/{path}` | | static files from `projects/` |

Errors: `{ error: string }` with proper status code. CORS open for `http://localhost:3000`.

## 3. Disk layout (`projects/<id>/`)
```
project.json            # Project (the API returns this)
source.mp4              # original (H.264 normalized if needed)
poster.jpg
audio.mp3 | audio.wav   # extracted audio
transcript.json         # raw Scribe output (word-level)
frames/                 # sampled analysis frames (jpg)
analysis/               # ocr.json, vision.json, shots.json, promo_map.json
chat.json               # ChatMessage[]
plan.json               # latest PlanItem[]
assets/<assetId>.*      # + assets.json (Asset[])
renders/<renderId>/     # segments/, previews/, output.mp4, render.json (Render)
jobs/<jobId>.json       # Job
```

## 4. Engine interface (Python, `engine/` package, called by backend)

Backend calls engine **in-process from a background job**, passing paths, a progress callback and a logger. Engine never talks HTTP.

```python
# engine/api.py
def render(project_dir: Path, plan: list[dict], assets: dict[str, Path], out_dir: Path,
           progress: Callable[[float, str, str], None]) -> dict:
    """Apply enabled PlanItems to source.mp4, write out_dir/output.mp4. Returns Render-like dict incl. qa."""

def preview(project_dir: Path, plan: list[dict], assets: dict[str, Path], out_dir: Path,
            progress: Callable[[float, str, str], None]) -> list[dict]:
    """Key-frame before/after per moment (fast, no full render). Returns [{momentId, before, after}] paths."""

# building blocks (also runnable as CLIs for testing, e.g. `python -m engine.static_plate ...`)
def static_plate_swap(video: Path, hero_still: Path, region_mask: Path, out: Path, **opts) -> Path
def make_hero_still(video: Path, t: float, region_mask: Path, prompt: str, refs: list[Path], out: Path) -> Path  # fal image edit
def replace_speech(video: Path, start: float, end: float, new_audio: Path, out: Path, lipsync: bool = True) -> Path
```
`progress(fraction, stage, log_line)`.

Asset generation of **audio** (voice clone/TTS) lives in backend; engine receives the finished audio file.

### 4.1 Speech replace (`PlanItem.replace`, backend → engine)
For every enabled speech/cta item with a newLine the backend sets `replace` + `asset.assetId` before calling the engine.
- **words** mode (default when original and newLine differ in one short span): `start`/`end` is the inter-word gap
  span around the changed words (selly-outro: `la` ends 30.16 → `pentru` starts 30.88; `speechStart/End` 30.22/30.50
  = "Rider"). The takes say only `text` ("AURUM"), generated with ElevenLabs stitching (`before`/`after`).
- **sentence** mode (line really rewritten): `start`/`end` run from a real pause (≥150 ms) before to a real pause
  after; the backend extends across adjacent short sentences (re-voicing them verbatim, included in `text`) rather
  than squeezing.
- Take files: WAV mono 44.1 kHz, trimmed with ElevenLabs character timestamps to ~30 ms before the first phoneme and
  ~60 ms after the last. Asset extras: `durationSec`, `voiceSec` (voiced length), `f0Start`/`f0End`/`f0Hz`.
- Engine: place the new audio's onset at `speechStart` (sentence mode: never earlier than `start + 0.10`; words mode: at the original word's audible onset, crossfaded with his previous word, since adding a pause there would sound cut), keep it ending before
  `end - 0.05`, replace only his audio inside [start, end] (crossfades inside the gaps), lip sync only that window
  (+ pad). It may re-pick among `takes` by pitch continuity at the joins; report the take used in `qa.notes`.
  Without `replace`, the old behaviour (moment start/end) applies.
- **full** mode (window re-voice, `POST /api/projects/{id}/voice/script`): the asset (`takes[0]` = `asset.assetId`) is
  ONE dry vocal WAV (mono 44.1 kHz) whose t=0 is `start` and whose length is `end - start`; it replaces all of his
  speech in [start, end]. Each new sentence starts at the onset of one of his original sentences (his pauses stay).
  `replace.alignment` is the URL of `<assetId>.alignment.json`: `{window{start,end,duration}, sampleRate, voice,
  sentences[{slot, text, gloss, original, origStart, origEnd, start, end, windowStart, windowEnd, levelDb, rate,
  hisRate, f0Hz, hisF0Hz, speed}], qa}` (start/end in source seconds, windowStart/End relative to the WAV).
  Engine: remove his vocals in the window (keep room tone / music), place the WAV at `start` with his room/echo,
  lip sync the faces in the window. The project also keeps `<name>_script.json` / `.txt` (script + plan item).
  Optional `replace.lipsyncModel`: `"sync-3"` (DEFAULT for renders, $8/min, best) | `"sync-2"` ($3/min, e.g. for
  previews: env `RECAST_PREVIEW_LIPSYNC_MODEL=sync-2`) | `"latentsync"` ($0.005/s, tests), or env
  `RECAST_LIPSYNC_MODEL`. Pitch lift is OFF by default (formant shift sounded robotic). A window covering the whole clip gets 150/200 ms room-tone fades at the ends;
  otherwise it is spliced back with 50 ms crossfades just inside `start`/`end`.

### 4.2 ai-video (moving object repaint, engine `engine/ai_video.py`)
Plan items whose `methods` include `"ai-video"` (a handheld product etc.) run after the static swaps and before speech.
```ts
type PlanItem = { ...;                 // §1 fields, plus:
  confirmCost?: boolean;               // REQUIRED true before the engine spends fal money on this item
  aiVideo?: {
    start?: number; end?: number;      // seconds to repaint (default: the moment), trimmed to where the object is
    prompt?: string;                   // full Kling prompt override (default: built from change + moment)
    trackPrompt?: string;              // SAM 3 noun phrase (default: from the moment title, e.g. "chips bag")
    refAssetIds?: string[];            // extra reference images (e.g. the back of the pack)
    whiteThr?: number;                 // residue check tuning (default 0.25)
    loosePieces?: boolean;             // recolour loose old-product pieces outside the pack (default true)
  };
};
```
- `asset.assetId` must be an IMAGE of the new product (upload or generated packshot). Linked ai-video moments
  (`blue-chips-bag` + `blue-chips-logo`) are ONE repaint; the item with the asset leads.
- Pipeline: SAM 3 mask track (the backend's `analysis/sam3_<prompt>*.json`, else fal SAM 3 on the window) →
  nano-banana-pro in-shot references: front = biggest view repainted into the asset, back = most different view
  ($0.15 each) → Kling O3 Pro v2v edit, chunks ≤ 10 s with 12-frame overlaps ($0.14/s of video sent) → frame
  alignment, registration, colour, grain, residue fill, composite inside the dilated mask over the current video
  → loose-piece recolour (a piece of the old product held outside the pack, e.g. a purple chip in the other hand).
- **No source frames inside the item:** frames where SAM lost the object get a mask warped from the neighbours
  (optical flow); frames where the model left the object unchanged are filled from neighbours. **QA gate:** if any
  frame in the item's range still matches the source inside the object region, the item is dropped
  (`skipped[].reason` = `ai-video failed: QA gate: N frame(s) still show the old object ...`) instead of shipping an
  old-object flash.
- **Cost guard:** estimate = $0.14 × seconds the object is on screen (+ $0.30 references, + $0.005/16 frames SAM 3
  if no track exists). Without `confirmCost: true` the item is skipped with
  `needs cost confirmation (~$X)` in `skipped[].reason` (+ `skipped[].estimateUsd`) and in the log; nothing is
  billed. A fully cached item (same source window, references and prompt) renders without confirmation ($0).
- **Caches** (`projects/<id>/engine_cache/aivideo/`, or the parent's for a `clipOf` project, in parent frame
  numbers): references by (frame, asset bytes, prompt); Kling chunks by (source, frames, reference bytes, prompt)
  with a cover lookup (chunks rendered for any overlapping window are reused); an interrupted Kling request is
  resumed, not re-bought.
- `qa.notes` line: on-screen seconds, estimate, Kling cache hit (full/partial/none), chunks cached/rendered, $
  spent this render, seams, registration ECC, frames filled from neighbours. Job log: `ai-video: kling: rendering
  3m10s (~40%)` heartbeats every 20 s. Time: ~10-12 min per 10 s of new Kling video, ~2 min when cached.

## 5. Growth: Creator Scanner + Negotiator (backend `backend/app/growth/`, router included by main.py)

The loop: **Scanner** finds a fitting creator → **Negotiator** closes a deal that includes Recast reuse rights → **Recast** re-sponsors that creator's existing videos.

```ts
type ScanVideo = {
  id: string; url: string; title: string;
  poster?: string;            // /files/... thumbnail
  duration: number;           // seconds
  postedAt?: string | null;   // ISO date if known
  views?: number | null;      // only if the platform reported it, never guessed
  sponsor?: string | null;    // brand promoted in this video, if any
  summary: string;            // one line: what happens in it
  fit: number;                // 0-100 for the brief
};
type ScanReport = {
  id: string; createdAt: string;
  handle: string;             // "@selly" or channel name
  platform: "youtube" | "tiktok" | "instagram" | "mixed";
  name?: string | null; followers?: number | null;   // only if fetched
  brief: string;              // the brand brief as typed
  score: number;              // 0-100 fit
  verdict: string;            // one sentence
  language: string;           // "ro"
  audience: { label: string; value: number }[];      // ESTIMATED shares 0..1 (UI labels it est.)
  style: string[];            // tone/format tags
  flags: { ok: boolean; text: string; videoId?: string; t?: number }[];   // brand safety, with evidence
  reasons: { text: string; videoId?: string; t?: number }[];
  pastSponsors: string[];
  videos: ScanVideo[];
  recast: { videoId: string; why: string }[];        // sponsored videos worth re-sponsoring
  // Pricing: computed in code (backend/app/growth/pricing.py), never by the model. `basis` quotes every benchmark
  // used, labelled ASSUMPTIONS, next to the real inputs. Both are per one integration / sponsored video.
  rate?: Money | null;        // LIKELY ASK ("likely ask"): follower-tier rate card x followers, averaged 50/50 with
                              // typical views x creator-ask CPM, +25% top creator (1M+ followers or views), +15%
                              // proven brand deals (>= 2 sponsored posts seen). Market from brief/language (RO = EUR).
  value?: Money | null;       // WORTH TO THE BRAND ("worth to you"): typical views x assumed brand CPM
  rateInputs?: {
    followers: number | null; // null only if the platform didn't return it (rate.basis then says why)
    medianViews: number | null;   // median of the settled posts
    typicalViews: number | null;  // the views number both prices use (see viewsBasis)
    settledPosts: number;         // posts the typical views come from (= viewsBasis.n)
    tier: "nano" | "micro" | "mid" | "macro" | "mega" | null;  // <10k, 10-50k, 50-250k, 250k-1M, 1M+ followers
    viewsBasis: ViewsBasis;
    platform: string; market: "RO" | "EU" | "US"; sponsoredPosts: number; viewsFrom: string;  // extras
  } | null;
  typicalViews?: number | null;   // = rateInputs.typicalViews; medianViews = rateInputs.medianViews
};
type Money = { low: number; high: number; currency: string; basis: string };
// ONE rule for every views number that feeds fit, pricing or value (scan rate/value, Discover avgViews + engagement,
// the negotiator's expected views): backend/app/growth/stats.py typical_views().
//  1. drop pinned posts (platform flag: Apify TikTok `isPinned`, IG `latestPosts[].isPinned`; no flag (yt-dlp) ->
//     the first 1-3 posts listed before a newer post are pins)  2. drop posts younger than 7 days (not settled)
//  3. n >= 10: 10% trimmed mean (top and bottom 10% dropped); n < 10: median.
// Pricing uses the profile listing (last ~30 posts, no downloads), not just the deep-scanned videos.
type ViewsBasis = {
  n: number;                  // posts used (after exclusions, before trimming)
  excludedPinned: number; excludedFresh: number;
  trimmed: number;            // posts dropped by the trim (top + bottom)
  method: "trimmed_mean" | "median";
  median: number;             // median of the n posts (always reported, for comparison)
  unsettled?: true;           // no post was 7+ days old, so the fresh ones were used
};

type Terms = {
  fee: number; currency: string;
  deliverables: string[];     // "1 YouTube integration (60-90s)", ...
  usageMonths: number;        // paid usage / whitelisting window
  recastReuse: boolean;       // brand may re-sponsor this content with Recast
  royaltyPct: number;         // creator's share per recast reuse
  exclusivityDays: number;
};
type DealLimits = {
  currency: string; targetFee: number; maxFee: number;   // maxFee is a HARD cap enforced in code
  deliverables: string[]; usageMonths: number;
  recastReuse: boolean; maxRoyaltyPct: number;
};
type DealMessage = {
  id: string; from: "agent" | "creator";
  subject?: string; text: string;
  terms?: Terms;              // offer carried by this message
  note?: string;              // agent's private reasoning, shown in UI as "why"
  simulated?: boolean;        // creator reply written by the simulator, not a human
  at: string;
};
type Deal = {
  id: string; createdAt: string;
  scanId?: string | null; creator: string; brand: string; brief: string;
  limits: DealLimits;
  status: "open" | "agreed" | "walked";
  terms: Terms;               // latest offer on the table
  messages: DealMessage[];
  license?: { creator: string; brand: string; terms: Terms; approvals: string[]; signedAt: string } | null;  // set when agreed
};
```

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/scan` | `{urls: string[], brief: string, maxVideos?: number}` (profile/channel or video URLs) | `{scanId, job: Job}` · job stages: resolve, fetch, transcribe, watch, score · result `{scanId}` |
| GET | `/api/scan` | | `ScanReport[]` (newest first) |
| GET | `/api/scan/{scanId}` | | `ScanReport` |
| POST | `/api/scan/{scanId}/recast` | `{videoId}` | `{project, job}`: creates a Recast project from that video and starts analyze |
| POST | `/api/deals` | `{scanId?, creator, brand, brief, limits: DealLimits}` | `Deal` with the agent's first outreach email |
| GET | `/api/deals` / `/api/deals/{id}` | | `Deal[]` / `Deal` |
| POST | `/api/deals/{id}/reply` | `{text}` (the creator's reply, typed/pasted by the user) | `Deal` with the agent's answer appended |
| POST | `/api/deals/{id}/simulate` | `{persona?: string}` | `Deal` + one simulated creator reply + the agent's answer |

Rules: **no email is ever sent** (drafts only). Agent never offers above `maxFee` / `maxRoyaltyPct` (clamped in code). Disk: `projects/_scans/<scanId>/` (report.json, videos/, frames/), `projects/_deals/<dealId>.json`.

## 6. Discover: find creators that fit (backend `backend/app/discover/`, router included by main.py)

Search → enrich with REAL metrics → hard filters → AI fit ranking. Results stream in while the job runs. Every number is fetched from the platform; AI only judges fit (audience demographics are labeled estimates).

```ts
type Platform = "youtube" | "tiktok" | "instagram";
type Range = [number | null, number | null];          // [min, max], null = open
type DiscoverQuery = {
  product: string;            // what you sell + brand brief
  audience: string;           // free text: "women 18-34 into baking, students"
  ageRange?: [number, number];
  country: string;            // ISO-2, e.g. "RO"
  languages: string[];        // ISO-639-1, e.g. ["ro"]
  platforms: Platform[];
  followers?: Range;
  avgViews?: Range;
  avgLikes?: Range;
  minEngagement?: number;     // % = avgLikes / avgViews * 100
  activeDays?: number;        // must have posted within N days
  formats?: ("long" | "short")[];
  exclude?: string[];         // topics/brands to avoid: "alcohol", "gambling", competitor names
  seeds?: string[];           // lookalike creators (URLs or handles)
  sponsorFriendly?: boolean;  // prefer creators with past sponsor reads (= Recast candidates)
  limit?: number;             // results wanted, default 20
};
type CreatorHit = {
  id: string;                 // platform:handle
  platform: Platform; handle: string; name: string; url: string; avatar?: string | null;
  country?: string | null; language?: string | null;
  followers: number | null; avgViews: number | null; avgLikes: number | null; avgComments?: number | null;
                              // avg* = TYPICAL values (ViewsBasis rule, §5): pins + <7-day posts excluded, trimmed
  engagement: number | null;  // % = likes / views over the posts kept for avgViews (IG: avgLikes / followers)
  postsPer30d: number | null; lastPostAt: string | null;
  sampled: number;            // posts the typical values are computed from
  viewsBasis?: ViewsBasis | null;  // how avgViews was computed (null when the platform hides views, e.g. IG)
  metricsSource: "youtube-api" | "yt-dlp" | "apify" | "none";
  verified: boolean;          // metrics fetched from the platform (false = found via web, stats unavailable)
  fit: number;                // 0-100
  why: string;                // one line
  reasons: string[]; risks: string[]; tags: string[];
  audienceEst?: string | null;   // AI estimate, labeled est.
  pastSponsors: string[]; recastable: boolean;
  recent: { title: string; url: string; thumb?: string | null; views?: number | null; likes?: number | null; postedAt?: string | null }[];
};
type DiscoverResult = {
  id: string; createdAt: string; query: DiscoverQuery;
  status: "running" | "done" | "error";
  searchQueries: string[];    // what the planner searched for
  funnel: { searched: number; candidates: number; enriched: number; matched: number };
  creators: CreatorHit[];     // ranked by fit, grows while running
  rejected: { handle: string; platform: Platform; reason: string }[];  // why filtered out (transparency)
};
```

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/discover` | `DiscoverQuery` | `{discoverId, job}` · stages: plan, search, enrich, filter, rank |
| GET | `/api/discover` | | `DiscoverResult[]` (newest first, creators trimmed to top 5) |
| GET | `/api/discover/{id}` | | `DiscoverResult` (poll while running: creators stream in) |

Hand-off: "deep scan" = `POST /api/scan {urls:[hit.url], brief: query.product}`; "negotiate" = `/negotiator?scan=<scanId>`.
Disk: `projects/_discover/<id>.json` (+ cache of channel/profile metrics in `projects/_discover/_cache/`).

### Line fit (backend round 2)
`PlanItem.fit?` and audio `Asset.fit?`: `{ ratio, durationSec, slotSec, rewrites, ok }`. ratio = spoken / slot. TTS speeds up to 1.2x; if still > slot x1.10 the Director rewrites the line shorter (max 2), shortest kept. `newLine` in the render plan is the line actually spoken. Also echoed in `qa.notes`.

### Discover: creator brief (round 2)
`DiscoverQuery` gains two optional fields next to `product`:
- `creatorBrief?: string`: free text describing the creators wanted (content style, tone, formats, paid-promo experience, what to avoid).
- `creatorStyles?: string[]`: quick tags from the UI: "UGC-style", "already does paid promos", "funny / sketches", "stand-up comedians", "talking head", "reviews & taste tests", "tutorials / how-to", "aesthetic / ASMR", "family-friendly", "faith-based".
The backend uses them to plan searches (hashtags and phrases for the style) and to score style fit. `CreatorHit.reasons` should cite the style match. Paid-promo experience comes from evidence: #ad, #sponsored, "colaborare", "publicitate", "partener", tagged brands.

## 7. Negotiator campaigns (backend `backend/app/growth/`, extends §5 deals)

A **campaign** spends one influencer budget across N creators as efficiently as possible. Every deal belongs to a campaign.
Settings can change at any time; open deals pick up the new limits on their next turn.

```ts
type CampaignApproach =
  | "discovery"   // 1st message: product + why them, NO price. Ask for audience data (age, gender, countries/cities, avg views).
                  // When data arrives, the AI values the creator and makes a personalised offer inside the campaign range.
  | "direct";     // 1st message already carries fee + deliverables. No demographics request.

type Campaign = {
  id: string; name: string; brand: string;
  product: string;                 // what it is / does (pitch material)
  audience: string;                // who we want to reach (used to judge demographics)
  approach: CampaignApproach;
  currency: "EUR" | "USD" | "RON";
  budget: number;                  // total influencer budget, e.g. 10000
  creatorsTarget: number;          // how many creators
  videosPerCreator: number;
  feeRange: [number, number];      // per-creator fee floor/ceiling for ALL creators (whole package)
  usage: string;                   // rights, e.g. "organic + 30 days paid usage"
  maxRoyaltyPct?: number;          // 0 = flat fees only
  allowRecast?: boolean;           // ask for Recast reuse rights
  senderName: string;              // the partnerships lead signing the emails, e.g. "Ana"
  language?: string;               // default: the creator's language
  status: "draft" | "running" | "paused" | "done";
  createdAt: string; updatedAt: string;
  dealIds: string[];
  spend: { agreed: number; inNegotiation: number; remaining: number; agreedCreators: number; agreedVideos: number;
           costPerVideo: number | null; projectedViews: number | null; cpm: number | null };
  log: { at: string; change: string }[];   // settings changes ("budget 10000 → 12000")
};

// Deal additions (on top of §5 Deal)
type DealStage = "outreach" | "awaiting_data" | "valuing" | "offer" | "negotiating" | "agreed" | "declined" | "stalled";
type Demographics = {
  source: "creator" | "estimate";          // creator = pasted from their insights; estimate = AI guess from public data
  ageRanges?: { range: string; pct: number }[];      // e.g. {range:"18-24", pct:41}
  gender?: { female: number; male: number; other?: number };
  topCountries?: { code: string; pct: number }[];
  topCities?: { name: string; pct: number }[];
  avgViews?: number | null; avgReach?: number | null;
  notes?: string;
};
type Valuation = {                          // the AI's internal price decision (never shown to the creator)
  audienceMatch: number;                  // 0-100 vs campaign.audience
  expectedViews: number | null;           // per video, after audience match
  fairFee: number;                        // what the package is worth to us
  openingOffer: number;                   // first number we put on the table
  walkAway: number;                       // our hard ceiling for THIS creator (≤ campaign feeRange[1], ≤ budget room)
  rationale: string[];                    // short bullets, shown to the brand user
};
type InternalNote = { at: string; kind: "valuation" | "approval" | "budget" | "strategy"; text: string };
  // the "behind the scenes" log, shown ONLY to the brand user, e.g.
  // "Asked for +€300 headroom for @x (audience 78% RO women 18-34) → approved up to €2,850"
Deal += { campaignId?: string; stage: DealStage; demographics?: Demographics | null; valuation?: Valuation | null;
          internal: InternalNote[]; videos?: number };
```

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/campaigns` | Campaign fields (no id/spend/log) | `Campaign` |
| GET | `/api/campaigns` · `/api/campaigns/{id}` | | `Campaign[]` · `{campaign: Campaign, deals: Deal[]}` |
| PATCH | `/api/campaigns/{id}` | any settings subset | `Campaign` (log entry added; open deals re-capped) |
| POST | `/api/campaigns/{id}/deals` | `{creator, handle?, platform?, discoverId?, scanId?, followers?, avgViews?, note?}` | `Deal` with the first outreach per approach |
| POST | `/api/deals/{id}/demographics` | `Demographics` (pasted by the user from the creator's reply/screenshot) | `Deal` with valuation + personalised offer message |
| POST | `/api/deals/{id}/reply` · `/simulate` | as §5 | `Deal` (simulate in discovery mode makes the creator share realistic demographics) |

Disk: `projects/_campaigns/<id>.json`; deals stay in `projects/_deals/`.

**Voice rules for every outgoing message**: written by a human partnerships lead (campaign.senderName), short, warm, specific to
the creator's content, in the creator's language. Price moves are framed as internal check-ins ("I went back to the team…",
"I pushed for a bit more room on this one and got…", "honestly that's the ceiling on our side for this round") and never
name a CMO, a manager title, an AI or a budget formula. No corporate filler, no "I hope this email finds you well".

### §7 as implemented (backend round 1, `backend/app/growth/{campaigns,budget,negotiator}.py`)
No endpoint deviations. Additive fields and exact semantics:
- **Stages.** `outreach` is transient. Discovery: outreach → `awaiting_data` → (`valuing`) → `offer` → `negotiating` → `agreed` | `declined`.
  Direct: (`valuing`) → `offer` (the outreach carries the fee) → … `stalled` = the budget can't cover this creator even at
  `feeRange[0]` (no message is sent; a PATCH that frees room + the next `/simulate` or `/reply` resumes), or 10 agent
  messages without agreement. `status` stays §5: open | agreed | walked (`declined` ⇒ `walked`).
- **Campaign.** `status` draft → running automatically on the first deal; `paused` / `done` ⇒ deal actions return 409.
  Extra: `typicalViews?` (override for the target-CPM maths; default = median public avgViews of the campaign's creators),
  `cost {usd}` (Claude spend). `spend` extras: `openDeals`, `exposure` (sum of open walk-aways), `typicalViews`, `targetCpm`.
  `inNegotiation` = offers currently on the table; `remaining` = budget − agreed − inNegotiation;
  `projectedViews` = Σ avg views × videos of agreed deals; `cpm` = agreed ÷ projectedViews × 1000.
- **POST /api/campaigns/{id}/deals** also takes `videos?`, `country?`, `language?`. With `discoverId` + `handle` the
  profile (followers, avgViews, recent titles, bio, past sponsors…) is copied from the Discover hit into `Deal.profile`.
- **Deal extras:** `profile`, `language` ("Romanian"…), `videos`, `cost {usd}`. `terms.fee` = 0 until a number is on the
  table (check `stage`). `limits` stays filled for §5 UIs: targetFee = opening, maxFee = this creator's walk-away.
  Old §5 deals get `stage` derived from status and `internal: []` in responses.
- **Valuation extras:** `source` (creator | estimate), `confidence`, `rawViews`, `rawViewsBasis`, `targetCpm`,
  `typicalViews`, `fairRaw`, `walkLimit` ("value" | "budget room" | "the campaign fee ceiling" | "the offer already on the
  table"), `hook` (the audience line quoted in the offer), `at`.
- **Message extras:** agent `move` (outreach | nudge_data | offer | raise | final | hold | ask_number | answer | meet |
  confirm | close), `guard` (what the code-level checks made the writer redo); creator `read` (parsed: sharedData,
  demographics, refusesData, priceIntent, askFee, questions…), `kind: "data"` for insights posted via /demographics;
  simulated: `intent`, `persona`. `terms.usage` = the campaign usage text.
- **/simulate `persona`:** one of `busy | high_anchor | reluctant_data | fast_yes | tough` pins the simulated creator's
  behaviour (default: picked from the deal id); any other text is added as a style hint.
- `GET /api/deals?campaignId=<id>` filters.

## 8. Create: generated short videos for an artist's song (backend `backend/app/create/`, router included by main.py)

Step 05 of the story. Everything we learned (audience, formats that work for the creators we scanned, brand or artist brief) becomes
new 9:16 videos of 10–20 s, made from scratch. Artists first (song = the product); brands reuse the same flow later with `kind: "brand"`.
AI people in these videos are **fictional personas**, never a real person's likeness. Real creators stay in Recast (their own footage).

```ts
type Song = {
  id: string; title: string; artist: string; createdAt: string;
  audio: string;              // /files/_create/<id>/song.mp3
  duration: number;
  status: "analyzing" | "ready" | "failed"; jobId?: string;
  bpm?: number; beats?: number[];            // seconds
  hook?: { start: number; end: number; why: string };   // best 10–20 s (usually the chorus)
  lyrics?: { start: number; end: number; text: string }[];
  mood?: string[]; genre?: string; language?: string;
  brief?: string;                            // who it's for, vibe, references (free text from the user)
  audience?: { scanIds?: string[]; discoverId?: string; summary?: string };
  concepts?: Concept[]; renders?: Render[];
  summary?: string; source?: string; error?: string;   // backend extras: one-line song summary, upload/URL, failure
};

type Format = "pov-lyric" | "reaction" | "singing-ugc" | "mv-teaser" | "recast"
  | "skit" | "chaos-hook" | "caught-dancing"    // fun formats: the song is the payoff
  | "cut-drop" | "reveal" | "moment" | "talk-drop";   // round 10 US UGC: the drop lands on a cut, a light reveal,
                                                    // a moment picked from the picture, or a volume-knob turn
type Concept = {
  id: string; format: Format; title: string;
  hookLine: string;                          // on-screen text in the first second
  captions: { start: number; end: number; text: string }[];   // times relative to the clip start
  clip: { start: number; end: number };      // part of the song used
  persona?: { look: string; setting: string; voice?: string };  // fictional
  shots: { start: number; end: number; prompt: string; model?: string }[];
  why: string;                               // why this format fits this audience
  estCost: number;                           // USD
  spokenLine?: string;                       // reaction: the persona's line (first 4 s); then the song drops
  drop?: number;                             // fun formats: song time (s, on a beat) where the song/chorus hits
  afterLine?: string;                        // cut-drop / reveal: one small line after the drop (US English)
  hookAll?: boolean;                         // keep the hook sticker on for the whole video
  v?: 2;                                     // chaos-hook v2 (round 10): ONE shot, shots[0] also has `still` (first-frame
                                             // prompt) and `moment` (what the freeze should show); edited in Remotion §8.1
};
type Render = {
  id: string; conceptId: string; status: "queued" | "running" | "done" | "failed"; jobId: string;
  video?: string; poster?: string; cost?: number; models?: string[]; error?: string;
  contact?: string; length?: number; seconds?: number; createdAt?: string; finishedAt?: string;  // contact sheet (1 fps), video s, wall s
  sync?: { freezeFrame: number; freezeSec: number; drop: number; impactSec: number }   // chaos-hook v1: freeze = drop
    | { momentFrame: number; momentSec: number; shotFps: number; outFrame: number;  // v2: the shot's frame that the
        songDrop: number; songStart: number; freezeSec: number };                    // song's drop lands on (output frame @30)
};
```

| Method | Path | Body / result |
|---|---|---|
| GET | `/api/create/songs` | `Song[]` (newest first) |
| POST | `/api/create/songs` | multipart `file` (mp3/wav/m4a) or JSON `{url}`, plus `title`, `artist`, `brief?` → `{song, job}`; analysis job: transcription, beats, hook |
| GET | `/api/create/songs/{id}` | `Song` |
| POST | `/api/create/songs/{id}/concepts` | `{n?: 5, formats?: Format[], brief?, scanIds?, discoverId?}` → `{concepts}` (Claude; no fal spend) |
| POST | `/api/create/songs/{id}/render` | `{conceptId}` → `{render, job}`; job log lines like the other jobs, cost in the log |
| GET | `/api/jobs/{jobId}` | as §2 |

Spend: every fal call checks the price first and logs it; a render refuses above `RECAST_CREATE_MAX_USD` (default 4.00) per video.
Backend notes: prices from the fal pricing API (cached 1 h); every charge in `projects/_create/spend.json`; all Create renders
together stop at `RECAST_CREATE_TOTAL_USD` (default 10.00). Timing: captions are relative to the VIDEO start; for `reaction`
the video is 4 s of the persona talking + the clip (≤ 8 s, one Veo clip), so the song starts at 4.0 s. Renderable now:
`pov-lyric`, `reaction`, `singing-ugc`, `skit`, `chaos-hook`, `caught-dancing`.
Fun formats (structure fixed by the backend): `skit` = 6 s setup with its own SFX + joke captions, then the song drops at
`drop` with the payoff shot (≤ 8 s); `chaos-hook` = a chaotic shot with its own SFX, freeze-frame one frame before the
impact (found from the crash transient), the song's strongest downbeat starts exactly on the freeze, then the calm
aftermath (≤ 8 s); its captions are relative to the drop (shifted to the freeze at render); `caught-dancing` = 4 s calm
with the song quiet "on the radio", the chorus hits at 4.0 s, 8 s dance + caught (one take from the calm shot's last
frame), 12 s total. Lyric captions always come from the timed lyrics (not the model); the model writes only the jokes.
chaos-hook v2 (`v: 2`, round 10): one Kling v4 image-to-video shot (8 s, 720p, $0.157/s) from a nano-banana-pro first
frame; the moment (a leap, a skid) is picked from the PICTURE (Claude vision, coarse then frame-exact); the song starts at
`songDrop - momentSec` so its drop word lands on that frame; the frame is a 2-beat freeze still (`punch-in`); the shot
carries on after it. Edited by Remotion (hook sticker until the drop, karaoke lyrics from Scribe word timings, drop
flash/shake/punch, end card); the ffmpeg/libass edit is only the fallback.
`cut-drop` (round 10): two real-time shots, hard cut ON the drop. Shot B's still is a nano-banana-pro/edit of shot A's
still (same people, faces, outfits); Veo 3.1 standard i2v, 1080p, no audio ($0.20/s), 6 s each, trimmed by
`shots[i].use` / `shots[i].trim` (s). The song starts at `songDrop - cutSec`; Remotion: hook sticker until the cut,
flash + punch (no shake) on the cut frame, optional `afterLine`, end card. No karaoke. `sync = {cutSec, outFrame,
songDrop, songStart}`. `reveal`: one Veo 3.1 first->last-frame shot (dim -> light); the drop lands on the frame where
the light opens (steepest brightness rise); same edit.
Round 10c (all US formats): the drop is a hard cut / hit with a small punch (1.04), NO flash, no shake.
`moment`: one Veo 3.1 standard i2v shot (8 s, no audio) from a nano-banana-pro still; Claude vision picks the frame
where `shots[0].moment` starts (coarse then frame-exact, from `shots[0].lo` s) and the song's drop lands on it; hook
for the whole video. `talk-drop`: shot A = Veo 3.1 standard i2v WITH audio (the person's own line, lip-synced;
$0.40/s), shot B = still edited from A, no audio. Scribe word timings give spoken karaoke captions (`lyric` style,
English); the cut = the frame where the hand turns the volume knob (picked from the picture after the speech ends);
the voice ends there and the song, ducked to x0.14 under the speech, swells to full on the cut. `sync` for these:
`{momentFrame, momentSec, shotFps, outFrame, songDrop, songStart}` / `{cutSec, outFrame, knobFrame, speechEnd,
songDrop, songStart}`. `hookAll?: boolean` keeps the hook sticker on for the whole video.

### 8.1 Edit layer: Remotion (`web/remotion/`, owner: frontend)

The final edit of a Create video (captions, drop effects, end card) is rendered by Remotion, not by ffmpeg/libass. The backend makes the shots and the audio mix, writes a props JSON, and calls the CLI:

```
cd web && npx remotion render remotion/index.tsx UgcEdit <out.mp4> --props=<props.json> --public-dir=<render dir> --concurrency=2 --log=error
```

- Output: 1080×1920, 30 fps, h264 + aac. About 80 s for a 14 s video on this Mac. Fonts (Montserrat, latin-ext for ș ț ă) load from Google Fonts at render time, so network is needed.
- Every `src` is relative to `--public-dir` (the render folder), or an absolute http(s) URL.
- Props (`web/remotion/types.ts` is the source of truth):

```ts
{
  duration: number,                     // seconds
  width?: 1080, height?: 1920, fps?: 30,
  audio?: { src, volume? },             // the final mix, starts at 0 (shots are muted unless shot.volume)
  shots: [{ src, at, dur, kind?: "video"|"image", trimStart?, rate?, move?: "none"|"push"|"punch-in"|"handheld", volume? }],
  captions: [{ text, start, end, style: "hook"|"lyric"|"joke", words?: [{ text, start, end }] }],
  drop?: { t, flash?: true, shake?: true, punch?: 1.1 },   // the beat the edit hits
  grain?: false,
  endCard?: { title, artist, start }
}
```

- Caption styles:
  - `hook` is a white TikTok text sticker near the top.
  - `joke` is a big tilted sticker mid-frame.
  - `lyric` is word-by-word karaoke: uppercase, white with a black stroke, the current word in yellow. Pass `words` when you have word timings; otherwise words are spread by length.
- `look: "phone"` (optional): muted colour, sensor grain, slight handheld drift, a little softness, so AI footage reads as a phone clip.
- Drop: a white flash, a camera shake and a zoom punch, all on the frame `round(t × fps)`. Put the freeze still as an `image` shot with `move: "punch-in"`.
- Example: `web/remotion/example.chaos.json` (public dir `projects/_create/motans-jackpot/renders/v79994c464a`), rendered at `web/public/demo/create/remotion-edit-test.mp4`.

### Studio sample project `selly-aurum` (orchestrator)
- Built by `docs/scripts/build_aurum_sample.py` from finished engine outputs. Re-run it when new renders land; it is idempotent.
- Versions:
  - v1: AURUM bag;
  - v2: AURUM + Romanian line + sync-3;
  - v3: English;
  - v4: Chio.
- `Render.title` (optional string) is a display name for a version card; the web falls back to the first enabled edit.
- `TranscriptLine.translation` (optional) is shown under the line as "EN".
- The Studio now reloads `GET /chat` and `GET /plan` when it opens, so the backend should keep writing them.
