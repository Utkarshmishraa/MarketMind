"""T-2100 (owner 28 Oct 2026): "even if I buy monthly expiry the system tells me to exit the trade at 3:15 — make the Desk
aware of it and show how much I lose per day by holding the monthly expiry."

The plan exit time (early_exit.yaml time_stop, the 15:15 reminder) applies to intraday plans only: product MIS, a
contract expiring today or an intraday idea horizon (option_facts.plan_exit_rule, the one rule). A carried option
(NRML, expiry after today) gets no plan exit; its time facts carry the expiry kind, the sessions left, the time-decay
holding cost per lot per day (theta x lot) and the overnight gap note. Every position here is SIMULATED; fixed clock."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

import market_schedule

from orchestrator import option_guide as og
from market_contracts import option_facts
from orchestrator.ideas import early_exit as ee
from orchestrator.tests.test_early_exit import ctx, ids, row
from orchestrator.tests.test_monitor_links import DAY

LATER = "2026-10-27"   # after DAY (Mon 5 Oct 2026)
MONTHLY = "NIFTY26NOV25000CE"
WEEKLY = "NIFTY26N1025000CE"


@pytest.mark.parametrize("product,expiry,horizon,applies", [
    ("NRML", date(2026, 11, 24), None, False),     # carried monthly: no plan exit
    ("CNC", None, None, False),                    # equity delivery
    ("MIS", date(2026, 11, 24), None, True),       # intraday product
    ("NRML", DAY, None, True),                     # expires today
    ("NRML", date(2026, 11, 24), "INTRADAY", True),   # intraday idea
    ("NRML", date(2026, 11, 24), "SAME_DAY", True),   # levels inside the expiry floor
    ("NRML", None, None, True),                    # expiry unknown: fail closed
    (None, date(2026, 11, 24), None, True),        # product unknown: fail closed
])
def test_plan_exit_rule(product, expiry, horizon, applies):
    assert option_facts.plan_exit_rule(product=product, expiry=expiry, today=DAY, horizon=horizon)["applies"] is applies


def test_t2500_carry_names_the_plan_exit_time_from_config_not_a_literal(monkeypatch):
    """The carried plan's words quote the plan exit time (time_stop.last_exit_ist) of that day's era, so after the 7 Dec
    close move it is not the old 15:15."""
    real = market_schedule.resolve_time
    monkeypatch.setattr(market_schedule, "resolve_time",
                        lambda value, day, schedule=None: time(15, 30) if value == "CM_CAS.close" else real(value, day, schedule))
    cfg = {**option_facts.load_config(), "time_stop": {"last_exit_ist": "CM_CAS.close"}}
    assert _facts(cfg=cfg)["carry"]["plan_exit_hhmm"] == "15:30"
    assert _facts(cfg=cfg)["plan_exit_at"] is None   # still no plan exit for a carried plan


def test_expiry_kind_from_the_contract_symbol():
    assert option_facts.expiry_kind(MONTHLY, "NIFTY") == "MONTHLY"
    assert option_facts.expiry_kind(WEEKLY, "NIFTY") == "WEEKLY"
    assert option_facts.expiry_kind("garbage") is None and option_facts.expiry_kind(None) is None


def _facts(product="NRML", expiry=date(2026, 11, 24), symbol=MONTHLY, now=None, **over):
    now = now or datetime.combine(DAY, time(14, 55), og.IST)
    args = dict(expiry=expiry, now=now, cfg=option_facts.load_config(), product=product, strike=25000.0, side="CE",
                spot=25010.0, iv_pct=13.0, premium=420.0, lot=65.0, tradingsymbol=symbol, underlying="NIFTY")
    args.update(over)
    return option_facts.time_facts(**args)


def test_carried_monthly_option_has_no_plan_exit_and_its_holding_cost_is_theta_times_lot():
    f = _facts()
    assert f["plan_exit_applies"] is False and f["plan_exit_at"] is None and f["minutes_to_plan_exit"] is None
    assert "plan_exit" not in f["unavailable"]
    carry = f["carry"]
    assert carry["expiry"] == "2026-11-24" and carry["expiry_kind"] == "MONTHLY"
    assert carry["sessions_left"] == market_schedule.sessions_between(DAY, date(2026, 11, 24), option_facts.holidays()) > 0
    cfg = option_facts.load_config()
    years = option_facts.years_between(datetime.combine(DAY, time(14, 55), og.IST), date(2026, 11, 24))
    theta = option_facts.bs_theta_per_day(25010.0, 25000.0, years, 0.13, cfg["model"]["risk_free_rate"], "CE")
    assert theta < 0
    assert abs(carry["holding_cost_rupees_per_lot_day"] - (-theta * 65.0)) <= 0.5   # within rounding
    assert "approximate" in carry["holding_cost_label"] and carry["gap_note"].startswith("Overnight gap risk")


def test_carried_weekly_option_is_named_weekly_and_missing_iv_says_unavailable():
    f = _facts(symbol=WEEKLY, expiry=date(2026, 11, 10), iv_pct=None)
    assert f["carry"]["expiry_kind"] == "WEEKLY" and f["carry"]["holding_cost_rupees_per_lot_day"] is None
    assert "holding_cost" in f["carry"]["unavailable"]


def test_intraday_plans_keep_the_plan_exit_and_get_no_carry_block():
    for f in (_facts(product="MIS"), _facts(expiry=DAY), _facts(horizon="SAME_DAY")):
        assert f["plan_exit_applies"] is True and f["plan_exit_at"] and "carry" not in f
        assert f["minutes_to_plan_exit"] == 20


# ── the early-exit worker's time stop (EARLY_EXIT_WARNING TIME_STOP_APPROACHING) ────────────────────────────────────

def test_nrml_monthly_ce_gets_no_time_stop_at_14_55():
    assert ee.TIME_STOP not in ids(ee.evaluate(row(10.5, product="NRML", expiry=LATER), [], ctx("14:55")))
    # the Tracker's own answer (time_facts.plan_exit_applies) wins
    carried = row(10.5, product="NRML", expiry=LATER, time_facts={"plan_exit_applies": False})
    assert ee.TIME_STOP not in ids(ee.evaluate(carried, [], ctx("14:55")))


def test_option_expiring_today_and_mis_still_get_the_time_stop():
    assert ee.TIME_STOP in ids(ee.evaluate(row(10.5, product="NRML", expiry=DAY.isoformat()), [], ctx("14:55")))
    assert ee.TIME_STOP in ids(ee.evaluate(row(10.5, product="MIS", expiry=LATER), [], ctx("14:55")))
    assert ee.TIME_STOP in ids(ee.evaluate(row(10.5, product="MIS", expiry=LATER,
                                               time_facts={"plan_exit_applies": True}), [], ctx("14:55")))


def test_carried_position_linked_to_an_intraday_idea_keeps_the_time_stop():
    linked = row(10.5, product="NRML", expiry=LATER)
    linked["idea"] = {**linked["idea"], "horizon": "INTRADAY"}
    assert ee.TIME_STOP in ids(ee.evaluate(linked, [], ctx("14:55")))
