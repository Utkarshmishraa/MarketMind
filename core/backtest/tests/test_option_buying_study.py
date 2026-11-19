"""Option buying study (owner 19 Nov 2026): out-of-sample R-squared, R multiples of stored trades, the pre-entry features without look-ahead,
the multiple-testing columns. Behaviour on made-up data with fixed seeds; no clock, no files of the live stack."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

from backtest.research import buyer_stats, oos_r2
from backtest.research import pre_entry_features as pf

IST = timezone(timedelta(hours=5, minutes=30))


def _sessions(n):
    start = date(2024, 1, 1)
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _table(n_sessions=240, per=6, seed=1, effect=0.0):
    """x is a feature, y = effect * x + noise (R-like, skewed by a clip at -1 below)."""
    rng = np.random.default_rng(seed)
    sess = [s for s in _sessions(n_sessions) for _ in range(per)]
    n = len(sess)
    x = rng.normal(size=n)
    noise = rng.normal(scale=1.0, size=n)
    y = effect * x + noise
    return {"net_r": y.tolist(), "session": sess, "signal": x.tolist(), "noise": rng.normal(size=n).tolist(),
            "bucket": rng.choice(["a", "b", "c"], size=n).tolist()}


def test_noise_feature_has_no_out_of_sample_r_squared():
    res = oos_r2.study(_table(effect=0.0), {"noise": "num", "bucket": "cat"}, reps=200)
    assert res["state"] == "OK"
    for read in res["reads"]:
        assert read["net_r"]["r2_oos"] <= 0.003   # a fitted slope on noise can only lose to the training mean
        assert not (read["net_r"]["ci_low"] > 0)


def test_planted_signal_has_positive_r_squared_with_an_interval_above_zero():
    res = oos_r2.study(_table(effect=0.5), {"signal": "num"}, reps=200)
    read = res["reads"][0]
    assert read["net_r"]["r2_oos"] > 0.1
    assert read["net_r"]["ci_low"] > 0
    assert read["net_r"]["p"] < 0.001
    assert read["win"]["r2_oos"] > 0   # the Brier skill of the win rate also rises


def test_no_verdict_below_the_minimum_sample():
    res = oos_r2.study(_table(n_sessions=40, per=5), {"signal": "num"})
    assert res["state"] == "INSUFFICIENT_SAMPLE"
    assert res["reads"] == [] and "no verdict" in res["reason"]


def test_walk_forward_trains_only_on_sessions_before_the_embargo():
    rank = np.repeat(np.arange(100), 3)
    folds = oos_r2.walk_forward(rank, n_folds=6, initial_train=0.4, embargo=10)
    assert len(folds) == 6
    for train, test in folds:
        assert rank[train].max() < rank[test].min() - 10 + 1
        assert rank[test].min() >= 40
    assert sorted(np.concatenate([t for _, t in folds]).tolist()) == list(range(120, 300))


def test_in_sample_r_looks_good_where_the_out_of_sample_r_squared_does_not():
    # a feature that predicts only inside one early block: in-sample |t| >= 2, out-of-sample R2 <= 0
    rng = np.random.default_rng(5)
    sess = [s for s in _sessions(300) for _ in range(5)]
    n = len(sess)
    x = rng.normal(size=n)
    y = rng.normal(size=n)
    early = np.arange(n) < n * 0.25
    y = np.where(early, y + 1.5 * x, y)
    table = {"net_r": y.tolist(), "session": sess, "x": x.tolist()}
    cells = {"cell": oos_r2.study(table, {"x": "num"}, reps=200, joint=False)}
    oos_r2.correct(cells)
    read = cells["cell"]["reads"][0]
    assert abs(read["in_sample"]["t_cluster"]) >= 2
    assert read["net_r"]["r2_oos"] <= 0
    assert read["flipped"] is True


def test_benjamini_hochberg_and_yekutieli_q_values():
    p = {"a": 0.001, "b": 0.01, "c": 0.04, "d": 0.5}
    bh = oos_r2.benjamini_hochberg(p)
    assert bh["a"] == pytest.approx(0.004) and bh["d"] == pytest.approx(0.5)
    assert bh["c"] == pytest.approx(0.0533, abs=1e-3)
    cells = {"c1": {"reads": [{"state": "OK", "feature": "f", "net_r": {"r2_oos": 0.1, "p": 0.001}, "win": {"r2_oos": 0.1, "p": 0.9},
                               "in_sample": None}]}}
    oos_r2.correct(cells)
    assert cells["c1"]["reads"][0]["net_r"]["q_by"] >= cells["c1"]["reads"][0]["net_r"]["q_bh"]


def test_cat_feature_without_any_value_is_not_available():
    t = _table()
    t["event"] = ["NA"] * len(t["net_r"])
    res = oos_r2.study(t, {"event": "cat"}, reps=50)
    assert res["reads"][0]["state"] == "NOT_AVAILABLE"


# ── R multiples and summary figures ───────────────────────────────────────────────────────────────────────────

def _row(session, net, risk=1000.0, gross=None, cost=0.0, layer="MODELLED", interval="5minute", slip=0.0):
    return {"family": "F", "layer": layer, "side": "CE", "interval": interval, "session": session, "symbol": "X",
            "entry_at": session + "T10:00:00+05:30", "risk_rupees": risk, "net_rupees": net,
            "gross_rupees": (net + cost if gross is None else gross), "cost_rupees": cost, "slippage_rupees": slip}


def test_r_multiple_drops_a_row_without_positive_risk_and_keeps_one_bar_basis():
    rows = [_row("2025-01-01", 500.0), _row("2025-01-01", 500.0, interval="minute"), _row("2025-01-02", -100.0, risk=0.0),
            _row("2025-01-02", 500.0, layer="REAL_OPTION", interval="minute")]
    kept = buyer_stats.one_basis(rows)
    assert len(kept) == 3   # the MODELLED 1-minute duplicate goes, the REAL_OPTION minute row stays
    got, dropped = buyer_stats.r_rows(kept)
    assert dropped == 1 and [round(r["net_r"], 3) for r in got] == [0.5, 0.5]


def test_summary_breakeven_cost_split_and_tail_share():
    rows = []
    for i, s in enumerate(_sessions(400)):
        win = i % 4 == 0
        rows.append(buyer_stats.with_r(_row(s, 2700.0 if win else -1000.0, gross=3000.0 if win else -700.0, cost=300.0, slip=100.0)))
    out = buyer_stats.summarise(rows, trials=10)
    assert out["state"] == "OK" and out["n"] == 400
    assert out["win_pct"] == 25.0
    assert out["mean_net_r"] == pytest.approx((0.25 * 2.7) - 0.75)   # -0.075
    assert out["profit_factor"] == pytest.approx(0.25 * 2.7 / 0.75)
    assert out["mean_cost_r"] == pytest.approx(0.3)
    be = buyer_stats.breakeven(rows)
    assert be["net"]["breakeven_win_pct"] == pytest.approx(100 * 1.0 / (2.7 + 1.0), abs=0.01)
    assert be["gross"]["breakeven_win_pct"] < be["net"]["breakeven_win_pct"]   # costs raise the win rate needed
    split = buyer_stats.cost_split(rows)
    assert split["gross_r"] == pytest.approx(0.25 * 3.0 - 0.75 * 0.7) and split["slippage_r"] == pytest.approx(0.1)
    assert split["charges_r"] == pytest.approx(0.2)
    tail = buyer_stats.tail_share([r["net_r"] for r in rows], 0.05)
    assert tail["top_k"] == 20 and tail["share_of_winning_r"] == pytest.approx(20 * 2.7 / (100 * 2.7))


def test_small_cell_carries_its_figures_but_no_verdict():
    rows = [buyer_stats.with_r(_row(s, 100.0)) for s in _sessions(50)]
    out = buyer_stats.summarise(rows)
    assert out["state"] == "INSUFFICIENT_SAMPLE" and "no verdict" in out["reason"]


def test_max_drawdown_is_peak_to_trough_of_the_running_sum():
    assert buyer_stats.max_drawdown([1, -2, -1, 3, -4, 1]) == pytest.approx(4.0)
    assert buyer_stats.max_drawdown([-1, -1]) == pytest.approx(2.0)


# ── pre-entry features never read the entry bar or later ──────────────────────────────────────────────────────

class _Bar:
    def __init__(self, ts, o, h, l, c, v=1000.0):
        self.ts, self.open, self.high, self.low, self.close, self.volume = ts, o, h, l, c, v


def _day_bars(day, closes, start_minute=555):
    base = datetime(day.year, day.month, day.day, 0, 0, tzinfo=IST) + timedelta(minutes=start_minute)
    return [_Bar(base + timedelta(minutes=5 * i), c, c + 1, c - 1, c) for i, c in enumerate(closes)]


def test_features_do_not_move_when_a_later_bar_changes():
    d1, d2 = date(2025, 3, 3), date(2025, 3, 4)
    closes1 = [100 + 0.1 * i for i in range(75)]
    closes2 = [105 + 0.05 * i for i in range(75)]
    bars = _day_bars(d1, closes1) + _day_bars(d2, closes2)
    daily = [_Bar(datetime(2025, 3, 3, tzinfo=IST), 100, 108, 99, 107)]
    daily[0].session = d1
    row = {"entry_at": "2025-03-04T11:00:00+05:30", "session": "2025-03-04", "side": "CE", "expiry": "2025-03-27", "strike": 110.0, "symbol": "TATASTEEL",
           "entry": 3.0, "slippage_rupees": 15.0, "quantity": 100, "iv": 0.3}
    base = pf.pre_entry(row, pf.Series(bars, IST), pf.Daily(daily), None)
    later = [b for b in bars]
    for b in later[-30:]:   # bars after the entry instant
        b.close, b.high, b.low, b.volume = 500.0, 600.0, 1.0, 9e9
    again = pf.pre_entry(row, pf.Series(later, IST), pf.Daily(daily), None)
    for k, v in base.items():
        assert v == again[k] or (v != v and again[k] != again[k]), k
    assert base["tod_min"] == 105.0 and base["tod_bucket"] == "105-225" and base["dte_days"] == 23.0
    assert base["gap_pct"] == pytest.approx((105 / 107 - 1) * 100)   # the day's open against the prior close, not a later bar
    assert base["entry_spread_pct"] > 0 and "premium_spread_pct" not in base   # the measured entry half-spread, never the stored (exit-dependent) slippage


def test_pe_features_are_signed_by_the_trades_direction():
    d1, d2 = date(2025, 3, 3), date(2025, 3, 4)
    bars = _day_bars(d1, [100.0] * 75) + _day_bars(d2, [95.0 - 0.1 * i for i in range(75)])
    daily = [_Bar(datetime(2025, 3, 3, tzinfo=IST), 100, 101, 99, 100)]
    daily[0].session = d1
    base = {"entry_at": "2025-03-04T11:00:00+05:30", "session": "2025-03-04", "expiry": "2025-03-27", "strike": 95.0}
    pe = pf.pre_entry({**base, "side": "PE"}, pf.Series(bars, IST), pf.Daily(daily), None)
    ce = pf.pre_entry({**base, "side": "CE"}, pf.Series(bars, IST), pf.Daily(daily), None)
    assert pe["gap_pct"] > 0 > ce["gap_pct"]   # a gap down is a gap in a put's direction
    assert pe["dist_prev_day"] > 0 > ce["dist_prev_day"]


def test_session_icc_sees_a_shared_session_factor_and_shrinks_the_effective_n():
    rng = np.random.default_rng(9)
    shared, iid = [], []
    for s in _sessions(200):
        day = rng.normal(0, 1.0)
        for _ in range(10):
            shared.append({"session": s, "net_r": day + rng.normal(0, 0.3)})
            iid.append({"session": s, "net_r": rng.normal(0, 1.0)})
    a, b = buyer_stats.session_icc(shared), buyer_stats.session_icc(iid)
    assert a["icc"] > 0.8 and a["effective_n"] < 400   # 2000 trades carry the evidence of a few hundred
    assert b["icc"] < 0.1 and b["effective_n"] > 1500
