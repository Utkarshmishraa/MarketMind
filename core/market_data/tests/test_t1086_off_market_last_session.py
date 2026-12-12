"""T-1086: off-market with no live Kite read, the index list and the ATM answer from the last completed session.

Live Sat 24 Oct 2026 (production 387f5b60): the Kite login had expired, /api/market/indices answered 503, so the
Dashboard's NIFTY 50 / NIFTY BANK cards said "Not available: Kite session expired" and Options "At the money" said
"Not available", while /charts showed Friday's session from candles this service already held. Now:
- the last-session move falls back to the daily candles the candle cache holds (no Kite call);
- out of session, a failed live index read answers with those closes, labelled KITE_LAST_SESSION (never live);
- out of session, a failed OI read answers with the last recorded chain's ATM, labelled the same.
In session the live failure still stands. SIMULATED Kite, fixed clocks, temp folders; fails on the old code (503).
"""
import asyncio
from datetime import datetime

from fastapi.testclient import TestClient

from market_data import api as api_mod
from market_data import chain as chain_mod
from market_data import history_days as hd
from market_data.api import create_app
from market_data.chain import IST, InsightData
from market_data.snapshots import SnapshotStore
from market_data.tests.test_t1086_last_session import DAILY
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

SATURDAY = datetime(2026, 10, 24, 6, 30, tzinfo=IST)
CLOSED = {"session_state": "WEEKEND CLOSED", "is_market_open": False}
OPEN = {"session_state": "OPEN", "is_market_open": True}


# The cache as it must be on Sat 24 Oct: daily candles through Friday 23 Oct, the exchange's previous session
HELD_TO_FRIDAY = DAILY + [["2026-10-22T00:00:00+0530", 22811, 22850, 22700, 22735.0, 0],
                          ["2026-10-23T00:00:00+0530", 22735, 22760, 22580, 22600.0, 0]]


class HeldCache:
    def __init__(self, candles=HELD_TO_FRIDAY):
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
    assert move["date"] == "2026-10-23" and move["close"] == 22600.0 and move["source"] == "KITE_DAILY_CANDLES_HELD"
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
    assert nifty["last"] == 22600.0 and nifty["change"] == -135.0 and nifty["percent_change"] == -0.59
    assert nifty["previous_close"] == 22735.0 and nifty["source"] == "KITE_LAST_SESSION"
    assert nifty["last_session"]["date"] == "2026-10-23"
    assert nifty["timestamp"].startswith("2026-10-23T15:")           # that session's close, never now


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


# -- the live state of Sat 24 Oct 07:45 (196ed6b8): the real candle cache was EMPTY ---------------------------------
# history_days.sqlite3 copied out of marketmind-prod-market-data held 0 rows: its disk store went live at the 06:00
# deploy, after Kite's token had expired, and the 07:41 restart emptied memory. Nothing had ever asked for Friday's
# daily candle while Kite still answered (a day candle is storable only after IST midnight), so the fallback had
# nothing to read. /charts showed Friday from the server's own display files, not from this service.
SAT_MIDNIGHT = datetime(2026, 10, 24, 0, 5, tzinfo=IST)     # Friday's token still valid (Kite expires it ~06:00-07:30)
SAT_MORNING = datetime(2026, 10, 24, 7, 45, tzinfo=IST)


class CachedKite:
    """The real read path: KiteClient.historical through a real HistoryDays; ``expired`` refuses every Kite call."""
    request_observer = None

    def __init__(self, cache, expired):
        self.candle_cache, self.expired, self.calls = cache, expired, 0

    async def historical(self, token, interval, start, end, oi=True):
        async def fetch(lo, hi):
            self.calls += 1
            if self.expired:
                raise chain_mod.KiteError("Kite session expired: log in again from Settings", "TOKEN_EXPIRED")
            return [c for c in HELD_TO_FRIDAY if lo <= hd.bar_open(c[0]) <= hi]
        return await self.candle_cache.get(token, interval, start, end, oi, fetch)


def test_live_state_empty_cache_answers_503_with_the_honest_reason(tmp_path, monkeypatch):
    cache = hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: SAT_MORNING)
    data = InsightData(CachedKite(cache, expired=True))
    client = _client(tmp_path, monkeypatch, CLOSED, data=data)
    assert client.get("/api/market/indices").status_code == 503   # nothing held: no invented last session
    reason = asyncio.run(data.last_sessions(SATURDAY))["NIFTY"]["last_session_reason"]
    assert "2026-10-23 daily candle is not in the candle cache" in reason


