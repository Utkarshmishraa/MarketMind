"""T-3248 golden tests: the collector's bar building before and after its move onto the one resampler
(shared.contracts.engine_bars, T-2988). One test per former copy, each on fixed fixtures:

* ``bars.aggregate`` (with ``bucket_start`` / ``bucket_end``): the constant 09:15 IST grid, every bucket clipped at the
  day's continuous close (15:30 before 3 Aug 2026, 15:15 in the closing-auction era, Muhurat 8 Nov 2026 14:20-15:15),
  whole buckets only (or ``include_partial``), dedupe by open (the last one given wins), source merge and tick counts;
* ``TimeframeStack`` (the live path over ``bucket_start`` / ``bucket_end``): closes, flush after end + grace, seed tail;
* ``replay_walk.roll_up``: 5m -> 15m / 60m on the same grid, a bucket missing a 5m bar is no bar;
* service ``_on_gap``: the 5-minute bar a one-minute gap gates.

The digests were taken on the code before the move (develop 9bc5f1362); a changed digest is a changed captured bar.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone

import pytest

from collector import replay_walk
from collector.bars import IST, TimeframeStack, aggregate
from collector.types import Bar

CAS_DAY = date(2026, 10, 6)       # closing-auction era: continuous 09:15-15:15
OLD_DAY = date(2026, 7, 30)       # before 3 Aug 2026: continuous 09:15-15:30
MUHURAT = date(2026, 11, 8)       # served special session: continuous 14:20-15:15 (CM_CAS)
SOURCES = ("TICKS", "TICKS", "HIST", "TICKS", "HIST_BACKFILL", "TICKS", "TICKS")


def _at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def _minute(day: date, i: int, start=(9, 0)) -> Bar:
    ts = _at(day, *start) + timedelta(minutes=i)
    o = 100 + (i % 7)
    return Bar("X", "1m", ts, o, o + 2 + i % 3, o - 1 - i % 2, o + (i % 5) - 2, 10 * (i + 1),
               SOURCES[i % len(SOURCES)] if i % 11 else "TICKS", i % 4, i != 200)


def _day(day: date, start=(9, 0), n=420) -> list[Bar]:
    """One day of 1m bars from ``start``, past both ends of the session (out-of-session minutes must be ignored)."""
    return [_minute(day, i, start) for i in range(n)]


def _series() -> list[Bar]:
    rows = _day(CAS_DAY) + _day(OLD_DAY) + _day(MUHURAT, start=(14, 0), n=110)
    hole = _at(CAS_DAY, 10, 2)
    rows = [b for b in rows if b.ts_open != hole]                          # a missing minute: its buckets are not whole
    dup = _at(CAS_DAY, 11, 41)
    rows.append(Bar("X", "1m", dup, 90, 120, 80, 95, 7, "HIST", 9))        # reversed below: given first, so it loses
    rows.insert(0, Bar("X", "1m", _at(CAS_DAY, 12, 3), 1, 1, 1, 1, 1, "TICKS", 1))   # reversed below: given last, so it wins
    return list(reversed(rows))                                            # unsorted input


def _canon(bars) -> list[tuple]:
    return [(b.ts_open.astimezone(timezone.utc).isoformat(), b.ts_open.utcoffset(), b.tf, b.o, b.h, b.l, b.c, b.v,
             b.source, b.n_ticks, b.complete) for b in bars]


def _digest(bars) -> tuple[int, str]:
    rows = _canon(bars)
    return len(rows), hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


AGGREGATE = {
    ("5m", False): (155, "c8cf173da3f38d29"), ("5m", True): (158, "def6215ed32937ed"),
    ("15m", False): (49, "ae902e86bc7489a6"), ("15m", True): (53, "667a4accb3c01d74"),
    ("60m", False): (10, "90c782d13a2bd0a7"), ("60m", True): (14, "780aa961d33c246b"),
}
STACK = ((214, "a1064f68c66f2b19"), (0, "4f53cda18c2baa0c"), (47, "49f46390b352f031"), (141, "2f190ce8a2c06553"),
         {"5m": 3, "15m": 4, "60m": 4}, {"5m": 3, "15m": 3, "60m": 2}, {"5m": 0, "15m": 0, "60m": 29})
ROLL_UP = ((48, "f6c89c3115db1bb4"), (9, "cc7b5a1f5cff95d8"))


@pytest.mark.parametrize("tf,partial", sorted(AGGREGATE))
def test_aggregate_golden(tf, partial):
    assert _digest(aggregate(_series(), tf, include_partial=partial)) == AGGREGATE[(tf, partial)]


def test_aggregate_anchor_and_clip_rules_readable():
    bars = _series()
    sixty = {b.ts_open: b for b in aggregate(bars, "60m", include_partial=True)}
    # the constant 09:15 grid, clipped at the close: 15:15 (15 minutes) before 3 Aug, 14:15 last in the CAS era
    assert [t.strftime("%H:%M") for t in sixty if t.date() == OLD_DAY] == [
        "09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"]
    assert sixty[_at(OLD_DAY, 15, 15)].v == sum(10 * (i + 1) for i in range(375, 390))
    assert [t.strftime("%H:%M") for t in sixty if t.date() == CAS_DAY][-1] == "14:15"
    # Muhurat: the 09:15 grid stays (F5 unverified); the 14:15 15m / 60m buckets start before the 14:20 open
    fifteen = {b.ts_open: b for b in aggregate(bars, "15m", include_partial=True) if b.ts_open.date() == MUHURAT}
    assert min(fifteen) == _at(MUHURAT, 14, 15) and fifteen[_at(MUHURAT, 14, 15)].complete is False
    assert _at(MUHURAT, 14, 15) not in {b.ts_open for b in aggregate(bars, "15m")}
    # dedupe: the last one given wins (12:03 = 1, 11:41 stays the series' own); the hole at 10:02 leaves 10:00 not whole
    five = {b.ts_open: b for b in aggregate(bars, "5m", include_partial=True)}
    assert five[_at(CAS_DAY, 12, 0)].l == 1 and five[_at(CAS_DAY, 11, 40)].h == 109
    assert _at(CAS_DAY, 10, 0) not in {b.ts_open for b in aggregate(bars, "5m")}


def test_timeframe_stack_golden():
    bars = sorted({b.ts_open: b for b in _series()}.values(), key=lambda b: b.ts_open)
    st = TimeframeStack("X", {"1m": 2000, "5m": 2000, "15m": 2000, "60m": 2000})
    closed = []
    for b in bars:
        out = st.add_1m(b)
        closed += out["5m"] + out["15m"] + out["60m"]
    st2 = TimeframeStack("X")
    part = [b for b in bars if b.ts_open < _at(CAS_DAY, 11, 44)]
    for b in part:
        st2.add_1m(b)
    flushed = st2.flush(_at(CAS_DAY, 11, 45) + timedelta(seconds=2))       # the open 11:40 5m ends at end + grace
    seeded = TimeframeStack("X")
    seeded.seed(part)
    got = (_digest(closed), _digest(flushed["5m"] + flushed["15m"] + flushed["60m"]),
           _digest(seeded.pending("5m") + seeded.pending("15m") + seeded.pending("60m")),
           _digest(seeded.series("5m") + seeded.series("15m") + seeded.series("60m")),
           dict(st.incomplete_buckets), dict(st2.incomplete_buckets), {tf: len(st2.pending(tf)) for tf in ("5m", "15m", "60m")})
    assert got == STACK


def test_roll_up_golden():
    five = [b for b in aggregate(_series(), "5m") if b.ts_open != _at(OLD_DAY, 10, 20)]   # a missing 5m bar
    five.append(Bar("X", "5m", _at(CAS_DAY, 15, 15), 1, 1, 1, 1, 1, "TICKS", 1))         # after the close: ignored
    five = list(reversed(five))
    assert (_digest(replay_walk.roll_up(five, "15m")), _digest(replay_walk.roll_up(five, "60m"))) == ROLL_UP


def test_roll_up_clip_rule_readable():
    five = aggregate(_day(OLD_DAY), "5m")
    sixty = replay_walk.roll_up(five, "60m")
    assert sixty[-1].ts_open == _at(OLD_DAY, 15, 15) and sixty[-1].complete is True   # 3 five-minute bars, clipped


@pytest.mark.parametrize("minute,bar5", [((9, 15), (9, 15)), ((9, 19), (9, 15)), ((9, 20), (9, 20)),
                                         ((11, 27), (11, 25)), ((15, 14), (15, 10)), ((14, 22), (14, 20))])
def test_single_minute_gap_gates_its_five_minute_bar_golden(tmp_path, minute, bar5):
    pytest.importorskip("pyarrow")
    pytest.importorskip("polars")
    pytest.importorskip("duckdb")
    pytest.importorskip("numba")
    from collector import service
    from collector.collector import GapEvent
    from collector.tests.test_service import at, make_engine

    clock = [at(11, 28)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    eng.runtimes["AAA"] = rt
    ts = at(*minute)
    eng._on_gap(GapEvent(ts.astimezone(timezone.utc), (ts + timedelta(seconds=40)).astimezone(timezone.utc), 15.0,
                         (ts,), ("AAA",)))
    assert rt.gap_bar5_open == at(*bar5) and rt.gap_bar5_open.utcoffset() == timedelta(hours=5, minutes=30)
    assert (rt.gap_bar5_open.second, rt.gap_bar5_open.microsecond) == (0, 0)
