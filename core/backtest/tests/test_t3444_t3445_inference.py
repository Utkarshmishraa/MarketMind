"""T-3444 / T-3445 (13 Nov 2026 full research run follow-up): a matched random-entry control as the main baseline, and inference on DAILY
returns. Fixed data, seeded RNG, no clock, no data root. Fails on the old code: there was no ``backtest.research.inference`` module, the
graded ``t`` of a line had no HAC lag (autocorrelated days counted as independent), no per-trade diagnostic or session count beside it, and
the only control was an entry every 3rd candle with no matching of side, hold, time of day, market cell or volatility."""
from __future__ import annotations

import random
from datetime import date, timedelta

from backtest import research_rules as rr
from backtest.quant.resample import mean_interval
from backtest.research import inference as inf


def _days(n: int, start: date = date(2021, 1, 1)) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


def _clustered_trades(sessions: int = 60, trades: int = 470, seed: int = 3) -> list[dict]:
    """``trades`` on ``sessions`` days: each day shares one common shock (a market day), so the day's trades move together."""
    rng = random.Random(seed)
    days = _days(sessions)
    shock = {d: rng.gauss(0.05, 0.6) for d in days}
    out = []
    for i in range(trades):
        d = days[i % sessions]
        out.append({"signal_day": d, "net_pct": shock[d] + rng.gauss(0.0, 0.1)})
    return out


# ------------------------------------------------------------------------------------------------- T-3445: daily inference

def test_470_trades_on_60_sessions_give_a_smaller_daily_t_than_per_trade():
    trades = _clustered_trades()
    got = inf.daily_inference(trades, boot=500)
    assert got["trades"] == 470 and got["sessions"] == 60
    assert got["t_trade"] is not None and got["t"] is not None
    assert abs(got["t"]) < abs(got["t_trade"]) / 2          # ~sqrt(470/60) = 2.8x overstated per trade
    assert abs(got["t_boot"]) < abs(got["t_trade"]) / 2
    assert got["boot_lo"] < got["daily_mean"] < got["boot_hi"]


def test_hac_lag_zero_is_the_old_day_clustered_t():
    trades = _clustered_trades()
    old = rr.clustered_se([t["net_pct"] for t in trades], [t["signal_day"] for t in trades])
    nw = inf.newey_west([v for _, v in inf.daily_series(trades)], lags=0)
    assert abs(nw["se"] - old) < 1e-6


def test_autocorrelated_days_lower_the_hac_t():
    rng = random.Random(11)
    x, prev = [], 0.0
    for _ in range(400):                 # AR(1), phi 0.8, a small positive drift: overlapping holds look like this
        prev = 0.8 * prev + rng.gauss(0.0, 1.0)
        x.append(prev + 0.15)
    naive = inf.newey_west(x, lags=0)["t"]
    hac = inf.newey_west(x, hold=10)
    assert hac["lags"] >= 9
    assert hac["t"] < naive / 1.5


def test_nw_lag_rule_and_hold():
    assert inf.nw_lags(100) == 4
    assert inf.nw_lags(100, hold=8) == 7
    assert inf.nw_lags(1) == 0 and inf.nw_lags(2) == 1      # never n or more lags


def test_bootstrap_is_seeded_and_repeatable():
    x = [v for _, v in inf.daily_series(_clustered_trades())]
    a = mean_interval(x, reps=300, seed=7)
    b = mean_interval(x, reps=300, seed=7)
    c = mean_interval(x, reps=300, seed=8)
    assert a == b and a != c


def test_sum_series_fills_flat_sessions_with_zero():
    trades = [{"signal_day": "2021-01-01", "net_pct": 1.0}, {"signal_day": "2021-01-01", "net_pct": 2.0}]
    assert inf.daily_series(trades, agg="sum", sessions=["2021-01-01", "2021-01-02"]) == [("2021-01-01", 3.0), ("2021-01-02", 0.0)]
    assert inf.daily_series(trades) == [("2021-01-01", 1.5)]


def test_the_library_line_grades_on_the_daily_hac_t_and_keeps_per_trade_as_a_diagnostic():
    trades = _clustered_trades()
    line = rr._line([t["net_pct"] for t in trades], [t["signal_day"] for t in trades])
    assert line["days"] == 60 and line["n"] == 470
    assert line["t_trade"] is not None and abs(line["t"]) < abs(line["t_trade"])
    assert line["lags"] == inf.nw_lags(60)
    assert line["t_cluster"] is not None


