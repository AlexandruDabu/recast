"""Shared helpers for Discover: paths, env, subprocess (yt-dlp), 24h cache, text heuristics.
Keys come from .env.local (loaded by app.config) and are never printed."""
import json
import math
import os
import re
import subprocess
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .. import storage
from ..config import PROJECTS_DIR, ROOT, UVX

DISCOVER_DIR = PROJECTS_DIR / "_discover"
CACHE_DIR = DISCOVER_DIR / "_cache"
MEDIA_DIR = DISCOVER_DIR / "_media"
for _d in (DISCOVER_DIR, CACHE_DIR, MEDIA_DIR):
    _d.mkdir(parents=True, exist_ok=True)

CACHE_TTL = 24 * 3600
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MODEL_PLAN = "claude-opus-5-5"
MODEL_RANK = "claude-opus-5-5"
MODEL_WEB = "claude-sonnet-5-5"


def env(name: str) -> str:
    """Env var, re-reading .env.local so a key pasted after startup is picked up (value never logged)."""
    v = (os.getenv(name) or "").strip()
    if not v:
        from dotenv import dotenv_values
        v = (dotenv_values(ROOT / ".env.local").get(name) or "").strip()
    return v


def apify_token() -> str:
    return env("APIFY_TOKEN")


def youtube_key() -> str:
    return env("YOUTUBE_API_KEY")


def now_ts() -> float:
    return time.time()


def iso(ts: float | int | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, OSError, OverflowError):
        return None


