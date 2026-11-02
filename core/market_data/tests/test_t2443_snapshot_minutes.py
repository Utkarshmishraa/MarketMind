"""T-2443: the recorder's day summary says how many session MINUTES each dataset holds. Before, it counted chain
snapshots only, and the recorder stores the two nearest expiries every minute, so 'snapshots' was about twice the
minutes captured and the index strip had no count at all. The daily reliability numbers (decisions'
GET /api/ideas/operations/reliability) read these through GET /api/snapshots/status. Temporary database, no Kite."""
from datetime import datetime, timedelta

from market_data.options import IST
from market_data.snapshots import SnapshotStore


def test_summary_counts_distinct_minutes_per_symbol_and_for_the_index_strip(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    start = datetime(2026, 10, 29, 9, 15, tzinfo=IST)
    with store.connect() as conn:
        for m in range(3):                                   # 3 minutes x 2 expiries
            for expiry in ("2026-11-03", "2026-11-10"):
                conn.execute("INSERT INTO chain_snapshots (captured_at, symbol, expiry, source) VALUES (?,?,?,?)",
                             ((start + timedelta(minutes=m)).isoformat(), "NIFTY", expiry, "KITE_LIVE"))
    for m in range(4):
        store.save_indices(start + timedelta(minutes=m), {"indices": [{"symbol": "NIFTY 50"}, {"symbol": "NIFTY BANK"}]})
    out = store.summary("2026-10-29")
    assert out["symbols"]["NIFTY"]["snapshots"] == 6 and out["symbols"]["NIFTY"]["minutes"] == 3
    assert out["index_minutes"] == 4
