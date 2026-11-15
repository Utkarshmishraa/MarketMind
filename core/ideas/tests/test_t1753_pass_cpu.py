"""T-1753: live ideas passes no longer recompute slot profiles and daily contexts for bars that did not change.

T-1732 profile of the T-568 run: rvol.build_slot_profile ~32k calls / 17 s (per-bar IST slot conversion of the same
earlier sessions on every pass and every simulated session), equity.daily_contexts ~11k builds / 8 s for unchanged daily
bars. Both now keep one result per exact (frozen) bar tuple, bounded. Results stay identical. SIMULATED bars."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

import pytest

from ideas.ideas import equity
from shared.contracts import slot_volume as rvol   # T-3503: moved here from ideas.ideas.rvol
from shared.session import IST
from shared.contracts.bar import Bar


def _five_minute(days: int = 8) -> list[Bar]:
    out, start = [], date(2026, 10, 12)
    for d in range(days):
        day = start + timedelta(days=d)
        for i in range(75):
            ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * i)
            out.append(Bar(ts, 100.0, 101.0, 99.0, 100.5, float(1000 + 7 * i + 13 * d)))
    return out


def _daily(n: int = 260) -> list[Bar]:
    return [Bar(datetime(2025, 9, 1, 9, 15, tzinfo=IST) + timedelta(days=i), 100.0 + i % 7, 102.0 + i % 5,
                98.0 + i % 3, 100.0 + i % 11, 1e6 + i) for i in range(n)]


def _reference_profile(history, day, slot_minutes, sessions, min_sessions):
    """The pre-T-1753 algorithm, verbatim in behaviour."""
    by_day = defaultdict(list)
    for bar in history:
        if bar.session < day:
            by_day[bar.session].append(bar)
    per = []
    for s in sorted(by_day)[-sessions:]:
        rows = by_day[s]
        if not any((b.volume or 0) > 0 for b in rows):
            continue
        slots = defaultdict(float)
        for bar in rows:
            slots[rvol.slot_of(bar.ts, slot_minutes)] += float(bar.volume or 0)
        per.append(slots)
    if len(per) < min_sessions:
        return None
    avg = {}
    for slot in set().union(*per):
        values = [s[slot] for s in per if slot in s]
        if len(values) >= min_sessions:
            avg[slot] = sum(values) / len(values)
    return avg


@pytest.fixture(autouse=True)
def _fresh_caches():
    rvol._session_slots.cache_clear()
    equity._contexts.cache_clear()
    yield
    rvol._session_slots.cache_clear()
    equity._contexts.cache_clear()


def test_profiles_equal_the_old_algorithm_on_every_day():
    bars = _five_minute()
    for day in sorted({b.session for b in bars}) + [date(2026, 10, 25)]:
        got = rvol.build_slot_profile(bars, day, 5, 5, 3)
        want = _reference_profile(bars, day, 5, 5, 3)
        assert (got.avg if got else None) == want


def test_a_second_pass_over_the_same_sessions_converts_no_bar(monkeypatch):
    """Old code: every call converted every earlier bar's time to its IST slot again (here 600 conversions)."""
    bars = _five_minute()
    rvol.build_slot_profile(bars, date(2026, 10, 20), 5, 7, 3)
    calls = []
    real = rvol.slot_of
    monkeypatch.setattr(rvol, "slot_of", lambda ts, m: calls.append(ts) or real(ts, m))
    rvol.build_slot_profile(bars, date(2026, 10, 20), 5, 7, 3)
    assert calls == []
    changed = bars[:-1] + [Bar(bars[-1].ts, 1, 1, 1, 1, 5.0)]   # a corrected bar is a new session key
    rvol.build_slot_profile(changed, date(2026, 10, 20), 5, 7, 3)
    assert len(calls) == 75


def test_daily_contexts_are_built_once_for_unchanged_bars(monkeypatch):
    """Old code: each call recomputed every EMA, RSI, ATR and rolling high/low."""
    bars = _daily()
    first = equity.daily_contexts("SIM", bars, lookback=20, tick_size=0.05)
    calls = []
    real = equity.ema
    monkeypatch.setattr(equity, "ema", lambda v, n: calls.append(n) or real(v, n))
    again = equity.daily_contexts("SIM", list(bars), lookback=20, tick_size=0.05)
    assert calls == [] and again == first and again is not first
    again.clear()                                                  # a caller's list never empties the cache
    assert equity.daily_contexts("SIM", bars, lookback=20, tick_size=0.05) == first
    newer = bars + [Bar(bars[-1].ts + timedelta(days=1), 110, 111, 109, 110.5, 2e6)]
    assert len(equity.daily_contexts("SIM", newer, lookback=20, tick_size=0.05)) == len(bars) + 1
    assert calls == [9, 20, 50, 200]                               # the new bar is a new build
