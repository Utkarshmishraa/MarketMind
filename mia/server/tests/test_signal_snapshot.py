import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import src.services.ticker_intelligence_service as tis


def _make_snapshot_row(age_seconds: float) -> dict:
    from datetime import datetime, timezone

    analyzed_at = (
        datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    # wind back the timestamp by age_seconds
    from datetime import timedelta

    analyzed_at = (
        (datetime.now(timezone.utc) - timedelta(seconds=age_seconds))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    snapshot = {"signal": "BUY", "confidence": 0.82, "ltp": 14.66}
    return {"snapshot": json.dumps(snapshot), "analyzed_at": analyzed_at}


def test_fresh_snapshot_returned_without_recomputing(monkeypatch, tmp_path):
    """If a snapshot was persisted < 5 minutes ago, scan_single_ticker must return
    it immediately and never call the heavy fetch worker."""
    from datetime import datetime, timedelta, timezone

    row_data = _make_snapshot_row(age_seconds=60)  # 1 minute old — well within TTL
    snapshot_payload = json.loads(row_data["snapshot"])

    def _fake_db_connect(path, timeout=5):
        import contextlib, sqlite3

        db = sqlite3.connect(":memory:")
        db.execute(
            "CREATE TABLE ticker_universe (symbol TEXT, last_snapshot TEXT, last_analyzed_at TEXT, exchange TEXT)"
        )
        db.execute(
            "INSERT INTO ticker_universe VALUES (?, ?, ?, ?)",
            ("SMITH", row_data["snapshot"], row_data["analyzed_at"], "BSE"),
        )
        db.commit()
        return contextlib.closing(db)

    monkeypatch.setattr(tis, "_db_initialized", True)
    monkeypatch.setattr(tis, "connect_db", _fake_db_connect)
    monkeypatch.setattr(tis, "_db_path", lambda: ":memory:")

    worker_called = []

    def _fake_worker(*a, **kw):
        worker_called.append(True)
        return {}

    monkeypatch.setattr(tis, "_fetch_technical_worker", _fake_worker, raising=False)

    result = tis.scan_single_ticker("SMITH")

    assert result["signal"] == "BUY"
    assert result["confidence"] == 0.82
    assert result["_fromCache"] is True
    assert result["_snapshotAge"] <= 65
    assert not worker_called, "Heavy fetch worker must NOT be called when snapshot is fresh"


def test_stale_snapshot_triggers_fresh_computation(monkeypatch, tmp_path):
    """If the snapshot is > 5 minutes old, scan_single_ticker must proceed to fresh
    computation rather than serving the stale value."""

    row_data = _make_snapshot_row(age_seconds=400)  # over 5-minute TTL

    def _fake_db_connect(path, timeout=5):
        import contextlib, sqlite3

        db = sqlite3.connect(":memory:")
        db.execute(
            "CREATE TABLE ticker_universe (symbol TEXT, last_snapshot TEXT, last_analyzed_at TEXT, exchange TEXT)"
        )
        db.execute(
            "INSERT INTO ticker_universe VALUES (?, ?, ?, ?)",
            ("SMITH", row_data["snapshot"], row_data["analyzed_at"], "BSE"),
        )
        db.commit()
        return contextlib.closing(db)

    monkeypatch.setattr(tis, "_db_initialized", True)
    monkeypatch.setattr(tis, "connect_db", _fake_db_connect)
    monkeypatch.setattr(tis, "_db_path", lambda: ":memory:")

    def _fake_worker(sym, exchange="NSE"):
        # Return empty so that the stale result is not served as _fromCache
        return {}

    monkeypatch.setattr(tis, "_fetch_technical_worker", _fake_worker)
    # in session (prices can move): G2 keeps a snapshot made on final bars valid off-market, so pin the session state
    # instead of reading the wall clock (this test failed on a Saturday run)
    from src.services import market_state_service
    monkeypatch.setattr(market_state_service, "settled_since", lambda *a, **k: None)

    result = tis.scan_single_ticker("SMITH")

    # Result should NOT carry _fromCache when snapshot was stale
    assert not result.get("_fromCache"), "Stale snapshot must not be returned as cached"


def test_force_flag_bypasses_fresh_snapshot(monkeypatch):
    """Even if a fresh snapshot exists, force=True must bypass it."""

    row_data = _make_snapshot_row(age_seconds=10)  # very fresh

    def _fake_db_connect(path, timeout=5):
        import contextlib, sqlite3

        db = sqlite3.connect(":memory:")
        db.execute(
            "CREATE TABLE ticker_universe (symbol TEXT, last_snapshot TEXT, last_analyzed_at TEXT, exchange TEXT)"
        )
        db.execute(
            "INSERT INTO ticker_universe VALUES (?, ?, ?, ?)",
            ("SMITH", row_data["snapshot"], row_data["analyzed_at"], "BSE"),
        )
        db.commit()
        return contextlib.closing(db)

    monkeypatch.setattr(tis, "_db_initialized", True)
    monkeypatch.setattr(tis, "connect_db", _fake_db_connect)
    monkeypatch.setattr(tis, "_db_path", lambda: ":memory:")

    worker_called = []

    def _fake_worker(sym, exchange="NSE"):
        worker_called.append(True)
        return {}

    monkeypatch.setattr(tis, "_fetch_technical_worker", _fake_worker)

    result = tis.scan_single_ticker("SMITH", force=True)

    # Worker must have been called because force=True skipped the snapshot
    assert worker_called, "force=True must invoke the fetch worker, not return from cache"
    assert not result.get("_fromCache"), "force=True must not return from cache"
