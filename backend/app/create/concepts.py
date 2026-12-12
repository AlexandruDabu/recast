"""Concepts for Create (Claude Opus, no fal spend): N short-video ideas across formats for one song, with the hook
line, captions timed to the lyrics/beat, shots with prompts, a FICTIONAL persona and an estimated cost (computed here
from fal prices, never by the model)."""
import json

from pydantic import BaseModel, Field

from .. import llm, storage
from ..config import MODEL_PLANNER, PROJECTS_DIR
from . import spend, store

FORMATS = ("pov-lyric", "reaction", "singing-ugc", "mv-teaser", "recast", "skit", "chaos-hook", "caught-dancing")
FUN = ("skit", "chaos-hook", "caught-dancing")
VEO_FAST_T2V = "fal-ai/veo3.1/fast"
VEO_LITE_T2V = "fal-ai/veo3.1/lite"
VEO_LITE_I2V = "fal-ai/veo3.1/lite/image-to-video"
VEO_FAST_I2V = "fal-ai/veo3.1/fast/image-to-video"
NANO = "fal-ai/nano-banana-pro"
OMNI = "bytedance/omnihuman/v2"
KLING_I2V = "kling/v4/image-to-video"  # round 10: real-speed motion; $0.157/s at 720p ($0.235 at 1080p)
KLING_RES = "720p"  # the pricing API price is the 720p rate: do not change without changing the estimate
CHAOS2_SEC = 8     # chaos-hook v2: ONE generated shot; the freeze is cut from it
NANO_EDIT = "fal-ai/nano-banana-pro/edit"
VEO_FLF = "fal-ai/veo3.1/first-last-frame-to-video"  # standard Veo 3.1: $0.20/s without audio (API lists $0.40 = with audio)
VEO_STD_NOAUDIO = 0.20
VEO_STD_I2V = "fal-ai/veo3.1/image-to-video"  # standard, 1080p, $0.20/s without audio
CUT_SEC = 6       # cut-drop: each shot is generated at 6 s (Veo: 4/6/8) and trimmed in the edit
REVEAL_SEC = 8    # reveal: one first->last-frame shot; the drop lands on the frame where the light opens up
TALK_SEC = 4.0  # reaction: the persona's spoken line before the drop
SKIT_SETUP = 6.0  # skit: the setup (its own SFX, no song) before the song drops
CHAOS_SEC = 6.0   # chaos-hook: the generated chaos shot (cut one frame before the impact)
FREEZE_SEC = 0.8  # chaos-hook: freeze-frame held on the drop
RADIO_SEC = 4.0   # caught-dancing: song quietly "on the radio" before the chorus hits


class Cap(BaseModel):
    start: float = Field(description="seconds from the clip start")
    end: float
    text: str = Field(description="max 7 words")


class Shot(BaseModel):
    start: float = Field(description="seconds from the clip start")
    end: float
    prompt: str = Field(description="video prompt, English, concrete: subject, action, camera, light; no on-screen text")


class Persona(BaseModel):
    look: str = Field(description="fictional person: age range, style, hair, clothes; ordinary, not a celebrity")
    setting: str
    voice: str = Field(default="", description="voice + the exact short line they say (reaction), else empty")


class C(BaseModel):
    format: str = Field(description="one of: pov-lyric, reaction, singing-ugc, mv-teaser, skit, chaos-hook, caught-dancing")
    title: str
    hookLine: str = Field(description="on-screen text in the first second (often 'POV: ...'), song language or English")
    clipStart: float = Field(description="start of the song part used, seconds in the song")
    clipEnd: float
    captions: list[Cap]
    persona: Persona | None = None
    spokenLine: str = Field(default="", description="reaction only: the persona's short line before the drop")
    shots: list[Shot]
    why: str = Field(description="one sentence: why this format fits this audience")


class Out(BaseModel):
    concepts: list[C]


