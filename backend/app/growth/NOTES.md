# growth: Creator Fit Scanner + AI Negotiator (CONTRACT §5)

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
- Also cached: `s47dfefaa98` = Selly's TikTok (@selly, 2 latest videos via cobalt; a Coca-Cola holiday read found).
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
   style, flags (each brief exclusion checked, with videoId + t), reasons, per-video fit, recast picks, CPM assumption.
   `rate` is computed in code = real median views x the CPM range, and `basis` states both.
   `pastSponsors` = union of detected sponsor brands (code). `followers` / `views` only when the platform returned them.

Per-video results are brief-independent and cached in `projects/_scans/_videos/<videoKey>/` (`video.json`, `thumb.jpg`,
`frames/`, `transcript.json`, `lines.json`, `hq.mp4` when downloaded). Re-scans only refresh live metrics (views) and
re-run Opus: a cached 7-video scan takes ~60 s. Bumping `scan.WATCH_V` re-runs only the Sonnet step on cached media.
Report: `projects/_scans/<scanId>/report.json`. Posters: `/files/_scans/_videos/<videoKey>/thumb.jpg` (served by the
existing `/files` mount). Video ids: `yt-<id>`, `tt-<id>`, `ig-<id>`.

Measured: fresh 7-video Selly Show scan (10-35 min videos, 150 audio-min) = **172 s**, ~150 Scribe min + ~126K tokens
(about $1.5). Cached re-scan = 60-75 s, ~$0.15.

Extra (additive) fields: ScanReport `status`, `jobId`, `urls`, `maxVideos`, `audienceBasis`, `medianViews`, `stats`,
`skipped`; ScanVideo `sponsorAt {start,end}` (segment used by /recast), `sponsorSegments[]`, `likes`, `comments`,
`language`, `hosts`, `platform`.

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

## Open issues
- YouTube downloads are throttled (~0.3-1 MB/s; yt-dlp's JS challenge solver sometimes fails): fine for audio, slow
  for full-quality recast sources of long videos (a 25 min 1080p video can take minutes). Pre-seed `hq.mp4` for demos.
- Instagram profile listing needs cookies (clear error). Single Instagram posts: cobalt, may fail without cookies.
- Scribe can mishear brand names (it heard "Rider" for Lidl): the prompt cross-checks with frames + "thanks again";
  other mishearings may slip through.
- Audience shares are model estimates (UI shows "est."); `audienceBasis` says from what.
