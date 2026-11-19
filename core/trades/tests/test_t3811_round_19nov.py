"""T-3811 reopened (live check 19 Nov 2026, 08:26-08:40 IST), the two served parts:

* the Carry check card of 18 Nov still listed "US EIA Weekly Petroleum Status Report" (due 18 Nov 21:00 IST) as an
  event "before the next open" on the morning of 19 Nov, while Portfolio risk said "NIFTY: No scheduled event". A stored
  read is now served with the events still ahead, by Portfolio risk's own rule (shared.contracts.event_risk.context:
  an event counts until its day has ended), and says how many of the read's events have passed;
* Account A's Portfolio risk said "margin now not read (primary: ...)": the account is named by its served name.

Fixed clocks, fixed reads; no Kite, no network."""
from __future__ import annotations

from datetime import datetime

from shared.contracts.session_date import IST
from trades import carry_check as cc
from trades import portfolio_stress as ps

EIA = {"name": "US EIA Weekly Petroleum Status Report", "date": "2026-11-18", "time": "21:00",
       "line": "US EIA Weekly Petroleum Status Report 18 Nov 21:00 IST"}
RBI = {"name": "RBI MPC policy decision", "date": "2026-11-19", "time": "10:00", "line": "RBI MPC policy decision 19 Nov 10:00 IST"}
PART = {"state": "MEASURED", "as_of": "2026-11-18T14:45:00+05:30", "events": [EIA],
        "text": "Events before the next open: US EIA Weekly Petroleum Status Report 18 Nov 21:00 IST"}


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=IST)


def test_an_event_that_has_passed_is_no_longer_before_the_next_open():
    served = cc.still_ahead(PART, at(19, 8, 26))                              # the next morning, before the open
    assert served["events"] == [] and served["passed"] == 1                   # old: the EIA report still listed
    assert served["text"] == "Events before the next open: none still ahead (1 listed at the read has passed)"
    assert served["state"] == "MEASURED" and served["as_of"] == PART["as_of"]  # the read's own time stays


def test_the_same_evening_the_event_still_counts_as_in_portfolio_risk():
    """One rule with Portfolio risk: an event counts until its own day has ended, so at 22:00 on 18 Nov both list it."""
    assert cc.still_ahead(PART, at(18, 22, 0)) is PART
    assert cc.still_ahead(PART, at(18, 15, 0)) is PART


def test_events_still_ahead_stay_and_the_passed_ones_are_counted():
    served = cc.still_ahead({**PART, "events": [EIA, RBI]}, at(19, 8, 26))
    assert [e["name"] for e in served["events"]] == ["RBI MPC policy decision"] and served["passed"] == 1
    assert served["text"] == ("Events before the next open: RBI MPC policy decision 19 Nov 10:00 IST "
                              "(1 listed at the read has passed)")
    unread = {"state": "UNAVAILABLE", "events": [], "text": "Events before the next open: not read (x)"}
    assert cc.still_ahead(unread, at(19, 8, 26)) is unread                     # nothing listed: nothing changed


def test_an_account_whose_margin_is_not_read_is_named_by_its_name_not_its_id():
    margins = {"primary": {"state": "not_read", "reason": "Kite is not logged in", "account": {"id": "primary", "label": "Account A"}}}
    out = ps.margin_after(margins, None)
    assert out["now"] is None and out["now_reason"] == "Account A: Kite is not logged in"   # old: "primary: Kite is ..."
    assert "primary" not in out["now_reason"]
