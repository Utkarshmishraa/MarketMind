"""T-1086: off-market with no live Kite read, the index list and the ATM answer from the last completed session.

Live Sat 24 Oct 2026 (production 387f5b60): the Kite login had expired, /api/market/indices answered 503, so the
Dashboard's NIFTY 50 / NIFTY BANK cards said "Not available: Kite session expired" and Options "At the money" said
"Not available", while /chart showed Friday's session from candles this service already held. Now:
- the last-session move falls back to the daily candles the candle cache holds (no Kite call);
- out of session, a failed live index read answers with those closes, labelled KITE_LAST_SESSION (never live);
- out of session, a failed OI read answers with the last recorded chain's ATM, labelled the same.
In session the live failure still stands. SIMULATED Kite, fixed clocks, temp folders; fails on the old code (503).
"""
import asyncio
from datetime import datetime

from fastapi.testclient import TestClient

from insight_data import api as api_mod
from insight_data import chain as chain_mod
from insight_data import history_days as hd
from insight_data.api import create_app
from insight_data.chain import IST, InsightData
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_t1086_last_session import DAILY

SATURDAY = datetime(2026, 10, 24, 6, 30, tzinfo=IST)
CLOSED = {"session_state": "WEEKEND CLOSED", "is_market_open": False}
OPEN = {"session_state": "OPEN", "is_market_open": True}


class HeldCache:
    def __init__(self, candles=DAILY):
        self.candles, self.calls = candles, []

    async def held(self, token, interval, start, end, oi):
        self.calls.append((token, interval))
        return list(self.candles)


class ExpiredKite:
    """Every Kite call is refused (the expired login); only the candle cache answers."""
    request_observer = None

    def __init__(self, cache=None):
        self.candle_cache = cache if cache is not None else HeldCache()

    async def historical(self, *_args, **_kwargs):
        raise chain_mod.KiteError("Kite rejected the access token", "TOKEN_EXPIRED")


class ExpiredSources:
    async def indices(self):
        raise chain_mod.KiteError("Kite rejected the access token", "TOKEN_EXPIRED")

    async def oi_analytics(self, _symbol):
        raise chain_mod.KiteError("Kite rejected the access token", "TOKEN_EXPIRED")


def test_held_returns_the_cached_days_without_a_kite_call(tmp_path):
    async def run():
        days = hd.HistoryDays(tmp_path / "hd.sqlite3", now=lambda: SATURDAY)
        start, end = datetime(2026, 10, 19), datetime(2026, 10, 23, 23, 59, 59)
        bars = [["2026-10-22T00:00:00+0530", 1, 2, 0.5, 22735.0, 0], ["2026-10-23T00:00:00+0530", 1, 2, 0.5, 22600.0, 0]]

        async def fetch(_lo, _hi):
            return bars
        await days.get(260105, "day", start, end, False, fetch)
        reopened = hd.HistoryDays(tmp_path / "hd.sqlite3", now=lambda: SATURDAY)   # after a restart: from disk
        return await days.held(260105, "day", start, end, False), await reopened.held(260105, "day", start, end, False)
    memory, disk = asyncio.run(run())
    assert [c[4] for c in memory] == [22735.0, 22600.0]
    assert [c[4] for c in disk] == [22735.0, 22600.0]


def test_last_session_falls_back_to_the_held_daily_candles():
    async def run():
        data = InsightData(ExpiredKite())
        return await data.last_sessions(SATURDAY)
    moves = asyncio.run(run())
    move = moves["NIFTY"]["last_session"]
    assert move["date"] == "2026-10-21" and move["close"] == 22811.35 and move["source"] == "KITE_DAILY_CANDLES_HELD"
    assert moves["NIFTY"]["last_session_reason"] is None


def _client(tmp_path, monkeypatch, session, data=None, store=None):
    monkeypatch.setattr(chain_mod, "market_session", lambda now=None: session)
    monkeypatch.setattr(api_mod, "market_session", lambda now=None: session)
    data = data or InsightData(ExpiredKite())
    original = data.last_sessions
    data.last_sessions = lambda now=None, wait=chain_mod.LAST_SESSION_WAIT: original(SATURDAY, wait)
    store = store or SnapshotStore(tmp_path / "snapshots.db")
    return TestClient(create_app(data=data, store=store, record=False, sources=ExpiredSources()), raise_server_exceptions=False)


def test_off_market_indices_answer_the_last_session_labelled(tmp_path, monkeypatch):
    body = _client(tmp_path, monkeypatch, CLOSED).get("/api/market/indices")
    assert body.status_code == 200                                  # old code: 503 "Kite rejected the access token"
    payload = body.json()
    assert payload["source"] == "KITE_LAST_SESSION" and payload["provider"] == "KITE"
    assert payload["live_error"].startswith("Kite rejected")
    nifty = next(r for r in payload["indices"] if r["symbol"] == "NIFTY")
    assert nifty["last"] == 22811.35 and nifty["change"] == 148.8 and nifty["percent_change"] == 0.66
    assert nifty["previous_close"] == 22662.55 and nifty["source"] == "KITE_LAST_SESSION"
    assert nifty["last_session"]["date"] == "2026-10-21"
    assert nifty["timestamp"].startswith("2026-10-21T15:")           # that session's close, never now


def test_in_session_the_live_failure_stands(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, OPEN)
    assert client.get("/api/market/indices").status_code == 503
    assert client.get("/api/oi/analytics/NIFTY").status_code == 503


def test_off_market_oi_answers_the_last_recorded_atm(tmp_path, monkeypatch):
    store = SnapshotStore(tmp_path / "snapshots.db")
    side = {"lastPrice": 10, "bidprice": 9, "askPrice": 11, "openInterest": 200,
            "changeinOpenInterest": 25, "totalTradedVolume": 100, "impliedVolatility": 12}
    store.save_chain(datetime.fromisoformat("2026-10-23T15:29:00+05:30"),
                     {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE_LIVE", "spot_price": 22600.0,
                      "atm_strike": 22600, "strikes": [{"strikePrice": 22600, "CE": side, "PE": side}]})
    oi = _client(tmp_path, monkeypatch, CLOSED, store=store).get("/api/oi/analytics/NIFTY")
    assert oi.status_code == 200                                    # old code: 503
    body = oi.json()
    assert body["source"] == "KITE_LAST_SESSION" and body["atm_strike"] == 22600
    assert body["last_session"]["date"] == "2026-10-23" and body["pcr"] is None and body["walls"] == {}
