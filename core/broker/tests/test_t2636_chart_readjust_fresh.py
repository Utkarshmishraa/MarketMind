"""T-2636: the chart's corporate-action check compares its cache with FRESH Kite data, once per trading session.

Found 1 Nov 2026: get_candles re-read the last 7 days of an equity through market-data's plain history route, which
serves held completed days without asking Kite, so a split re-adjusted by Kite was never seen (the cache was compared
with itself). It also ran once per CALENDAR day, so weekends and holidays re-ran it although nothing can change. Now it
asks market-data's ``recheck`` read (fresh from Kite) once per session (shared.session.session_of: a weekend belongs to
the last session). SIMULATED market-data: plain reads serve the held, unadjusted days; only a recheck reads "Kite"."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from src.services import chart_history_service as svc

IST = svc.IST
FRIDAY = datetime(2026, 10, 30, 5, 0, tzinfo=timezone.utc)        # Fri 10:30 IST, a session
SUNDAY = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)         # Sun: belongs to Friday's session
MONDAY = datetime(2026, 11, 2, 5, 0, tzinfo=timezone.utc)         # Mon 10:30 IST, the next session


class Response:
    def __init__(self, payload):
        self.status_code, self._payload = 200, payload

    def json(self):
        return self._payload


class HeldMarketData:
    """Day candles by date. Kite re-adjusted (factor 0.5) once ``split`` is set, but market-data's plain read serves
    what it holds (factor 1.0) until a recheck read dropped the token's held days."""

    def __init__(self):
        self.split, self.dropped, self.calls = False, False, []

    async def get(self, url, headers=None, params=None):
        params = dict(params or {})
        self.calls.append(params)
        recheck = params.get("recheck") == "true"
        readjusted = recheck and self.split and not self.dropped
        if readjusted:
            self.dropped = True
        factor = 0.5 if self.split and (recheck or self.dropped) else 1.0
        start = datetime.strptime(params["from"], "%Y-%m-%d %H:%M:%S")
        end = datetime.strptime(params["to"], "%Y-%m-%d %H:%M:%S")
        rows, d = [], start.replace(hour=0, minute=0, second=0)
        while d <= end:
            if d.weekday() < 5:
                p = round((1000 + d.toordinal() % 13) * factor, 2)
                rows.append([d.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 1, p - 1, p, 1000])
            d += timedelta(days=1)
        body = {"provider": "KITE", "candles": rows}
        if recheck:
            body["readjusted"] = readjusted
        return Response(body)


@pytest.fixture(autouse=True)
def _clean():
    for table in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS):
        table.clear()
    yield
    for table in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS):
        table.clear()


def _read(md, tmp_path, now, back=90):
    return asyncio.run(svc.get_candles("SPLITCO", "day", now - timedelta(days=back), now, token=5, now=now,
                                       client_factory=lambda: md, cache_base=tmp_path))


def test_a_split_held_by_market_data_is_still_seen_and_replaces_the_chart_cache(tmp_path):
    md = HeldMarketData()
    _read(md, tmp_path, FRIDAY - timedelta(days=3))       # Tue 27 Oct: cache filled (no check: nothing cached yet)
    md.split = True
    out = _read(md, tmp_path, FRIDAY)
    rechecks = [c for c in md.calls if c.get("recheck") == "true"]
    assert len(rechecks) == 1, "the check asks market-data for a fresh read, never its held days"
    closes = [c["close"] for c in out["candles"]]
    assert closes and all(c < 600 for c in closes), "no unadjusted 1000-level candle survives next to adjusted ones"


def test_the_check_runs_once_per_session_and_not_on_a_weekend(tmp_path):
    md = HeldMarketData()
    _read(md, tmp_path, FRIDAY - timedelta(days=3))
    counts = []
    for now in (FRIDAY, FRIDAY + timedelta(hours=4), SUNDAY, SUNDAY + timedelta(days=0, hours=5), MONDAY):
        svc._READJUST_CHECKED.clear()                    # a restart: the session is read back from the kept state
        svc._TAIL_STATE.clear()
        _read(md, tmp_path, now)
        counts.append(sum(c.get("recheck") == "true" for c in md.calls))
    assert counts == [1, 1, 1, 1, 2]                     # Friday once; Friday later and Sunday none; Monday once
    assert svc.kept_readjust_day(str(tmp_path), "SPLITCO", "day") == "2026-11-02"


def test_an_unverified_day_does_not_run_the_check(tmp_path, monkeypatch):
    from src.services import market_state_service as ms
    md = HeldMarketData()
    _read(md, tmp_path, FRIDAY - timedelta(days=3))
    monkeypatch.setattr(ms, "session_of", lambda now=None: None)
    _read(md, tmp_path, FRIDAY)
    assert not any(c.get("recheck") == "true" for c in md.calls)
