"""SIMULATED snapshots and minute bars — tests of the T-183 training-data archive. No network, no live data."""
import gzip
import hashlib
import json
from datetime import datetime, timedelta

import pytest

from market_data import archive
from market_data.options import IST
from market_data.snapshots import SnapshotStore

DAY = "2026-10-05"          # Monday session
AFTER_CLOSE = datetime(2026, 10, 5, 16, 0, tzinfo=IST)


def chain(symbol, spot):
    side = lambda k: {"lastPrice": 10.0 + k % 7, "bidprice": 9.5, "askPrice": 10.5, "openInterest": 1000 + k,
                      "changeinOpenInterest": 5, "totalTradedVolume": 50.0, "impliedVolatility": 12.5}
    return {"symbol": symbol, "expiry": "2026-10-06", "source": "SIMULATED", "timestamp": None, "spot_price": spot,
            "atm_strike": 22400.0, "pcr": 0.9, "pcr_atm_5": 1.1, "max_pain": 22400.0, "total_ce_oi": 5000,
            "total_pe_oi": 4500, "strikes": [{"strikePrice": 22300.0 + 50 * k, "CE": side(k), "PE": side(k + 1)}
                                             for k in range(5)]}


def record(store, day, minutes=3, symbols=("NIFTY", "BANKNIFTY")):
    start = datetime.fromisoformat(f"{day}T09:15:00+05:30")
    for m in range(minutes):
        t = start + timedelta(minutes=m)
        for s in symbols:
            store.save_chain(t, chain(s, 22400 + m))
        store.save_indices(t, {"source": "SIMULATED", "indices": [{"symbol": "NIFTY 50", "last": 22400 + m,
                                                                   "change": 1.0, "percent_change": 0.01}]})


def write_bars(folder, symbol, days):
    path = folder / "minute" / f"{symbol.replace(' ', '_')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    candles = [[f"{d}T09:{15 + i:02d}:00+0530", 1, 2, 0.5, 1.5, 10] for d in days for i in range(3)]
    path.write_text(json.dumps({"symbol": symbol, "kind": "INDEX", "instrument_token": 1, "interval": "minute",
                                "from": min(days), "to": max(days), "source": "SIMULATED", "candles": candles}),
                    encoding="utf-8")
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("INSIGHT_DATA_CACHE", str(tmp_path / "data"))
    monkeypatch.delenv("MIA_ARCHIVE_DIR", raising=False)
    monkeypatch.setenv("MIA_MINUTE_HISTORY_DIR", str(tmp_path / "bars"))
    monkeypatch.delenv("INSIGHT_ARCHIVE_REQUIRED", raising=False)
    monkeypatch.setenv("MIA_ARCHIVE_OUTBOX", str(tmp_path / "outbox"))   # T-3028: the external-drive receipts
    store = archive.default_store()
    return store, tmp_path


def mirrored(tmp_path, day):
    """T-3028: the day's Kite archive on D: with its external-drive receipt (test_t3028_hot_window.mirrored_day)."""
    from market_data.tests.test_t3028_hot_window import mirrored_day
    mirrored_day(tmp_path / "outbox", day, {"oi_chain": 6, "index_snapshots": 3})


def test_archive_day_writes_verifiable_manifest_and_is_idempotent(env):
    store, tmp = env
    record(store, DAY)
    result = archive.archive_day(DAY, now=AFTER_CLOSE)
    assert result["status"] == "archived" and result["snapshots"] == {"NIFTY": 3, "BANKNIFTY": 3}
    folder = tmp / "data" / "archive" / DAY                     # default: <INSIGHT_DATA_CACHE>/archive
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["counts"]["chain_rows"] == {"NIFTY": 30, "BANKNIFTY": 30}
    assert manifest["counts"]["index_snapshots"] == 3
    assert manifest["files"]["chain_rows"]["rows"] == 60
    for info in manifest["files"].values():
        assert hashlib.sha256((folder / info["file"]).read_bytes()).hexdigest() == info["sha256"]
    first = (folder / "chain_rows.jsonl.gz").read_bytes()
    assert archive.archive_day(DAY, now=AFTER_CLOSE)["status"] == "skipped"
    assert (folder / "chain_rows.jsonl.gz").read_bytes() == first
    rows = [json.loads(line) for line in gzip.open(folder / "chain_rows.jsonl.gz", "rt")]
    assert {"snapshot_id", "symbol", "captured_at", "strike", "side", "oi"} <= set(rows[0])


def test_open_session_and_empty_day_are_not_archived(env):
    store, _ = env
    record(store, DAY)
    assert archive.archive_day(DAY, now=datetime(2026, 10, 5, 15, 35, tzinfo=IST))["status"] == "refused"
    assert archive.pending_days(now=datetime(2026, 10, 5, 15, 35, tzinfo=IST)) == []
    assert archive.pending_days(now=AFTER_CLOSE) == [DAY]
    assert archive.archive_day("2026-10-01", now=AFTER_CLOSE)["status"] == "empty"
    assert archive.archived_days() == []


def test_minute_bars_copied_for_the_day_only_and_originals_untouched(env):
    store, tmp = env
    record(store, DAY)
    src = write_bars(tmp / "bars", "NIFTY 50", ["2026-10-01", DAY])
    before = src.read_bytes()
    archive.archive_day(DAY, now=AFTER_CLOSE)
    assert src.read_bytes() == before
    manifest = archive.read_manifest(DAY)
    assert manifest["counts"]["minute_bars"]["symbols"] == {"NIFTY 50": 3}
    assert manifest["counts"]["minute_bars"]["source_files"]["NIFTY_50.json"]["sha256"] == hashlib.sha256(before).hexdigest()
    lines = [json.loads(line) for line in gzip.open(tmp / "data" / "archive" / DAY / "minute_bars.jsonl.gz", "rt")]
    assert all(c[0].startswith(DAY) for c in lines[0]["candles"]) and len(lines[0]["candles"]) == 3


