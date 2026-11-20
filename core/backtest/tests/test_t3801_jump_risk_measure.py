"""T-3801: the measured jump figures of one underlying (backtest.quant.jump_risk) on fixed synthetic day bars with one
planted 8 % gap down. Fails on the old code: there was no jump-risk measure (Research > Jump risk was empty)."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pytest

from backtest.quant import jump_risk as jr
from backtest.quant.jump import fit_threshold, threshold_jumps

JUMP_AT = 200


def bars(n: int = 300, seed: int = 7) -> list[dict]:
    g = np.random.default_rng(seed)
    out, close, day = [], 100.0, date(2025, 1, 1)
    for i in range(n):
        gap = 0.92 if i == JUMP_AT else math.exp(g.normal(0, 0.002))
        open_ = close * gap
        close = open_ * math.exp(g.normal(0, 0.008))
        out.append({"session": (day + timedelta(days=i)).isoformat(), "open": open_, "close": close})
    return out


def test_the_planted_gap_is_the_largest_jump_and_the_worst_gap_with_its_date():
    m = jr.measure(bars(), window=250, k=4.0, rv_sessions=20, min_returns=120)
    jump_day = bars()[JUMP_AT]["session"]
    assert (m["state"], m["label"], m["n"], m["window_sessions"]) == ("OK", "MEASURED", 250, 250)
    assert m["from"] == bars()[50]["session"] and m["to"] == bars()[-1]["session"]
    assert m["jumps"] >= 1 and m["largest_jump_on"] == jump_day and m["worst_gap_on"] == jump_day
    assert m["worst_gap_pct"] == pytest.approx(-8.0, abs=0.01)   # T-4294: the simple move a trader sees (old: the log return, -8.34)
    assert 20 < m["jump_share_pct"] < 40     # one 8 % move: about 0.0070 of the window's 0.024 squared return
    assert 0 < m["overnight_share_pct"] < 100 and m["overnight_n"] == 250
    assert 0 <= m["rv_percentile"] <= 100 and m["rv_history_n"] == 250 - 20   # the value now is not one of its own history
    assert m["left_out"] == []


def test_a_ten_percent_floor_open_reads_minus_ten_not_minus_ten_point_five_four():
    """T-4294 (live 20 Nov 2026): eight names read -10.54 % on 7 Apr 2025: ln(0.9). They opened exactly 10 % below the close."""
    rows = [{"session": f"2025-01-{d:02d}", "open": 100.0, "close": 100.0} for d in range(1, 10)]
    rows.append({"session": "2025-01-10", "open": 90.0, "close": 90.0})
    rows += [{"session": f"2025-02-{d:02d}", "open": 90.0, "close": 90.0} for d in range(1, 10)]
    m = jr.measure(rows, window=50, k=4.0, rv_sessions=3, min_returns=5)
    assert m["worst_gap_pct"] == -10.0 and m["worst_gap_on"] == "2025-01-10"


def test_too_few_returns_say_not_enough_data_with_n_and_need():
    m = jr.measure(bars()[:50], window=250, k=4.0, rv_sessions=20, min_returns=120)
    assert (m["state"], m["n"], m["need"]) == ("NOT ENOUGH DATA", 49, 120)
    assert "jump_share_pct" not in m


def test_the_threshold_split_is_the_one_fit_threshold_uses():
    x = np.asarray([0.001, -0.002, 0.0015, -0.08, 0.001, -0.001] * 10)
    sd, med, mask = threshold_jumps(x, 4.0)
    assert int(mask.sum()) == fit_threshold(x, 1 / 252, 4.0)["jumps_found"] == 10


def test_a_split_day_from_the_nse_record_is_left_out_of_every_figure_and_listed():
    jump_day = bars()[JUMP_AT]["session"]
    m = jr.measure(bars(), window=250, k=4.0, rv_sessions=20, min_returns=120, left_out={jump_day: "split", "1999-01-01": "x"})
    assert m["n"] == 249 and m["left_out"] == [{"day": jump_day, "why": "split"}]   # a day outside the window is not listed
    assert m["worst_gap_on"] != jump_day and m["largest_jump_on"] != jump_day
    assert m["worst_gap_pct"] > -3                                          # the 8 % step no longer reads as a gap


def test_volatility_now_is_ranked_against_earlier_values_only():
    g = np.random.default_rng(3)
    calm_end, close, rows = 180, 100.0, []
    for i in range(200):
        close *= math.exp(g.normal(0, 0.0005 if i >= calm_end else 0.02))
        rows.append({"session": (date(2025, 1, 1) + timedelta(days=i)).isoformat(), "open": close, "close": close})
    m = jr.measure(rows, window=150, k=4.0, rv_sessions=20, min_returns=120)
    assert m["rv_percentile"] == 0     # the calmest value of the window: above none of the earlier ones (old code: 1, itself)


FIT_OK = None


def real_fit():
    """One real jump.fit_mle answer (a long series with jumps), the base the failure paths change one field of."""
    global FIT_OK
    if FIT_OK is None:
        from backtest.quant.jump import MertonParams, fit_mle, simulate_returns
        x = simulate_returns(MertonParams.physical(0.1, 0.115, 25.0, -0.0034, 0.022), 1 / 252, 2700, seed=1)
        FIT_OK = fit_mle(x, 1 / 252, bootstrap=8, seed=0)
    return dict(FIT_OK)


def long_bars(n: int = 2701) -> list[dict]:
    return [{"session": (date(2016, 1, 1) + timedelta(days=i)).isoformat(), "open": 100.0 + i % 3, "close": 100.0 + (i * 7) % 5}
            for i in range(n)]


@pytest.mark.parametrize("change, state, reason", [
    ({}, "OK", None),
    ({"converged": False}, "NOT_CONVERGED", "the model fit did not converge"),
    ({"bounds_hit": ["lam", "s"]}, "OK", "the fit ended on a limit of the jump rate, jump size spread"),
    ({"identified": False}, "OK", "jump rate and jump size are not well separated in this sample"),
    ({"confidence": "LOW"}, "OK", "model confidence low"),
])
def test_the_model_is_shown_only_when_it_converged_identified_and_hit_no_bound(change, state, reason):
    base = real_fit()
    assert base["converged"] is True and base["bounds_hit"] == [] and base["identified"] is True   # the real fit's shape
    p = jr.merton_p(long_bars(), bootstrap=8, fit=lambda x, dt, **kw: {**base, **change})
    assert p["state"] == state and p["shown"] is (reason is None) and p.get("reason") == reason
    assert p["label"] == "MODELLED" and p["bootstrap_refits"] == 8


def test_the_model_is_not_shown_on_a_short_sample():
    p = jr.merton_p(bars(), bootstrap=4)
    assert p["label"] == "MODELLED" and p["shown"] is False
    assert p["n"] == 299 and p["confidence"] in ("LOW", "NOT ENOUGH DATA")
