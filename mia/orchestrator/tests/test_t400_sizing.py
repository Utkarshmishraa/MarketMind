"""T-400.5 sizing v2: design examples 1 and 2 as exact-paise tests, and review M3 (fail closed).

Fixture conventions (review section 7): modelled charges = costs.yaml rates, unrounded parts, total rounded to paise;
slippage = costs.yaml fallback 0.5 % per side (UNCALIBRATED). NIFTY lot 65 (N1).
"""
from __future__ import annotations

import pytest

from orchestrator import daily_budget, risk_budget as rb

COSTS = rb.load_costs()
CFG = {"risk_pct": 1.0, "daily_limit_r": 3, "max_capital_per_trade_pct": 4, "confirmed_by_user": True,
       "allowance": {"include_costs": True, "include_slippage": True},
       "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25}}
CAPITAL = {"base": 300000.0, "source": "KITE_MARGINS", "live_cash": 286000.0, "unavailable": {}, "notes": []}


def budget(**over):
    return rb.build_budget({**CFG, **over}, CAPITAL)


def clean_day(b):
    return daily_budget.compute(b["one_r"], b["daily_limit_r"], [], COSTS)


def size(b, **kw):
    kw.setdefault("daily", clean_day(b))
    kw.setdefault("costs", COSTS)
    return rb.idea_sizing(b, CFG, entry=120.0, stop=96.0, lot_size=65, targets=[150.0], rr_basis="t2", **kw)


def test_example_1_one_r_and_lots_that_fit():
    b = budget()
    assert b["one_r"] == 3000.00 and b["max_capital_per_trade_rupees"] == 12000.00
    s = size(b)
    assert s["loss_per_lot_at_stop"] == 1560.00
    assert s["costs_per_lot"] == 62.70 and s["slippage_per_lot"] == 70.20
    assert s["loss_per_lot_all_in"] == 1692.90 and s["loss_per_lot_all_in_r"] == 0.56
    assert s["lots_that_fit_by_risk"] == 1                     # floor(3000 / 1692.90) = floor(1.772)
    assert s["cash_per_lot"] == 7827.11                        # 7,800 + buy charges 27.11
    assert s["lots_that_fit_by_cash"] == 36                    # floor(286000 / 7827.11) = floor(36.54)
    assert s["lots_that_fit_by_capital"] == 1                  # floor(12000 / 7800)
    assert s["lots_that_fit"] == 1 and s["fit"] == "FITS" and s["binding"] == ["risk", "capital"]
    assert s["worst_case_per_lot"] == 7827.11 and s["worst_case_r"] == 2.61
    assert s["text"] == "Lots that fit: 1 (by risk 1 · by cash 36 · by capital 1). Binding: risk and capital."


def test_example_2_break_even_after_costs_and_kelly_after_costs():
    s = size(budget(), hit_rate_lb=0.52)
    assert s["win_net_per_lot"] == 1792.81                     # 1,950 - 69.44 - 87.75
    assert s["break_even_hit_rate_after_costs"] == 0.4857      # 1692.90 / 3485.71
    assert s["break_even_hit_rate_before_costs"] == 0.4444     # 1 / (1 + 30/24)
    assert s["break_even_target"].startswith("T1")             # rr_basis t2 falls back to the only target (T-349)
    assert s["kelly_full"] == pytest.approx(0.06675, abs=1e-4)  # b = 1792.81 / 1692.90 (should-fix 11: after costs)
    assert s["kelly_basis"].startswith("b = win net / loss all-in")


def test_example_2_half_percent_risk_does_not_fit_and_the_stop_stays():
    b = budget(risk_pct=0.5)                                   # 1R 1,500
    assert b["one_r"] == 1500.00
    s = size(b)
    assert s["lots_that_fit_by_risk"] == 0 and s["fit"] == "DOES_NOT_FIT" and s["lots_that_fit"] == 0
    assert s["loss_per_lot_at_stop"] == 1560.00                # computed at the technical stop 96.00, never tightened


def test_m3_unknown_live_cash_makes_lots_unavailable_never_fits_n():
    b = rb.build_budget(CFG, {**CAPITAL, "live_cash": None,
                              "unavailable": {"live_cash": "Kite margins unavailable: SESSION_INVALID"}})
    s = size(b)
    assert s["lots_that_fit"] is None and s["fit"] == "UNAVAILABLE"
    assert s["lots_that_fit_by_cash"] is None and "SESSION_INVALID" in s["unavailable"]["cash"]
    assert s["at_most"] == {"by": "risk and capital", "lots": 1}
    assert s["text"].startswith("Lots that fit: UNAVAILABLE (cash:") and "At most 1 by risk and capital" in s["text"]


def test_m3_unknown_costs_or_slippage_make_the_all_in_loss_unavailable_never_gross_plus_zero():
    no_costs = {k: v for k, v in COSTS.items() if k != "stt"}
    s = size(budget(), costs=no_costs)
    assert s["costs_per_lot"] is None and s["loss_per_lot_all_in"] is None and s["fit"] == "UNAVAILABLE"
    no_slip = {k: v for k, v in COSTS.items() if k != "slippage"}
    s = size(budget(), costs=no_slip)
    assert s["slippage_per_lot"] is None and s["loss_per_lot_all_in"] is None and s["lots_that_fit"] is None


def test_m3_futures_and_short_options_need_margin_so_lots_are_unavailable():
    s = rb.idea_sizing(budget(), CFG, entry=120.0, stop=96.0, lot_size=65, kind="OPTION", side="SELL",
                       daily=clean_day(budget()), costs=COSTS)
    assert s["lots_that_fit_by_margin"] is None and s["fit"] == "UNAVAILABLE" and "margin" in s["unavailable"]


def test_m3_daily_budget_unknown_gives_at_most_by_risk_only():
    s = size(budget(), daily=None)
    assert s["fit"] == "UNAVAILABLE" and s["one_r_available"] is None
    assert s["at_most"]["lots"] == 1


def test_one_r_available_is_capped_by_the_daily_remaining():
    """Design 5.6: one_r_available = min(1R, remaining), floored at 0."""
    day = {"one_r_available": 1000.0, "unavailable": {}}
    s = size(budget(), daily=day)
    assert s["one_r_available"] == 1000.0 and s["lots_that_fit_by_risk"] == 0 and s["fit"] == "DOES_NOT_FIT"


def test_modelled_invalidation_loss_sizes_when_it_is_larger():
    """Design 6.1 / should-fix 3: sized on max(premium-stop loss, modelled invalidation loss)."""
    s = size(budget(), modelled_risk_per_lot=3100.0)
    assert s["planned_risk_per_lot"] == 3100.0 and s["lots_that_fit_by_risk"] == 0 and "IV held" in s["sized_on"]


def test_r_on_its_own_is_always_one_r():
    """Should-fix 1: every R figure divides by 1R (3,000), never by the trade's own risk (1,560)."""
    s = size(budget())
    assert s["loss_per_lot_all_in_r"] == round(1692.90 / 3000, 2)
    assert s["worst_case_r"] == round(7827.11 / 3000, 2)
