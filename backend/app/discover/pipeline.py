"""Discover pipeline (CONTRACT §6): plan → search → enrich → filter → rank.

Stages overlap so creators stream in: every account is filtered the moment its metrics land, accounts that pass
are queued and ranked by Opus in batches of 8 while enrichment continues, and the DiscoverResult JSON on disk
(projects/_discover/<id>.json) is rewritten after every change. Every follower/view/like number comes from the
platform (yt-dlp, YouTube RSS, TikTok page, Apify, YouTube Data API); Claude only plans searches and judges fit."""
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import llm, storage
from . import apify, tiktok as T, websearch, youtube as Y, ytapi
from . import common as C
from .schemas import RankBatch, SearchPlan

PUBLIC = ["id", "platform", "handle", "name", "url", "avatar", "country", "language", "followers", "avgViews",
          "avgLikes", "avgComments", "engagement", "postsPer30d", "lastPostAt", "sampled", "metricsSource", "verified",
          "viewsBasis"]
RANK_BATCH = 8
FIRST_BATCH = 4      # first rank call fires early so creators show up fast
MIN_FIT = 30         # below this the AI judged the account a poor fit → moved to `rejected` with its reason
MAX_YT_ENRICH = 120
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0)}  # $ per 1M tokens in/out


def result_path(did: str):
    return C.DISCOVER_DIR / f"{storage.safe_id(did)}.json"


class Run:
    def __init__(self, job, did: str):
        self.job, self.did = job, did
        self.lock = threading.RLock()
        self.res = storage.read_json(result_path(did))
        self.q = self.res["query"]
        self.limit = int(self.q.get("limit") or 20)
        self.max_rank = max(36, self.limit * 2 + 10)
        self.hits: dict[str, dict] = {}
        self.accounts: dict[str, dict] = {}
        self.queue: list[dict] = []
        self.queued_total = 0
        self.rank_futs, self.detail_futs = [], []
        self.seen: set[str] = set()
        self.skip_ids: set[str] = set()
        self.usd = 0.0
        self.t0 = time.time()
        self.first_rank_at = None
        self.plan: SearchPlan | None = None
        self.pool = ThreadPoolExecutor(10, thread_name_prefix="disc")
        self.rank_pool = ThreadPoolExecutor(3, thread_name_prefix="rank")

    # ---------- persistence ----------
    def save(self):
        with self.lock:
            ranked = sorted(self.hits.values(), key=lambda h: (-h["fit"], -(h.get("followers") or 0)))
            self.res["creators"] = ranked[: self.limit]
            self.res["ranked"] = len(ranked)
            self.res["cost"] = {"usd": round(self.usd, 3)}
            self.res["elapsed"] = round(time.time() - self.t0, 1)
            storage.write_json(result_path(self.did), {k: v for k, v in self.res.items() if not k.startswith("_")})

    def log(self, line: str, stage: str | None = None, frac: float | None = None):
        self.job.progress(frac, stage, f"[{time.time() - self.t0:.0f}s] {line}")

    def funnel(self, **inc):
        with self.lock:
            for k, v in inc.items():
                self.res["funnel"][k] = self.res["funnel"].get(k, 0) + v

    def reject(self, handle: str, platform: str, reason: str):
        with self.lock:
            self.res["rejected"].append({"handle": handle, "platform": platform, "reason": reason})

    def charge(self, usage: dict | None, model: str, searches: int = 0):
        pin, pout = PRICES.get(model, PRICES["claude-opus-5-5"])
        if usage:
            self.usd += (usage.get("in", 0) * pin + usage.get("cache_read", 0) * pin * 0.1 + usage.get("out", 0) * pout) / 1e6
        self.usd += searches * 0.01

    # ---------- filter + queue ----------
    def consider(self, acc: dict):
        with self.lock:
            if acc["id"].lower() in self.seen or acc["id"].lower() in self.skip_ids:
                return
            self.seen.add(acc["id"].lower())
            self.accounts[acc["id"]] = acc
        self.funnel(enriched=1)
        reason = check(acc, self.q, self.plan)
        if reason:
            self.reject(acc["handle"], acc["platform"], reason)
            self.save()
            return
        self.funnel(matched=1)
        with self.lock:
            if self.queued_total >= self.max_rank:
                self.reject(acc["handle"], acc["platform"], "matched filters, but ranking budget went to more relevant matches")
                self.save()
                return
            self.queue.append(acc)
            self.queued_total += 1
            batch = None
            need = FIRST_BATCH if not self.rank_futs else RANK_BATCH
            if len(self.queue) >= need:
                batch, self.queue = self.queue[:RANK_BATCH], self.queue[RANK_BATCH:]
        if batch:
            self.rank_futs.append(self.rank_pool.submit(self.rank, batch))
        self.save()

    def flush(self, min_n: int = 1):
        with self.lock:
            if len(self.queue) < min_n:
                return
            batch, self.queue = self.queue, []
        for i in range(0, len(batch), RANK_BATCH):
            self.rank_futs.append(self.rank_pool.submit(self.rank, batch[i:i + RANK_BATCH]))

    # ---------- rank ----------
    def rank(self, accs: list[dict]):
        try:
            content = [{"type": "text", "text": brief_text(self.q, self.plan)}]
            for a in accs:
                content.append({"type": "text", "text": account_text(a, self.plan)})
                for p in thumbs(a)[:2]:
                    content.append(llm.image_block(p))
            content.append({"type": "text", "text": f"Score these {len(accs)} accounts. ids: " + ", ".join(a["id"] for a in accs)})
            t = time.time()
            out, usage = llm.structured(C.MODEL_RANK, RANK_SYSTEM, content, RankBatch, effort="low", max_tokens=16000)
            self.charge(usage, C.MODEL_RANK)
            print(f"[rank] {len(accs)} accounts in {time.time() - t:.1f}s · tokens in {usage.get('in')} "
                  f"out {usage.get('out')} cache {usage.get('cache_read')}", flush=True)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.log(f"rank batch failed ({type(e).__name__}: {str(e)[:120]}); {len(accs)} accounts unscored")
            for a in accs:
                self.reject(a["handle"], a["platform"], "matched filters, but AI ranking failed")
            self.save()
            return
        by_id = {j.id.strip().lower(): j for j in out.items}
        added = []
        for a in accs:
            j = by_id.get(a["id"].lower())
            if not j:
                self.reject(a["handle"], a["platform"], "matched filters, but AI ranking skipped it")
                continue
            hit = build_hit(a, j, self.q)
            langs = self.q.get("languages") or []
            if langs and hit.get("language") and hit["language"] not in langs and a.get("verified"):
                self.reject(a["handle"], a["platform"], f"content language '{hit['language']}' (wanted {', '.join(langs)})")
                continue
            if hit["fit"] < MIN_FIT:
                self.reject(a["handle"], a["platform"], f"AI fit {hit['fit']}/100: {hit['why']}")
                continue
            with self.lock:
                self.hits[a["id"]] = hit
            added.append(hit)
            if a["platform"] == "youtube" and hit["fit"] >= 55 and not ytapi.enabled():
                self.detail_futs.append(self.pool.submit(self.youtube_details, hit, a))
        if self.first_rank_at is None:
            self.first_rank_at = round(time.time() - self.t0, 1)
            self.res["firstResultsAt"] = self.first_rank_at
        best = max(added, key=lambda h: h["fit"], default=None)
        self.log(f"ranked {len(added)} accounts" + (f"; best {best['platform']} {best['handle']} fit {best['fit']}" if best else ""))
        self.save()

    def youtube_details(self, hit: dict, acc: dict):
        """Comment counts (and declared audio language) for 3 recent long videos, via full yt-dlp extraction."""
        recent = [r for r in acc["recent"] if not r.get("_short")] or acc["recent"]
        older = [r for r in recent if r.get("postedAt") and C.days_ago(C.parse_iso(r["postedAt"])) >= 2]
        pick = (older or recent)[:3]
        infos = [Y.video(r["_id"]) for r in pick]
        comments = [i["comments"] for i in infos if i and i.get("comments") is not None]
        langs = [i["language"] for i in infos if i and i.get("language")]
        with self.lock:
            if comments:
                hit["avgComments"] = C.rnd(C.mean(comments))
                hit["commentsSampled"] = len(comments)
            if langs:
                hit["language"] = C.most_common([lg.split("-")[0] for lg in langs])
        self.save()


