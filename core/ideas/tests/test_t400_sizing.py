"""T-400.5 sizing v2: design examples 1 and 2 as exact-paise tests, and review M3 (fail closed).

Fixture conventions (review section 7): modelled charges = costs.yaml rates, unrounded parts, total rounded to paise;
slippage = costs.yaml fallback 0.5 % per side (UNCALIBRATED). NIFTY lot 65 (N1).
"""
from __future__ import annotations

import pytest

from ideas import risk_budget as rb
from shared.contracts import daily_budget

COSTS = __import__('option_charges').costs_on_base(rb.load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
CFG = {"risk_pct": 1.0, "daily_limit_r": 3, "max_capital_per_trade_pct": 4, "confirmed_by_user": True,
       "allowance": {"include_costs": True, "include_slippage": True},
       "expectancy": {"wilson_z": 1.96}}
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
    # T-882: no 1R and no capital cap, even with the old keys in the config
    assert b["one_r"] is None and b["max_capital_per_trade_rupees"] is None
    s = size(b)
    assert s["loss_per_lot_at_stop"] == 1560.00
    assert s["costs_per_lot"] == 62.69 and s["slippage_per_lot"] == 104.52   # T-955 rounding; T-3369: stop side 0.042 R x 24
    # T-882: the all-in loss stays a rupee fact; no R multiple
    assert s["loss_per_lot_all_in"] == 1727.21 and "loss_per_lot_all_in_r" not in s
    assert "lots_that_fit_by_risk" not in s                  # T-882: no 1R constraint
    assert s["cash_per_lot"] == 7827.11                        # 7,800 + buy charges 27.11
    assert s["lots_that_fit_by_cash"] == 36                    # floor(286000 / 7827.11) = floor(36.54)
    assert "lots_that_fit_by_capital" not in s               # T-882: no capital cap constraint
    # T-882: the Kite cash alone binds
    assert s["lots_that_fit"] == 36 and s["fit"] == "FITS" and s["binding"] == ["cash"]
    assert s["worst_case_per_lot"] == 7827.11 and "worst_case_r" not in s
    assert s["text"] == "Lots that fit: 36 (by cash 36). Binding: cash."


def test_example_2_break_even_after_costs():
    s = size(budget(), hit_rate_lb=0.52)
    assert s["win_net_per_lot"] == 1792.81                     # 1,950 - 69.44 - 87.75
    assert s["break_even_hit_rate_after_costs"] == 0.4907      # 1727.21 / 3520.02
    assert s["break_even_hit_rate_before_costs"] == 0.4444     # 1 / (1 + 30/24)
    assert s["break_even_target"].startswith("T1")             # rr_basis t2 falls back to the only target (T-349)
    assert "kelly_full" not in s and "kelly_basis" not in s     # T-2509: no size suggestion (the trader picks)


def test_example_2_half_percent_risk_does_not_fit_and_the_stop_stays():
    # T-882: a risk_pct key sizes nothing; less than one lot fits only when the Kite cash (7,000) < cash per lot
    b = rb.build_budget({**CFG, "risk_pct": 0.5}, {**CAPITAL, "live_cash": 7000.0})
    assert b["one_r"] is None
    s = size(b)
    assert s["lots_that_fit_by_cash"] == 0 and s["fit"] == "DOES_NOT_FIT" and s["lots_that_fit"] == 0
    assert s["binding"] == ["cash"] and any("never tightened" in n for n in s["notes"])
    assert s["loss_per_lot_at_stop"] == 1560.00                # computed at the technical stop 96.00, never tightened


def test_m3_unknown_live_cash_makes_lots_unavailable_never_fits_n():
    b = rb.build_budget(CFG, {**CAPITAL, "live_cash": None,
                              "unavailable": {"live_cash": "Kite margins unavailable: SESSION_INVALID"}})
    s = size(b)
    assert s["lots_that_fit"] is None and s["fit"] == "UNAVAILABLE"
    assert s["lots_that_fit_by_cash"] is None and "SESSION_INVALID" in s["unavailable"]["cash"]
    # T-882: no risk or capital constraint, so no "at most" upper bound either
    assert s["at_most"] is None
    assert s["text"].startswith("Lots that fit: UNAVAILABLE (cash:") and "At most" not in s["text"]


def test_m3_unknown_costs_or_slippage_make_the_all_in_loss_unavailable_never_gross_plus_zero():
    no_costs = {k: v for k, v in COSTS.items() if k != "stt"}
    s = size(budget(), costs=no_costs)
    assert s["costs_per_lot"] is None and s["loss_per_lot_all_in"] is None and "costs" in s["unavailable"]
    # T-882: the cash fit needs only the buy-side charges (no STT on a buy), so it stays the Kite-cash fact
    assert s["cash_per_lot"] == 7827.11 and s["lots_that_fit"] == 36 and s["planned_risk_per_lot"] is None
    no_slip = {k: v for k, v in COSTS.items() if k != "slippage"}
    s = size(budget(), costs=no_slip)
    assert s["slippage_per_lot"] is None and s["loss_per_lot_all_in"] is None and "slippage" in s["unavailable"]
    assert s["break_even_hit_rate_after_costs"] is None          # never gross + 0


def test_m3_futures_and_short_options_without_the_kite_margin_are_unavailable():
    s = rb.idea_sizing(budget(), CFG, entry=120.0, stop=96.0, lot_size=65, kind="OPTION", side="SELL",
                       daily=clean_day(budget()), costs=COSTS)
    assert s["lots_that_fit_by_margin"] is None and s["fit"] == "UNAVAILABLE" and "margin" in s["unavailable"]


def test_m3_daily_budget_unknown_gives_at_most_by_risk_only():
    # T-882: there is no daily budget any more, so an unread day neither limits the lots nor gives an "at most"
    s = size(budget(), daily=None)
    assert ("one_r_available" not in s and s["at_most"] is None and s["fit"] == "FITS"
            and s["lots_that_fit"] == 36 and "one_r_available" not in s["unavailable"])


def test_one_r_available_is_capped_by_the_daily_remaining():
    """Design 5.6: one_r_available = min(1R, remaining), floored at 0."""
    day = {"one_r_available": 1000.0, "unavailable": {}}
    s = size(budget(), daily=day)
    # T-882: the 1R-available constraint is gone: a daily remaining no longer caps the lots
    assert ("one_r_available" not in s and "lots_that_fit_by_risk" not in s and s["fit"] == "FITS"
            and s["lots_that_fit"] == 36)


def test_modelled_invalidation_loss_sizes_when_it_is_larger():
    """Design 6.1 / should-fix 3: sized on max(premium-stop loss, modelled invalidation loss)."""
    s = size(budget(), modelled_risk_per_lot=3100.0)
    # T-882: the larger planned risk is still shown; it no longer sizes a 1R count
    assert s["planned_risk_per_lot"] == 3100.0 and "lots_that_fit_by_risk" not in s and "IV held" in s["sized_on"]


def test_r_on_its_own_is_always_one_r():
    """Should-fix 1: every R figure divides by 1R (3,000), never by the trade's own risk (1,560)."""
    s = size(budget())
    # T-882: no 1R, so no R figures: the loss and worst case are shown in rupees only
    assert ("one_r" not in s and "loss_per_lot_all_in_r" not in s and "worst_case_r" not in s
            and s["loss_per_lot_all_in"] == 1727.21 and s["worst_case_per_lot"] == 7827.11)
