# growth: Creator Fit Scanner + AI Negotiator (CONTRACT §5) + Negotiator campaigns (§7)

Package `backend/app/growth/`, router included by `main.py` (`from .growth import router`). `__init__.py` catches
any import error in here and logs it, so a bug in this package can't take `:8000` down (the routes just go missing).

## Run / test
Routes are live on the main backend (`:8000`). Standalone dev server (same app, no `--reload`): 
`.venv/bin/python -m backend.app.growth.dev` (port 8001, `GROWTH_PORT` to change).

Scans and recasts run in a **detached worker** (`python -m backend.app.growth.worker <projectId> <jobId>`, same
pattern as `backend/worker.py`), so the constant `--reload` restarts of :8000 don't kill them. Worker output:
`projects/_scans/jobs/<jobId>.log` (scans) / `projects/<pid>/jobs/<jobId>.log` (recasts). Deals run in-request (10-20 s).

```bash
# scan a channel (+ any extra video links), poll the job, read the report
curl -s -X POST localhost:8000/api/scan -H 'Content-Type: application/json' -d '{"urls":["https://www.youtube.com/@SellyShow","https://www.youtube.com/watch?v=NMRzdeCzjA0"],"brief":"AURUM: premium dessert brand launching in Romania. Target 18–34, fun and family-friendly creators, food or lifestyle content, no gambling or alcohol.","maxVideos":6}'
curl -s localhost:8000/api/jobs/<jobId>          # stages: resolve, fetch, transcribe, watch, score; result {scanId}
curl -s localhost:8000/api/scan/<scanId>         # ScanReport (409 while running / on error, with the reason)
curl -s localhost:8000/api/scan                  # finished reports, newest first
# open the sponsor segment of a scanned video as a Recast project (analyze starts; poll the returned job)
curl -s -X POST localhost:8000/api/scan/<scanId>/recast -H 'Content-Type: application/json' -d '{"videoId":"yt-NMRzdeCzjA0"}'
#   optional body fields: creator (default: scan handle), title, start+end (seconds: pick another segment)

# negotiator (drafts only: nothing is ever sent)
curl -s -X POST localhost:8000/api/deals -H 'Content-Type: application/json' -d '{"scanId":"<scanId>","creator":"Selly Show (@SellyShow)","brand":"AURUM","brief":"<brief>","limits":{"currency":"EUR","targetFee":2000,"maxFee":3000,"deliverables":["1 YouTube integration (60-90s)","1 Instagram story"],"usageMonths":3,"recastReuse":true,"maxRoyaltyPct":15}}'
curl -s -X POST localhost:8000/api/deals/<dealId>/simulate -H 'Content-Type: application/json' -d '{}'      # 1 round
curl -s -X POST localhost:8000/api/deals/<dealId>/reply -H 'Content-Type: application/json' -d '{"text":"..."}'
curl -s localhost:8000/api/deals ; curl -s localhost:8000/api/deals/<dealId>
```

## Demo cache
- **Demo scanId: `s2927d3e5ff`** (Selly Show @SellyShow, latest 6 videos + the Lidl video NMRzdeCzjA0, AURUM brief).
  Recast candidates incl. `yt-NMRzdeCzjA0` (Lidl Deluxe read 0:13-0:35). Its full-quality source is pre-seeded from
  `clips/source.mp4` (`projects/_scans/_videos/yt-NMRzdeCzjA0/hq.mp4`), so `/recast` on it needs no download.
- **Sample dealId: `d31cb0a4d7a`** (AURUM x Selly Show, 3 simulated rounds -> agreed, license filled).
- The demo video is on **Selly Show** (@SellyShow, 567K subs), not the main @selly channel.
- Also cached: `s47dfefaa98` = Selly's TikTok (@selly, 6 latest videos via cobalt, AURUM brief; a Coca-Cola holiday
  read found; 2 photo-carousel posts were skipped and backfilled with the next listed videos).
- Cached per-video analyses mean re-running the same scan costs ~60 s / ~$0.15 (only metrics refresh + Opus).

## How the scan works
1. **resolve**: `sources.classify` (YouTube @handle/channel/c/user/watch/shorts/youtu.be, TikTok @user / video / short
   links, Instagram profile / p / reel). Profiles -> `yt-dlp --flat-playlist --playlist-end N -J` (YouTube `/videos`
   tab). Instagram profiles (and TikTok without cookies) fail -> job error "... Paste individual video links instead."
2. **fetch** (per video, 8 in parallel): YouTube = yt-dlp audio `139` (~7 MB per 20 min, + info JSON) and, in the
   background, 360p avc1 video-only for frames. TikTok/IG = cobalt (`download.fetch`, yt-dlp fallback), kept as `hq.mp4`.
