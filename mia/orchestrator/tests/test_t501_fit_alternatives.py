"""T-501 slice: when less than one lot fits, the sizing record carries the ORDERED alternatives (lower delta, farther
expiry, debit spread, skip) and never a tightened stop (R-083). Information only (D-006): nothing is priced, chosen or
approved here. Order and conditions: docs/reviews/2026-10/12-option-selection-research.md sections 3.1 step 5, 3.5.
"""
from __future__ import annotations

from orchestrator import risk_budget as rb
from market_contracts import daily_budget

COSTS = rb.load_costs()
CFG = {"risk_pct": 0.5, "daily_limit_r": 3, "max_capital_per_trade_pct": 4, "confirmed_by_user": True,
       "allowance": {"include_costs": True, "include_slippage": True},
       "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25}}
CAPITAL = {"base": 300000.0, "source": "KITE_MARGINS", "live_cash": 286000.0, "unavailable": {}, "notes": []}
# T-882: no 1R or capital cap any more; less than one lot fits when the Kite live cash is below the cash per lot
LOW_CASH = {**CAPITAL, "live_cash": 7000.0}                    # one NIFTY lot at 120 needs 7,827.11
OPTION_ORDER = ["LOWER_DELTA_SAME_EXPIRY", "FARTHER_EXPIRY", "DEBIT_SPREAD", "SKIP"]


def budget():
    return rb.build_budget(CFG, LOW_CASH)                      # T-882: Kite cash 7,000 < 7,827.11 per lot


def size(entry=120.0, stop=96.0, lot_size=65, **kw):
    b = budget()
    kw.setdefault("daily", daily_budget.compute(b["one_r"], b["daily_limit_r"], [], COSTS))
    kw.setdefault("costs", COSTS)
    return rb.idea_sizing(b, CFG, entry=entry, stop=stop, lot_size=lot_size, targets=[150.0], **kw)


def test_option_buy_that_does_not_fit_records_the_ordered_alternatives_and_keeps_the_stop():
    s = size()                                                 # T-882: cash per lot 7,827.11 > Kite cash 7,000
    assert s["fit"] == "DOES_NOT_FIT" and s["lots_that_fit"] == 0 and s["binding"] == ["cash"]
    alt = s["alternatives"]
    assert [a["id"] for a in alt["ordered"]] == OPTION_ORDER
    assert [a["rank"] for a in alt["ordered"]] == [1, 2, 3, 4]
    assert alt["stop_used"] == 96.0                            # the technical stop, unchanged
    assert alt["stop_tightening"].startswith("never") and "R-083" in alt["stop_tightening"]
    assert alt["information_only"] is True and alt["decides"] == rb.DECIDES
    assert "12-option-selection-research.md" in alt["source"]
    # the loss at the stop is still computed at the original stop: nothing was moved to make a lot fit
    assert s["loss_per_lot_at_stop"] == 1560.00
    for a in alt["ordered"][:3]:                               # unpriced here: each names its own checks
        assert a["status"] == "CHECK_IN_OPTION_GUIDE" and a["must_pass"]
    assert alt["ordered"][-1]["status"] == "ALWAYS_AVAILABLE"
    assert "lottery" in alt["ordered"][0]["caveat"]
    assert not any("tighten" in (a["what"] + a["why"]).lower() for a in alt["ordered"])


def test_debit_spread_is_not_suitable_for_an_intraday_hold():
    alt = size(hold_sessions=0)["alternatives"]
    spread = next(a for a in alt["ordered"] if a["id"] == "DEBIT_SPREAD")
    assert spread["status"] == "NOT_SUITABLE" and "intraday" in spread["reason"]
    assert [a["id"] for a in alt["ordered"]] == OPTION_ORDER    # still listed in order, marked not suitable
    multi = next(a for a in size(hold_sessions=3)["alternatives"]["ordered"] if a["id"] == "DEBIT_SPREAD")
    assert multi["status"] == "CHECK_IN_OPTION_GUIDE"


def test_non_option_kinds_record_skip_only():
    # T-882: equity and short options were DOES_NOT_FIT only through the removed capital cap / 1R; their one remaining
    # constraint is margin, which is UNAVAILABLE (never guessed), so they carry no alternatives and never "fit N"
    eq = size(entry=13000.0, stop=12900.0, lot_size=1, kind="EQUITY")
    assert eq["fit"] == "UNAVAILABLE" and eq["alternatives"] is None and "margin" in eq["unavailable"]
    short = size(kind="OPTION", side="SELL", daily={"one_r_available": 0.0, "unavailable": {}})
    assert short["fit"] == "UNAVAILABLE" and short["alternatives"] is None and "margin" in short["unavailable"]


def test_fits_and_unavailable_records_carry_no_alternatives():
    b = rb.build_budget(CFG, CAPITAL)                          # T-882: Kite cash 286,000: 36 lots fit
    s = rb.idea_sizing(b, CFG, entry=120.0, stop=96.0, lot_size=65, targets=[150.0], costs=COSTS,
                       daily=daily_budget.compute(b["one_r"], b["daily_limit_r"], [], COSTS))
    assert s["fit"] == "FITS" and s["alternatives"] is None
    # T-882: Kite live cash unknown: UNAVAILABLE, not DOES_NOT_FIT
    nb = rb.build_budget(CFG, {**CAPITAL, "live_cash": None, "unavailable": {"live_cash": "Kite live cash unknown"}})
    u = rb.idea_sizing(nb, CFG, entry=120.0, stop=96.0, lot_size=65, targets=[150.0], costs=COSTS, daily=None)
    assert u["fit"] == "UNAVAILABLE" and u["alternatives"] is None


def test_item_sizing_passes_the_planned_hold_and_keeps_information_only():
    subject = {"kind": "OPTION", "side": "BUY", "entry": 120.0, "stop": 96.0, "targets": [150.0],
               "hold_sessions": 0, "contract": {"lot_size": 65, "exchange": "NFO", "tradingsymbol": "NIFTY26OCT22500CE"}}
    b = budget()
    out = rb.item_sizing(b, CFG, subject, daily=daily_budget.compute(b["one_r"], b["daily_limit_r"], [], COSTS))
    assert out["fit"] == "DOES_NOT_FIT" and out["information_only"] is True
    spread = next(a for a in out["alternatives"]["ordered"] if a["id"] == "DEBIT_SPREAD")
    assert spread["status"] == "NOT_SUITABLE"
