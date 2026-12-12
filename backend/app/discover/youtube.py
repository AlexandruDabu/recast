"""YouTube via yt-dlp (no key) + the public channel RSS feed.

- search(q): `ytsearchN:` flat → videos with channel id/handle/views.
- channel(cid): channel tab (subscriber count, avatar, bio) + RSS (last 15 uploads with EXACT views, likes,
  publish date, full description). RSS `media:starRating count` equals the video's like count (checked vs yt-dlp).
- video(vid): full `yt-dlp -J` (comment count, language); slow (~3 s), used only for top accounts.
Every number returned is what YouTube reports; nothing is estimated here."""
import re
import xml.etree.ElementTree as ET

from . import common as C

NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/",
      "yt": "http://www.youtube.com/xml/schemas/2015"}


def search(query: str, n: int = 30, lang: str | None = None) -> list[dict]:
    args = ["--flat-playlist"]
    if lang:
        args += ["--extractor-args", f"youtube:lang={lang}"]
    d = C.ytdlp_json(args + [f"ytsearch{n}:{query}"], timeout=60)
    out = []
    for e in (d or {}).get("entries") or []:
        cid = e.get("channel_id")
        if not cid:
            continue
        out.append({
            "videoId": e.get("id"), "title": e.get("title") or "", "description": e.get("description") or "",
            "views": e.get("view_count"), "duration": e.get("duration"),
            "channelId": cid, "channel": e.get("channel") or e.get("uploader") or "",
            "handle": e.get("uploader_id") or None, "verifiedBadge": bool(e.get("channel_is_verified")),
            "query": query,
        })
    return out


def _rss(cid: str) -> list[dict] | None:
    try:
        r = C.http().get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}")
    except Exception:  # noqa: BLE001
        return None
    if r.status_code != 200:
        return None
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return None
    posts = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", default="", namespaces=NS)
        link = e.find("a:link", NS)
        href = link.get("href") if link is not None else f"https://www.youtube.com/watch?v={vid}"
        g = e.find("media:group", NS)
        stats = g.find("media:community/media:statistics", NS) if g is not None else None
        star = g.find("media:community/media:starRating", NS) if g is not None else None
        posts.append({
            "id": vid, "url": href, "short": "/shorts/" in href,
            "title": e.findtext("a:title", default="", namespaces=NS),
            "description": (g.findtext("media:description", default="", namespaces=NS) if g is not None else ""),
            "ts": C.parse_iso(e.findtext("a:published", default="", namespaces=NS)),
            "views": int(stats.get("views")) if stats is not None and stats.get("views", "").isdigit() else None,
            "likes": int(star.get("count")) if star is not None and star.get("count", "").isdigit() else None,
            "comments": None,
            "thumb": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        })
    return posts


def _tab(cid: str) -> dict | None:
    for tab in ("videos", "shorts", "streams"):
        d = C.ytdlp_json(["--flat-playlist", "--playlist-end", "15", f"https://www.youtube.com/channel/{cid}/{tab}"],
                         timeout=60)
        if d and d.get("channel_id"):
            d["_tab"] = tab
            return d
    return None


def channel(cid: str, fresh: bool = False) -> dict | None:
    """Account dict (CreatorHit fields + private `_` fields) for one channel id, or None if unreachable."""
    key = f"yt_{cid}"
    if not fresh:
        hit = C.cache_get(key)
        if hit:
            return hit
    tab = _tab(cid)
    if not tab:
        return None
    posts = _rss(cid)
    source = "rss"
    if not posts:  # RSS down: fall back to the tab listing (rounded views, no dates/likes)
        source = "tab"
        posts = [{"id": e.get("id"), "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
                  "short": tab["_tab"] == "shorts", "title": e.get("title") or "", "description": "",
                  "ts": None, "views": e.get("view_count"), "likes": None, "comments": None,
                  "thumb": f"https://i.ytimg.com/vi/{e.get('id')}/hqdefault.jpg"} for e in tab.get("entries") or []]
    posts = sorted(posts, key=lambda p: p.get("ts") or 0, reverse=True)[:12]
    avatar = None
    for t in tab.get("thumbnails") or []:
        if t.get("id") == "avatar_uncropped" or (t.get("width") and t.get("width") == t.get("height")):
            avatar = t.get("url")
    handle = tab.get("uploader_id") or cid
    m = C.posts_metrics(posts)
    acc = {
        "id": f"youtube:{handle}", "platform": "youtube", "handle": handle,
        "name": tab.get("channel") or tab.get("uploader") or handle,
        "url": f"https://www.youtube.com/{handle}" if handle.startswith("@") else f"https://www.youtube.com/channel/{cid}",
        "avatar": avatar, "country": None, "language": None,
        "followers": tab.get("channel_follower_count"),
        **m,
        "metricsSource": "yt-dlp", "verified": tab.get("channel_follower_count") is not None or bool(m["sampled"]),
        "formats": sorted({"short" if p["short"] else "long" for p in posts}),
        "bio": (tab.get("description") or "")[:600],
        "recent": [{"title": p["title"], "url": p["url"], "thumb": p["thumb"], "views": p["views"],
                    "likes": p["likes"], "postedAt": C.iso(p["ts"]),
                    "_id": p["id"], "_short": p["short"], "_desc": (p.get("description") or "")[:700]} for p in posts],
        "_channelId": cid, "_tags": (tab.get("tags") or [])[:15], "_postsSource": source,
        "_badge": bool(tab.get("channel_is_verified")),
    }
    C.cache_put(key, acc)
    return acc


def video(vid: str) -> dict | None:
    """Full metadata for one video: comment_count, like_count, language (≈3-5 s). Cached 24h."""
    key = f"ytv_{vid}"
    hit = C.cache_get(key)
    if hit:
        return hit
    d = C.ytdlp_json(["--skip-download", "--ignore-no-formats-error", "--extractor-args", "youtube:player_skip=js",
                      f"https://www.youtube.com/watch?v={vid}"], timeout=45)
    if not d:
        return None
    out = {"comments": d.get("comment_count"), "likes": d.get("like_count"), "views": d.get("view_count"),
           "language": d.get("language"), "categories": d.get("categories") or []}
    C.cache_put(key, out)
    return out


def resolve(seed: str) -> str | None:
    """Seed (URL, @handle or channel id) → channel id."""
    s = seed.strip()
    m = re.search(r"(UC[A-Za-z0-9_\-]{22})", s)
    if m:
        return m.group(1)
    m = re.search(r"youtube\.com/(@[A-Za-z0-9_.\-]+)", s)
    handle = m.group(1) if m else (s if s.startswith("@") else None)
    if not handle:
        return None
    d = C.ytdlp_json(["--flat-playlist", "--playlist-end", "1", f"https://www.youtube.com/{handle}/videos"], timeout=45)
    return (d or {}).get("channel_id")
