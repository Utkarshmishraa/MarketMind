"""T-512 (re-review 9 Oct, D-01): trade R from the AVERAGE entry of the position, never the first lot's price.

Live 9 Oct 09:18: NIFTY 22200 CE, 6 lots, avg 234.50, first lot 167.55, stop recorded at entry 119, LTP 239.50 showed
r_multiple_now +1.48 = (239.5 - 167.55) / (167.55 - 119) while the position was barely in profit. Trade R is
(exit or LTP - average entry) / |average entry - stop recorded at entry|, sign by side, so its sign always matches the
rupee result. A single-lot trade (average == first lot) is unchanged.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from trade_tracker import fills_basis as fb
from trade_tracker.personal_trades import IST, PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository
from replay_lab.outcomes import load_costs

COSTS = load_costs()
KEY = ("NFO", "NIFTY26O1322200CE", "NRML")


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def _fill(tid, side, qty, price, minute):
    at = datetime(2026, 10, 9, 9, 30, tzinfo=IST) + timedelta(minutes=minute)
    return {"trade_id": tid, "order_id": tid, "exchange": KEY[0], "symbol": KEY[1], "product": KEY[2], "side": side,
            "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat()}


def _closed(tracker, fills, stop, pid="c"):
    leg = fb.build_legs(fills)["|".join(KEY)][0]
    pos = {"id": pid, "position_key": "|".join(KEY), "status": "CLOSED", "first_seen": "2026-10-09T04:00:00+00:00",
           "tradingsymbol": KEY[1], "exchange": KEY[0], "product": KEY[2], "kind": "OPTION", "side": "BUY",
           "lot_size": 75, "levels": None, "levels_at_entry": {"stop": stop}, "levels_requested_at": "x"}
    PersonalTracker._close_fields(pos, leg, datetime(2026, 10, 9, 10, 0, tzinfo=IST))
    with tracker.repo.connect() as conn:
        tracker._save(conn, pos, datetime(2026, 10, 9, 10, 0, tzinfo=IST))
    return next(i for i in tracker.closed_trades(date(2026, 10, 9), date(2026, 10, 9))["items"] if i["id"] == pid)


def _open(avg, anchor, ltp, stop, qty):
    return {"id": "o", "side": "BUY", "kind": "OPTION", "tradingsymbol": KEY[1], "avg_price": avg,
            "anchor_entry": anchor, "ltp": ltp, "quantity": qty, "levels_at_entry": {"stop": stop}}


def test_open_position_with_added_lots_measures_r_from_the_average_entry(tracker):
    # live example: (239.5 - 234.5) / (234.5 - 119) = 0.0433 -> +0.04 (first-lot formula gave +1.48)
    risk = tracker._risk_now(_open(234.5, 167.55, 239.5, 119.0, 390), {"current_stop": 214.3}, COSTS)
    assert risk["r_multiple_now"] == 0.04
    assert "average entry" in risk["r_multiple_basis"] and "stop recorded at entry" in risk["r_multiple_basis"]


def test_open_position_below_the_average_has_negative_r_like_its_rupees(tracker):
    # LTP 229.20 < average 234.50: the P&L is negative, so R is too: (229.2 - 234.5) / 115.5 = -0.0459 -> -0.05
    # (first-lot formula: (229.2 - 167.55) / 48.55 = +1.27, the opposite sign)
    risk = tracker._risk_now(_open(234.5, 167.55, 229.2, 119.0, 390), {"current_stop": 214.3}, COSTS)
    assert risk["r_multiple_now"] == -0.05


def test_closed_leg_with_added_lots_has_r_with_the_sign_of_its_rupees(tracker):
    # buy 75 @ 50, add 225 @ 90 (average 80), sell 300 @ 75. FIFO gross = 25 x 75 - 15 x 225 = -1,500.
    # R = (75 - 80) / (80 - 20) = -0.0833 -> -0.08 ; first-lot formula: (75 - 50) / (50 - 20) = +0.83
    row = _closed(tracker, [_fill("a", "BUY", 75, 50.0, 0), _fill("b", "BUY", 225, 90.0, 5),
                            _fill("c", "SELL", 300, 75.0, 10)], stop=20.0)
    assert row["gross_pnl"] == -1500.0 and row["entry_price"] == 80.0
    assert row["r_multiple"] == -0.08 and row["r_gross"] == -0.08
    # net R uses the same trade risk |80 - 20| x 300 = 18,000, so it is below gross R and also negative
    assert row["net_pnl"] < row["gross_pnl"] and row["r_net"] == round(row["net_pnl"] / 18000.0, 2) < row["r_gross"]
    assert "average entry" in row["r_basis"] and "1R" not in row["r_basis"]   # T-887: no 1R wording


def test_single_lot_trade_r_is_unchanged(tracker):
    # one lot 75 @ 100, exit 110, stop 90: R = 10 / 10 = 1.0 by either formula
    row = _closed(tracker, [_fill("a", "BUY", 75, 100.0, 0), _fill("b", "SELL", 75, 110.0, 10)], stop=90.0)
    assert row["gross_pnl"] == 750.0 and row["r_multiple"] == 1.0
    risk = tracker._risk_now(_open(100.0, 100.0, 105.0, 90.0, 75), {"current_stop": 90.0}, COSTS)
    assert risk["r_multiple_now"] == 0.5


def test_open_position_without_an_average_falls_back_to_the_anchor(tracker):
    risk = tracker._risk_now(_open(None, 100.0, 105.0, 90.0, 75), {"current_stop": 90.0}, COSTS)
    assert risk["r_multiple_now"] == 0.5
