"""Window re-voice ("full" replace mode, CONTRACT §4.1): a new script for a time window, voiced in the creator's
cloned voice sentence by sentence and assembled into one dry vocal WAV on the window timeline (t=0 = window start).

1. slots: his sentences in the window, split at his real pauses (>= 0.3 s) so each new sentence starts where one of
   his started and his pauses stay where they were;
2. script: Claude (Opus) writes one line per slot from a brand brief, at the clone's natural pace (syllable budget
   per slot), with the visual cues (e.g. when he holds the product up);
3. voice: per slot a probe at speed 1.0, a shorter rewrite if it can't fit, 2-3 takes with request stitching
   (previous/next line of the NEW script), pick by fit + pitch continuity + closeness to his pitch;
4. assemble: each take starts at his original onset, levels follow his own per-sentence loudness;
   writes assets/<id>.wav + assets/<id>.alignment.json + projects/<id>/<name>_script.json/.txt."""
import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from . import director, lines, llm, storage, voice
from .config import MODEL_PLANNER
from .jobs import Job, JobFailed

SR = 44100
SPLIT_PAUSE = 0.29  # (0.30 s pauses come out as 0.2999 from the word timings)
MIN_SLOT = 0.8
CLONE_RATE = 6.7     # syllables/s of the @selly clone at speed 1.0 (measured on earlier takes), refined per run
LEAD = 0.03          # tts_timed keeps 30 ms before the first phoneme
TAKES = 3
REWRITES = 2


# ------------------------------------------------------------------ slots

def slots(p: dict, t0: float, t1: float) -> list[dict]:
    """His speech in [t0, t1] as slots split at real pauses (>= SPLIT_PAUSE); tiny slots merge into a neighbour."""
    W = [w for w in lines.words(p) if w["start"] >= t0 - 0.01 and w["end"] <= t1 + 0.01]
    if not W:
        return []
    groups = [[W[0]]]
    for a, b in zip(W, W[1:]):
        if b["start"] - a["end"] >= SPLIT_PAUSE:
            groups.append([b])
        else:
            groups[-1].append(b)
    merged: list[list[dict]] = []
    for g in groups:
        if merged and g[-1]["end"] - g[0]["start"] < MIN_SLOT:
            merged[-1] += g  # a lone short tail (e.g. "premium.") joins the slot before it
        else:
            merged.append(g)
    out = []
    for i, g in enumerate(merged):
        txt = " ".join(w["text"] for w in g)
        s, e = g[0]["start"], g[-1]["end"]
        out.append({"id": chr(65 + i), "start": round(s, 2), "end": round(e, 2), "dur": round(e - s, 2),
                    "original": txt, "syl": director._syll(txt)})
    for i, s in enumerate(out):
        last = i + 1 == len(out)
        nxt = t1 if last else out[i + 1]["start"]
        s["maxEnd"] = round(nxt - (0.0 if last else 0.12), 2)
        s["hisRate"] = round(s["syl"] / max(s["dur"], 0.1), 1)
        # the last line may use the room up to the end of the speech window (it must end on a full sentence)
        s["target"] = round(max(s["dur"], 0.9 * (s["maxEnd"] - s["start"])) if last else s["dur"], 2)
    return out


def raised_intervals(p: dict, t0: float, t1: float) -> list[tuple[float, float]]:
    """When a tracked handheld product is held up near the face (box centre in the upper 45% of the frame)."""
    out = []
    for m in p.get("moments", []):
        tr = m.get("track") or []
        if m.get("lane") != "product" or not tr:
            continue
        up = sorted(k["t"] for k in tr if t0 <= k["t"] <= t1 and k["y"] + k["h"] / 2 < 0.45)
        for t in up:
            if out and t - out[-1][1] <= 0.5:
                out[-1][1] = t
            else:
                out.append([t, t])
    return [(round(a, 1), round(b, 1)) for a, b in out if b - a >= 1.0]


# ------------------------------------------------------------------ script

