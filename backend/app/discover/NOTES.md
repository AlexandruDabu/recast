# discover: NOTES

Creator discovery (CONTRACT §6). The brand describes product, audience, country, language, platforms and metric
ranges, and gets a ranked list of real accounts with metrics fetched from the platforms. Claude plans the
searches and judges fit. It never supplies a number or a handle.

## Run
- Mounted by `backend/app/main.py` on :8000 (`/api/discover*`). Standalone dev server on :8002:
  `.venv/bin/python -m backend.app.discover.dev`
- Each search runs in a **detached worker** (`python -m backend.app.discover.worker <jobId> <discoverId>`), so
  `--reload` restarts don't kill it. Job: `GET /api/jobs/{jobId}` (`projects/_discover/jobs/`, log `<jobId>.log`).
- Needs: `APIFY_TOKEN` (TikTok + Instagram), `ANTHROPIC_API_KEY`. Optional: `YOUTUBE_API_KEY`.
  Package: `apify-client` (installed 3.6; add to backend/requirements.txt, see docs/REQUESTS.md).

```bash
curl -X POST localhost:8000/api/discover -H 'Content-Type: application/json' -d '{"product":"AURUM: premium dessert brand launching in Romania","audience":"18–34, fun, family-friendly, food & lifestyle","country":"RO","languages":["ro"],"platforms":["tiktok","instagram"],"followers":[50000,5000000],"activeDays":60,"exclude":["alcohol","gambling"],"sponsorFriendly":true,"limit":20}'
# → {discoverId, job}; poll GET /api/discover/{discoverId} (creators stream in) or GET /api/jobs/{job.id}
```

## Pipeline (`pipeline.py`); stages: plan → search → enrich → filter → rank, overlapping
1. **plan** (Opus 5.5, structured, effort low, ~10 s): TikTok search phrases + local hashtags, Instagram hashtags,
   YouTube queries, niche words, exclude keywords (e.g. pariuri, Superbet, bere), competitors, and up to 12
   "known creators" (dropped unless the platform returns the profile).
2. **search**, content-first. Name search returns shops and junk, so discovery groups posts by author:
   - TikTok: Apify `clockworks/tiktok-scraper` (video search + hashtags, `proxyCountryCode` = country, ~90 videos)
     → group by author → prefilter on real author data: followers range, private, TikTok Shop seller, and the
     video language from TikTok's own `textLanguage` label.
   - Instagram: Apify `apify/instagram-hashtag-scraper` (~120 posts) → group by owner → drop shop-like names
     (cofetărie, bakery, srl…) → top 40 by likes.
   - Seeds (`query.seeds`) are resolved and excluded from results; the planner uses them for lookalike searches.
3. **enrich**: TikTok latest 12 posts via **yt-dlp** (free, ~1 s/account, exact plays/likes/comments/dates). If
   yt-dlp fails, the author's videos from the search are used instead (real numbers, smaller sample). Instagram
   via Apify `instagram-profile-scraper` in batches of 8, 3 in parallel (the Apify plan allows 5 concurrent runs).
   Per-account cache in `projects/_discover/_cache/` (24 h). Thumbnails and avatars are saved to
   `projects/_discover/_media/` and served at `/files/_discover/_media/...` (TikTok/IG CDN links expire).
