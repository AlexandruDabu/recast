"""Round 10c US UGC batch on motans-jackpot (outfit, aux, caught, recommend). python -m backend.app.create.us_batch stills [keys] / render [keys]. Render ids live in projects/_create/batch4.json."""
import sys, json
from concurrent.futures import ThreadPoolExecutor
from backend.app import storage, jobs, health
from backend.app.create import store, concepts as C, render as RR, spend

SID = "motans-jackpot"
NOTXT = "No text, no logos, no labels, no brand names, no readable writing anywhere."
REAL = "Real iPhone photo, natural skin texture with pores, slight phone noise, ordinary, not a photoshoot, not retouched."
CONCEPTS = {
 "outfit": {"id": "cus1outfit1", "format": "cut-drop", "title": "8pm vs 10pm", "hookLine": "me at 8pm vs me at 10pm",
  "hookAll": True, "out": "ugc-1-outfit",
  "shots": [
   {"secs": 4, "use": 3.6, "still": (
     "Candid iPhone mirror selfie, vertical 9:16. A fictional American woman in her early 20s stands in front of a "
     "full-length mirror in her small bedroom in the evening, holding her phone at chest height to film herself; the "
     "phone (plain, in a clear case) and her hand are clearly visible in the mirror and her face is fully visible above "
     "it. Baggy grey sweatpants, an oversized grey hoodie, a messy bun, no makeup, a slightly bored face. Behind her: "
     "an unmade bed with white sheets, warm fairy lights on the wall, a small clothes rack, a bedside lamp, laundry on "
     f"a chair. Warm lamp light. {REAL} She does not resemble any celebrity. {NOTXT}"),
    "prompt": ("Real iPhone mirror-selfie video, she holds the phone at chest height filming herself in the mirror, "
     "normal real-time speed, not slow motion. She stands there a little bored, sways a tiny bit side to side, blinks, "
     "shifts her weight. Small natural movements only. The phone stays in her hand and visible in the mirror the whole "
     "time. Same room, same light. No text.")},
   {"secs": 6, "use": 4.6, "still": (
     "The same woman in the same mirror, same bedroom, same framing, same camera position and the same pose, holding "
     "the same phone at chest height, now dressed to go out: a black mini dress with a cropped black leather jacket, "
     "small gold hoop earrings, her hair down in soft waves, makeup done (winged liner, glossy lips), a confident "
     "little smile. The bed, fairy lights, lamp and mirror stay exactly the same. Real iPhone photo, natural skin "
     f"texture. {NOTXT}"),
    "prompt": ("Real iPhone mirror-selfie video, she holds the phone at chest height filming herself in the mirror, "
     "normal real-time speed, not slow motion. She does one small confident turn of her hips to the side and a quick "
     "hair flick with her free hand, then smiles at her reflection. Small natural movements, nothing exaggerated. The "
     "phone stays in her hand and visible in the mirror the whole time. Same room, same light. No text.")}]},
 "aux": {"id": "cus3aux0001", "format": "cut-drop", "title": "trust me", "out": "ugc-3-aux",
  "hookLine": "she said 'trust me' and played a romanian song", "afterLine": "we get it now",
  "shots": [
   {"secs": 6, "use": 4.6, "still": (
     "Candid, slightly crooked iPhone snapshot, vertical 9:16, taken by a friend leaning on the counter at a "
     "pre-game in a small, messy American apartment kitchen in the evening: plain overhead kitchen light plus a strand "
     "of string lights, a cluttered counter, a fridge with magnets and photos. Three fictional friends in their early "
     "20s, one partly cut off by the frame edge. The woman with a dark bob holds her phone up next to a small round "
     "bluetooth speaker with an 'okay, trust me' look; the guy in a flannel shirt and the woman with long blonde hair "
     "look at each other with skeptical side-eye, the blonde half smiling. Red plastic cups, a bowl of chips, limes, a "
     "wooden spoon, bottles turned away so no labels show. Flat, ordinary phone-camera lighting, nothing cinematic, "
     f"not posed, not centered, real skin texture, slight noise. {NOTXT} None of them resembles any celebrity."),
    "prompt": ("Real iPhone video, handheld by a friend, normal real-time speed, not slow motion. The woman with the "
     "dark bob holds her phone up near the speaker and says 'trust me'; the guy and the blonde woman glance at each "
     "other with skeptical side-eye and a small eye-roll, half smiling. Small natural reactions, not acted, nobody "
     "looks into the lens. Same kitchen and the same three people throughout. No text.")},
   {"secs": 6, "use": 3.8, "still": (
     "The same three people in the same kitchen, same lighting and the same camera angle, a few seconds later: the "
     "song is playing and they love it. The blonde woman sings into the wooden spoon like a microphone, the guy has "
     "both arms up cheering, the woman with the dark bob laughs and points at the speaker with her phone in her hand. "
     f"Real party energy with ordinary human movement, real iPhone photo, natural skin texture. {NOTXT}"),
    "prompt": ("Real iPhone video, handheld by a friend, normal real-time speed, not slow motion. The song kicks in "
     "and the three friends cheer: the blonde woman sings into the wooden spoon, the guy throws his arms up and "
     "bounces a little, the woman with the dark bob laughs and dances lightly. Real party energy with normal human "
     "movement, nothing exaggerated, nobody looks into the lens. Same kitchen and the same three people. No text.")}]},
 "caught": {"id": "cus4caught1", "format": "moment", "title": "caught vibing", "out": "ugc-4-caught",
  "hookLine": "he thinks i'm not filming",
  "shots": [{"lo": 2.0, "still": (
     "Full-frame vertical 9:16 photo (just the picture itself, edge to edge, no phone interface, no record button, "
     "no borders, no black bars), seen from the doorway of a cozy small apartment kitchen in the evening. A fictional "
     "guy in his mid-20s cooks pasta at the stove with his back three-quarters to the camera: short dark hair, a grey "
     "t-shirt, stirring a steaming pot with a wooden spoon. Warm evening light from a small window with plants and a "
     "pendant lamp, open shelves with plain unlabeled jars, a cutting board with basil and garlic. Candid iPhone "
     f"snapshot, slight grain, natural skin texture, ordinary, not a photoshoot. He does not resemble any celebrity. {NOTXT}"),
    "prompt": ("Real iPhone video, handheld by his girlfriend in the doorway, normal real-time speed, not slow motion. "
     "For the first few seconds he just stirs the pasta, nodding his head slightly to music. Then he fully commits: a "
     "small shoulder shimmy with the wooden spoon in his hand, he turns, notices the camera, smiles a bit embarrassed "
     "and keeps grooving a little while stirring. Small natural movements of a real guy at home, nothing exaggerated. "
     "Same kitchen throughout. No text."),
    "moment": ("the FIRST frame where his shoulder shimmy starts (he stops only nodding and his shoulders begin to "
     "move with the spoon)")}]},
 "recommend": {"id": "cus6recom01", "format": "talk-drop", "title": "song of the week", "out": "ugc-6-recommend",
  "hookLine": "song of the week, don't argue",
  "shots": [
   {"secs": 8, "still": (
     "Candid iPhone front-camera photo, vertical 9:16, from a phone mounted on the dashboard of a parked car in "
     "daylight, facing the driver's seat. A fictional American guy in his mid-20s with short curly brown hair, light "
     "stubble and a plain navy crewneck sweatshirt sits in the driver's seat, talking to the camera mid-sentence with "
     "an easy, convincing face, one hand gesturing. Soft daylight through the windshield, trees and a parking lot "
     "outside the side window. The car's center console with a plain round volume knob is visible at the lower edge "
     f"of the frame. {REAL} He does not resemble any celebrity. {NOTXT} No screens with writing."),
    "prompt": ("Real iPhone video from the phone mounted on the dashboard, normal real-time speed, not slow motion. He "
     "talks to the camera, casual and convincing, in American English: \"Okay, I don't speak Romanian. But this song "
     "has been on repeat for three days. Listen to this part.\" Right after the last word he reaches down and turns the "
     "round volume knob up. Small natural head and hand movements while he talks. Audio: only his voice in the quiet "
     "parked car, no music, no other sounds."),
    "moment": ("his hand on the round volume knob, turning it up (the first frame where his fingers turn the knob)")},
   {"secs": 4, "use": 3.6, "trim": 0.2, "still": (
     "The same guy in the same car, same framing, same camera position and daylight, a moment later: the music is "
     "playing loud, he sits back, nodding slowly with a smug 'told you' look at the camera, one hand still near the "
     f"volume knob. Real iPhone photo, natural skin texture. {NOTXT}"),
    "prompt": ("Real iPhone video from the phone on the dashboard, normal real-time speed, not slow motion. The music "
     "is loud now; he sits back and nods slowly to the beat with a smug 'told you' look at the camera, silent, small "
     "natural movements. Same car, same daylight. No text.")}]},
}


