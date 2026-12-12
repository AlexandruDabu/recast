"""Creator Fit Scanner (CONTRACT §5): profile/video URLs + brand brief -> ScanReport.

Per video (in parallel): fetch (yt-dlp audio + <=360p video, or cobalt for TikTok/IG) -> Scribe transcript ->
frames -> Sonnet "watch" (summary, sponsor segments with transcript timestamps, tone, safety). The per-video
result is brief-independent and cached in projects/_scans/_videos/<videoKey>/ so a re-scan only refreshes live
metrics (views) and re-runs the final Opus scoring against the new brief.
Honesty: numbers (views, followers, durations, timestamps) come from the platform / transcript, never from the
model. Pricing (`rate` = likely ask, `value` = worth to the brand) is computed in pricing.py from real followers +
typical settled views of the last ~30 posts (stats.typical_views); every benchmark is quoted as an assumption."""
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .. import jobs, llm, media, storage
from ..analyzer import transcribe as tr
from ..config import FFMPEG, MODEL_PLANNER, MODEL_VISION, PROJECTS_DIR
from . import pricing, sources, stats
from .sources import SourceError

SCANS = PROJECTS_DIR / "_scans"
VCACHE = SCANS / "_videos"
WATCH_V = 3               # bump to invalidate cached per-video analyses
MAX_AUDIO_S = 40 * 60     # transcribe at most the first 40 min (cost cap)
N_FRAMES = 10             # evenly spaced frames per video (+ up to 3 at sponsor-sounding lines)
MAX_VIDEOS = 12
PROFILE_POSTS = 30      # profile listing used for typical views + pricing (no downloads)

_scribe_sem = threading.Semaphore(4)
_watch_sem = threading.Semaphore(6)


def files_url(path: Path) -> str:
    return "/files/" + path.relative_to(PROJECTS_DIR).as_posix()


