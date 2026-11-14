"""T-2917: the ideas bar cache's rows are not walked by the garbage collector, so its tracked heap stays flat in session.

Drives the real BarCache / BarCacheStore with synthetic minutes (fixed times, no network, no Kite): the series mix of the
5 Nov after-close copy of the day's store (427 1m, 405 5m, 325 15m series; 420k bars, 160k of them that day), scaled
down for the test. Run as a script for the per-simulated-hour report (tracked objects, tracemalloc size):

    TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python ideas/tests/test_t2917_bar_cache_untracked.py [scale]
"""
from __future__ import annotations

import gc
import sys
import tracemalloc
from datetime import date, datetime, timedelta
from pathlib import Path

if __name__ == "__main__":   # script use from core/: the same import roots pytest's conftest sets
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ideas.ideas.barcache import BarCache, BarCacheStore
from shared.session import IST
from shared.contracts.bar import Bar

DAY = date(2026, 11, 5)
OPEN = datetime(2026, 11, 5, 9, 15, tzinfo=IST)
# (interval, series on 5 Nov, days of history a pass asks for: 1m session only, 5m 7 days, 15m 21 days)
MIX = (("1m", 427, 0), ("5m", 405, 7), ("15m", 325, 21))
STEP = {"1m": 1, "5m": 5, "15m": 15}


def _bar(ts: datetime, i: int) -> Bar:
    p = 100.0 + (i % 97) * 0.05
    return Bar(ts, p, p + 0.5, p - 0.5, p + 0.25, float(1000 + i % 13))


def _history(interval: str, days: int) -> list[Bar]:
    """The earlier sessions a first read of the series brings in (75 5m / 25 15m bars per session)."""
    out, step = [], timedelta(minutes=STEP[interval])
    for d in range(days, 0, -1):
        start = OPEN - timedelta(days=d)
        out += [_bar(start + step * k, k) for k in range(375 // STEP[interval])]
    return out


def _cache_tracked(cache: BarCache) -> int:
    return sum(gc.is_tracked(b) for rows in cache._bars.values() for b in rows.values())


def simulate(scale: float, hours: int = 6, report=None) -> BarCache:
    """Open with every series' history (a restart's restore), then one merge per closed bar for every series."""
    cache = BarCache()
    series = [(token, interval, days) for n, (interval, count, days) in enumerate(MIX)
              for token in range(n * 10_000, n * 10_000 + max(1, int(count * scale)))]
    since = OPEN - timedelta(days=21)
    for token, interval, days in series:
        cache.merge(token, interval, since, _history(interval, days), replace=True)
    gc.collect()
    base = len(gc.get_objects())
    tracemalloc.start()
    for minute in range(1, hours * 60 + 1):
        now = OPEN + timedelta(minutes=minute)
        for token, interval, _ in series:
            if minute % STEP[interval] == 0:
                ts = now - timedelta(minutes=STEP[interval])
                cache.merge(token, interval, since, [_bar(ts, minute)], replace=False)
        if report is not None and minute % 60 == 0:
            gc.collect()
            current, _ = tracemalloc.get_traced_memory()
            report(minute // 60, cache.stats()["bars"], _cache_tracked(cache), len(gc.get_objects()) - base,
                   current / 1e6)
    tracemalloc.stop()
    return cache


def test_bar_cache_rows_are_not_tracked_after_a_simulated_session():
    """Old code: every merged bar was a tracked object (the hour's 1m / 5m / 15m merges + the history), so the tracked
    count grew with every closed bar. Now none of the cache's rows is tracked, whatever the hour."""
    rows: list[tuple] = []
    cache = simulate(0.05, hours=3, report=lambda *r: rows.append(r))
    assert cache.stats()["bars"] > 10_000
    assert [r[2] for r in rows] == [0, 0, 0]          # cache rows tracked by the collector, per simulated hour
    assert rows[-1][3] < 1_000                         # all new tracked objects of 3 hours (was > 4,000 at this scale)


def test_merged_bars_keep_their_values_and_identity():
    cache = BarCache()
    fresh = [_bar(OPEN + timedelta(minutes=k), k) for k in range(5)]
    cache.merge(1, "1m", OPEN, fresh, replace=True)
    got = cache.bars(1, "1m", OPEN)
    assert got == fresh and all(a is b for a, b in zip(got, fresh))
    assert not any(gc.is_tracked(b) for b in got)
    assert got[2].close == fresh[2].close and got[2].session == DAY


def test_a_bar_holding_anything_but_plain_values_stays_tracked():
    """A row holding a container (never made by a real read) is left to the collector: no reference is hidden."""
    odd = Bar(OPEN, [1.0], 1.0, 1.0, 1.0, 1.0)   # type: ignore[arg-type]
    cache = BarCache()
    cache.merge(1, "1m", OPEN, [odd], replace=True)
    assert gc.is_tracked(odd)


def test_restored_bars_are_not_tracked(tmp_path):
    """T-1429's restart restore builds the bars itself: they are untracked too, with the same values."""
    store, cache = BarCacheStore(tmp_path / "bars.sqlite3"), BarCache(record=True)
    fresh = [_bar(OPEN + timedelta(minutes=k), k) for k in range(30)]
    cache.merge(7, "1m", OPEN, fresh, replace=True)
    store.write(DAY, cache.take_pending())
    restored = BarCache()
    assert restored.install(store.load(DAY)) == (1, 30)
    got = restored.bars(7, "1m", OPEN)
    assert got == fresh
    assert not any(gc.is_tracked(b) for b in got)


if __name__ == "__main__":
    scale = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    print(f"T-2917 bar cache, 5 Nov series mix x{scale}: hour, bars held, cache rows tracked, "
          "new tracked objects since the open, tracemalloc MB since the open")
    simulate(scale, report=lambda h, bars, tracked, new, mb: print(f"{h:>2}h {bars:>8} {tracked:>8} {new:>8} {mb:8.1f}"))
