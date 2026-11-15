"""T-874 (owner 16 Oct 2026: "there should be no such personal rules, this is a market standard application").

The owner's personal timing rules are gone: the opening no-trade window (first 15 minutes) is retired, and the option
last-entry time is no longer the owner's 14:45 but the sourced boundary after which the spot the levels are built from
is frozen (index / closing-auction stocks continuous close, NSE/CMTR/73362; config/session_schedule.yaml): 15:15 since
3 Aug 2026, 15:30 before. A stock idea's cut-off is the CAS continuous close itself (no house margin). No Kite."""
from __future__ import annotations

from datetime import date, datetime

from ideas import alert_budget
from ideas.ideas import risk_gate
from shared.contracts import risk_rules
from shared.session import IST

CONFIG = risk_rules.load_config()[0]


def at(day: date, hm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hm, "%H:%M").time(), IST)


def check(name, kind, when):
    subject = {"kind": kind, "at": when.isoformat(), "event_type": "IDEA"}
    return risk_gate.CHECKS[name](subject, {}, CONFIG, CONFIG["idea_gate"])


def test_t874_the_opening_window_is_retired():
    assert "opening_window" in risk_gate.REMOVED_CHECKS
    assert "opening_window" not in CONFIG["idea_gate"]["checks"]["OPTION"]
    assert "session_rules" not in CONFIG   # T-2122: the null window is deleted
    assert alert_budget.load_config()["opening_quiet_minutes"] == 0       # no quiet window tied to the removed rule


def test_t874_option_last_entry_is_the_sourced_spot_freeze_of_each_era():
    cas, pre = date(2026, 10, 16), date(2026, 7, 1)
    assert check("last_entry_time", "OPTION", at(cas, "15:00"))["status"] == "PASS"   # old: FAIL (owner's 14:45)
    assert check("last_entry_time", "OPTION", at(cas, "15:16"))["status"] == "FAIL"
    assert check("last_entry_time", "OPTION", at(pre, "15:25"))["status"] == "PASS"   # pre-CAS: index closed 15:30


def test_t874_stock_cutoff_is_the_cas_continuous_close():
    cas = date(2026, 10, 16)
    assert check("last_entry_time", "EQUITY", at(cas, "15:10"))["status"] == "PASS"   # old: FAIL (15-min margin)
    assert check("last_entry_time", "EQUITY", at(cas, "15:16"))["status"] == "FAIL"
