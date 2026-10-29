"""T-1928 (live 25 Oct, Sunday: the first Dashboard /quotes after each restart took 1.39 s at 06:21 and 1.33 s at 11:56
UTC, the rest 20-40 ms). Root cause: the /quotes REST bodies were held in memory only, so after a restart off-market
the first reader had nothing and waited for Kite for a price that cannot change until the next pre-open. Now the bodies
of the current quiet spell are kept in the insight cache dir and reloaded on the first read; in session nothing is
written or reloaded (unchanged). SIMULATED Kite, fixed clocks, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from insight_data import chain as chain_mod
from insight_data.chain import REST_QUOTES_FILE, InsightData
from insight_data.domain import chain_view
from insight_data.domain.chain_view import FEED_REST
from insight_data.options import IST

SAT = datetime(2026, 10, 24, 13, 17, 5, tzinfo=IST)        # weekend: quiet since Friday's close
MON_LIVE = datetime(2026, 10, 26, 11, 0, 30, tzinfo=IST)   # trading day, in session


class Kite:
    """SIMULATED Kite with a cache dir: the NSE dump and a REST /quote that counts calls; ``block`` makes calls hang."""
    last_error = None

    def __init__(self, cache_dir, block=False):
        self.cache_dir, self.block, self.calls = cache_dir, block, []

    async def instruments(self, exchange="NSE"):
        return [{"instrument_token": "408065", "tradingsymbol": "INFY", "segment": "NSE"}]

    async def quote(self, names):
        self.calls.append(list(names))
        if self.block:
            await asyncio.Event().wait()
        return {n: {"last_price": 1500.0, "timestamp": "2026-10-23 15:29:59", "ohlc": {"close": 1490.0}} for n in names}


@pytest.fixture
def clock(monkeypatch):
    c = SimpleNamespace(now=SAT, t=1000.0)
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: c.now)}))
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=lambda: c.t))
    return c


def _service(kite):
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                       # off-market: no stream packet from today
    return data


async def _drain():
    for _ in range(5):
        await asyncio.sleep(0)


def test_a_restart_off_market_answers_from_the_kept_body_without_kite(tmp_path, clock):
    async def run():
        first = await _service(Kite(tmp_path)).quotes(["NSE:INFY"])
        await _drain()
        assert first["quotes"]["NSE:INFY"]["last_price"] == 1500.0
        assert (tmp_path / REST_QUOTES_FILE).exists()
        clock.now, clock.t = SAT + timedelta(hours=2), 5.0          # a restart: a new process, a new monotonic clock
        kite = Kite(tmp_path, block=True)
        again = await _service(kite).quotes(["NSE:INFY"], wait=0.05)
        return again, kite
    again, kite = asyncio.run(run())
    assert again["pending"] == []                                    # old code: ["NSE:INFY"] after waiting on Kite
    assert again["quotes"]["NSE:INFY"]["feed"] == FEED_REST
    assert again["quotes"]["NSE:INFY"]["cache_age_seconds"] == pytest.approx(7200.0, abs=1.0)
    assert kite.calls == []                                          # a final body is not refetched


def test_in_session_nothing_is_written_and_a_kept_body_is_not_served(tmp_path, clock):
    async def run():
        clock.now = MON_LIVE
        await _service(Kite(tmp_path)).quotes(["NSE:INFY"])
        await _drain()
        assert not (tmp_path / REST_QUOTES_FILE).exists()
        (tmp_path / REST_QUOTES_FILE).write_text(json.dumps({"NSE:INFY": {"wall": SAT.isoformat(), "body": {
            "last_price": 1.0}}}), encoding="utf-8")                  # Saturday's body, read on Monday in session
        kite = Kite(tmp_path)
        got = await _service(kite).quotes(["NSE:INFY"], wait=1.0)
        return got, kite
    got, kite = asyncio.run(run())
    assert kite.calls == [["NSE:INFY"]]
    assert got["quotes"]["NSE:INFY"]["last_price"] == 1500.0


def test_quiet_rows_keeps_only_this_quiet_spell():
    since = SAT - timedelta(days=1)
    rows = {"A": {"wall": SAT.isoformat(), "body": {}}, "B": {"wall": (since - timedelta(seconds=1)).isoformat(), "body": {}},
            "C": {"wall": "not a time", "body": {}}, "D": {"wall": SAT.isoformat(), "body": None}}
    assert list(chain_view.quiet_rows(rows, since)) == ["A"]
    assert chain_view.quiet_rows(rows, None) == {}