class SLine(BaseModel):
    slot: str = Field(description="slot id (A, B, ...)")
    text: str = Field(description="the new spoken line for this slot, in the creator's language")
    gloss: str = Field(description="short English gloss of the line")


class Script(BaseModel):
    lines: list[SLine]
    note: str = Field(description="one sentence: how the script uses the visual cues and the slots")


SCRIPT_SYSTEM = """You write the spoken script for a creator's sponsored video, to be voiced in his cloned voice and
lip-synced onto the existing footage. You get time slots (where he speaks in the original, between his real pauses)
and write exactly ONE line per slot.

Rules:
- His language, his voice: casual, direct, his catch-phrases and humour (see his original lines); same person and
  addressing ("dragi prieteni"). It must sound like him talking, not like an ad voice-over.
- Length: each line has a syllable budget (the clone's natural pace over that slot). Stay within it (-15%/+5%).
  Never cram: fewer words beat rushing.
- Each slot's line starts where his original sentence started; lines may be sentences or flowing parts of one
  sentence, but every line must make sense when the next starts after his pause.
- Use the visual cues: product mentions land while that product is on screen / held up.
- Follow the brief's facts only: no retailer names, URLs, prices or promo codes unless the brief gives them.
- Opening and ending as instructed (e.g. a standalone clip must open naturally and end on a complete sentence)."""


def write_script(p: dict, S: list[dict], brief: str, rules: str, cues: list[str], rate: float) -> Script:
    rows = []
    for s in S:
        budget = max(3, int(round(s["target"] * rate)))
        rows.append(f"slot {s['id']}: {s['start']:.2f}-{s['start'] + s['target']:.2f}s ({s['target']:.2f}s) -> budget {budget} syllables "
                    f"(his original there: \"{s['original']}\", {s['syl']} syl)")
    tl = p.get("transcript", [])
    txt = "\n".join([
        f"CREATOR: {p.get('creator')}; language: {p['pitch'].get('language')}; video: {p['title']}",
        "HIS FULL TRANSCRIPT (tone reference):", *[f"[{l['start']:.1f}-{l['end']:.1f}] {l['text']}" for l in tl],
        "", "BRIEF:", brief, "", "INSTRUCTIONS FOR THIS SCRIPT:", rules, "",
        "VISUAL CUES:", *(cues or ["(none)"]), "", "SLOTS (write exactly one line per slot, in order):", *rows])
    out, _ = llm.structured(MODEL_PLANNER, SCRIPT_SYSTEM, [{"type": "text", "text": txt}], Script, effort="high",
                            max_tokens=16000)
    got = {l.slot: l for l in out.lines}
    missing = [s["id"] for s in S if s["id"] not in got]
    if missing:
        raise JobFailed(f"script is missing slot(s) {missing}")
    return out


class Shorter(BaseModel):
    text: str


def shorten(p: dict, line: str, max_syl: int, context: str, rules: str) -> str:
    out, _ = llm.structured(
        MODEL_PLANNER, "Tighten one spoken line of a creator's sponsored script so it fits its time slot. Same "
        "language, tone, meaning and brand names; drop filler first. Output only the line.",
        [{"type": "text", "text": f"{context}\nRULES: {rules}\nLINE ({director._syll(line)} syllables): {line}\n"
                                  f"TARGET: at most {max_syl} syllables."}], Shorter, effort="medium", max_tokens=3000)
    return out.text.strip().strip('"')


# ------------------------------------------------------------------ voice

