"""T-400.8 correlated and opposite positions (FACT only, no cap)."""
from __future__ import annotations

import math

from ideas import exposure as ex
from shared.contracts import correlation as corr


def series(n, seed=1.0, step=0.01):
    out, value = [], 100.0
    for i in range(n):
        value *= math.exp(step * math.sin(seed * (i + 1)))
        out.append(value)
    return out


def test_directions():
    assert ex.direction("OPTION", "CE", "BUY") == 1 and ex.direction("OPTION", "PE", "SELL") == 1
    assert ex.direction("OPTION", "PE", "BUY") == -1 and ex.direction("OPTION", "CE", "SELL") == -1
    assert ex.direction("FUTURE", None, "SELL") == -1 and ex.direction("EQUITY", None, "BUY") == 1


def test_nifty_ce_held_and_a_banknifty_pe_card_is_opposite_with_rho_from_the_fixture():
    nifty, bank = series(61, 1.0), series(61, 1.3)
    held = [{"name": "NIFTY 13 OCT 25000 CE", "underlying": "NIFTY", "kind": "OPTION", "option_type": "CE", "side": "BUY"}]
    card = {"underlying": "BANKNIFTY", "kind": "OPTION", "option_type": "PE", "side": "BUY"}
    out = ex.evaluate(card, held, None, closes={"BANKNIFTY": bank, "NIFTY": nifty}, sessions=60, one_r=3000.0,
                      card_loss_per_lot=1692.90, open_risk_by_name={"NIFTY 13 OCT 25000 CE": 1653.89})
    row = out["related"][0]
    assert row["same_direction"] is False and row["same_underlying"] is False
    expected = corr.correlation(corr.log_returns(bank), corr.log_returns(nifty))
    assert row["rho"] == expected and row["rho"] is not None
    assert out["combined_open_risk_r"] == round((1653.89 + 1692.90) / 3000.0, 2)
    assert "60 completed sessions" in out["method"]


def test_identical_series_give_rho_one_and_short_history_is_unavailable():
    s = series(61, 0.7)
    assert corr.rho(s, list(s), 60)[0] == 1.0
    value, why = corr.rho(s[:30], s[:30], 60)
    assert value is None and "fewer than 60" in why


def test_unreadable_positions_are_unknown_never_none():
    out = ex.evaluate({"underlying": "NIFTY"}, None, "Trade Tracker unreachable", closes={}, sessions=60,
                      one_r=3000.0, card_loss_per_lot=1000.0)
    assert out["status"] == "UNKNOWN" and out["reason"] == "Trade Tracker unreachable"
    none = ex.evaluate({"underlying": "NIFTY"}, [], None, closes={}, sessions=60, one_r=3000.0, card_loss_per_lot=1.0)
    assert none["status"] == "NONE"
