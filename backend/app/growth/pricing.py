"""Creator pricing for the deep scan. Every number is computed here, never by the model. Two answers:

  rate  = the likely MARKET ASK per integration: a follower-tier rate card blended 50/50 with typical settled views
          x a creator-ask CPM, plus premiums for a top creator and a proven brand-deal history.
  value = what the views are WORTH TO THE BRAND: typical settled views x a brand CPM.

The tables below are ASSUMPTIONS (benchmarks for one integrated sponsored video), not data. `basis` quotes each one
it used, labelled as an assumption, next to the real inputs (followers, typical views and how they were computed)."""
import re

from . import stats

TIERS = [("mega", 1_000_000), ("macro", 250_000), ("mid", 50_000), ("micro", 10_000), ("nano", 0)]

# market ask per 1,000 followers for one integration, Romania, EUR
ASK_PER_1K_FOLLOWERS = {
    "tiktok": {"nano": (6, 12), "micro": (4, 8), "mid": (2.5, 5), "macro": (1.8, 3.5), "mega": (1.4, 2.8)},
    "instagram": {"nano": (8, 15), "micro": (5, 10), "mid": (3.5, 7), "macro": (2.5, 5), "mega": (2, 4)},
    "youtube": {"nano": (10, 20), "micro": (7, 14), "mid": (5, 10), "macro": (4, 8), "mega": (3, 6)},
}
ASK_CPM = {"tiktok": (12, 25), "instagram": (15, 30), "youtube": (20, 35)}    # creator ask per 1k typical views, RO
BRAND_CPM = {"tiktok": (5, 12), "instagram": (6, 12), "youtube": (8, 16)}     # media value per 1k views, RO
MARKETS = {"RO": ("EUR", 1.0, "Romania"), "EU": ("EUR", 1.8, "Western Europe"), "US": ("USD", 3.0, "US")}
TOP_PREMIUM = 0.25       # mega tier (1M+ followers) or typical views >= 1M
DEALS_PREMIUM = 0.15     # >= 2 sponsored posts seen (scanned sponsor reads + disclosed posts in the profile listing)
SYM = {"EUR": "€", "USD": "$"}
PLAT = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube"}

DISCLOSURE = re.compile(r"#(?:ad|ads|adv|sponsored|sponsorizat|reclam[aă]|publicitate|partener\w*|paidpartnership|colab\w*|collab\w*)\b"
                        r"|paid partnership|colaborare pl[aă]tit[aă]|[îi]n colaborare cu|[îi]n parteneriat cu|sponsored by",
                        re.I)


def tier(followers: int | None) -> str | None:
    if followers is None:
        return None
    return next(name for name, lo in TIERS if followers >= lo)


def market(language: str | None, brief: str) -> str:
    b = (brief or "").lower()
    if re.search(r"rom[aâ]n|\bro\b|bucure", b) or (language or "").lower().startswith("ro"):
        return "RO"
    if re.search(r"\b(us|usa|united states|america)\b", b) or (language or "").lower().startswith("en"):
        return "US"
    return "EU"


def round_money(x: float) -> int:
    step = 10 if x < 500 else 50 if x < 2000 else 100 if x < 20000 else 500
    return int(round(x / step) * step)


def _m(cur: str, x: float) -> str:
    return f"{SYM.get(cur, cur + ' ')}{round_money(x):,}"


def _r(cur: str, lo: float, hi: float) -> str:
    return f"{SYM.get(cur, cur + ' ')}{lo:g}-{hi:g}"


def price(platform: str, followers: int | None, views: int | None, views_basis: dict, views_from: str,
          sponsored: int, sponsor_note: str, language: str | None, brief: str,
          followers_note: str | None = None) -> dict:
    """-> {rate, value, rateInputs}. rate/value are {low, high, currency, basis} or None (not enough real inputs)."""
    plat = platform if platform in ASK_CPM else "tiktok"
    mk = market(language, brief)
    cur, mult, mk_name = MARKETS[mk]
    tr = tier(followers)
    vdesc = stats.describe(views_basis)
    fol_txt = f"{followers:,} followers" if followers is not None else \
        f"followers unavailable ({followers_note or 'the platform did not return them'}), so no follower-tier part"
    inputs = {"followers": followers, "medianViews": (views_basis or {}).get("median"), "typicalViews": views,
              "settledPosts": (views_basis or {}).get("n", 0), "tier": tr, "platform": plat, "market": mk,
              "sponsoredPosts": sponsored, "viewsFrom": views_from, "viewsBasis": views_basis}
    pre = f"ASSUMPTIONS ({mk_name} market{'' if mk == 'RO' else f', {mult:g}x Romanian benchmarks'}, {cur})"

    # ---- rate: likely ask ----
    parts, txt = [], []
    if tr:
        a, b = (x * mult for x in ASK_PER_1K_FOLLOWERS[plat][tr])
        parts.append((followers / 1000 * a, followers / 1000 * b))
        txt.append(f"{tr}-tier {PLAT[plat]} rate card {_r(cur, a, b)} per 1k followers x {followers:,} = "
                   f"{_m(cur, parts[-1][0])}-{_m(cur, parts[-1][1])}")
    if views:
        a, b = (x * mult for x in ASK_CPM[plat])
        parts.append((views / 1000 * a, views / 1000 * b))
        txt.append(f"creator ask {_r(cur, a, b)} per 1k typical views x {views:,} = "
                   f"{_m(cur, parts[-1][0])}-{_m(cur, parts[-1][1])}")
    rate = None
    if parts:
        lo = sum(p[0] for p in parts) / len(parts)
        hi = sum(p[1] for p in parts) / len(parts)
        prem = []
        if (followers or 0) >= 1_000_000 or (views or 0) >= 1_000_000:
            prem.append(f"+{TOP_PREMIUM:.0%} top-creator premium ({'1M+ followers' if (followers or 0) >= 1_000_000 else '1M+ typical views'})")
            lo, hi = lo * (1 + TOP_PREMIUM), hi * (1 + TOP_PREMIUM)
        if sponsored >= 2:
            prem.append(f"+{DEALS_PREMIUM:.0%} proven brand deals ({sponsored} sponsored posts seen: {sponsor_note})")
            lo, hi = lo * (1 + DEALS_PREMIUM), hi * (1 + DEALS_PREMIUM)
        rate = {"low": round_money(lo), "high": round_money(hi), "currency": cur,
                "basis": f"Likely ask per integration. {pre}: " + "; ".join(txt)
                         + ("; averaged 50/50" if len(parts) == 2 else "")
                         + ("; " + "; ".join(prem) if prem else "")
                         + f". Inputs: {fol_txt}" + (f"; typical views {views:,} = {vdesc}, {views_from}" if views else
                                                       f"; views: {vdesc}") + "."}

    # ---- value: worth to the brand ----
    value = None
    if views:
        a, b = (x * mult for x in BRAND_CPM[plat])
        value = {"low": round_money(views / 1000 * a), "high": round_money(views / 1000 * b), "currency": cur,
                 "basis": f"Worth to the brand: typical views {views:,} x ASSUMED brand CPM {_r(cur, a, b)} for a "
                          f"{mk_name} {PLAT[plat]} integration. Views = {vdesc}, {views_from}."}
    return {"rate": rate, "value": value, "rateInputs": inputs}


def sponsored_in_listing(posts: list[dict]) -> int:
    """Posts in the profile listing whose caption discloses a paid partnership (#ad, colaborare plătită, ...)."""
    return sum(1 for p in posts if p.get("isAd") or DISCLOSURE.search(p.get("text") or ""))
