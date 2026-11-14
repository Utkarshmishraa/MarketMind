"""T-2053 (live 26 Oct 16:05-16:17 IST: 1,460 Kite history calls from the daily scan in 12 min): a stored daily bar
whose close was later corrected (stored before the official close was final) moved ONLY the newest stored session,
and refresh_daily treated it as a corporate action: a 450-day refetch for ~710 symbols every evening. One moved newest
bar is a close correction (upsert the overlap); a corporate action moves the whole overlap (full refetch, T-498).
SIMULATED bars only; the target session is passed explicitly (no wall clock)."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.test_t498_corporate_action import bars, service_with


def _next_weekday(day: date) -> date:
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def test_a_corrected_newest_close_is_upserted_without_a_full_refetch(tmp_path, monkeypatch):
    stored = bars(date(2026, 5, 1), 60, lambda i: 200.0 + i)
    last = stored[-1]
    target = _next_weekday(last.session)
    official = Bar(last.ts, last.open, last.high, last.low, last.close - 4.0, last.volume)   # 6144 -> 6140 kind
    kite = stored[:-1] + [official, Bar(datetime.combine(target, datetime.min.time(), IST), 251, 252, 249, 250.5, 1e5)]
    service, calls = service_with(tmp_path, monkeypatch, stored, kite)
    asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    after = service.store.daily_bars("SPLITCO")
    assert len(calls) == 1                                       # the overlap read only, no 450-day refetch
    assert len(after) == 61 and after[-2].close == official.close and after[-1].close == 250.5
    assert after[0].close == stored[0].close                     # older history untouched
    assert service.state["daily_readjusted"]["symbols"] == {}    # not reported as a corporate action
    assert service.state["daily_close_corrected"]["count"] == 1
    assert service.state["daily_close_corrected"]["sample"]["SPLITCO"].startswith(last.session.isoformat())


def test_a_moved_older_session_still_refetches_the_whole_series(tmp_path, monkeypatch):
    stored = bars(date(2026, 5, 1), 60, lambda i: 200.0 + i)
    target = _next_weekday(stored[-1].session)
    moved = stored[-3]
    kite = [Bar(b.ts, b.open, b.high, b.low, b.close * 0.9, b.volume) if b is moved else b for b in stored]
    kite.append(Bar(datetime.combine(target, datetime.min.time(), IST), 261, 262, 259, 260.5, 1e5))
    service, calls = service_with(tmp_path, monkeypatch, stored, kite)
    asyncio.run(service.refresh_daily(["SPLITCO"], {"SPLITCO": 1}, target))
    assert len(calls) == 2                                       # overlap read, then the full refetch (T-498)
    assert "SPLITCO" in service.state["daily_readjusted"]["symbols"]
    assert service.state["daily_close_corrected"]["count"] == 0