def test_bars_fetched_after_the_archive_are_added_later(env):
    store, tmp = env
    record(store, DAY)
    assert archive.archive_day(DAY, now=AFTER_CLOSE)["status"] == "archived"
    assert "minute_bars" not in archive.read_manifest(DAY)["files"]
    write_bars(tmp / "bars", "NIFTY 50", [DAY])
    assert archive.pending_days(now=AFTER_CLOSE) == [DAY]
    assert archive.archive_day(DAY, now=AFTER_CLOSE)["status"] == "updated"
    assert archive.verify_day(DAY)[0] and archive.pending_days(now=AFTER_CLOSE) == []


def test_tampered_archive_fails_verification_and_is_not_overwritten(env):
    store, tmp = env
    record(store, DAY)
    archive.archive_day(DAY, now=AFTER_CLOSE)
    target = tmp / "data" / "archive" / DAY / "index_snapshots.jsonl.gz"
    target.write_bytes(b"corrupt")
    ok, problems = archive.verify_day(DAY)
    assert not ok and "index_snapshots: checksum mismatch" in problems
    assert archive.archive_day(DAY, now=AFTER_CLOSE)["status"] == "failed"
    assert target.read_bytes() == b"corrupt"


def test_prune_never_deletes_a_day_without_a_verified_archive(env, monkeypatch):
    store, tmp = env
    monkeypatch.setenv("INSIGHT_SNAPSHOT_DAYS", "7")
    record(store, "2026-09-21")
    record(store, "2026-09-22")
    record(store, DAY)
    archive.archive_day("2026-09-21", now=AFTER_CLOSE)
    mirrored(tmp, "2026-09-21")
    mirrored(tmp, "2026-09-22")                                    # E: copy present, market-data archive missing
    deleted = store.prune(datetime(2026, 10, 5, 9, 0, tzinfo=IST))
    assert deleted == 6                                            # 2026-09-21 only (2 symbols x 3 minutes)
    assert store.summary("2026-09-21")["symbols"] == {}
    assert store.summary("2026-09-22")["symbols"]["NIFTY"]["snapshots"] == 3   # unarchived: kept
    assert store.summary(DAY)["symbols"]["NIFTY"]["snapshots"] == 3            # within the retention window


def test_prune_keeps_a_day_with_more_rows_than_its_archive(env, monkeypatch):
    store, _ = env
    monkeypatch.setenv("INSIGHT_SNAPSHOT_DAYS", "7")
    record(store, "2026-09-22", minutes=2)
    archive.archive_day("2026-09-22", now=AFTER_CLOSE)
    record(store, "2026-09-22", minutes=3)                         # a minute recorded after the archive
    assert "3 stored snapshots but 2 archived" in archive.prune_blocker(store, "2026-09-22")
    assert store.prune(AFTER_CLOSE) == 0


def test_prune_without_archive_requirement(env, monkeypatch):
    store, tmp = env
    monkeypatch.setenv("INSIGHT_SNAPSHOT_DAYS", "7")
    monkeypatch.setenv("INSIGHT_ARCHIVE_REQUIRED", "off")
    record(store, "2026-09-22")
    assert store.prune(AFTER_CLOSE) == 0                           # T-3028: never without the external-drive copy
    mirrored(tmp, "2026-09-22")
    assert store.prune(AFTER_CLOSE) == 6


def test_restore_round_trips_into_an_empty_database(env, tmp_path):
    store, _ = env
    record(store, DAY)
    archive.archive_day(DAY, now=AFTER_CLOSE)
    target = SnapshotStore(tmp_path / "restored.db")
    out = archive.restore_day(DAY, target)
    assert out["added"] == {"chain_snapshots": 6, "chain_rows": 60, "index_snapshots": 3}
    assert target.timeline("NIFTY", DAY) == store.timeline("NIFTY", DAY)
    assert archive.restore_day(DAY, target)["added"]["chain_snapshots"] == 0     # idempotent


def test_listing_reports_sizes_and_estimate(env, monkeypatch):
    store, _ = env
    monkeypatch.setenv("MIA_ARCHIVE_UNTIL", "2026-10-09")
    record(store, DAY)
    archive.archive_day(DAY, now=AFTER_CLOSE)
    info = archive.listing(now=AFTER_CLOSE)
    assert [d["date"] for d in info["days"]] == [DAY] and info["total_bytes"] > 0
    assert info["sessions_left"] == 4                              # 6-9 Oct, today already completed
    assert info["estimated_more_bytes"] == int(info["avg_bytes_per_session"] * 4)


def test_cli_pending_list_and_verify(env, monkeypatch, capsys):
    import shared.observability.client as client
    events = []
    monkeypatch.setattr(client, "configure", lambda service: type("T", (), {"close": lambda self: None})())
    monkeypatch.setattr(archive, "is_completed", lambda day, now=None: True)
    monkeypatch.setattr(archive, "_event", lambda event, level=None, **f: events.append(event))
    store, _ = env
    record(store, DAY)
    assert archive.main(["--pending"]) == 0
    assert archive.main(["--date", DAY]) == 0
    assert archive.main(["--verify"]) == 0
    assert archive.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert f"{DAY}: archived" in out and f"{DAY}: skipped" in out and "1/1 verified" in out and "Estimate:" in out
    assert "insight_archive_written" in events and "insight_archive_run" in events
