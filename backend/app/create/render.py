"""Render a Create concept into a 9:16 video (CONTRACT §8). Every fal call goes through spend.Meter (price first,
per-video cap, ledger). People are FICTIONAL personas. Output: projects/_create/<song>/renders/<id>/video.mp4 +
poster.jpg + contact.jpg (+ the generated parts).

  pov-lyric   : Veo 3.1 lite text-to-video shots (no audio) cut on the beat + the song + burned-in lyric captions
  reaction    : nano-banana-pro persona still -> Veo 3.1 fast i2v with the spoken line (4 s, its own audio) ->
                Veo 3.1 lite i2v reacting shot under the song drop + captions
  singing-ugc : persona still -> OmniHuman v2 lip-sync to the song's hook + captions"""
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from .. import storage
from ..config import FFMPEG
from ..jobs import Job, JobFailed
from . import concepts as C
from . import spend, store

W, H, FPS = 720, 1280, 30
FONT_DIR = "/System/Library/Fonts"
NO_PEOPLE_REAL = ("All people are fictional and ordinary, not resembling any celebrity, musician or real person. "
                  "No on-screen text, no captions, no logos, no watermarks.")


def _ff(args: list[str], timeout: int = 300):
    r = subprocess.run([FFMPEG, "-y", "-v", "error", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise JobFailed(f"ffmpeg: {r.stderr[-300:]}")


def _dl(url: str, out: Path) -> Path:
    with httpx.stream("GET", url, timeout=300, follow_redirects=True) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    return out


def _fit(src: Path, out: Path, dur: float, start: float = 0.0, keep_audio: bool = False):
    """Scale/crop to 720x1280 @30 fps, take [start, start+dur]; pad by holding the last frame if short."""
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,"
          f"tpad=stop_mode=clone:stop_duration=2,trim=duration={dur:.3f},setpts=PTS-STARTPTS")
    a = ["-c:a", "aac", "-b:a", "192k", "-af", f"apad,atrim=duration={dur:.3f}"] if keep_audio else ["-an"]
    _ff(["-ss", f"{start:.3f}", "-i", str(src), "-vf", vf, *a, "-c:v", "libx264", "-preset", "fast", "-crf", "17",
         "-pix_fmt", "yuv420p", str(out)])


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _esc(t: str) -> str:
    import re
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", "", t)  # libass has no colour emoji
    return re.sub(r"\s+", " ", t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")).strip()


def captions_ass(concept: dict, out: Path, video_len: float) -> Path:
    """TikTok-style burned captions inside the safe zone (top ~12% and bottom ~25% and the right-hand button rail
    stay clear): the hook line at the top for its first caption slot, lyric lines in the lower middle, pop-in."""
    caps = concept.get("captions") or []
    hook = (concept.get("hookLine") or "").strip()
    hook_end = 2.5
    body = [k for k in caps if not (k["start"] < 0.3 and hook and k["text"].strip().lower() == hook.lower())]
    first = next((k for k in caps if k["start"] < 0.3 and k["text"].strip().lower() == hook.lower()), None)
    if first:
        hook_end = max(1.5, first["end"])
    if concept.get("_hookEnd"):
        hook_end = concept["_hookEnd"]
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,Avenir Next,50,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,1,0,0,0,100,100,0,0,3,14,0,8,60,110,170,1
Style: Lyric,Avenir Next,56,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,5,2,2,60,110,400,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if hook:
        ev.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(min(video_len, hook_end))},Hook,,0,0,0,,{_esc(hook)}")
    pop = r"{\fscx82\fscy82\t(0,110,\fscx100\fscy100)}"
    for k in body:
        s0, e0 = max(0.0, k["start"]), min(video_len, k["end"])
        if e0 - s0 >= 0.3:
            ev.append(f"Dialogue: 0,{_ass_time(s0)},{_ass_time(e0)},Lyric,,0,0,0,,{pop}{_esc(k['text'])}")
    out.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    return out


def _finish(job: Job, rd: Path, video_noaudio: Path, audio: Path, concept: dict, video_len: float) -> Path:
    ass = captions_ass(concept, rd / "captions.ass", video_len)
    out = rd / "video.mp4"
    _ff(["-i", str(video_noaudio), "-i", str(audio), "-map", "0:v", "-map", "1:a",
         "-vf", f"subtitles=filename={ass}:fontsdir={FONT_DIR}", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{video_len:.3f}", "-movflags", "+faststart",
         str(out)], timeout=600)
    _ff(["-ss", "1.0", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(rd / "poster.jpg")])
    # contact sheet: one frame per second, 6 per row (QA: captions readable, cuts on the beat)
    n = max(1, int(video_len))
    _ff(["-i", str(out), "-vf", f"fps=1,scale=240:-2,tile=6x{(n + 5) // 6}:padding=4:margin=4", "-frames:v", "1",
         str(rd / "contact.jpg")])
    job.log(f"wrote video.mp4 ({video_len:.1f}s), poster.jpg, contact.jpg")
    return out


def _song_part(song_id: str, start: float, dur: float, out: Path, fade_in: float = 0.15, fade_out: float = 0.5):
    _ff(["-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(store.sdir(song_id) / "song.mp3"), "-af",
         f"afade=t=in:d={fade_in},afade=t=out:st={max(0, dur - fade_out):.3f}:d={fade_out}", "-ac", "2", "-ar", "44100",
         str(out)])
    return out


def _veo_t2v(meter: spend.Meter, prompt: str, dur: float, label: str) -> str:
    secs = spend.veo_seconds(dur)
    out = meter.run(C.VEO_LITE_T2V, {"prompt": f"{prompt}. Vertical 9:16 smartphone footage. {NO_PEOPLE_REAL}",
                                     "aspect_ratio": "9:16", "duration": f"{secs}s", "resolution": "720p",
                                     "generate_audio": False, "negative_prompt": "text, captions, subtitles, logo, "
                                     "watermark, celebrity, singer on stage"}, secs, label)
    return out["video"]["url"]


def _persona_still(meter: spend.Meter, concept: dict, rd: Path) -> str:
    p = concept.get("persona") or {}
    prompt = (f"Photorealistic vertical smartphone selfie (front camera, arm's length) of a FICTIONAL ordinary person: "
              f"{p.get('look', 'a young adult')}. Setting: {p.get('setting', 'their room')}. Candid UGC look, natural "
              f"light, looking into the camera, relaxed, phone not visible. {NO_PEOPLE_REAL}")
    out = meter.run(C.NANO, {"prompt": prompt, "aspect_ratio": "9:16", "resolution": "1K", "num_images": 1,
                             "output_format": "jpeg"}, 1, "persona still")
    url = out["images"][0]["url"]
    _dl(url, rd / "persona.jpg")
    return url


# ---------------------------------------------------------------- formats
def pov_lyric(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    L = round(concept["clip"]["end"] - concept["clip"]["start"], 3)
    shots = concept["shots"]
    job.progress(0.1, "shots", f"{len(shots)} shots with Veo 3.1 lite (parallel)")
    def gen(i, s):  # a shot already on disk (re-edit) is reused, never paid twice
        raw = rd / f"shot{i + 1}_raw.mp4"
        if raw.exists():
            return raw
        return _dl(_veo_t2v(meter, s["prompt"], s["end"] - s["start"], f"shot {i + 1}/{len(shots)}"), raw)

    with ThreadPoolExecutor(4) as ex:
        raws = list(ex.map(lambda ish: gen(*ish), enumerate(shots)))
    parts = []
    job.progress(0.75, "edit", "cutting the shots on the beat")
    for i, (raw, s) in enumerate(zip(raws, shots)):
        part = rd / f"shot{i + 1}.mp4"
        d = s["end"] - s["start"]
        _fit(raw, part, d, start=0.3 if d <= 3.6 else 0.0)  # skip Veo's first frames (often a still start)
        parts.append(part)
    lst = rd / "parts.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    vid = rd / "video_noaudio.mp4"
    _ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(vid)])
    audio = _song_part(song["id"], concept["clip"]["start"], L, rd / "audio.wav")
    return vid, audio, L


