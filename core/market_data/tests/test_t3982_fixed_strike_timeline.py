"""T-3982 (live 17 Nov 2026, FINNIFTY 10:24-10:28: put OI 228,600 / 270,720 / 229,800 / 268,560 while the nearest
strike flipped 28,200 / 28,250): the OI timeline summed each snapshot's recorded window (ATM +-20 strikes), which moves
with the price. Now one fixed strike set per day. SIMULATED chains, no Kite.

Fails on the old code: the old points carried the header totals of the moving window, so two snapshots with identical
per-strike open interest but the nearest strike one step apart gave different totals.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from market_data import snapshots
from market_data.snapshots import SnapshotStore

DAY = "2026-11-17"
EXPIRY = "2026-11-24"
OPEN = datetime.fromisoformat(f"{DAY}T09:15:00+05:30")
STEP = 50.0


def oi_at(k: float) -> int:
    return int(100_000 + (k % 1000) * 7)          # the same OI per strike in every snapshot


def chain(atm: float) -> dict:
    """The recorded window: ATM +-20 strikes, header totals over that window (as chain.py builds them)."""
    ks = [atm + STEP * i for i in range(-20, 21)]
    side = lambda k: {"lastPrice": 10.0, "bidprice": 9.0, "askPrice": 11.0, "openInterest": oi_at(k),
                      "changeinOpenInterest": 0, "totalTradedVolume": 1.0, "impliedVolatility": 12.0}
    total = sum(oi_at(k) for k in ks)
    return {"symbol": "FINNIFTY", "expiry": EXPIRY, "source": "KITE_LIVE", "spot_price": atm, "atm_strike": atm,
            "timestamp": None, "pcr": 1.0, "total_ce_oi": total, "total_pe_oi": total,
            "strikes": [{"strikePrice": k, "CE": side(k), "PE": side(k)} for k in ks]}


def test_a_moving_nearest_strike_does_not_move_the_total(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    for minute, atm in enumerate((28200.0, 28250.0, 28200.0, 28250.0, 28300.0)):
        store.save_chain(OPEN + timedelta(minutes=minute), chain(atm))
    line = store.timeline("FINNIFTY", DAY, EXPIRY)
    assert len(line) == 5
    assert len({p["pe_oi"] for p in line}) == 1 and len({p["ce_oi"] for p in line}) == 1
    fixed = [28200.0 + STEP * i for i in range(-snapshots.TIMELINE_FIXED_STEPS, snapshots.TIMELINE_FIXED_STEPS + 1)]
    assert line[0]["pe_oi"] == sum(oi_at(k) for k in fixed)
    assert (line[0]["sum_low"], line[0]["sum_high"], line[0]["sum_strikes"]) == (fixed[0], fixed[-1], len(fixed))
    assert line[0]["pcr"] == 1.0


def test_a_minute_missing_a_strike_of_the_set_has_no_total(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    store.save_chain(OPEN, chain(28200.0))
    store.save_chain(OPEN + timedelta(minutes=1), chain(28200.0 + STEP * 15))   # the set's low end left the window
    line = store.timeline("FINNIFTY", DAY, EXPIRY)
    assert line[0]["pe_oi"] is not None
    assert line[1]["pe_oi"] is None and line[1]["ce_oi"] is None and line[1]["pcr"] is None


def test_a_new_minute_appended_to_a_held_line_sums_the_same_set(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    store.save_chain(OPEN, chain(28200.0))
    first = store.timeline("FINNIFTY", DAY, EXPIRY)
    store.save_chain(OPEN + timedelta(minutes=1), chain(28250.0))
    after = store.timeline("FINNIFTY", DAY, EXPIRY)
    assert len(after) == 2 and after[1]["pe_oi"] == first[0]["pe_oi"]
    assert after == SnapshotStore(tmp_path / "s.db").timeline("FINNIFTY", DAY, EXPIRY)
