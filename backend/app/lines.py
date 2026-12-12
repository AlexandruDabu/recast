"""Which audio span a new line replaces (PlanItem.replace, CONTRACT §4.1).

words mode: original and newLine differ in one short span (e.g. the brand name) -> only those words are re-voiced,
            span = the inter-word gaps around them (word timings from transcript.json).
sentence mode: the line really changes -> span runs from a real pause (>=150 ms) before to one after, extending
            over adjacent short sentences (re-voiced verbatim) rather than squeezing."""
import difflib
import re

from . import storage

PAUSE = 0.15        # a real pause between words
MIN_LEAD = 0.10     # never start the synthetic voice within 100 ms of his previous word
MAX_EXTEND = 3.0    # longest adjacent sentence we re-voice verbatim to reach a real pause
_END = re.compile(r"[.!?…]$")


def words(p: dict) -> list[dict]:
    t = storage.read_json(storage.project_dir(p["id"]) / "transcript.json") or {}
    return [{"text": w["text"].strip(), "start": float(w["start"]), "end": float(w["end"])}
            for w in t.get("words", []) if w.get("type") == "word" and w.get("text", "").strip()]


def _norm(s: str) -> str:
    return re.sub(r"[^\w]", "", s.lower())


def _join(ws: list[dict]) -> str:
    return " ".join(w["text"] for w in ws)


def _sentence_start(W: list[dict], i: int) -> int:
    """Index of the first word of the sentence that contains W[i]."""
    k = i
    while k > 0 and not _END.search(W[k - 1]["text"]) and W[k]["start"] - W[k - 1]["end"] < PAUSE:
        k -= 1
    return k


def _sentence_end(W: list[dict], i: int) -> int:
    k = i
    while k < len(W) - 1 and not _END.search(W[k]["text"]) and W[k + 1]["start"] - W[k]["end"] < PAUSE:
        k += 1
    return k


def _context(W: list[dict], i0: int, i1: int) -> tuple[str, str]:
    """His words before W[i0] (previous sentence + this sentence so far) and after W[i1] (rest + next sentence)."""
    b0 = _sentence_start(W, i0)
    if b0 > 0:
        b0 = _sentence_start(W, b0 - 1)
    a1 = _sentence_end(W, i1)
    if a1 < len(W) - 1:
        a1 = _sentence_end(W, a1 + 1)
    return _join(W[b0:i0]), _join(W[i1 + 1:a1 + 1])


def _span(W: list[dict], i0: int, i1: int, min_lead: float = 0.0) -> dict:
    start = W[i0 - 1]["end"] if i0 > 0 else max(0.0, W[i0]["start"] - 0.3)
    end = W[i1 + 1]["start"] if i1 < len(W) - 1 else W[i1]["end"] + 0.3
    before, after = _context(W, i0, i1)
    return {"start": round(start, 3), "end": round(end, 3),
            "speechStart": round(max(W[i0]["start"], start + min_lead if i0 > 0 else W[i0]["start"]), 3),
            "speechEnd": round(W[i1]["end"], 3), "original": _join(W[i0:i1 + 1]), "before": before, "after": after}


def plan(p: dict, m: dict, new_line: str) -> dict | None:
    """-> Replace (without takes/joins) or None if the line is unchanged."""
    W = words(p)
    idx = [k for k, w in enumerate(W) if w["start"] >= m["start"] - 0.05 and w["end"] <= m["end"] + 0.05]
    if not idx:
        return None
    g0, g1 = idx[0], idx[-1]
    orig = [_norm(W[k]["text"]) for k in idx]
    raw_new = new_line.split()
    new = [_norm(t) for t in raw_new]
    ops = [o for o in difflib.SequenceMatcher(a=orig, b=new, autojunk=False).get_opcodes() if o[0] != "equal"]
    if not ops:
        return None
    i1, i2, j1, j2 = ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]
    same = sum(b - a for t, a, b, _, _ in difflib.SequenceMatcher(a=orig, b=new, autojunk=False).get_opcodes()
               if t == "equal")
    if 1 <= i2 - i1 <= 4 and 1 <= j2 - j1 <= 5 and same >= 0.6 * len(orig):
        text = " ".join(raw_new[j1:j2])
        if not _END.search(W[g0 + i2 - 1]["text"]):
            text = text.rstrip(".,!?;:…")  # mid-sentence: no sentence-final intonation
        r = _span(W, g0 + i1, g0 + i2 - 1)
        return {"mode": "words", **r, "text": text}

    # sentence mode: from a real pause before to a real pause after
    a, b = g0, g1
    prefix, suffix = [], []
    if a > 0 and W[a]["start"] - W[a - 1]["end"] < PAUSE:  # no real pause before: take the previous sentence along
        k = _sentence_start(W, a - 1)
        if W[a - 1]["end"] - W[k]["start"] <= MAX_EXTEND:
            prefix, a = W[k:a], k
    if b < len(W) - 1 and W[b + 1]["start"] - W[b]["end"] < PAUSE:
        k = _sentence_end(W, b + 1)
        if W[k]["end"] - W[b + 1]["start"] <= MAX_EXTEND:
            suffix, b = W[b + 1:k + 1], k
    r = _span(W, a, b, MIN_LEAD)  # still no pause after extending: keep 100 ms off his previous word
    text = " ".join(x for x in (_join(prefix), new_line.strip(), _join(suffix)) if x)
    return {"mode": "sentence", **r, "text": text, "prefix": _join(prefix), "suffix": _join(suffix)}
