"""T-3186: idea_daily_bars takes Kite's corrected close the morning after, before the pre-open.

Old behaviour: refresh_daily read only when ``last < target``, so a symbol holding the session's pre-auction close (M&M
3,261 on 6 Nov 2026, final 3,287.20) kept it for the next session's levels and scans. SIMULATED bars, a fixed clock and the
real session calendar (Fri 6 Nov and the Muhurat Sun 8 Nov 2026 are sessions)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

from ideas import clock as clk
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_t498_corporate_action import bars, service_with

SESSION = date(2026, 11, 6)
SUNDAY_LOGIN = datetime(2026, 11, 8, 13, 10, tzinfo=IST)
EVENING = datetime(2026, 11, 6, 16, 28, tzinfo=IST)


def _stored() -> list[Bar]:
    series = bars(date(2026, 8, 3), 70, lambda i: 3000.0 + i)
    series = [b for b in series if b.session < SESSION]
    return series + [Bar(datetime.combine(SESSION, datetime.min.time(), IST), 3200.0, 3283.8, 3190.0, 3261.0, 8224461.0)]


def _corrected(stored: list[Bar]) -> list[Bar]:
    last = stored[-1]
    return stored[:-1] + [Bar(last.ts, last.open, 3290.0, last.low, 3287.2, 8514909.0)]


def test_the_morning_pass_replaces_the_held_close_without_a_full_refetch(tmp_path, monkeypatch):
    stored = _stored()
    service, calls = service_with(tmp_path, monkeypatch, stored, _corrected(stored))
    service._prev[("SPLITCO", date(2026, 11, 8))] = "levels built on 3,261"
    with clk.use(clk.ManualClock(SUNDAY_LOGIN)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, SESSION, reread_closes=True))
    after = service.store.daily_bars("SPLITCO")
    assert after[-1].close == 3287.2 and after[-1].volume == 8514909.0
    assert len(after) == len(stored) and after[0].close == stored[0].close
    assert len(calls) == 1                                                  # T-2053: no 450-day refetch
    assert service.state["daily_readjusted"]["symbols"] == {}
    assert service.state["daily_close_reread"]["corrected"] == 1
    assert ("SPLITCO", date(2026, 11, 8)) not in service._prev              # the next session's levels are rebuilt


def test_without_the_morning_pass_a_symbol_holding_the_session_is_not_read(tmp_path, monkeypatch):
    stored = _stored()
    service, calls = service_with(tmp_path, monkeypatch, stored, _corrected(stored))
    with clk.use(clk.ManualClock(EVENING)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, SESSION))
    assert service.store.daily_bars("SPLITCO")[-1].close == 3261.0 and calls == []


def test_a_real_readjustment_in_the_morning_still_replaces_the_whole_series(tmp_path, monkeypatch):
    stored = _stored()
    split = [Bar(b.ts, b.open / 2, b.high / 2, b.low / 2, b.close / 2, b.volume * 2) for b in stored]
    service, calls = service_with(tmp_path, monkeypatch, stored, split)
    with clk.use(clk.ManualClock(SUNDAY_LOGIN)):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, SESSION, reread_closes=True))
    assert len(calls) == 2 and "SPLITCO" in service.state["daily_readjusted"]["symbols"]
    assert service.store.daily_bars("SPLITCO")[-1].close == split[-1].close


def test_the_pre_open_ends_the_pass(tmp_path, monkeypatch):
    stored = _stored()
    service, calls = service_with(tmp_path, monkeypatch, stored, _corrected(stored))
    with clk.use(clk.ManualClock(datetime(2026, 11, 8, 18, 30, tzinfo=IST))):
        asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, SESSION, reread_closes=True))
    assert calls == [] and service.state["daily_close_reread"]["not_reached"] == 1


def test_due_once_per_session_and_a_saved_scan_is_the_record(tmp_path, monkeypatch):
    service, _ = service_with(tmp_path, monkeypatch, _stored(), _stored())
    evening = {"as_of": "2026-11-06", "created_at": EVENING.isoformat()}
    morning = {"as_of": "2026-11-06", "created_at": SUNDAY_LOGIN.isoformat()}
    service.clock = lambda: SUNDAY_LOGIN
    assert service.closes_reread_due(evening) is True
    assert service.closes_reread_due(morning) is False
    assert service.closes_reread_due(None) is True
    service.clock = lambda: EVENING
    assert service.closes_reread_due(evening) is False