SYSTEM = """You are a short-form music marketer (TikTok / Instagram Reels) planning automated UGC-style videos that
push an artist's song. Each video is 9:16, 10-20 s, the song is the soundtrack (except a reaction's spoken intro).

Formats you can use (respect the timing rules exactly):
- pov-lyric: a "POV:" relatable situation told by 3-4 AI-generated phone-footage shots cut on the beat over the hook,
  with the lyrics burned in as captions. Video length = clip length (12-16 s). Shots are contiguous from 0 to the clip
  length and each shot is at most 4.0 s; cut points must sit on the given bar times. Shot prompts: vertical phone
  footage, natural light, real-life places, emotion that matches the lyric; people only as anonymous FICTIONAL
  extras (backs, hands, silhouettes, or ordinary strangers), never a musician, never the artist, no text, no logos.
- reaction: a fictional persona films themselves (selfie, phone in hand) and says ONE short line (<= 8 words, the
  song's language) for the first 4.0 s, then the song drops at a strong moment and they react/vibe to it. Shot 1 =
  0-4 s (talking), shot 2 = 4 s to the end (reacting, no talking). clip = the song part that plays AFTER the drop,
  so clipEnd - clipStart = 8 s exactly (video = 12 s). Captions are relative to the VIDEO start (0 = first frame).
- singing-ugc: a fictional persona lip-syncs the hook to camera (one continuous selfie shot), 10-14 s; captions =
  lyrics.
- mv-teaser: 3-5 cinematic shots cut on the beat, like a music-video teaser (no artist likeness), 12-16 s.
FUN formats (funny even when the song is not; the song is the payoff):
- skit: a mini-story where the song is the punchline. Shot 1 = setup, 0-6.0 s, one continuous take of a fictional
  persona (desk, kitchen, car...) failing at something, with its own sound effects (NO song, no speech): the joke is
  told by 2-3 on-screen captions in that time. At 6.0 s the song drops (the character gives up / presses play) and
  shot 2 (6.0 s to the end, up to 8 s more) shows the payoff (e.g. someone melting). clipStart = the beat where the
  hook's first sung line starts (the song starts exactly there, at 6.0 s of the video).
- chaos-hook: "fail, then drop". Shot 1 = a chaotic physical fail with its own SFX (about 4-5 s used, generated 6 s:
  e.g. a cat zooming around and knocking a TV off its stand); the video FREEZES one frame before the impact (zoom,
  flash, grain) and the song's strongest downbeat lands exactly on the freeze. Shot 2 = the calm/innocent aftermath
  (up to 8 s, e.g. the same cat on the couch head-bobbing) with lyric captions on the beat. clipStart = the most
  upbeat downbeat (a chorus or drop start). For chaos-hook give lyric caption times relative to the DROP (0 = the
  freeze); the hookLine shows from the first frame.
- caught-dancing: relatable "caught dancing" UGC. Shot 1 (0-4.0 s, calm): someone doing a chore while the song plays
  quietly from a radio/speaker in the room. At 4.0 s the chorus hits full volume and shot 2 (4.0-12.0 s, one take
  continuing from shot 1) they dance, someone walks in, they freeze and pretend nothing happened. clipStart = the beat
  where the chorus hits (the video starts 4 s before it).
FUN rules: on-screen text in natural, spoken Romanian as a Romanian 20-year-old would actually write it on TikTok
(slang, lowercase ok, no calques, no translated-sounding lines, clean humour); one clear joke per video; physical
comedy described concretely in the shot prompts (who does what, when, camera static or handheld).

Rules:
- Personas are FICTIONAL ordinary people (describe them), never resembling the artist, any celebrity or a real
  person; no names of real people.
- Captions: TikTok style, max 7 words each, 1.2-3 s each, no overlaps; lyric captions use the real lyric words at
  the times they are sung (relative times are given); the first caption is the hook line at 0.0 s.
- Use the hook unless a different part clearly fits a concept better. Clip boundaries should be on bar times.
- Fit the audience: what they post, how they talk, the formats that work for them. Be specific, not generic.
- Vary the concepts: different situations / personas / angles."""


