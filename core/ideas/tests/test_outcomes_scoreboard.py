"""Outcome labeller, costs, chronological splits, scoreboard aggregation and promotion verdicts (SIMULATED data)."""
from datetime import datetime, timedelta

import pytest

import option_charges

from shared.session import IST
from shared.contracts.bar import Bar
from backtest import outcomes as oc
from backtest.splits import chronological_split, embargoed_split, load_validation, walk_forward
from backtest.tools import promote as pr
from backtest.tools import scoreboard as sb

T0 = datetime(2026, 10, 5, 10, 0, tzinfo=IST)
COSTS = {"brokerage": {"per_executed_order_rupees": 20, "orders_per_round_trip": 2},
         "stt": {"sell_side_pct_of_premium": 0.15},
         "exchange": {"nse_txn_pct_of_premium": 0.03553, "ipft_rupees_per_crore": 0.0},
         "sebi": {"turnover_fee_rupees_per_crore": 10}, "stamp_duty": {"buy_side_pct": 0.003},
         "gst": {"pct": 18, "applies_to": ["brokerage", "exchange", "sebi", "ipft"]},
         "slippage": {"use_half_spread_when_quoted": True, "fallback_pct_of_premium_per_side": 0.5,
                      "min_rupees_per_unit_per_side": 0.05}, "rounding": {"decimals": 4}}
RULES = {"ambiguous_bar_rule": "stop_first"}


def bar(minute, o, h, l, c, step=1):
    return Bar(T0 + timedelta(minutes=minute * step), o, h, l, c, 100)


# ── splits ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_chronological_split_keeps_latest_quarter_as_holdout():
    days = [f"2026-10-{d:02d}" for d in range(1, 21)]
    dev, hold = chronological_split(list(reversed(days)), 0.25)
    assert dev == days[:15] and hold == days[15:]
    assert chronological_split(["2026-10-02", "2026-10-01"], 0.25) == (["2026-10-01"], ["2026-10-02"])
    assert chronological_split(["2026-10-01"], 0.25) == (["2026-10-01"], [])
    assert load_validation()["split"]["holdout_fraction"] == 0.25  # user decision T-052


def test_walk_forward_never_touches_holdout():
    days = [f"2026-10-{d:02d}" for d in range(1, 21)]
    split = embargoed_split(days, 0.25)
    dev, hold, gap = split["development"], split["holdout"], split["embargo"]
    folds = walk_forward(days, min_train=5, step=2, holdout_fraction=0.25)
    assert folds[0] == (dev[:5], dev[7:9])
    seen = {s for train, test in folds for s in train + test}
    assert not seen & set(hold + gap) and seen == set(dev)
    with pytest.raises(ValueError):
        walk_forward(days, 0, 1)


# ── costs ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_costs_breakdown_arithmetic():
    c = option_charges.costs_for(100.0, 120.0, 50, 1, COSTS, spread=0.4)
    assert c["brokerage"] == 40
    assert c["stt"] == pytest.approx(9.0)                     # 0.15 % of 6,000 sell premium
    assert c["exchange"] == pytest.approx(3.9083)             # 0.03553 % of 11,000 turnover
    assert c["sebi"] == pytest.approx(0.011)
    assert c["stamp_duty"] == pytest.approx(0.15)             # 0.003 % of 5,000 buy premium
    assert c["gst"] == pytest.approx(0.18 * (40 + 3.9083 + 0.011), abs=1e-3)
    assert c["slippage"] == pytest.approx(20.0)               # half of 0.4 per side x 2 sides x 50
    assert c["total"] == pytest.approx(c["statutory_and_broker"] + c["slippage"], abs=1e-3)
    fallback = option_charges.costs_for(100.0, 120.0, 50, 1, COSTS)
    assert fallback["slippage"] == pytest.approx((0.5 + 0.6) * 50) and fallback["slippage_basis"] == "fallback_pct"
    assert option_charges.costs_for(100.0, 120.0, 50, 2, COSTS, spread=0.4)["stt"] == pytest.approx(18.0)


def test_costs_config_records_as_of_date():
    cfg = option_charges.load_costs()
    assert cfg["as_of"] and cfg["stt"]["sell_side_pct_of_premium"] > 0 and cfg["config_version"]