def reaction(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    L = round(concept["clip"]["end"] - concept["clip"]["start"], 3)
    talk = C.TALK_SEC
    total = talk + L
    have = (rd / "talk_raw.mp4").exists() and (rd / "react_raw.mp4").exists()
    if not have:
        job.progress(0.08, "persona", "fictional persona still (nano-banana-pro)")
        img = _persona_still(meter, concept, rd)
    else:
        job.log("reusing the generated talk + react clips (re-edit, no fal spend)")
    s0, s1 = concept["shots"][0], concept["shots"][1]
    job.progress(0.25, "shots", "talking shot (Veo 3.1 fast i2v + audio) and reacting shot (Veo 3.1 lite i2v)")

    def talking():
        out = meter.run(C.VEO_FAST_I2V, {"prompt": f"{s0['prompt']}. Natural phone-mic audio, only their voice, "
                                                   f"no music. {NO_PEOPLE_REAL}", "image_url": img,
                                         "aspect_ratio": "9:16", "duration": f"{spend.veo_seconds(talk)}s",
                                         "resolution": "720p", "generate_audio": True}, spend.veo_seconds(talk),
                        "talking shot")
        return out["video"]["url"]

    def reacting():
        secs = spend.veo_seconds(L)
        out = meter.run(C.VEO_LITE_I2V, {"prompt": f"{s1['prompt']}. Same person, same place, listening to music, "
                                                   f"not talking. {NO_PEOPLE_REAL}", "image_url": img,
                                         "aspect_ratio": "9:16", "duration": f"{secs}s", "resolution": "720p",
                                         "generate_audio": False}, secs, "reacting shot")
        return out["video"]["url"]

    if not have:
        with ThreadPoolExecutor(2) as ex:
            ft, fr = ex.submit(talking), ex.submit(reacting)
            _dl(ft.result(), rd / "talk_raw.mp4")
            _dl(fr.result(), rd / "react_raw.mp4")
    job.progress(0.8, "edit", "talk + drop")
    a, b = rd / "talk_raw.mp4", rd / "react_raw.mp4"
    _fit(a, rd / "talk.mp4", talk, keep_audio=True)
    _fit(b, rd / "react.mp4", L)
    _time_spoken(job, concept, rd / "talk.mp4")
    lst = rd / "parts.txt"
    lst.write_text("file 'talk.mp4'\nfile 'react.mp4'\n")
    vid = rd / "video_noaudio.mp4"
    _ff(["-i", str(rd / "talk.mp4"), "-i", str(rd / "react.mp4"), "-filter_complex",
         "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "17",
         "-pix_fmt", "yuv420p", str(vid)])
    # audio: their voice (loudness-normalised) for the talk, then the song drops in hard
    voice = rd / "talk_voice.wav"
    _ff(["-i", str(rd / "talk.mp4"), "-vn", "-af", f"loudnorm=I=-16:TP=-2,apad,atrim=duration={talk:.3f}",
         "-ac", "2", "-ar", "44100", str(voice)])
    songp = _song_part(song["id"], concept["clip"]["start"], L, rd / "song_part.wav", fade_in=0.03)
    audio = rd / "audio.wav"
    _ff(["-i", str(voice), "-i", str(songp), "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[a]", "-map", "[a]",
         str(audio)])
    return vid, audio, total


def _time_spoken(job: Job, concept: dict, talk: Path):
    """Put the spoken-line caption where the persona actually says it (Scribe word times on the talk clip)."""
    import difflib
    from ..voicetake import _scribe
    line = (concept.get("spokenLine") or "").strip()
    if not line:
        return
    mp3 = talk.with_name("talk_voice_check.wav")
    _ff(["-i", str(talk), "-vn", "-ac", "1", "-ar", "44100", str(mp3)])
    heard, words = _scribe(mp3)
    if not words:
        return
    job.log(f"spoken line heard: '{heard}'")
    cap = max(concept.get("captions") or [{}], key=lambda k: difflib.SequenceMatcher(
        None, (k.get("text") or "").lower(), line.lower()).ratio())
    if cap and difflib.SequenceMatcher(None, (cap.get("text") or "").lower(), line.lower()).ratio() > 0.6:
        n = len(line.split())
        ws = words[:n]
        cap["start"] = round(max(0.0, ws[0]["start"] - 0.05), 2)
        cap["end"] = round(min(C.TALK_SEC, max(ws[-1]["end"] + 0.4, cap["start"] + 1.2)), 2)


def singing_ugc(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    import fal_client
    L = round(concept["clip"]["end"] - concept["clip"]["start"], 3)
    img = _persona_still(meter, concept, rd)
    audio = _song_part(song["id"], concept["clip"]["start"], L, rd / "audio.wav", fade_in=0.05, fade_out=0.3)
    mp3 = rd / "audio_up.mp3"
    _ff(["-i", str(audio), "-b:a", "192k", str(mp3)])
    job.progress(0.3, "lipsync", "OmniHuman v2: persona lip-syncs the hook")
    out = meter.run(C.OMNI, {"image_url": img, "audio_url": fal_client.upload_file(str(mp3)),
                             "prompt": (concept["shots"][0]["prompt"] if concept.get("shots") else "")},
                    spend.ceil_s(L), "lip-sync")
    raw = _dl(out["video"]["url"], rd / "sing_raw.mp4")
    vid = rd / "video_noaudio.mp4"
    _fit(raw, vid, L)
    return vid, audio, L


RENDERERS = {"pov-lyric": pov_lyric, "reaction": reaction, "singing-ugc": singing_ugc}


def run(job: Job, sid: str, rid: str) -> dict:
    song = store.load(sid)
    rd = store.sdir(sid) / "renders" / rid
    r = storage.read_json(rd / "render.json")
    concept = next(c for c in song.get("concepts") or [] if c["id"] == r["conceptId"])
    r.update(status="running", startedAt=storage.now_iso())
    store.save_render(sid, r)
    t = time.time()
    meter = spend.Meter(job, sid, rid)
    est = C.est_cost(concept)
    meter.check(est)
    job.log(f"render {concept['format']} '{concept['title']}': est ${est:.2f} (cap ${meter.cap:.2f}; Create spent "
            f"${spend.total_spent():.2f} of ${spend.MAX_TOTAL:.2f})")
    try:
        concept = json.loads(json.dumps(concept))  # renderers may re-time captions (render-local)
        vid, audio, length = RENDERERS[concept["format"]](job, song, concept, rd, meter)
        job.progress(0.92, "captions", "burning captions + mux")
        _finish(job, rd, vid, audio, concept, length)
    except Exception:
        r = storage.read_json(rd / "render.json")
        r.update(cost=round(meter.spent, 2), models=meter.models, seconds=round(time.time() - t))
        store.save_render(sid, r)
        raise
    r = storage.read_json(rd / "render.json")
    r.update(status="done", video=store.url(sid, f"renders/{rid}/video.mp4"),
             poster=store.url(sid, f"renders/{rid}/poster.jpg"), contact=store.url(sid, f"renders/{rid}/contact.jpg"),
             cost=_ledger_cost(rid), models=sorted(set(meter.models + (r.get("models") or []))),
             seconds=round(time.time() - t), length=round(length, 2), **({"sync": concept["_sync"]} if concept.get("_sync") else {}),
             finishedAt=storage.now_iso())
    store.save_render(sid, r)
    job.log(f"done: ${meter.spent:.2f} on fal, {time.time() - t:.0f}s")
    return {"renderId": rid, "video": r["video"], "cost": r["cost"]}


def _ledger_cost(rid: str) -> float:
    """What this render really cost on fal (all its calls, including an earlier run a re-edit reuses)."""
    return round(sum(x["cost"] for x in storage.read_json(spend.LEDGER, []) or [] if x.get("renderId") == rid), 2)


def on_error(job: Job, msg: str):
    prm = job.data.get("params") or {}
    sid, rid = prm.get("songId"), prm.get("renderId")
    if sid and rid:
        rd = store.sdir(sid) / "renders" / rid
        r = storage.read_json(rd / "render.json") or {"id": rid}
        r.update(status="failed", error=msg[:400], finishedAt=storage.now_iso())
        store.save_render(sid, r)


# ---------------------------------------------------------------- FUN formats (round 9)
def _veo(meter: spend.Meter, endpoint: str, prompt: str, dur: float, label: str, image_url: str | None = None,
         audio: bool = False) -> str:
    secs = spend.veo_seconds(dur)
    args = {"prompt": f"{prompt}. Vertical 9:16 smartphone footage. {NO_PEOPLE_REAL}", "aspect_ratio": "9:16",
            "duration": f"{secs}s", "resolution": "720p", "generate_audio": audio,
            "negative_prompt": "text, captions, subtitles, logo, watermark, celebrity, music"}
    if image_url:
        args["image_url"] = image_url
    return meter.run(endpoint, args, secs, label)["video"]["url"]


def _still(meter: spend.Meter, prompt: str, rd: Path, name: str, label: str) -> str:
    out = meter.run(C.NANO, {"prompt": f"{prompt} Photorealistic vertical smartphone photo, candid, natural light. "
                                       f"{NO_PEOPLE_REAL}", "aspect_ratio": "9:16", "resolution": "1K",
                             "num_images": 1, "output_format": "jpeg"}, 1, label)
    url = out["images"][0]["url"]
    _dl(url, rd / name)
    return url


def _frame(video: Path, index: int, out: Path) -> Path:
    _ff(["-i", str(video), "-vf", f"select=eq(n\\,{index})", "-fps_mode", "passthrough", "-frames:v", "1", str(out)])
    return out


def _nframes(video: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(video)], capture_output=True, text=True)
    return int(r.stdout.strip() or 0)


def _cached(rd: Path, name: str, make) -> Path:
    """Generated media on disk is reused on a re-run (re-edit costs nothing)."""
    f = rd / name
    if not f.exists():
        _dl(make(), f)
    return f


def strongest_beat(song: dict, t: float, window: float = 1.0) -> float:
    """The beat near t (within +-window s) with the biggest onset: where a drop / downbeat really hits."""
    import librosa
    import numpy as np
    y, sr = librosa.load(str(store.sdir(song["id"]) / "song.mp3"), sr=22050, mono=True, offset=max(0, t - window - 0.5),
                         duration=2 * window + 1.0)
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=256)
    t0 = max(0, t - window - 0.5)
    times = librosa.times_like(env, sr=sr, hop_length=256) + t0
    best, val = t, -1.0
    for b in song.get("beats") or []:
        if abs(b - t) <= window:
            v = float(env[np.argmin(np.abs(times - b))])
            if v > val:
                best, val = b, v
    return round(best, 3)


