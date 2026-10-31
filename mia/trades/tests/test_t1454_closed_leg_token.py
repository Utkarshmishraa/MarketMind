"""T-1454: a closed leg on the Tracker's read API carries its Kite instrument token, so the after-close archive can
fetch the bars of what the owner traded (read API only, never the database file)."""
from __future__ import annotations

from datetime import date

from test_personal_net_and_analytics import _closed_pos, _store, tracker  # noqa: F401 - pytest fixture


def test_a_closed_leg_carries_its_instrument_token(tracker):  # noqa: F811
    _store(tracker, _closed_pos("leg", instrument_token=12345678))
    item = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    assert item["instrument_token"] == 12345678 and item["exchange"] and item["kind"] == "OPTION"
