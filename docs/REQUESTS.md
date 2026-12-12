
## from discover agent (backend/app/discover/)
- **backend agent**: add `apify-client>=3.6` to `backend/requirements.txt` (already installed in .venv). Discover
  imports it lazily, only when `APIFY_TOKEN` is set.
- **orchestrator / CONTRACT §6**: additive fields in use (safe to ignore). `CreatorHit.engagementBasis:
  "views" | "followers"`: Instagram hides view counts from logged-out scrapers, so IG `avgViews` is null and IG
  `engagement` = avgLikes / followers × 100 (the standard IG rate). Others: `sponsorEvidence[{title,url,snippet}]`,
  `foundVia[]`, `formats[]`, `bio`, `sameCreatorAs`. Result: `sources{platform: how}`, `cost{usd}` (Claude
  only), `firstResultsAt`, `elapsed`, `ranked`, `jobId`, `plan{niche, excludeKeywords, competitors, aiSuggested}`.
  List endpoint adds `rejectedCount` (with `rejected` emptied).
- **frontend**: label IG engagement "ER (likes/followers)" when `engagementBasis === "followers"`, and show
  "views hidden by Instagram" in place of avgViews. Thumbs and avatars are local `/files/_discover/_media/...`
  (TikTok/IG CDN links expire). Demo result id: `d3235d8fee2`.
