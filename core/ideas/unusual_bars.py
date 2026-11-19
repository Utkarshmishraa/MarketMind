"""T-3763 (wired): is the newest 5-minute bar of a name unusual for the time of day, against its own last sessions.

The nightly step ``time_profile`` (backtest.tools.research_night) stores, per index and F&O stock, the 50th / 95th / 98th
percentile of volume and of range for each 5-minute bucket of the day over the last 20 and 60 sessions
(shared.contracts.night_results ``time_profile``); this module reads that table and judges a closing bar with the one pure rule
(shared.contracts.time_profile.unusual). RESEARCH / UNCALIBRATED, information only: it says the bar was big for the hour, never
that anything will follow, and never gates, alerts, approves or sizes anything. A name or bucket with too few stored sessions
says NOT ENOUGH DATA and is never flagged. Time of day is the session owner's (the bucket counts from shared.session's open).
"""
from __future__ import annotations

import threading
from datetime import datetime

from shared.contracts import night_results, time_profile as tp

LABEL = ("RESEARCH / UNCALIBRATED: a bar is called unusual against the name's own last sessions at the same time of day; it "
         "says the bar was big for the hour, not that anything will follow")
WINDOW = 20             # the 20-session table (the 60-session one is stored for later)
AUDIENCE = "watch"      # the 95th percentile (positions and watch names); the market's 98th is for indices
_lock = threading.Lock()
_revived: dict[str, tuple] = {}    # name -> (its stored profile, the revived one)


def table() -> dict | None:
    """The stored profile table of the newest nightly run, or None before the first run (one parse per file state)."""
    return night_results.read(night_results.TIME_PROFILE)


def _profile_of(body: dict, name: str) -> dict | None:
    stored = (body.get("instruments") or {}).get(name)
    if stored is None:
        return None
    with _lock:   # the table object is the same until the file changes (night_results memoises it by file state)
        hit = _revived.get(name)
        if hit is not None and hit[0] is stored:
            return hit[1]
        prof = tp.revive(stored)
        _revived[name] = (stored, prof)
        return prof


def judge(name: str, candle, schedule=None, body: dict | None = None) -> list[dict]:
    """The unusual flags of one closed 5-minute ``candle`` (open time ``at`` aware, high / low / volume) of ``name``: each
    ``{"flag", "value", "above", "edge", "window", "sessions"}`` (``tp.unusual``). [] when nothing is stored for the name or
    the bucket has too few sessions (never a flag on a guess)."""
    body = body if body is not None else table()
    if not body:
        return []
    prof = _profile_of(body, name)
    k = tp.bucket_of(candle.at, schedule) if isinstance(candle.at, datetime) else None
    if prof is None or k is None or not candle.low or candle.low <= 0:
        return []
    bar = {"volume": float(candle.volume) if candle.volume else None, "range_pct": (candle.high - candle.low) / candle.low * 100.0}
    return [f for f in tp.unusual(prof, k, bar, AUDIENCE, WINDOW) if f.get("flag")]


WORDS = {"VOLUME_UNUSUAL": "volume {value:,.0f} is above {pct} of this time of day over the last {window} sessions",
         "RANGE_UNUSUAL": "the bar's range {value:.2f}% is above {pct} of this time of day over the last {window} sessions"}


def words(flags: list[dict]) -> list[str]:
    """The flags in plain words (no codes on screen)."""
    return [WORDS[f["flag"]].format(value=f["value"], pct=f["above"].lstrip("p") + "%", window=f["window"]) for f in flags if f.get("flag") in WORDS]
