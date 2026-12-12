"""Discover: find creators that fit a brief, with real platform metrics (CONTRACT §6).
main.py: `from .discover import router as discover_router; app.include_router(discover_router)`."""
from .api import router

__all__ = ["router"]
