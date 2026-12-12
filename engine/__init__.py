"""Recast video engine: pixel/audio work (static plate swap, hero stills, speech, QA).

Public entry points (see docs/CONTRACT.md section 4):
    engine.api.render / engine.api.preview
    engine.static_plate.static_plate_swap
    engine.hero.make_hero_still
    engine.speech.replace_speech
"""
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent
REPO_ROOT = ENGINE_DIR.parent


def load_env() -> None:
    """Load keys from the repo-root .env.local (never print them)."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO_ROOT / ".env.local", override=False)
