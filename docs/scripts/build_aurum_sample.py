"""Build the presentable Studio sample `selly-aurum`: one 10 s shoot, every cut as a version.

v1 AURUM bag (product only) · v2 AURUM + Romanian line + sync-3 lips · v3 English version · v4 Chio (same shoot, another brand).
A version is listed only when its video exists. Idempotent: re-run after new renders land.
usage: .venv/bin/python docs/scripts/build_aurum_sample.py
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "projects/selly-promo"
DST = ROOT / "projects/selly-aurum"
PID = "selly-aurum"
REVIEW = ROOT / "web/public/demo/review"
HERO = ROOT / "projects/_engine/intro_hero"

ORIGINAL = ("De sărbători, o grămadă de bunătăți din gama asta de lux, de obicei pe bază de dulce se merge în de lux, "
            "dar mie îmi plac foarte mult și aceste chipsuri sărate, așa mai premium")
ORIGINAL_EN = ("For the holidays, loads of goodies from this luxury range. Usually people go for sweet stuff, "
               "but I really like these salty chips too, kind of more premium.")
RO = {  # review voice -> (line, English gloss)
    "ro": ("De Sărbători, AURUM mi-a trimis o grămadă de bunătăți. De obicei lumea merge pe dulce, dar eu, sincer, mor după chipsurile astea cu trufe negre. Altă viață.",
           "For the holidays, AURUM sent me a ton of goodies. Usually people go for sweet, but honestly, I'm obsessed with these black truffle chips. A whole other level."),
    "v3a": ("Băi, AURUM Sărbători, dragi prieteni! Dar eu-s pe sărat... chipsuri cu trufe negre și sare de mare! Frate, nu-s chipsuri obișnuite!",
            "Yo, AURUM holiday collection, my friends! But I'm a salty guy... black truffle and sea salt chips! Bro, these aren't ordinary chips!"),
    "v3b": ("Dragi prieteni, AURUM Sărbători! Toți iau dulce, eu-s pe sărat: chipsuri cu trufe negre și sare de mare! Frate, nu-s chipsuri obișnuite!",
            "Dear friends, AURUM holidays! Everyone goes sweet, I'm on salty: black truffle and sea salt chips! Bro, these aren't ordinary chips!"),
    "v2": ("Dragi prieteni, AURUM Sărbători! Toți iau dulce, eu-s pe sărat: chipsuri cu trufe negre și sare de mare! Frate, nu-s chipsuri obișnuite!",
           "Dear friends, AURUM holidays! Everyone goes sweet, I'm on salty: black truffle and sea salt chips! Bro, these aren't ordinary chips!"),
}
EN_DEFAULT = "AURUM sent me a whole holiday box. Everyone goes for the sweets, but honestly? I'm a chips guy. Black truffle. Kinda fancy."


def item(pid, moment, change, methods, difficulty="ok", **kw):
    return {"id": pid, "momentId": moment, "change": change, "methods": methods, "difficulty": difficulty, "enabled": True, **kw}


BAG = [
    item("p1", "blue-chips-bag", "Swap the handheld Deluxe Blue Chips bag for AURUM black truffle & sea salt chips, front and back, through every turn of the bag. The chip he pulls out turns golden too.",
         ["ai-video"], "risky", confirmCost=True, asset={"kind": "generate", "label": "AURUM black truffle & sea salt chips, gold foil bag"}),
    item("p2", "blue-chips-logo", "Replace the Deluxe wordmark and 'BLUE CHIPS Salted' label with the AURUM label.", ["ai-video"], "risky", confirmCost=True),
]


def voice_item(line, gloss, lang):
    what = "in Romanian" if lang == "ro" else "translated to English"
    return item("p3", "deluxe-range-pitch",
                f"Rewrite his line for AURUM {what}, re-voiced in his cloned voice, lips re-synced with sync-3. In English: “{gloss}”",
                ["voice", "lipsync"], original=ORIGINAL, newLine=line)


def copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists() or dst.stat().st_size != src.stat().st_size or dst.stat().st_mtime < src.stat().st_mtime:
        shutil.copy2(src, dst)


def main():
    DST.mkdir(exist_ok=True)
    for name in ["source.mp4", "poster.jpg", "audio.mp3", "transcript.json"]:
        copy(SRC / name, DST / name)
    for d in ["analysis", "frames"]:
        if not (DST / d).exists():
            shutil.copytree(SRC / d, DST / d)

    p = json.loads((SRC / "project.json").read_text())
    p.update({
        "id": PID,
        "title": "AURUM sample // one shoot, every cut (10s)",
        "video": f"/files/{PID}/source.mp4",
        "poster": f"/files/{PID}/poster.jpg",
        "notice": "Presentation sample: Selly's real 10 s sponsor read (Lidl Deluxe), recast for a fictional AURUM brand, in Romanian and English, plus a Chio cut from the same shoot.",
    })
    p["transcript"] = [{**t, "translation": ORIGINAL_EN} for t in p.get("transcript", [])]
    (DST / "project.json").write_text(json.dumps(p, ensure_ascii=False, indent=1))

    # which Romanian cut: the user's pick when it exists, else the earlier one
    ro_key = next((k for k in ["v3b", "ro", "v3a", "v2"] if (REVIEW / f"promo-final-{k}.mp4").exists()), None)
    en_meta = HERO / "promo10_en.json"
    en = json.loads(en_meta.read_text()) if en_meta.exists() else {}
    en_line = en.get("line", EN_DEFAULT) if not en.get("superseded") else EN_DEFAULT
    chio = json.loads((SRC / "renders/r69429b297e/render.json").read_text())["plan"]
    for it in chio:
        it["enabled"] = True
        if "ai-video" in it["methods"]:
            it["confirmCost"] = True

    versions = [
        ("raurum1bag", HERO / "promo_bag10_fixed.mp4", BAG, "2026-12-12T13:20:00Z", "AURUM · product swap only (original voice)"),
        ("raurum2ro", REVIEW / f"promo-final-{ro_key}.mp4" if ro_key else None, BAG + [voice_item(*RO[ro_key], "ro")] if ro_key else [], "2026-12-12T14:20:00Z",
         "AURUM · new Romanian line, his voice, sync-3 lips"),
        ("raurum3en", REVIEW / "promo-final-en.mp4", BAG + [voice_item(en_line, en_line, "en")], "2026-12-12T16:40:00Z", "AURUM · English version, his voice, sync-3 lips"),
        ("rchio4", REVIEW / "chio-bag.mp4", chio, "2026-12-12T16:30:00Z", "Chio · same shoot, another brand"),
    ]
    rdir = DST / "renders"
    keep = set()
    for v, (rid, video, plan, at, title) in enumerate(versions, 1):
        if not video or not video.exists():
            print(f"v{v} {rid}: not ready")
            continue
        copy(video, rdir / rid / "output.mp4")
        render = {"id": rid, "projectId": PID, "version": v, "status": "done", "plan": plan, "createdAt": at,
                  "output": f"/files/{PID}/renders/{rid}/output.mp4", "title": title, "sample": True}
        (rdir / rid / "render.json").write_text(json.dumps(render, ensure_ascii=False, indent=1))
        keep.add(rid)
        print(f"v{v} {rid}: {video.relative_to(ROOT)}")
    for d in rdir.iterdir():
        if d.name not in keep:
            shutil.rmtree(d)

    plan = versions[2][2] if (rdir / "raurum3en").exists() else versions[1][2] or BAG
    (DST / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    hello = json.loads((SRC / "chat.json").read_text())[0]
    chat = [
        {**hello, "text": hello["text"].replace("Selly Show // sponsor read (10s)", p["title"])},
        {"id": "s-u1", "role": "user", "at": "13:12:00", "text": "make this an AURUM holiday ad: truffle chips instead of the Deluxe bag, and rewrite his line for AURUM"},
        {"id": "s-d1", "role": "director", "at": "13:12:04",
         "text": "Planned the AURUM swap: the handheld bag and its label become AURUM black truffle & sea salt (AI video, every turn of the bag), and his line is rewritten for AURUM in his voice with sync-3 lips. The desserts on the desk stay as they are. v1 is the product only, v2 adds the new line.",
         "log": ["map: aurum -> blue-chips-bag, blue-chips-logo, deluxe-range-pitch", "asset: generate AURUM gold foil bag", "qa: no frame of the old bag left, loose chip recoloured"]},
        {"id": "s-u2", "role": "user", "at": "16:30:00", "text": "now the same ad in English, for a US audience"},
        {"id": "s-d2", "role": "director", "at": "16:30:03",
         "text": "Translated the read to natural English, re-voiced in his own cloned voice and re-synced his lips with sync-3. Same shoot, same bag: v3.",
         "log": ["translate: ro -> en, fit to 9.98 s", "voice: his clone, English", "lipsync: sync-3"]},
        {"id": "s-u3", "role": "user", "at": "16:31:00", "text": "and one for Chio chips with salt"},
        {"id": "s-d3", "role": "director", "at": "16:31:02", "text": "Same shoot recast for Chio: bag, label and line. v4.",
         "log": ["map: chio swap -> blue-chips-bag, blue-chips-logo, deluxe-range-pitch"]},
    ]
    (DST / "chat.json").write_text(json.dumps(chat, ensure_ascii=False, indent=1))
    print("plan + chat written; open http://localhost:3000/studio/selly-aurum")


if __name__ == "__main__":
    main()
