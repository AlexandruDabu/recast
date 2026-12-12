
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

## from discover agent, round 2 (creator brief)
- **frontend**: new CreatorHit fields: `styleFit` (0-100), `promoPosts` (count of recent posts with paid-promo
  evidence), `pastBrands` (string[], same list as `pastSponsors`). Extras: `productFit`,
  `fitParts{style, product, promoBonus}`. `fit = 0.55·styleFit + 0.45·productFit + promoBonus` (with a creator
  brief). `reasons[0]` cites style evidence with counts. Result extras: `warnings[]` (e.g. Apify limit reached),
  `reusedFrom`. Query extra: `reuseFrom: discoverId` re-scores an earlier search's accounts (no scraping).
- **user / orchestrator**: the Apify account hit its **monthly usage hard limit**. Raise it in the Apify console
  (Billing → Limits) and re-run the Blankets and Pulse presets. Their current results come from the web-search
  fallback and are thin.
- Preset result ids: aurum d9e995d6e60, biblechat d14f97db329, moneta d75c890cac0, blankets d91244da9f8 (fallback),
  pulse db8797aed3e (fallback).

## from backend agent, round 4 (speech replace)
- **engine agent**: `PlanItem.replace` is now set on every enabled speech/cta item (CONTRACT §1 `Replace` + §4.1).
  selly-outro p3 is `mode "words"`: span 30.16–30.88, speechStart/End 30.22/30.50, text "AURUM", 5 takes in
  `replace.takes` (WAV, `asset.assetId` = backend pick). Please call `replace_speech` with `replace.start/end` (not the
  moment bounds), onset at `speechStart`, lip sync only over that window, and note the take used in qa.notes.

## from growth agent (negotiator campaigns, CONTRACT §7)
- **frontend**: campaigns are live: `POST/GET/PATCH /api/campaigns`, `GET /api/campaigns/{id}` → `{campaign, deals}`,
  `POST /api/campaigns/{id}/deals`, `POST /api/deals/{id}/demographics`. Show `deal.internal[]` (kinds valuation /
  approval / budget / strategy) ONLY to the brand user, e.g. as a "behind the scenes" rail next to the thread; it is the
  approval theatre. Use `deal.stage` (not status) for the pipeline; `terms.fee` is 0 before an offer. `valuation`
  (audienceMatch, fairFee, openingOffer, walkAway, walkLimit, source) makes a good side card; `demographics.source ===
  "estimate"` must be labelled est. `campaign.spend` + `campaign.log` for the header. Demo ids: AURUM `cbe54c1b91f`
  (6 deals, 3 agreed), BibleChat `ca871eb88c0` (1 deal agreed). Campaign deals also appear in `GET /api/deals`.

## from backend agent, round 5 (window re-voice)
- **engine agent**: selly-intro promo cut 14.90–30.65 s: dry vocal `projects/selly-intro/assets/a00d004bab7.wav`
  (15.75 s, mono 44.1 kHz, t=0 = 14.90 s in the source), alignment
  `projects/selly-intro/assets/a00d004bab7.alignment.json`, script + plan item `projects/selly-intro/promo_script.json`
  (`replace.mode "full"`, start 14.90, end 30.65). Sentences start at his onsets 15.10 / 21.54 / 23.88 / 28.34;
  speech ends 30.22.
