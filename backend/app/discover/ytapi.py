"""Optional YouTube Data API v3 (only when YOUTUBE_API_KEY is set). Adds what yt-dlp/RSS can't give cheaply:
channel country, exact comment counts, and region/language-biased search. Quota: search.list = 100 units,
channels.list / videos.list = 1 unit per call (50 ids). Any failure → caller keeps the yt-dlp data."""
from . import common as C

API = "https://www.googleapis.com/youtube/v3"


def enabled() -> bool:
    return bool(C.youtube_key())


def _get(path: str, **params) -> dict:
    r = C.http().get(f"{API}/{path}", params={**params, "key": C.youtube_key()})
    r.raise_for_status()
    return r.json()


def search(query: str, region: str | None, lang: str | None, n: int = 50) -> list[dict]:
    params = {"part": "snippet", "type": "video", "q": query, "maxResults": min(n, 50)}
    if region:
        params["regionCode"] = region
    if lang:
        params["relevanceLanguage"] = lang
    out = []
    for it in _get("search", **params).get("items", []):
        sn = it.get("snippet") or {}
        if not sn.get("channelId"):
            continue
        out.append({"videoId": (it.get("id") or {}).get("videoId"), "title": sn.get("title") or "",
                    "description": sn.get("description") or "", "views": None, "duration": None,
                    "channelId": sn["channelId"], "channel": sn.get("channelTitle") or "", "handle": None,
                    "verifiedBadge": False, "query": query})
    return out


def channels(ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(ids), 50):
        for it in _get("channels", part="snippet,statistics", id=",".join(ids[i:i + 50])).get("items", []):
            st, sn = it.get("statistics") or {}, it.get("snippet") or {}
            out[it["id"]] = {"country": sn.get("country"), "handle": sn.get("customUrl"),
                             "subscribers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")),
                             "defaultLanguage": sn.get("defaultLanguage")}
    return out


def videos(ids: list[str]) -> dict[str, dict]:
    out = {}
    for i in range(0, len(ids), 50):
        for it in _get("videos", part="statistics,snippet", id=",".join(ids[i:i + 50])).get("items", []):
            st, sn = it.get("statistics") or {}, it.get("snippet") or {}
            out[it["id"]] = {"views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
                             "comments": _int(st.get("commentCount")),
                             "language": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage")}
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None