# ── labeller ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_t1_before_stop_with_mfe_mae_time_and_net():
    bars = [bar(0, 100, 101, 97, 99), bar(1, 99, 104, 98, 103), bar(2, 103, 111, 102, 110)]
    r = oc.label_option_trade(100, 90, [110, 120], 50, bars, T0, COSTS, RULES)
    assert r["outcome"] == "T1_BEFORE_STOP" and not r["ambiguous"]
    assert r["time_to_t1_minutes"] == 2 and r["exit_price"] == 110
    assert r["mfe_points"] == 11 and r["mae_points"] == 3 and r["mae_r"] == 0.3
    assert r["gross_rupees"] == 500 and r["net_rupees"] == pytest.approx(500 - r["cost_rupees"], abs=0.01)
    assert r["r_multiple"] == 1.0


def test_ambiguous_bar_counts_as_stop_and_finer_bars_resolve_it():
    coarse = [bar(0, 100, 112, 88, 105, step=5)]          # one 5-minute bar touches T1 110 and stop 90
    r = oc.label_option_trade(100, 90, [110], 50, coarse, T0, COSTS, RULES)
    assert r["outcome"] == "STOP_FIRST" and r["ambiguous"] and r["exit_price"] == 90
    fine = [bar(0, 100, 105, 99, 104), bar(1, 104, 111, 103, 108), bar(2, 108, 109, 88, 90)]
    r = oc.label_option_trade(100, 90, [110], 50, coarse, T0, COSTS,
                              dict(RULES, fine_bars=fine, bar_interval_minutes=5))
    assert r["outcome"] == "T1_BEFORE_STOP" and not r["ambiguous"]
    r = oc.label_option_trade(100, 90, [110], 50, coarse, T0, COSTS, {"ambiguous_bar_rule": "target_first"})
    assert r["outcome"] == "T1_BEFORE_STOP" and r["ambiguous"]


def test_gap_through_stop_fills_at_open_and_neither_and_no_data():
    bars = [bar(0, 100, 101, 99, 100), bar(1, 85, 86, 80, 82)]
    r = oc.label_option_trade(100, 90, [110], 50, bars, T0, COSTS, RULES)
    assert r["outcome"] == "STOP_FIRST" and r["exit_price"] == 85 and not r["ambiguous"]
    flat = [bar(0, 100, 104, 96, 101), bar(1, 101, 103, 97, 102)]
    r = oc.label_option_trade(100, 90, [110], 50, flat, T0, COSTS, RULES)
    assert r["outcome"] == "NEITHER" and r["exit_price"] == 102 and r["exit_reason"] == "HORIZON_CLOSE"
    assert oc.label_option_trade(100, 90, [110], 50, [], T0, COSTS, RULES)["outcome"] == "NO_DATA"
    assert oc.label_option_trade(100, 100, [110], 50, flat, T0, COSTS, RULES)["outcome"] == "NO_DATA"


# ── scoreboard ────────────────────────────────────────────────────────────────────────────────────────────────

class FakeBars:
    def __init__(self, series):
        self.series = series

    def get(self, name):
        return self.series.get(name, []), self.series.get(name, []), "1minute"


def _idea(idea_id, symbol, option_type, ts, entry, stop, t1, minute, notify=True):
    at = (T0 + timedelta(minutes=minute)).isoformat()
    return {"idea_id": idea_id, "kind": "OPTION", "symbol": symbol, "family": "STAGED_BREAKOUT",
            "opened_session": "2026-10-05", "notify": notify, "silent_events": [], "stop": entry,  # trailed stop
            "targets": [t1], "contract": {"option_type": option_type, "tradingsymbol": ts, "lot_size": 50},
            "events": [{"event_id": f"{idea_id}w", "type": "WATCHLIST", "at": at, "price": 0},
                       {"event_id": f"{idea_id}a", "type": "ACTIVATED", "at": at, "price": entry,
                        "detail": {"stop": stop, "targets": [t1]}}]}


