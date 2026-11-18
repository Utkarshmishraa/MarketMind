"""T-4076: one memory budget for every cache market-data holds, and what each holds now (/health ``memory``).

Live 17-18 Nov 2026: market-data at 550 of its 640 MB (then 465 and 408 MB) with each cache bounded on its own and no
view of which one held the memory. Each cache below has a cap (a row, candle or entry count) and a weight per entry
MEASURED with tracemalloc on Python 3.11 (core/market_data/tests/test_t4076_memory_budget.py measures every weight
again and fails when one drifts, and checks that the caps times the weights plus the measured baseline fit the
container's memory limit in deploy/docker/compose.yaml with headroom). /health lists each cache's entries and an
estimated MB from these weights, so the System page can show what holds the memory. Technical, no trading value.
"""
from __future__ import annotations

import logging
from datetime import date

from shared import memory_trim

_log = logging.getLogger(__name__)

# Bytes one entry holds, tracemalloc on Python 3.11.18 (test_t4076_memory_budget measures each again; rounded up).
# UNCALIBRATED technical weights, no trading value.
BYTES_PER_ENTRY = {
    "history_candles": 400,        # a held candle of a day piece (Kite's JSON list, its parsed open, the piece's share)
    "history_exact_candles": 320,  # a held candle of an exact window (kept whole, no parsed opens)
    "history_empty_pieces": 720,   # an empty day piece (a day Kite had nothing for) and its keys
    "history_loaded_keys": 400,    # one 'already looked up on disk' key (token, interval, oi, day)
    "snapshot_day_rows": 620,      # one held option-leg row of a snapshot day read
    "chains": 150_000,             # one held option chain build (41 strikes, both sides)
    "option_quotes": 7_000,        # one held option-quote body (Kite's five-level depth)
    "rest_quotes": 5_800,          # one held /quotes REST body
    "kite_quote_cache": 5_800,     # one Kite /quote body in the client's 1.5 s cache
    "instrument_rows": 620,        # one row of a held Kite instrument list (equal strings shared, T-4076)
}
# The process with its imports and nothing cached, MB: RSS measured in a fresh interpreter after importing the service
# (test_t4076_memory_budget measures it again). UNCALIBRATED technical value, no trading value.
BASELINE_MB = 60.0
# Rows of every held Kite instrument list together (NFO ~90,000 on 18 Nov 2026, BFO, NSE): a fixed share, not a
# bound; /health shows the rows actually held. UNCALIBRATED technical value, no trading value.
INSTRUMENT_ROWS_BUDGET = 150_000
# The caps' total plus the baseline may use at most this share of the container limit: the rest is glibc's free-but-held
# pages (memory_trim), request bodies in flight and Python's own overhead. UNCALIBRATED technical bound.
FIT_SHARE = 0.85


def _caps() -> dict[str, int]:
    """Every cache's cap (entries), read from the owning modules so a changed cap changes the budget."""
    from market_data import chain, history_days, kite, snapshots
    return {"history_candles": history_days.MAX_MEMORY_CANDLES,
            "history_exact_candles": history_days.MAX_EXACT_CANDLES + history_days.MAX_BATCH_EXACT_CANDLES,
            "history_empty_pieces": history_days.MAX_EMPTY_PIECES,
            "history_loaded_keys": history_days.MAX_LOADED_KEYS,
            "snapshot_day_rows": snapshots.DAY_READ_MAX_ROWS,
            "chains": chain.MAX_HELD_CHAINS,
            "option_quotes": chain.OPTION_QUOTE_HARD_MAX,
            "rest_quotes": chain.REST_BODIES_MAX,
            "kite_quote_cache": kite.QUOTE_CACHE_PRUNE_AT,
            "instrument_rows": INSTRUMENT_ROWS_BUDGET}


def budget_mb() -> dict:
    """Each cache's cap x its measured weight, MB, and the total with the baseline."""
    caps = _caps()
    per = {name: round(caps[name] * BYTES_PER_ENTRY[name] / 1e6, 1) for name in caps}
    return {"caches": per, "baseline_mb": BASELINE_MB, "total_mb": round(BASELINE_MB + sum(per.values()), 1)}


def _entries(data, store) -> dict[str, int]:
    kite = getattr(data, "kite", None)
    days = getattr(kite, "candle_cache", None)
    held = days.memory_entries() if days is not None else {}
    held.update(data.memory_entries() if hasattr(data, "memory_entries") else {})
    if store is not None and hasattr(store, "memory_entries"):
        held.update(store.memory_entries())
    if kite is not None and hasattr(kite, "memory_entries"):
        held.update(kite.memory_entries())
    return held


def report(data, store=None) -> dict:
    """/health ``memory``: each cache's entries, cap and estimated MB (entries x measured weight), the process's
    resident memory and the budget of the caps. A cache that cannot be read is left out, never an error."""
    caps, held = _caps(), _entries(data, store)
    caches = [{"name": name, "entries": held[name], "cap": caps[name],
               "estimated_mb": round(held[name] * BYTES_PER_ENTRY[name] / 1e6, 1),
               "cap_mb": round(caps[name] * BYTES_PER_ENTRY[name] / 1e6, 1)}
              for name in BYTES_PER_ENTRY if name in held]
    caches.sort(key=lambda row: row["estimated_mb"], reverse=True)
    rss = memory_trim.rss_kb().get("rss")
    plan = budget_mb()
    return {"caches": caches, "estimated_mb": round(BASELINE_MB + sum(r["estimated_mb"] for r in caches), 1),
            "baseline_mb": BASELINE_MB, "budget_mb": plan["total_mb"],
            "rss_mb": round(rss / 1024, 1) if rss else None,
            "weights": "bytes per entry measured with tracemalloc (Python 3.11); an estimate, not a reading"}


def note_eviction(logged: dict, cache: str, today: date, message: str, *args) -> None:
    """One plain log line on a cache's first eviction of an IST day (``logged``: cache -> the day it was logged)."""
    if logged.get(cache) == today:
        return
    logged[cache] = today
    _log.info(message, *args)
