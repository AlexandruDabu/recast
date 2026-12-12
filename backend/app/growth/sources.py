"""Where creator videos come from: classify URLs, list a profile's latest videos, fetch media.

YouTube: yt-dlp only (cobalt returns empty files). TikTok / Instagram: cobalt first, yt-dlp fallback.
Instagram profile listing (and sometimes TikTok) needs cookies we don't have: those raise SourceError with a
message telling the user to paste video links instead. Nothing here ever fabricates data."""
import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import httpx

from .. import media
from ..config import FFMPEG, UVX

YTDLP = [UVX, "yt-dlp", "--js-runtimes", "node", "--no-warnings", "--no-progress"]
PASTE_HINT = "Paste individual video links instead."


class SourceError(RuntimeError):
    """User-facing: why a URL could not be resolved or fetched."""


def _ytdlp(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(YTDLP + args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise SourceError(f"yt-dlp timed out after {int(timeout)}s") from e


def _err_tail(r: subprocess.CompletedProcess) -> str:
    """Short reason from yt-dlp's stderr: 'ERROR: [site:x] id: Reason; please report...' -> 'Reason'."""
    lines = [ln for ln in (r.stderr or "").strip().splitlines() if ln.startswith("ERROR")] or (r.stderr or "").strip().splitlines()
    msg = lines[-1] if lines else f"exit {r.returncode}"
    msg = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w.@-]+:\s+)?", "", msg)
    return msg.split("; please report")[0].split(". Confirm you")[0].strip()[:160]


# ---------------- classify ----------------

def classify(raw: str) -> dict:
    """-> {platform, kind: profile|video, url, id?, handle?}. Raises SourceError for unsupported input."""
    s = (raw or "").strip()
    if not s:
        raise SourceError("empty URL")
    if re.fullmatch(r"@[\w.\-]{2,60}", s):  # bare @handle: assume YouTube
        return {"platform": "youtube", "kind": "profile", "url": f"https://www.youtube.com/{s}/videos", "handle": s}
    if not re.match(r"^https?://", s):
        s = "https://" + s
    u = urlparse(s)
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    parts = [p for p in u.path.split("/") if p]

    if host in ("youtube.com", "youtu.be", "music.youtube.com"):
        vid = None
        if host == "youtu.be" and parts:
            vid = parts[0]
        elif parts[:1] == ["watch"]:
            vid = (parse_qs(u.query).get("v") or [None])[0]
        elif parts[:1] and parts[0] in ("shorts", "live", "embed", "v") and len(parts) > 1:
            vid = parts[1]
        if vid:
            if not re.fullmatch(r"[\w\-]{11}", vid):
                raise SourceError(f"not a YouTube video id: {vid}")
            return {"platform": "youtube", "kind": "video", "id": vid, "url": f"https://www.youtube.com/watch?v={vid}"}
        if parts and parts[0].startswith("@"):
            return {"platform": "youtube", "kind": "profile", "handle": parts[0],
                    "url": f"https://www.youtube.com/{parts[0]}/videos"}
        if len(parts) >= 2 and parts[0] in ("channel", "c", "user"):
            return {"platform": "youtube", "kind": "profile", "handle": parts[1],
                    "url": f"https://www.youtube.com/{parts[0]}/{parts[1]}/videos"}
        raise SourceError(f"unsupported YouTube URL: {raw}")

    if host.endswith("tiktok.com"):
        if host in ("vm.tiktok.com", "vt.tiktok.com") or parts[:1] == ["t"]:
            return {"platform": "tiktok", "kind": "video", "url": s}
        if len(parts) >= 3 and parts[0].startswith("@") and parts[1] in ("video", "photo"):
            return {"platform": "tiktok", "kind": "video", "id": parts[2], "handle": parts[0],
                    "url": f"https://www.tiktok.com/{parts[0]}/video/{parts[2]}"}
        if parts and parts[0].startswith("@"):
            return {"platform": "tiktok", "kind": "profile", "handle": parts[0], "url": f"https://www.tiktok.com/{parts[0]}"}
        raise SourceError(f"unsupported TikTok URL: {raw}")

    if host.endswith("instagram.com"):
        if len(parts) >= 2 and parts[0] in ("p", "reel", "reels", "tv"):
            return {"platform": "instagram", "kind": "video", "id": parts[1], "url": f"https://www.instagram.com/{parts[0]}/{parts[1]}/"}
        if len(parts) >= 3 and parts[1] in ("p", "reel", "reels", "tv"):
            return {"platform": "instagram", "kind": "video", "id": parts[2], "url": f"https://www.instagram.com/{parts[1]}/{parts[2]}/"}
        if parts:
            return {"platform": "instagram", "kind": "profile", "handle": "@" + parts[0], "url": f"https://www.instagram.com/{parts[0]}/"}
        raise SourceError(f"unsupported Instagram URL: {raw}")

    raise SourceError(f"unsupported site: {host or raw} (YouTube, TikTok or Instagram)")