# ======================= stages =======================

def run(job, did: str) -> dict:
    R = Run(job, did)
    try:
        _run(R)
    except Exception as e:  # noqa: BLE001
        with R.lock:
            R.res["status"] = "error"
            R.res["error"] = f"{type(e).__name__}: {e}"[:500]
        R.save()
        raise
    finally:
        R.pool.shutdown(wait=False, cancel_futures=True)
        R.rank_pool.shutdown(wait=False, cancel_futures=True)
    return {"discoverId": did}


def _run(R: Run):
    q = R.q
    plats = q["platforms"]
    status = {"youtube": "yt-dlp + YouTube RSS (real metrics, no key)" + (" + YouTube Data API" if ytapi.enabled() else "")}
    if apify.enabled():
        status["tiktok"] = "Apify video search + hashtags (proxy " + (q.get("country") or "-") + \
            ") → latest posts via yt-dlp/Apify (real metrics)"
        status["instagram"] = "Apify hashtag posts → Apify profile scraper (real metrics)"
    else:
        status["tiktok"] = "Claude web search for handles + TikTok page/yt-dlp for real metrics (APIFY_TOKEN not set)"
        status["instagram"] = "Claude web search for handles only: no metrics without APIFY_TOKEN (shown unverified)"
    R.res["sources"] = {p: status[p] for p in plats if p in status}
    R.save()

    # ---------------- plan ----------------
    R.log("planning searches (" + ", ".join(plats) + ")", "plan", 0.02)
    seeds = resolve_seeds(R)
    plan, usage = make_plan(q, seeds)
    R.charge(usage, C.MODEL_PLAN)
    R.plan = plan
    sq = [f"youtube: {s}" for s in plan.youtube] if "youtube" in plats else []
    if "tiktok" in plats:
        sq += [f"tiktok: {s}" for s in plan.tiktokQueries[:3]] + [f"tiktok: #{h.lstrip('#')}" for h in plan.tiktokHashtags[:3]]
    if "instagram" in plats:
        sq += [f"instagram: #{h.lstrip('#')}" for h in plan.instagramHashtags[:5]]
    R.res["searchQueries"] = sq
    R.res["plan"] = {"niche": plan.niche, "excludeKeywords": plan.excludeKeywords, "competitors": plan.competitors,
                     "aiSuggested": [f"{k.platform}:{k.handle}" for k in plan.knownCreators]}
    R.save()
    R.log(f"plan: {len(sq)} searches; niche: {', '.join(plan.niche[:6])}", None, 0.08)

    # ---------------- search → enrich → filter → rank (all streaming, platforms in parallel) ----------------
    if q.get("reuseFrom"):
        reuse_flow(R, q["reuseFrom"])
        flows = []
    else:
        R.log("searching " + ", ".join(plats), "search", 0.1)
        flows = []
    if apify.enabled() and "tiktok" in plats and not q.get("reuseFrom"):
        flows.append(("TikTok", tiktok_flow))
    if apify.enabled() and "instagram" in plats and not q.get("reuseFrom"):
        flows.append(("Instagram", instagram_flow))
    if any(p in plats for p in ("tiktok", "instagram")) and not q.get("reuseFrom"):
        flows.append(("seed", seed_flow))
    side = ThreadPoolExecutor(max(1, len(flows)), thread_name_prefix="flow")
    flow_futs = {side.submit(fn, R): name for name, fn in flows}
    if "youtube" in plats and not q.get("reuseFrom"):
        youtube_flow(R)
    for f in as_completed(flow_futs):
        try:
            f.result()
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            R.log(f"{flow_futs[f]} search failed: {type(e).__name__}: {str(e)[:150]}")
    side.shutdown(wait=False)
    if apify.LIMIT_HIT and any(p in plats for p in ("tiktok", "instagram")):
        R.log(f"{apify.LIMIT_HIT}: falling back to web search + TikTok page/yt-dlp", "search")
        with R.lock:
            R.res.setdefault("warnings", []).append(
                f"{apify.LIMIT_HIT}: TikTok creators found via web search (real metrics from TikTok), "
                "Instagram creators unverified (no metrics) until the Apify limit is raised")
            for p in ("tiktok", "instagram"):
                if p in R.res.get("sources", {}):
                    R.res["sources"][p] = ("Claude web search + TikTok page/yt-dlp (real metrics)" if p == "tiktok"
                                           else "Claude web search only (unverified, no metrics)") + " · Apify limit reached"
        web_flow(R)
    if "youtube" in plats and not q.get("reuseFrom"):
        links = cross_links(R)
        if links:
            enrich_handles(R, links, verified_only=True)
    R.flush()

    # ---------------- filter (summary; filtering ran inline) ----------------
    fn = R.res["funnel"]
    R.log(f"filters: {fn['matched']} of {fn['enriched']} enriched accounts match; {len(R.res['rejected'])} rejected",
          "filter", 0.7)

    # ---------------- rank ----------------
    R.log(f"ranking {R.queued_total} accounts with {C.MODEL_RANK}", "rank", 0.72)
    done = 0
    for f in list(R.rank_futs):
        f.result()
        done += 1
        R.job.progress(0.72 + 0.2 * done / max(1, len(R.rank_futs)))
    for f in list(R.detail_futs):
        try:
            f.result(timeout=120)
        except Exception:  # noqa: BLE001
            pass
    with R.lock:
        R.res["status"] = "done"
        R.res["finishedAt"] = storage.now_iso()
    R.save()
    top = R.res["creators"][:3]
    R.log(f"done in {R.res['elapsed']}s · first results at {R.first_rank_at}s · est. cost ${R.usd:.2f} · top: "
          + ", ".join(f"{h['handle']} ({h['fit']})" for h in top), None, 1.0)


