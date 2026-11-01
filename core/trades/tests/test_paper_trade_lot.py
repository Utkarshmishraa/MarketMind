"""Follow-up of T-1192 / T-146: the old paper_trades store never invents a lot. Old code: TradeRepository.log_trade
stored ``trade.get("lot_size", 25)``, a stale NIFTY lot (65 since the Jan 2026 contracts, NSE/FAOP/70616), when a
caller sent none. Temp database; no Kite, no network."""
from __future__ import annotations

import pytest

from trades.storage import TradeRepository


@pytest.mark.parametrize("lot", [None, 0, -65, True, "65", 65.0])
def test_a_paper_trade_without_a_real_lot_is_refused(tmp_path, lot):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    trade = {"id": "t1", "instrument": "NIFTY", "state": "OPEN"}
    if lot is not None:
        trade["lot_size"] = lot
    with pytest.raises(ValueError, match="lot_size"):
        repo.log_trade(trade)
    with repo.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM paper_trades").fetchone()[0] == 0


def test_the_lot_sent_is_the_lot_stored(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    repo.log_trade({"id": "t1", "instrument": "NIFTY", "state": "OPEN", "lot_size": 65})
    with repo.connect() as conn:
        assert conn.execute("SELECT lot_size FROM paper_trades WHERE id='t1'").fetchone()[0] == 65
