"""Grading of the what-changed feed (T-3755): did the move follow, and how often does it, against ordinary minutes.

An item FOLLOWED when, on a closed bar within ``grading.horizon_minutes`` after it, the close was beyond the item's
entry price in the item's direction by more than the instrument's time-of-day move threshold (the
``grading.range_percentile`` percentile of its 30-minute range at that time of day, in percent of price, from the
nightly time-of-day profile, shared.contracts.time_profile).
The BASE is the same measure at time-matched minutes of the same session picked at random by the caller (the feed's
own measure of whether a change told anything beyond an ordinary minute). A class's lift is its followed rate over the
base rate; the feed uses it (x score) only from ``record.min_n`` graded items. Pure: bars and thresholds in, counts out.

A bar is {"t": aware datetime, "o", "h", "l", "c"}, oldest first.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from ideas.changes.feed import NO_RECORD_LABEL
from shared.contracts import time_profile as tp


def followed_at(bars: list[dict], index: int, direction: int, threshold_pct: float, horizon_minutes: int) -> bool | None:
    """Did the price follow from the bar at ``index`` (entry = its close)? None when it cannot be told yet: a flat
    item (direction 0), no threshold, or the bars do not yet reach ``horizon_minutes`` past the entry bar."""
    if direction == 0 or not threshold_pct or threshold_pct <= 0 or not 0 <= index < len(bars):
        return None
    entry_bar = bars[index]
    entry = float(entry_bar["c"])
    if entry <= 0:
        return None
    end = entry_bar["t"] + timedelta(minutes=horizon_minutes)
    window = [b for b in bars[index + 1:] if b["t"] <= end]
    if not window or window[-1]["t"] < end:
        return None
    need = threshold_pct / 100.0 * entry
    return any((float(b["c"]) - entry) * direction > need for b in window)


def index_at(bars: list[dict], at) -> int | None:
    """The index of the bar whose time is ``at`` (the bar the item was raised on), or None."""
    for i, bar in enumerate(bars):
        if bar["t"] == at:
            return i
    return None


def grade_item(item_at, direction: int, bars: list[dict], threshold_pct: float, base_indexes: list[int], cfg: dict) -> dict | None:
    """{"followed": bool, "base_followed": count, "base_n": count} for one item, or None when it cannot be graded yet.
    ``base_indexes`` = the time-matched ordinary minutes of the same session (chosen by the caller, seeded); minutes
    that cannot be told yet are left out of the base."""
    horizon = int(cfg["grading"]["horizon_minutes"])
    i = index_at(bars, item_at)
    if i is None:
        return None
    hit = followed_at(bars, i, direction, threshold_pct, horizon)
    if hit is None:
        return None
    base = [followed_at(bars, j, direction, threshold_pct, horizon) for j in base_indexes if j != i]
    base = [b for b in base if b is not None]
    return {"followed": hit, "base_followed": sum(1 for b in base if b), "base_n": len(base)}


def threshold(table: dict | None, name: str, at: datetime, cfg: dict, window: int = 20) -> float | None:
    """The move threshold of ``name`` for the minutes from ``at`` out of the nightly time-profile ``table``, or None (no
    table yet, an unprofiled name or bucket, or a horizon / percentile the table does not hold: never a guess)."""
    stored = ((table or {}).get("instruments") or {}).get(name)
    bucket = tp.bucket_of(at)
    if not stored or bucket is None or int(cfg["grading"]["horizon_minutes"]) != tp.MOVE_MINUTES:
        return None
    row = ((stored.get("windows") or {}).get(str(window)) or {}).get(str(bucket)) or {}
    return (row.get("move_pct") or {}).get(f"p{int(cfg['grading']['range_percentile'])}")


def base_indexes(item_id: str, item_at: datetime, bars: list[dict], cfg: dict) -> list[int]:
    """The ordinary minutes an item is compared with: ``grading.base_samples`` bars of the same session within
    ``grading.base_window_minutes`` of it, picked at random with the item's id as the seed (a repeat picks the same)."""
    window = timedelta(minutes=int(cfg["grading"]["base_window_minutes"]))
    horizon = timedelta(minutes=int(cfg["grading"]["horizon_minutes"]))
    pool = [i for i, b in enumerate(bars)
            if b["t"] != item_at and abs(b["t"] - item_at) <= window and bars[-1]["t"] - b["t"] >= horizon]
    return sorted(random.Random(item_id).sample(pool, min(len(pool), int(cfg["grading"]["base_samples"]))))


def record(class_key: str, grades: list[dict], cfg: dict) -> dict:
    """The class's record from its graded items: n, followed (count), base_followed and base_n (counts), the two rates,
    lift (followed rate over base rate; None while the base never followed or nothing is graded) and a plain label."""
    n = len(grades)
    followed = sum(1 for g in grades if g["followed"])
    base_followed = sum(int(g["base_followed"]) for g in grades)
    base_n = sum(int(g["base_n"]) for g in grades)
    rate = followed / n if n else None
    base_rate = base_followed / base_n if base_n else None
    lift = round(rate / base_rate, 3) if rate is not None and base_rate else None
    min_n = int(cfg["record"]["min_n"])
    if n == 0 or base_rate is None:
        label = NO_RECORD_LABEL
    else:
        label = (f"Followed {followed} of {n} times; {base_rate * 100:.0f}% of ordinary minutes did"
                 + ("" if n >= min_n else f" (small sample, counts from {min_n})"))
    return {"class_key": class_key, "n": n, "followed": followed, "base_followed": base_followed, "base_n": base_n,
            "rate": None if rate is None else round(rate, 3), "base_rate": None if base_rate is None else round(base_rate, 3),
            "lift": lift, "label": label}