def test_the_aggregate_path_carries_the_same_daily_t():
    trades = [{**t, "line": "L", "reading": "primary", "outcome": "time", "gross_pct": t["net_pct"], "cost_pct": 0.0,
               "traded_cost_pct": 0.0} for t in _clustered_trades()]
    fold = rr.fold_trades(trades, None, {})
    agg = rr.score_fold(fold[rr._key("L", "primary")], None, {})["all"]
    ev = rr._line([t["net_pct"] for t in trades], [t["signal_day"] for t in trades])
    assert agg["t"] == ev["t"] and agg["lags"] == ev["lags"]
    assert abs(agg["t_trade"] - ev["t_trade"]) < 0.05


# ------------------------------------------------------------------------------------------------- T-3444: matched random-entry control

def _pool(seed: int = 1, per: int = 200) -> list[dict]:
    """No-signal entries: long trades in the "late" bucket drift up (+0.3), everything else is flat noise."""
    rng = random.Random(seed)
    out = []
    for side in ("long", "short"):
        for tod in ("open", "late"):
            for cell in ("trend", "range"):
                for vol in ("v0", "v1"):
                    drift = 0.3 if (side == "long" and tod == "late") else 0.0
                    for _ in range(per):
                        out.append({"side": side, "hold": 1, "symbol": "NIFTY", "tod_bucket": tod, "cell": cell, "vol_bucket": vol,
                                    "net_pct": drift + rng.gauss(0.0, 0.5)})
    return out


def _signal(drift_extra: float, n: int = 120, seed: int = 2) -> list[dict]:
    rng = random.Random(seed)
    days = _days(n)
    return [{"side": "long", "hold": 1, "symbol": "NIFTY", "tod_bucket": "late", "cell": "trend" if i % 2 else "range", "vol_bucket": "v0",
             "signal_day": days[i], "net_pct": 0.3 + drift_extra + rng.gauss(0.0, 0.5)} for i in range(n)]


def test_a_drift_only_strategy_has_no_edge_over_its_matched_control():
    got = inf.matched_control(_signal(0.0), _pool(), draws=1000, boot=500)
    assert got["state"] == "OK" and got["matched"] == 120 and got["draws"] == 1000
    assert abs(got["control_mean"] - 0.3) < 0.05                 # matched: the control earns the same drift
    assert got["edge_lo"] < 0 < got["edge_hi"]
    assert 2 < got["percentile"] < 98


def test_a_real_edge_beats_its_matched_control():
    got = inf.matched_control(_signal(0.4), _pool(), draws=1000, boot=500)
    assert got["edge_lo"] > 0 and got["percentile"] > 99 and got["p_control"] < 0.01
    assert abs(got["edge"] - 0.4) < 0.15


def test_an_unmatched_side_is_left_out_and_relaxed_fields_are_counted():
    sig = _signal(0.0, n=10)
    sig[0] = {**sig[0], "symbol": "BANKNIFTY"}            # underlying never relaxed
    sig[1] = {**sig[1], "vol_bucket": "v9"}               # relaxed: volatility dropped
    got = inf.matched_control(sig, _pool(), draws=1000, boot=200)
    assert got["unmatched"] == 1 and got["matched"] == 9
    assert got["relaxed"] == {"vol_bucket": 1}


def test_matched_control_is_seeded():
    a = inf.matched_control(_signal(0.1), _pool(), draws=1000, boot=200, seed=5)
    b = inf.matched_control(_signal(0.1), _pool(), draws=1000, boot=200, seed=5)
    assert a == b


def test_buckets():
    assert inf.tod_bucket(None) == "day" and inf.tod_bucket(9 * 60 + 20) == "open" and inf.tod_bucket(14 * 60 + 30) == "late"
    edges = inf.vol_edges(list(range(1, 101)))
    assert inf.vol_bucket(5, edges) == "v0" and inf.vol_bucket(99, edges) == "v2" and inf.vol_bucket(None, edges) == "v?"


def test_tiers_show_the_matched_control_as_the_main_baseline():
    trades = _clustered_trades()
    block = rr._line([t["net_pct"] for t in trades], [t["signal_day"] for t in trades])
    mc = {"state": "OK", "edge": 0.01}
    r = {"name": "R", "detector": "x:y", "development": {"lines": {"L": {"primary": {"all": block}}}}, "matched_control": {"L": mc}}
    rr.tiers([r], library_tries=1)
    got = r["tiers"]["L"]
    assert got["matched_control"] == mc and got["baseline"] == "matched random-entry control"
    assert got["sessions"] == 60 and got["trades"] == 470 and got["t_trade"] == block["t_trade"]
