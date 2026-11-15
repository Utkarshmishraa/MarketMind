"""T-2346: the backtest scores the exit the trader is shown (half at T1, the rest with its stop at the entry price and a
2 x T1-distance target, everything flat by the plan exit; docs/reviews/2026-10-30-strategy-research.md H3c / P1) in
its OWN cells (stats ``exit_policies.managed_exit``), next to the in-force t1_or_stop labelling, which is unchanged.
Before: every trade was labelled t1_or_stop over a 2-session horizon only (28-38 % resolved the next session)."""
from datetime import date, datetime, time, timedelta

import shared.session
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import plan_exit_spec
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.core import engine, load_config, stats
from backtest.outcomes import MANAGED_EXIT, label_managed_exit, label_option_trade
from option_charges import costs_for
from option_charges import load_costs
from backtest.splits import load_validation

DAY, NEXT = date(2026, 10, 1), date(2026, 10, 5)
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
POLICY = load_validation()["labelling"][MANAGED_EXIT]
RULES = {"ambiguous_bar_rule": "stop_first", "bar_interval_minutes": 5, "symbol": "X26OCT100CE"}
LOT = 100
ENTRY, STOP, T1 = 100.0, 80.0, 115.0                       # T2 = 130 (2 x the T1 distance)
ENTRY_AT = datetime(2026, 10, 1, 10, 0, tzinfo=IST)


def b(day, hh, mm, o, h, l, c):
    return Bar(datetime.combine(day, time(hh, mm), IST), o, h, l, c, 1)


def cut(day=DAY):
    return datetime.combine(day, shared.session.resolve_time(plan_exit_spec(), day), IST)


def managed(bars):
    return label_managed_exit(ENTRY, STOP, [T1], LOT, bars, ENTRY_AT, COSTS, RULES, cut(), POLICY)


def leg_net(price):
    import option_charges
    dated, _ = option_charges.schedule_for(COSTS, DAY)
    return (price - ENTRY) * LOT - costs_for(ENTRY, price, LOT, 1, dated, None, None, RULES["symbol"])["total"]


def test_the_policy_is_configured_and_fingerprinted():
    assert POLICY == {"enabled": True, "partial_at_t1": 0.5, "runner_t1_multiple": 2.0}
    assert "managed_exit" in str(load_validation()["labelling"])   # labelling is in stats.current_fingerprint


def test_half_at_t1_and_the_runner_reaches_t2():
    bars = [b(DAY, 10, 0, 100, 101, 99, 100), b(DAY, 10, 5, 101, 116, 100, 114), b(DAY, 10, 10, 114, 131, 113, 129)]
    got = managed(bars)
    first = label_option_trade(ENTRY, STOP, [T1], LOT, bars, ENTRY_AT, COSTS, RULES)
    assert got["outcome"] == "T1_BEFORE_STOP" and got["exit_reason"] == "T1_THEN_T2" and got["runner_exit_price"] == 130
    assert abs(got["net_rupees"] - (first["net_rupees"] + leg_net(130.0)) / 2) < 0.02
    assert got["net_rupees"] > first["net_rupees"]                 # the in-force label books only T1


def test_the_runner_stops_at_the_entry_price():
    bars = [b(DAY, 10, 5, 101, 116, 100, 114), b(DAY, 10, 10, 112, 113, 99, 100)]
    got = managed(bars)
    assert got["exit_reason"] == "T1_THEN_STOP_AT_ENTRY" and got["runner_exit_price"] == 100.0


def test_flat_by_the_plan_exit_never_carried():
    last = cut() - timedelta(minutes=5)
    bars = [b(DAY, 10, 5, 100, 104, 98, 103), Bar(last, 104, 106, 103, 105, 1),
            b(DAY, 15, 15, 105, 120, 104, 119),           # after the plan exit: not used
            b(NEXT, 9, 15, 70, 72, 60, 61)]               # a gap below the stop next morning: not used
    got = managed(bars)
    assert got["outcome"] == "NEITHER" and got["exit_reason"] == "PLAN_EXIT"
    assert abs(got["net_rupees"] - leg_net(105.0)) < 0.02
    carried = label_option_trade(ENTRY, STOP, [T1], LOT, bars, ENTRY_AT, COSTS, RULES)
    assert carried["outcome"] == "T1_BEFORE_STOP"                  # the in-force label holds into the evening bar


def test_no_managed_label_for_an_entry_at_the_plan_exit():
    late = cut() - timedelta(minutes=2)
    assert label_managed_exit(ENTRY, STOP, [T1], LOT, [Bar(late, 100, 101, 99, 100, 1)], late, COSTS, RULES, cut(),
                              POLICY) is None


def test_the_engine_row_carries_the_managed_label_at_the_schedule_plan_exit():
    contract = Contract("X26OCT100CE", 1, "X", date(2026, 10, 27), 100.0, "CE", LOT)
    labelling = {**load_validation()["labelling"], "plan_exit_spec": plan_exit_spec()}
    bars = [b(DAY, 10, 5, 101, 116, 100, 114), b(DAY, 10, 10, 114, 131, 113, 129)]
    row = engine._trade("MODELLED", "5minute", "X", "STAGED_BREAKOUT", "CE", DAY, ENTRY_AT, ENTRY, STOP, [T1, 120, 125],
                        contract, bars, 5, COSTS, labelling, 1, {})
    assert row[MANAGED_EXIT]["plan_exit_at"] == cut().isoformat()
    assert row["net_rupees"] != row[MANAGED_EXIT]["net_rupees"]
    assert engine._trade("MODELLED", "5minute", "X", "STAGED_BREAKOUT", "CE", DAY, ENTRY_AT, ENTRY, STOP, [T1],
                         contract, bars, 5, COSTS, {**labelling, MANAGED_EXIT: {"enabled": False}}, 1, {}
                         ).get(MANAGED_EXIT) is None


def _row(session, net, managed_net):
    return {"layer": "MODELLED", "interval": "5minute", "symbol": "AAA", "family": "STAGED_BREAKDOWN", "side": "PE",
            "session": session, "entry_at": f"{session}T10:00:00+05:30", "outcome": "STOP_FIRST", "net_rupees": net,
            "time_to_t1_minutes": None, "ambiguous": False, "regime": "RANGE", "contract": "AAA~MODEL",
            "horizon_complete": True,
            MANAGED_EXIT: {"outcome": "NEITHER", "net_rupees": managed_net, "gross_rupees": managed_net,
                           "cost_rupees": 0.0, "exit_reason": "PLAN_EXIT"}}


def test_stats_build_scores_the_managed_exit_in_its_own_cells():
    rows = [_row(f"2026-11-{d:02d}", -100.0, 20.0) for d in range(2, 12)]
    built = stats.build(rows, load_config(), holdout_fraction=0.25)
    inforce = built["universe"]["STAGED_BREAKDOWN|PE"]["MODELLED|5minute"]
    own = built["exit_policies"][MANAGED_EXIT]["universe"]["STAGED_BREAKDOWN|PE"]["MODELLED|5minute"]
    assert inforce["development"]["expectancy_rupees"] == -100.0     # unchanged
    assert own["development"]["expectancy_rupees"] == 20.0 and own["development"]["n"] == inforce["development"]["n"]
    regime = built["exit_policies"][MANAGED_EXIT]["regime"]["STAGED_BREAKDOWN|PE"]["RANGE"]["MODELLED|5minute"]
    assert regime["development"]["n"] == own["development"]["n"]
