"""T-2500 item 1: the staged option times (earliest / latest_watch / idea_expiry) are market_schedule anchors resolved per
session, not clock literals. A normal session gives the same 09:45 / 14:30 / 15:00 as before; the 7 Dec 2026 close move
(CM_CAS 15:15 -> 15:30) and the Muhurat session shift them with the schedule; a missing value or era fails closed."""
from __future__ import annotations

from datetime import date, time

import pytest

import market_schedule
from orchestrator.ideas.params import STAGED_TIME_KEYS, load_params, staged_time
from orchestrator.ideas.staged import staged_defaults

NORMAL = date(2026, 11, 2)      # Monday, the 15:15 CM close era
AFTER_7_DEC = date(2026, 12, 8)  # CM continuous close 15:30
MUHURAT = date(2026, 11, 8)      # special session, CM continuous 14:20-15:15


def test_the_config_holds_anchors_not_clock_literals():
    staged = load_params()["staged"]
    assert all(market_schedule.is_anchor(staged[k]) for k in STAGED_TIME_KEYS)


def test_a_normal_session_resolves_to_the_old_literals():
    staged = staged_defaults()
    assert [staged_time(staged, k, NORMAL) for k in STAGED_TIME_KEYS] == [time(9, 45), time(14, 30), time(15, 0)]


def test_the_close_move_and_a_special_session_shift_the_window():
    staged = staged_defaults()
    assert [staged_time(staged, k, AFTER_7_DEC) for k in STAGED_TIME_KEYS] == [time(9, 45), time(14, 45), time(15, 15)]
    # Muhurat: the CM continuous session opens 14:20 and closes 15:15, so the open-relative time follows it
    assert staged_time(staged, "earliest", MUHURAT) == time(14, 50)
    assert staged_time(staged, "idea_expiry", MUHURAT) == time(15, 0)


def test_a_plain_hhmm_stays_a_literal_and_a_missing_value_fails_closed(monkeypatch):
    assert staged_time({"idea_expiry": "15:05"}, "idea_expiry", NORMAL) == time(15, 5)
    with pytest.raises(ValueError):
        staged_time({}, "idea_expiry", NORMAL)
    monkeypatch.setattr(market_schedule, "resolve_time", lambda *a, **k: None)   # no era covers the day
    with pytest.raises(ValueError):
        staged_time({"idea_expiry": "CM_CAS.close-15m"}, "idea_expiry", NORMAL)