def mmss(t: float | None) -> str:
    if t is None:
        return "?"
    t = int(round(t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


# ---------------- per-video "watch" (Sonnet) ----------------

class WSponsor(BaseModel):
    brand: str = Field(description="external brand/company promoted, e.g. 'Lidl'")
    product: str = Field(description="short product/range name (max 4 words), '' if not named")
    start: float = Field(description="seconds: the [t] of the transcript line where the promotion starts; -1 if only in the description")
    end: float = Field(description="seconds: end of the last transcript line of the promotion; -1 if only in the description")
    kind: Literal["integrated read", "dedicated video", "product placement", "intro/outro mention"]
    disclosed: bool = Field(description="explicit sponsorship disclosure heard/seen (e.g. 'sponsorizat', 'partener', 'ad', paid-promotion label)")
    evidence: str = Field(description="short verbatim quote (original language) from the transcript or description")


class WSafety(BaseModel):
    t: float = Field(description="seconds (transcript line [t] or frame t); -1 if it applies to the whole video")
    category: Literal["language", "alcohol", "gambling", "drugs", "violence", "sexual", "politics", "dangerous", "controversy", "other"]
    severity: Literal["mild", "strong"]
    text: str = Field(description="what happens, English, factual, one short sentence")


class VideoWatch(BaseModel):
    summary: str = Field(description="one concrete line in English: what happens in this video")
    language: str = Field(description="ISO 639-1 of the speech, e.g. 'ro'")
    hosts: list[str] = Field(description="names of people on camera, only if their name is said in the transcript or shown on screen; else []")
    format: str = Field(description="e.g. 'reaction', 'top-10 list', 'vlog', 'challenge', 'documentary/storytelling'")
    topics: list[str] = Field(description="2-5 topic tags, English")
    tone: list[str] = Field(description="3-5 tone/style tags, English, e.g. 'comedic', 'high energy'")
    sponsors: list[WSponsor] = Field(description="paid promotions of EXTERNAL brands only; [] if none")
    selfPromo: list[str] = Field(description="the creator's own brands/events/merch/channels promoted, e.g. a festival they run")
    safety: list[WSafety] = Field(description="brand-safety observations; [] if none")
    familyFriendly: Literal["yes", "mostly", "no"]
    audienceCues: list[str] = Field(description="concrete hints about who watches (references, slang, topics), English")
    visualNotes: str = Field(description="set / production / on-screen products or logos, one or two sentences")


WATCH_SYSTEM = """You analyze ONE social video for a brand partnerships team. You get the platform metadata, the
full timestamped transcript (speech-to-text: may contain recognition errors) and ~12 frames with their timestamps.
Report only what this evidence shows. Never guess numbers.

Sponsors: only PAID promotions of external brands: a sponsor read, "partener"/"sponsorizat"/"in colaborare cu",
discount codes, "link in descriere", an app/shop/product pitched to the viewer, a paid-promotion label. Brands merely
discussed as part of the content (e.g. reviewing famous people, reacting to a trailer) are NOT sponsors. The
creator's own brands, events, merch or other channels go to selfPromo, not sponsors. For each sponsor, start/end
are copied from the [t] markers of the transcript lines where the promotion begins and ends (seconds). If the
sponsor appears only in the description, use -1/-1 and quote the description. One entry per CONTIGUOUS segment: an
intro mention ("this video is sponsored by X") and the later full read are two separate entries. Speech-to-text often
mishears brand names: if the frames or the description show the real brand (e.g. logo, packaging), use that name.
A closing "thanks again to my friends at X" ("multumesc inca o data") refers to the SAME sponsor as the earlier read:
if X differs from that brand and no frame/description supports X, it is a recognition error: use the earlier brand
and keep the raw words in the evidence quote.

Safety: what a cautious family brand would want to know: swearing/vulgar language, alcohol, gambling/betting,
drugs, violence, sexual content, politics, dangerous stunts, controversies. Cite the t of the line/frame. Mild
everyday slang is "mild". Do not pad: an empty list is a valid answer.

People: do not assume the channel owner is on camera. Name a host only when the transcript or the frames prove it
(they introduce themselves, someone addresses them, a name is shown); otherwise say "the host".

Write summary, tags and notes in English. Quotes stay in the original language."""


def _transcript_text(lines: list[dict], limit_chars: int = 90000) -> str:
    out, n = [], 0
    for ln in lines:
        s = f"[{ln['start']:.1f}] {ln['text']}"
        n += len(s) + 1
        if n > limit_chars:
            out.append("[... transcript truncated ...]")
            break
        out.append(s)
    return "\n".join(out) if out else "(no speech detected)"


def _meta_text(m: dict) -> str:
    rows = [
        f"platform: {m['platform']}",
        f"title: {m['title']}",
        f"channel: {m.get('channel') or '?'} ({m.get('handle') or '?'})",
        f"duration: {mmss(m['duration'])} ({m['duration']:.0f}s)",
        f"posted: {m.get('postedAt') or 'unknown'}",
        f"views: {m['views'] if m.get('views') is not None else 'not reported'}",
    ]
    if m.get("tags"):
        rows.append("tags: " + ", ".join(m["tags"][:15]))
    if m.get("chapters"):
        rows.append("chapters: " + "; ".join(f"{mmss(c['start'])} {c['title']}" for c in m["chapters"]))
    rows.append("description:\n" + (m.get("description") or "(empty)")[:2500])
    return "\n".join(rows)


def watch_video(meta: dict, lines: list[dict], frames: list[dict], vdir: Path) -> tuple[dict, dict]:
    content: list = [{"type": "text", "text": "METADATA\n" + _meta_text(meta)},
                     {"type": "text", "text": "TRANSCRIPT ([t] = start in seconds)\n" + _transcript_text(lines)}]
    for f in frames:
        content.append({"type": "text", "text": f"frame t={f['t']:.1f}s"})
        content.append(llm.image_block(vdir / f["file"]))
    content.append({"type": "text", "text": "Analyze this video now."})
    with _watch_sem:
        res, usage = llm.structured(MODEL_VISION, WATCH_SYSTEM, content, VideoWatch, effort="medium", max_tokens=8000)
    w = res.model_dump()
    dur = meta["duration"] or (lines[-1]["end"] if lines else 0)
    # sponsor segments: snap to real transcript lines (timestamps are never taken on faith)
    for s in w["sponsors"]:
        b = s["brand"].strip()
        if b and s["product"].lower().startswith(b.lower()):
            s["product"] = s["product"][len(b):].strip(" -:\u00b7")
        s["at"] = _snap(s["start"], s["end"], s["evidence"], lines)
        if s["at"] and s["at"]["end"] - s["at"]["start"] > 240:  # not one contiguous read: don't trust the span
            s["at"] = None
        s.pop("start"), s.pop("end")
    for o in w["safety"]:
        o["t"] = round(o["t"], 1) if 0 <= o["t"] <= dur + 1 else None
    w["language"] = (w["language"] or "").lower()[:2]
    for k in ("summary", "visualNotes", "format"):
        w[k] = w[k].strip().rstrip("}").strip()
    return w, usage


def _norm(s: str) -> str:
    return re.sub(r"[^\w ]+", "", re.sub(r"\s+", " ", s.lower())).strip()


def _snap(start: float, end: float, evidence: str, lines: list[dict]) -> dict | None:
    if lines and start >= 0 and end > start:
        ov = [ln for ln in lines if ln["end"] > start - 0.5 and ln["start"] < end + 0.5]
        if ov:
            return {"start": ov[0]["start"], "end": ov[-1]["end"]}
    q = _norm(evidence)[:60]
    if lines and len(q) >= 12:
        for ln in lines:
            if q[:30] in _norm(ln["text"]):
                return {"start": ln["start"], "end": ln["end"]}
    return None


_STRONG = re.compile(r"sponsor|partener|parteneriat|colaborare|reclam|\bcod(ul)?\b|reducere|discount", re.I)
_HINT = re.compile(
    r"sponsor|partener|parteneriat|colaborare|reclam|promo|\bcod(ul)?\b|reducere|discount|descriere|description|"
    r"aplica[tț]i|\bapp\b|descarc|download|comand|magazin|ofert|\blink\b|\bsite\b|%", re.I)


def _hint_times(lines: list[dict], k: int = 4) -> list[float]:
    """Extra frames where the speech sounds like a sponsor read (strong words first), spaced >= 20 s apart."""
    out: list[float] = []
    for rx in (_STRONG, _HINT):
        for ln in lines:
            if len(out) >= k:
                return sorted(out)
            if rx.search(ln["text"]):
                t = round((ln["start"] + ln["end"]) / 2, 1)
                if all(abs(t - o) > 20 for o in out):
                    out.append(t)
    return sorted(out)


def _grab(video: Path, t: float, out: Path) -> bool:
    try:
        media.run([FFMPEG, "-y", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1",
                   "-vf", "scale='if(gt(iw,ih),min(640,iw),-2)':'if(gt(iw,ih),-2,min(640,ih))'", "-q:v", "3", str(out)],
                  timeout=60)
        return out.exists() and out.stat().st_size > 500
    except Exception:  # noqa: BLE001
        return False


def _scribe(audio: Path, out: Path, log) -> dict:
    for attempt in range(4):
        with _scribe_sem:
            try:
                return tr.scribe(audio, out, lambda _l: None)
            except RuntimeError as e:
                if ("429" in str(e) or "HTTP 5" in str(e)) and attempt < 3:
                    log(f"scribe busy, retrying ({e})"[:120])
                    time.sleep(4 * (attempt + 1))
                    continue
                raise
    raise RuntimeError("scribe failed")


# ---------------- per-video pipeline ----------------

class Ctx:
    """Shared progress for the parallel per-video work (3 steps each: fetch, transcribe, watch)."""
    ORDER = ["fetch", "transcribe", "watch", "done"]

    def __init__(self, job: jobs.Job, n: int):
        self.job, self.n = job, max(1, n)
        self.lock = threading.Lock()
        self.phase_of: dict[str, str] = {}
        self.steps: dict[str, int] = {}
        self.usage = {"in": 0, "out": 0, "audioMin": 0.0}

    def log(self, line: str):
        with self.lock:
            self.job.log(line)

    def at(self, key: str, phase: str, steps: int):
        with self.lock:
            self.phase_of[key] = phase
            self.steps[key] = steps
            active = [p for p in self.phase_of.values() if p != "done"]
            stage = min(active, key=self.ORDER.index) if active else "score"
            self.job.progress(0.06 + 0.8 * min(1.0, sum(self.steps.values()) / (3 * max(self.n, len(self.steps)))), stage)

    def add_usage(self, u: dict | None = None, audio_s: float = 0):
        with self.lock:
            if u:
                self.usage["in"] += u.get("in", 0)
                self.usage["out"] += u.get("out", 0)
            self.usage["audioMin"] += audio_s / 60


def process_video(item: dict, ctx: Ctx) -> dict:
    """-> video record {key, meta, thumb, frames, watch, lines}. Cached per video key."""
    url, plat = item["url"], item["platform"]
    if not item.get("id"):
        m = sources.fetch_meta(url, plat)
        item["id"] = m["id"] or re.sub(r"\W", "", url)[-20:]
    key = sources.video_key(plat, item["id"])
    item["_key"] = key
    vdir = VCACHE / key
    rec = storage.read_json(vdir / "video.json")
    if rec and rec.get("_v") == WATCH_V and rec.get("watch"):
        try:  # live metrics are cheap to refresh; the analysis is brief-independent
            fresh = sources.fetch_meta(url, plat)
            for k in ("views", "likes", "comments", "followers", "title", "thumbnail"):
                if fresh.get(k) is not None:
                    rec["meta"][k] = fresh[k]
            storage.write_json(vdir / "video.json", rec)
        except SourceError as e:
            ctx.log(f"{key}: metrics refresh failed ({e}); using cached")
        ctx.log(f"{key}: cached analysis · {rec['meta']['title'][:60]}")
        ctx.at(key, "done", 3)
        return rec

    try:
        if rec and rec.get("meta") and (vdir / "transcript.json").exists() and \
                any(f["file"].startswith("frames/") for f in rec.get("frames") or []) and \
                all((vdir / f["file"]).exists() for f in rec["frames"]):
            return _rewatch(item, key, vdir, rec, ctx)
        return _process(item, key, vdir, ctx)
    except Exception:
        ctx.at(key, "done", 3)
        raise


def _rewatch(item: dict, key: str, vdir: Path, rec: dict, ctx: Ctx) -> dict:
    """Analysis version changed but media is cached: refresh metrics, reuse transcript + frames, re-run watch."""
    try:
        fresh = sources.fetch_meta(item["url"], item["platform"])
        for k in ("views", "likes", "comments", "followers", "title", "thumbnail", "description"):
            if fresh.get(k) is not None:
                rec["meta"][k] = fresh[k]
    except SourceError as e:
        ctx.log(f"{key}: metrics refresh failed ({e}); using cached")
    lines = tr.to_lines(storage.read_json(vdir / "transcript.json") or {})
    ctx.at(key, "watch", 2)
    watch, usage = watch_video(rec["meta"], lines, rec["frames"], vdir)
    ctx.add_usage(usage)
    sp = ", ".join(f"{s['brand']} @ {mmss(s['at']['start']) if s['at'] else 'description'}" for s in watch["sponsors"])
    ctx.log(f"{key}: re-watched (cached media): {watch['summary'][:80]}" + (f" | sponsor: {sp}" if sp else " | no sponsor"))
    rec.update(_v=WATCH_V, watch=watch, analyzedAt=storage.now_iso())
    storage.write_json(vdir / "video.json", rec)
    ctx.at(key, "done", 3)
    return rec


def _process(item: dict, key: str, vdir: Path, ctx: Ctx) -> dict:
    url, plat = item["url"], item["platform"]

    def log(line: str):
        ctx.log(f"{key}: {line}")

    ctx.at(key, "fetch", 0)
    if plat == "youtube":
        meta, audio, wait_low = sources.fetch_youtube(url, vdir, log)
    else:
        meta, audio, hq = sources.fetch_short(url, plat, vdir, log)
        wait_low = lambda: hq  # noqa: E731
    meta["id"] = meta.get("id") or item["id"]
    dur = meta["duration"]
    log(f"fetched '{meta['title'][:60]}' {mmss(dur)}"
        + (f", {meta['views']:,} views" if meta.get("views") is not None else ""))
    ctx.at(key, "transcribe", 1)

    lines: list[dict] = []
    if audio:  # transcribe while the low-res video is still downloading
        a = audio
        if dur > MAX_AUDIO_S:
            a = vdir / f"audio_cut{audio.suffix}"
            media.run([FFMPEG, "-y", "-v", "error", "-i", str(audio), "-t", str(MAX_AUDIO_S), "-c", "copy", str(a)])
            log(f"long video: transcribing the first {MAX_AUDIO_S // 60} min")
        raw = _scribe(a, vdir / "transcript.json", log)
        lines = tr.to_lines(raw)
        ctx.add_usage(audio_s=min(dur, MAX_AUDIO_S) if dur else 0)
        log(f"transcript: {len(tr.words_of(raw))} words, lang={raw.get('language_code')}")
    storage.write_json(vdir / "lines.json", lines)

    low = wait_low()
    if not dur and low:
        dur = meta["duration"] = media.probe(low)["duration"]
    thumb = sources.save_thumbnail(meta, vdir / "thumb.jpg", low)
    fdir = vdir / "frames"
    shutil.rmtree(fdir, ignore_errors=True)
    fdir.mkdir(parents=True)
    frames: list[dict] = []
    if low and dur:
        for i in range(N_FRAMES):
            t = round((i + 0.5) / N_FRAMES * dur, 1)
            if _grab(low, t, fdir / f"f{i:02d}.jpg"):
                frames.append({"t": t, "file": f"frames/f{i:02d}.jpg"})
        for j, t in enumerate(_hint_times(lines)):
            if _grab(low, t, fdir / f"h{j}.jpg"):
                frames.append({"t": t, "file": f"frames/h{j}.jpg"})
    elif thumb:
        frames.append({"t": 0.0, "file": "thumb.jpg"})
    frames.sort(key=lambda f: f["t"])
    ctx.at(key, "watch", 2)

    watch, usage = watch_video(meta, lines, frames, vdir)
    ctx.add_usage(usage)
    sp = ", ".join(f"{s['brand']} @ {mmss(s['at']['start']) if s['at'] else 'description'}" for s in watch["sponsors"])
    log(f"watched: {watch['summary'][:90]}" + (f" | sponsor: {sp}" if sp else " | no sponsor"))

    # keep frames, thumb, transcript; drop bulky analysis media (TikTok/IG hq.mp4 stays: it is the recast source)
    for p in list(vdir.glob("audio*")) + list(vdir.glob("low.*")):
        p.unlink(missing_ok=True)
    rec = {"_v": WATCH_V, "key": key, "meta": meta, "thumb": "thumb.jpg" if thumb else None,
           "frames": frames, "watch": watch, "analyzedAt": storage.now_iso()}
    storage.write_json(vdir / "video.json", rec)
    ctx.at(key, "done", 3)
    return rec


# ---------------- final scoring (Opus) ----------------

class SEvidence(BaseModel):
    text: str
    videoId: str = Field(description="id of the video this is about, '' if channel-wide")
    t: float = Field(description="seconds inside that video, copied from the evidence; -1 if none")


class SFlag(BaseModel):
    ok: bool = Field(description="true = check passed (safe), false = concern")
    text: str
    videoId: str = Field(description="video id of the evidence, '' if channel-wide")
    t: float = Field(description="seconds, copied from a safety/sponsor timestamp; -1 if none")


class SAudience(BaseModel):
    label: str
    value: float


class SVideoFit(BaseModel):
    videoId: str
    fit: int = Field(description="0-100 fit of this video for the brief")


class SRecast(BaseModel):
    videoId: str
    why: str = Field(description="why this sponsored video is worth re-sponsoring for the brand (one sentence)")


class ScoreOut(BaseModel):
    score: int = Field(description="0-100 overall creator fit for the brief")
    verdict: str = Field(description="one sentence")
    audience: list[SAudience] = Field(description="ESTIMATED audience age shares (3-4 buckets, sum 1.0)")
    audienceBasis: str = Field(description="what the estimate is based on (content cues), one sentence")
    style: list[str] = Field(description="3-6 tone/format tags")
    flags: list[SFlag] = Field(description="brand-safety checks for THIS brief (incl. each exclusion it names), with evidence")
    reasons: list[SEvidence] = Field(description="3-6 reasons for the score, each tied to a video when possible")
    videos: list[SVideoFit]
    recast: list[SRecast] = Field(description="ALL videos with a timestamped external sponsor segment, ranked best first (max 5)")


SCORE_SYSTEM = """You are a brand partnerships analyst. Score how well ONE creator fits a brand brief, using only the
per-video evidence provided (platform metrics are real; summaries/sponsors/safety come from transcripts + frames).

Rules:
- score: 0-100. 80+ = strong fit, 60-79 = workable with caveats, <60 = poor. Penalize hard exclusions in the brief.
- flags: one line per brand-safety check the brief cares about (each exclusion it names, e.g. gambling, alcohol), plus
  real concerns found (language, controversy, competitor sponsors). ok=true when the sampled videos are clean on that
  point (say "in N sampled videos"), ok=false with the videoId and t of the evidence when not. Never invent evidence.
- reasons: concrete, tied to videos (videoId + t when a moment proves it).
- audience: an ESTIMATE of age shares from content cues (format, topics, slang, references); be calibrated.
- recast: rank every video that has a timestamped external sponsor segment (max 5, best first). Recast swaps the
  sponsor inside that existing video, so "why" weighs the segment (category match, how isolated/clean the read is,
  product visibility, views) and states any caveat about the rest of the video in the same sentence.
- Prices are computed elsewhere: never estimate fees, rates or CPMs. Views of videos posted under 7 days ago are
  still climbing: judge reach from the profile's typical views, not from them.
- Write in English. Never state numbers that are not in the input."""


def _video_block(rec: dict) -> str:
    m, w = rec["meta"], rec["watch"]
    rows = [f"VIDEO {rec['key']} | \"{m['title']}\" | {mmss(m['duration'])} | posted {m.get('postedAt') or '?'} | "
            + (f"{m['views']:,} views" if m.get("views") is not None else "views not reported")
            + (" (under 7 days old: not settled)" if _fresh(m) else "")
            + f" | lang {w['language']} | hosts: {', '.join(w['hosts']) or '?'}",
            f"summary: {w['summary']}",
            f"format: {w['format']} | topics: {', '.join(w['topics'])} | tone: {', '.join(w['tone'])}"]
    sp = [f"{s['brand']}{' / ' + s['product'] if s['product'] else ''} ({s['kind']}, "
          + (f"t={s['at']['start']:.0f}-{s['at']['end']:.0f}s" if s["at"] else "description only")
          + f", {'disclosed' if s['disclosed'] else 'no disclosure'}): \"{s['evidence'][:140]}\"" for s in w["sponsors"]]
    rows.append("sponsors: " + ("; ".join(sp) if sp else "none"))
    if w["selfPromo"]:
        rows.append("self-promo: " + ", ".join(w["selfPromo"]))
    sf = [f"[t={o['t']:.0f}s] {o['category']}/{o['severity']}: {o['text']}" if o["t"] is not None
          else f"[whole video] {o['category']}/{o['severity']}: {o['text']}" for o in w["safety"]]
    rows.append("safety: " + ("; ".join(sf) if sf else "nothing notable"))
    rows.append(f"family friendly: {w['familyFriendly']} | audience cues: {'; '.join(w['audienceCues'])}")
    rows.append(f"visual: {w['visualNotes']}")
    return "\n".join(rows)


def _fresh(m: dict) -> bool:
    t = stats.post_ts({"postedAt": m.get("postedAt")})
    return t is not None and time.time() - t < stats.SETTLE_DAYS * 86400


def profile_target(channels: list[dict], recs: list[dict]) -> dict | None:
    """The profile whose listing prices the creator: the first profile URL, else the scanned videos' main account."""
    for c in channels:
        if c.get("_c"):
            return c["_c"]
    acc = [(r["meta"]["platform"], r["meta"].get("handle")) for r in recs if r["meta"].get("handle")]
    if not acc:
        return None
    plat, h = max(set(acc), key=acc.count)
    h = "@" + h.lstrip("@")
    if plat == "youtube":
        return {"platform": plat, "kind": "profile", "handle": h, "url": f"https://www.youtube.com/{h}/videos"}
    if plat == "tiktok":
        return {"platform": plat, "kind": "profile", "handle": h, "url": f"https://www.tiktok.com/{h}"}
    return {"platform": plat, "kind": "profile", "handle": h, "url": f"https://www.instagram.com/{h.lstrip('@')}/"}


def typical_from(prof: dict | None, recs: list[dict]) -> tuple[int | None, dict, str]:
    """Typical settled views: the profile listing (last ~30 posts) when it worked, else the deep-scanned videos."""
    if prof and prof.get("posts"):
        v, b, _ = stats.typical_views(prof["posts"])
        if v is not None:
            return v, b, f"from the last {len(prof['posts'])} posts ({prof['source']})"
    posts = [{"views": r["meta"].get("views"), "postedAt": r["meta"].get("postedAt"), "pinned": False} for r in recs]
    v, b, _ = stats.typical_views(posts, ordered=False)
    why = (prof or {}).get("error") or "profile listing unavailable"
    return v, b, f"from only the {len(recs)} deep-scanned videos ({why})"


def score(scan_id: str, brief: str, recs: list[dict], channels: list[dict], log,
          prof: dict | None = None) -> tuple[dict, dict]:
    plats = sorted({r["meta"]["platform"] for r in recs})
    handles = [c["handle"] for c in channels if c.get("handle")] + [r["meta"]["handle"] for r in recs if r["meta"].get("handle")]
    handle = max(set(handles), key=handles.count) if handles else "unknown"
    names = [c["name"] for c in channels if c.get("name")] + [r["meta"]["channel"] for r in recs if r["meta"].get("channel")]
    name = max(set(names), key=names.count) if names else None
    followers = (prof or {}).get("followers")
    if followers is None:
        followers = next((c["followers"] for c in channels if c.get("followers") is not None), None)
    if followers is None:
        followers = next((r["meta"]["followers"] for r in recs if r["meta"].get("followers") is not None), None)
    typ, vbasis, vfrom = typical_from(prof, recs)

    head = [f"BRIEF: {brief}", f"CREATOR: {name or '?'} ({handle}) on {', '.join(plats)}"
            + (f", {followers:,} followers" if followers is not None else ", followers not reported"),
            f"TYPICAL VIEWS: {typ:,} ({stats.describe(vbasis)} {vfrom})" if typ is not None else "TYPICAL VIEWS: unknown",
            f"DEEP-SCANNED: {len(recs)} videos below"]
    content = "\n".join(head) + "\n\n" + "\n\n".join(_video_block(r) for r in recs)
    out, usage = llm.structured(MODEL_PLANNER, SCORE_SYSTEM, content, ScoreOut, effort="high", max_tokens=12000)
    log(f"score: {out.score}/100 ({usage['model']}, {usage['in']}+{usage['out']} tok)")

    by_id = {r["key"]: r for r in recs}

    def ref(vid: str, t: float) -> dict:
        d: dict = {}
        if vid in by_id:
            d["videoId"] = vid
            if t is not None and 0 <= t <= (by_id[vid]["meta"]["duration"] or 1e9):
                d["t"] = round(float(t), 1)
        return d

    fits = {v.videoId: max(0, min(100, int(v.fit))) for v in out.videos}
    videos = []
    for r in recs:
        m, w = r["meta"], r["watch"]
        ext = w["sponsors"]
        timed = sorted((s for s in ext if s["at"]), key=lambda s: (s["kind"] not in ("integrated read", "dedicated video"),
                                                                    s["at"]["start"]))
        seg = timed[0]["at"] if timed else None
        main = timed[0] if timed else (ext[0] if ext else None)
        prod = (main or {}).get("product") or ""
        if main and prod.lower().startswith(main["brand"].lower()):
            prod = prod[len(main["brand"]):].strip(" -:\u00b7")
        videos.append({
            "id": r["key"], "url": m["url"], "title": m["title"],
            "poster": files_url(VCACHE / r["key"] / r["thumb"]) if r.get("thumb") else None,
            "duration": m["duration"], "postedAt": m.get("postedAt"), "views": m.get("views"),
            "sponsor": (main["brand"] + (f" · {prod}" if prod and len(prod) <= 28 else ""))
            if main else None,
            "summary": w["summary"], "fit": fits.get(r["key"], 0),
            # additive extras
            "sponsorAt": seg, "likes": m.get("likes"), "comments": m.get("comments"),
            "sponsorSegments": [{"brand": s["brand"], "kind": s["kind"], **s["at"]} for s in timed],
            "language": w["language"], "hosts": w["hosts"], "platform": m["platform"],
        })
    past: list[str] = []
    for r in recs:
        for s in r["watch"]["sponsors"]:
            if s["brand"].strip().lower() not in {p.lower() for p in past}:
                past.append(s["brand"].strip())
    recastable = {v["id"] for v in videos if v["sponsorAt"]}
    recast = [{"videoId": x.videoId, "why": x.why} for x in out.recast if x.videoId in recastable]

    total = sum(max(0.0, a.value) for a in out.audience) or 1.0
    audience = [{"label": a.label, "value": round(max(0.0, a.value) / total, 2)} for a in out.audience]
    langs = [r["watch"]["language"] for r in recs if r["watch"]["language"]]

    # brand-deal history: sponsored videos in the deep scan + disclosed (#ad, ...) posts in the profile listing
    scanned_ids = {str(r["meta"].get("id")) for r in recs}
    n_scan = sum(1 for r in recs if r["watch"]["sponsors"])
    n_list = pricing.sponsored_in_listing([p for p in (prof or {}).get("posts") or [] if str(p["id"]) not in scanned_ids])
    sponsored = n_scan + n_list
    snote = ", ".join(x for x in ((f"{n_scan} in the deep scan ({', '.join(past[:4])})" if n_scan else ""),
                                  (f"{n_list} more with a paid-partnership disclosure in the profile listing" if n_list else "")) if x)
    language = max(set(langs), key=langs.count) if langs else ""
    plat = (prof or {}).get("platform") or (plats[0] if len(plats) == 1 else max(plats, key=lambda p: sum(
        1 for r in recs if r["meta"]["platform"] == p)))
    fnote = (prof or {}).get("followersNote") or ("no profile listing" if not prof else None)
    priced = pricing.price(plat, followers, typ, vbasis, vfrom, sponsored, snote, language, brief, fnote)
    rate, value = priced["rate"], priced["value"]
    log(f"pricing: typical views {typ if typ is None else f'{typ:,}'} ({stats.describe(vbasis)}) · followers "
        f"{followers if followers is None else f'{followers:,}'} · tier {priced['rateInputs']['tier']} · "
        f"ask {rate and (rate['low'], rate['high'])} · value {value and (value['low'], value['high'])}")

    report = {
        "id": scan_id,
        "handle": handle,
        "platform": plats[0] if len(plats) == 1 else "mixed",
        "name": name,
        "followers": followers,
        "brief": brief,
        "score": max(0, min(100, int(out.score))),
        "verdict": out.verdict,
        "language": language,
        "audience": audience,
        "audienceBasis": out.audienceBasis,
        "style": out.style[:6],
        "flags": [{"ok": f.ok, "text": f.text, **ref(f.videoId, f.t)} for f in out.flags],
        "reasons": [{"text": x.text, **ref(x.videoId, x.t)} for x in out.reasons],
        "pastSponsors": past,
        "videos": videos,
        "recast": recast,
        "rate": rate,                      # likely market ask per integration
        "value": value,                    # what the views are worth to the brand
        "rateInputs": priced["rateInputs"],
        "medianViews": vbasis.get("median"),   # settled median (pins / <7-day posts excluded)
        "typicalViews": typ,                   # the views number used for pricing (see rateInputs.viewsBasis)
    }
    return report, usage


# ---------------- job ----------------

def report_path(scan_id: str) -> Path:
    return SCANS / storage.safe_id(scan_id) / "report.json"


def load_report(scan_id: str) -> dict | None:
    try:
        return storage.read_json(report_path(scan_id))
    except KeyError:
        return None


def list_reports() -> list[dict]:
    out = []
    if SCANS.exists():
        for d in SCANS.iterdir():
            if d.is_dir() and not d.name.startswith("_"):
                r = storage.read_json(d / "report.json")
                if r and r.get("status") == "done":
                    out.append(r)
    out.sort(key=lambda r: r.get("createdAt", ""), reverse=True)
    return out


def on_error(scan_id: str):
    def _on_error(_job: jobs.Job, msg: str):
        r = load_report(scan_id) or {"id": scan_id}
        r.update(status="error", error=msg[:500])
        storage.write_json(report_path(scan_id), r)
    return _on_error


def start(urls: list[str], brief: str, max_videos: int = 6) -> dict:
    """Validate synchronously (bad URLs -> SourceError -> 400), then run the scan in a detached worker process."""
    from .worker import spawn
    urls = [u.strip() for u in urls if u and u.strip()]
    for u in urls:
        sources.classify(u)
    scan_id = storage.new_id("s")
    max_videos = max(1, min(MAX_VIDEOS, int(max_videos or 6)))
    job = jobs.Job("scan", "_scans")
    job.data["scanId"] = scan_id
    job.save()
    storage.write_json(report_path(scan_id), {"id": scan_id, "createdAt": storage.now_iso(), "status": "running",
                                              "jobId": job.id, "brief": brief, "urls": urls, "maxVideos": max_videos})
    spawn(job, "scan", {"scanId": scan_id, "urls": urls, "brief": brief, "maxVideos": max_videos})
    return {"scanId": scan_id, "job": job.public()}


def run(job: jobs.Job, scan_id: str, urls: list[str], brief: str, max_videos: int) -> dict:
    t0 = time.time()
    job.progress(0.01, "resolve", f"resolving {len(urls)} URL(s)")
    items: list[dict] = []
    spares: list[dict] = []
    channels: list[dict] = []
    for raw in urls:
        try:
            c = sources.classify(raw)
            if c["kind"] == "profile":
                info, vids = sources.list_profile(c, max_videos, spare=4)
                info["_c"] = c
                channels.append(info)
                items += vids[:max_videos]
                spares += vids[max_videos:]  # backups: TikTok photo posts can't be deep-scanned
                job.log(f"{info['handle']}: {len(vids)} latest videos"
                        + (f" · {info['followers']:,} followers" if info.get("followers") is not None else ""))
            else:
                items.append({"platform": c["platform"], "id": c.get("id"), "url": c["url"]})
        except SourceError as e:
            raise jobs.JobFailed(str(e)) from e
    seen, uniq = set(), []
    for it in items:
        k = (it["platform"], it.get("id") or it["url"])
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    items = uniq[:MAX_VIDEOS]
    job.progress(0.05, "fetch", f"{len(items)} video(s) to scan")

    ctx = Ctx(job, len(items))
    recs: dict[int, dict] = {}
    failed: list[str] = []
    pool = ThreadPoolExecutor(1, thread_name_prefix="profile")  # pricing stats: last ~30 posts + followers
    fprof = pool.submit(sources.profile_stats, channels[0]["_c"], PROFILE_POSTS) if channels else None
    with ThreadPoolExecutor(max_workers=min(8, len(items)), thread_name_prefix="scan") as ex:
        futs = {ex.submit(process_video, it, ctx): i for i, it in enumerate(items)}
        while futs:
            f = next(as_completed(futs))
            i = futs.pop(f)
            try:
                recs[i] = f.result()
            except Exception as e:  # noqa: BLE001
                failed.append(items[i]["url"])
                ctx.log(f"skipped {items[i]['url']}: {type(e).__name__}: {str(e)[:200]}")
                ctx.at(items[i].get("_key") or f"x{i}", "done", 3)
                if spares:  # keep the deep scan at maxVideos: take the next listed post
                    items.append(spares.pop(0))
                    ctx.log(f"backfill: next listed post {items[-1]['url']}")
                    futs[ex.submit(process_video, items[-1], ctx)] = len(items) - 1
    ordered = [recs[i] for i in sorted(recs)]
    if not ordered:
        raise jobs.JobFailed("could not fetch any of the videos. " + sources.PASTE_HINT)

    target = profile_target(channels, ordered)
    prof = fprof.result() if fprof else (sources.profile_stats(target, PROFILE_POSTS) if target else None)
    pool.shutdown(wait=False)
    if prof:
        job.log(f"profile stats: {len(prof['posts'])} posts listed ({prof['source']}) · followers "
                + (f"{prof['followers']:,}" if prof.get("followers") is not None else f"unavailable: {prof.get('followersNote')}")
                + (f" · {prof['error']}" if prof.get("error") else ""))
    job.progress(0.88, "score", f"Opus: scoring {len(ordered)} videos against the brief")
    report, usage = score(scan_id, brief, ordered, channels, job.log, prof)
    ctx.add_usage(usage)
    base = load_report(scan_id) or {}
    report = {**report, "createdAt": base.get("createdAt") or storage.now_iso(), "status": "done", "jobId": job.id,
              "urls": urls, "maxVideos": max_videos, "skipped": failed,
              "stats": {"videos": len(ordered), "seconds": round(time.time() - t0, 1),
                        "audioMinutes": round(ctx.usage["audioMin"], 1),
                        "tokensIn": ctx.usage["in"], "tokensOut": ctx.usage["out"]}}
    storage.write_json(report_path(scan_id), report)
    job.log(f"report ready: {report['handle']} {report['score']}/100 · {len(report['recast'])} recast candidate(s)")
    return {"scanId": scan_id}
