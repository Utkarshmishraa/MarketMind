"""T-3433 (owner 13 Nov 2026; method audit local-data/reviews/2026-11-13-backtest-method-audit.md section C; docs/DECISIONS.md): the research
library grades the way sound practice does. Fixed data, no clock, no data root. Fails on the old code: there was no deflated Sharpe over a
family's effective trials, no out-of-sample or cost check for PROVEN (Holm over 11.9 M tries instead), BH counted unscored lines at p = 1,
a control's edge replaced the raw net as the grade, the forward record was charged a futures round trip, and no line carried its gross
edge against its cost."""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

import pytest

from backtest import research_rules as rr
from backtest.research import grading as g


def _days(n: int, start: date = date(2020, 1, 1)) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


# ------------------------------------------------------------------------------------------------- C1(a) effective trials and the DSR

def test_correlated_tries_cluster_into_one_trial_and_independent_ones_stay_apart():
    rng = random.Random(5)
    days = _days(300)
    base = [rng.gauss(0, 1) for _ in days]
    series = {f"near{i}": {d: b + rng.gauss(0, 0.2) for d, b in zip(days, base)} for i in range(4)}   # four near-copies
    series.update({f"own{i}": {d: rng.gauss(0, 1) for d in days} for i in range(3)})                  # three unrelated
    series["never"] = {}                                                                              # tried, never traded
    got = g.effective_trials(series)
    assert got["tries"] == 8 and got["effective"] == 5
    assert sorted(["near0", "near1", "near2", "near3"]) in got["clusters"]
    assert "average linkage" in got["method"]


def test_the_deflated_sharpe_is_the_one_copy_and_falls_with_more_trials():
    # Bailey and Lopez de Prado 2014's worked example through the library's reader: SR 2.5/sqrt(250), T 1250, skew -3, kurtosis 10,
    # N 100, V 0.5/250 -> 0.9004
    block = {"sr": 2.5 / math.sqrt(250), "days": 1250, "skew": -3.0, "kurt": 10.0}
    assert g.deflated(block, 100, 0.5 / 250)["dsr"] == pytest.approx(0.9004, abs=1e-4)
    old = {"t": 3.0, "days": 900}                                                    # scored before T-3433: normal moments, said
    one, many = g.deflated(old, 1, 0.01), g.deflated(old, 1000, 0.01)
    assert one["dsr"] > 0.99 and many["dsr"] < one["dsr"] and one["moments"].startswith("normal assumed")


