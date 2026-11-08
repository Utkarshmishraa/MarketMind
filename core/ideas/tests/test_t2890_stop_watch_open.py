"""T-2890 (live 5 Nov 2026 09:15:00 IST: an opening stop alert judged the previous session's premium and spot): the ideas
service's stop watch (T-939, the live option quote of every ACTIVE idea) took a quote stamped at or after the open as
fresh even when its own last trade was the previous session's, and a quote stamped before the open (pre-open) as fresh
too while within the age limit. Now such a quote is STALE ("no trade in today's session yet"), never CROSSED, and the
first trade of today decides. Session open from shared.session (FO continuous open), IST via ideas.clock; fixed clock,
mocked quotes, SIMULATED ideas. Fails on the old code."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from ideas import clock as clk
from ideas.ideas import service as service_module
from ideas.ideas.pacing import PassTuning
from ideas.ideas.stop_watch import STOP_CLEAR, STOP_CROSSED, STOP_STALE, stop_quote_state, stop_watch_incidents

OPEN = datetime(2026, 10, 16, 9, 15, tzinfo=clk.IST)   # Friday, a trading day: the FO continuous open
YESTERDAY_CLOSE = datetime(2026, 10, 15, 15, 29, 58, tzinfo=clk.IST)


def quote(ltp, at, traded=None, symbol="AAA26OCT100CE"):
    leg = {"tradingsymbol": symbol, "lastPrice": ltp, "bidprice": ltp - 0.05, "askPrice": ltp + 0.05}
    if traded is not None:
        leg["lastTradeTime"] = traded.isoformat()
    return {"tradingsymbol": symbol, "source": "KITE_LIVE", "timestamp": at.isoformat(), "leg": leg}


def test_a_quote_whose_last_trade_is_yesterdays_is_stale_at_the_open():
    now = OPEN + timedelta(seconds=1)
    old = stop_quote_state(10.0, (quote(9.0, OPEN, YESTERDAY_CLOSE), None), now, 60, OPEN)
    assert old["state"] == STOP_STALE and "no trade in today's session yet" in old["reason"]   # old: CROSSED
    pre_open = stop_quote_state(10.0, (quote(9.0, OPEN - timedelta(seconds=20)), None), now, 60, OPEN)
    assert pre_open["state"] == STOP_STALE                                                    # old: CROSSED
    assert stop_quote_state(10.0, (quote(9.0, now, now), None), now, 60, OPEN)["state"] == STOP_CROSSED
    assert stop_quote_state(10.0, (quote(12.0, now, now), None), now, 60, OPEN)["state"] == STOP_CLEAR


def test_the_stop_watch_reads_todays_open_from_the_session_schedule():
    from ideas.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch_incidents()
    service._stop_watch_clean_since = None
    idea = {"idea_id": "I1", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 10.0,
            "contract": {"tradingsymbol": "AAA26OCT100CE"}}
    book = {"AAA26OCT100CE": (quote(9.0, OPEN, YESTERDAY_CLOSE), None)}

    async def quotes(contracts):
        return dict(book)
    service._option_quotes = quotes
    assert asyncio.run(service._stop_watch([idea], OPEN + timedelta(seconds=1))) == frozenset()   # old: {"AAA"}
    seen = service.state["timeliness"]["stop_watch"]["ideas"][0]
    assert seen["state"] == STOP_STALE
    first = OPEN + timedelta(seconds=2)
    book["AAA26OCT100CE"] = (quote(9.5, first, first), None)
    assert asyncio.run(service._stop_watch([idea], first + timedelta(seconds=1))) == frozenset({"AAA"})