def test_scoreboard_aggregates_accuracy_net_worst_noise_coverage_and_timing():
    win = [bar(0, 100, 101, 99, 100), bar(1, 100, 111, 100, 110)]
    loss = [bar(0, 50, 50, 44, 45)]
    ideas = [_idea("a", "AAA", "CE", "AAA1", 100, 90, 110, 0), _idea("b", "BBB", "PE", "BBB1", 50, 45, 60, 0, notify=False)]
    reference = {"staged_alerts": [{"id": "r1", "session": "2026-10-05", "time": "10:03", "stage": "WATCHLIST",
                                    "symbol": "AAA", "contract": {"option_type": "CE", "expiry": "2026-10-27", "strike": 1}}]}
    cfg = {"validation": load_validation(), "ideas": {"staged": {"idea_expiry": "15:00"}}, "costs": COSTS,
           "versions": {"validation": "v", "ideas": "i", "costs": "c", "costs_as_of": "2026-10-05"}}
    report = sb.build(["2026-10-05"], ideas, reference, [], FakeBars({"AAA1": win, "BBB1": loss}), cfg, "replay")
    allm = report["overall"]["mia_all"]
    assert allm["entered"] == 2 and allm["outcomes"] == {"T1_BEFORE_STOP": 1, "STOP_FIRST": 1}
    assert allm["accuracy"] == 0.5 and allm["worst_trade"]["id"] == "b" and allm["noise"] == 1
    assert allm["net_rupees"] == pytest.approx(sum(t["net_rupees"] for t in report["trades"]), abs=0.02)
    assert allm["worst_day"]["session"] == "2026-10-05"
    assert report["overall"]["mia_notified"]["entered"] == 1
    cov = report["overall"]["coverage"]
    assert cov["covered_notified"] == 1 and cov["rows"][0]["timing_delta_minutes"] == -3   # core 10:00 vs 10:03
    assert "Scoreboard" in sb.render(report)


def test_equity_stats_drawdown():
    s = sb.equity_stats([100, -300, 50, -100, 400])
    assert s["net_rupees"] == 150 and s["max_drawdown_rupees"] == 350 and s["worst_trade_rupees"] == -300


# ── promotion ─────────────────────────────────────────────────────────────────────────────────────────────────

def _ledger(sessions, per_trade, n=3):
    return [{"session": s, "entry_at": f"{s}T10:{i:02d}", "net_rupees": per_trade(s, i)} for s in sessions for i in range(n)]


VALIDATION = {"split": {"holdout_fraction": 0.25, "walk_forward_min_train": 5, "walk_forward_step": 1},
              "minimum_sample": {"sessions": 20, "development_trades": 30, "holdout_trades": 10},
              "promotion": {"min_expectancy_gain_rupees": 0, "max_drawdown_tolerance_rupees": 0, "min_fold_win_share": 0.5}}
DAYS = [f"2026-11-{d:02d}" for d in range(1, 25)]


def test_promote_candidate_when_better_everywhere():
    base = _ledger(DAYS, lambda s, i: -100 if i == 0 else 50)
    cand = _ledger(DAYS, lambda s, i: -50 if i == 0 else 60)
    r = pr.evaluate(DAYS, base, cand, VALIDATION)
    assert r["verdict"] == "PROMOTE_CANDIDATE" and len(r["holdout_sessions"]) == 6
    assert not set(r["holdout_sessions"]) & {s for f in r["walk_forward"]["folds"] for s in f["test"]}


def test_reject_when_holdout_worse_and_insufficient_when_small():
    base = _ledger(DAYS, lambda s, i: 50)
    cand = _ledger(DAYS, lambda s, i: 60 if s < "2026-11-19" else -200)
    r = pr.evaluate(DAYS, base, cand, VALIDATION)
    assert r["verdict"] == "REJECT" and any(x.startswith("holdout") for x in r["reasons"])
    few = DAYS[:3]
    assert pr.evaluate(few, _ledger(few, lambda s, i: 1), _ledger(few, lambda s, i: 2), VALIDATION)["verdict"] \
        == "INSUFFICIENT_SAMPLE"


def test_ledger_from_scoreboard_filters_population_and_unlabelled():
    rows = {"trades": [{"system": "MIA", "session": "d", "entry_at": "d1", "outcome": "STOP_FIRST", "net_rupees": -1, "notified": True},
                       {"system": "MIA", "session": "d", "entry_at": "d2", "outcome": "T1_BEFORE_STOP", "net_rupees": 2, "notified": False},
                       {"system": "MIA", "session": "d", "entry_at": "d3", "outcome": "NOT_TRIGGERED", "net_rupees": None},
                       {"system": "REFERENCE", "session": "d", "entry_at": "d4", "outcome": "STOP_FIRST", "net_rupees": -3}]}
    assert [t["net_rupees"] for t in pr.ledger_from(rows)] == [-1.0]
    assert len(pr.ledger_from(rows, "all")) == 2
    assert pr.deep_merge({"a": {"b": 1, "c": 2}}, {"a": {"b": 5}}) == {"a": {"b": 5, "c": 2}}