def video_key(platform: str, vid: str) -> str:
    """Stable, path-safe id used in reports and the media cache: yt-<id>, tt-<id>, ig-<id>."""
    pre = {"youtube": "yt", "tiktok": "tt", "instagram": "ig"}[platform]
    return f"{pre}-{re.sub(r'[^A-Za-z0-9_-]', '', vid)[:40]}"


# ---------------- profile listing ----------------

def list_profile(c: dict, n: int, spare: int = 0) -> tuple[dict, list[dict]]:
    """Latest n (+ spare backups) videos of a channel/profile -> (channel info, [{platform, id, url, title?, ...}])."""
    r = _ytdlp(["--flat-playlist", "--playlist-end", str(n + 4), "-J", c["url"]], timeout=120)
    if r.returncode != 0 or not r.stdout.strip():
        why = "needs a logged-in session" if c["platform"] == "instagram" else _err_tail(r)
        raise SourceError(f"Could not list videos for {c.get('handle') or c['url']} on {c['platform']} ({why}). {PASTE_HINT}")
    d = json.loads(r.stdout)
    entries = [e for e in (d.get("entries") or []) if e and e.get("id")]
    entries = [e for e in entries if e.get("live_status") not in ("is_upcoming", "is_live")]
    if not entries:
        raise SourceError(f"no public videos found for {c['url']}. {PASTE_HINT}")
    plat = c["platform"]
    if plat == "youtube":
        handle = d.get("uploader_id") or c.get("handle") or d.get("channel")
        info = {"platform": plat, "handle": handle, "name": d.get("channel") or d.get("uploader"),
                "followers": d.get("channel_follower_count"), "url": c["url"]}
        vids = [{"platform": plat, "id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}",
                 "title": e.get("title"), "duration": e.get("duration"), "views": e.get("view_count")} for e in entries]
    else:
        e0 = entries[0]
        user = (c.get("handle") or "").lstrip("@") or e0.get("uploader") or ""
        info = {"platform": plat, "handle": "@" + user if user else c["url"],
                "name": e0.get("channel") or e0.get("uploader") or user,
                "followers": e0.get("channel_follower_count"), "url": c["url"]}
        vids = []
        for e in entries:
            url = e.get("webpage_url") or ((e.get("http_headers") or {}).get("Referer") if plat == "tiktok" else None) \
                or (f"https://www.tiktok.com/@{user}/video/{e['id']}" if plat == "tiktok" else e.get("url"))
            vids.append({"platform": plat, "id": e["id"], "url": url, "title": e.get("title") or e.get("description"),
                         "duration": e.get("duration"), "views": e.get("view_count")})
    return info, vids[:n + spare]


# ---------------- profile stats (pricing; no downloads) ----------------

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")


def _tiktok_followers(user: str) -> int | None:
    """Exact follower count from the public profile page's rehydration JSON (TikTok blocks now and then: retried)."""
    for _ in range(3):
        try:
            r = httpx.get(f"https://www.tiktok.com/@{user}", headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                          timeout=20, follow_redirects=True)
            m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', r.text, re.S)
            if m:
                ud = json.loads(m.group(1))["__DEFAULT_SCOPE__"]["webapp.user-detail"]
                st = (ud.get("userInfo") or {}).get("statsV2") or (ud.get("userInfo") or {}).get("stats") or {}
                if st.get("followerCount") is not None:
                    return int(st["followerCount"])
        except Exception:  # noqa: BLE001
            pass
    return None


