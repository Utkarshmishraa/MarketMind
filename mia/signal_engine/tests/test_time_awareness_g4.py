"""Time-awareness audit G4 (24 Oct 2026, docs/designs/time-awareness-audit.md #18 / #24): the signal engine takes every
time-of-day decision from the session schedule (mia/market_schedule.py), special sessions included.

Muhurat Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941): CM_CAS continuous 14:20-15:15, F&O 14:20-15:40, earliest
pre-open 14:05. The old code anchored the opening range, minute offsets, relative volume, re-warm, back-fills and the
retry window on a fixed 09:15 / 08:30-15:45, so that day had no opening range, a near-zero relative volume and a
re-warm that fetched nothing; and the ticker ran all night and weekend. Audit F5 (Kite's 15m/60m anchoring on that
day) is UNVERIFIED: the bucket grid stays 09:15 and the off-grid first bucket is incomplete (never a closed bar).
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from signal_engine import collector as collector_mod, rules as rules_mod, service, scanner, filters
from signal_engine.bars import IST, aggregate, grid_note, session_open_at
from signal_engine.config import ConfigError, _coerce, _leaf
from signal_engine.leases import ContractRuntime
from signal_engine.tests.test_collector import make
from signal_engine.types import Bar

MUHURAT = date(2026, 11, 8)       # Sunday, served special session
MONDAY = date(2026, 11, 9)        # regular session after it
FRIDAY = date(2026, 11, 6)
SATURDAY = date(2026, 11, 7)


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def bar(ts: datetime, v: int = 100, c: float = 100.0) -> Bar:
    return Bar("AAA", "1m", ts, c, c + 1, c - 1, c, v, "TICKS", 1)


def minutes(day: date, hh: int, mm: int, n: int, v: int = 100) -> list[Bar]:
    start = at(day, hh, mm)
    return [bar(start + timedelta(minutes=i), v) for i in range(n)]


# --- opening range and minute offsets (#24) ---------------------------------------------------------------------------
def test_opening_range_starts_at_the_schedule_open_on_muhurat():
    assert session_open_at(MUHURAT) == at(MUHURAT, 14, 20)
    assert scanner.orb_end(MUHURAT, 15) == at(MUHURAT, 14, 35)        # old: 09:30, so the range never formed
    assert scanner.orb_end(FRIDAY, 15) == at(FRIDAY, 9, 30)

    tr = scanner.DayTracker(SimpleNamespace(orb_minutes=15), MUHURAT)
    for b in minutes(MUHURAT, 14, 20, 16):
        tr.on_1m(b)
    assert tr.last_offset == 15 and tr.orb_formed                    # old: offset 320 and never formed


def test_no_schedule_era_means_no_opening_range():
    assert scanner.orb_end(date(1999, 1, 4), 15) is None
    assert scanner.minute_offset(at(date(1999, 1, 4), 10, 0)) is None


# --- relative volume (#24) ----------------------------------------------------------------------------------------------
def regular_history(days=(date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), FRIDAY)) -> list[Bar]:
    return [b for d in days for b in minutes(d, 9, 15, 360, v=100)]          # full CAS-era sessions 09:15-15:14


def test_muhurat_relative_volume_is_unknown_not_near_zero():
    history = regular_history()
    profile = scanner.build_rvol_profile(history, MUHURAT, sessions=5, min_sessions=2)
    assert profile is None                                           # no regular session compares with a 14:20 open
    tr = scanner.DayTracker(SimpleNamespace(orb_minutes=15), MUHURAT)
    for b in minutes(MUHURAT, 14, 20, 10):
        tr.on_1m(b)
    assert scanner.rel_volume(profile, tr) is None
    assert filters.rvol_at(profile, minutes(MUHURAT, 14, 20, 10), at(MUHURAT, 14, 30)) is None


def test_muhurat_session_stays_out_of_the_next_days_profile():
    history = regular_history() + minutes(MUHURAT, 14, 20, 55, v=1)
    profile = scanner.build_rvol_profile(history, MONDAY, sessions=5, min_sessions=2)
    assert profile is not None and profile.sessions == 4              # old: 5 (Muhurat added a day of morning zeros)
    assert profile.avg[0] == 100.0
    tr = scanner.DayTracker(SimpleNamespace(orb_minutes=15), MONDAY)
    tr.on_1m(bar(at(MONDAY, 9, 15), v=100))
    assert scanner.rel_volume(profile, tr) == pytest.approx(1.0)
    assert filters.rvol_at(profile, [bar(at(MONDAY, 9, 15), v=100)], at(MONDAY, 9, 16)) == pytest.approx(1.0)


# --- bucket grid (F5, unverified: anchors kept, failure is explicit) ----------------------------------------------------
def test_off_grid_first_bucket_is_incomplete_and_reported():
    bars_1m = minutes(MUHURAT, 14, 20, 25)                            # 14:20 .. 14:44
    assert [b.ts_open for b in aggregate(bars_1m, "5m")][0] == at(MUHURAT, 14, 20)
    fifteen = aggregate(bars_1m, "15m")
    assert [b.ts_open for b in fifteen] == [at(MUHURAT, 14, 30)]      # 14:15 bucket holds 10 of 15 minutes: not a bar
    partial = aggregate(bars_1m, "15m", include_partial=True)
    assert partial[0].ts_open == at(MUHURAT, 14, 15) and partial[0].complete is False
    note = grid_note(MUHURAT)
    assert note["off_grid"] == ["15m", "60m"] and note["open"] == "14:20" and "not documented" in note["unverified"]
    assert grid_note(FRIDAY) is None


# --- session loop, re-warm, back-fills ----------------------------------------------------------------------------------
def test_rewarm_waits_for_the_muhurat_open_not_09_16():
    calls = []

    async def backfill(symbols, day, full_day=False):
        calls.append((day, full_day))

    stub = SimpleNamespace(_warm_cred_missing=True, session_day=MUHURAT, eod_done=None, warmup={"state": "done"},
                           runtimes={"AAA": None}, _credential_ready=lambda: True, _backfill=backfill)
    asyncio.run(service.Engine._maybe_rewarm(stub, MUHURAT, at(MUHURAT, 10, 0), False))
    assert calls == [] and stub._warm_cred_missing is True             # old: ran at 10:00, fetched nothing, flag cleared
    asyncio.run(service.Engine._maybe_rewarm(stub, MUHURAT, at(MUHURAT, 14, 21), False))
    assert calls == [(MUHURAT, True)] and stub._warm_cred_missing is False


def test_backfill_and_reconcile_wait_for_the_schedule_open():
    fetched = []

    async def fetch(*args):
        fetched.append(args)
        return []

    stub = SimpleNamespace(now=lambda: at(MUHURAT, 11, 0), _mods={"bars": __import__("signal_engine.bars").bars},
                           runtimes={}, _fetch=fetch)
    asyncio.run(service.Engine._backfill(stub, ["AAA"], MUHURAT, full_day=True))
    assert fetched == []                                              # before 14:20 there is nothing to fill


def test_contract_backfill_window_starts_at_the_fo_open():
    c = ContractRuntime.__new__(ContractRuntime)
    c.stream_from = at(MUHURAT, 14, 50)
    start, end = c.backfill_window(MUHURAT)
    assert start == at(MUHURAT, 14, 20) and end == at(MUHURAT, 14, 49)   # old: 09:15
    assert c.backfill_window(date(1999, 1, 4))[0] == at(date(1999, 1, 4), 0, 0)   # no era: wide bound, never an open


def test_retry_window_follows_the_schedule():
    cal = service.load_calendar()
    ts = lambda d, h, m: at(d, h, m).timestamp()                     # noqa: E731
    assert service.retry_window_open(ts(FRIDAY, 8, 30), cal) and not service.retry_window_open(ts(FRIDAY, 8, 29), cal)
    assert service.retry_window_open(ts(FRIDAY, 15, 44), cal) and not service.retry_window_open(ts(FRIDAY, 15, 45), cal)
    assert service.retry_window_open(ts(MUHURAT, 13, 35), cal)        # old: 08:30 on a Sunday
    assert not service.retry_window_open(ts(MUHURAT, 13, 34), cal)
    assert not service.retry_window_open(ts(SATURDAY, 10, 0), cal)


def test_at_time_resolves_literals_and_anchors_per_day():
    assert service.at_time("08:45", MUHURAT) == at(MUHURAT, 8, 45)
    assert service.at_time("CM_CAS.open-30m", MUHURAT) == at(MUHURAT, 13, 50)
    assert service.at_time("CM_CAS.open-30m", FRIDAY) == at(FRIDAY, 8, 45)
    assert service.at_time("FO.close", MUHURAT) == at(MUHURAT, 15, 40)


# --- rule window: anchors accepted and resolved per day -----------------------------------------------------------------
def test_rule_window_anchor_resolves_per_day_and_fails_closed_when_empty():
    r = SimpleNamespace(window=SimpleNamespace(start="CM_CAS.open+15m", end="FO.close-70m"))
    assert rules_mod.window_bounds(FRIDAY, r) == (at(FRIDAY, 9, 30).time(), at(FRIDAY, 14, 30).time())
    assert rules_mod.window_open(at(FRIDAY, 9, 30), r) and not rules_mod.window_open(at(FRIDAY, 14, 31), r)
    assert not rules_mod.window_open(at(MUHURAT, 14, 35), r)          # 14:35 > 14:30: empty that day, nothing passes
    assert rules_mod.window_bounds(date(1999, 1, 4), r) is None
    literal = SimpleNamespace(window=SimpleNamespace(start="09:30", end="14:30"))
    assert rules_mod.window_open(at(FRIDAY, 9, 30), literal)


def test_config_accepts_anchors_and_rejects_anything_else():
    leaf = _leaf("clock")
    assert _coerce("x", leaf, "FO.close-70m") == "FO.close-70m"
    assert _coerce("x", leaf, "08:45") == "08:45"
    for bad in ("8:45", "FO.closing", "CM.open", 845):
        with pytest.raises(ConfigError):
            _coerce("x", leaf, bad)


# --- ticker off while the market is quiet (#18) -------------------------------------------------------------------------
@pytest.mark.parametrize("when,due", [
    (at(FRIDAY, 20, 0), False), (at(SATURDAY, 11, 0), False),       # quiet evening and weekend
    (at(FRIDAY, 8, 44), False), (at(FRIDAY, 8, 45), True),          # 15 min before the 09:00 pre-open
    (at(FRIDAY, 12, 0), True), (at(FRIDAY, 15, 39), True), (at(FRIDAY, 15, 41), False),
    (at(MUHURAT, 9, 0), False), (at(MUHURAT, 13, 49), False), (at(MUHURAT, 13, 50), True),
    (at(MUHURAT, 15, 0), True), (at(MUHURAT, 15, 41), False), (at(MONDAY, 8, 45), True)])
def test_stream_due_follows_the_schedule(when, due):
    assert collector_mod.stream_due(when.timestamp()) is due


def test_quiet_market_never_starts_or_keeps_the_ticker(tmp_path):
    reads = []
    due = [False]
    c, port, _ = make(tmp_path, credentials=lambda: reads.append(1) or ("key", "tok"), stream_due=lambda now: due[0])
    c._supervise()
    assert port.started == 0 and reads == [] and c.watch_state()["reason"] == collector_mod.MARKET_QUIET
    due[0] = True
    c._supervise()
    assert port.started == 1 and port.running
    due[0] = False
    c._supervise()
    assert port.stopped == 1 and not port.running and c.stats()["ws"]["connections"] == 0