def _rms_db(x: np.ndarray) -> float:
    w = int(0.03 * SR)
    if len(x) < w:
        return -90.0
    fr = np.array([np.sqrt(np.mean(x[i:i + w] ** 2)) for i in range(0, len(x) - w, w // 2)])
    act = fr[fr > fr.max() * 0.1] if fr.max() > 0 else fr
    return float(20 * np.log10(np.sqrt(np.mean(act ** 2)) + 1e-9))


def _his_level(ref: Path, a: float, b: float) -> float:
    return _rms_db(voice._pcm(ref, a, b, SR))


def build(job: Job, p: dict, t0: float, t1: float, brief: str, rules: str, name: str,
          speech_end: float | None = None, script_lines: dict | None = None, takes_n: int | None = None,
          speech_start: float | None = None) -> dict:
    """Window [t0, t1] of the video (WAV length); new speech lives in [speech_start, speech_end] (default the
    window), e.g. to skip the tail of a sentence the window cuts into."""
    import soundfile as sf
    pid = p["id"]
    pdir = storage.project_dir(pid)
    S = slots(p, speech_start or t0, speech_end or t1)
    if not S:
        raise JobFailed("no speech in that window")
    cues = [f"product held up to camera {a:.1f}-{b:.1f}s" for a, b in raised_intervals(p, t0, t1)]
    job.progress(0.05, "script", f"{len(S)} slots in {t0:.2f}-{t1:.2f}s: "
                 + ", ".join(f"{s['id']} {s['start']:.2f}-{s['end']:.2f}" for s in S))
    vid, vname, cloned = voice.ensure_voice(p, job.log)
    rate = CLONE_RATE
    if script_lines:  # fixed lines (edited by the user / a previous run): {slot: text} or {slot: {text, gloss}}
        fixed = [SLine(slot=k, text=v if isinstance(v, str) else v["text"],
                       gloss="" if isinstance(v, str) else v.get("gloss", "")) for k, v in script_lines.items()]
        script = Script(lines=fixed, note="fixed script")
        if missing := [x["id"] for x in S if x["id"] not in script_lines]:
            raise JobFailed(f"script is missing slot(s) {missing}")
    else:
        script = write_script(p, S, brief, rules, cues, rate)
    by = {l.slot: l for l in script.lines}
    for s in S:
        s["text"], s["gloss"] = by[s["id"]].text.strip(), by[s["id"]].gloss.strip()
        job.log(f"{s['id']} [{s['start']:.2f}-{s['end']:.2f}] {s['text']}")
    ref = voice.reference_audio(p)
    lang = voice.language_code(p, " ".join(s["text"] for s in S)) or "ro"
    adir = pdir / "assets"
    adir.mkdir(exist_ok=True)
    work = adir / f"_{name}_takes"
    work.mkdir(exist_ok=True)
    prev_end_hz = None
    for k, s in enumerate(S):
        job.progress(0.15 + 0.7 * k / len(S), "tts", f"slot {s['id']}: {s['text'][:70]}")
        target, hard = s["target"], s["maxEnd"] - s["start"]
        his = voice.pitch_stats(ref, s["start"], s["end"])
        his_db = _his_level(ref, s["start"], s["end"])
        rewrites = 0

        def one(speed: float, text: str) -> dict:
            prev_t = " ".join(x["text"] for x in S[max(0, k - 2):k])
            next_t = S[k + 1]["text"] if k + 1 < len(S) else ""
            seed = random.randint(1, 2**31)
            f = work / f"{s['id']}_{seed}.wav"
            r = voice.tts_timed(vid, text, f, language=lang, speed=speed, previous_text=prev_t, next_text=next_t,
                                seed=seed)
            ps = voice.pitch_stats(f) or {}
            x, _ = sf.read(f, dtype="float32")
            return {"path": f, "seed": seed, "speed": round(speed, 3), "voiceSec": r["voiceSec"],
                    "durationSec": r["durationSec"], "db": round(_rms_db(x), 1), **ps}

        while True:
            probe = one(1.0, s["text"])
            nat = probe["voiceSec"]
            if nat / voice.SPEED_MAX > hard and rewrites < REWRITES:
                max_syl = max(3, int(director._syll(s["text"]) * target / nat * (0.95 - 0.05 * rewrites)))
                ctx = (f"SLOT {s['id']} {target:.2f}s (hard max {hard:.2f}s); it spoke in {nat:.2f}s. Script so far: "
                       + " | ".join(x["text"] for x in S))
                new = shorten(p, s["text"], max_syl, ctx, rules)
                job.log(f"{s['id']}: {nat:.2f}s natural > {hard:.2f}s max -> rewrite: {new}")
                if new and new != s["text"]:
                    s["text"], rewrites = new, rewrites + 1
                    continue
            break
        speed = 1.0
        if nat > target * 1.05:
            speed = min(voice.SPEED_MAX, nat / target)
        elif nat < target * 0.82:
            speed = max(voice.SPEED_MIN, nat / target)
        n = (takes_n or TAKES) - (1 if speed == 1.0 else 0)
        with ThreadPoolExecutor(min(n, voice.MAX_CONCURRENT)) as ex:
            takes = ([probe] if speed == 1.0 else []) + list(ex.map(lambda _: one(speed, s["text"]), range(n)))
        syl = director._syll(s["text"])
        for t in takes:
            t["fits"] = t["voiceSec"] <= hard and t["voiceSec"] >= 0.75 * target
            t["rate"] = round(syl / max(t["voiceSec"], 0.1), 2)
            cont = abs(voice.st(t.get("f0Start")) - voice.st(prev_end_hz)) if prev_end_hz and t.get("f0Start") else 0.0
            near = abs(t["medSt"] - his["medSt"]) if his and t.get("medSt") is not None else 0.0
            rush = max(0.0, t["rate"] / max(s["hisRate"], 0.1) - 1.05) * 10
            t["score"] = round(cont + 0.7 * near + rush, 2)
        ranked = sorted([t for t in takes if t["fits"]], key=lambda t: t["score"]) + \
            sorted([t for t in takes if not t["fits"]], key=lambda t: abs(t["voiceSec"] - target))
        pick = ranked[0]
        prev_end_hz = pick.get("f0End") or prev_end_hz
        s.update(pick={k2: pick.get(k2) for k2 in ("seed", "speed", "voiceSec", "rate", "f0Hz", "f0Start", "f0End",
                                                     "rangeSt", "db", "score", "fits")},
                 takes=[{k2: t.get(k2) for k2 in ("seed", "speed", "voiceSec", "rate", "f0Hz", "score", "fits")}
                        for t in takes],
                 rewrites=rewrites, hisPitch=his and his["f0Hz"], hisDb=round(his_db, 1), _path=pick["path"])
        job.log(f"{s['id']}: picked {pick['voiceSec']:.2f}s of {target:.2f}s (max {hard:.2f}), speed {pick['speed']}, "
                f"{pick['rate']} syl/s vs his {s['hisRate']}, f0 {pick.get('f0Hz')} vs his {his and his['f0Hz']} Hz, "
                f"score {pick['score']} (of {len(takes)} takes)")

    return _finish(job, p, t0, t1, S, brief, rules, name, cues, script.note, vname, cloned)


def _finish(job: Job, p: dict, t0: float, t1: float, S: list[dict], brief: str, rules: str, name: str, cues: list,
            note: str, vname: str, cloned: bool) -> dict:
    """Assemble the picked takes (S[i]['_path']) on the window timeline and write asset + alignment + script docs."""
    import soundfile as sf
    pid = p["id"]
    pdir = storage.project_dir(pid)
    adir = pdir / "assets"
    work = adir / f"_{name}_takes"
    # ---- assemble the dry vocal on the window timeline, levels following his per-sentence loudness
    n = int(round((t1 - t0) * SR))
    track = np.zeros(n, np.float32)
    his_med = float(np.median([s["hisDb"] for s in S]))
    cursor = 0
    align = []
    for s in S:
        x, _ = sf.read(s["_path"], dtype="float32")
        rel = float(np.clip(s["hisDb"] - his_med, -3, 3))  # his own dynamics between sentences, gently
        gain_db = (-20.0 + rel) - s["pick"]["db"]
        x = x * 10 ** (gain_db / 20)
        i0 = max(cursor, int(round((s["start"] - t0 - LEAD) * SR)))
        i1 = min(n, i0 + len(x))
        track[i0:i1] += x[: i1 - i0]
        cursor = i1
        on = (i0 / SR) + LEAD
        off = on + s["pick"]["voiceSec"]
        align.append({"slot": s["id"], "text": s["text"], "gloss": s["gloss"], "original": s["original"],
                      "origStart": s["start"], "origEnd": s["end"], "start": round(t0 + on, 3), "end": round(t0 + off, 3),
                      "windowStart": round(on, 3), "windowEnd": round(off, 3), "levelDb": round(-20.0 + rel, 1),
                      "rate": s["pick"]["rate"], "hisRate": s["hisRate"], "f0Hz": s["pick"]["f0Hz"],
                      "hisF0Hz": s["hisPitch"], "speed": s["pick"]["speed"], "rewrites": s["rewrites"],
                      "takes": s["takes"]})
        if i1 - i0 < len(x):
            job.log(f"WARNING slot {s['id']} runs past the window end by {(len(x) - (i1 - i0)) / SR:.2f}s")
    peak = float(np.abs(track).max())
    if peak > 0.95:
        track *= 0.95 / peak
    aid = storage.new_id("a")
    out = adir / f"{aid}.wav"
    sf.write(out, track, SR, subtype="PCM_16")
    for s in S:
        src = Path(s.pop("_path"))
        dst = adir / f"_{name}_{aid}_{s['id']}.wav"  # keep the picked takes (inspection / remix)
        if src.parent == work:
            src.replace(dst)
        else:
            import shutil
            shutil.copyfile(src, dst)
    if work.exists():
        for f in work.glob("*.wav"):
            f.unlink()
        work.rmdir()

    # ---- QA: consistency across sentences
    rates = [a["rate"] / max(a["hisRate"], 0.1) for a in align]
    f0s = [a["f0Hz"] for a in align if a["f0Hz"]]
    qa = {"rateVsHis": [round(r, 2) for r in rates],
          "rateSpread": round(float(np.std([a["rate"] for a in align])), 2),
          "f0Hz": f0s, "f0SpreadSt": round(float(np.std([voice.st(f) for f in f0s])), 2) if f0s else None,
          "levels": [a["levelDb"] for a in align], "speeds": [a["speed"] for a in align],
          "notes": []}
    for a, r in zip(align, rates):
        if r > 1.12:
            qa["notes"].append(f"slot {a['slot']} is {r:.2f}x his pace (faster)")
        elif r < 0.75:
            qa["notes"].append(f"slot {a['slot']} is {r:.2f}x his pace (slower)")
    full_text = " ".join(a["text"] for a in align)
    alignment = {"projectId": pid, "window": {"start": t0, "end": t1, "duration": round(t1 - t0, 3)},
                 "sampleRate": SR, "voice": {"name": vname, "cloned": cloned, "model": voice.TTS_MODEL,
                                             **voice.VOICE_SETTINGS},
                 "sentences": align, "qa": qa, "note": note}
    storage.write_json(adir / f"{aid}.alignment.json", alignment)
    replace = {"mode": "full", "start": t0, "end": t1, "speechStart": align[0]["start"], "speechEnd": align[-1]["end"],
               "text": full_text, "original": " ".join(s["original"] for s in S), "before": "", "after": "",
               "takes": [aid], "joins": {"beforeHz": None, "afterHz": None},
               "alignment": storage.files_url(pid, f"assets/{aid}.alignment.json")}
    asset = {"id": aid, "projectId": pid, "kind": "audio", "source": "generated",
             "url": storage.files_url(pid, f"assets/{out.name}"), "label": f"{'Cloned' if cloned else 'Stock'} voice · "
             f"{name} script {t0:.2f}-{t1:.2f}s", "durationSec": round(t1 - t0, 3), "voice": vname,
             "window": {"start": t0, "end": t1}, "alignment": replace["alignment"], "text": full_text,
             "replace": replace, "createdAt": storage.now_iso()}
    storage.add_asset(pid, asset)
    speech_m = next((m for m in p["moments"] if m["lane"] in ("speech", "cta") and m["end"] > t0 and m["start"] < t1),
                    None)
    item = {"id": f"v-{name}", "momentId": speech_m["id"] if speech_m else p["moments"][0]["id"],
            "change": f"Re-voice {t0:.2f}-{t1:.2f}s with the new {name} script (cloned voice)",
            "original": replace["original"], "newLine": full_text,
            "asset": {"kind": "generate", "label": asset["label"], "assetId": aid},
            "methods": ["voice", "lipsync"], "difficulty": "ok", "enabled": True, "replace": replace}
    doc = {"projectId": pid, "name": name, "createdAt": storage.now_iso(), "brief": brief, "rules": rules,
           "window": alignment["window"], "cues": cues, "assetId": aid, "audio": asset["url"],
           "audioPath": str(out), "alignmentPath": str(adir / f"{aid}.alignment.json"),
           "sentences": [{k2: a[k2] for k2 in ("slot", "text", "gloss", "original", "origStart", "origEnd", "start",
                                               "end", "rate", "hisRate", "speed")} for a in align],
           "qa": qa, "planItem": item, "note": note}
    storage.write_json(pdir / f"{name}_script.json", doc)
    txt = [f"{name} script · {p['title']} · window {t0:.2f}-{t1:.2f}s (t=0 at {t0:.2f})", ""]
    for a in align:
        txt += [f"[{a['start']:.2f}-{a['end']:.2f}] (window {a['windowStart']:.2f}-{a['windowEnd']:.2f}) {a['text']}",
                f"    EN: {a['gloss']}", f"    was [{a['origStart']:.2f}-{a['origEnd']:.2f}]: {a['original']}", ""]
    (pdir / f"{name}_script.txt").write_text("\n".join(txt))
    job.log(f"wrote {out.name} ({t1 - t0:.2f}s), {name}_script.json/.txt; rate vs his {qa['rateVsHis']}, "
            f"f0 spread {qa['f0SpreadSt']} st")
    return {"assetId": aid, "assetIds": [aid], "audio": asset["url"], "script": doc["sentences"], "qa": qa,
            "planItem": item}


def remix(job: Job, p: dict, name: str, picks: dict[str, str], window: tuple[float, float] | None = None,
          take_name: dict[str, str] | None = None) -> dict:
    """Re-assemble from the kept picked takes of earlier runs: picks = {slot: assetId of the run to take it from}.
    window overrides the (first) run's window; take_name maps an assetId to the script name it was made under."""
    import soundfile as sf
    pdir = storage.project_dir(p["id"])
    adir = pdir / "assets"
    S, base = [], None
    for slot, ref in picks.items():
        aid, src_slot = (ref.split(":", 1) + [slot])[:2]  # "assetId" or "assetId:slotInThatRun"
        al = storage.read_json(adir / f"{aid}.alignment.json")
        if not al:
            raise JobFailed(f"no alignment for {aid}")
        base = base or al
        e = next(x for x in al["sentences"] if x["slot"] == src_slot)
        f = adir / f"_{(take_name or {}).get(aid, name)}_{aid}_{src_slot}.wav"
        x, _ = sf.read(f, dtype="float32")
        S.append({"id": slot, "start": e["origStart"], "end": e["origEnd"], "original": e["original"], "text": e["text"],
                  "gloss": e["gloss"], "hisRate": e["hisRate"], "hisPitch": e["hisF0Hz"], "rewrites": e["rewrites"],
                  "takes": e["takes"], "_path": f, "hisDb": _his_level(voice.reference_audio(p), e["origStart"], e["origEnd"]),
                  "pick": {"voiceSec": round(e["end"] - e["start"], 3), "rate": e["rate"], "f0Hz": e["f0Hz"],
                           "speed": e["speed"], "db": _rms_db(x)},
                  "from": aid})
    S.sort(key=lambda x: x["start"])
    w = {"start": window[0], "end": window[1]} if window else base["window"]
    doc = storage.read_json(pdir / f"{name}_script.json") or {}
    job.log("remix: " + ", ".join(f"{x['id']} from {x['from']}" for x in S))
    return _finish(job, p, w["start"], w["end"], S, doc.get("brief", ""), doc.get("rules", ""), name,
                   doc.get("cues", []), f"remix of {sorted(set(picks.values()))}", base["voice"]["name"],
                   base["voice"]["cloned"])