def _youtube_rss(channel_id: str) -> dict[str, dict]:
    """Exact views + publish time of the latest 15 uploads (the tab listing rounds views, dates are approximate)."""
    try:
        r = httpx.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}", timeout=15)
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for e in re.findall(r"<entry>(.*?)</entry>", r.text, re.S):
        vid = re.search(r"<yt:videoId>([\w-]{11})</yt:videoId>", e)
        pub = re.search(r"<published>([^<]+)</published>", e)
        views = re.search(r'<media:statistics views="(\d+)"', e)
        if vid:
            out[vid.group(1)] = {"views": int(views.group(1)) if views else None,
                                 "ts": datetime.fromisoformat(pub.group(1)).timestamp() if pub else None}
    return out


def profile_stats(c: dict, n: int = 30) -> dict:
    """Followers + views/dates of the last n posts IN PROFILE ORDER (pins first), from the cheap profile listing.
    -> {platform, handle, followers, followersNote, posts: [{id, views, likes, ts, pinned, text}], source, error?}.
    Never raises; missing numbers stay None and `followersNote` / `error` say why."""
    plat = c["platform"]
    out = {"platform": plat, "handle": c.get("handle"), "followers": None, "followersNote": None, "posts": [],
           "source": None}
    if plat == "instagram":
        out.update(error="Instagram profile listing needs a logged-in session",
                   followersNote="Instagram profile needs a logged-in session")
        return out
    args = ["--flat-playlist", "--playlist-end", str(n), "-J"]
    if plat == "youtube":
        args += ["--extractor-args", "youtubetab:approximate_date"]
    d = None
    for _ in range(2):
        try:
            r = _ytdlp(args + [c["url"]], timeout=120)
        except SourceError:
            continue
        if r.returncode == 0 and r.stdout.strip():
            d = json.loads(r.stdout)
            if d.get("entries"):
                break
    entries = [e for e in ((d or {}).get("entries") or []) if e and e.get("id")]
    entries = [e for e in entries if e.get("live_status") not in ("is_upcoming", "is_live")]
    if plat == "youtube":
        out["followers"] = (d or {}).get("channel_follower_count")
        out["handle"] = (d or {}).get("uploader_id") or c.get("handle")
        out["source"] = "YouTube channel tab (yt-dlp)"
        exact = _youtube_rss(d["channel_id"]) if d and d.get("channel_id") else {}
        for e in entries:
            x = exact.get(e["id"]) or {}
            out["posts"].append({"id": e["id"], "views": x.get("views") if x.get("views") is not None else e.get("view_count"),
                                 "likes": None, "ts": x.get("ts") or e.get("timestamp"), "pinned": False,
                                 "text": e.get("title") or ""})
        if exact:
            out["source"] += f" + RSS exact views for the latest {sum(1 for e in entries if e['id'] in exact)}"
        if out["followers"] is None:
            out["followersNote"] = "YouTube did not return a subscriber count (hidden or listing failed)"
    else:
        user = (c.get("handle") or "").lstrip("@") or (entries[0].get("uploader") if entries else "") or ""
        out["handle"] = "@" + user if user else c.get("handle")
        out["source"] = "TikTok profile listing (yt-dlp)"
        for e in entries:  # yt-dlp gives no pinned flag: stats.pinned_by_order finds pins from the listing order
            out["posts"].append({"id": str(e["id"]), "views": e.get("view_count"), "likes": e.get("like_count"),
                                 "comments": e.get("comment_count"), "ts": e.get("timestamp"), "pinned": None,
                                 "text": e.get("description") or e.get("title") or ""})
        out["followers"] = _tiktok_followers(user) if user else None
        if out["followers"] is None:
            out["followers"] = next((e.get("channel_follower_count") for e in entries if e.get("channel_follower_count")), None)
        if out["followers"] is None:
            out["followersNote"] = "TikTok profile page did not return a follower count after 3 tries"
    if not entries:
        out["error"] = f"profile listing failed for {c.get('handle') or c['url']}"
    return out