def _audience(scan_ids: list[str], discover_id: str | None, brief: str) -> tuple[str, str]:
    parts, summary = [], []
    for sid in scan_ids or []:
        r = storage.read_json(PROJECTS_DIR / "_scans" / sid / "report.json")
        if r:
            parts.append(json.dumps({k: r.get(k) for k in ("handle", "platform", "followers", "language", "audience",
                                                             "style", "verdict", "reasons")}, ensure_ascii=False)[:1500])
            summary.append(f"@{r.get('handle')} ({r.get('platform')})")
    if discover_id:
        d = storage.read_json(PROJECTS_DIR / "_discover" / f"{discover_id}.json")
        if d:
            cr = [{k: c.get(k) for k in ("handle", "platform", "followers", "language", "audienceEst", "tags",
                                          "styleFit", "why")} for c in (d.get("creators") or [])[:8]]
            parts.append("DISCOVER QUERY: " + json.dumps(d.get("query"), ensure_ascii=False)[:600])
            parts.append("MATCHED CREATORS: " + json.dumps(cr, ensure_ascii=False)[:3500])
            summary.append(f"discover {discover_id}: {len(d.get('creators') or [])} creators")
    if not parts:
        return f"(no scan/discover data: infer the audience from the song and the brief: {brief or 'none'})", \
            "inferred from the song and brief"
    return "\n".join(parts), "; ".join(summary)


def _snap(t: float, grid: list[float], tol: float = 0.12) -> float:
    if not grid:
        return round(t, 2)
    g = min(grid, key=lambda b: abs(b - t))
    return round(g if abs(g - t) <= tol else t, 2)


def est_cost(c: dict) -> float:
    f = c["format"]
    L = c["clip"]["end"] - c["clip"]["start"]
    if f == "skit":
        return round(spend.estimate(NANO, 1) + spend.estimate(VEO_FAST_I2V, spend.veo_seconds(SKIT_SETUP))
                     + spend.estimate(VEO_LITE_T2V, spend.veo_seconds(L)), 2)
    if f == "moment":
        return round(spend.estimate(NANO, 1) + VEO_STD_NOAUDIO * 8, 2)
    if f == "talk-drop":
        return round(spend.estimate(NANO, 1) + spend.estimate(NANO_EDIT, 1) + spend.estimate(VEO_STD_I2V, 8)
                     + VEO_STD_NOAUDIO * 4, 2)
    if f == "cut-drop":
        return round(spend.estimate(NANO, 1) + spend.estimate(NANO_EDIT, 1)
                     + sum(VEO_STD_NOAUDIO * int(x.get("secs", CUT_SEC)) for x in c["shots"][:2]), 2)
    if f == "reveal":
        return round(spend.estimate(NANO, 1) + spend.estimate(NANO_EDIT, 1) + VEO_STD_NOAUDIO * REVEAL_SEC, 2)
    if f == "chaos-hook" and c.get("v") == 2:
        return round(spend.estimate(NANO, 1) + spend.estimate(KLING_I2V, CHAOS2_SEC), 2)
    if f == "chaos-hook":
        return round(spend.estimate(VEO_FAST_T2V, spend.veo_seconds(CHAOS_SEC))
                     + spend.estimate(VEO_LITE_T2V, spend.veo_seconds(L - FREEZE_SEC)), 2)
    if f == "caught-dancing":
        return round(spend.estimate(NANO, 1) + spend.estimate(VEO_LITE_I2V, spend.veo_seconds(RADIO_SEC))
                     + spend.estimate(VEO_FAST_I2V, spend.veo_seconds(L - RADIO_SEC)), 2)
    if f in ("pov-lyric", "mv-teaser"):
        return round(sum(spend.estimate(VEO_LITE_T2V, spend.veo_seconds(s["end"] - s["start"])) for s in c["shots"]), 2)
    if f == "reaction":
        return round(spend.estimate(NANO, 1) + spend.estimate(VEO_FAST_I2V, spend.veo_seconds(TALK_SEC))
                     + spend.estimate(VEO_LITE_I2V, spend.veo_seconds(L)), 2)
    if f == "singing-ugc":
        return round(spend.estimate(NANO, 1) + spend.estimate(OMNI, spend.ceil_s(L)), 2)
    return 0.0