# ---------------- plan ----------------

PLAN_SYSTEM = """You plan a creator-discovery search for a brand. Two inputs matter: WHAT is sold (product) and
WHO the brand wants (creator brief + style tags). Discovery is content-first: we search videos/posts and group them
by author, so write what THOSE creators put in their captions and titles, in the target language and country.
Weight: about 2/3 of the searches come from the creator brief and styles (e.g. a comedy brief → stand-up, sketch,
skit, relatable-humour phrases and hashtags), about 1/3 from the product niche (where creators of that style would
plausibly talk about the product). If there is no creator brief, use the product niche and the audience.
- tiktokQueries: 3 video-search phrases (2-4 words) in the target language, as creators of that style caption videos.
- tiktokHashtags: 3 hashtags (no #) used mostly by creators of THAT country/language and style, so results stay local
  (RO comedy: "comedie", "standupromania", "umor"; RO food: "deserturi", "retetedulci"; US faith: "christiantiktok",
  "biblestudy", "devotional"). Avoid global generic tags (#fyp, #viral, #food, #funny) that return the whole world.
- instagramHashtags: 4-6 hashtags (no #), same rules (Instagram hashtags are matched exactly; prefer real, popular
  local tags over invented compounds).
- youtube: 10-14 queries the way creators of that style and language title videos; 1-2 without diacritics.
- niche: keywords that signal relevant content for the product AND the wanted style (target language + English).
- excludeKeywords: unambiguous words and brand names that signal the excluded topics in this market (gambling in RO:
  pariuri, casino, pacanele, Superbet, Betano; alcohol: alcool, bere, vodka; crypto: crypto, bitcoin, binance;
  politics: election names, party names). Never include words with other common meanings (Romanian "vin" = "I come").
  Also add terms for what the creator brief says to avoid (e.g. "no finance gurus" → "investitii", "trading").
- competitors: competitor brands in this category and market.
- knownCreators: well-known creators of this country, style and niche on the requested platforms whose EXACT handle
  you are confident about (each is verified against the platform; wrong handles are discarded). [] if unsure.
Never invent numbers. If seed creators are given, add searches that surface lookalikes (same themes and formats)."""


def make_plan(q: dict, seeds: list[dict]) -> tuple[SearchPlan, dict]:
    lines = [f"Product (what is sold): {q['product']}",
             f"Creator brief (who we want): {q.get('creatorBrief') or '-'}",
             f"Creator styles: {', '.join(q.get('creatorStyles') or []) or '-'}",
             f"Audience: {q.get('audience') or '-'}"]
    if q.get("ageRange"):
        lines.append(f"Age range: {q['ageRange'][0]}-{q['ageRange'][1]}")
    lines += [f"Country: {q.get('country')}", f"Languages: {', '.join(q.get('languages') or [])}",
              f"Platforms: {', '.join(q['platforms'])}", f"Exclude: {', '.join(q.get('exclude') or []) or '-'}",
              f"Formats: {', '.join(q.get('formats') or []) or 'any'}"]
    for s in seeds:
        lines.append(f"\nSeed creator {s['platform']} {s['handle']} ({s['name']}): bio: {s.get('bio', '')[:200]}\n"
                     + "\n".join(f"  - {r['title']}" for r in s.get("recent", [])[:10]))
    return llm.structured(C.MODEL_PLAN, PLAN_SYSTEM, "\n".join(lines), SearchPlan, effort="low", max_tokens=8000)


def resolve_seeds(R: Run) -> list[dict]:
    out = []
    for s in (R.q.get("seeds") or [])[:5]:
        s = s.strip()
        acc = None
        try:
            if "tiktok.com" in s:
                acc = T.profile(s.split("@")[-1].split("/")[0].split("?")[0])
            elif "instagram.com" in s:
                acc = None
            else:
                cid = Y.resolve(s)
                acc = Y.channel(cid) if cid else None
                if not acc and s.startswith("@") and "tiktok" in R.q["platforms"]:
                    acc = T.profile(s)
        except Exception:  # noqa: BLE001
            acc = None
        if acc and not acc.get("_missing"):
            out.append(acc)
            R.skip_ids.add(acc["id"].lower())
            R.log(f"seed: {acc['platform']} {acc['handle']} ({C.fmt_n(acc.get('followers'))} followers)")
        else:
            R.log(f"seed not resolved: {s}")
    return out