# ---------------- metadata ----------------

def _iso_date(d: dict) -> str | None:
    if d.get("upload_date") and re.fullmatch(r"\d{8}", str(d["upload_date"])):
        s = str(d["upload_date"])
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if d.get("timestamp"):
        return datetime.fromtimestamp(int(d["timestamp"]), tz=timezone.utc).date().isoformat()
    return None


def meta_from_info(d: dict, platform: str, url: str) -> dict:
    """Keep only what the platform actually reported (None when missing; never guessed)."""
    chapters = [{"start": c.get("start_time"), "title": c.get("title")} for c in (d.get("chapters") or [])][:40]
    return {
        "platform": platform,
        "id": str(d.get("id") or ""),
        "url": d.get("webpage_url") or url,
        "title": (d.get("title") or d.get("description") or "").strip()[:200] or "(untitled)",
        "duration": float(d.get("duration") or 0),
        "postedAt": _iso_date(d),
        "views": d.get("view_count"),
        "likes": d.get("like_count"),
        "comments": d.get("comment_count"),
        "description": (d.get("description") or "")[:4000],
        "thumbnail": d.get("thumbnail"),
        "channel": d.get("channel") or d.get("uploader"),
        "handle": d.get("uploader_id") if platform == "youtube" else ("@" + d["uploader"] if d.get("uploader") else None),
        "followers": d.get("channel_follower_count"),
        "language": d.get("language"),
        "tags": (d.get("tags") or [])[:20],
        "chapters": chapters,
    }


def fetch_meta(url: str, platform: str) -> dict:
    r = _ytdlp(["--no-playlist", "--skip-download", "-J", url], timeout=90)
    if r.returncode != 0 or not r.stdout.strip():
        raise SourceError(f"metadata failed for {url}: {_err_tail(r)}")
    return meta_from_info(json.loads(r.stdout), platform, url)


# ---------------- media ----------------

def _one(dirpath: Path, stem: str) -> Path | None:
    for p in sorted(dirpath.glob(f"{stem}.*")):
        if p.suffix not in (".part", ".ytdl", ".json", ".tmp") and not p.name.endswith(".info.json") and p.stat().st_size > 1000:
            return p
    return None


def fetch_youtube(url: str, vdir: Path, log: Callable[[str], None]) -> tuple[dict, Path, Callable[[], Path | None]]:
    """Audio (smallest, for Scribe) now; <=360p video-only (for frames) keeps downloading in the background.
    -> (meta, audio, wait_low) where wait_low() blocks until the low-res video is there (or None)."""
    vdir.mkdir(parents=True, exist_ok=True)

    def video() -> Path | None:
        if (vdir / "hq.mp4").exists():  # full-quality file already cached (e.g. a previous recast)
            return vdir / "hq.mp4"
        for attempt in range(2):
            r = _ytdlp(["--no-playlist", "-f", "bv*[height<=360][vcodec^=avc1]/bv*[height<=360]/wv*/w",
                        "-o", str(vdir / "low.%(ext)s"), url], timeout=900)
            if r.returncode == 0 and _one(vdir, "low"):
                return _one(vdir, "low")
            log(f"low-res video attempt {attempt + 1} failed: {_err_tail(r)[:120]}")
        if (vdir / "hq.mp4").exists():
            log("low-res video unavailable: frames from the cached full-quality file")
            return vdir / "hq.mp4"
        log("low-res video unavailable: frames from thumbnail only")
        return None

    ex = ThreadPoolExecutor(1)
    fv = ex.submit(video)
    ex.shutdown(wait=False)
    r = _ytdlp(["--no-playlist", "--write-info-json", "-f", "139/ba[abr<=72]/wa/ba",
                "-o", str(vdir / "audio.%(ext)s"), url], timeout=900)
    if r.returncode != 0:
        fv.result()  # don't leave a download writing into a failed video's folder
        raise SourceError(f"audio download failed: {_err_tail(r)}")
    info = json.loads((vdir / "audio.info.json").read_text())
    (vdir / "audio.info.json").unlink(missing_ok=True)
    a = _one(vdir, "audio")
    if not a:
        fv.result()
        raise SourceError("audio download produced no file")
    return meta_from_info(info, "youtube", url), a, fv.result