def setup(key):
    c = dict(CONCEPTS[key], captions=[], drop=55.48, clip={"start": 50.0, "end": 60.0}, persona=None,
             why="US UGC round 10c")
    c["estCost"] = C.est_cost(c)
    s = store.load(SID)
    store.update(SID, concepts=[c] + [x for x in s.get("concepts") or [] if x["id"] != c["id"]])
    idx = storage.read_json(store.ROOT_DIR / "batch4.json", {}) or {}
    rid = idx.get(key) or storage.new_id("v")
    idx[key] = rid
    storage.write_json(store.ROOT_DIR / "batch4.json", idx)
    rd = store.sdir(SID) / "renders" / rid
    rd.mkdir(parents=True, exist_ok=True)
    if not (rd / "render.json").exists():
        store.save_render(SID, {"id": rid, "conceptId": c["id"], "status": "queued", "jobId": "",
                                "createdAt": storage.now_iso()})
    return c, rid, rd


class J:
    def __init__(self, k): self.k = k
    def log(self, m): print(f"[{self.k}] {m}", flush=True)
    def progress(self, *a): pass


def stills(key):
    c, rid, rd = setup(key)
    m = spend.Meter(J(key), SID, rid, cap=5.0)
    RR.RENDERERS[c["format"]](J(key), store.load(SID), dict(c, _stillsOnly=True), rd, m)
    return key, rid


def render(key):
    c, rid, rd = setup(key)
    job = jobs.Job("render", store.JOB_PID)
    job.data["songId"] = SID
    r = storage.read_json(rd / "render.json")
    r.update(status="queued", jobId=job.id, error=None)
    store.save_render(SID, r)
    store.spawn(job, "render", {"songId": SID, "renderId": rid})
    return key, rid, job.id


if __name__ == "__main__":
    assert health.fal_locked() is None, "fal locked"
    keys = sys.argv[2:] or list(CONCEPTS)
    if sys.argv[1] == "stills":
        with ThreadPoolExecutor(4) as ex:
            for r in ex.map(stills, keys):
                print("stills", r)
        print("total", spend.total_spent())
    elif sys.argv[1] == "render":
        for k in keys:
            print("render", render(k))
