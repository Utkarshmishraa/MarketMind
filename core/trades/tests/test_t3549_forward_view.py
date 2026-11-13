"""T-3549 Part 4 (owner 14 Nov 2026: "look forward: multi-day holds, expiry and settlement windows, rolls, events
ahead"): the forward view of an open strategy, from the session calendar (shared.session), the dated settlement rules
(config/derivatives_settlement.yaml) and the official event calendar only. Fixed day, SIMULATED legs. Fails on the code
before T-3549 (no forward view: the strategy read had nothing ahead of it)."""
from __future__ import annotations

from datetime import date, datetime

from shared.contracts import forward_view

MON = date(2026, 11, 16)
SBIN_NOV = {"instrument_type": "OPTION", "option_right": "CE", "strike": 800.0, "expiry": "2026-11-23",
            "underlying": "SBIN", "transaction_side": "SELL"}
SBIN_DEC = {**SBIN_NOV, "expiry": "2026-12-29", "transaction_side": "BUY"}
NIFTY = {"instrument_type": "OPTION", "option_right": "PE", "strike": 25000.0, "expiry": "2026-11-17",
         "underlying": "NIFTY", "transaction_side": "BUY"}
EVENTS = [{"date": date(2026, 12, 4), "kind": "RBI_POLICY", "label": "RBI MPC policy decision", "symbols": [],
           "source": "https://www.rbi.org.in/x", "retrieved": "2026-11-04", "verified": True},
          {"date": date(2026, 12, 1), "kind": "RESULTS", "label": "INFY results", "symbols": ["INFY"],
           "source": "https://x", "retrieved": "2026-11-04", "verified": True},
          {"date": date(2027, 1, 5), "kind": "OTHER", "label": "after the last expiry", "symbols": [],
           "source": "https://x", "retrieved": "2026-11-04", "verified": True}]


def test_a_stock_calendar_says_its_expiries_its_delivery_window_holidays_and_official_events_ahead():
    out = forward_view.forward(MON, [SBIN_NOV, SBIN_DEC], events=EVENTS, ban=set())
    text = "\n".join(out["lines"])
    assert "Legs of Mon 23 Nov: expires in 5 sessions (Mon 23 Nov)" in text
    assert "SBIN: enters the 4-session delivery-margin window on Tue 17 Nov (physical settlement on Mon 23 Nov)" in text
    assert "Market closed Tue 24 Nov (exchange holiday)" in text and "Market closed Fri 25 Dec (exchange holiday)" in text
    assert "RBI MPC policy decision on Fri 04 Dec" in text
    assert "INFY" not in text, "an event of another stock is not this strategy's"
    assert "after the last expiry" not in text
    assert "Legs expire on 2 dates" in text
    assert out["not_covered"].startswith("Not checked here: company results")
    assert out["horizon_end"] == "2026-12-29"


def test_an_index_option_is_cash_settled_and_an_unread_ban_list_is_said_never_assumed():
    out = forward_view.forward(MON, [NIFTY], events=[])
    assert out["lines"] == ["Expires in 1 session (Tue 17 Nov)"]   # no delivery window, no ban line for an index
    stock = forward_view.forward(MON, [SBIN_NOV], events=[])
    assert forward_view.BAN_NOT_READ in stock["lines"], "None = not read: never 'not banned'"
    banned = forward_view.forward(MON, [SBIN_NOV], events=[], ban={"SBIN"})
    assert any("in today's F&O ban" in line for line in banned["lines"])


def test_the_strategies_read_carries_the_forward_view_of_open_strategies_only():
    from trades.strategies import forward_of
    now = datetime(2026, 11, 16, 10, 0, tzinfo=forward_view.shared.session.IST)
    lines = forward_of({"status": "ENTERED", "underlying": "SBIN"}, [SBIN_NOV], now)["lines"]
    assert lines[:2] == ["SBIN: enters the 4-session delivery-margin window on Tue 17 Nov (physical settlement on Mon 23 Nov)",
                         "Expires in 5 sessions (Mon 23 Nov)"]   # in date order
    assert forward_of({"status": "CLOSED"}, [SBIN_NOV], now) is None
