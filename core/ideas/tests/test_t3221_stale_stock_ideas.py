"""T-3221: stock ideas still ACTIVE weeks after their 10-session Flash limit (live 7 Nov 2026: 16 Oct HAL, KARURVYSYA,
SGMART and 40 more stock ideas never ended). The slow pass advanced a stored stock idea only through its re-derivation,
which reaches a session only while it sits in the equity sweep's 15-session window and only while today's rules derive
the very same idea. One they no longer derive, or one older than the window, never got a stop, target or time exit.
Now every open stock idea of an earlier session walks on its own stored levels (ideas/own_levels.py) each pass.
Ideas, prices and times are SIMULATED (fixed clock via ``detected_at`` / ``now``); no Kite, no network, no orders. The
first test fails on the old code (own_levels_open read only marked ideas: the 16 Oct idea stayed ACTIVE)."""
from __future__ import annotations

from datetime import date, timedelta

import shared.session

from ideas.tests.test_t1491_own_stored_levels import (HAL_DAY, TODAY, _Pass, _bar, _daily, _equity, _option,
                                                      _stored)
from ideas.tests.test_t2014_side_cap_and_direction import _config, _screen


def _sessions(start: date, until: date) -> list[date]:
    schedule = shared.session.load()
    day, out = start, []
    while day <= until:
        if schedule.is_trading_day(day):
            out.append(day)
        day += timedelta(days=1)
    return out


def _quiet_bars(days: list[date]) -> list:
    """One 15-minute bar a session, well inside the stored stop 95 and target 110."""
    return [_bar(day, "11:00", 100.0, 101.0, 99.0, 100.0) for day in days]


def _store_on_its_day(store, idea) -> None:
    store.save_ideas([idea], screen=_screen(idea), detected_at=idea.entry_at, live_session=idea.opened_session)


def test_an_old_stock_idea_no_pass_re_derives_ends_at_its_own_flash_time_limit(tmp_path, monkeypatch):
    sessions = _sessions(HAL_DAY, TODAY)
    run = _Pass(tmp_path, monkeypatch, {1: _quiet_bars(sessions)})
    _config(monkeypatch)
    monkeypatch.setattr("ideas.ideas.service.daily_contexts", lambda *a, **k: _daily(TODAY))
    first = _equity()                                   # FLASH, 16 Oct, never marked, never re-derived
    _store_on_its_day(run.service.store, first)

    open_count, created = run.run()

    assert open_count == 1 and created == 1             # a past exit is recorded and said, never offered
    [said] = [r for r in run.service.store.inbox.select(statuses=["ALERT_ONLY"], limit=50)
              if r["payload"]["event_type"] == "NOT_OFFERED"]
    assert said["payload"]["detail"]["reason"] == "replayed" and said["payload"]["entry_event"] == "TIME_EXIT"
    row = _stored(run.service.store, first.idea_id)
    assert row["status"] == "CLOSED"
    *_, ended = row["events"]
    tenth = sessions[9]                                 # the entry session counts as 1 (lifecycle.time_limit_sessions)
    assert ended["type"] == "TIME_EXIT" and ended["detail"]["reason"] == "FLASH_TIME_LIMIT"
    assert ended["at"].startswith(tenth.isoformat()) and ended["price"] == 100.5
    assert run.run() == (0, 0)                          # ended: out of the read, nothing a second time


def test_an_old_stock_idea_reaches_its_stored_stop_before_the_time_limit(tmp_path, monkeypatch):
    sessions = _sessions(HAL_DAY, TODAY)
    bars = _quiet_bars(sessions[:3]) + [_bar(sessions[3], "11:00", 100.0, 100.5, 94.0, 94.5)]
    run = _Pass(tmp_path, monkeypatch, {1: bars})
    _config(monkeypatch)
    monkeypatch.setattr("ideas.ideas.service.daily_contexts", lambda *a, **k: _daily(TODAY))
    first = _equity()
    _store_on_its_day(run.service.store, first)

    run.run()

    row = _stored(run.service.store, first.idea_id)
    assert row["status"] == "CLOSED" and row["events"][-1]["type"] == "STOP_HIT"
    assert row["events"][-1]["price"] == 95.0 and row["events"][-1]["at"].startswith(sessions[3].isoformat())


def test_todays_stock_ideas_and_unmarked_option_ideas_stay_with_their_own_pass(tmp_path, monkeypatch):
    run = _Pass(tmp_path, monkeypatch, {})
    _config(monkeypatch)
    today = _equity(session=TODAY)                      # the live re-derivation still owns today's ideas
    option = _option()                                  # carried option ideas keep their own lane (T-1887)
    for idea in (today, option):
        _store_on_its_day(run.service.store, idea)
    store = run.service.store

    assert store.own_levels_open(before=TODAY) == []
    assert store.own_levels_open() == []                # callers without a session read what they read before
    old = _equity(session=date(2026, 11, 5))
    _store_on_its_day(store, old)
    assert [r["idea_id"] for r in store.own_levels_open(before=TODAY)] == [old.idea_id]
    assert store.own_levels_open() == []
