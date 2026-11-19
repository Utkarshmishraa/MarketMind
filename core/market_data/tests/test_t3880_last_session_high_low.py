"""T-3880 (live 17 Nov 2026, Home 'Every index': 'Yesterday's high and low not known' for 7 of 9 indexes).

Root cause: the index list's ``last_session`` block (chain_view.last_session_move) carried the last completed session's
close and move only, although the daily candle it is built from holds that session's high and low; the page had them
for NIFTY and BANKNIFTY alone, from the pre-market plan. Now every tracked index's block carries ``high`` and ``low``
from that same candle (no extra Kite call); a candle without a believable pair gives None for both, never a filled
value. SIMULATED Kite daily candles; fixed clock."""
from __future__ import annotations

from datetime import date, datetime

from fastapi.testclient import TestClient

from market_data import chain as chain_mod
from market_data.api import create_app
from market_data.chain import IST, InsightData
from market_data.domain.chain_view import last_session_move
from market_data.providers import KITE
from market_data.snapshots import SnapshotStore
from market_data.tests.test_t1086_last_session import DAILY, TODAY, DailyKite


def test_the_index_list_carries_the_last_sessions_high_and_low_for_every_tracked_index(tmp_path):
    data = InsightData(DailyKite())
    assert len(data.symbols) >= 9                                  # every index with an option chain (T-3662)

    class Sources:
        async def indices(self):
            return {"source": "KITE_LIVE", "provider": KITE,
                    "indices": [{"symbol": s, "last": 22811.35, "change": 0.0, "percent_change": 0.0}
                                for s in data.symbols]}

    frozen = datetime(2026, 10, 22, 9, 20, tzinfo=IST)
    original = data.last_sessions
    data.last_sessions = lambda now=None, wait=chain_mod.LAST_SESSION_WAIT: original(frozen, wait)
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False, sources=Sources()))
    rows = client.get("/api/market/indices").json()["indices"]
    assert {r["symbol"] for r in rows} == set(data.symbols)
    for row in rows:
        block = row["last_session"]
        assert (block["date"], block["high"], block["low"], block["close"]) == ("2026-10-21", 22850.0, 22650.0, 22811.35), \
            f"old: no high and low for {row['symbol']}"
    assert len(data.kite.calls) == len(data.symbols)               # still one daily-candle read per index a day


def test_the_high_and_low_are_the_last_completed_sessions_not_todays():
    forming = ["2026-10-22T00:00:00+0530", 22811, 23999, 22001, 22900.0, 0]
    move, _ = last_session_move(DAILY + [forming], TODAY)
    assert (move["date"], move["high"], move["low"]) == ("2026-10-21", 22850.0, 22650.0)


def test_a_candle_without_a_believable_range_serves_no_high_or_low():
    day = "2026-10-21T00:00:00+0530"
    for bad in ([day, 22700, None, 22650, 22811.35, 0],           # no high
                [day, 22700, 22850, 0, 22811.35, 0],              # a zero low
                [day, 22700, 22800, 22650, 22811.35, 0],          # the close above the high
                [day, 22700, 22850, 22820, 22811.35, 0]):         # the close below the low
        move, reason = last_session_move(DAILY[:2] + [bad], date(2026, 10, 22))
        assert reason is None and move["close"] == 22811.35       # the close and the move still stand
        assert move["high"] is None and move["low"] is None, bad
