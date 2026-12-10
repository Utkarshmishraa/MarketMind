"""Workstream A7 (review C, 17 Nov 2026): no feature is dated after the decision it fed, in the lane replay and in the
second opinion's facts. The helper (shared.contracts.known_before) finds a later value anywhere in a body; the lane
replay counts its decisions' leaks in the manifest; the second opinion's backfill turns a later fact block into UNKNOWN.

Fixed times and bodies; no store, no Kite.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest

from shared.contracts.known_before import LookAhead, assert_known_before, leaks

AT = datetime.fromisoformat("2026-11-16T10:15:05+05:30")


def test_the_helper_finds_every_later_value_at_any_depth_and_skips_plans():
    body = {"quote": {"quote_at": "2026-11-16T10:15:00+05:30", "depth": [{"at": "2026-11-16T10:16:00+05:30"}]},
            "news": {"as_of": "2026-11-17"}, "time_exit": {"at": "2026-11-16T15:15:00+05:30"},
            "price": 101.5, "words": "2026 was a year", "when": datetime(2026, 11, 16, 4, 0)}   # naive: not judged
    found = leaks(body, AT, skip=("time_exit",))
    assert found == ["quote.depth.0.at: 2026-11-16T10:16:00+05:30", "news.as_of: 2026-11-17"]
    assert leaks({"day": date(2026, 11, 16), "t": "2026-11-16T04:45:05+00:00"}, AT) == []   # same day / same instant
    with pytest.raises(LookAhead):
        assert_known_before(body, AT)


def test_the_lane_audit_names_a_decision_fed_by_a_later_quote():
    from backtest.sandbox.lane_pass import lookahead
    row = {"symbol": "NIFTY", "family": "X", "fired_at": AT.isoformat(), "bar_close_at": "2026-11-16T10:15:00+05:30",
           "quote": {"quote_at": "2026-11-16T10:15:00+05:30"}, "check": {"facts": {"expiry": "2026-11-25"}},
           "time_exit": {"at": "2026-11-16T15:15:00+05:30"}}
    assert lookahead([row]) == []                                   # the expiry and the planned exit are terms, not features
    late = {**row, "quote": {"quote_at": "2026-11-16T10:15:30+05:30"}}
    assert lookahead([late]) == ["NIFTY X at 2026-11-16T10:15:05+05:30: quote.quote_at: 2026-11-16T10:15:30+05:30"]
