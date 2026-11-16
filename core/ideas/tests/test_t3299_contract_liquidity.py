"""T-3299 MM-MVP-016/017/018 (owner 11 Nov 2026): the contract choice with its rejected alternatives, the liquidity facts
of every evaluated contract (spread in rupees and %, half spread, volume, depth) with a scenario's extra limits, and
execution-aware prices (entry at the ask, exit at the bid, slippage, the round trip's cost; never the last price or the
middle). Fixed contracts, quotes and clock; every price is SIMULATED. Fails on the code before T-3299 (no
choose_contract_detailed, no spread_rs / volume facts, no execution module).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas.clock import IST
from ideas.ideas.option_lane import check, execution
from ideas.ideas.options import choose_contract, choose_contract_detailed
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params

DAY = date(2026, 11, 6)
NOW = datetime(2026, 11, 6, 10, 0, 5, tzinfo=IST)
CLOSE = datetime(2026, 11, 6, 15, 30, tzinfo=IST)
NEAR, NEXT, GONE, LAST_DAY = date(2026, 11, 24), date(2026, 12, 29), date(2026, 10, 28), date(2026, 11, 9)


def _chain(expiry: date, side: str) -> list[Contract]:
    return [Contract(f"NIFTY{expiry:%y%b}{k}{side}".upper(), k + (1 if side == "CE" else 2), "NIFTY", expiry, float(k),
                     side, 75, 0.05, "NFO") for k in range(23800, 24301, 50)]


CHAIN = [c for e in (NEAR, NEXT, GONE, LAST_DAY) for s in ("CE", "PE") for c in _chain(e, s)]


# ------------------------------------------------------------------------------------------------ 016 the contract
@pytest.mark.parametrize("spot", [23999.0, 24000.0, 24010.0, 24049.9, 24050.0, 24290.0, 23810.0])
@pytest.mark.parametrize("side", ["CE", "PE"])
def test_the_baseline_rule_is_the_old_chooser_and_records_its_alternatives(spot, side):
    params = load_params()
    chosen, rec = choose_contract_detailed(CHAIN, spot, side, DAY, params)
    assert chosen == choose_contract(CHAIN, spot, side, DAY, params)
    if chosen is not None:   # first out of the money, nearest eligible expiry
        assert chosen.expiry == NEAR and (chosen.strike > spot if side == "CE" else chosen.strike < spot)
        assert rec["chosen"]["tradingsymbol"] == chosen.tradingsymbol
        assert rec["rule"] == {"expiry": "nearest", "strike": "first_otm"}
        assert any(r.get("tradingsymbol") for r in rec["rejected"])
        assert {"expiry": GONE.isoformat(), "why": "expired"} in rec["rejected"]          # an expired contract: never
        assert any(r.get("expiry") == LAST_DAY.isoformat() and "sessions" in r["why"] for r in rec["rejected"])


def test_the_scenario_rules_atm_otm_itm_next_and_delta():
    p = load_params()
    pick = lambda rule, **kw: choose_contract_detailed(CHAIN, 24010.0, "CE", DAY, p, rule, **kw)
    assert pick({"expiry": "nearest", "strike": "atm"})[0].strike == 24000
    assert pick({"expiry": "nearest", "strike": "otm", "steps": 2})[0].strike == 24100
    assert pick({"expiry": "nearest", "strike": "itm", "steps": 1})[0].strike == 24000
    assert pick({"expiry": "next", "strike": "first_otm"})[0].expiry == NEXT
    none, rec = pick({"expiry": "nearest", "strike": "delta", "target_delta": 0.4})
    assert none is None and "research option" in rec["why"]                     # no implied volatility: no guess
    chosen, rec = pick({"expiry": "nearest", "strike": "delta", "target_delta": 0.4}, implied_vol=0.13, at=NOW)
    assert chosen is not None and chosen.strike > 24010 and rec["chosen"]["strike"] == chosen.strike
    expired_only = [c for c in CHAIN if c.expiry == GONE]
    none, rec = choose_contract_detailed(expired_only, 24010.0, "CE", DAY, p)
    assert none is None and rec["why"] == "no listed expiry with enough sessions left"


# ------------------------------------------------------------------------------------------------ 017 the liquidity
def _cfg(**extra) -> dict:
    return {**check.settings(load_params()), **extra}


def _quote(bid=99.5, ask=100.0, oi=60000, age_s=1.0, **leg) -> tuple:   # 800 lots of 75
    return ({"source": "KITE_WS_LIVE", "timestamp": (NOW - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi, "bidQty": 100000, "askQty": 100000, **leg}}, None)


PAYLOAD = {"tradingsymbol": "NIFTY26NOV24050CE", "lot_size": 75}


def test_every_evaluated_contract_stores_its_spread_in_rupees_and_percent_and_the_half_spread():
    v = check.judge(_quote(totalTradedVolume=9000), PAYLOAD, NOW, CLOSE, _cfg())
    assert v.passed and v.words == "Alert sent"
    f = v.facts
    # mid = (ask + bid) / 2; spread_rs = ask - bid; half_spread_pct = (ask - bid) / 2 / mid x 100
    assert (f["mid"], f["spread_rs"], f["half_spread_rs"]) == (99.75, 0.5, 0.25)
    assert f["spread_pct"] == round(0.5 / 99.75 * 100, 2) and f["half_spread_pct"] == round(0.25 / 99.75 * 100, 2)
    assert (f["oi_lots"], f["volume"], f["bid_qty"], f["ask_qty"], f["lot_size"]) == (800.0, 9000.0, 100000, 100000, 75.0)
    assert f["quote_age_s"] == 1.0 and f["quote_at"] == (NOW - timedelta(seconds=1)).isoformat()


def test_oi_alone_is_not_enough_for_a_scenario_spread_volume_and_depth_judged_where_supplied():
    extra = _cfg(max_spread_rs=2, min_volume=1000, min_depth_qty=50)
    thin = check.judge(_quote(totalTradedVolume=9000), PAYLOAD, NOW, CLOSE, {**extra, "min_volume": 20000})
    assert not thin.passed and thin.failed == check.VOLUME and thin.final        # plenty of OI, too little trading
    assert thin.words == "Not alerted: volume 9000 (min 20000)"   # the scenario's own limit (units), past the lane's
    wide = check.judge(_quote(bid=96.0, ask=99.0, totalTradedVolume=9000), PAYLOAD, NOW, CLOSE,
                       _cfg(max_spread_rs=2, max_half_spread_pct=5))
    assert wide.failed == check.SPREAD and "₹3" in wide.words
    shallow = check.judge(_quote(totalTradedVolume=9000, bidQty=10, askQty=900), PAYLOAD, NOW, CLOSE, extra)
    assert shallow.failed == check.DEPTH
    deep = check.judge(_quote(totalTradedVolume=9000), PAYLOAD, NOW, CLOSE, extra)
    assert deep.passed and deep.facts["extra_limits"] == {"spread_rs": 2, "volume": 1000, "depth": 50}
    # T-3514: a quote with no best-level quantity never reaches the scenario's depth limit: the lane's own depth check
    # makes it a failed price read (retried), never "not supplied" and a pass
    unsupplied = check.judge(_quote(totalTradedVolume=9000, bidQty=None, askQty=None), PAYLOAD, NOW, CLOSE, extra)
    assert unsupplied.failed == check.PRICE and not unsupplied.final
    # the baseline (no extra limits): the four tests and, T-3558, the lane's own volume floor in lots (the approval's
    # min_option_volume 100 lots = 7500 of lot 75), so a contract that never traded today is no longer alerted
    assert check.judge(_quote(totalTradedVolume=7500), PAYLOAD, NOW, CLOSE, _cfg()).passed
    idle = check.judge(_quote(totalTradedVolume=0), PAYLOAD, NOW, CLOSE, _cfg())
    assert idle.failed == check.VOLUME and idle.words == "Not alerted: volume 0 lots (min 100)"


def test_a_stale_quote_or_missing_data_never_alerts():
    stale = check.judge(_quote(age_s=60), PAYLOAD, NOW, CLOSE, _cfg())
    assert stale.failed == check.PRICE and not stale.final and "60 s old" in stale.words
    assert check.judge((None, "no quote came back"), PAYLOAD, NOW, CLOSE, _cfg()).failed == check.PRICE
    crossed = check.judge(_quote(bid=101.0, ask=100.0), PAYLOAD, NOW, CLOSE, _cfg())
    assert crossed.failed == check.PRICE and "no bid and ask" in crossed.words
    # review A P0-2: a quote that came back without open interest is our own failed read (tried again), never an OI refusal
    no_oi = check.judge(_quote(oi=None), PAYLOAD, NOW, CLOSE, _cfg())
    assert no_oi.failed == check.PRICE and not no_oi.final


# ------------------------------------------------------------------------------------------------ 018 execution
def test_entry_at_the_ask_exit_at_the_bid_with_slippage_and_the_cost_shown():
    # committee review 17 Nov 2026 (L27): unmeasured slippage is not zero: the default is one tick, once each way
    default = execution.settings(load_params())
    assert default == {"slippage_ticks": 1}
    facts = check.judge(_quote(), PAYLOAD, NOW, CLOSE, _cfg()).facts
    one = execution.costs(facts, 75, 0.05, default)
    assert (one["entry_fill_estimate"], one["exit_fill_estimate_now"], one["est_cost_per_lot"]) == (100.05, 99.45, 45.0)
    assert execution.entry_price(100.0, 0.05, default) == 100.05
    zero = execution.costs(facts, 75, 0.05, {"slippage_ticks": 0})
    assert (zero["entry_basis"], zero["exit_basis"]) == ("ask", "bid")
    assert (zero["entry_fill_estimate"], zero["exit_fill_estimate_now"], zero["est_cost_per_lot"]) == (100.0, 99.5, 37.5)
    assert zero["quote_at"] == facts["quote_at"] and zero["entry_fill_estimate"] != facts["mid"]
    two = execution.costs(facts, 75, 0.05, {"slippage_ticks": 2})
    assert (two["entry_fill_estimate"], two["exit_fill_estimate_now"], two["est_cost_per_lot"]) == (100.1, 99.4, 52.5)
    assert two["est_cost_words"] == "round trip ~₹52/lot" or two["est_cost_words"].startswith("round trip ~₹5")
    assert execution.entry_price(100.0, 0.05, {"slippage_ticks": 0}) == 100.0
    assert execution.entry_price(100.0, 0.05, {"slippage_ticks": 2}) == 100.1
    bars = execution.costs({"judged_on": "bars", "ask": 50.0, "mid": 50.0}, 75, 0.05, {"slippage_ticks": 0})
    assert bars["entry_fill_estimate"] is None and "not a fill" in bars["entry_basis"]
    for bad in ({}, {"slippage_ticks": -1}, {"slippage_ticks": 1.5}, {"slippage_ticks": True}):
        with pytest.raises(execution.ExecutionConfigError):
            execution.settings({"option_lane": {"execution": bad}})
