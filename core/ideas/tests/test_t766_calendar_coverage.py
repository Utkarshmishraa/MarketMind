"""T-766 (C-08): the verified NSE holiday calendar must reach far enough ahead. Beyond it days are UNVERIFIED and fail
closed; the operator is warned 30 days before that, never surprised on 1 January. Fixed dates only (no clock)."""
from datetime import date

import shared.session
from ideas import premarket_plan as pp


def schedule(*years):
    return shared.session.Schedule(holidays={y: set() for y in years})


def test_coverage_ok_warn_and_block_by_days_left():
    s = schedule(2026)
    assert s.coverage(date(2026, 10, 15))["state"] == "OK"
    warn = s.coverage(date(2026, 12, 2))
    assert warn["state"] == "WARN" and warn["days_left"] == 29 and "add 2027 from the NSE circular" in warn["detail"]
    block = s.coverage(date(2027, 1, 4))
    assert block["state"] == "BLOCK" and block["days_left"] is None and "no new alerts are sent" in block["detail"]
    assert schedule(2026, 2027).coverage(date(2026, 12, 2))["state"] == "OK"      # the next year added: no warning
    assert schedule().coverage(date(2026, 10, 15))["state"] == "BLOCK"            # no calendar at all


def test_t3373_the_missing_next_year_alerts_from_1_december():
    """NSE had not published the 2027 list on 16 Nov 2026 (the 2026 list came 12 Dec 2025, NSE/CMTR/71775), so 2027
    is not guessed: the header raises the calendar item from 1 December while the next year is still missing."""
    from ideas import header_facts as hf
    s = schedule(2026)
    assert s.coverage(date(2026, 11, 30))["state"] == "OK"
    first = s.coverage(date(2026, 12, 1))
    assert first["state"] == "WARN" and first["days_left"] == 30 and "add 2027" in first["detail"]
    item = hf.calendar_item("OPEN", first)
    assert item["level"] == hf.WATCH and "add 2027 from the NSE circular" in item["words"]
    assert item["words"].startswith("2027 holiday list is missing: from 1 Jan 2027 no new alerts until it is added")
    assert item["glance"] == "2027 list missing"
    assert hf.calendar_item("OPEN", s.coverage(date(2026, 11, 30)))["level"] == hf.INFO
    assert hf.calendar_item("OPEN", s.coverage(date(2027, 1, 4)))["level"] == hf.ACT     # still missing: fail closed
    january = hf.calendar_item("UNKNOWN", s.coverage(date(2027, 1, 4)))
    assert january["level"] == hf.ACT and january["words"].startswith("2027 holiday list is missing")


def test_the_repository_calendar_is_covered_today_and_reports_its_end():
    cov = shared.session.load().coverage(date(2026, 10, 15))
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
