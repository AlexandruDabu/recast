"""Growth dev server on :8001 (the full backend app incl. the growth router; no --reload, so edits elsewhere in
backend/ don't kill running scans). Run from the repo root:
    .venv/bin/python -m backend.app.growth.dev            # serves on 127.0.0.1:8001
GROWTH_DEV_DIR=/path/containing/growth  -> load the growth package from there instead (dev-time only)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(port: int = 8001):
    import backend.app as pkg

    override = os.getenv("GROWTH_DEV_DIR")
    if override:
        pkg.__path__.insert(0, override)
    import uvicorn

    from backend.app.main import app

    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("GROWTH_PORT", port)), log_level="info")


if __name__ == "__main__":
    main()
