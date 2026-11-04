"""T-1990 (live 30 Oct 12:55: 17 'Idea stop watch degraded' warnings in 3 h; each pass 1-6 ACTIVE ideas had 'no live
quote came back', 0 stale). Root cause: the stop watch used the gate's WAITING read for every contract. An ACTIVE idea's
contract is leased on the engine stream (tier D, every pass), but a thin stock option rarely has a complete book fresh
within 10 s, so the read sent it to Insight's REST batch; while that batch was pending or backing off (Kite's quote
budget) the idea read UNAVAILABLE although the stream held its last traded price. Now (liquidity.watch_quotes) every
contract the stream holds is answered from the stream (its last packet with its own exchange time); only the others go
through the waiting read. The verdict rule is unchanged (60 s on the exchange time: an old packet is STALE, named; only
a fresh price can be CROSSED). Every quote here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio

import pytest

from ideas import clock as clk
from ideas.ideas import liquidity
from ideas.ideas import service as service_module
from ideas.ideas.stop_watch import STOP_CLEAR, STOP_CROSSED, STOP_STALE, STOP_UNAVAILABLE, stop_quote_state
from ideas.tests.test_t1148_quiet_stream import QUIET, _Engine, rest  # noqa: F401 - the fixture is used

OTHER = {"tradingsymbol": "BEL26NOV400CE", "instrument_token": 4444, "lot_size": 1425, "strike": 400.0,
         "option_type": "CE"}   # not on the stream


@pytest.fixture(autouse=True)
def _in_session(monkeypatch):
    """The stream path is the in-session read: pin "prices can move" (liquidity.quiet_since None), so the suite does not
    depend on the wall clock it runs at (after the F&O close every read is the quiet-market stored answer)."""
    monkeypatch.setattr(liquidity, "quiet_since", lambda now: None)


def test_the_stop_watch_uses_the_watch_read(monkeypatch):
    seen = []

    async def watch(contracts, *a, **k):
        seen.append(contracts)
        return {}
    monkeypatch.setattr(liquidity, "watch_quotes", watch)
    service = service_module.IdeasService.__new__(service_module.IdeasService)
    asyncio.run(service._option_quotes([QUIET]))
    assert seen == [[QUIET]]   # old code: the gate's waiting read for every contract


def test_a_stream_held_thin_contract_is_priced_from_the_stream_not_unavailable(rest):
    liquidity.CACHE.clear()
    # the last packet is 40 s old: no complete fresh book for the gate (10 s), but a real price for the stop watch
    answers = asyncio.run(liquidity.watch_quotes([QUIET, OTHER], ws_factory=_Engine(age=40.0)))
    assert rest == [[OTHER["tradingsymbol"]]]                      # REST only for the contract the stream lacks
    verdict = stop_quote_state(40.0, answers[QUIET["tradingsymbol"]], clk.now(), 60.0)
    assert verdict["state"] == STOP_CLEAR and verdict["ltp"] == 42.5
    assert stop_quote_state(45.0, answers[QUIET["tradingsymbol"]], clk.now(), 60.0)["state"] == STOP_CROSSED
    assert answers[OTHER["tradingsymbol"]][0]["source"] == "KITE_LIVE"
    assert liquidity._cached(QUIET["tradingsymbol"])[0] is None     # a stream display answer never enters the gate cache


def test_an_old_last_packet_is_stale_with_its_age_never_clear(rest):
    liquidity.CACHE.clear()
    answers = asyncio.run(liquidity.watch_quotes([QUIET], ws_factory=_Engine(age=95.0)))
    verdict = stop_quote_state(40.0, answers[QUIET["tradingsymbol"]], clk.now(), 60.0)
    assert verdict["state"] == STOP_STALE and "old" in verdict["reason"] and verdict["state"] != STOP_UNAVAILABLE
    assert rest == []
