"""TikTok without Apify: public profile page (exact follower count from the page's rehydration JSON)
+ `yt-dlp` user listing (latest posts with plays/likes/comments/timestamps). Either may fail (TikTok blocks
bots now and then); whatever is missing stays null and the hit is marked unverified."""
import json
import re

from . import apify
from . import common as C


def _page(handle: str) -> dict | None:
    try:
        r = C.http().get(f"https://www.tiktok.com/@{handle}")
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', r.text, re.S)
    if not m:
        return None
    try:
        ud = json.loads(m.group(1))["__DEFAULT_SCOPE__"]["webapp.user-detail"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    info = ud.get("userInfo") or {}
    user = info.get("user") or {}
    if ud.get("statusCode") not in (0, None) or not user.get("uniqueId"):
        return {"missing": True}
    stats = info.get("statsV2") or info.get("stats") or {}

    def num(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None
    return {"handle": user["uniqueId"], "name": user.get("nickname"), "bio": user.get("signature") or "",
            "avatar": user.get("avatarMedium") or user.get("avatarThumb"), "badge": bool(user.get("verified")),
            "private": bool(user.get("privateAccount")), "followers": num(stats.get("followerCount")),
            "videoCount": num(stats.get("videoCount"))}


def _listing(handle: str) -> list[dict]:
    d = C.ytdlp_json(["--flat-playlist", "--playlist-end", "30", f"https://www.tiktok.com/@{handle}"], timeout=90)
    posts = []
    for e in (d or {}).get("entries") or []:
        cover = None
        for t in e.get("thumbnails") or []:
            if t.get("id") in ("cover", "originCover", "dynamicCover") or not cover:
                cover = t.get("url")
        posts.append({"id": str(e.get("id")), "url": e.get("url") or f"https://www.tiktok.com/@{handle}/video/{e.get('id')}",
                      "title": (e.get("title") or e.get("description") or "")[:140],
                      "description": e.get("description") or "", "ts": e.get("timestamp"),
                      "views": e.get("view_count"), "likes": e.get("like_count"), "comments": e.get("comment_count"),
                      "cover": cover, "duration": e.get("duration")})
    return posts


def profile(handle: str) -> dict | None:
    """Account dict for @handle (page for followers + yt-dlp for posts). None = TikTok unreachable/blocked;
    {"_missing": True} = TikTok answered but the account doesn't exist or is private."""
    handle = handle.lstrip("@").strip()
    key = f"tt_{handle.lower()}"
    hit = C.cache_get(key)
    if hit:
        return hit
    page = _page(handle)
    if page and page.get("private"):
        return {"_missing": True}
    posts = _listing(handle)
    if page and page.get("missing"):
        if not posts:
            return {"_missing": True}
        page = None
    if not page and not posts:
        return None
    real = (page or {}).get("handle") or handle
    acc = apify.tiktok_account(real, (page or {}).get("name"), (page or {}).get("followers"), (page or {}).get("avatar"),
                               (page or {}).get("bio"), (page or {}).get("badge", False), posts, "yt-dlp")
    C.cache_put(key, acc)
    return acc


def from_search(author: dict) -> dict:
    """Author found by the Apify video search (followers = authorMeta.fans) → latest posts via yt-dlp (free);
    if TikTok blocks the listing, fall back to the author's videos from the search itself (real numbers, fewer)."""
    h = author["handle"]
    key = f"tt_{h.lower()}"
    hit = C.cache_get(key)
    if hit:
        return hit
    posts = _listing(h)
    src = "yt-dlp" if posts else "apify"
    acc = apify.tiktok_account(h, author.get("name"), author.get("followers"), author.get("avatar"), author.get("bio"),
                               author.get("badge", False), posts or author.get("posts") or [], src)
    langs = [p.get("lang") for p in author.get("posts") or [] if p.get("lang") and p["lang"] != "un"]
    if langs:
        acc["language"] = C.most_common(langs)  # TikTok's own text-language label on the found videos
    if posts:
        C.cache_put(key, acc)
    return acc
