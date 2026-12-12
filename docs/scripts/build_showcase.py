"""Build the read-only showcase for Vercel in .deploy/web (gitignored).

1. Crawls the local backend's GET endpoints into web/showcase/snapshot.json (staging copy only).
2. Copies every referenced /files/* media and public/demo/* into the staging public/, re-encoding
   videos to fit Vercel's upload cap (≈720p, faststart). Full-quality originals stay local.
3. Prints the total size. Deploy with:  cd .deploy/web && vercel deploy --prod

usage: .venv/bin/python docs/scripts/build_showcase.py [--max-mb 95]
Needs the backend running on :8000. Never touches web/ itself.
"""
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
STAGE = ROOT / ".deploy/web"
API = "http://localhost:8000"
MAX_MB = float(sys.argv[sys.argv.index("--max-mb") + 1]) if "--max-mb" in sys.argv else 95

# videos the showcase pages actually play; projects whose source video is worth shipping
VIDEO_PROJECTS = {"selly-aurum"}
# public/demo: only what the pages reference (review page, home showcase, fixture posters)
SHIP_DEMO = re.compile(r"^(review/|showcase/|selly-(intro|outro)\.jpg$)")
VIDEO = {".mp4", ".mov", ".webm"}

snap: dict[str, object] = {}


def get(path: str):
    try:
        with urllib.request.urlopen(API + path, timeout=30) as r:
            data = json.loads(r.read())
    except Exception as e:  # missing endpoints are fine; the page shows its empty state
        print(f"  skip {path}: {e}")
        return None
    snap[path] = data
    return data


def ids(data) -> list[str]:
    items = data if isinstance(data, list) else next((v for v in (data or {}).values() if isinstance(v, list)), [])
    return [x["id"] for x in items if isinstance(x, dict) and "id" in x]


def crawl():
    get("/api/health")
    for pid in ids(get("/api/projects")):
        for sub in ["", "/renders", "/chat", "/plan", "/assets"]:
            get(f"/api/projects/{pid}{sub}")
    for sid in ids(get("/api/scan")):
        get(f"/api/scan/{sid}")
    for did in ids(get("/api/discover")):
        get(f"/api/discover/{did}")
    for cid in ids(get("/api/campaigns")):
        get(f"/api/campaigns/{cid}")
        get(f"/api/campaigns/{cid}/deals")
    for did in ids(get("/api/deals")):
        get(f"/api/deals/{did}")
        get(f"/api/deals/{did}/demographics")
    for sid in ids(get("/api/create/songs")):
        get(f"/api/create/songs/{sid}")


def file_refs(obj, out: set):
    if isinstance(obj, str):
        if obj.startswith("/files/"):
            out.add(obj.split("?")[0])
    elif isinstance(obj, dict):
        for v in obj.values():
            file_refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            file_refs(v, out)


LEGACY = {"skit", "chaos-hook", "caught-dancing"}  # formats the web hides (create.ts isLegacy)


def shown_renders() -> set[str]:
    """Create renders the page actually shows: their concept still exists and isn't a hidden v1 format."""
    keep = set()
    for k, song in snap.items():
        if re.fullmatch(r"/api/create/songs/[^/]+", k) and isinstance(song, dict):
            ok = {c["id"] for c in song.get("concepts") or [] if c.get("format") not in LEGACY}
            keep |= {r["id"] for r in song.get("renders") or [] if r.get("conceptId") in ok}
    return keep


def wanted(ref: str, keep: set[str]) -> bool:
    parts = ref.split("/")
    area, name = parts[2], parts[-1]
    if area == "_create":
        if "renders" in parts:
            return parts[parts.index("renders") + 1] in keep and not name.startswith("contact")
        return True  # song audio, covers
    if area in VIDEO_PROJECTS:
        return True
    if area.startswith("_"):  # scans / discover: thumbnails and avatars
        return Path(name).suffix.lower() not in VIDEO
    return name == "poster.jpg"  # other projects: list thumbnail only