3. **transcribe**: ElevenLabs Scribe v2 (`analyzer.transcribe.scribe`, word timestamps, max 4 concurrent, 429 retry);
   first 40 min only on very long videos.
4. **watch**: Sonnet on metadata + description + full timestamped transcript + 10 evenly spaced frames + up to 4 frames
   at sponsor-sounding lines -> summary, hosts (only if proven), sponsors (one per contiguous segment, with kind,
   disclosure, verbatim evidence), self-promo, safety observations with t, audience cues.
   Sponsor timestamps are **snapped to real transcript lines** in code; spans > 4 min are dropped as unreliable.
5. **score**: Opus on all per-video evidence vs the brief -> score, verdict, estimated audience (+ `audienceBasis`),
   style, flags (each brief exclusion checked, with videoId + t), reasons, per-video fit, recast picks. No prices.
6. **pricing** (code only, `pricing.py` + `stats.py`, see below): `rate` (likely ask), `value` (worth to the brand),
   `rateInputs`, from the profile listing fetched in parallel with step 2.
   `pastSponsors` = union of detected sponsor brands (code). `followers` / `views` only when the platform returned them.

Per-video results are brief-independent and cached in `projects/_scans/_videos/<videoKey>/` (`video.json`, `thumb.jpg`,
`frames/`, `transcript.json`, `lines.json`, `hq.mp4` when downloaded). Re-scans only refresh live metrics (views) and
re-run Opus: a cached 7-video scan takes ~60 s. Bumping `scan.WATCH_V` re-runs only the Sonnet step on cached media.
Report: `projects/_scans/<scanId>/report.json`. Posters: `/files/_scans/_videos/<videoKey>/thumb.jpg` (served by the
existing `/files` mount). Video ids: `yt-<id>`, `tt-<id>`, `ig-<id>`.

Measured: fresh 7-video Selly Show scan (10-35 min videos, 150 audio-min) = **172 s**, ~150 Scribe min + ~126K tokens
(about $1.5). Cached re-scan = 60-75 s, ~$0.15.

Extra (additive) fields: ScanReport `status`, `jobId`, `urls`, `maxVideos`, `audienceBasis`, `medianViews`, `stats`,
`skipped`, `value`, `rateInputs`, `typicalViews` (CONTRACT §5); ScanVideo `sponsorAt {start,end}` (segment used by /recast), `sponsorSegments[]`, `likes`, `comments`,
`language`, `hosts`, `platform`.

## Pricing (rate = likely ask, value = worth to the brand)
- **Profile stats** (`sources.profile_stats`, no downloads, ~2-6 s, runs in parallel with the deep scan): last 30
  posts in profile order. TikTok: yt-dlp listing (views, likes, timestamps) + exact followers from the profile page
  JSON (`statsV2.followerCount`, 3 tries). YouTube: `/videos` tab with `youtubetab:approximate_date` (views rounded
  to 3 digits, dates approximate) + RSS exact views/dates for the overlap + `channel_follower_count`. Instagram: not
  available without cookies -> pricing falls back to the deep-scanned videos and `basis` says so. Video-only scans
  price the scanned videos' main account. Followers None -> no follower-tier part, and `basis` says why.
- **Typical views** (`stats.typical_views`, shared with Discover + negotiator): drop pins (flag, else listing order),
  drop posts < 7 days, n >= 10 -> 10% trimmed mean, else median. `rateInputs.viewsBasis` shows how.
- **rate** = avg of [tier rate card x followers/1k] and [typical views/1k x creator-ask CPM], +25% top creator (1M+
  followers or typical views), +15% proven deals (>= 2 sponsored posts: deep-scan sponsor reads + `#ad`-style
  disclosures in the listing). **value** = typical views/1k x brand CPM. Tables in `pricing.py` (RO EUR; EU x1.8,
  US x3 USD), all labelled ASSUMPTIONS in `basis`. Market: RO if the brief/language says Romania.
- Measured (AURUM brief, 6 videos): @selly TikTok ask €5,800-11,900, worth €1,950-4,600 (2,469,267 followers,
  typical 386,854 = trimmed mean of 28 settled posts, median 251,800). @SellyShow YouTube ask €3,300-6,100, worth
  €1,350-2,700 (567K subs, typical 171,243 of 30, median 155,958). Before: €170-420 and €1,800-3,600 (CPM only).
- `deals.py` shows both numbers to the §5 negotiator; campaign deals with only a `scanId` now take followers +
  typical views from the scan (`negotiator._profile`).