# ---------------- search ----------------

def youtube_flow(R: Run):
    yt_cands = youtube_search(R)
    R.log(f"enriching {len(yt_cands)} YouTube channels (RSS + channel page)", "enrich", 0.2)
    futs = {R.pool.submit(enrich_youtube, c): c for c in yt_cands}
    fails = 0
    for n, f in enumerate(as_completed(futs), 1):
        c = futs[f]
        try:
            acc = f.result()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            acc = None
        if acc is None:
            fails += 1
            R.reject(c["handle"] or c["channel"], "youtube", "channel page unavailable (not enriched)")
            continue
        acc["_via"] = c["queries"][:4]
        R.consider(acc)
        if n % 10 == 0 or n == len(futs):
            R.job.progress(0.2 + 0.4 * n / max(1, len(futs)), None,
                           f"YouTube enriched {n}/{len(futs)} · matched {R.res['funnel']['matched']}")
    if yt_cands and fails > len(yt_cands) * 0.3:
        R.log(f"warning: {fails}/{len(yt_cands)} YouTube channels failed to load (rate limit?)")


def youtube_search(R: Run) -> list[dict]:
    q, plan = R.q, R.plan
    lang = (q.get("languages") or [None])[0]
    queries = plan.youtube[:14]
    R.log(f"YouTube: {len(queries)} searches in parallel", "search", 0.1)
    results = list(R.pool.map(lambda s: Y.search(s, 30, lang), queries))
    if ytapi.enabled():
        try:
            results += [ytapi.search(s, q.get("country"), lang) for s in queries[:4]]
        except Exception as e:  # noqa: BLE001
            R.log(f"YouTube Data API search failed ({type(e).__name__}); using yt-dlp results only")
    by: dict[str, dict] = {}
    searched = 0
    for res in results:
        for v in res:
            searched += 1
            c = by.setdefault(v["channelId"], {"channelId": v["channelId"], "channel": v["channel"], "handle": v["handle"],
                                               "queries": [], "views": [], "titles": []})
            c["handle"] = c["handle"] or v["handle"]
            if v["query"] not in c["queries"]:
                c["queries"].append(v["query"])
            c["views"].append(v["views"] or 0)
            c["titles"].append(v["title"])
    cands = [c for c in by.values() if f"youtube:{(c['handle'] or '').lower()}" not in R.skip_ids]
    cands.sort(key=lambda c: (len(c["queries"]), C.log10(max(c["views"] or [0]))), reverse=True)
    for c in cands[MAX_YT_ENRICH:]:
        R.reject(c["handle"] or c["channel"], "youtube", "lower search relevance: not enriched")
    R.funnel(searched=searched, candidates=len(cands))
    R.save()
    R.log(f"YouTube: {searched} videos scanned → {len(cands)} channels")
    return cands[:MAX_YT_ENRICH]


def enrich_youtube(c: dict) -> dict | None:
    acc = Y.channel(c["channelId"])
    if acc and ytapi.enabled():
        try:
            upgrade_with_api(acc)
        except Exception:  # noqa: BLE001
            pass
    return acc


def upgrade_with_api(acc: dict):
    ch = ytapi.channels([acc["_channelId"]]).get(acc["_channelId"]) or {}
    acc["country"] = ch.get("country") or acc.get("country")
    if ch.get("subscribers") is not None:
        acc["followers"] = ch["subscribers"]
    stats = ytapi.videos([r["_id"] for r in acc["recent"]])
    posts = []
    for r in acc["recent"]:
        s = stats.get(r["_id"]) or {}
        r["views"] = s.get("views", r["views"])
        r["likes"] = s.get("likes", r["likes"])
        posts.append({"views": r["views"], "likes": r["likes"], "comments": s.get("comments"),
                      "ts": C.parse_iso(r.get("postedAt"))})
    acc.update(C.posts_metrics(posts))
    langs = [s.get("language") for s in stats.values() if s.get("language")]
    if langs:
        acc["language"] = C.most_common([lg.split("-")[0] for lg in langs])
    acc["metricsSource"] = "youtube-api"


MAX_SOCIAL_ENRICH = 30
MAX_IG_ENRICH = 40


def _prefilter(R: Run, platform: str, handle: str, reason: str | None) -> bool:
    """Count a discovered account as a candidate; reject it early (with a reason) if known data already rules it out."""
    key = f"{platform}:{handle}".lower()
    with R.lock:
        if key in R.seen or key in R.skip_ids:
            return False
        if reason:
            R.seen.add(key)
    R.funnel(candidates=1)
    if reason:
        R.reject(handle, platform, reason)
        return False
    return True


def reuse_flow(R: Run, old_id: str):
    """Re-score the accounts an earlier search already fetched (real platform data from the 24h cache) against
    this query's brief and filters, without new scraping. Accounts whose cache expired are skipped."""
    old = storage.read_json(result_path(old_id))
    if not old:
        raise RuntimeError(f"reuseFrom: discover result '{old_id}' not found")
    seen, accs = set(), []
    for h in (old.get("creators") or []) + (old.get("rejected") or []):
        plat, handle = h.get("platform"), (h.get("handle") or "").lstrip("@").lower()
        if plat not in R.q["platforms"] or (plat, handle) in seen:
            continue
        seen.add((plat, handle))
        acc = C.cache_get({"tiktok": "tt_", "instagram": "ig_"}.get(plat, "x_") + handle)
        if acc and not acc.get("_missing"):
            accs.append(acc)
    with R.lock:
        R.res["reusedFrom"] = old_id
        R.res["funnel"]["searched"] = old.get("funnel", {}).get("searched", 0)
    R.funnel(candidates=len(accs))
    R.log(f"re-scoring {len(accs)} accounts fetched by search {old_id} (platform data < 24h old, no new scraping)",
          "enrich", 0.2)
    for a in accs:
        a["_via"] = a.get("_via") or [f"earlier search {old_id}"]
        R.consider(a)


