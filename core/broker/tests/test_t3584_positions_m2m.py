"""T-3584 (owner 14 Nov 2026: Kite's own numbers instead of our sums), broker side: positions rows carry Kite's own
``m2m`` (https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-11-14: "Mark to market returns (computed based on
the last close and the last traded price)"); missing = None, 0 = 0. Fails on the old code: no ``m2m`` key. No Kite."""
from __future__ import annotations

from src.services import broker_positions as bp


def test_positions_carry_kite_m2m_and_never_invent_it():
    row = {"tradingsymbol": "SIMA", "exchange": "NSE", "quantity": 0, "m2m": -125.5}
    assert bp.normalise_position(row, None)["m2m"] == -125.5            # old code: no m2m key at all
    assert bp.normalise_position({**row, "m2m": 0}, None)["m2m"] == 0.0  # a flat row is a real 0
    assert bp.normalise_position({"tradingsymbol": "SIMA", "exchange": "NSE"}, None)["m2m"] is None
