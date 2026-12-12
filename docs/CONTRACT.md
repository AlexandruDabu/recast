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
};

type PlanItem = {
  id: string; momentId: string;
  change: string;         // human sentence: what changes
  original?: string;      // original spoken text (speech/cta)
  newLine?: string;       // new spoken text (speech/cta), same duration ±10%
  asset?: { kind: "attach" | "generate"; label: string; assetId?: string };  // assetId = the option the user picked
  methods: Method[]; difficulty: Difficulty; enabled: boolean;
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
| GET | `/api/health` | | `{ ok, services: { fal, anthropic, elevenlabs, cobalt } }` |
| GET | `/api/projects` | | `Project[]` |
| GET | `/api/projects/{id}` | | `Project` |
| POST | `/api/projects` | multipart `file` **or** JSON `{ url }` (cobalt / yt-dlp) | `{ project: Project, job: Job }` (analyze job started) |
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
  rate?: { low: number; high: number; currency: string; basis: string } | null;  // basis states the assumption (e.g. median views × assumed CPM)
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
  engagement: number | null;  // %
  postsPer30d: number | null; lastPostAt: string | null;
  sampled: number;            // posts the averages are computed from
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
