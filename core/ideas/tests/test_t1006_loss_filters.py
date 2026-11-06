"""T-1006: the staged family's three loss-cutting filters (T-869 study), one definition for live and backtest.

Each filter drops exactly the cases it should (market direction, cost share of the T1 reward, late bearish activation),
an idea the filters cancel never activates, shadow mode drops nothing, and the live pass (``now`` walk) and the backtest
engine's call produce the same events on the same inputs. Synthetic bars, a fixed session (1 Oct 2026); expected values
come from the scenario, the cost yardstick from ``option_charges.costs_for`` (the study's formula)."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest

from ideas.ideas import loss_filters, messages, staged
from ideas.ideas.series import IST, Bar
from ideas.tests.test_t361_closed_bar_staged import (CONTRACTS, FLAT, PREV, SESSION, STAGED, minute,
                                                            option_series, path)
from backtest.core import engine
from option_charges import costs_for
from option_charges import load_costs

COSTS = load_costs()
SHIPPED = staged.staged_defaults()["loss_filters"]


def params(mode="enforce", only=None):
    """STAGED with the shipped loss-filter block; ``only`` = the one filter left enabled."""
    block = copy.deepcopy(SHIPPED)
    block["mode"] = mode
    for name in loss_filters.NAMES:
        block[name]["enabled"] = only is None or name == only
    return {**STAGED, "loss_filters": block}


def market(drift: float) -> list[Bar]:
    """NIFTY 50 1-minute bars of the session: open 25,000, then ``drift`` points per minute."""
    return [Bar(minute(m), 25000 + drift * m, 25000 + drift * m + 1, 25000 + drift * m - 1, 25000 + drift * (m + 1),
                0) for m in range(375)]


UP, DOWN, FLAT_MARKET = market(1.0), market(-1.0), market(0.0)


def ce_session() -> list[Bar]:
    """An immediate CE entry (5-minute breakout close with a volume surge) at the 09:55 bucket close (the T-361 F-013
    scenario)."""
    quiet = [(100.0, 100.05, 99.95, 100.0, 1000)] * 30
    above = [(101.2, 101.25, 101.15, 101.2, 1000)] * 5
    surge = [(101.2 + 0.1 * i, 101.3 + 0.12 * i, 101.15 + 0.1 * i, 101.3 + 0.12 * i, 10000) for i in range(5)]
    hold = [(101.8, 101.85, 101.75, 101.8, 1000)] * 60
    return path(quiet + above + surge + hold)


def pe_session(start: int) -> list[Bar]:
    """The mirrored immediate PE entry: quiet at 100 until minute ``start``, then below the 97 previous-day low with a
    volume surge; the entry is the bucket close at minute ``start`` + 10."""
    quiet = [(100.0, 100.05, 99.95, 100.0, 1000)] * start
    below = [(96.8, 96.85, 96.75, 96.8, 1000)] * 5
    surge = [(96.8 - 0.1 * i, 96.85 - 0.1 * i, 96.7 - 0.12 * i, 96.7 - 0.12 * i, 10000) for i in range(5)]
    hold = [(96.2, 96.25, 96.15, 96.2, 1000)] * (375 - start - 10)
    return path(quiet + below + surge + hold)


# the same premiums on a large lot with a 0.01 tick, priced on a cost table without the fallback slippage: brokerage is
# spread over the lot and the per-unit slippage floor is one 0.01 tick, so a T1 exit costs a few % of the reward
BIG_LOT = [replace(c, lot_size=50000, tick_size=0.01) for c in CONTRACTS]
CHEAP = copy.deepcopy(COSTS)
CHEAP["slippage"]["fallback_pct_of_premium_per_side"] = 0.0
CHEAP["slippage"]["friction_table"] = False


def run(bars, p, market_bars, contracts=CONTRACTS, now=None, costs=COSTS):
    return staged.simulate_staged("XYZ", PREV, bars, contracts, option_series(bars), p, now=now,
                                  volume_profile=FLAT, market_bars=market_bars, costs=costs)


def of_side(ideas, option_type):
    return [i for i in ideas if i.contract["option_type"] == option_type]


def types(idea):
    return [e.type for e in idea.events]


# ── the one definition ───────────────────────────────────────────────────────────────────────────────────────────

def test_shipped_block_is_the_study_recommendation():
    cfg = loss_filters.settings(STAGED)
    assert cfg["mode"] == "enforce" and cfg["apply_to"] == ["STOCK"]
    assert cfg["cost_share"]["max_pct"] == 7.5   # T-2757 (owner decision 6 Nov 2026, harm reduction): was 15.0
    assert cfg["late_cutoff"]["exposures"] == ["BEARISH"]
    # the late cut-off is a schedule anchor: 14:00 IST on a regular session, never a clock literal
    assert loss_filters._cutoff(cfg["late_cutoff"]["after"], SESSION) == datetime.combine(SESSION, time(14, 0), IST)
    assert loss_filters.settings({**STAGED, "loss_filters": {**SHIPPED, "mode": "off"}}) == {}


@pytest.mark.parametrize("option_type,side,expected", [("CE", "BUY", "BULLISH"), ("PE", "BUY", "BEARISH"),
                                                        ("CE", "SELL", "BEARISH"), ("PE", "SELL", "BULLISH"),
                                                        (None, "BUY", "BULLISH"), ("FUT", "SELL", "BEARISH")])
def test_exposure_is_segment_generic(option_type, side, expected):
    assert loss_filters.exposure(option_type, side) == expected


def verdict(name, *, at=None, direction="BULLISH", entry=100.0, t1=120.0, lot=500, bars=UP):
    cfg = loss_filters.settings(params(only=name))
    return loss_filters.verdicts(cfg, at=at or minute(40), direction=direction, entry=entry, t1=t1, lot_size=lot,
                                 market_bars=bars, costs=COSTS, symbol="XYZ26OCT100CE")[name]


def test_market_agrees_keeps_only_the_index_direction_of_the_trade():
    assert verdict("market_agrees", bars=UP)["passed"]
    assert not verdict("market_agrees", bars=UP, direction="BEARISH")["passed"]
    assert verdict("market_agrees", bars=DOWN, direction="BEARISH")["passed"]
    assert not verdict("market_agrees", bars=DOWN)["passed"]
    assert not verdict("market_agrees", bars=FLAT_MARKET)["passed"]                     # flat: no sign
    assert not verdict("market_agrees", bars=None)["passed"]                            # unknown: fails closed
    assert not verdict("market_agrees", bars=UP[:30], at=minute(40))["passed"]          # last bar 10 min old: stale
    assert verdict("market_agrees", bars=UP[:36], at=minute(40))["passed"]              # 4 min old: fresh enough
    # only bars closed by the activation count: the 09:55 bar (closes 09:56) is not seen at 09:55
    late_turn = UP[:40] + [Bar(minute(40), 25040, 25041, 24000, 24000, 0)]
    assert verdict("market_agrees", bars=late_turn, at=minute(40))["passed"]


def test_cost_share_uses_the_study_cost_formula_and_drops_only_above_15_pct():
    wide = verdict("cost_share", entry=100.0, t1=140.0, lot=500)
    wide_cost = costs_for(100.0, 140.0, 500, 1, COSTS, symbol="XYZ26OCT100CE", at_entry=minute(40), at_exit=minute(40))
    assert wide["cost_rupees"] == pytest.approx(wide_cost["total"], abs=0.01)
    assert wide["cost_read"]["basis"] == "FRICTION_TABLE" and wide["cost_read"]["n"] > 0
    assert wide["passed"] and wide["share_pct"] < 7.5
    thin = verdict("cost_share", entry=2.0, t1=2.4, lot=500)                 # Rs 200 reward, Rs 40+ brokerage alone
    assert thin["cost_rupees"] == pytest.approx(costs_for(2.0, 2.4, 500, 1, COSTS, symbol="XYZ26OCT100CE", at_entry=minute(40),
                                                          at_exit=minute(40))["total"], abs=0.01)
    assert not thin["passed"] and thin["share_pct"] > 15
    assert not verdict("cost_share", lot=None)["passed"]                     # lot unknown: fails closed
    assert not loss_filters.verdicts(loss_filters.settings(params(only="cost_share")), at=minute(40),
                                     direction="BULLISH", entry=100.0, t1=120.0, lot_size=500, market_bars=None,
                                     costs={})["cost_share"]["passed"]       # no cost table: fails closed


def test_late_cutoff_drops_only_bearish_activations_after_the_cutoff():
    two = datetime.combine(SESSION, time(14, 0), IST)
    assert verdict("late_cutoff", direction="BEARISH", at=two - timedelta(minutes=1))["passed"]
    assert verdict("late_cutoff", direction="BEARISH", at=two)["passed"]
    assert not verdict("late_cutoff", direction="BEARISH", at=two + timedelta(minutes=1))["passed"]
    cfg = loss_filters.settings(params(only="late_cutoff"))
    bullish = loss_filters.verdicts(cfg, at=two + timedelta(minutes=30), direction="BULLISH", entry=1, t1=2,
                                    lot_size=1, market_bars=None, costs=COSTS)
    assert bullish == {}                                                      # CE is not checked


# ── through simulate_staged (the path live and backtest share) ───────────────────────────────────────────────────

def test_market_filter_cancels_the_ce_entry_on_a_falling_index_and_keeps_it_on_a_rising_one():
    bars = ce_session()
    kept = of_side(run(bars, params(only="market_agrees"), UP), "CE")
    assert kept and "ACTIVATED" in types(kept[0])
    act = next(e for e in kept[0].events if e.type == "ACTIVATED")
    assert act.detail["loss_filters"]["failed"] == []
    cut = of_side(run(bars, params(only="market_agrees"), DOWN), "CE")[0]
    assert "ACTIVATED" not in types(cut) and cut.status == "CANCELLED"
    last = cut.events[-1]
    assert (last.type, last.detail["reason"], last.detail["loss_filters"]["failed"]) == \
        ("IDEA_CANCELLED", "LOSS_FILTER", ["market_agrees"])
    assert last.at == act.at and last.price == act.price                    # cancelled at the would-be activation


def test_cost_filter_cancels_a_cheap_contract_and_keeps_the_same_premium_at_a_size_that_covers_costs():
    bars = ce_session()
    cut = of_side(run(bars, params(only="cost_share"), UP), "CE")[0]
    assert cut.events[-1].detail["loss_filters"]["failed"] == ["cost_share"]
    assert cut.events[-1].detail["loss_filters"]["checks"]["cost_share"]["share_pct"] > 15   # Rs 102 of Rs 155
    kept = of_side(run(bars, params(only="cost_share"), UP, BIG_LOT, costs=CHEAP), "CE")[0]
    assert "ACTIVATED" in types(kept)
    act = next(e for e in kept.events if e.type == "ACTIVATED")
    assert act.detail["loss_filters"]["checks"]["cost_share"]["share_pct"] < 15


def test_late_cutoff_cancels_a_pe_entry_after_14_and_keeps_one_before():
    late = of_side(run(pe_session(285), params(only="late_cutoff"), DOWN), "PE")   # entry 14:10
    assert late and late[0].events[-1].type == "IDEA_CANCELLED"
    assert late[0].events[-1].detail["loss_filters"]["failed"] == ["late_cutoff"]
    early = of_side(run(pe_session(225), params(only="late_cutoff"), DOWN), "PE")  # entry 13:10
    assert early and "ACTIVATED" in types(early[0])


def test_shadow_mode_drops_nothing_and_stamps_every_failing_filter():
    bars = ce_session()
    off = of_side(run(bars, {**STAGED, "loss_filters": {**SHIPPED, "mode": "off"}}, DOWN), "CE")[0]
    shadow = of_side(run(bars, params(mode="shadow"), DOWN), "CE")[0]
    assert types(shadow) == types(off)
    act = next(e for e in shadow.events if e.type == "ACTIVATED")
    assert act.detail["loss_filters"]["failed"] == ["market_agrees", "cost_share"]
    assert engine._loss_filter_fields(act) == {"loss_filters_mode": "shadow",
                                               "loss_filters_failed": "market_agrees,cost_share"}


def test_index_ideas_are_not_filtered_by_the_stock_only_block():
    assert not loss_filters.applies(loss_filters.settings(STAGED), index=True)
    assert loss_filters.applies(loss_filters.settings(STAGED), index=False)


def test_cancel_message_renders_in_plain_words():
    cut = of_side(run(ce_session(), params(), DOWN), "CE")[0]
    text = "\n".join(messages._staged(cut, cut.events[-1]))
    assert "not taken" in text and "NIFTY 50" in text and "against" in text


# ── live == backtest on the same inputs ─────────────────────────────────────────────────────────────────────────

def _events(ideas):
    return [(i.idea_id, e.event_id, e.type, e.at, e.price, e.detail.get("loss_filters")) for i in ideas for e in i.events]


@pytest.mark.parametrize("market_bars", [UP, DOWN], ids=["index_up", "index_down"])
def test_live_walk_and_backtest_engine_agree(market_bars):
    bars, p = ce_session(), params()
    ctx = SimpleNamespace(staged=p, costs=CHEAP)
    backtest = engine._staged_ideas(ctx, "XYZ", PREV, bars, BIG_LOT, option_series(bars), FLAT, 1, market_bars)
    seen = {}
    for n in range(30, len(bars) + 1):   # the live pass: every minute, bars and index bars closed by its clock
        for idea in run(bars[:n], p, market_bars, BIG_LOT, now=minute(n), costs=CHEAP):
            for e in idea.events:
                seen.setdefault(e.event_id, (e.type, e.at, e.price))
    assert seen == {e.event_id: (e.type, e.at, e.price) for i in backtest for e in i.events}
    assert _events(backtest) == _events(run(bars, p, market_bars, BIG_LOT, costs=CHEAP))
    cut = [i for i in backtest if engine._loss_filtered(i)]
    assert bool(cut) == (market_bars is DOWN)