4. **filter** (inline, per account): followers / avgViews / avgLikes ranges, minEngagement, activeDays, formats,
   language (platform label, else a stopword heuristic), business/private accounts, and excluded topics
   (rejected when 3 or more recent posts hit the planner's exclude keywords; fewer hits become a ranking risk).
   Every rejection goes into `rejected` with its reason.
5. **rank** (Opus 5.5, structured, effort low): batches of 8 accounts (the first batch at 4, so results show up
   early), 3 calls in parallel, 2 downscaled thumbnails per account. Output: fit, why, reasons, risks, tags,
   audienceEst (labelled est.), language and sponsors. A sponsor name is kept only if it appears verbatim in the
   account's text. Fit below 30 moves the account to `rejected` ("AI fit 25/100: …"). Unverified accounts are
   capped at 60.
- `recastable` = sponsor evidence in recent posts (#ad, "în colaborare cu", promo codes, TikTok `isAd`, IG
  `paidPartnership`) or a verified sponsor name. Evidence snippets are in the `sponsorEvidence` extra field.
- The DiscoverResult JSON is rewritten after every change, so `GET /api/discover/{id}` shows creators while the
  job runs.

## Data honesty
- Every number comes from the platform. TikTok followers come from Apify `authorMeta.fans`, which TikTok rounds
  to 3 significant figures (262.9K vs 262,877 live). TikTok post stats from yt-dlp are also rounded the way
  TikTok shows them.
- **Instagram hides view counts from logged-out scrapers**, so IG `avgViews` is null. IG `engagement` is
  likes / followers × 100, marked with the extra field `engagementBasis: "followers"` (TikTok/YouTube: `"views"`,
  as in the contract). The UI should label it.
- Every handle was seen on the platform (search or hashtag results), or is an AI or web suggestion that the
  platform confirmed by returning the profile. Without `APIFY_TOKEN`, Claude web search
  (`web_search_20260318`) finds TikTok/IG handles, kept only if the handle appears in that response's search
  results. TikTok handles are then verified through the public page plus yt-dlp. IG handles stay
  `verified:false` / `metricsSource:"none"` with null metrics.
- `audienceEst` is the AI's estimate and always ends with "(est.)". `country` is null unless the platform
  reports it (YouTube Data API key, or the Apify TikTok profile scraper `region`).
- `cost.usd` in the result covers Claude only. Apify spend for the demo query: ~$0.28 TikTok search + ~$0.1 IG.

## Extra (additive) fields
Result: `jobId, sources{platform: how}, plan{niche, excludeKeywords, competitors, aiSuggested}, ranked,
firstResultsAt, elapsed, cost{usd}, finishedAt, error`. List endpoint: `rejectedCount` (and `rejected` emptied).
CreatorHit: `engagementBasis, formats, bio, sponsorEvidence[{title,url,snippet}], foundVia[], sameCreatorAs`
(TikTok/IG account linked from a matched YouTube channel), `commentsSampled` (YouTube).

## Platforms
| platform | discovery | metrics | status |
|---|---|---|---|
| TikTok | Apify video search + hashtags (RO proxy) | yt-dlp (free), fallback search videos | works, spot-checked live |
| Instagram | Apify hashtag posts | Apify profile scraper | works; views hidden by IG |
| YouTube | yt-dlp `ytsearch` (`lang=` original titles) | channel tab (subs) + RSS (exact views/likes/dates) + yt-dlp per video for comments | works; dropped from the demo by the user. `YOUTUBE_API_KEY` adds country, exact comments and region search (code path untested, no key) |

## Demo cache
- **`d3235d8fee2`**: AURUM demo query, platforms tiktok + instagram (final run). Earlier runs: `daec37c7302`
  (same query), `dd611747009` (first run; TikTok failed on Apify's $0.50 minimum run budget, kept for history).
- Spot-check (live, Dec 12): TikTok @dan_has_the_munchies followers 262.9K stored vs 262,877 live; @retetele.mariei
  547.4K vs 547,394; @ancapop_ 259.9K vs 259,921; per-post views/likes match within minutes of growth.
  Instagram could not be cross-checked from here (logged-out pages hide counts). Check 1–2 by eye in a browser.

## Timing / cost (demo query)
Cold cache: first creators at 78 s, done in 144 s. With the 24 h cache warm: first at 29 s, done in 112 s.
Claude $0.43 on the final run (ranking ≈ 10k input tokens per batch of 8 after downscaling thumbnails), plus
Apify ≈ $0.4. Funnel on the final run: 205 searched → 151 candidates → 70 enriched → 38 matched → 20 shown.

## Open issues
- IG profile scraper runs take 40–75 s each (Apify cold start). They stream, but IG creators arrive after TikTok.
- The exclude filter is keyword-based (3 or more hits). Single mentions become risks in the ranking, not
  rejections.
- The language heuristic covers ro/en/hu/de/es/it/fr. TikTok uses the platform's own label. Other languages
  pass to the ranker.
- Apify `tiktok-user-search-scraper` / IG `searchType:user` are not used (they match account names → junk).