- Deep scan backfill: a listed post that can't be fetched (TikTok photo carousels: cobalt returns a picker) is
  replaced by the next listed post so the scan keeps `maxVideos` videos.

## /recast
`sponsorAt` (main integrated read, else first timed segment) padded by 1.5 s, forced into 20-45 s, cut points snapped
to sentence boundaries (transcript lines) nearby, else to pauses between words (Scribe word timings). Worker: full-quality source (cached `hq.mp4`, else yt-dlp best
<=1080p; googlevideo refuses ranged ffmpeg reads so it's the whole file) -> frame-accurate x264 crf16 cut ->
`analyzer.pipeline.analyze(job, src=clip)` (exactly the upload path). Project: title `"<channel> // <sponsor> @ m:ss"`,
source `youtube.com/watch?v=<id> @ m:ss`, creator = scan handle, `_scan` = provenance (hidden by public_project).
Tested: demo scan -> `/recast yt-NMRzdeCzjA0` -> project `selly-show-lidl-deluxe-luxury-ho-fe4a56` analyzed in 2m53s
(28.4 s 1080p clip, 7 moments: Deluxe desk stack, chips bag tracked, Lidl disclosure/pitch/thank-you).
Voice: the project's `creator` keys the voice clone (`_voices/<creator>`); pass `"creator": "@selly"` to reuse the
existing @selly clone instead of creating one for @SellyShow.

## Negotiator
- Opus, structured `{subject, text, terms(+conditions), note, status}`; Sonnet plays the creator's manager for `/simulate`
  (anchors 30-60% above, pushes usage window, exclusivity, royalty; converges by round 3-4), message marked
  `simulated: true` (+ `intent`).
- **Caps in code**: fee > maxFee or royaltyPct > maxRoyaltyPct -> regenerate once with a correction; still over ->
  clamp terms AND the over-cap numbers in the email text (`guard` on the message records what happened).
  recastReuse forced on (royalty > 0) when `limits.recastReuse`, forced off otherwise. `agreed`/`walked` only after
  a creator message. Closed deals return 409 on reply/simulate.
- `agreed` -> `license` {creator, brand, terms, signedAt, approvals}; approvals always start with
  "Creator approves every recast before release" + the agreed side conditions; marked as a draft until signed.
- Language: English unless the brief is Romanian (override with body `language`); answers in the creator's language
  if they switch. Extra fields: Deal `language`; message `guard`, `intent`; Terms `conditions`.

## Negotiator campaigns (CONTRACT §7)
Files: `campaigns.py` (CRUD, spend, PATCH log + re-cap), `budget.py` (ALL numbers, no LLM), `negotiator.py` (deal
state machine, LLM steps, code guards, simulated creator). Campaigns: `projects/_campaigns/<id>.json`; deals stay in
`projects/_deals/` with `campaignId`. Routes dispatch `/reply` and `/simulate` to `negotiator` when the deal has a
`campaignId`; old §5 deals keep `deals.py`.

```bash
curl -s -X POST localhost:8000/api/campaigns -H 'Content-Type: application/json' -d '{"brand":"AURUM","product":"...","audience":"Romania, 18-34 ...","approach":"discovery","currency":"EUR","budget":10000,"creatorsTarget":5,"videosPerCreator":2,"feeRange":[800,3000],"usage":"organic posts + 30 days paid usage (Spark Ads)","senderName":"Ana"}'
curl -s -X POST localhost:8000/api/campaigns/<cid>/deals -H 'Content-Type: application/json' -d '{"handle":"ancapop_","discoverId":"d9e995d6e60"}'
curl -s -X POST localhost:8000/api/deals/<did>/simulate -H 'Content-Type: application/json' -d '{"persona":"reluctant_data"}'   # busy|high_anchor|reluctant_data|fast_yes|tough
curl -s -X POST localhost:8000/api/deals/<did>/reply -H 'Content-Type: application/json' -d '{"text":"<what the creator wrote>"}'
curl -s -X POST localhost:8000/api/deals/<did>/demographics -H 'Content-Type: application/json' -d '{"ageRanges":[{"range":"18-24","pct":40}],"gender":{"female":60,"male":40},"topCountries":[{"code":"RO","pct":90}],"avgViews":95000}'
curl -s -X PATCH localhost:8000/api/campaigns/<cid> -H 'Content-Type: application/json' -d '{"budget":8000}'
curl -s localhost:8000/api/campaigns/<cid>        # {campaign (spend, log, cost), deals}
```

**Demo data:** AURUM `cbe54c1b91f` (discovery, EUR; budget 10,000 → 8,000, creators 5 → 6 mid-run; 3 agreed:
@ancapop_ €2,150, @anna.yousefi €2,250, @ioanaboros €800; 3 declined: @mariosimenn (refused data → estimate),
@dan_has_the_munchies (budget cut), @robertonofrei (fee ceiling)). BibleChat `ca871eb88c0` (direct, USD; @daynacham
agreed $2,200). Whole run incl. two discarded pre-fix deals: ~$1.8 of Claude.

**Who decides what.** Code: every number. Opus (`claude-opus-5-5`): audience match from demographics (or an estimate
from public stats when the creator won't share) + the words of every outgoing message. Sonnet (`claude-sonnet-5-5`):
reads each creator reply (intent, asked fee, pasted insights) and plays the simulated creator.

**Budget brain (budget.py).** typicalViews = median public avgViews of the campaign's creators (or `typicalViews`).
targetCpm = budget ÷ (creators × videos × typicalViews × 0.70 / 1000) = what we can pay per 1k ON-TARGET views.
expected = views × audienceMatch × (1.0 creator data | 0.85 estimate). fair = expected × videos × targetCpm / 1000.
walkAway = min(feeRange[1], room, max(floor, 1.25 × fair)), never below an offer already made. room = budget − signed −
offers on the table in other open deals (deals still awaiting data count at the floor) − floor × creators not yet in
any deal. opening = 80% of min(fair, walkAway), ≥ floor. Ladder = opening + 60% / 90% / 100% of the gap (concessions
shrink); if the creator's ask is ≤ our next step (or within 5%), we meet it. At the walk-away: hold once, then close.
Every decision is an `internal` note: valuation, budget room, the planned ladder, each "approval" before a raise,
holds, re-caps, signings. PATCH of budget / creatorsTarget / videosPerCreator / feeRange re-scales each open deal's
value (new target CPM) and re-caps its walk-away (logged as notes). Paused / done campaigns: deal actions 409.

**Discovery flow.** Outreach (no amount, checked in code) → creator replies: insights with a real breakdown (age /
gender / countries, not just a view count) → valuation + personalised offer quoting their numbers; a question with no
data → one nudge (no amount); an explicit refusal, or a 2nd reply without data → estimate from public stats (Opus),
lower confidence, offer without precise stats. Insights arriving later trigger a re-valuation (offer on the table kept).

**Message guards (code).** Before a message is kept: no job titles / boss / AI-model / formula / CPM / walk-away words,
no template filler ("hope you're well", "reaching out", "nu ezita"...), no amount before the valuation, the offer
amount present, no amounts other than ours / the creator's asks, no markdown, and it must not open like the previous
message. Violations → one regeneration with a correction (`message.guard` records it). The writer also sees what was
already written to OTHER creators for the same step, so threads don't read like one template.

**Simulator.** Code decides the creator's move (persona floor/anchor from views × market CPM by country: RO €8, US $20…);
Sonnet only writes it. Personas: busy, high_anchor, reluctant_data (asks budget first, shares on 2nd ask), fast_yes,
tough (never shares data, names a rate). Simulated messages carry `simulated: true`, `intent`, `persona`.

**Measured.** One /simulate round = Sonnet sim + Sonnet read + Opus write (+ Opus valuation on the data round):
15-30 s, $0.03-0.06. A full 6-8 round negotiation ≈ $0.15-0.32. Outreach ≈ $0.015.

## Open issues
- YouTube downloads are throttled (~0.3-1 MB/s; yt-dlp's JS challenge solver sometimes fails): fine for audio, slow
  for full-quality recast sources of long videos (a 25 min 1080p video can take minutes). Pre-seed `hq.mp4` for demos.
- Instagram profile listing needs cookies (clear error). Single Instagram posts: cobalt, may fail without cookies.
- Scribe can mishear brand names (it heard "Rider" for Lidl): the prompt cross-checks with frames + "thanks again";
  other mishearings may slip through.
- Audience shares are model estimates (UI shows "est."); `audienceBasis` says from what.
- Campaigns: deal turns lock per deal, not per campaign. Two deals negotiated at the same instant can both count the
  same room (room uses offers on the table). Fine for a demo; a campaign lock around the money decision would fix it.
- Campaigns: `usage` cache-creation tokens aren't counted in `cost` (only input/output/cache-read).
- Campaigns: the value cap (walk-away ≤ 1.25 × fair) is strict on purpose (efficiency); with a tight budget many
  creators decline. Tune `VALUE_HEADROOM` / `OPENING_SHARE` in `budget.py`.
- Campaigns: creator replies are parsed by Sonnet; an ambiguous "ok but…" can be read as accept. The deal only
  closes `agreed` on accept-with-no-other-number, or when their number is ≤ our next step.
