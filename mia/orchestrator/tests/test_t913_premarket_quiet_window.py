"""T-913: the game plan's opening quiet window resolves risk.yaml idea_gate.market_open_ist through the session
schedule (market_schedule.resolve_time), the one home of the session times.

Old code matched only 'HH:MM', so the live value 'CM_CAS.open' (T-873) was swallowed and the checklist always read
"quiet window not configured" even with a quiet window set. Display only: nothing here gates an alert."""
from __future__ import annotations

from datetime import date, datetime, timezone

import market_schedule
from orchestrator import premarket_plan as pp

DAY = date(2026, 10, 6)                                     # a Tuesday in the NSE-CAS-2026-08 era
NOW = datetime(2026, 10, 6, 3, 40, tzinfo=timezone.utc)     # 09:10 IST
ANCHOR_RISK = {"idea_gate": {"market_open_ist": "CM_CAS.open"}}
QUIET_15 = {"opening_quiet": {"minutes": 15}}


def test_the_schedule_anchor_resolves_to_the_continuous_open():
    opens = market_schedule.resolve_time("CM_CAS.open", DAY)
    assert f"{opens.hour:02d}:{opens.minute:02d}" == "09:15"          # session_schedule.yaml, every era so far
    got = pp.quiet_window(ANCHOR_RISK, QUIET_15, DAY)
    assert got == {"from": "09:15", "to": "09:30", "minutes": 15}
    # T-2122: alerts minutes null no longer reads a risk.yaml window (deleted): no window
    stale = {**ANCHOR_RISK, "session_rules": {"opening_session_no_trade_minutes": 15}}
    assert pp.quiet_window(stale, {"opening_quiet": {"minutes": None}}, DAY) is None


def test_the_anchor_reaches_the_plan_checklist():
    plan = pp.build_plan({"risk": ANCHOR_RISK, "alerts": QUIET_15}, NOW)
    quiet = next(c for c in plan["checklist"] if c["id"] == "quiet")
    assert quiet["state"] == "INFO" and "09:15-09:30 IST (15 min)" in quiet["detail"]


def test_a_plain_time_still_works_and_alerts_minutes_win():
    risk = {"idea_gate": {"market_open_ist": "09:15"}}
    assert pp.quiet_window(risk, {"opening_quiet": {"minutes": 20}}, DAY) == {"from": "09:15", "to": "09:35", "minutes": 20}


def test_zero_minutes_unreadable_or_uncovered_is_no_window():
    # live alerts.yaml opening_quiet.minutes is 0 (T-874): no window, as alert_budget.quiet_window says
    assert pp.quiet_window(ANCHOR_RISK, {"opening_quiet": {"minutes": 0}}, DAY) is None
    for bad in ("soon", "CM_CAS.opening", "25:99"):
        assert pp.quiet_window({**ANCHOR_RISK, "idea_gate": {"market_open_ist": bad}}, QUIET_15, DAY) is None
    assert pp.quiet_window(ANCHOR_RISK, QUIET_15, date(1990, 1, 2)) is None      # no schedule era covers the day
    assert pp.quiet_window({}, QUIET_15, DAY) is None