def lyric_caps(song: dict, cs: float, ce: float, offset: float, beats: list[float]) -> list[dict]:
    """Captions straight from the timed lyrics of [cs, ce] (video time = song time - cs + offset), max 7 words each,
    starts snapped to the beat (+-0.12 s). The model writes the jokes; the lyrics come from the transcript."""
    import re
    out = []
    lines = [l for l in song.get("lyrics") or [] if l["end"] > cs + 0.15 and l["start"] < ce - 0.3]
    rel_beats = [b - cs + offset for b in beats if cs <= b <= ce]
    for i, l in enumerate(lines):
        words = re.sub(r"[.,;]+$", "", l["text"].strip()).split()
        a, b = max(l["start"], cs), min(l["end"] + 0.3, ce, lines[i + 1]["start"] if i + 1 < len(lines) else ce)
        chunks = [words] if len(words) <= 7 else [words[: (len(words) + 1) // 2], words[(len(words) + 1) // 2:]]
        span = (b - a) / len(chunks)
        for j, ws in enumerate(chunks):
            s0 = _snap(a + j * span - cs + offset, rel_beats)
            out.append({"start": round(max(offset, s0), 2), "end": round(a + (j + 1) * span - cs + offset, 2),
                        "text": " ".join(ws)})
    return [k for k in out if k["end"] - k["start"] >= 0.5]


def _clean_fun(song: dict, c: C, bars: list[float], beats: list[float]) -> dict:
    """skit / chaos-hook / caught-dancing: fixed structure; clipStart (the drop) snapped to the nearest beat."""
    drop = min(beats, key=lambda b: abs(b - c.clipStart)) if beats else c.clipStart
    fmt = c.format
    if fmt == "skit":
        cs = drop
        ce = max([b for b in beats if cs + 6.0 <= b <= cs + 8.0] or [cs + 8.0])
        off, video_len = SKIT_SETUP, SKIT_SETUP + (ce - cs)
        shots = [{"start": 0.0, "end": SKIT_SETUP, "prompt": c.shots[0].prompt if c.shots else "", "model": VEO_FAST_I2V},
                 {"start": SKIT_SETUP, "end": round(video_len, 2),
                  "prompt": c.shots[1].prompt if len(c.shots) > 1 else "", "model": VEO_LITE_T2V}]
    elif fmt == "chaos-hook":
        cs = drop
        ce = cs + FREEZE_SEC + 8.0
        off, video_len = 0.0, ce - cs  # captions relative to the drop; the renderer shifts them by the freeze time
        shots = [{"start": 0.0, "end": CHAOS_SEC, "prompt": c.shots[0].prompt if c.shots else "", "model": VEO_FAST_T2V},
                 {"start": CHAOS_SEC, "end": CHAOS_SEC + 8.0, "prompt": c.shots[1].prompt if len(c.shots) > 1 else "",
                  "model": VEO_LITE_T2V}]
    else:  # caught-dancing
        cs, ce = drop - RADIO_SEC, drop + 8.0
        off, video_len = 0.0, 12.0
        shots = [{"start": 0.0, "end": RADIO_SEC, "prompt": c.shots[0].prompt if c.shots else "", "model": VEO_LITE_I2V},
                 {"start": RADIO_SEC, "end": 12.0, "prompt": c.shots[1].prompt if len(c.shots) > 1 else "",
                  "model": VEO_FAST_I2V}]
    out = {"id": storage.new_id("c"), "format": fmt, "title": c.title, "hookLine": c.hookLine,
           "captions": fun_caps(song, fmt, c.hookLine, [k.model_dump() for k in c.captions], cs, ce, beats),
           "clip": {"start": round(cs, 2), "end": round(ce, 2)}, "shots": shots, "why": c.why, "drop": round(drop, 3),
           "persona": {"look": c.persona.look, "setting": c.persona.setting, "voice": c.persona.voice}
           if c.persona else None}
    out["estCost"] = est_cost(out)
    return out


def fun_caps(song: dict, fmt: str, hook: str, model_caps: list[dict], cs: float, ce: float,
             beats: list[float]) -> list[dict]:
    """Fun formats: the model's joke captions BEFORE the song (skit setup) + the real lyrics after it.
    chaos-hook captions are relative to the drop (the renderer shifts them to the freeze)."""
    song_at = {"skit": SKIT_SETUP, "caught-dancing": RADIO_SEC, "chaos-hook": 0.0}[fmt]
    pre = [k for k in sorted(model_caps, key=lambda k: k["start"]) if k["start"] < song_at - 0.2
           and k["text"].strip().lower() != (hook or "").strip().lower()]
    for i, k in enumerate(pre):
        k["end"] = round(min(k["end"], pre[i + 1]["start"] if i + 1 < len(pre) else song_at), 2)
    drop = cs + (RADIO_SEC if fmt == "caught-dancing" else 0.0)
    lyr = lyric_caps(song, drop, ce, song_at, beats)
    caps = [{"start": round(k["start"], 2), "end": k["end"], "text": k["text"].strip()} for k in pre] + lyr
    if fmt != "chaos-hook" and hook:
        hook_end = RADIO_SEC if fmt == "caught-dancing" else (
            min(2.5, caps[0]["start"]) if caps and caps[0]["start"] > 1.2 else 2.5)
        caps = [{"start": 0.0, "end": round(hook_end, 2),
                 "text": hook.strip()}] + [k for k in caps if k["start"] >= 0.0]
    return [k for k in caps if k["end"] - k["start"] >= 0.4]


def _clean(song: dict, c: C, bars: list[float], beats: list[float]) -> dict:
    if c.format in FUN:
        return _clean_fun(song, c, bars, beats)
    dur = song["duration"]
    cs = max(0.0, min(c.clipStart, dur - 10))
    ce = min(dur, max(c.clipEnd, cs + 8))
    # snap the clip to bars, keep it in range
    cs = min(bars, key=lambda b: abs(b - cs)) if bars else cs
    if c.format == "reaction":  # the reacting shot is one Veo i2v clip: at most 8 s of song after the drop
        ce = cs + 8.0
    else:
        ce = min(cs + 16.0 if c.format != "singing-ugc" else cs + 14.0, max(cs + 10.0, ce))
    if bars and c.format != "reaction":
        nb = min(bars, key=lambda b: abs(b - ce))
        ce = nb if abs(nb - ce) < 0.6 and nb - cs <= (14.0 if c.format == "singing-ugc" else 16.0) else ce
    elif bars:  # reaction: the last bar that fits in 8 s (Veo's longest clip)
        ce = max([b for b in bars if cs + 6.0 <= b <= cs + 8.0] or [cs + 8.0])
    L = round(ce - cs, 2)
    video_len = L + (TALK_SEC if c.format == "reaction" else 0.0)
    rel_beats = [round(b - cs + (TALK_SEC if c.format == "reaction" else 0.0), 3) for b in beats if cs <= b <= ce]
    caps = []
    for k in sorted(c.captions, key=lambda k: k.start):
        s0 = max(0.0, min(video_len - 0.5, _snap(k.start, rel_beats)))
        e0 = max(s0 + 0.6, min(video_len, k.end))
        if caps and s0 < caps[-1]["end"]:
            caps[-1]["end"] = round(s0, 2)
        caps.append({"start": round(s0, 2), "end": round(e0, 2), "text": k.text.strip()})
    caps = [k for k in caps if k["end"] - k["start"] >= 0.4]
    shots = []
    if c.format == "reaction":
        p0 = c.shots[0].prompt if c.shots else "selfie, talking to camera"
        p1 = c.shots[1].prompt if len(c.shots) > 1 else "reacting to the music, vibing, mouth open in awe"
        shots = [{"start": 0.0, "end": TALK_SEC, "prompt": p0, "model": VEO_FAST_I2V},
                 {"start": TALK_SEC, "end": round(video_len, 2), "prompt": p1, "model": VEO_LITE_I2V}]
    elif c.format == "singing-ugc":
        shots = [{"start": 0.0, "end": L, "prompt": c.shots[0].prompt if c.shots else "lip-syncing to camera", "model": OMNI}]
    else:
        rel_bars = [round(b - cs, 3) for b in bars if cs - 0.01 <= b <= ce + 0.01]
        cuts = sorted({_snap(s.start, rel_bars, 0.6) for s in c.shots} | {0.0})
        cuts = [x for x in cuts if 0 <= x < L - 1.0]
        cuts = [x for i, x in enumerate(cuts) if i == 0 or x - cuts[i - 1] >= 1.2]
        # no shot longer than 4 s: split on the bar grid
        fixed = []
        for i, a in enumerate(cuts):
            b = cuts[i + 1] if i + 1 < len(cuts) else L
            fixed.append(a)
            while b - fixed[-1] > 4.0 + 1e-6:
                nxt = max([x for x in rel_bars if fixed[-1] + 1.5 <= x <= fixed[-1] + 4.0] or [fixed[-1] + 4.0])
                fixed.append(round(nxt, 3))
        prompts = [s.prompt for s in sorted(c.shots, key=lambda s: s.start)] or ["vertical phone footage"]
        for i, a in enumerate(fixed):
            b = fixed[i + 1] if i + 1 < len(fixed) else L
            shots.append({"start": round(a, 2), "end": round(b, 2), "prompt": prompts[min(i, len(prompts) - 1)],
                          "model": VEO_LITE_T2V})
    persona = None
    if c.persona:
        persona = {"look": c.persona.look, "setting": c.persona.setting,
                   "voice": (c.persona.voice + (f' · line: "{c.spokenLine}"' if c.spokenLine and c.spokenLine
                                                not in c.persona.voice else "")).strip(" ·")}
    out = {"id": storage.new_id("c"), "format": c.format, "title": c.title, "hookLine": c.hookLine,
           "captions": caps, "clip": {"start": round(cs, 2), "end": round(ce, 2)}, "persona": persona,
           "shots": shots, "why": c.why}
    if c.format == "reaction":
        out["spokenLine"] = c.spokenLine
        out["shots"][0]["prompt"] = (f"{shots[0]['prompt']}. They say to the camera, in "
                                      f"{song.get('language') or 'ro'}: \"{c.spokenLine}\"")
    out["estCost"] = est_cost(out) if c.format != "recast" else 0.0
    return out


def make(song: dict, n: int, formats: list[str] | None, brief: str | None, scan_ids: list[str],
         discover_id: str | None) -> list[dict]:
    feats = storage.read_json(store.sdir(song["id"]) / "features.json") or {}
    beats = song.get("beats") or feats.get("beats") or []
    bars = beats[::4]
    brief = brief or song.get("brief") or ""
    aud, aud_summary = _audience(scan_ids, discover_id, brief)
    hook = song.get("hook") or {}
    hs, he = hook.get("start", 0), hook.get("end", 15)
    near = [l for l in song.get("lyrics") or [] if hs - 12 <= l["start"] <= he + 6]
    fm = formats or ["pov-lyric", "reaction", "singing-ugc", "pov-lyric", "mv-teaser"]
    txt = "\n".join([
        f"SONG: '{song['title']}' by {song['artist']} · {song.get('genre')} · mood {', '.join(song.get('mood') or [])} · "
        f"{song.get('bpm')} BPM · language {song.get('language')} · {song.get('summary', '')}",
        f"HOOK: {hs}-{he}s ({hook.get('why', '')})",
        "BAR TIMES (s, in the song) around the hook: " + ", ".join(f"{b:.2f}" for b in bars if hs - 12 <= b <= he + 8),
        "LYRICS (song time, whole song):", *[f"[{l['start']:.2f}-{l['end']:.2f}] {l['text']}"
                                             for l in (song.get("lyrics") or near)][:140],
        "", f"BRIEF: {brief or '(none)'}", "", "AUDIENCE / WHAT WORKS FOR THEM:", aud, "",
        f"Write {n} concepts using these formats in this order (repeat as needed): {', '.join(fm[:n])}.",
        "For lyric captions give times relative to the clip start (pov-lyric, singing-ugc, mv-teaser) or to the video "
        "start (reaction: the song starts at 4.0 s; skit: at 6.0 s; caught-dancing: the chorus hits at 4.0 s) or to "
        "the drop (chaos-hook)."])
    out, _ = llm.structured(MODEL_PLANNER, SYSTEM, [{"type": "text", "text": txt}], Out, effort="high", max_tokens=24000)
    res = [_clean(song, c, bars, beats) for c in out.concepts if c.format in FORMATS][:n]
    s = store.load(song["id"])
    store.update(song["id"], concepts=res + (s.get("concepts") or []),
                 audience={"scanIds": scan_ids or [], "discoverId": discover_id, "summary": aud_summary},
                 **({"brief": brief} if brief else {}))
    return res
