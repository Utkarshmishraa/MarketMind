"""T-4222 (live 19 Nov 2026 after the release, post-release checks 1 and 2).

NIFTY Next 50 voted "put-call ratio 0.145 leans down" with an ATM IV of 99.4, marked OK, on a chain whose strikes near the
price had no trades: the Option chain page said its near-price positions are not read (market-data ``no_direction``),
the mood only tested the sums over every strike. The mood's positioning now applies the chain's own answer.

Midcap NIFTY counted "13 up, 1 down of 14" of its 25 members while Home counted 22 up, 3 down of 25: market-data answers
the names its stream and REST cache do not hold yet as pending, and the mood kept that partial answer for the whole read
point. A partial read is repeated (bounded) and says how many members it did not quote.
Fixture inputs and a fixed clock; no network."""
from __future__ import annotations

import asyncio

from ideas import clock as clk
from ideas import market_context as mc
from ideas.mood import parts as P
from ideas.mood import service as ms
from ideas.tests.test_mood_parts import CFG, chain, leg
from ideas.tests.test_mood_service import FakeInputs, MON_LIVE, at, nifty_chain, service

NO_TRADES = {"word": "NO_TRADES", "reason": "No trades near the price: 3 of 11 strikes within 5 strikes of the price have "
                                              "a call or put with no trades today or no open positions (95, 100, 105)"}

# every strike traded in total (the T-4032 guard passes), PCR 0.145: the old part voted it
JUNK = chain([(k, leg(10000, 5, 80, 99.4, 1), leg(1450, 5, 80, 99.4, 1)) for k in (90, 95, 100, 105, 110)])


def test_a_chain_that_may_not_be_read_for_a_direction_has_no_positioning_part():
    old = P.positioning(JUNK, 100, CFG, pcr_bias="BEARISH", buildup=None)
    assert old["status"] == P.OK and old["reading"] == -1 and "leans down" in old["reason"]   # the old behaviour, kept without the field
    part = P.positioning(JUNK, 100, CFG, pcr_bias="BEARISH", buildup=None, no_direction=NO_TRADES)
    assert part["status"] == P.UNAVAILABLE and part["reading"] is None
    assert part["reason"] == NO_TRADES["reason"] + ", so there is no option positioning to read"
    assert part["facts"]["no_direction"] == "NO_TRADES" and "atm_iv" not in part["facts"] and "pcr_oi" not in part["facts"]
    stale = {"word": "NOT_LIVE", "reason": "Not live: the quotes near the price are old"}
    assert P.positioning(JUNK, 100, CFG, pcr_bias="BEARISH", buildup=None, no_direction=stale)["status"] == P.UNAVAILABLE


class JunkInputs(FakeInputs):
    """NIFTY's served analytics carry market-data's no_direction, as the live one did for NIFTY Next 50."""

    async def option_context(self, root, fresh=False):
        analytics, served = nifty_chain(self.stamp)
        analytics["no_direction"], analytics["near_price"] = NO_TRADES, {"state": "NO_TRADES", "reason": NO_TRADES["reason"]}
        ctx = mc.build_context(root, analytics, served, {"previous_close": 25000.0}, None, None, mc.load_config(), clk.now())
        return ctx, served


def test_the_context_carries_the_chains_own_answer_into_the_mood(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    svc.inputs = JunkInputs(MON_LIVE)
    with clk.use(clk.ManualClock(at(10, 39))):
        mood = asyncio.run(svc.index_mood("NIFTY"))
    pos = next(p for p in mood["parts"] if p["key"] == "positioning")
    assert pos["status"] == "UNAVAILABLE" and pos["reading"] is None and "No trades near the price" in pos["reason"]
    vol = next(p for p in mood["parts"] if p["key"] == "volatility")
    assert vol["facts"].get("implied_vol_pct") is None   # the junk chain's implied volatility is not carried into the volatility part


class PendingInputs(FakeInputs):
    """market-data answers 14 of the 25 members first and the rest once its cache holds them (the live Midcap read)."""

    def __init__(self, stamp):
        super().__init__(stamp)
        self.lists["MIDCPNIFTY"] = [f"M{i}" for i in range(25)]

    async def quotes(self, names):
        rows = await super().quotes(names)
        return rows[:14] if len(self.quoted) == 1 else rows


def test_a_partial_breadth_read_is_repeated_and_says_what_it_did_not_quote(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    svc.inputs = PendingInputs(MON_LIVE)
    with clk.use(clk.ManualClock(at(10, 39))):
        first = asyncio.run(svc.index_mood("MIDCPNIFTY"))["parts"][1]
        svc._cache.clear()   # the next minute's build
        second = asyncio.run(svc.index_mood("MIDCPNIFTY"))["parts"][1]
        svc._cache.clear()
        third = asyncio.run(svc.index_mood("MIDCPNIFTY"))["parts"][1]
    assert "of 14 quoted (11 of the 25 listed had no quote yet)" in first["reason"]   # old: '14 up, 0 down of 14' as the count
    assert "up, 0 down of 25" in second["reason"] and "listed" not in second["reason"]   # the repeat found all 25
    assert len(svc.inputs.quoted) == 2 and third["reason"] == second["reason"]          # then kept: no read per build


def test_a_read_that_never_gets_the_rest_is_repeated_a_bounded_number_of_times(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "warm_symbols", lambda: ("NIFTY", "BANKNIFTY"))
    svc = service(tmp_path, MON_LIVE)
    inputs = PendingInputs(MON_LIVE)

    async def never_more(names):
        return (await FakeInputs.quotes(inputs, names))[:14]
    inputs.quotes, svc.inputs = never_more, inputs
    with clk.use(clk.ManualClock(at(10, 39))):
        for _ in range(8):
            svc._cache.clear()
            asyncio.run(svc.index_mood("MIDCPNIFTY"))
    assert len(inputs.quoted) == 1 + ms.MoodService.BREADTH_REREADS   # the first read and its bounded repeats, then kept for the point
