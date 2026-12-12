"""Round 10 model bake-off: one first-frame still per scene, then image-to-video on each candidate model.

    .venv/bin/python -m backend.app.create.bakeoff stills          # 2 x nano-banana-pro
    .venv/bin/python -m backend.app.create.bakeoff video <model> <scene> [seconds]
    .venv/bin/python -m backend.app.create.bakeoff sheets          # contact sheets + copy to web/public/demo/create/bakeoff

Every call goes through spend.Meter (price from the pricing API first, logged in spend.json, renderId "bakeoff").
Outputs: projects/_create/bakeoff/<scene>-<model>.mp4 (cached: a re-run never pays twice).
"""
import json
import subprocess
import sys
import threading
from pathlib import Path

from .. import storage
from ..config import ROOT
from . import concepts as C
from . import spend
from .render import _dl, _ff, _nframes
from .store import ROOT_DIR

BD = ROOT_DIR / "bakeoff"
PUB = ROOT / "web" / "public" / "demo" / "create" / "bakeoff"
CAP = float(__import__("os").getenv("RECAST_BAKEOFF_USD", "3.00"))

STILLS = {
    "cat": (
        "Candid vertical smartphone photo taken by someone sitting on a couch in an ordinary lived-in Eastern European "
        "apartment living room in the evening. Laminate floor with a worn rug, a low cheap wooden TV stand against the "
        "wall on the right with a 43-inch flat TV standing on its small pedestal feet, a game controller and a plant "
        "next to it, radiator under the window, beige wallpaper, a bit of clutter. A grey tabby cat crouches low on the "
        "rug in the left foreground, ears forward, staring at the TV stand two metres away, about to bolt. Warm ceiling "
        "light mixed with blue dusk from the window, real phone-camera noise, slightly soft focus, auto exposure, "
        "ordinary and unstaged, not cinematic, not an ad. No people visible. No phone or camera interface, no text, "
        "no logos, no watermark."),
    "dad": (
        "Candid vertical smartphone photo from a phone propped on the kitchen counter at waist height. A fictional "
        "ordinary Romanian man in his mid-50s with short greying hair, a slight belly, a faded grey t-shirt and an old "
        "striped apron stands at a small gas stove in a real cramped Eastern European apartment-block kitchen, seen "
        "three-quarters from the side, focused on cooking, not looking at the camera. He holds a wooden spatula over a "
        "frying pan with onions. White tiled backsplash with a few stains, pine wall cabinets, a small old silver "
        "portable radio on the counter near him, dish rack, window with a net curtain. Flat afternoon daylight from the "
        "window plus a ceiling light, real phone-camera noise, ordinary, unflattering, unstaged, not cinematic. He does "
        "not resemble any celebrity, musician or real person. No phone or camera interface, no text, no logos, "
        "no watermark."),
}

MOTION = {
    "cat": (
        "Real handheld smartphone footage, recorded at normal real-time speed, NOT slow motion. Without warning the "
        "tabby cat explodes into a full sprint across the rug, leaps up onto the TV stand in one quick bound, and its "
        "momentum shoves the flat TV so it tips over backwards off the stand and crashes down. Fast, abrupt, "
        "realistic cat speed and real physics, the TV falls with real weight. The person filming jolts slightly, the "
        "handheld frame shakes a little. Same room, same lighting throughout. Sound: claws scrabbling on the floor, a "
        "thump, a loud crash. No music, no slow motion, no text, no camera interface."),
    "dad": (
        "Real smartphone footage from a phone propped still on the counter, recorded at normal real-time speed, NOT "
        "slow motion. The man keeps cooking, pushing the onions around the pan with the spatula. The little radio plays "
        "an upbeat pop song and he starts, almost without noticing, to sway his hips gently and tap the spatula on the "
        "rim of the pan to the beat, with a small natural head bob, still focused on the pan. Relaxed, small, ordinary "
        "movements of a real person at home, natural hands, no big dance moves, no acting to camera, he never looks at "
        "the camera. Sound: onions sizzling, a radio playing faintly in the room. No slow motion, no text."),
}

# model key -> (endpoint, args builder, units builder). Units are in the price's own unit.
SEEDANCE = "bytedance/seedance-2.5/image-to-video"
KLING = "kling/v4/image-to-video"
H3 = "minimax/h3/image-to-video"
VEO = "fal-ai/veo3.1/image-to-video"


def _seedance_ktokens(w: int, h: int, secs: float, fps: int = 24) -> float:
    """Seedance bills tokens = w*h*fps*seconds/1024 (price unit is 1000 tokens)."""
    return round(w * h * fps * secs / 1024 / 1000, 3)


