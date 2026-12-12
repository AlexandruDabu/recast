"""Paths, env and model ids. Keys come from .env.local and are never logged."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
PROJECTS_DIR = ROOT / "projects"
CLIPS_DIR = ROOT / "clips"
PROJECTS_DIR.mkdir(exist_ok=True)

load_dotenv(ROOT / ".env.local")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
FAL_KEY = os.getenv("FAL_KEY", "")
COBALT_API_URL = os.getenv("COBALT_API_URL", "http://localhost:9000").rstrip("/")
COBALT_API_KEY = os.getenv("COBALT_API_KEY", "")

MODEL_PLANNER = "claude-opus-5-5"   # merge (Promo Map) + Director
MODEL_VISION = "claude-sonnet-5-5"  # frame batches

UVX = str(Path.home() / ".local/bin/uvx")
FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

CORS_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
MAX_SECONDS = 10.0  # every clip (upload, URL import, demo) is cut to at most this many seconds
