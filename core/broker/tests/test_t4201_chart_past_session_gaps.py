"""T-4201 (RELIANCE 15m, Range 5D, 19 Nov 2026: 10 candles for 17 Nov and none for 18 Nov).

Root cause, failing on the old code: the gap check (session_gap, T-2416) looked inside the NEWEST held session only, so a
session before it that was stored partly (a read cut short) or never (a day the process was down) stayed missing for
good: the tail read started at the newest bar and the head read only before the first bar. Now every trading session
between the first and the newest held day, inside the asked range, is checked against the session grid and read from
Kite. Every candle is SIMULATED; no Kite, no network; a fixed clock."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from src.services import chart_history_service as svc
from tests.test_t2416_chart_session_gaps import Kite, _bar, _hhmm, _reset, _session, _write

IST = svc.IST
MON, TUE, WED, THU, FRI = (date(2026, 11, d) for d in (16, 17, 18, 19, 20))   # 16-20 Nov 2026: five trading days
NOW = datetime(2026, 11, 20, 10, 31, tzinfo=IST)   # Friday, in session


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._GAP_DAYS_CHECKED.clear()
    _reset()
    yield
    svc._GAP_DAYS_CHECKED.clear()
    _reset()


def _stock_session(day: date, step: int = 15) -> list[dict]:
    """A stock's session: its continuous trading ends at 15:15, so the last 15-minute bar opens 15:00."""
    return _session(day, step, until=(15, 0))


def _read(base, kite, interval="15minute", start=MON, now=NOW):
    since = datetime.combine(start, datetime.min.time(), IST)
    return svc.get_candles("NIFTY", interval, since.astimezone(timezone.utc), now.astimezone(timezone.utc),
                           client_factory=lambda: kite, cache_base=base, now=now.astimezone(timezone.utc),
                           tail_wait_seconds=svc.TAIL_WAIT_SECONDS)


def test_a_session_before_the_newest_that_is_partly_held_or_not_held_is_read_from_kite(tmp_path):
    truth = [c for d in (MON, TUE, WED, THU) for c in _stock_session(d)] + [_bar(FRI, 9, 15), _bar(FRI, 9, 30)]
    held = (_stock_session(MON) + _stock_session(TUE)[:10]            # Tuesday: ten bars, then nothing (a read cut short)
            + _stock_session(THU) + [_bar(FRI, 9, 15), _bar(FRI, 9, 30)])   # Wednesday: no bar at all
    _write(tmp_path, "15minute", held)
    kite = Kite(truth)
    body = asyncio.run(_read(tmp_path, kite))
    asked_days = {asked[1][:10] for asked in kite.asked}
    assert {"2026-11-17", "2026-11-18"} <= asked_days, kite.asked      # old code: only the tail from Friday's newest bar
    for day in (TUE, WED):
        assert _hhmm(body["candles"], day) == _hhmm(_stock_session(day), day), day
    assert _hhmm(svc.load_cache("NIFTY", "15minute", tmp_path), WED) == _hhmm(_stock_session(WED), WED)


def test_a_complete_history_is_not_asked_again_and_a_bar_kite_lacks_is_asked_once(tmp_path):
    truth = [c for d in (MON, TUE, WED, THU) for c in _stock_session(d) if c["date"][11:16] != "11:00" or d != WED]
    truth += [_bar(FRI, 9, 15), _bar(FRI, 9, 30)]
    _write(tmp_path, "15minute", [c for c in truth if c["date"][:10] != "2026-11-18"][:-2] + [_bar(FRI, 9, 15), _bar(FRI, 9, 30)])
    first = Kite(truth)
    asyncio.run(_read(tmp_path, first))
    assert any(asked[1][:10] == "2026-11-18" for asked in first.asked)
    later = Kite(truth)                       # Wednesday lacks its 11:00 bar at Kite itself: it is not asked a second time
    asyncio.run(_read(tmp_path, later, now=NOW + timedelta(minutes=1)))
    assert all(asked[1][:10] >= "2026-11-20" for asked in later.asked), later.asked


def test_a_holiday_inside_the_range_is_not_a_gap(tmp_path):
    from src.services import market_state_service as ms
    sat = date(2026, 11, 14)
    assert ms.is_trading_day(sat) is False
    days = [d for d in (date(2026, 11, 12), date(2026, 11, 13), MON, TUE) ]
    held = [c for d in days for c in _stock_session(d)]
    since = datetime.combine(date(2026, 11, 12), datetime.min.time(), IST).astimezone(timezone.utc)
    to = datetime(2026, 11, 17, 15, 30, tzinfo=IST).astimezone(timezone.utc)
    assert svc.past_session_gaps(held, "15minute", since, to) == []   # Saturday and Sunday hold no bars and need none


def test_the_checks_are_bounded_per_read_and_skip_day_candles_and_minute_noise(tmp_path):
    held = _stock_session(MON) + _stock_session(FRI)                    # Tue, Wed, Thu hold nothing
    since = datetime.combine(MON, datetime.min.time(), IST).astimezone(timezone.utc)
    to = datetime(2026, 11, 20, 15, 30, tzinfo=IST).astimezone(timezone.utc)
    gaps = svc.past_session_gaps(held, "15minute", since, to)
    assert [d for d, _s, _e in gaps] == ["2026-11-17", "2026-11-18", "2026-11-19"]
    assert [d for d, _s, _e in svc.past_session_gaps(held, "15minute", since, to, limit=2)] == ["2026-11-17", "2026-11-18"]
    assert svc.past_session_gaps(held, "15minute", since, to, {"2026-11-17"})[0][0] == "2026-11-18"
    assert svc.past_session_gaps(held, "day", since, to) == []
    quiet = [c for c in _session(TUE, 1, until=(15, 14)) if int(c["date"][14:16]) % 4]   # an illiquid stock: a bar in three minutes of four
    assert svc.past_session_gaps(_stock_session(MON, 1) + quiet + _stock_session(FRI, 1), "minute", since, to,
                                 limit=9)[0][0] == "2026-11-18"        # Tuesday's quiet minutes are not a gap; empty Wednesday is


def test_a_contract_is_not_checked_session_by_session(tmp_path):
    """An option trades in few minutes of a session; a missing bar there is no gap, so no past session is asked of Kite."""
    held = _stock_session(MON) + _stock_session(FRI)                    # Tue, Wed, Thu hold nothing
    cache = svc.cache_path("NIFTY26N2025500CE", "15minute", tmp_path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(held), encoding="utf-8")
    kite = Kite([])
    since = datetime.combine(MON, datetime.min.time(), IST)
    asyncio.run(svc.get_candles("NIFTY26N2025500CE", "15minute", since.astimezone(timezone.utc), NOW.astimezone(timezone.utc),
                                client_factory=lambda: kite, cache_base=tmp_path, now=NOW.astimezone(timezone.utc), exchange="NFO",
                                token=12345, tail_wait_seconds=svc.TAIL_WAIT_SECONDS))
    assert all(asked[1][:10] not in ("2026-11-17", "2026-11-18", "2026-11-19") for asked in kite.asked), kite.asked
