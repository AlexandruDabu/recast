"""Seed the Create demo song (local demo only; the jury's material, allowed by the event):
    .venv/bin/python -m backend.app.create.seed
The Motans' most-viewed official video on YouTube (picked by view count with yt-dlp search, 2026-12-12):
'The Motans feat. Irina Rimes - POEM' (6HCnT_NqrQI, ~82.9M views). Audio only, kept in projects/_create/."""
import subprocess
import sys

from backend.app import jobs
from backend.app.create import store
from backend.app.create.api import new_song

SONGS = {}
SONG = {"id": "motans-poem", "title": "POEM (feat. Irina Rimes)", "artist": "The Motans",
        "url": "https://www.youtube.com/watch?v=6HCnT_NqrQI",
        "brief": "Romanian pop ballad duet, huge in RO/MD. Goal: get the chorus used in TikTok/Reels by 18-30 year "
                 "olds (couples, late-night feelings, 'poem' captions). Fictional people only."}


SONGS["motans-poem"] = SONG
SONGS["motans-jackpot"] = {
    "id": "motans-jackpot", "title": "Jackpot", "artist": "The Motans",
    "url": "https://www.youtube.com/watch?v=FvR0PUXKhrg",  # official video, ~33.8M views
    "brief": "Upbeat Romanian pop by The Motans (fits the hackathon 'Jackpot' track). Goal: fun, chaotic, relatable "
             "TikTok/Reels content (pets, family, fails) where the chorus is the payoff. Fictional people only."}


def main(sid: str = "motans-poem"):
    SONG = SONGS[sid]
    d = store.sdir(sid)
    src = d / "source.mp3"
    if not src.exists():
        d.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(__import__("pathlib").Path.home() / ".local/bin/uvx"), "yt-dlp", "-f", "bestaudio", "-x",
                        "--audio-format", "mp3", "--audio-quality", "0", "-o", str(d / "source.%(ext)s"), SONG["url"]],
                       check=True)
    if not store.load(sid):
        new_song(sid, SONG["title"], SONG["artist"], SONG["brief"], SONG["url"])
    job = jobs.Job("analyze", store.JOB_PID)
    job.data["songId"] = sid
    store.spawn(job, "analyze", {"songId": sid, "src": str(src)})
    store.update(sid, jobId=job.id, status="analyzing")
    print(job.id)


if __name__ == "__main__":
    sys.exit(main(*(sys.argv[1:2] or ["motans-poem"])))