def tiktok_flow(R: Run):
    """Apify video search + hashtag feeds (proxy in the target country) → authors → prefilter on real author data
    (followers, seller accounts, video language) → latest posts via yt-dlp (free) → filter/rank stream."""
    q, plan = R.q, R.plan
    langs = q.get("languages") or []
    authors, n = apify.tiktok_video_search(plan.tiktokQueries[:3], plan.tiktokHashtags[:3], per=15,
                                           country=q.get("country") or None)
    R.funnel(searched=n)
    R.log(f"TikTok: {n} videos from search + hashtags → {len(authors)} authors")
    cands = []
    for a in authors:
        reason = None
        if a["private"]:
            reason = "private account"
        elif a["seller"]:
            reason = "shop / seller account"
        else:
            reason = _range_reason(a.get("followers"), q.get("followers"), "followers")
        if not reason and langs:
            known = [p["lang"] for p in a["posts"] if p.get("lang") and p["lang"] not in ("un", "")]
            if known and not any(lg in langs for lg in known):
                reason = f"videos in '{C.most_common(known)}' (wanted {', '.join(langs)})"
        if _prefilter(R, "tiktok", a["handle"], reason):
            cands.append(a)
    cands.sort(key=lambda a: (len(a["posts"]), C.log10(a.get("followers"))), reverse=True)
    for a in cands[MAX_SOCIAL_ENRICH:]:
        R.reject(a["handle"], "tiktok", "lower search relevance: not enriched")
    cands = cands[:MAX_SOCIAL_ENRICH]
    R.save()
    R.log(f"TikTok: enriching {len(cands)} authors (latest posts)", "enrich")
    futs = {R.pool.submit(T.from_search, a): a for a in cands}
    for f in as_completed(futs):
        a = futs[f]
        try:
            acc = f.result()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            R.reject(a["handle"], "tiktok", "profile could not be loaded")
            continue
        acc["_via"] = a["via"][:3]
        R.consider(acc)
    R.flush(min_n=2)


def instagram_flow(R: Run):
    """Apify hashtag posts → owners → drop shops → profile scraper in parallel batches of 10 → filter/rank stream."""
    plan = R.plan
    owners, n = apify.instagram_hashtags(plan.instagramHashtags[:5], per=30)
    R.funnel(searched=n)
    R.log(f"Instagram: {n} hashtag posts → {len(owners)} accounts")
    cands = []
    for o in owners:
        reason = "looks like a shop / business account" if apify.is_shop_name(o["handle"], o["name"]) else None
        if _prefilter(R, "instagram", o["handle"], reason):
            cands.append(o)
    cands.sort(key=lambda o: (o["likes"], o["posts"]), reverse=True)  # big likes on a hashtag post ≈ bigger account
    for o in cands[MAX_IG_ENRICH:]:
        R.reject(o["handle"], "instagram", "lower hashtag reach: not enriched")
    cands = cands[:MAX_IG_ENRICH]
    R.save()
    R.log(f"Instagram: loading {len(cands)} profiles", "enrich")
    _instagram_enrich(R, [(o["handle"], o["via"][:3]) for o in cands])


def _instagram_enrich(R: Run, items: list[tuple[str, list[str]]], unverified_ok: bool = False):
    cached, todo = {}, []
    for h, via in items:
        hit = C.cache_get(f"ig_{h.lower()}")
        if hit:
            cached[h.lower()] = hit
        else:
            todo.append(h)
    batches = [todo[i:i + 8] for i in range(0, len(todo), 8)]
    vias = {h.lower(): via for h, via in items}

    def handle_result(got: dict, hs: list[str]):
        for h in hs:
            acc = got.get(h.lower())
            if not acc:
                if unverified_ok:
                    acc = unverified({"platform": "instagram", "handle": h, "name": h})
                else:
                    R.funnel(enriched=1)
                    R.reject(h, "instagram", "profile not returned by Instagram (private or unavailable)")
                    continue
            acc["_via"] = vias.get(h.lower(), [])
            R.consider(acc)

    handle_result(cached, list(cached))

    def fetch(b):
        try:
            return apify.instagram_profiles(b), None
        except Exception as e:  # noqa: BLE001
            time.sleep(5)
            try:
                return apify.instagram_profiles(b), None
            except Exception as e2:  # noqa: BLE001
                return {}, f"{type(e2).__name__}: {str(e2)[:120]}"

    with ThreadPoolExecutor(3, thread_name_prefix="ig") as ex:  # Apify plan: 5 concurrent runs (TikTok uses 1)
        futs = {ex.submit(fetch, b): b for b in batches}
        for f in as_completed(futs):
            b = futs[f]
            got, err = f.result()
            if err:
                R.log(f"Instagram profiles batch failed twice: {err}")
                for h in b:
                    R.funnel(enriched=1)
                    R.reject(h, "instagram", "profile lookup failed (Apify error), not evaluated")
                continue
            for h, acc in got.items():
                C.cache_put(f"ig_{h}", acc)
            handle_result(got, b)
            R.log(f"Instagram: profiles batch done ({len(got)}/{len(b)} returned)")
            R.flush(min_n=2)


def seed_flow(R: Run):
    """Extra candidates: with Apify, creators the planner (Claude) named, kept ONLY if the platform returns the
    profile; without Apify, handles found by Claude web search (literally present in the search results)."""
    plan, plats = R.plan, R.q["platforms"]
    if apify.enabled():
        items = [{"platform": k.platform, "handle": k.handle.strip().lstrip("@"), "name": k.handle,
                  "via": "AI suggestion, verified on the platform"} for k in plan.knownCreators
                 if k.platform in plats and k.platform in ("tiktok", "instagram")]
        if items:
            R.log(f"checking {len(items)} AI-suggested creators against the platforms")
        enrich_handles(R, items, verified_only=True)
    else:
        web_flow(R)


