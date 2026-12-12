"""fal spend guard for Create: price from the fal pricing API (cached 1 h) BEFORE every call, a per-video cap
(RECAST_CREATE_MAX_USD, default 4.00), a running total cap (RECAST_CREATE_TOTAL_USD, default 10.00) and a ledger
of every charge in projects/_create/spend.json."""
import math
import os
import threading
import time

import httpx

from .. import storage
from ..config import FAL_KEY
from ..jobs import JobFailed
from .store import ROOT_DIR

MAX_PER_VIDEO = float(os.getenv("RECAST_CREATE_MAX_USD", "4.00"))
MAX_TOTAL = float(os.getenv("RECAST_CREATE_TOTAL_USD", "35.00"))
PRICES = ROOT_DIR / "prices.json"
LEDGER = ROOT_DIR / "spend.json"
_lock = threading.Lock()
VEO_SECONDS = (4, 6, 8)


def price(endpoint: str) -> dict:
    """-> {unitPrice, unit} from https://api.fal.ai/v1/models/pricing (cached for an hour; backs off on 429)."""
    cache = storage.read_json(PRICES, {}) or {}
    c = cache.get(endpoint)
    if c and time.time() - c.get("at", 0) < 3600:
        return c
    for attempt in range(6):
        r = httpx.get("https://api.fal.ai/v1/models/pricing", params={"endpoint_id": endpoint},
                      headers={"Authorization": f"Key {FAL_KEY}"}, timeout=20)
        if r.status_code != 429:
            break
        time.sleep(4 * (attempt + 1))
    if r.status_code != 200 or not r.json().get("prices"):
        if c:
            return c
        raise JobFailed(f"no fal price for {endpoint} (HTTP {r.status_code}); not calling it")
    p = r.json()["prices"][0]
    c = {"unitPrice": float(p["unit_price"]), "unit": p["unit"], "currency": p.get("currency", "USD"), "at": time.time()}
    with _lock:
        cache = storage.read_json(PRICES, {}) or {}
        cache[endpoint] = c
        storage.write_json(PRICES, cache)
    return c


def estimate(endpoint: str, units: float) -> float:
    p = price(endpoint)
    u = units / 60.0 if p["unit"] == "minutes" else units
    return round(p["unitPrice"] * u, 4)


def total_spent() -> float:
    return round(sum(x.get("cost", 0) for x in storage.read_json(LEDGER, []) or []), 4)


class Meter:
    """One per render: guards and logs every fal call."""

    def __init__(self, job, song_id: str, render_id: str, cap: float = MAX_PER_VIDEO):
        self.job, self.song_id, self.render_id, self.cap = job, song_id, render_id, cap
        self.spent = 0.0
        self.reserved = 0.0
        self.models: list[str] = []

    def check(self, planned: float):
        if planned > self.cap + 1e-6:
            raise JobFailed(f"estimated ${planned:.2f} is above the ${self.cap:.2f} per-video cap")
        if total_spent() + planned > MAX_TOTAL + 1e-6:
            raise JobFailed(f"would pass the Create fal budget (${total_spent():.2f} spent of ${MAX_TOTAL:.2f})")

    def run(self, endpoint: str, args: dict, units: float, label: str, rate: float | None = None,
            rate_note: str = "") -> dict:
        """rate: a documented lower unit price for these args (e.g. Veo 3.1 without audio is half the API's
        with-audio price, per the model page); the pricing API is still checked first and both are logged."""
        import fal_client
        from .. import health
        p = dict(price(endpoint))
        if rate is not None:
            p["unitPrice"] = rate
        cost = round(p["unitPrice"] * (units / 60.0 if p["unit"] == "minutes" else units), 4)
        if rate is not None:
            self.job.log(f"fal: {label}: pricing API ${price(endpoint)['unitPrice']}/{p['unit']}, "
                         f"billed ${rate} ({rate_note})")
        with _lock:  # parallel shots: reserve before calling so the cap holds across threads
            if self.spent + self.reserved + cost > self.cap + 1e-6:
                raise JobFailed(f"{label}: ${cost:.2f} would take this video to "
                                f"${self.spent + self.reserved + cost:.2f} (cap ${self.cap:.2f})")
            if total_spent() + self.reserved + cost > MAX_TOTAL + 1e-6:
                raise JobFailed(f"{label}: Create fal budget reached (${total_spent():.2f} of ${MAX_TOTAL:.2f})")
            self.reserved = round(self.reserved + cost, 4)
            committed = self.spent + self.reserved
        self.job.log(f"fal: {label} · {endpoint} · {units:g} {p['unit']} x ${p['unitPrice']} = ${cost:.2f} "
                     f"(video ${committed:.2f} / ${self.cap:.2f})")
        t = time.time()
        try:
            out = fal_client.subscribe(endpoint, arguments=args, with_logs=False)
        except Exception as e:  # noqa: BLE001
            with _lock:
                self.reserved = round(self.reserved - cost, 4)
            if health.FAL_LOCKED_RE.search(str(e)):
                raise JobFailed(health.FAL_BALANCE_MSG) from e
            raise JobFailed(f"{label}: fal {endpoint} failed: {str(e)[:300]}") from e
        with _lock:
            self.reserved = round(self.reserved - cost, 4)
            self.spent = round(self.spent + cost, 4)
            self.models.append(endpoint)
            led = storage.read_json(LEDGER, []) or []
            led.append({"at": storage.now_iso(), "songId": self.song_id, "renderId": self.render_id,
                        "endpoint": endpoint, "label": label, "units": units, "unit": p["unit"],
                        "unitPrice": p["unitPrice"], "cost": cost, "seconds": round(time.time() - t, 1)})
            storage.write_json(LEDGER, led)
        self.job.log(f"fal: {label} done in {time.time() - t:.0f}s")
        return out


def veo_seconds(dur: float) -> int:
    """Veo 3.1 bills the requested duration: 4, 6 or 8 s."""
    return next((s for s in VEO_SECONDS if s >= dur - 1e-6), 8)


def ceil_s(dur: float) -> int:
    return int(math.ceil(dur - 1e-6))
