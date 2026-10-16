"""T-766 (C-08): the verified NSE holiday calendar must reach far enough ahead. Beyond it days are UNVERIFIED and fail
closed; the operator is warned 30 days before that, never surprised on 1 January. Fixed dates only (no clock)."""
from datetime import date

import market_schedule
from orchestrator import premarket_plan as pp


def schedule(*years):
    return market_schedule.Schedule(holidays={y: set() for y in years})


def test_coverage_ok_warn_and_block_by_days_left():
    s = schedule(2026)
    assert s.coverage(date(2026, 10, 15))["state"] == "OK"
    warn = s.coverage(date(2026, 12, 2))
    assert warn["state"] == "WARN" and warn["days_left"] == 29 and "add 2027 from the NSE circular" in warn["detail"]
    block = s.coverage(date(2027, 1, 4))
    assert block["state"] == "BLOCK" and block["days_left"] is None and "ideas fail closed" in block["detail"]
    assert schedule(2026, 2027).coverage(date(2026, 12, 2))["state"] == "OK"      # the next year added: no warning
    assert schedule().coverage(date(2026, 10, 15))["state"] == "BLOCK"            # no calendar at all


def test_the_repository_calendar_is_covered_today_and_reports_its_end():
    cov = market_schedule.load().coverage(date(2026, 10, 15))
    assert cov["state"] == "OK" and cov["through"] == "2026-12-31" and cov["days_left"] == 77


def test_t826_the_checklist_warns_about_a_login_inside_the_morning_flush():
    early = {"state": "VALID", "login": {"in_flush_window": True, "detail": "Kite login saved at 06:12 IST, before 07:35"}}
    items = {i["id"]: i for i in pp.checklist_block(early, None, None, None, None)}
    assert items["kite"]["state"] == "OK" and items["kite_login"]["state"] == "WARN" and "06:12" in items["kite_login"]["detail"]
    later = {"state": "VALID", "login": {"in_flush_window": False, "detail": "Kite login saved at 2026-10-16 07:40 IST"}}
    assert {i["id"]: i for i in pp.checklist_block(later, None, None, None, None)}["kite_login"]["state"] == "OK"
    plain = {i["id"]: i for i in pp.checklist_block("VALID", None, None, None, None)}
    assert plain["kite"]["state"] == "OK" and "kite_login" not in plain        # an older Insight: no timing, no item


def test_the_premarket_checklist_shows_the_calendar_item():
    items = {i["id"]: i for i in pp.checklist_block("VALID", None, None, None, None,
                                                   schedule(2026).coverage(date(2026, 12, 20)))}
    assert items["calendar"]["state"] == "WARN" and "11 days left" in items["calendar"]["detail"]
    unknown = {i["id"]: i for i in pp.checklist_block("VALID", None, None, None, None)}["calendar"]
    assert unknown == {"id": "calendar", "label": "Holiday calendar", "state": "UNKNOWN", "detail": "holiday calendar coverage not readable"}
