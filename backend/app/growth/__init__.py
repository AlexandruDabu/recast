"""Growth features: Creator Fit Scanner (/api/scan*), AI Negotiator (/api/deals*, CONTRACT §5) and negotiator
campaigns (/api/campaigns*, CONTRACT §7).

main.py does `from .growth import router`. Any import problem in here is caught and logged so a bug in this
package can never take the main backend down; the routes are then simply missing."""
import traceback

from fastapi import APIRouter

router = APIRouter()

try:
    from .routes import router as _routes

    router.include_router(_routes)
except Exception:  # noqa: BLE001
    print("[growth] routes failed to load:", flush=True)
    traceback.print_exc()
