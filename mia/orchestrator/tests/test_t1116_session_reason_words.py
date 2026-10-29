"""T-1116 (live 29 Oct): the approval's market-session reason is plain words with that day's hours from the session
schedule: no segment code ('FO', 'CM_CAS'), no 'continuous session', no typed time."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import market_schedule
from orchestrator.ideas import risk_gate

IST = timezone(timedelta(hours=5, minutes=30))
SCHED = market_schedule.load()


def _reason(kind: str, hh: int, mm: int) -> dict:
    now = datetime(2026, 10, 29, hh, mm, tzinfo=IST)
    return risk_gate._market_session({"kind": kind}, {"now": now, "schedule": SCHED}, {}, {})


def _hours(segment: str) -> str:
    w = SCHED.window(datetime(2026, 10, 29).date(), segment)
    return f"{w[0]:%H:%M} to {w[1]:%H:%M} IST"


def test_option_approval_inside_the_session_reads_plain_words_with_the_schedule_hours():
    check = _reason("OPTION", 10, 27)
    assert check["status"] == "PASS"
    assert check["reason"] == f"approval at 10:27 IST while F&O trading is open (Thu 29 Oct: {_hours('FO')}, session schedule)"


def test_outside_the_session_and_cash_market_words():
    after = _reason("OPTION", 23, 0)
    assert after["status"] == "FAIL"
    assert after["reason"].startswith("approval at 23:00 IST outside the hours when F&O trading is open")
    cash = _reason("EQUITY", 10, 0)
    assert "cash-market trading is open" in cash["reason"] and _hours("CM_CAS") in cash["reason"]
    for check in (after, cash):
        assert not re.search(r"\bFO\b|CM_CAS|continuous session", check["reason"])
