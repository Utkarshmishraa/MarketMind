"""T-1086: the previous session's move is carried before the open.

Live check 22 Oct 06:44 IST: Kite's pre-open quote has last_price == ohlc.close, so every index row read 0.00 change,
and the old code attached last_session only when the payload source was exactly "KITE" while the feed says
KITE_LIVE / KITE_CLOSED / KITE_STALE, so the rows never carried the previous move. Now each row carries last_session
from the two most recent completed Kite daily closes, loaded once per IST day."""
import asyncio
from datetime import date, datetime
from types import SimpleNamespace

from market_data import chain as chain_mod
from market_data.chain import IST, InsightData
from market_data.domain.chain_view import last_session_move
from market_data.snapshots import SnapshotStore

TODAY = date(2026, 10, 22)
DAILY = [  # Kite daily candles: [timestamp, open, high, low, close, volume]
    ["2026-10-19T00:00:00+0530", 22800, 22900, 22700, 22850.0, 0],
    ["2026-10-20T00:00:00+0530", 22850, 22950, 22750, 22662.55, 0],
    ["2026-10-21T00:00:00+0530", 22700, 22850, 22650, 22811.35, 0],
]


class DailyKite:
    request_observer = None

    def __init__(self, candles=DAILY, fail_for=()):
        self.candles, self.fail_for, self.calls = candles, set(fail_for), []

    async def historical(self, token, interval, start, end, oi=True):
        self.calls.append((token, interval, start, end, oi))
        if token in self.fail_for:
            raise chain_mod.KiteError("Kite session expired", "TOKEN_EXPIRED")
        return list(self.candles)


def test_move_from_two_latest_completed_closes():
    move, reason = last_session_move(DAILY, TODAY)
    assert reason is None
    assert move == {"date": "2026-10-21", "close": 22811.35, "change": 148.8, "change_pct": 0.66,
                    "high": 22850.0, "low": 22650.0,                       # T-3880: the same daily candle's range
                    "previous_date": "2026-10-20", "previous_close": 22662.55, "source": "KITE_DAILY_CANDLES"}
    # today's (incomplete) candle is never the last session
    move, _ = last_session_move(DAILY + [["2026-10-22T00:00:00+0530", 22811, 22830, 22800, 22811.35, 0]], TODAY)
    assert move["date"] == "2026-10-21"
    assert last_session_move(DAILY[:1], TODAY) == (None, "fewer than two completed daily closes before 2026-10-22 "
                                                         "in Kite daily candles")


def test_loaded_once_per_day_and_failures_carry_a_reason():
    async def run():
        kite = DailyKite(fail_for={260105})          # BANKNIFTY token fails
        data = InsightData(kite)
        now = datetime(2026, 10, 22, 8, 0, tzinfo=IST)
        first = await data.last_sessions(now)
        second = await data.last_sessions(now)
        return kite, data, first, second
    kite, data, first, second = asyncio.run(run())
    assert first["NIFTY"]["last_session"]["change"] == 148.8 and first["NIFTY"]["last_session_reason"] is None
    assert first["BANKNIFTY"]["last_session"] is None
    assert first["BANKNIFTY"]["last_session_reason"].startswith("Kite daily candles unavailable")
    assert second == first
    assert len(kite.calls) == len(data.symbols)                       # one call per index for the day, not per read
    token, interval, start, end, oi = kite.calls[0]
    assert interval == "day" and oi is False and end == datetime(2026, 10, 21, 23, 59, 59)


def test_api_carries_last_session_for_every_kite_label(tmp_path):
    """Fixed-clock pre-open fixture: the live change is 0.00 and the row carries the previous move."""
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.providers import KITE

    for label in ("KITE_CLOSED", "KITE_LIVE", "KITE_STALE"):
        class Sources:
            async def indices(self):
                return {"source": label, "provider": KITE,
                        "indices": [{"symbol": "NIFTY", "last": 22811.35, "change": 0.0, "percent_change": 0.0},
                                    {"symbol": "OTHER", "last": 1.0, "change": 0.0, "percent_change": 0.0}]}

        data = InsightData(DailyKite())
        frozen = datetime(2026, 10, 22, 6, 44, tzinfo=IST)
        original = data.last_sessions
        data.last_sessions = lambda now=None, wait=chain_mod.LAST_SESSION_WAIT: original(frozen, wait)
        client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / f"{label}.db"), record=False,
                                       sources=Sources()))
        rows = client.get("/api/market/indices").json()["indices"]
        assert rows[0]["change"] == 0.0                           # Kite's pre-open quote: no move yet
        assert rows[0]["last_session"]["date"] == "2026-10-21"    # old code: no last_session (label was not "KITE")
        assert rows[0]["last_session"]["change"] == 148.8 and rows[0]["last_session"]["change_pct"] == 0.66
        assert rows[0]["last_session"]["source"] == "KITE_DAILY_CANDLES"
        assert rows[1]["last_session"] is None and rows[1]["last_session_reason"]