def _line(t: float, mean: float = 0.3, days: int = 400, **extra) -> dict:
    half = {"n": days // 2, "mean": mean}
    return {"all": {"n": days, "days": days, "mean": mean, "t": t, **extra}, "halves": {"first": half, "second": half}}


def _rule(name: str, t: float, forward: dict | None = None, clusters: list | None = None, **extra) -> dict:
    lines = {"up": {rr.PRIMARY: _line(t, **extra), "near": _line(t * 0.9), "far": _line(t * 0.8)}}
    out = {"name": name, "costs": "futures", "development": {"lines": lines}, "forward": forward or {}}
    if clusters is not None:
        out["development"]["family"] = {"tries": 3, "effective": len(clusters), "clusters": clusters, "method": g.method_words()}
    return out


def _forward(days: int, t: float, mean: float = 0.2) -> dict:
    return {"from": "2026-11-08", "to": (date(2026, 11, 8) + timedelta(days=days)).isoformat(),
            "lines": {"up": {"all": {"n": 250, "days": 250, "mean": mean, "t": t}}}}


def test_proven_needs_the_deflated_sharpe_one_untouched_confirmation_and_net_over_one_and_a_half_traded_costs():
    one_cluster = [["up\tprimary", "up\tnear", "up\tfar"]]
    good = dict(gross_mean=0.36, cost_mean=0.06, traded_cost_mean=0.05)
    proven = _rule("R", 5.0, _forward(400, 2.5), one_cluster, **good)                             # t 5: Holm over 11.9 M says no
    rr.tiers([proven], 11_900_000, registered=[("R", "up")])
    t = proven["tiers"]["up"]
    assert t["tier"] == rr.PROVEN and t["dsr_trials"] == 1 and t["holm_p"] > rr.HOLM_ALPHA    # 11.9 M is a label, not the bar
    short = _rule("R", 6.0, _forward(200, 2.5), one_cluster, **good)                             # under 12 months forward
    rr.tiers([short], 1, registered=[("R", "up")])
    assert short["tiers"]["up"]["tier"] == rr.SMALL_EDGE and "not out-of-sample t>=2 over 365+ days" in short["tiers"]["up"]["reasons"]
    weak_fwd = _rule("R", 6.0, _forward(400, 1.5), one_cluster, **good)
    rr.tiers([weak_fwd], 1, registered=[("R", "up")])
    assert weak_fwd["tiers"]["up"]["tier"] == rr.SMALL_EDGE
    thin = _rule("R", 6.0, _forward(400, 2.5), one_cluster, gross_mean=0.36, cost_mean=0.06, traded_cost_mean=0.25)   # 0.3 < 1.5 x 0.25
    rr.tiers([thin], 1, registered=[("R", "up")])
    assert thin["tiers"]["up"]["tier"] == rr.SMALL_EDGE and "not net>=1.5x traded cost" in thin["tiers"]["up"]["reasons"]
    unmeasured = _rule("R", 6.0, _forward(400, 2.5), one_cluster)                                   # no cost measured yet: fails closed
    rr.tiers([unmeasured], 1, registered=[("R", "up")])
    assert unmeasured["tiers"]["up"]["tier"] == rr.SMALL_EDGE


def test_an_unclustered_family_counts_every_try_and_a_mined_rule_the_whole_library():
    plain = _rule("R", 3.0)
    assert rr.family_trials(plain, 11_900_000)["trials"] == 3
    clustered = _rule("R", 3.0, clusters=[["up\tprimary", "up\tnear"], ["up\tfar"]])
    assert rr.family_trials(clustered, 11_900_000)["trials"] == 2
    mined = {**_rule("R", 3.0, clusters=[["up\tprimary", "up\tnear", "up\tfar"]]), "detector": rr.LIVE_DETECTOR + "x"}
    got = rr.family_trials(mined, 11_900_000)
    assert got["trials"] == 11_900_000 and "count in full" in got["basis"]


# ------------------------------------------------------------------------------------------------- C2 hierarchical BH

def test_simes_and_hierarchical_bh_select_families_then_lines():
    assert g.simes([0.01, 0.04, 0.5]) == pytest.approx(0.03)
    fams = {"A": {("A", "1"): 0.001, ("A", "2"): 0.03, ("A", "3"): 0.6}, "B": {("B", "1"): 0.4, ("B", "2"): 0.7}}
    got = g.hierarchical_bh(fams, 0.10)
    a1, a2, b1 = got[("A", "1")], got[("A", "2")], got[("B", "1")]
    assert a1["selected"] and not b1["selected"] and a1["selected_n"] == 1 and a1["families"] == 2
    assert a1["level"] == pytest.approx(0.05)                     # within a selected family: q x R / M
    # A: Simes 0.003, family q 0.006; within A, BH q 0.003 / 0.045 / 0.6, each x M / R = 2 -> 0.006 / 0.09 / 1.0; B never selected
    assert a1["q"] == pytest.approx(0.006) and a2["q"] == pytest.approx(0.09) and got[("A", "3")]["q"] == 1.0
    assert b1["family_q"] == pytest.approx(0.7) and b1["q"] == 1.0
    assert g.hierarchical_bh({}, 0.1) == {}


# ------------------------------------------------------------------------------------------------- C3 raw net; C5 gross against cost

def test_every_line_carries_gross_cost_and_the_traded_round_trip():
    trades = [{"net_pct": 0.02, "gross_pct": 0.08, "cost_pct": 0.06, "traded_cost_pct": 0.03, "signal_day": d, "outcome": "TIME"}
              for d in _days(40)]
    a = rr.score(trades, None, {})["all"]
    assert (a["gross_mean"], a["cost_mean"], a["traded_cost_mean"]) == (0.08, 0.06, 0.03)
    words = rr.cost_words(a, "futures")
    assert words.startswith("gross +0.080 % a trade, cost 0.060 % (futures)") and "option alerted costs about 0.030 %" in words
    assert "eaten by costs" in rr.cost_words({"gross_mean": 0.05, "cost_mean": 0.06}, "futures")
    assert "next development run" in rr.cost_words({}, "futures")


def test_the_aggregate_path_keeps_the_same_gross_and_cost():
    trades = [{"line": "L", "reading": rr.PRIMARY, "net_pct": 0.1 * i, "gross_pct": 0.1 * i + 0.05, "cost_pct": 0.05, "traded_cost_pct": 0.02,
               "signal_day": d, "outcome": "TIME"} for i, d in enumerate(_days(30))]
    folded = rr.score_fold(rr.fold_trades(trades, None, {})[rr._key("L", rr.PRIMARY)], None, {})["all"]
    direct = rr.score(trades, None, {})["all"]
    for k in ("gross_mean", "cost_mean", "traded_cost_mean", "sr", "skew", "kurt"):
        assert folded[k] == pytest.approx(direct[k], abs=1e-4), k


# ------------------------------------------------------------------------------------------------- C4 charged as the instrument alerted

def test_an_index_rule_is_charged_an_option_round_trip_and_a_stock_research_row_a_futures_one():
    from option_charges import load_costs
    costs = load_costs()
    row = {"name": "ORB", "costs": "futures", "timeframe": "5minute", "detector": "backtest.tools.groww_orb_replication:research_rule"}
    ev = {"line": "L", "reading": rr.PRIMARY, "side": 1, "signal_day": "2026-06-01", "entry_day": "2026-06-01", "gross_pct": 0.1,
          "level": 25000.0, "entry_price": 25000.0, "exit_price": 25025.0, "outcome": "TIME"}
    nifty = rr.priced(row, [{**ev, "symbol": "NIFTY 50"}], costs, charge="traded")[0]
    dev = rr.priced(row, [{**ev, "symbol": "NIFTY 50"}], costs)[0]
    pct, parts = g.option_cost_pct("NIFTY 50", 25000.0, date(2026, 6, 1), 1.0, costs, move_pct=0.1)
    assert nifty["cost_pct"] == pytest.approx(pct) and nifty["traded_cost_pct"] == pytest.approx(pct)
    assert dev["cost_pct"] != pytest.approx(pct) and dev["traded_cost_pct"] == pytest.approx(pct)   # development keeps futures
    assert 1.5 < parts["charges_pts"] < 3.5 and parts["theta_pts"] > 0                               # ~Rs 70 a lot of 65 at delta 0.5
    assert pct == pytest.approx((parts["charges_pts"] + parts["spread_pts"] + parts["theta_pts"] - parts["gamma_credit_pts"]) / 25000 * 100,
                                rel=1e-3)
    # the convexity credit: a move of one day's implied sd (vol x sqrt(1/365)) earns about the session's theta (delta-gamma-theta)
    one_sd = 100 * g.OPTION_MODEL["NIFTY"]["vol"] * math.sqrt(1 / 365)
    _, at_sd = g.option_cost_pct("NIFTY 50", 25000.0, date(2026, 6, 1), 1.0, costs, move_pct=one_sd)
    assert at_sd["gamma_credit_pts"] == pytest.approx(at_sd["theta_pts"], rel=0.15)
    # 12 Dec 2026: a large move never breaks the option's bounds (the old 0.5 x gamma x move^2 credit paid a PROFIT on a big loss)
    premium = 0.4 * g.OPTION_MODEL["NIFTY"]["vol"] * 25000 * math.sqrt(g.OPTION_MODEL["NIFTY"]["days_to_expiry"] / 365) / g.DELTA / 25000 * 100
    for move in (-30.0, -10.0, -3.0, 3.0, 10.0, 30.0):
        cost, _ = g.option_cost_pct("NIFTY 50", 25000.0, date(2026, 6, 1), 1.0, costs, move_pct=move)
        net = move - cost
        assert net >= -premium - 0.1 and net <= 2 * max(move, 0.0), (move, net)   # in delta-0.5 units; charges and spread on top
    stock = rr.priced(row, [{**ev, "symbol": "RELIANCE", "level": 1400.0, "entry_price": 1400.0, "exit_price": 1401.4}], costs, charge="traded")[0]
    assert stock["cost_pct"] == stock["traded_cost_pct"] == pytest.approx(rr.cost_pct(row, ev, costs, {}))
    assert "option round trip" in rr.traded_basis(row) and "UNCALIBRATED" in rr.traded_basis(row)


# ------------------------------------------------------------------------------------------------- C2 shards: the whole library within a week

def test_seven_nights_run_every_shard_first_once():
    first = {g.shard_tonight(date(2026, 11, 13) + timedelta(days=i)) for i in range(g.SHARDS)}
    assert first == set(range(g.SHARDS))
    assert g.shard_of("ORB_GROWW_NIFTY") == g.shard_of("ORB_GROWW_NIFTY") in range(g.SHARDS)


def test_a_grade_never_blocks_an_alert():
    """D-013: the library's output says so, and nothing in the grader reaches the alert path."""
    import inspect
    src = inspect.getsource(rr)
    assert "it never blocks an alert" in rr.TIER_BASIS
    assert "place_order" not in src and "alert_budget" not in src