def fetch_short(url: str, platform: str, vdir: Path, log: Callable[[str], None]) -> tuple[dict, Path, Path]:
    """TikTok / Instagram: full video via cobalt (yt-dlp fallback); kept as hq.mp4 (also the recast source)."""
    from ..download import fetch
    vdir.mkdir(parents=True, exist_ok=True)
    try:
        meta = fetch_meta(url, platform)
    except SourceError as e:
        log(f"metadata unavailable ({e}); continuing with the video only")
        meta = {"platform": platform, "id": "", "url": url, "title": "(untitled)", "duration": 0.0, "postedAt": None,
                "views": None, "likes": None, "comments": None, "description": "", "thumbnail": None, "channel": None,
                "handle": None, "followers": None, "language": None, "tags": [], "chapters": []}
    try:
        src, _title = fetch(url, vdir / "dl", log)
    except Exception as e:  # noqa: BLE001
        raise SourceError(f"download failed for {url}: {e}") from e
    hq = vdir / "hq.mp4"
    if src.suffix.lower() == ".mp4":
        shutil.move(str(src), hq)
    else:
        media.normalize(src, hq)
    shutil.rmtree(vdir / "dl", ignore_errors=True)
    pr = media.probe(hq)
    if not meta["duration"]:
        meta["duration"] = pr["duration"]
    audio = vdir / "audio.mp3"
    if pr.get("acodec"):
        media.extract_audio(hq, audio)
    else:
        audio = None
    return meta, audio, hq


def download_hq(url: str, out: Path, log: Callable[[str], None]) -> Path:
    """Best <=1080p video + good audio for the Recast source (full file; googlevideo refuses ranged ffmpeg reads)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / "hq_dl"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    log("yt-dlp: downloading full-quality source (<=1080p)")
    r = _ytdlp(["--no-playlist", "-f", "bv*[height<=1080]+ba[abr>=100]/bv*[height<=1080]+ba/b[height<=1080]/b",
                "-S", "res,+size", "--merge-output-format", "mp4", "-o", str(tmp / "hq.%(ext)s"), url], timeout=2400)
    got = _one(tmp, "hq")
    if r.returncode != 0 or not got:
        raise SourceError(f"full-quality download failed: {_err_tail(r)}")
    shutil.move(str(got), out)
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def save_thumbnail(meta: dict, out: Path, fallback_video: Path | None) -> Path | None:
    """Platform thumbnail as jpg (YouTube: maxres -> hq), else a frame of the video."""
    urls = []
    if meta["platform"] == "youtube" and meta.get("id"):
        urls += [f"https://i.ytimg.com/vi/{meta['id']}/maxresdefault.jpg", f"https://i.ytimg.com/vi/{meta['id']}/hqdefault.jpg"]
    if meta.get("thumbnail"):
        urls.append(meta["thumbnail"])
    for u in urls:
        try:
            r = httpx.get(u, timeout=15, follow_redirects=True)
            if r.status_code == 200 and len(r.content) > 3000:
                raw = out.with_suffix(".src")
                raw.write_bytes(r.content)
                media.run([FFMPEG, "-y", "-v", "error", "-i", str(raw), "-vf", "scale='min(960,iw)':-2", "-q:v", "3", str(out)])
                raw.unlink(missing_ok=True)
                return out
        except Exception:  # noqa: BLE001
            continue
    if fallback_video and fallback_video.exists():
        try:
            dur = media.probe(fallback_video)["duration"]
            return media.frame_at(fallback_video, min(3.0, dur / 3), out)
        except Exception:  # noqa: BLE001
            return None
    return None
