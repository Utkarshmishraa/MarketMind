"""T-4043 (live 17 Nov 2026: market-data 550 of 640 MB, +151 MB in one session; its health answer slowed).

Root cause (code + a synthetic full day measured with tracemalloc): the snapshot store's held day reads
(SnapshotStore._day_reads, T-2191) kept one "rows" read per (symbol, day, expiry, strike range). The range follows the
ATM, and an EARLIER day's version never changes, so every range the spot moved through stayed held beside the older
ones (the same legs kept again and again) until the 200,000-row bound, ~125 MB at the measured ~627 bytes per row.
Now at most DAY_READ_RANGES_KEPT ranges of one symbol, day and expiry are held (least recently used first), the row
bound is DAY_READ_MAX_ROWS, and the first eviction of a day is one plain log line. Every chain is SIMULATED; no Kite;
fixed clock; answers are compared with a fresh store.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from market_data import snapshots
from market_data.options import IST
from market_data.snapshots import SnapshotStore

DAYS = ("2026-11-13", "2026-11-16", "2026-11-17")
EXPIRY = "2026-11-18"
NOW = datetime(2026, 11, 17, 15, 29, 30, tzinfo=IST)


def _chain(minute: int) -> dict:
    def side(k):
        return {"lastPrice": 100.0 + minute + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + minute + k,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0 * minute, "impliedVolatility": 12.0}
    return {"symbol": "NIFTY", "expiry": EXPIRY, "source": "KITE_LIVE", "spot_price": 25000.0, "atm_strike": 25000.0,
            "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(k), "PE": side(-k)} for k in range(-10, 11)]}


def _seed(store: SnapshotStore, minutes: int = 6) -> None:
    for day in DAYS:
        base = datetime.fromisoformat(f"{day}T09:15:00+05:30")
        for m in range(minutes):
            store.save_chain(base + timedelta(minutes=m), _chain(m))


def _ranges(store: SnapshotStore, day: str) -> list[tuple]:
    return [k[4] for k in store._day_reads if k[0] == "rows" and k[2] == day]


def _moving_atm(n: int) -> list[tuple[float, float]]:
    """The strike range of a show-2 read as the ATM moves one strike at a time through the session."""
    return [(24800.0 + 50 * i, 25000.0 + 50 * i) for i in range(n)]


def test_an_earlier_day_holds_at_most_the_kept_strike_ranges_and_the_newest_stay(tmp_path):
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    _seed(store)
    moves = _moving_atm(10)
    for strikes in moves:
        store.chain_rows("NIFTY", days=[DAYS[0]], expiry=EXPIRY, strikes=strikes)
    held = _ranges(store, DAYS[0])
    assert len(held) == snapshots.DAY_READ_RANGES_KEPT, f"old: every range the ATM passed stayed held ({len(held)})"
    assert held == moves[-snapshots.DAY_READ_RANGES_KEPT:]   # the most recently read ranges are the ones kept
    assert store._day_rows == sum(v[2] for v in store._day_reads.values())


def test_a_range_read_again_is_kept_over_older_ones(tmp_path):
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    _seed(store)
    moves = _moving_atm(snapshots.DAY_READ_RANGES_KEPT + 2)
    for strikes in moves[:-1]:
        store.chain_rows("NIFTY", days=[DAYS[0]], expiry=EXPIRY, strikes=strikes)
    store.chain_rows("NIFTY", days=[DAYS[0]], expiry=EXPIRY, strikes=moves[1])   # the ATM came back
    store.chain_rows("NIFTY", days=[DAYS[0]], expiry=EXPIRY, strikes=moves[-1])
    assert moves[1] in _ranges(store, DAYS[0]) and moves[0] not in _ranges(store, DAYS[0])


def test_answers_are_identical_to_a_fresh_store_after_evictions(tmp_path):
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    _seed(store)
    moves = _moving_atm(8)
    for strikes in moves + moves[::-1]:
        held = store.chain_rows("NIFTY", days=list(DAYS), expiry=EXPIRY, strikes=strikes)
        fresh = SnapshotStore(tmp_path / "s.db").chain_rows("NIFTY", days=list(DAYS), expiry=EXPIRY, strikes=strikes)
        assert held == fresh
    assert store.day_read_counts["evicted"] > 0


def test_the_row_bound_holds_the_newest_reads_and_logs_once_a_day(tmp_path, monkeypatch, caplog):
    days = {"now": NOW}
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: days["now"])
    _seed(store)
    one_day = 6 * 5 * 2   # 6 minutes x strikes 24900..25100 (5) x CE/PE
    monkeypatch.setattr(snapshots, "DAY_READ_MAX_ROWS", 2 * one_day)
    caplog.set_level(logging.INFO, logger=snapshots.__name__)
    for day in DAYS:
        store.chain_rows("NIFTY", days=[day], expiry=EXPIRY, strikes=(24900.0, 25100.0))
    assert store._day_rows <= 2 * one_day
    assert [k[2] for k in store._day_reads] == list(DAYS[1:])   # the oldest read left first, the newest stay
    for day in DAYS:                                             # more evictions the same day: no second line
        store.chain_rows("NIFTY", days=[day], expiry=EXPIRY, strikes=(24900.0, 25100.0))
    lines = [r for r in caplog.records if "memory bound" in r.getMessage()]
    assert len(lines) == 1
    days["now"] = NOW + timedelta(days=1)
    store.chain_rows("NIFTY", days=[DAYS[0]], expiry=EXPIRY, strikes=(24900.0, 25100.0))
    assert len([r for r in caplog.records if "memory bound" in r.getMessage()]) == 2   # the next day's first eviction


def test_the_bound_fits_the_measured_row_weight_in_the_cache_share():
    """~627 bytes per held option-leg row (tracemalloc, Python 3.11, a full 41-strike day): the old 200,000-row bound
    let this one cache take ~125 MB of market-data's 640 MB; the bound keeps it under 64 MB."""
    assert snapshots.DAY_READ_MAX_ROWS * 627 <= 64_000_000