def web_flow(R: Run):
    """No Apify (no token or monthly limit reached): Claude web search finds handles, TikTok ones get real metrics
    from the public page + yt-dlp, Instagram ones stay unverified (no numbers)."""
    with R.lock:
        if R.res.get("_webDone"):
            return
        R.res["_webDone"] = True
    q, plan, plats = R.q, R.plan, R.q["platforms"]
    R.log("finding TikTok/Instagram creators with Claude web search (no Apify)", "search")
    hits, used, usage = websearch.find_handles(
        q, {"tiktok": plan.tiktokQueries + plan.tiktokHashtags, "instagram": plan.instagramHashtags}, plats,
        want=25, log=R.log)
    R.charge(usage, C.MODEL_WEB, searches=used)
    R.funnel(searched=used * 10)
    R.log(f"web search: {used} searches → {len(hits)} handles seen in results")
    items = [{"platform": h["platform"], "handle": h["handle"], "name": h["name"],
              "via": f"web: {h.get('sourceUrl') or 'search result'}"} for h in hits]
    known = [{"platform": k.platform, "handle": k.handle.strip().lstrip("@"), "name": k.handle,
              "via": "AI suggestion, verified on the platform"} for k in plan.knownCreators if k.platform == "tiktok"
             and "tiktok" in plats]
    enrich_handles(R, items, verified_only=False)
    enrich_handles(R, known, verified_only=True)


def enrich_handles(R: Run, items: list[dict], verified_only: bool):
    """Handles from seeding / web / cross-links → real profile data. verified_only: drop what can't be confirmed."""
    tt, ig = [], []
    for i in items:
        if i["platform"] == "tiktok" and _prefilter(R, "tiktok", i["handle"], None):
            tt.append(i)
        elif i["platform"] == "instagram" and _prefilter(R, "instagram", i["handle"], None):
            ig.append(i)
    futs = {R.pool.submit(T.profile, i["handle"]): i for i in tt}
    for f in as_completed(futs):
        i = futs[f]
        try:
            acc = f.result()
        except Exception:  # noqa: BLE001
            acc = None
        if acc and acc.get("_missing"):
            R.reject(i["handle"], "tiktok", "account not found on TikTok (or private)")
            continue
        if not acc:
            if verified_only:
                R.reject(i["handle"], "tiktok", "could not be verified on TikTok")
                continue
            acc = unverified(i)
        acc["_via"] = [i["via"]]
        if i.get("sameCreatorAs"):
            acc["sameCreatorAs"] = i["sameCreatorAs"]
        R.consider(acc)
    if ig:
        if apify.enabled():
            _instagram_enrich(R, [(i["handle"], [i["via"]]) for i in ig], unverified_ok=not verified_only)
        elif not verified_only:
            for i in ig:
                acc = unverified(i)
                acc["_via"] = [i["via"]]
                R.consider(acc)


def cross_links(R: Run) -> list[dict]:
    """TikTok / Instagram accounts linked by matched YouTube creators in their own bio/descriptions."""
    out = []
    plats = [p for p in ("tiktok", "instagram") if p in R.q["platforms"]]
    if not plats:
        return out
    with R.lock:
        yt = [a for a in R.accounts.values() if a["platform"] == "youtube"]
    for a in yt:
        if check(a, R.q, R.plan):
            continue
        for p in plats:
            found = C.links_in(a.get("bio", ""), p) * 2
            for r in a["recent"]:
                found += C.links_in(r.get("_desc", ""), p)
            h = C.most_common(found, min_count=2)
            if h:
                out.append({"platform": p, "handle": h, "name": a["name"], "via": f"linked from YouTube {a['handle']}",
                            "sameCreatorAs": a["id"]})
    if out:
        R.log(f"{len(out)} TikTok/Instagram accounts linked from matched YouTube creators")
    return out


def unverified(i: dict) -> dict:
    """A real handle (seen in search results) whose stats could not be fetched: no numbers, clearly flagged."""
    h = i["handle"].lstrip("@")
    url = f"https://www.tiktok.com/@{h}" if i["platform"] == "tiktok" else f"https://www.instagram.com/{h}/"
    f = i.get("followers")
    return {"id": f"{i['platform']}:{h}", "platform": i["platform"], "handle": h, "name": i.get("name") or h,
            "url": url, "avatar": None, "country": None, "language": None, "followers": f, "avgViews": None,
            "avgLikes": None, "avgComments": None, "engagement": None, "postsPer30d": None, "lastPostAt": None,
            "sampled": 0, "metricsSource": "apify" if f is not None else "none", "verified": f is not None,
            "formats": [], "bio": i.get("bio") or "", "recent": []}


# ---------------- filter ----------------

def _range_reason(val, rng, label: str) -> str | None:
    if not rng or val is None:
        return None
    lo, hi = (list(rng) + [None, None])[:2]
    if lo is not None and val < lo:
        return f"{label} {C.fmt_n(val)} < min {C.fmt_n(lo)}"
    if hi is not None and val > hi:
        return f"{label} {C.fmt_n(val)} > max {C.fmt_n(hi)}"
    return None


def lang_of(a: dict) -> tuple[str | None, float]:
    texts = [r.get("title", "") for r in a.get("recent", [])] + [a.get("bio", "")[:300]]
    texts += [r.get("_desc", "")[:160] for r in a.get("recent", [])]
    return C.detect_lang(texts)


def excluded_hits(a: dict, plan: SearchPlan | None, q: dict) -> tuple[int, list[str]]:
    words = list(dict.fromkeys([w for w in (plan.excludeKeywords if plan else []) if len(w) >= 4]
                               + [w for w in q.get("exclude") or [] if len(w) >= 4]))
    n, found = 0, []
    for r in a.get("recent", []):
        h = C.keyword_hits(f"{r.get('title', '')}\n{r.get('_desc', '')}", words)
        if h:
            n += 1
            found += h
    return n, list(dict.fromkeys(found))


