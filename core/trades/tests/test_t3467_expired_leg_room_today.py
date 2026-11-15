"""T-3467 (live check 13 Nov 2026 10:16, account B): yesterday's expired SENSEX 12 Nov 82600 CE (settled 0.05, no exit
fill) made /api/ideas/risk-day's realised_net, used and every loss check UNKNOWN. /risk-day reads each listed row's
``risk_inputs`` (personal_views._view), which booked the expired record with no ``today``: the "expired before today
books nothing today" rule never applied, and today's figure from no fills was unknown. Fixtures only, fixed clock."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.contracts import daily_budget
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def _expired_leg():
    # no stored fills (realised unknown), Kite still lists it the morning after its expiry
    return {"id": "b1", "position_key": "second|BFO|SENSEX26N1282600CE|NRML", "status": "OPEN", "kind": "OPTION",
            "exchange": "BFO", "tradingsymbol": "SENSEX26N1282600CE", "product": "NRML", "side": "BUY",
            "quantity": 60, "lot_size": 20, "avg_price": 15.4, "ltp": 0.05, "pnl": -921.0, "expiry": "2026-11-12",
            "account_id": "second", "first_seen": "2026-11-12T04:00:00+00:00", "carried": True}


def test_the_listed_row_of_yesterdays_expired_leg_adds_nothing_to_todays_room(tracker):
    now = datetime(2026, 11, 13, 10, 16, tzinfo=IST).astimezone(timezone.utc)
    view = tracker._view(_expired_leg(), now=now)
    inputs = view["risk_inputs"]
    # old code: OPEN-day valuation with no today -> realised_gross None, "realised P&L unknown ... (no fills)"
    assert view["expired"] is not None
    assert (inputs["status"], inputs["realised_gross"], inputs["charges"]) == ("CLOSED", 0.0, 0.0)
    facts = daily_budget.day_facts([inputs], tracker._costs())
    assert facts["realised_net"] == 0.0 and not facts["unavailable"].get("used")
