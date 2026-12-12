"""Typical views: ONE rule for every views number that feeds fit, pricing or value (scan rate/value/rateInputs,
Discover avgViews + views-based engagement, the negotiator's expected views).

1. Drop pinned posts (pins are the creator's top hits). Platform flag when the source has one (`pinned` True/False);
   otherwise, for posts in profile order, leading posts listed before a newer post are pins (max 3).
2. Drop unsettled posts, younger than SETTLE_DAYS (their counts are still climbing). If that leaves nothing, the
   unsettled posts are used and the basis says `unsettled: true`.
3. n >= 10: 10% trimmed mean (drop the top and bottom 10%). n < 10: median.

posts: [{views, likes?, ts (epoch s) | postedAt (ISO), pinned?: bool | None}], in profile order when ordered=True."""
import statistics
import time
from datetime import datetime, timezone

SETTLE_DAYS = 7
TRIM = 0.10
MIN_TRIM_N = 10
MAX_PINS = 3


def post_ts(p: dict) -> float | None:
    t = p.get("ts")
    if isinstance(t, (int, float)) and t > 0:
        return float(t)
    s = p.get("postedAt") or (t if isinstance(t, str) else None)
    if isinstance(s, str) and s:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    return None


def pinned_by_order(posts: list[dict]) -> set[int]:
    """Indices of pins when the platform gave no flag. Profiles list pins first, then newest first, so every post
    listed before the newest of the first MAX_PINS+1 posts is a pin."""
    head = [(i, post_ts(p)) for i, p in enumerate(posts[:MAX_PINS + 1])]
    known = [(i, t) for i, t in head if t is not None]
    if len(known) < 2:
        return set()
    newest = max(known, key=lambda x: x[1])[0]
    return set(range(newest))


def typical(posts: list[dict], key: str = "views", ordered: bool = True,
            now: float | None = None) -> tuple[int | None, dict, list[dict]]:
    """-> (typical value | None, basis {n, excludedPinned, excludedFresh, trimmed, method, median}, posts used)."""
    now = now or time.time()
    if any(isinstance(p.get("pinned"), bool) for p in posts):
        pins = {i for i, p in enumerate(posts) if p.get("pinned")}
    else:
        pins = pinned_by_order(posts) if ordered else set()

    def has(p):
        v = p.get(key)
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0

    rest = [p for i, p in enumerate(posts) if i not in pins and has(p)]
    pinned_n = sum(1 for i in pins if i < len(posts) and has(posts[i]))
    settled, fresh = [], []
    for p in rest:
        t = post_ts(p)
        (fresh if t is not None and (now - t) < SETTLE_DAYS * 86400 else settled).append(p)
    basis = {"n": 0, "excludedPinned": pinned_n, "excludedFresh": len(fresh), "trimmed": 0, "method": None, "median": None}
    use = settled
    if not use and fresh:
        use = fresh
        basis.update(excludedFresh=0, unsettled=True)
    if not use:
        return None, basis, []
    use = sorted(use, key=lambda p: p[key])
    vals = [float(p[key]) for p in use]
    basis["n"] = len(vals)
    basis["median"] = int(round(statistics.median(vals)))
    if len(vals) >= MIN_TRIM_N:
        k = int(len(vals) * TRIM)
        kept = use[k:len(use) - k]
        basis.update(method="trimmed_mean", trimmed=2 * k)
        value = statistics.fmean(float(p[key]) for p in kept)
    else:
        kept = use
        basis["method"] = "median"
        value = statistics.median(vals)
    return int(round(value)), basis, kept


def typical_views(posts: list[dict], ordered: bool = True, now: float | None = None):
    return typical(posts, "views", ordered, now)


def describe(basis: dict, what: str = "views") -> str:
    """'10% trimmed mean of 28 settled posts (2 under 7 days, 1 pinned excluded)'."""
    if not basis or not basis.get("n"):
        return f"no {what} reported"
    how = (f"10% trimmed mean of {basis['n']} " if basis["method"] == "trimmed_mean" else f"median of {basis['n']} ")
    how += "posts (none settled yet: all under 7 days old)" if basis.get("unsettled") else "settled posts"
    ex = []
    if basis.get("excludedFresh"):
        ex.append(f"{basis['excludedFresh']} under {SETTLE_DAYS} days")
    if basis.get("excludedPinned"):
        ex.append(f"{basis['excludedPinned']} pinned")
    return how + (f" ({', '.join(ex)} excluded)" if ex else "")
