"""Dev server for Discover on :8002 (main backend app + this router, until main.py includes it).
Run from repo root:  .venv/bin/python -m backend.app.discover.dev"""
import uvicorn

from backend.app.discover import router
from backend.app.main import app

if not any(getattr(r, "path", "").startswith("/api/discover") for r in app.routes):
    app.include_router(router)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8002, log_level="warning")
