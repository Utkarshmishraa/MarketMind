"""T-3356 (P0, board review 12 Nov 2026): the Desk put both protective puts of the owner's hedged pairs (long future +
long put) in the act band as "At stop", and the stop check warned on them. The Tracker now marks a protection leg
(``hedge.role`` PROTECTION, trades.hedges); the Desk's position row and its stop-approaching check honour it.
Fails on the old code: the put through its premium stop was "At stop" and STOP_APPROACHING fired on it.
Every value is SIMULATED (shaped on the 12 Nov 13:10 IST live read); no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timezone

from ideas import desk_view
from ideas.alerts import facts

T0 = datetime(2026, 11, 12, 7, 40, tzinfo=timezone.utc)   # 13:10 IST, SIMULATED
CFG = {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03, "clear_margin": 0.0}}
HEDGE = {"group": "hedge:BANKNIFTY:LONG", "role": "PROTECTION", "label": "BANKNIFTY hedged pair"}


def _put(**over) -> dict:
    row = {"position_id": "bpe", "key": "bpe", "name": "BANKNIFTY JAN 60000 PE", "side": "BUY", "avg_price": 1526.4,
           "ltp": 852.0, "stop": 1441.55, "current_stop": 1441.55, "targets": [1900.0], "quote_age_seconds": 2,
           "pnl": -23584.0}
    return {**row, **over}


def test_a_protection_leg_through_its_premium_stop_is_not_at_stop_on_the_desk():
    assert desk_view.position_row(_put(), T0.isoformat())["status"] == "At stop"       # alone: the stop alarm stands
    row = desk_view.position_row(_put(hedge=HEDGE), T0.isoformat())
    assert row["status"] != "At stop" and row["band"] != desk_view.ACT
    assert desk_view._positions({"active": [_put(hedge=HEDGE)], "as_of": T0.isoformat()}) == []


def test_no_stop_approaching_warning_on_a_protection_leg():
    near = _put(ltp=1460.0)                                                           # 18.45 above its stop
    assert [f.kind for f in facts.derived([near], T0, CFG)] == ["STOP_APPROACHING"]
    assert "STOP_APPROACHING" not in [f.kind for f in facts.derived([{**near, "hedge": HEDGE}], T0, CFG)]