def parse_iso(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def days_ago(ts: float | None) -> float | None:
    return None if ts is None else (now_ts() - ts) / 86400


# ---------------- cache (per account, 24h) ----------------

def _cache_path(key: str) -> Path:
    return CACHE_DIR / (re.sub(r"[^A-Za-z0-9_.\-@]", "_", key)[:120] + ".json")


def cache_get(key: str, ttl: int = CACHE_TTL):
    p = _cache_path(key)
    d = storage.read_json(p)
    if not d or now_ts() - d.get("_cachedAt", 0) > ttl:
        return None
    return d.get("value")


def cache_put(key: str, value) -> None:
    storage.write_json(_cache_path(key), {"_cachedAt": now_ts(), "value": value})


# ---------------- subprocess / http ----------------

def ytdlp_json(args: list[str], timeout: int = 60) -> dict | None:
    """Run `uvx yt-dlp ... -J` and return parsed JSON, or None on failure."""
    cmd = [UVX, "yt-dlp", "--js-runtimes", "node", "--no-warnings", "-J", *args]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError:
        return None


_http = None
_http_lock = threading.Lock()


def http() -> httpx.Client:
    global _http
    with _http_lock:
        if _http is None:
            _http = httpx.Client(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        return _http


def download(url: str, name: str) -> str | None:
    """Save a remote image under projects/_discover/_media/<name> (once). Returns the /files URL or None."""
    if not url:
        return None
    safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", name)[:100]
    path = MEDIA_DIR / safe
    if not path.exists() or path.stat().st_size == 0:
        try:
            r = http().get(url)
            if r.status_code != 200 or not r.content or not r.headers.get("content-type", "").startswith("image"):
                return None
            path.write_bytes(r.content)
        except httpx.HTTPError:
            return None
    return f"/files/_discover/_media/{safe}"


def small_image(path: Path, max_side: int = 384) -> Path:
    """Downscaled JPEG copy for vision calls (a 720x1280 TikTok cover costs ~1.2k tokens, 216x384 ~110)."""
    out = path.with_name(path.stem + f"_s{max_side}.jpg")
    if out.exists():
        return out
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((max_side, max_side))
        im.save(out, "JPEG", quality=80)
        return out
    except Exception:  # noqa: BLE001
        return path


def media_path(files_url: str | None) -> Path | None:
    if not files_url or not files_url.startswith("/files/_discover/_media/"):
        return None
    p = MEDIA_DIR / files_url.rsplit("/", 1)[-1]
    return p if p.exists() else None


# ---------------- numbers ----------------

def mean(xs) -> float | None:
    xs = [float(x) for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def rnd(x, nd: int = 0):
    if x is None:
        return None
    return round(x, nd) if nd else int(round(x))


def fmt_n(n) -> str:
    if n is None:
        return "n/a"
    n = float(n)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + suf
    return str(int(n))


def posts_metrics(posts: list[dict], ordered: bool = True) -> dict:
    """posts: [{views, likes, comments, ts, pinned?}] IN PROFILE ORDER (pins first) when ordered=True.
    Same rule as the deep scan (growth.stats.typical): pinned posts (flag, else listing order) and posts under 7 days
    are excluded; n >= 10 -> 10% trimmed mean, else median. `avgViews`/`avgLikes` are these typical values;
    engagement = likes / views over the posts kept for the typical views."""
    from ..growth import stats as S
    v, vbasis, kept = S.typical(posts, "views", ordered)
    lk, lbasis, _ = S.typical(posts, "likes", ordered)
    cm, _, _ = S.typical(posts, "comments", ordered)
    eng = None
    paired = [p for p in kept if p.get("views") and isinstance(p.get("likes"), (int, float))]
    if paired:
        eng = 100 * sum(p["likes"] for p in paired) / sum(p["views"] for p in paired)
    pins = {i for i, p in enumerate(posts) if p.get("pinned")} if any(isinstance(p.get("pinned"), bool) for p in posts) \
        else (S.pinned_by_order(posts) if ordered else set())
    dated = [p for i, p in enumerate(posts) if p.get("ts") and i not in pins]
    last = max((p["ts"] for p in dated), default=None)
    per30 = None
    if dated:
        ts = sorted((p["ts"] for p in dated), reverse=True)
        oldest_age = days_ago(ts[-1])
        if oldest_age is not None and oldest_age < 30 and len(ts) >= 5:
            per30 = len(ts) * 30 / max(oldest_age, 1)  # all sampled posts are inside 30 days: extrapolate
        else:
            per30 = sum(1 for t in ts if days_ago(t) <= 30)
    return {
        "avgViews": v, "avgLikes": lk, "avgComments": cm,
        "engagement": rnd(eng, 2) if eng is not None else None,
        "postsPer30d": rnd(per30, 1) if per30 is not None else None,
        "lastPostAt": iso(last), "sampled": max(vbasis["n"], lbasis["n"]),
        "viewsBasis": vbasis if vbasis["n"] else None,
    }


# ---------------- text heuristics ----------------

_STOP = {
    "ro": "si și in în de la cu am pe din care mai este sunt nu ce cel cea pentru sau noi asta ca ai fost un o lui ei ea "
          "acest aceasta cand când unde cum doar foarte tot toate fara fără iar dupa după despre prin incercat încercat "
          "facem fac mancare mâncare vs".split(),
    "en": "the and to of is my you for with this on we it how what i are was be your our at from best try trying "
          "vs".split(),
    "hu": "a az és egy hogy nem van is meg de csak már még ez mi".split(),
    "de": "der die das und ist ich nicht mit ein eine zu wir auf für".split(),
    "es": "el la los las y que de en un una es por con para".split(),
    "it": "il lo la gli le e che di un una per con non sono".split(),
    "fr": "le la les et des un une est pour avec que pas sur".split(),
}
_RO_CHARS = set("ăâîșțşţĂÂÎȘȚŞŢ")


def detect_lang(texts: list[str]) -> tuple[str | None, float]:
    """Cheap stopword vote over titles/descriptions. Returns (iso639-1, confidence 0-1)."""
    words = re.findall(r"[^\W\d_]+", " ".join(texts).lower())
    if len(words) < 12:
        return None, 0.0
    sets = {k: set(v) for k, v in _STOP.items()}
    scores = {k: sum(1 for w in words if w in s) for k, s in sets.items()}
    ro_chars = sum(1 for c in " ".join(texts) if c in _RO_CHARS)
    scores["ro"] += min(ro_chars, 40) * 0.5
    total = sum(scores.values())
    if total < 6:
        return None, 0.0
    best = max(scores, key=scores.get)
    return best, round(scores[best] / total, 2)


SPONSOR_PATTERNS = [
    # disclosure tags (RO + EN)
    r"#ad\b", r"#ads\b", r"#adv\b", r"#advertising\b", r"#sponsored\b", r"#sponsor\w*", r"#publicitate\b",
    r"#reclam[aă]\b", r"#paidpartnership\b", r"#partner(?:ship)?\b", r"#parten\w*", r"#colab\w*", r"#collab\w*",
    r"#gifted\b", r"#pr\b", r"#ambassador\b",
    # phrases
    r"\bsponsoriza\w*", r"\bsponsored by\b", r"\bpaid partnership\b", r"\bpublicitate\b",
    r"[îi]n colaborare cu\b", r"\bcolaborare (?:pl[aă]tit[aă]|cu)\b", r"[îi]n parteneriat cu\b",
    r"\bpartener(?:ul)? oficial\b", r"\bin partnership with\b", r"\bthanks to @\w", r"\bmul[țt]umim\b[^.\n]{0,40}\bsus[țt]in",
    # promo codes / affiliate
    r"\bcod(?:ul)?\s*(?:de reducere|promo(?:[țt]ional)?)?\s*[:\-]?\s*(?-i:[A-Z][A-Z0-9]{2,}\b)",
    r"\b(?:use )?(?:my )?code\s*[:\-]?\s*(?-i:[A-Z][A-Z0-9]{2,}\b)", r"\bdiscount code\b", r"\bcod(?:ul)? de reducere\b",
    r"\baffiliate link\b", r"\blink afiliat\b",
]
_SPONSOR_RE = re.compile("|".join(SPONSOR_PATTERNS), re.I)


def sponsor_signals(text: str) -> list[str]:
    """Return short evidence snippets for sponsor reads (#ad, promo codes, 'în colaborare cu' ...)."""
    out = []
    for m in _SPONSOR_RE.finditer(text or ""):
        a, b = max(0, m.start() - 40), min(len(text), m.end() + 50)
        out.append(re.sub(r"\s+", " ", text[a:b]).strip())
        if len(out) >= 3:
            break
    return out


def mentions(text: str) -> list[str]:
    return re.findall(r"(?<![\w.])@([A-Za-z0-9_][A-Za-z0-9_.]{1,29})", text or "")


def keyword_hits(text: str, words: list[str]) -> list[str]:
    t = (text or "").lower()
    return [w for w in words if w and re.search(r"(?<!\w)" + re.escape(w.lower()), t)]


def links_in(text: str, platform: str) -> list[str]:
    if platform == "tiktok":
        return re.findall(r"tiktok\.com/@([A-Za-z0-9_.]{2,24})", text or "")
    if platform == "instagram":
        return [h for h in re.findall(r"instagram\.com/([A-Za-z0-9_.]{2,30})", text or "")
                if h.lower() not in {"p", "reel", "reels", "explore", "stories", "accounts", "tv"}]
    return []


def most_common(items: list[str], min_count: int = 1) -> str | None:
    if not items:
        return None
    (val, n), = Counter(i.lower() for i in items).most_common(1)
    if n < min_count:
        return None
    return next(i for i in items if i.lower() == val)


def log10(x) -> float:
    return math.log10(max(1.0, float(x or 0)))