def check(a: dict, q: dict, plan: SearchPlan | None) -> str | None:
    """Hard filters from the query. Returns a short rejection reason, or None if the account passes.
    Accounts without fetched metrics (verified=false) can't be filtered on numbers and pass through flagged."""
    if a.get("_private"):
        return "private account"
    if a.get("_business"):
        return f"business account ({a['_business']})"
    for val, key, label in ((a.get("followers"), "followers", "followers"), (a.get("avgViews"), "avgViews", "avg views"),
                            (a.get("avgLikes"), "avgLikes", "avg likes")):
        why = _range_reason(val, q.get(key), label)
        if why:
            return why
    if not a.get("verified"):
        return None
    if q.get("minEngagement") is not None and a.get("engagement") is not None and a["engagement"] < q["minEngagement"]:
        return f"engagement {a['engagement']:.1f}% < min {q['minEngagement']}%"
    if q.get("activeDays"):
        if not a.get("lastPostAt") and not a.get("sampled"):
            return "no public posts found"
        age = C.days_ago(C.parse_iso(a.get("lastPostAt")))
        if age is not None and age > q["activeDays"]:
            return f"last post {int(age)} days ago (> {q['activeDays']})"
    if q.get("formats") and a.get("formats") and not set(q["formats"]) & set(a["formats"]):
        return f"posts only {'/'.join(a['formats'])}-form videos (wanted {'/'.join(q['formats'])})"
    langs = q.get("languages") or []
    if langs:
        lang = a.get("language")
        conf = 1.0 if lang else 0.0
        if not lang:
            lang, conf = lang_of(a)
        if lang and conf >= 0.55 and lang not in langs:
            return f"content language looks '{lang}' (wanted {', '.join(langs)})"
    n, words = excluded_hits(a, plan, q)
    if n >= 3:
        return f"excluded topic: {n} of {len(a.get('recent', []))} recent posts mention {', '.join(words[:3])}"
    return None


# ---------------- rank ----------------

RANK_SYSTEM = """You are a senior influencer-marketing strategist shortlisting creators for a brand campaign.
Each account comes with REAL platform metrics fetched by code (never restate them differently, never invent other
numbers), its bio, its last posts (captions/titles, newest first), detected promo evidence and up to 2 thumbnails.

Give two scores, 0-100 each:
- styleFit: how well the creator's CONTENT STYLE matches the creator brief and style tags (formats, tone, humour,
  on-camera presence, UGC feel, what the brief says to avoid). Judge from the captions, post descriptions, bio and
  thumbnails. If no creator brief is given, judge style against the product and audience.
- productFit: product / niche relevance (could this creator credibly feature the product?), audience match (age,
  interests, country, language from content and tone) and brand safety (excluded topics or competitor sponsorships
  push it down hard).
Calibrate both: 85+ shortlist now; 70-84 strong; 50-69 possible; under 50 poor. Use the whole range.
Accounts marked "metrics unavailable" were found on the web without stats: judge only what you can see.

why: one plain sentence a brand manager understands.
reasons: 2-4 concrete reasons. The FIRST reason cites the STYLE evidence with a count taken from the listed posts
(e.g. "4 of last 12 posts are sketches", "stand-up clips filmed at a comedy club", "talking-head devotionals in 9 of 12
posts"); count only what is actually listed. Other reasons may cite niche, audience or promo experience.
risks: real concerns only (e.g. "promoted Superbet in 2 recent posts", "mostly gaming content", "finance-guru tone").
audienceEst: your ESTIMATE of country, age band and gender skew from the content, ending with "(est.)".
language: ISO-639-1 code of the content. sponsors: brands visibly PROMOTED in the given posts (promo codes,
"în colaborare cu", #ad, #publicitate, sponsored segments, paid-partnership flag), names copied exactly as written;
brands merely reviewed, eaten or worn don't count.
Return exactly one item per account id."""


PROMO_BRIEF_RE = re.compile(r"paid (?:collab|promo|partner)|already (?:do|does|did|ran|run)\w* (?:paid|ads|promo|sponsor)|"
                            r"promoted an? |discount[- ]code|sponsor|colabor[aă]ri? pl[aă]tit|reclam|have run .{0,20}promo|"
                            r"\b(?:do|doing|done|did) (?:an? )?ads?\b",
                            re.I)


def wants_promo(q: dict) -> bool:
    """Paid-promo experience is REQUIRED (style tag or the creator brief asks for it)."""
    if any("paid promo" in s.lower() for s in q.get("creatorStyles") or []):
        return True
    return bool(PROMO_BRIEF_RE.search(q.get("creatorBrief") or ""))


def brief_text(q: dict, plan: SearchPlan | None) -> str:
    out = [f"BRIEF\nProduct (what is sold): {q['product']}",
           f"Creator brief (who we want): {q.get('creatorBrief') or '-'}",
           f"Creator style tags: {', '.join(q.get('creatorStyles') or []) or '-'}",
           f"Audience: {q.get('audience') or '-'}"]
    if q.get("ageRange"):
        out.append(f"Age range: {q['ageRange'][0]}-{q['ageRange'][1]}")
    promo = "REQUIRED (must already do paid promos)" if wants_promo(q) else \
        ("preferred" if q.get("sponsorFriendly") else "no preference")
    out += [f"Country: {q.get('country')} · languages: {', '.join(q.get('languages') or [])}",
            f"Exclude: {', '.join(q.get('exclude') or []) or '-'}",
            f"Paid-promo experience: {promo}"]
    if plan:
        out.append(f"Competitor brands: {', '.join(plan.competitors[:12]) or '-'}")
    return "\n".join(out) + "\n\nACCOUNTS"


