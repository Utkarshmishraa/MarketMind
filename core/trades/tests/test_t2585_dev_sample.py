"""T-2585: the local copy's Trades pages show a few closed SIMULATED trades, built by the Tracker's own leg code and
read back through the closed-trades read the page uses; every row says SIMULATED; real rows are never touched.

Old code: no sample existed (trades.dev_sample missing), so a fresh clone's Trades pages were empty."""
from __future__ import annotations

from datetime import date, datetime, timezone

from trades import dev_sample
from trades.personal_trades import PersonalTracker
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)


def test_sample_trades_are_closed_simulated_and_read_like_real_legs(tmp_path):
    db = tmp_path / "tracker.sqlite3"
    assert dev_sample.seed(db, NOW) == 3
    tracker = PersonalTracker(TradeRepository(db))
    body = tracker.closed_trades(date(2026, 10, 23), date(2026, 10, 23))
    items = body["items"]
    assert len(items) == 3
    for item in items:
        assert item["name"].endswith("(SIMULATED)") and item["tradingsymbol"].endswith("(SIMULATED)")
        assert item["exit_at"].startswith("2026-10-23")
    first = next(i for i in items if i["name"].startswith("NIFTY 25000 CE"))
    assert first["entry_price"] == 112.0 and first["exit_price"] == 131.5 and first["quantity"] == 75
    assert first["gross_pnl"] == (131.5 - 112.0) * 75 and first["net_pnl"] is not None   # the real per-leg contract
    assert tracker.closed_trades(date(2026, 11, 1), date(2026, 11, 1))["items"] == []      # nothing today: never live


def test_a_file_with_trades_is_left_alone_and_only_the_dev_stack_may_run_it(tmp_path, capsys):
    db = tmp_path / "tracker.sqlite3"
    assert dev_sample.seed(db, NOW) == 3
    assert dev_sample.seed(db, NOW) == 0                     # second start: kept, never doubled
    assert dev_sample.main(["--db", str(tmp_path / "other.sqlite3")]) == 2
    assert "refused" in capsys.readouterr().out and not (tmp_path / "other.sqlite3").exists()
