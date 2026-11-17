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
    assert m["worst_gap_pct"] == pytest.approx(100 * math.log(0.92), abs=0.01)
    assert 20 < m["jump_share_pct"] < 40     # one 8 % move: about 0.0070 of the window's 0.024 squared return
    assert 0 < m["overnight_share_pct"] < 100 and m["overnight_n"] == 250
    assert 0 <= m["rv_percentile"] <= 100 and m["rv_history_n"] == 250 - 20 + 1


def test_too_few_returns_say_not_enough_data_with_n_and_need():
    m = jr.measure(bars()[:50], window=250, k=4.0, rv_sessions=20, min_returns=120)
    assert (m["state"], m["n"], m["need"]) == ("NOT ENOUGH DATA", 49, 120)
    assert "jump_share_pct" not in m


def test_the_threshold_split_is_the_one_fit_threshold_uses():
    x = np.asarray([0.001, -0.002, 0.0015, -0.08, 0.001, -0.001] * 10)
    sd, med, mask = threshold_jumps(x, 4.0)
    assert int(mask.sum()) == fit_threshold(x, 1 / 252, 4.0)["jumps_found"] == 10


def test_the_model_is_not_shown_on_a_short_sample():
    p = jr.merton_p(bars())
    assert p["label"] == "MODELLED" and p["shown"] is False
    assert p["n"] == 299 and p["confidence"] in ("LOW", "NOT ENOUGH DATA")