def skit(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    S = C.SKIT_SETUP
    L = round(concept["clip"]["end"] - concept["clip"]["start"], 3)
    s0, s1 = concept["shots"][0], concept["shots"][1]
    p = concept.get("persona") or {}

    def setup_url():
        img = _still(meter, f"A FICTIONAL ordinary person: {p.get('look', '')}. Setting: {p.get('setting', '')}.", rd,
                     "persona.jpg", "persona still")
        return _veo(meter, C.VEO_FAST_I2V, f"{s0['prompt']}. Comedic timing, one continuous take. Sound: only "
                    f"natural sound effects of the action (paper, pen, sighs), no speech, no music", S, "setup shot",
                    image_url=img, audio=True)

    job.progress(0.1, "shots", "setup (persona still + Veo 3.1 fast i2v with SFX) and payoff (Veo 3.1 lite)")
    with ThreadPoolExecutor(2) as ex:
        fa = ex.submit(_cached, rd, "setup_raw.mp4", setup_url)
        fb = ex.submit(_cached, rd, "payoff_raw.mp4", lambda: _veo(meter, C.VEO_LITE_T2V, s1["prompt"], L, "payoff shot"))
        a, b = fa.result(), fb.result()
    job.progress(0.8, "edit", "setup SFX, then the song drops on the payoff")
    _fit(a, rd / "setup.mp4", S, keep_audio=True)
    _fit(b, rd / "payoff.mp4", L)
    vid = rd / "video_noaudio.mp4"
    _ff(["-i", str(rd / "setup.mp4"), "-i", str(rd / "payoff.mp4"), "-filter_complex",
         "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "17",
         "-pix_fmt", "yuv420p", str(vid)])
    sfx = rd / "setup_sfx.wav"
    _ff(["-i", str(rd / "setup.mp4"), "-vn", "-af", f"loudnorm=I=-20:TP=-3,apad,atrim=duration={S:.3f},"
         f"afade=t=out:st={S - 0.25:.3f}:d=0.25", "-ac", "2", "-ar", "44100", str(sfx)])
    songp = _song_part(song["id"], concept["clip"]["start"], L, rd / "song_part.wav", fade_in=0.01)
    audio = rd / "audio.wav"
    _ff(["-i", str(sfx), "-i", str(songp), "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[a]", "-map", "[a]",
         str(audio)])
    return vid, audio, S + L


def chaos_hook(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    import librosa
    import numpy as np
    s0, s1 = concept["shots"][0], concept["shots"][1]
    drop = strongest_beat(song, concept.get("drop") or concept["clip"]["start"])
    main_len = round(concept["clip"]["end"] - concept["clip"]["start"] - C.FREEZE_SEC, 3)
    job.log(f"drop: strongest downbeat at {drop:.3f}s of the song")
    job.progress(0.1, "shots", "chaos shot (Veo 3.1 fast, own SFX) + aftermath (Veo 3.1 lite)")
    with ThreadPoolExecutor(2) as ex:
        fa = ex.submit(_cached, rd, "chaos_raw.mp4", lambda: _veo(
            meter, C.VEO_FAST_T2V, f"{s0['prompt']}. Fast physical comedy, the impact clearly visible and audible "
            f"near the end. Sound: realistic sound effects only (paws, thuds, the crash), no music, no speech",
            C.CHAOS_SEC, "chaos shot", audio=True))
        fb = ex.submit(_cached, rd, "main_raw.mp4", lambda: _veo(meter, C.VEO_LITE_T2V, s1["prompt"], main_len,
                                                                 "aftermath shot"))
        a, b = fa.result(), fb.result()
    job.progress(0.7, "edit", "finding the impact, freeze one frame before it")
    full = rd / "chaos_full.mp4"
    _fit(a, full, C.CHAOS_SEC, keep_audio=True)
    # impact = the biggest audio transient (the crash) in the second half; cross-checked with motion
    wav = rd / "chaos_full.wav"
    _ff(["-i", str(full), "-vn", "-ac", "1", "-ar", "22050", str(wav)])
    y, sr = librosa.load(str(wav), sr=22050, mono=True)
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=128)
    ts = librosa.times_like(env, sr=sr, hop_length=128)
    m = (ts > 1.2) & (ts < C.CHAOS_SEC - 0.3)
    t_hit = float(ts[m][np.argmax(env[m])])
    hit_f = int(round(t_hit * FPS))
    freeze_f = max(1, hit_f - 1)
    t_freeze = freeze_f / FPS
    job.log(f"impact: crash transient at {t_hit:.3f}s (frame {hit_f}); freeze on frame {freeze_f} = {t_freeze:.3f}s")
    chaos = rd / "chaos.mp4"
    _ff(["-i", str(full), "-vf", f"trim=end_frame={freeze_f},setpts=PTS-STARTPTS", "-an", "-c:v", "libx264",
         "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", str(chaos)])
    png = _frame(full, freeze_f, rd / "freeze.png")
    nf = int(round(C.FREEZE_SEC * FPS))
    freeze = rd / "freeze.mp4"
    _ff(["-loop", "1", "-framerate", str(FPS), "-i", str(png), "-vf",
         f"zoompan=z='1+0.10*on/{nf}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},"
         f"noise=alls=22:allf=t+u,eq=contrast=1.12:saturation=0.85,fade=t=in:st=0:d=0.13:color=white",
         "-frames:v", str(nf), "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p", str(freeze)])
    _fit(b, rd / "main.mp4", main_len)
    vid = rd / "video_noaudio.mp4"
    _ff(["-i", str(chaos), "-i", str(freeze), "-i", str(rd / "main.mp4"), "-filter_complex",
         "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "17",
         "-pix_fmt", "yuv420p", str(vid)])
    # audio: the chaos SFX up to the freeze, then the song hard from its strongest downbeat (sample-accurate)
    sfx = rd / "chaos_sfx.wav"
    _ff(["-i", str(full), "-vn", "-af", f"loudnorm=I=-18:TP=-2,atrim=end={t_freeze:.6f},"
         f"afade=t=out:st={max(0, t_freeze - 0.02):.6f}:d=0.02", "-ac", "2", "-ar", "44100", str(sfx)])
    song_len = C.FREEZE_SEC + main_len
    songp = _song_part(song["id"], drop, song_len, rd / "song_part.wav", fade_in=0.004)
    audio = rd / "audio.wav"
    _ff(["-i", str(sfx), "-i", str(songp), "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[a]", "-map", "[a]",
         str(audio)])
    # captions were written relative to the drop: shift them to the freeze (the hook line stays at 0)
    concept["captions"] = [dict(k, start=round(k["start"] + t_freeze, 2), end=round(k["end"] + t_freeze, 2))
                           for k in concept.get("captions") or []
                           if (k.get("text") or "").strip().lower() != (concept.get("hookLine") or "").strip().lower()]
    concept["_hookEnd"] = round(t_freeze, 3)
    concept["_sync"] = {"freezeFrame": freeze_f, "freezeSec": round(t_freeze, 4), "drop": drop, "impactSec": round(t_hit, 3)}
    storage.write_json(rd / "sync.json", concept["_sync"])
    return vid, audio, t_freeze + song_len


def caught_dancing(job: Job, song: dict, concept: dict, rd: Path, meter: spend.Meter) -> tuple[Path, Path, float]:
    import fal_client
    R = C.RADIO_SEC
    L = round(concept["clip"]["end"] - concept["clip"]["start"], 3)
    s0, s1 = concept["shots"][0], concept["shots"][1]
    p = concept.get("persona") or {}
    job.progress(0.1, "persona", "persona still -> calm shot (lite i2v) -> dance + caught (fast i2v from its last frame)")

    def calm_url():
        img = _still(meter, f"A FICTIONAL ordinary person: {p.get('look', '')}. Setting: {p.get('setting', '')}.", rd,
                     "persona.jpg", "persona still")
        return _veo(meter, C.VEO_LITE_I2V, f"{s0['prompt']}. Calm, ordinary moment, static phone camera", R,
                    "calm shot", image_url=img)

    a = _cached(rd, "calm_raw.mp4", calm_url)
    _fit(a, rd / "calm.mp4", R)
    last = _frame(rd / "calm.mp4", _nframes(rd / "calm.mp4") - 1, rd / "calm_last.png")

    def dance_url():
        return _veo(meter, C.VEO_FAST_I2V, f"{s1['prompt']}. Same person, same room, same static camera, one "
                    f"continuous take, comedic timing", L - R, "dance shot", image_url=fal_client.upload_file(str(last)))

    b = _cached(rd, "dance_raw.mp4", dance_url)
    _fit(b, rd / "dance.mp4", L - R)
    vid = rd / "video_noaudio.mp4"
    _ff(["-i", str(rd / "calm.mp4"), "-i", str(rd / "dance.mp4"), "-filter_complex",
         "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "17",
         "-pix_fmt", "yuv420p", str(vid)])
    # the song plays throughout: small and boxy "on the radio" until the chorus hits at R, then full
    whole = _song_part(song["id"], concept["clip"]["start"], L, rd / "song_part.wav", fade_in=0.2)
    audio = rd / "audio.wav"
    _ff(["-i", str(whole), "-filter_complex",
         f"[0:a]asplit=2[r][f];[r]atrim=end={R:.3f},highpass=f=450,lowpass=f=3200,volume=0.32,"
         f"aecho=0.6:0.3:18:0.25[radio];[f]atrim=start={R:.3f},asetpts=PTS-STARTPTS[full];"
         f"[radio][full]concat=n=2:v=0:a=1[a]", "-map", "[a]", "-ac", "2", "-ar", "44100", str(audio)])
    return vid, audio, L


RENDERERS.update({"skit": skit, "chaos-hook": chaos_hook, "caught-dancing": caught_dancing})