def encode(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    w, h = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                    "-of", "csv=p=0", str(src)], capture_output=True, text=True).stdout.strip().split(",")[:2])
    scale = "scale=-2:720" if w >= h else "scale=720:-2"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", scale, "-c:v", "libx264", "-preset", "slow", "-crf", "25",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(dst)], check=True)


def shrink_image(src: Path, dst: Path):
    from PIL import Image

    dst.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(src)
    small = "/_discover/" in str(dst) or "/_scans/" in str(dst)  # grid thumbnails
    im.thumbnail((360, 360) if small else (720, 720))
    if src.suffix.lower() in (".jpg", ".jpeg"):
        im.convert("RGB").save(dst, quality=72 if small else 80, optimize=True)
    else:
        im.save(dst, optimize=True)


def place(src: Path, dst: Path):
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    ext = src.suffix.lower()
    if ext in VIDEO:
        encode(src, dst)
    elif ext in (".jpg", ".jpeg", ".png", ".webp") and (src.stat().st_size > 250_000 or "/_discover/" in str(dst)):
        shrink_image(src, dst)
    elif ext in (".mp3", ".wav") and src.stat().st_size > 2_000_000:
        dst.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ac", "2", "-b:a", "96k", str(dst.with_suffix(src.suffix))], check=True)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def main():
    print("crawl backend …")
    crawl()
    # 1. code: a clean copy of web/ without deps, builds or local media
    STAGE.mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsync", "-a", "--delete", "--exclude", "node_modules", "--exclude", ".next", "--exclude", ".vercel",
                    "--exclude", ".git", "--exclude", ".env.local", "--exclude", ".vercelignore", "--exclude", "vercel.json",
                    "--exclude", "public/demo", "--exclude", "public/files", "--exclude", "tsconfig.tsbuildinfo",
                    f"{WEB}/", f"{STAGE}/"], check=True)
    (STAGE / "showcase/snapshot.json").write_text(json.dumps(snap, ensure_ascii=False))
    if not (STAGE / ".git").exists():  # own empty repo: deploys must not carry the parent repo's commit author
        subprocess.run(["git", "init", "-q"], cwd=STAGE, check=True)
    (STAGE / "vercel.json").write_text(json.dumps({"framework": "nextjs"}))
    (STAGE / ".vercelignore").write_text(".env*\nnode_modules\n.next\ntsconfig.tsbuildinfo\n")
    print(f"snapshot: {len(snap)} endpoints, {(STAGE / 'showcase/snapshot.json').stat().st_size / 1e6:.1f} MB")

    # 2. media
    refs: set[str] = set()
    file_refs(snap, refs)
    keep = shown_renders()
    if (STAGE / "public/files").exists():
        shutil.rmtree(STAGE / "public/files")  # rebuild from the current selection
    shipped = 0
    for ref in sorted(refs):
        src = ROOT / "projects" / ref[len("/files/"):]
        if src.exists() and wanted(ref, keep):
            place(src, STAGE / "public" / ref.lstrip("/"))
            shipped += 1
    if (STAGE / "public/demo").exists():
        shutil.rmtree(STAGE / "public/demo")
    for src in sorted((WEB / "public/demo").rglob("*")):
        if src.is_file() and SHIP_DEMO.search(str(src.relative_to(WEB / "public/demo"))) and src.suffix != ".wav":
            place(src, STAGE / "public/demo" / src.relative_to(WEB / "public/demo"))
            shipped += 1
    total = sum(f.stat().st_size for f in (STAGE / "public").rglob("*") if f.is_file()) / 1e6
    print(f"media: {shipped} files, public/ = {total:.1f} MB (cap {MAX_MB} MB)")
    big = sorted(((f.stat().st_size, f) for f in (STAGE / "public").rglob("*") if f.is_file()), reverse=True)[:8]
    for s, f in big:
        print(f"  {s / 1e6:5.1f} MB  {f.relative_to(STAGE)}")
    if total > MAX_MB:
        sys.exit(f"over the cap by {total - MAX_MB:.1f} MB: trim SHIP_DEMO / VIDEO_PROJECTS")


if __name__ == "__main__":
    main()
