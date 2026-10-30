"""T-1501 + T-1148: the Desk (/monitor) build takes card prices from the engine stream and never waits for REST quotes.

Root cause (23 Oct observability backup, 755 monitor_build_slow lines in session, median 1.46 s): the card annotation's
quote read (annotate.quote_prefetch) waited for Insight's REST option-quote batch up to the router's GET_QUOTE_WAIT_S cap
(0.8 s) and sat at exactly that cap in 522 builds, because the Kite quote class queued (0.62/s against a 0.8/s target,
/option-quotes 1.5 s on average). Contracts the stream answered were already in the cache; the build still waited for
the rest. Now a GET build reads the stream and the cache only (liquidity.build_read, entered by monitor.build_monitor)
and starts one background REST batch; the cards keep their labels (fresh / LAST_LIVE / NO_QUOTE) and the approval path
and the worker pass still wait.

Every quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time as _time
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import clock as clk
from orchestrator.ideas import liquidity, ws_quotes
from orchestrator.ideas.router import card_annotation
from orchestrator.ideas.router import monitor_view
from orchestrator.tests.test_t566_inbox_diet import seed
from orchestrator.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/orchestrator/monitor"
PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
REST_SECONDS = 2.0                              # Insight's batch while the quote class queues (23 Oct: 1.5-3.6 s)
ON_STREAM = {"tradingsymbol": "NIFTY26OCT25000CE", "instrument_token": 1111, "lot_size": 75, "strike": 25000.0,
             "option_type": "CE"}
OFF_STREAM = {"tradingsymbol": "COLPAL26NOV1680PE", "instrument_token": 2222, "lot_size": 275, "strike": 1680.0,
              "option_type": "PE"}


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _quote(contract: dict, source: str, stamp: str, bid: float) -> dict:
    s = contract["tradingsymbol"]
    return {"tradingsymbol": s, "source": source, "timestamp": stamp, "lot_size": contract["lot_size"],
            "strike": contract["strike"], "option_type": contract["option_type"],
            "leg": {"tradingsymbol": s, "bidprice": bid, "askPrice": bid + 0.5, "lastPrice": bid + 0.2,
                    "totalTradedVolume": 90000, "openInterest": 400000}}


@pytest.fixture
def feeds(monkeypatch):
    """The engine stream answers ON_STREAM only; Insight's REST batch answers anything after REST_SECONDS."""
    rest_calls, taped = [], []

    async def load_batch(symbols, client_factory):
        rest_calls.append(list(symbols))
        await asyncio.sleep(REST_SECONDS)
        now = clk.monotonic()
        answers = {s: (_quote(OFF_STREAM if s == OFF_STREAM["tradingsymbol"] else {**OFF_STREAM, "tradingsymbol": s},
                              "KITE_LIVE", _ago(1), 9.0), None) for s in symbols}
        for s, answer in answers.items():
            liquidity._store(s, now, answer)
        return answers

    async def stream(contracts, client_factory=None, timeout=1.5):
        return {s: _quote(c, "KITE_WS_LIVE", _ago(1), 20.0) for s, c in contracts.items()
                if c.get("instrument_token") == ON_STREAM["instrument_token"]}
    monkeypatch.setattr(liquidity, "_load_batch", load_batch)
    monkeypatch.setattr(ws_quotes, "fetch", stream)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    monkeypatch.setattr(liquidity._TAPE, "record", lambda quote: taped.append(quote["tradingsymbol"]))
    return rest_calls, taped


async def _desk_card_read(contracts: list[dict]):
    """The router's GET card read (annotate_gate, use_cache=True) inside one Desk build: the shared batch is awaited for
    at most GET_QUOTE_WAIT_S, then every card reads its quote with fetch_contract_quote. On code without build_read it
    runs the same read outside it, so these tests fail there on the waiting time."""
    with getattr(liquidity, "build_read", contextlib.nullcontext)():
        t = _time.monotonic()
        try:
            await asyncio.wait_for(asyncio.shield(liquidity.prefetch_contract_quotes(contracts)),
                                   timeout=card_annotation.GET_QUOTE_WAIT_S)
        except asyncio.TimeoutError:
            pass
        took = _time.monotonic() - t
        cards = {c["tradingsymbol"]: await liquidity.fetch_contract_quote(c["tradingsymbol"]) for c in contracts}
    return took, cards


def test_a_desk_build_never_waits_on_rest_and_prefers_the_stream_price(feeds):
    """Old code: the read sat at the 0.8 s cap waiting for OFF_STREAM's REST batch (522 of 755 slow builds, 23 Oct)."""
    rest_calls, taped = feeds

    async def run():
        out = await _desk_card_read([ON_STREAM, OFF_STREAM])
        await asyncio.sleep(0)   # the background batch has started
        return out
    took, cards = asyncio.run(run())
    assert took < 0.3, took
    quote, reason = cards[ON_STREAM["tradingsymbol"]]
    assert quote["source"] == "KITE_WS_LIVE" and quote["leg"]["bidprice"] == 20.0 and reason is None
    assert liquidity.read_state((quote, reason), clk.now())[0] is True          # a fresh stream read
    off, why = cards[OFF_STREAM["tradingsymbol"]]
    assert off is None and why                                                  # nothing known yet: NO_QUOTE with a reason
    assert rest_calls == [[OFF_STREAM["tradingsymbol"]]]                         # REST only for the off-stream contract
    assert taped == [ON_STREAM["tradingsymbol"]]                                # the tape keeps what the cards used