def test_a_cache_short_of_the_previous_session_is_not_the_last_session():
    # held through Wed 21 Oct only: on Sat 24 Oct that is NOT the last session (Fri 23 Oct was one)
    data = InsightData(ExpiredKite(HeldCache(DAILY)))
    row = asyncio.run(data.last_sessions(SATURDAY))["NIFTY"]
    assert row["last_session"] is None
    assert "holds sessions through 2026-10-21 only, not the last session 2026-10-23" in row["last_session_reason"]


def test_background_read_holds_friday_on_disk_and_survives_the_restart(tmp_path, monkeypatch):
    path = tmp_path / "history_days.sqlite3"

    async def overnight():   # Sat 00:05: no reader, Kite still valid; the service's own loop reads once
        data = InsightData(CachedKite(hd.HistoryDays(path, now=lambda: SAT_MIDNIGHT), expired=False))
        loop = asyncio.ensure_future(data.keep_last_sessions_held(period=3600, clock=lambda: SAT_MIDNIGHT))
        # The read covers EVERY index, one after another, each stored to disk through a worker thread. Gate run of
        # c5fc7ebb: waiting only for NIFTY and then ending the loop cancelled the read before the later indices were
        # stored (a race only a loaded machine loses), so the restart had to ask Kite for them. Wait for the whole read.
        for _ in range(1000):
            task = data._last_session_task
            if task is not None and task.done() and set(data._last_session_rows) == set(data.symbols):
                break
            await asyncio.sleep(0.01)
        loop.cancel()
        return set(data.symbols), dict(data._last_session_rows)
    indices, held = asyncio.run(overnight())
    assert set(held) == indices                                     # every index held overnight
    assert {row["date"] for row in held.values()} == {"2026-10-23"}

    kite = CachedKite(hd.HistoryDays(path, now=lambda: SAT_MORNING), expired=True)   # restart + expired login
    payload = _client(tmp_path, monkeypatch, CLOSED, data=InsightData(kite)).get("/api/market/indices")
    assert payload.status_code == 200                               # live 24 Oct 07:45: 503 "Kite session expired"
    nifty = next(r for r in payload.json()["indices"] if r["symbol"] == "NIFTY")
    assert nifty["source"] == "KITE_LAST_SESSION" and nifty["last"] == 22600.0
    assert nifty["last_session"]["date"] == "2026-10-23"
    assert kite.calls == 0                                          # answered from disk, no Kite call


def test_the_service_starts_the_background_read(tmp_path, monkeypatch):
    started = []

    class QuietRecorder:
        on_event = None

        def __init__(self, *_args):
            pass

        async def run(self):
            return None

    data = InsightData(ExpiredKite())

    async def keep():
        started.append(True)
    data.keep_last_sessions_held = keep
    monkeypatch.setattr(api_mod, "Recorder", QuietRecorder)
    with TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=True,
                               sources=ExpiredSources())):
        pass
    assert started == [True]

def test_indices_starts_gift_read_while_previous_session_is_loading(tmp_path, monkeypatch):
    from market_data import gift_nifty

    class Sources:
        async def indices(self):
            return {"provider": "KITE", "indices": [{"symbol": "NIFTY"}]}

    data = InsightData(ExpiredKite())
    reads = []
    close = {"close": 22600.0}
    gift_started = False

    async def last_sessions():
        reads.append("session")
        await asyncio.sleep(0)
        assert gift_started
        return {"NIFTY": {"last_session": close, "last_session_reason": None}}

    async def gift_read(self, cfg):
        nonlocal gift_started
        gift_started = True
        return {"live": None, "live_error": None}

    data.last_sessions = last_sessions
    monkeypatch.setattr(gift_nifty.GiftLive, "read", gift_read)
    app = create_app(data=data, store=SnapshotStore(tmp_path / "snapshots.db"), record=False, sources=Sources())
    result = TestClient(app).get("/api/market/indices")
    assert result.status_code == 200
    assert result.json()["indices"] == [{"symbol": "NIFTY", "last_session": close, "last_session_reason": None}]
    assert reads == ["session"]
