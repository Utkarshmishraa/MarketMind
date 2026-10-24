"""G6 #8 (time-awareness audit, owner 24 Oct 2026): while the market is quiet no option quote is fetched, and a quote
that was fresh at the close is the closing value, not "N s old".

Before: the early-exit pass prefetched every open leg's option quote every 30 s, 24x7 (~120 Insight batches an hour at
night; logged out, each failure raised a night ideas_quote_batch incident, 22 Oct 06:12-06:45), and the weekend exit
value of every leg read "the quote is N s old". Every quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from orchestrator import clock as clk
from orchestrator.ideas import liquidity
from orchestrator.ideas.series import IST
from quote_tape import DESK_TAPE_FILE, QuoteTape

CLOSE_QUOTE = datetime(2026, 10, 23, 15, 39, 50, tzinfo=IST)   # Fri, 10 s before the 15:40 F&O close
SATURDAY = datetime(2026, 10, 24, 11, 0, tzinfo=IST)
FRIDAY_NIGHT = datetime(2026, 10, 23, 23, 0, tzinfo=IST)
IN_SESSION = datetime(2026, 10, 23, 10, 5, tzinfo=IST)
SYMBOL = "SIMG626NOV500PE"


def _quote(at, ltp=12.0):
    return {"tradingsymbol": SYMBOL, "source": "KITE_WS_LIVE", "timestamp": at.isoformat(),
            "leg": {"bidprice": ltp - 0.2, "askPrice": ltp + 0.2, "lastPrice": ltp}}


@pytest.fixture(autouse=True)
def _no_tape(monkeypatch):
    monkeypatch.setattr(liquidity, "_TAPE", QuoteTape(None, DESK_TAPE_FILE))


def _network():
    calls = []

    def factory(*args, **kwargs):
        calls.append("insight")
        raise AssertionError("Insight option-quotes read while the market is quiet")

    def ws_factory(*args, **kwargs):
        calls.append("engine")
        raise AssertionError("engine WebSocket read while the market is quiet")
    return calls, factory, ws_factory


@pytest.mark.parametrize("wait", [True, False])
def test_a_quiet_market_read_fetches_nothing_and_serves_the_last_stored_quote(wait):
    liquidity._store(SYMBOL, clk.monotonic(), (_quote(CLOSE_QUOTE), None))
    calls, factory, ws_factory = _network()
    with clk.use(clk.ManualClock(FRIDAY_NIGHT)):
        got = asyncio.run(liquidity.prefetch_contract_quotes([SYMBOL, "SIMG626NOV600PE"], factory, ws_factory,
                                                             wait=wait))
    assert calls == []
    assert got[SYMBOL][0]["timestamp"] == CLOSE_QUOTE.isoformat() and got[SYMBOL][1] is None
    assert got["SIMG626NOV600PE"] == (None, liquidity.CLOSED_NO_QUOTE)


def test_a_quote_fresh_at_the_close_is_the_closing_value_all_weekend_but_never_a_fresh_read():
    answer = (_quote(CLOSE_QUOTE), None)
    stale, age, _at = liquidity.quote_freshness(answer[0], SATURDAY)
    assert stale is None and age > 60                       # old: "the quote is 69610s old (limit 60s)"
    fresh, why, _age = liquidity.read_state(answer, SATURDAY)
    assert fresh is False and "market closed" in why        # no gate, card verdict or approval uses it
    leg = {"tradingsymbol": SYMBOL, "quantity": 500, "side": "BUY", "ltp": 12.0}
    value = liquidity.exit_value(leg, answer, SATURDAY)
    assert value["basis"] == "BEST_BID" and value["price"] == 11.8 and value["label"] == "market closed: last close"
    assert liquidity.display_quote(answer, SATURDAY)["state"] == liquidity.MARKET_CLOSED


def test_a_quote_already_old_at_the_close_stays_stale():
    old = _quote(datetime(2026, 10, 23, 14, 0, tzinfo=IST))
    stale, _age, _at = liquidity.quote_freshness(old, SATURDAY)
    assert stale is not None and "old" in stale


def test_in_session_the_age_rule_is_unchanged():
    stale, _age, _at = liquidity.quote_freshness(_quote(datetime(2026, 10, 23, 10, 3, tzinfo=IST)), IN_SESSION)
    assert stale == "the quote is 120s old (limit 60s)"
