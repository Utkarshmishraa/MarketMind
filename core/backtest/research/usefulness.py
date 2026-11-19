"""T-3779: the usefulness record per awareness feature (slice: the pure weekly report; the snapshot store it reads (V-21) and
the Research card come after). RESEARCH / UNCALIBRATED, decision support only. Honest by construction: it counts, it does not
credit a feature with a result it cannot show.

Per feature (feed, co-pilot, pre-trade check, notices, silence card, day type): how often it was SEEN, OPENED and FOLLOWED
(``events``: {"feature", "session", "kind"}), and the result of the owner's trades WITH it against WITHOUT it (``trades``:
{"session", "net", "features": [the features that were shown or used for that trade]}): n and the mean net result of each side
and the difference with its 95 % interval (normal approximation on the two means; Welch). A side under ``MIN_SIDE`` trades says
'not enough data' and shows no difference: a handful of trades is a story, not evidence. Both sides come from the same owner and
the same period, and a difference here is an association, not proof that the feature changed the result.

``review_due``: a feature seen for at least ``REVIEW_AFTER_SESSIONS`` sessions with no open and no follow in them is listed for a
review ticket, never removed silently (the ticket's rule).
"""
from __future__ import annotations

import math
from collections import defaultdict

LABEL = ("RESEARCH / UNCALIBRATED: how often each awareness feature was seen, opened and followed, and how trades with it did "
         "against trades without it; an association over a few trades, not proof")
FEATURES = ("feed", "co-pilot", "pre-trade check", "notices", "silence card", "day type")
MIN_SIDE = 30                 # UNCALIBRATED: trades needed on each side before a difference is shown
REVIEW_AFTER_SESSIONS = 60    # the ticket's 60 sessions
Z95 = 1.959964


def _mean_var(xs: list[float]) -> tuple[float, float]:
    m = sum(xs) / len(xs)
    return m, (sum((x - m) ** 2 for x in xs) / (len(xs) - 1) if len(xs) > 1 else 0.0)


def compare(with_: list[float], without: list[float]) -> dict:
    """n and mean of each side and the with-minus-without difference with its 95 % interval (Welch standard error)."""
    out = {"n_with": len(with_), "n_without": len(without)}
    out["mean_with"] = round(sum(with_) / len(with_), 2) if with_ else None
    out["mean_without"] = round(sum(without) / len(without), 2) if without else None
    if len(with_) < MIN_SIDE or len(without) < MIN_SIDE:
        return {**out, "difference": None, "words": f"not enough data (needs {MIN_SIDE} trades on each side)"}
    (m1, v1), (m0, v0) = _mean_var(with_), _mean_var(without)
    se = math.sqrt(v1 / len(with_) + v0 / len(without))
    d = m1 - m0
    return {**out, "difference": round(d, 2), "interval": [round(d - Z95 * se, 2), round(d + Z95 * se, 2)],
            "words": "interval includes zero: no clear difference" if abs(d) <= Z95 * se else
            ("trades with it did better" if d > 0 else "trades with it did worse")}


def report(events: list[dict], trades: list[dict], features: tuple = FEATURES) -> dict:
    """The weekly report, one row per feature."""
    by_feature: dict[str, dict[str, list]] = defaultdict(lambda: {"seen": [], "opened": [], "followed": []})
    for e in events:
        if e.get("kind") in ("seen", "opened", "followed"):
            by_feature[e["feature"]][e["kind"]].append(e["session"])
    rows = {}
    for f in features:
        ev = by_feature.get(f, {"seen": [], "opened": [], "followed": []})
        with_ = [t["net"] for t in trades if f in (t.get("features") or []) and t.get("net") is not None]
        without = [t["net"] for t in trades if f not in (t.get("features") or []) and t.get("net") is not None]
        seen_days = sorted(set(ev["seen"]))
        used = bool(ev["opened"]) or bool(ev["followed"])
        rows[f] = {"seen": len(ev["seen"]), "opened": len(ev["opened"]), "followed": len(ev["followed"]),
                   "sessions_seen": len(seen_days), "trades": compare(with_, without),
                   "review_due": len(seen_days) >= REVIEW_AFTER_SESSIONS and not used}
    return {"label": LABEL, "features": rows, "review_due": [f for f, r in rows.items() if r["review_due"]]}