def account_text(a: dict, plan: SearchPlan | None) -> str:
    L = [f"\n### id={a['id']} · {a['platform']} · \"{a['name']}\"" + (" · platform-verified badge" if a.get("_badge") else "")]
    if a.get("verified") and a.get("sampled"):
        age = C.days_ago(C.parse_iso(a.get("lastPostAt")))
        L.append(f"metrics: followers {C.fmt_n(a.get('followers'))} · typical views {C.fmt_n(a.get('avgViews'))} "
                 f"(last {a['sampled']} posts) · avg likes {C.fmt_n(a.get('avgLikes'))} · engagement "
                 f"{a.get('engagement') if a.get('engagement') is not None else 'n/a'}% · posts/30d {a.get('postsPer30d')} · "
                 f"last post {int(age) if age is not None else '?'} days ago · formats {'/'.join(a.get('formats') or []) or '?'}")
    elif a.get("followers") is not None:
        L.append(f"metrics: followers {C.fmt_n(a['followers'])}; posts unavailable")
    else:
        L.append("metrics unavailable (found on the web; stats could not be fetched)")
    if a.get("bio"):
        L.append(f"bio: {a['bio'][:300]}")
    if a.get("_via"):
        L.append(f"found via: {'; '.join(a['_via'][:3])}")
    lang, conf = lang_of(a)
    if lang:
        L.append(f"heuristic content language: {lang} ({conf:.0%})")
    ev = sponsor_evidence(a)
    L.append(f"promo evidence: {len(ev)} of last {len(a.get('recent', []))} posts" +
             (": " + " | ".join(f"\"{e['snippet'][:100]}\" (in: {e['title'][:50]})" for e in ev[:4]) if ev else ""))
    n, words = excluded_hits(a, plan, {})
    if n:
        L.append(f"excluded-topic keyword hits in {n} posts: {', '.join(words[:5])}")
    if a.get("recent"):
        L.append(f"last {len(a['recent'][:12])} posts (newest first):")
        for k, r in enumerate(a["recent"][:12], 1):
            meta = " · ".join(x for x in [(r.get("postedAt") or "")[:10],
                                          f"{C.fmt_n(r['views'])} views" if r.get("views") is not None else "",
                                          "short" if r.get("_short") and a["platform"] == "youtube" else ""] if x)
            desc = " ".join((r.get("_desc") or "").split())[:130]
            title = " ".join((r.get("title") or "").split())[:110]
            L.append(f"{k}. [{meta}] {title}" + (f" — {desc}" if desc and desc[:60] not in title else ""))
    return "\n".join(L)


def thumbs(a: dict) -> list:
    out = []
    for r in a.get("recent", [])[:4]:
        p = C.media_path(r.get("thumb"))
        if not p and r.get("thumb", "") and r["thumb"].startswith("https://i.ytimg.com/"):
            p = C.media_path(C.download(r["thumb"], f"yt_{r['_id']}.jpg"))
        if p:
            out.append(C.small_image(p))
        if len(out) >= 2:
            break
    return out


def sponsor_evidence(a: dict) -> list[dict]:
    """Posts with paid-promo evidence: platform flag (TikTok isAd/isSponsored, IG paidPartnership) or disclosure /
    promo-code / collaboration wording in the caption (RO + EN)."""
    ev = []
    for r in a.get("recent", []):
        text = f"{r.get('title', '')}\n{r.get('_desc', '')}"
        sig = C.sponsor_signals(text)
        if sig or r.get("_isAd"):
            ev.append({"title": r.get("title", ""), "url": r.get("url"),
                       "snippet": sig[0] if sig else "marked as paid partnership by the platform",
                       "mentions": C.mentions(text)})
    return ev


def build_hit(a: dict, j, q: dict) -> dict:
    corpus = " ".join([a.get("bio", "")] + [f"{r.get('title', '')} {r.get('_desc', '')}" for r in a.get("recent", [])]).lower()
    sponsors = list(dict.fromkeys(s.strip() for s in j.sponsors if s.strip() and s.strip().lower() in corpus))[:8]
    ev = sponsor_evidence(a)
    own = {a.get("handle", "").lower().lstrip("@")}
    tagged = [m for e in ev for m in e["mentions"] if m.lower() not in own]
    past_brands = sponsors or list(dict.fromkeys("@" + m for m in tagged))[:6]
    # promo posts = disclosure/flag evidence OR a post naming a brand Claude saw promoted (name verified in the text)
    ev_urls = {e["url"] for e in ev}
    for r in a.get("recent", []):
        text = f"{r.get('title', '')} {r.get('_desc', '')}".lower()
        if r.get("url") not in ev_urls and any(s.lower() in text for s in sponsors):
            ev.append({"title": r.get("title", ""), "url": r.get("url"), "snippet": "promotes " + next(
                s for s in sponsors if s.lower() in text), "mentions": []})
            ev_urls.add(r.get("url"))
    promo_posts = len(ev)
    lang = a.get("language")
    if not lang:
        hl, conf = lang_of(a)
        lang = hl if hl and conf >= 0.5 else (j.language.strip().lower()[:2] or None)
    style = max(0, min(100, int(j.styleFit)))
    product = max(0, min(100, int(j.productFit)))
    has_style = bool(q.get("creatorBrief") or q.get("creatorStyles"))
    base = 0.55 * style + 0.45 * product if has_style else 0.25 * style + 0.75 * product
    bonus = 0
    if wants_promo(q):
        if promo_posts >= 2:
            bonus = 8
        elif promo_posts == 1:
            bonus = 4
        elif a.get("verified") and len(a.get("recent", [])) >= 6:
            bonus = -12  # required, and no promo in the last 6-12 posts
    elif q.get("sponsorFriendly") and promo_posts:
        bonus = 3
    fit = max(0, min(100, round(base + bonus)))
    if not a.get("verified"):
        fit = min(fit, 60)
    hit = {k: a.get(k) for k in PUBLIC}
    hit.update({
        "language": lang, "fit": fit, "why": j.why.strip(), "reasons": j.reasons[:4], "risks": j.risks[:3],
        "tags": j.tags[:6], "audienceEst": j.audienceEst.strip() or None, "pastSponsors": past_brands,
        "recastable": bool(ev or sponsors),
        "recent": [{"title": r.get("title", ""), "url": r.get("url"), "thumb": r.get("thumb"), "views": r.get("views"),
                    "likes": r.get("likes"), "postedAt": r.get("postedAt")} for r in a.get("recent", [])[:6]],
        # round 2 (CONTRACT "creator brief"): style fit + paid-promo experience
        "styleFit": style, "promoPosts": promo_posts, "pastBrands": past_brands,
        # additive extras (not in CONTRACT, safe to ignore)
        "productFit": product, "fitParts": {"style": style, "product": product, "promoBonus": bonus},
        "formats": a.get("formats") or [], "bio": (a.get("bio") or "")[:280],
        "engagementBasis": a.get("engagementBasis") or "views",
        "sponsorEvidence": [{"title": e["title"][:120], "url": e["url"], "snippet": e["snippet"][:160]} for e in ev[:3]],
        "foundVia": (a.get("_via") or [])[:3],
    })
    if a.get("sameCreatorAs"):
        hit["sameCreatorAs"] = a["sameCreatorAs"]
    return hit
