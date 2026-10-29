"""T-1711 / T-1712 / T-1713 (live Sat 24 Oct, after the 15:19 IST deploy): every option-chain and OI-analytics read was
served at once off-market (T-1690) except the first read of each symbol after the restart, which waited for the whole
Kite build (NIFTY 1.0 s, BANKNIFTY 2.2 s, FINNIFTY 1.3 s, MIDCPNIFTY 2.5 s). And each first build asked Kite's history
API once per contract for the previous session's OI (164 historical calls in 20 minutes), because that window
(day-10 09:00 to day-1 23:59) is not whole days: history_days held it in memory only, so every restart asked again,
queued at the shared history budget ahead of the chart's reads.

Fixed: the previous-OI window is whole completed days (held as day pieces on disk, read back after a restart), and
off-market the service builds the served symbols' chains once at start-up through the readers' own cache. These tests
fail on the old code (Kite asked again after a restart; no warm-up: the first read builds). SIMULATED Kite; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime

from fastapi.testclient import TestClient

from insight_data import api as api_mod
from insight_data import chain as chain_mod
from insight_data import history_days as hd
from insight_data.api import create_app
from insight_data.chain import IST, InsightData
from insight_data.domain import chain_view
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_insight_data import FakeKite

MONDAY = datetime(2026, 10, 5, 11, 0, tzinfo=IST)     # in session
SUNDAY = datetime(2026, 10, 4, 12, 0, tzinfo=IST)     # quiet since Thu 1 Oct close (Fri 2 Oct is a holiday)
PREV_DAY = [["2026-10-01T00:00:00+0530", 1, 1, 1, 1, 0, 4000]]


def _clock(monkeypatch, now: datetime) -> None:
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: now)}))


class CountingKite(FakeKite):
    """SIMULATED Kite with the real history read path (KiteClient.historical through a real HistoryDays)."""

    def __init__(self, cache=None):
        self.candle_cache, self.history_calls, self.quote_calls = cache, 0, 0

    async def quote(self, names):
        self.quote_calls += 1
        return await super().quote(names)

    async def historical(self, token, interval, start, end, oi=True):
        async def fetch(lo, hi):
            self.history_calls += 1
            return [c for c in PREV_DAY if lo <= hd.bar_open(c[0]) <= hi]
        return await self.candle_cache.get(token, interval, start, end, oi, fetch)


def _chain_after_prev_oi(data: InsightData) -> dict:
    async def run():
        await data.option_chain("NIFTY")
        await data._prev_oi_tasks["2026-10-05"]
        return await data._build_chain("NIFTY", None)
    return asyncio.run(run())


def test_previous_session_oi_window_is_whole_days():
    start, end = chain_view.completed_days(MONDAY.date(), chain_mod.LAST_SESSION_LOOKBACK_DAYS)
    assert hd.edges_are_clear("day", start, end)
    assert (start.isoformat(), end.isoformat()) == ("2026-09-21T00:00:00", "2026-10-04T23:59:59")


def test_previous_session_oi_is_read_back_from_disk_after_a_restart(tmp_path, monkeypatch):
    _clock(monkeypatch, MONDAY)
    path = tmp_path / "history_days.sqlite3"
    first = CountingKite(hd.HistoryDays(path, now=lambda: MONDAY))
    chain = _chain_after_prev_oi(InsightData(first, ttl=0))
    assert first.history_calls == 4                              # one per contract, as before
    assert chain["oi_change_status"] == "READY"

    restarted = CountingKite(hd.HistoryDays(path, now=lambda: MONDAY))   # a new process on the same disk cache
    chain = _chain_after_prev_oi(InsightData(restarted, ttl=0))
    assert restarted.history_calls == 0                          # old code: 4 more Kite history calls per restart
    atm = next(r for r in chain["strikes"] if r["strikePrice"] == 22400.0)
    assert chain["oi_change_status"] == "READY" and atm["CE"]["changeinOpenInterest"] == 1000


def test_off_market_warm_up_builds_each_served_chain_and_the_first_read_asks_kite_nothing(monkeypatch):
    _clock(monkeypatch, SUNDAY)
    kite = CountingKite()
    kite.historical = FakeKite.historical.__get__(kite)
    data = InsightData(kite)
    data.symbols = {k: data.symbols[k] for k in ("NIFTY", "BANKNIFTY")}   # SIMULATED Kite lists NIFTY contracts only

    async def run():
        warmed = await data.warm_chains()
        calls = kite.quote_calls
        served = await data.option_chain_served("NIFTY")
        await data.oi_analytics("NIFTY")
        return warmed, calls, served
    warmed, calls, served = asyncio.run(run())
    assert warmed["NIFTY"] is None and calls == 2              # index quote + option quotes, built once
    assert warmed["BANKNIFTY"].startswith("KiteError")         # a failing symbol is reported, never raised
    assert kite.quote_calls == calls                           # the first reads are served from the warmed build
    assert served["cache_age_seconds"] is not None and served["symbol"] == "NIFTY"


def test_in_session_the_warm_up_leaves_the_chains_to_the_recorder(monkeypatch):
    _clock(monkeypatch, MONDAY)
    kite = CountingKite()
    assert asyncio.run(InsightData(kite).warm_chains()) == {}
    assert kite.quote_calls == 0


def test_the_service_warms_the_chains_at_start_up_without_waiting(tmp_path, monkeypatch):
    _clock(monkeypatch, SUNDAY)

    class QuietRecorder:
        on_event = None

        def __init__(self, *_args):
            pass

        async def run(self):
            return None
    monkeypatch.setattr(api_mod, "Recorder", QuietRecorder)
    kite = CountingKite()
    kite.historical = FakeKite.historical.__get__(kite)
    data = InsightData(kite)
    data.symbols = {"NIFTY": data.symbols["NIFTY"]}

    async def keep():
        return None
    data.keep_last_sessions_held = keep
    app = create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=True)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

        async def finished():
            return await app.state.chain_warm_task
        client.portal.call(finished)
        assert "chain:NIFTY:" in data._cache                 # old code: nothing built until the first read
        calls = kite.quote_calls
        assert client.get("/api/market/option-chain/NIFTY").status_code == 200
        assert kite.quote_calls == calls

    off = create_app(data=InsightData(CountingKite()), store=SnapshotStore(tmp_path / "t.db"), record=False)
    with TestClient(off):
        assert off.state.chain_warm_task is None              # no background Kite reader where the recorder is off