MODELS = {
    "seedance25": (SEEDANCE, lambda img, p, s: {"image_url": img, "prompt": p, "duration": str(s), "resolution": "480p",
                                                 "generate_audio": True},
                   lambda s: _seedance_ktokens(480, 864, s)),
    "kling4": (KLING, lambda img, p, s: {"start_image_url": img, "prompt": p, "duration": s, "resolution": "720p"},
               lambda s: s),
    "h3": (H3, lambda img, p, s: {"image_url": img, "prompt": p, "duration": s, "resolution": "768P",
                                  "prompt_expansion_mode": "disabled"},
           lambda s: s),
    "veo31": (VEO, lambda img, p, s: {"image_url": img, "prompt": p, "duration": f"{s}s", "resolution": "720p",
                                      "aspect_ratio": "9:16", "generate_audio": True,
                                      "negative_prompt": "slow motion, text, captions, logo, watermark, phone UI"},
              lambda s: s),
}


class _Log:
    def __init__(self):
        self.f = BD / "log.txt"

    def log(self, msg: str):
        print(msg, flush=True)
        with open(self.f, "a") as fh:
            fh.write(msg + "\n")


_meter = None
_mlock = threading.Lock()


def meter() -> spend.Meter:
    global _meter
    with _mlock:
        if _meter is None:
            BD.mkdir(parents=True, exist_ok=True)
            m = spend.Meter(_Log(), "bakeoff", "bakeoff", cap=CAP)
            m.spent = round(sum(x["cost"] for x in storage.read_json(spend.LEDGER, []) or []
                                if x.get("renderId") == "bakeoff"), 4)
            _meter = m
    return _meter


def _urls() -> dict:
    return storage.read_json(BD / "stills.json", {}) or {}


def stills():
    BD.mkdir(parents=True, exist_ok=True)
    urls = _urls()
    for scene, prompt in STILLS.items():
        if (BD / f"{scene}.jpg").exists() and scene in urls:
            continue
        out = meter().run(C.NANO, {"prompt": prompt, "aspect_ratio": "9:16", "resolution": "2K", "num_images": 1,
                                   "output_format": "jpeg"}, 1, f"still {scene}")
        urls[scene] = out["images"][0]["url"]
        _dl(urls[scene], BD / f"{scene}.jpg")
        storage.write_json(BD / "stills.json", urls)
    return urls


def video(model: str, scene: str, secs: int) -> Path:
    out = BD / f"{scene}-{model}.mp4"
    if out.exists():
        return out
    endpoint, args, units = MODELS[model]
    img = _urls()[scene]
    r = meter().run(endpoint, args(img, MOTION[scene], secs), units(secs), f"{scene} {model} {secs}s")
    _dl(r["video"]["url"], out)
    info = _probe(out)
    meter().job.log(f"{out.name}: {info}")
    return out


def _probe(p: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(p)],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    s = (d.get("streams") or [{}])[0]
    return {"w": s.get("width"), "h": s.get("height"), "fps": s.get("r_frame_rate"),
            "dur": float((d.get("format") or {}).get("duration") or 0)}


def sheet(p: Path, n: int = 12, cols: int = 6) -> Path:
    """n evenly spaced frames, frame number + time burned in: judge speed/physics/hands at a glance."""
    out = p.with_name(p.stem + "-contact.jpg")
    nf = _nframes(p)
    step = max(1, nf // n)
    _ff(["-i", str(p), "-vf",
         f"select=not(mod(n\\,{step})),scale=270:-2,"
         f"drawtext=fontfile=/System/Library/Fonts/Menlo.ttc:text='%{{n}} %{{pts\\:hms}}':x=6:y=6:fontsize=16:"
         f"fontcolor=yellow:box=1:boxcolor=black@0.6,tile={cols}x{(n + cols - 1) // cols}",
         "-frames:v", "1", "-q:v", "3", str(out)])
    return out


def sheets():
    import shutil
    PUB.mkdir(parents=True, exist_ok=True)
    for p in sorted(BD.glob("*.mp4")):
        s = sheet(p)
        shutil.copy2(p, PUB / p.name)
        shutil.copy2(s, PUB / s.name)
        print(p.name, _probe(p))
    for scene in STILLS:
        if (BD / f"{scene}.jpg").exists():
            shutil.copy2(BD / f"{scene}.jpg", PUB / f"{scene}-still.jpg")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "stills":
        print(stills())
    elif cmd == "video":
        print(video(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 4))
    elif cmd == "sheets":
        sheets()