def test_an_off_stream_contract_is_served_stale_then_refreshed_in_the_background(feeds):
    """Old code: the build waited the 0.8 s cap and the card still got the same LAST_LIVE quote."""
    rest_calls, taped = feeds
    symbol = OFF_STREAM["tradingsymbol"]
    liquidity._store(symbol, clk.monotonic() - 30.0, (_quote(OFF_STREAM, "KITE_LIVE", _ago(35), 8.0), None))

    async def run():
        first = await _desk_card_read([OFF_STREAM])
        flights = liquidity._FLIGHTS.tasks()   # T-1967: the batches in flight
        assert len(flights) == 1 and not flights[0].done()                      # the refresh runs in the background
        await flights[0]
        second = await _desk_card_read([OFF_STREAM])
        return first, second
    (took, first), (took2, second) = asyncio.run(run())
    assert took < 0.3 and took2 < 0.3, (took, took2)
    stale, _ = first[symbol]
    assert stale["leg"]["bidprice"] == 8.0 and stale["cache_read"]["read"] == "LAST_LIVE"
    assert stale["cache_read"]["cache_age_s"] >= 30.0
    assert liquidity.read_state(first[symbol], clk.now())[0] is False           # labelled not fresh (STALE)
    fresh, _ = second[symbol]
    assert fresh["leg"]["bidprice"] == 9.0 and "cache_read" not in fresh          # the refreshed live quote
    assert liquidity.read_state(second[symbol], clk.now())[0] is True
    assert len(rest_calls) == 1 and taped == [symbol]                            # one batch, taped when it landed


def test_the_approval_read_outside_a_desk_build_still_waits_for_rest(feeds):
    """The fail-closed approval path (use_cache=False) and the worker pass are unchanged."""
    rest_calls, _taped = feeds
    t = _time.monotonic()
    answers = asyncio.run(liquidity.prefetch_contract_quotes([OFF_STREAM]))
    assert _time.monotonic() - t >= REST_SECONDS * 0.9
    assert answers[OFF_STREAM["tradingsymbol"]][0]["leg"]["bidprice"] == 9.0 and len(rest_calls) == 1


def test_the_monitor_get_card_quote_stage_never_waits_on_rest(realistic, feeds, monkeypatch, caplog):  # noqa: F811
    """End to end through GET /monitor (monitor.build_monitor -> router annotate_gate): the quote stage was 0.8 s."""
    c, store = realistic
    rest_calls, _taped = feeds
    seed(store, lapsed=0, pending=5)
    monkeypatch.setattr(monitor_view, "MONITOR_SLOW_SECONDS", 0.0)
    with caplog.at_level(logging.WARNING, logger=monitor_view.__name__):
        response = c.get(MONITOR, params={"view": "desk"})
    assert response.status_code == 200, response.text
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("monitor_build_slow"))
    stage = float(re.search(r"annotate\.quote_prefetch=([0-9.]+)", line).group(1))
    assert stage < 0.3, line
    assert len(rest_calls) == 1                                                  # one background batch for the cards


# ── owner 24 Oct: the quote pick and the freshness rule exist once ─────────────────────────────────────────────────
def test_one_freshness_rule_for_the_watch_the_exit_value_and_the_display_quote():
    """read_state, exit_value and display_quote each had their own copy of the live / timestamp / age checks."""
    now = clk.now()
    leg = {"tradingsymbol": OFF_STREAM["tradingsymbol"], "quantity": 275, "ltp": 8.2}
    cases = {"fresh": _quote(OFF_STREAM, "KITE_LIVE", _ago(5), 8.0),
             "old": _quote(OFF_STREAM, "KITE_LIVE", _ago(75), 8.0),
             "not_live": _quote(OFF_STREAM, "SIMULATED", _ago(5), 8.0),
             "no_stamp": _quote(OFF_STREAM, "KITE_LIVE", "", 8.0)}
    for name, quote in cases.items():
        why, age, _at = liquidity.quote_freshness(quote, now)
        fresh, read_why, read_age = liquidity.read_state((quote, None), now)
        exit_value = liquidity.exit_value(leg, (quote, None), now)
        shown = liquidity.display_quote((quote, None), now)
        assert fresh is (why is None) and read_why == why and read_age == age, name
        assert (exit_value["basis"] == "BEST_BID") is (why is None), name
        assert why is None or exit_value["reason"] == f"best bid unavailable: {why}", name
        assert shown["state"] == ("LIVE" if why is None else "STALE") and shown["reason"] == why, name
    assert "75s old (limit 60s)" in liquidity.quote_freshness(cases["old"], now)[0]


def test_the_quote_pick_has_one_stream_read_one_cache_read_and_one_freshness_rule():
    """Old code: two stream reads (waiting / no-wait), two cache reads and three copies of the freshness checks."""
    import inspect
    source = inspect.getsource(liquidity)
    assert source.count("await ws_quotes.fetch(") == 0 and source.count("await (ws_quotes.fetch(") == 1  # _stream_answers
    assert source.count("CACHE.get(_quote_key(") == 1                                                  # _cached
    assert source.count('f"not a live feed (source') == 1                                              # quote_freshness
    assert source.count('"IDEAS_QUOTE_MAX_AGE_SECONDS", 60.0) if max_age_s is None') == 1
