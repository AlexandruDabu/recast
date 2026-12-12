"""Apify actors for TikTok + Instagram (only when APIFY_TOKEN is set in .env.local).

Discovery is CONTENT-first (name search matches account names → shops/restaurants/junk):
- clockworks/tiktok-scraper          {searchQueries, searchSection:"/video", hashtags, resultsPerPage,
                                      proxyCountryCode} → videos with authorMeta{name,nickName,fans,video,avatar,
                                      signature,verified,ttSeller,commerceUserInfo}, playCount, diggCount,
                                      commentCount, createTimeISO, textLanguage, isAd, isSponsored, webVideoUrl,
                                      videoMeta{coverUrl,duration}  → grouped by author
- apify/instagram-hashtag-scraper    {hashtags, resultsType:"posts", resultsLimit} → posts with ownerUsername,
                                      ownerFullName, likesCount, commentsCount, videoPlayCount, timestamp,
                                      paidPartnership → grouped by owner
Stats:
- clockworks/tiktok-profile-scraper  {profiles, resultsPerPage, profileSorting:"latest"} (fallback only: recent TikTok
                                      posts come from yt-dlp for free, see tiktok.py)
- apify/instagram-profile-scraper    {usernames} → followersCount, isBusinessAccount, businessCategoryName,
                                      latestPosts[{likesCount (-1 = hidden), commentsCount, videoViewCount, timestamp,
                                      type, url, caption, displayUrl, isPinned, paidPartnership}]
Each run: capped max_items, memory 1-2 GB, run timeout, max_total_charge_usd."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from . import common as C

TT_SCRAPER = "clockworks/tiktok-scraper"
TT_PROFILE = "clockworks/tiktok-profile-scraper"
IG_HASHTAG = "apify/instagram-hashtag-scraper"
IG_PROFILE = "apify/instagram-profile-scraper"

CREATOR_CATEGORIES = ("creator", "blog", "public figure", "personal", "artist", "chef", "video", "influencer",
                      "entertain", "gamer", "comedian", "musician", "writer", "athlete", "author", "actor",
                      "model", "photographer", "fitness", "health/beauty", "just for fun")
SHOP_WORDS = ("cofetari", "patiseri", "restaurant", "bistro", "catering", "magazin", "shop", "store", "bakery",
              "srl", "cafe", "cafenea", "pizzeria", "laborator", "official", "oficial", "brand", ".ro_", "_ro_")


class ApifyUnavailable(RuntimeError):
    pass


LIMIT_HIT: str | None = None  # set when Apify refuses runs (monthly usage limit); per worker process = per search


def enabled() -> bool:
    return bool(C.apify_token()) and not LIMIT_HIT


def run(actor: str, run_input: dict, max_items: int = 200, memory: int = 1024, timeout_s: int = 180,
        max_usd: float = 0.4) -> list[dict]:
    token = C.apify_token()
    if not token:
        raise ApifyUnavailable("APIFY_TOKEN not set")
    from apify_client import ApifyClient
    client = ApifyClient(token)
    global LIMIT_HIT
    if LIMIT_HIT:
        raise ApifyUnavailable(LIMIT_HIT)
    try:
        r = client.actor(actor).call(run_input=run_input, max_items=max_items, memory_mbytes=memory,
                                     run_timeout=timedelta(seconds=timeout_s), max_total_charge_usd=Decimal(str(max_usd)),
                                     wait_for_resources=timedelta(seconds=150), logger=None)  # waits for a free run slot
    except Exception as e:  # noqa: BLE001
        msg = str(e).lower()
        if "usage hard limit" in msg or "monthly usage" in msg or "not enough credit" in msg or "insufficient" in msg:
            LIMIT_HIT = "Apify monthly usage limit reached"
            raise ApifyUnavailable(LIMIT_HIT) from e
        raise
    if r is None:
        raise RuntimeError(f"{actor}: run did not start")
    ds = getattr(r, "default_dataset_id", None) or r.model_dump(by_alias=True).get("defaultDatasetId")
    status = str(getattr(r, "status", "") or "")
    items = [dict(i) for i in client.dataset(ds).iterate_items(limit=max_items)]
    if not items and "SUCCEEDED" not in status.upper():
        raise RuntimeError(f"{actor}: run {status or 'failed'}")
    return [i for i in items if not i.get("error") and not i.get("errorCode")]


def is_shop_name(*names: str) -> bool:
    s = " ".join(n or "" for n in names).lower()
    return any(w in s for w in SHOP_WORDS)


# ---------------- TikTok ----------------

def _tt_post(v: dict) -> dict:
    vm = v.get("videoMeta") or {}
    return {"id": str(v.get("id")), "url": v.get("webVideoUrl"), "title": (v.get("text") or "")[:140],
            "description": v.get("text") or "", "ts": C.parse_iso(v.get("createTimeISO")),
            "views": v.get("playCount"), "likes": v.get("diggCount"), "comments": v.get("commentCount"),
            "cover": vm.get("coverUrl") or vm.get("originalCoverUrl"), "duration": vm.get("duration"),
            "isAd": bool(v.get("isAd") or v.get("isSponsored")), "lang": v.get("textLanguage"),
            "pinned": bool(v.get("isPinned"))}


def tiktok_video_search(queries: list[str], hashtags: list[str], per: int = 15, country: str | None = None) -> tuple[list[dict], int]:
    """Video search + hashtag feeds → authors. Returns (authors, videos_scanned)."""
    inp = {"searchQueries": queries, "searchSection": "/video", "hashtags": hashtags, "resultsPerPage": per,
           "shouldDownloadVideos": False, "shouldDownloadCovers": False, "shouldDownloadAvatars": False,
           "shouldDownloadSlideshowImages": False, "downloadSubtitlesOptions": "NEVER_DOWNLOAD_SUBTITLES"}
    if country:
        inp["proxyCountryCode"] = country
    items = run(TT_SCRAPER, inp, max_items=per * (len(queries) + len(hashtags)) + 5, memory=2048, timeout_s=240,
                max_usd=0.5)  # Apify's minimum per-run cap for this actor; max_items keeps the real spend lower
    by: dict[str, dict] = {}
    for v in items:
        a = v.get("authorMeta") or {}
        h = a.get("name")
        if not h:
            continue
        cu = a.get("commerceUserInfo") or {}
        au = by.setdefault(h.lower(), {
            "platform": "tiktok", "handle": h, "name": a.get("nickName") or h, "followers": a.get("fans"),
            "bio": a.get("signature") or "", "avatar": a.get("avatar") or a.get("originalAvatarUrl"),
            "badge": bool(a.get("verified")), "private": bool(a.get("privateAccount")),
            "seller": bool(a.get("ttSeller") or (isinstance(cu, dict) and cu.get("commerceUser"))),
            "videoCount": a.get("video"), "posts": [], "via": []})
        au["posts"].append(_tt_post(v))
        src = v.get("searchQuery") or (v.get("input") if isinstance(v.get("input"), str) else None)
        src = f"TikTok search: {src}" if src else "TikTok hashtag feed"
        if src not in au["via"]:
            au["via"].append(src)
    return list(by.values()), len(items)


def tiktok_profiles(handles: list[str], per_profile: int = 20) -> dict[str, dict]:
    """handle(lower) → account dict, from the profile scraper (fallback when yt-dlp can't list a profile)."""
    if not handles:
        return {}
    items = run(TT_PROFILE, {"profiles": handles, "resultsPerPage": per_profile, "profileScrapeSections": ["videos"],
                             "profileSorting": "latest", "excludePinnedPosts": True,
                             "shouldDownloadVideos": False, "shouldDownloadCovers": False},
                max_items=per_profile * len(handles) + 10, memory=2048, timeout_s=240, max_usd=0.5)
    by: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        h = ((i.get("authorMeta") or {}).get("name") or "").lower()
        if h:
            by[h].append(i)
    out = {}
    for h, vids in by.items():
        a = vids[0].get("authorMeta") or {}
        out[h] = tiktok_account(a.get("name"), a.get("nickName"), a.get("fans"), a.get("avatar"), a.get("signature"),
                                bool(a.get("verified")), [_tt_post(v) for v in vids], "apify")
        out[h]["country"] = a.get("region") or None
    return out


def tiktok_account(handle, name, followers, avatar, bio, badge, posts, source, ordered: bool = True) -> dict:
    """posts in profile order (yt-dlp listing / profile scraper) or search order with Apify `isPinned` flags."""
    m = C.posts_metrics(posts, ordered)
    from ..growth.stats import pinned_by_order
    pins = {id(p) for p in posts if p.get("pinned")} | ({id(posts[i]) for i in pinned_by_order(posts)}
                                                       if ordered and not any(isinstance(p.get("pinned"), bool) for p in posts) else set())
    posts = sorted([p for p in posts if id(p) not in pins] or posts, key=lambda p: p.get("ts") or 0, reverse=True)[:12]
    recent = []
    for p in posts:
        thumb = C.download(p.get("cover"), f"tt_{p['id']}.jpg") if p.get("cover") and len(recent) < 4 else None
        recent.append({"title": p["title"], "url": p["url"], "thumb": thumb, "views": p.get("views"),
                       "likes": p.get("likes"), "postedAt": C.iso(p.get("ts")),
                       "_id": p["id"], "_short": True, "_desc": (p.get("description") or "")[:700],
                       "_comments": p.get("comments"), "_isAd": p.get("isAd", False)})
    return {
        "id": f"tiktok:{handle}", "platform": "tiktok", "handle": handle, "name": name or handle,
        "url": f"https://www.tiktok.com/@{handle}",
        "avatar": C.download(avatar, f"tt_avatar_{handle}.jpg") if avatar else None,
        "country": None, "language": None, "followers": followers, **m,
        "metricsSource": source, "verified": followers is not None or bool(m["sampled"]),
        "formats": ["short"] if posts else [], "bio": (bio or "")[:600], "recent": recent,
        "_badge": badge, "_postsSource": source, "engagementBasis": "views",
    }


# ---------------- Instagram ----------------

def instagram_hashtags(tags: list[str], per: int = 30) -> tuple[list[dict], int]:
    """Hashtag posts → owners. Returns (owners, posts_scanned)."""
    items = run(IG_HASHTAG, {"hashtags": tags, "resultsType": "posts", "resultsLimit": per},
                max_items=per * len(tags) + 5, memory=1024, timeout_s=180, max_usd=0.3)
    by: dict[str, dict] = {}
    for p in items:
        h = p.get("ownerUsername")
        if not h:
            continue
        o = by.setdefault(h.lower(), {"platform": "instagram", "handle": h, "name": p.get("ownerFullName") or h,
                                      "posts": 0, "likes": 0, "via": []})
        o["posts"] += 1
        o["likes"] += max(0, p.get("likesCount") or 0)
        tag = (p.get("inputUrl") or "").rstrip("/").rsplit("/", 1)[-1]
        src = f"Instagram #{tag}" if tag else "Instagram hashtag"
        if src not in o["via"]:
            o["via"].append(src)
    return list(by.values()), len(items)


def instagram_profiles(handles: list[str]) -> dict[str, dict]:
    """handle(lower) → account dict (followers + latest posts, as reported by Instagram)."""
    if not handles:
        return {}
    items = run(IG_PROFILE, {"usernames": handles}, max_items=len(handles) + 5, memory=1024, max_usd=0.3)
    out = {}
    for i in items:
        h = i.get("username")
        if not h:
            continue
        posts = []
        for p in (i.get("latestPosts") or [])[:12]:
            views = p.get("videoViewCount") or p.get("videoPlayCount") or p.get("igPlayCount")
            likes = p.get("likesCount")
            posts.append({"id": p.get("shortCode") or p.get("id") or p.get("url"), "url": p.get("url"),
                          "title": (p.get("caption") or "")[:140], "description": p.get("caption") or "",
                          "ts": C.parse_iso(p.get("timestamp")), "views": views,
                          "likes": likes if isinstance(likes, int) and likes >= 0 else None,
                          "comments": p.get("commentsCount"), "cover": p.get("displayUrl"),
                          "video": p.get("type") == "Video", "pinned": bool(p.get("isPinned")),
                          "isAd": bool(p.get("paidPartnership"))})
        m = C.posts_metrics(posts)   # Instagram's isPinned flag excludes pins (verified on real data)
        posts = sorted([p for p in posts if not p["pinned"]] or posts, key=lambda p: p.get("ts") or 0, reverse=True)
        basis = "views"
        if m["engagement"] is None and m["avgLikes"] is not None and i.get("followersCount"):
            # Instagram hides view counts from logged-out visitors: use the standard IG rate, likes / followers
            m["engagement"] = round(100 * m["avgLikes"] / i["followersCount"], 2)
            basis = "followers"
        recent = []
        for p in posts:
            thumb = C.download(p.get("cover"), f"ig_{p['id']}.jpg") if p.get("cover") and len(recent) < 4 else None
            recent.append({"title": p["title"], "url": p["url"], "thumb": thumb, "views": p.get("views"),
                           "likes": p.get("likes"), "postedAt": C.iso(p.get("ts")), "_id": str(p["id"]),
                           "_short": p.get("video"), "_desc": (p.get("description") or "")[:700],
                           "_comments": p.get("comments"), "_isAd": p.get("isAd")})
        cat = i.get("businessCategoryName") or ""
        business = bool(i.get("isBusinessAccount")) and cat and not any(w in cat.lower() for w in CREATOR_CATEGORIES)
        out[h.lower()] = {
            "id": f"instagram:{h}", "platform": "instagram", "handle": h, "name": i.get("fullName") or h,
            "url": f"https://www.instagram.com/{h}/",
            "avatar": C.download(i.get("profilePicUrlHD") or i.get("profilePicUrl"), f"ig_avatar_{h}.jpg"),
            "country": None, "language": None, "followers": i.get("followersCount"), **m,
            "metricsSource": "apify", "verified": i.get("followersCount") is not None,
            "formats": ["short"] if any(p.get("video") for p in posts) else [],
            "bio": (i.get("biography") or "")[:600], "recent": recent,
            "_badge": bool(i.get("verified")), "_postsSource": "apify",
            "_business": cat if business else None, "_private": bool(i.get("private")),
            "engagementBasis": basis,
        }
    return out
