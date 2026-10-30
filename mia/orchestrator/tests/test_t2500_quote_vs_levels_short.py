"""T-2500 item 3: the approval live-price check (risk_gate._quote_vs_levels) judges a short card (sold option: stop above
the entry, targets below) with the same rules as a long one; before it assumed a long position, so every short was
refused. Missing data and a stop on the wrong side still fail closed. Fixed clock, mocked quote."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from orchestrator.ideas import risk_gate

NOW = datetime(2026, 11, 2, 10, 30, tzinfo=timezone.utc)
CFG = {"max_entry_drift_percent": 10, "max_quote_age_seconds": 60}
LONG = {"event_type": "IDEA", "side": "BUY", "entry": 100.0, "stop": 90.0, "targets": [110.0, 120.0]}
SHORT = {"event_type": "IDEA", "side": "SELL", "entry": 100.0, "stop": 110.0, "targets": [90.0, 80.0]}


def check(subject, ltp, **ctx):
    quote = {"ltp": ltp, "as_of": NOW.isoformat()} if ltp is not None else None
    context = {"quote_required": True, "now": NOW, "approval_quote": CFG, "quote": quote, **ctx}
    return risk_gate._quote_vs_levels(subject, context, {}, {})


@pytest.mark.parametrize("subject,ltp,status", [
    (LONG, 101.0, "PASS"), (LONG, 90.0, "FAIL"), (LONG, 120.0, "FAIL"), (LONG, 111.0, "FAIL"),   # 11% drift
    (SHORT, 99.0, "PASS"),       # was FAIL (refused): a sold option inside its card levels
    (SHORT, 110.0, "FAIL"),      # at the stop: void
    (SHORT, 115.0, "FAIL"),      # beyond the stop
    (SHORT, 80.0, "FAIL"),       # at T2: the move is over
    (SHORT, 88.0, "FAIL"),       # 12% drift
    (SHORT, 105.0, "PASS"),      # against the position but short of the stop and inside the drift limit
])
def test_long_and_short_cards_are_judged_by_their_side(subject, ltp, status):
    assert check(subject, ltp)["status"] == status


def test_a_short_card_without_a_side_is_read_from_its_stop():
    no_side = {k: v for k, v in SHORT.items() if k != "side"}
    assert check(no_side, 99.0)["status"] == "PASS" and check(no_side, 111.0)["status"] == "FAIL"


def test_a_short_with_one_target_uses_the_furthest_one():
    one = {**SHORT, "targets": [95.0]}
    assert check(one, 96.0)["status"] == "PASS" and check(one, 95.0)["status"] == "FAIL"


def test_the_failure_words_name_the_short_direction():
    assert "at or above the stop" in check(SHORT, 112.0)["reason"]


def test_missing_data_and_a_stop_on_the_wrong_side_still_fail_closed():
    assert check(SHORT, None)["status"] == "UNAVAILABLE"
    assert check({**SHORT, "stop": 95.0}, 99.0)["status"] == "UNAVAILABLE"   # short with its stop below the entry
    assert check({**LONG, "stop": 105.0}, 101.0)["status"] == "UNAVAILABLE"   # long with its stop above the entry
    assert check({**SHORT, "targets": []}, 99.0)["status"] == "UNAVAILABLE"
    assert check(SHORT, 99.0, approval_quote={"max_quote_age_seconds": 60})["status"] == "UNAVAILABLE"   # no drift limit
