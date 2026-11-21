"""T-1525: a closed leg's rule review (KEPT / BROKEN / N/A / UNAVAILABLE) is built ONCE, by the Tracker, and rides on
every closed record it serves (/personal/closed for Trades, /personal/positions for the Desk's monitor and Review).
Before, the Desk (desk-rows.js closedReview, desk-review.js closedTrackerReview) and Trades (personal/model.js
closedReview) each judged the rules and already disagreed: only Trades marked an overnight hold N/A, and the Desk's
review called an entry AT the last-entry time kept on one card and broken on the other."""
from __future__ import annotations

from datetime import date, datetime

from trades.personal_trades import IST

from trades.personal_rules import advisory_limits, closed_rule_review

from test_personal_net_and_analytics import _closed_pos, _store, tracker  # noqa: F401 - pytest fixture

LIMITS = {"last_entry": "15:15", "plan_exit": "15:15", "chase_pct": 10.0}


def _leg(**extra) -> dict:
    pos = {"id": "x", "side": "BUY", "product": "MIS", "opened_at": "2026-10-23T05:13:00+00:00",   # 10:43 IST
           "opened_at_basis": "FIRST_FILL", "closed_at": "2026-10-23T05:59:00+00:00",               # 11:29 IST
           "exit_price": 262.73, "levels_at_entry": {"stop": 139.0}, "levels_requested_at": "2026-10-23T05:13:05+00:00"}
    pos.update(extra)
    return pos


def _review(pos, *, types=(), linked=False, slip=None, limits=LIMITS):
    return closed_rule_review(pos, event_types=list(types), idea_linked=linked, limits=limits, slip=slip)


def _check(review, cid):
    return next(c for c in review["checks"] if c["id"] == cid)


def test_a_kept_day_trade_lists_every_check_with_its_status():
    r = _review(_leg())
    assert [c["id"] for c in r["checks"]] == ["stop", "window", "chase", "exitStop", "plan", "size"]
    assert {c["id"]: c["status"] for c in r["checks"]} == {"stop": "KEPT", "window": "KEPT", "chase": "N/A",
                                                            "exitStop": "KEPT", "plan": "KEPT", "size": "UNAVAILABLE"}
    assert _check(r, "window")["label"] == "Entry inside 09:15–15:15" and _check(r, "plan")["detail"] == "exit 11:29 (early_exit.yaml)"
    assert r["broken"] == [] and r["verdict"] == "PARTLY_CHECKED" and r["learn"] == "Nothing broken."


def test_an_overnight_hold_is_shown_not_judged_against_the_plan_exit():
    r = _review(_leg(product="NRML", closed_at="2026-10-24T04:30:00+00:00"))
    plan = _check(r, "plan")
    assert plan["status"] == "N/A" and plan["detail"] == "held overnight (NRML: shown, not judged)"


def test_an_entry_at_the_last_entry_time_is_outside_the_window():   # T-874: [open, last entry)
    r = _review(_leg(opened_at="2026-10-23T09:45:00+00:00", closed_at="2026-10-23T09:50:00+00:00"))   # 15:15 -> 15:20
    assert _check(r, "window")["status"] == "BROKEN" and _check(r, "plan")["status"] == "BROKEN"
    assert r["broken"] == ["window", "plan"] and r["verdict"] == "RULES_BROKEN"
    assert r["learn"].startswith("Entry outside the entry window (entry 15:15")


def test_a_carried_leg_is_not_judged_on_the_entry_window():
    assert _check(_review(_leg(carried=True)), "window")["status"] == "N/A"


def test_no_stop_is_broken_with_the_reason_and_the_stop_exit_is_not_judged():
    r = _review(_leg(levels_at_entry=None, levels_requested_at=None))
    assert _check(r, "stop")["status"] == "BROKEN"
    assert "between two Tracker reads" in _check(r, "stop")["detail"] and _check(r, "exitStop")["status"] == "N/A"


def test_an_exit_past_the_stop_names_its_cost():
    slip = {"points": 0.87, "rupees": 65.0, "stop": 96.0, "exit": 95.13, "stop_kind": "AT_ENTRY", "of_trade_risk": 0.042}
    r = _review(_leg(exit_price=95.13), types=["STOP_HIT"], slip=slip)
    ex = _check(r, "exitStop")
    assert ex["status"] == "BROKEN" and ex["detail"] == "closing fill 95.13 was 0.87 pts past the stop 96.00: ₹65.00 = 0.04 trade R"
    assert r["learn"] == "Exit past the stop cost ₹65.00 (0.04 trade R): exit with a limit order when the stop is reached."


def test_chase_is_na_for_a_personal_trade_and_unavailable_for_a_linked_one():
    assert _check(_review(_leg()), "chase")["status"] == "N/A"
    linked = _check(_review(_leg(), linked=True), "chase")
    assert linked["status"] == "UNAVAILABLE" and linked["label"] == "Fill within the chase limit 10%"


def test_unreadable_settings_leave_the_checks_unavailable_never_kept():
    r = _review(_leg(), limits={})
    assert _check(r, "window")["status"] == "UNAVAILABLE" and _check(r, "plan")["status"] == "UNAVAILABLE"


def test_the_settings_come_from_the_config_files():
    limits = advisory_limits()
    # T-2690 (2 Nov 2026): the one chase limit (risk.yaml entry.max_premium_chase_percent) is 5 % (was 10)
    assert "market_open" not in limits and limits["chase_pct"] == 5.0 and "opening_minutes" not in limits
    r = _review(_leg(), limits=limits)   # the anchors resolve per trade day through the session schedule
    assert _check(r, "window")["label"] == "Entry inside 09:15–15:15" and _check(r, "plan")["label"] == "Exit before the plan time 15:15"


def test_the_market_open_comes_from_the_session_schedule_not_risk_yaml(monkeypatch):
    """Batch 2 review (24 Oct): the review read the open from risk.yaml idea_gate.market_open_ist, a second owner of a
    market fact. It is shared.session's: a (SIMULATED) schedule opening at 09:30 moves the window; a limits entry
    from risk.yaml does not. Old code: 'Entry inside 09:15-...' from the limits."""
    import shared.session
    from datetime import time as dtime
    monkeypatch.setattr(shared.session, "session_open_at",
                        lambda day, segment="CM_CAS", schedule=None: datetime.combine(day, dtime(9, 30), IST))
    r = _review(_leg(), limits={**LIMITS, "market_open": "09:15"})
    assert _check(r, "window")["label"] == "Entry inside 09:30–15:15"
    monkeypatch.setattr(shared.session, "session_open_at", lambda *a, **k: None)   # no era for the day
    assert _check(_review(_leg()), "window")["status"] == "UNAVAILABLE"


def test_both_read_apis_carry_the_same_review(tracker):  # noqa: F811
    _store(tracker, _closed_pos("leg", levels_at_entry={"stop": 1.0}))
    trades = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    now = datetime(2026, 10, 6, 15, 0, tzinfo=IST)
    positions = next(i for i in tracker.positions(now, "all")["items"] if i["id"] == "leg")
    assert trades["review"]["checks"] and trades["review"] == positions["review"]