def test_previous_session_chain_oi_rows(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots.db")
    friday = datetime.fromisoformat("2026-10-16T15:30:00+05:30")
    side = {"lastPrice": 10, "bidprice": 9, "askPrice": 11, "openInterest": 200,
            "changeinOpenInterest": 25, "totalTradedVolume": 100, "impliedVolatility": 12}
    # T-1287: the recorder stores KITE_LIVE / KITE_CLOSED labels (the old filter wanted 'KITE' and found nothing)
    store.save_chain(friday, {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE_CLOSED",
                              "spot_price": 23148.8, "atm_strike": 23150,
                              "strikes": [{"strikePrice": 23150, "CE": side, "PE": {**side, "changeinOpenInterest": -12}}]})
    later = datetime.fromisoformat("2026-10-16T15:40:00+05:30")   # a stale chain after the close is no baseline
    store.save_chain(later, {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE_STALE", "spot_price": 1.0,
                             "atm_strike": 99999, "strikes": [{"strikePrice": 99999, "CE": side, "PE": side}]})
    chain = store.previous_chain_oi("NIFTY", "2026-10-19", "2026-10-27")
    assert chain["date"] == "2026-10-16" and chain["atm_strike"] == 23150
    assert chain["strike_comparison"] == [{"strike": 23150, "ce_oi": 200, "ce_oi_chg": 25,
                                           "pe_oi": 200, "pe_oi_chg": -12}]
    assert store.previous_chain_oi("BANKNIFTY", "2026-10-19") is None


def test_api_attaches_previous_chain_oi(tmp_path):
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.providers import KITE

    class Sources:
        async def oi_analytics(self, _symbol):
            return {"provider": KITE, "expiry": "2026-10-27", "timestamp": "2026-10-19T06:30:00+05:30"}

    store = SnapshotStore(tmp_path / "snapshots.db")
    side = {"lastPrice": 10, "bidprice": 9, "askPrice": 11, "openInterest": 200,
            "changeinOpenInterest": 25, "totalTradedVolume": 100, "impliedVolatility": 12}
    store.save_chain(datetime.fromisoformat("2026-10-16T15:30:00+05:30"),
                     {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE", "spot_price": 23148.8,
                      "atm_strike": 23150, "strikes": [{"strikePrice": 23150, "CE": side, "PE": side}]})
    client = TestClient(create_app(data=InsightData(DailyKite()), store=store, record=False, sources=Sources()))
    oi = client.get("/api/oi/analytics/NIFTY").json()
    assert oi["last_session"]["date"] == "2026-10-16"
    assert oi["last_session"]["strike_comparison"][0]["ce_oi_chg"] == 25


def test_t2343_a_retry_on_a_busy_kite_is_never_waited_for_by_an_index_read(monkeypatch):
    """Live 29 Oct 23:33 (/api/market/indices 2.2 s for 15 min): a failed symbol's retry queued behind the busy Kite
    history budget and every index read waited the full LAST_SESSION_WAIT for it. Old code: the second read waits
    (wait_for times out). Only the process's first load is waited for; later ones answer with the row's reason."""
    clock = {"t": 1000.0}
    monkeypatch.setattr(chain_mod, "time", SimpleNamespace(monotonic=lambda: clock["t"]))

    class SlowRetryKite(DailyKite):
        gate: asyncio.Event | None = None

        async def historical(self, token, interval, start, end, oi=True):
            if self.gate is not None:
                await self.gate.wait()
            return await super().historical(token, interval, start, end, oi)

    async def run():
        kite = SlowRetryKite(fail_for={260105})
        data = InsightData(kite)
        now = datetime(2026, 10, 22, 8, 0, tzinfo=IST)
        first = await data.last_sessions(now)                          # the first load: waited for, as before
        kite.gate, kite.fail_for = asyncio.Event(), set()               # Kite busy now; BANKNIFTY would answer
        clock["t"] += chain_mod.LAST_SESSION_RETRY + 1                 # the failed symbol's retry is due
        during = await asyncio.wait_for(data.last_sessions(now), 0.5)
        kite.gate.set()
        await data._last_session_task
        return first, during, await data.last_sessions(now)
    first, during, after = asyncio.run(run())
    assert first["NIFTY"]["last_session"]["change"] == 148.8 and first["BANKNIFTY"]["last_session"] is None
    assert during["NIFTY"] == first["NIFTY"]                            # held rows answer at once
    assert during["BANKNIFTY"]["last_session_reason"].startswith("Kite daily candles unavailable")
    assert after["BANKNIFTY"]["last_session"]["change"] == 148.8        # the retry landed for the next read
