"""T-3023: the backtest jobs read another service's store through its owner, never the file.

The session-options job and the nightly Kite archive read the option chains from market-data's verified nightly
archive (shared.contracts.snapshot_archive), the archive and the raw capture retention read the account rows from the
trades API (trades.day_archive through shared.contracts.tracker_day_read), DailyContext and the risk.yaml reader live in
shared. Each reader fails closed: an unverified archive or a trades answer that cannot be read is UNAVAILABLE with its
reason, never an empty day. Each test fails on the code before the change."""
from __future__ import annotations

import ast
import csv
import gzip
import hashlib
import json
import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

CORE = Path(__file__).resolve().parents[2]
DAY = "2026-10-16"


def _imports(rel: str) -> set[str]:
    tree = ast.parse((CORE / rel).read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
    return out


def write_chain_archive(root: Path, day: str, tables: dict[str, list[dict]]) -> Path:
    """A day folder as market_data.archive writes it: gzip JSON lines per table and a manifest with checksums."""
    folder = root / day
    folder.mkdir(parents=True)
    files = {}
    for table in ("chain_snapshots", "chain_rows", "index_snapshots"):
        path = folder / f"{table}.jsonl.gz"
        with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            for rec in tables.get(table, []):
                gz.write(json.dumps(rec, sort_keys=True).encode() + b"\n")
        files[table] = {"file": path.name, "rows": len(tables.get(table, [])), "bytes": path.stat().st_size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (folder / "manifest.json").write_text(json.dumps({"date": day, "files": files}), encoding="utf-8")
    return folder


def _listing(state: Path) -> None:
    with gzip.open(state / f"instruments-NFO-{DAY}.csv.gz", "wt", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["instrument_token", "tradingsymbol", "name", "expiry", "strike", "instrument_type"])
        token = 1
        for strike in range(22000, 24050, 50):
            for kind in ("CE", "PE"):
                w.writerow([token, f"NIFTY26O20{strike}{kind}", "NIFTY", "2026-10-20", strike, kind])
                token += 1


SNAPSHOTS = [{"snapshot_id": 1, "captured_at": "2026-10-16T15:30:00+05:30", "symbol": "NIFTY", "expiry": "2026-10-27", "atm": 23000},
             {"snapshot_id": 2, "captured_at": "2026-10-16T15:39:00+05:30", "symbol": "NIFTY", "expiry": "2026-10-20", "atm": 23150}]


# ── option chains: market-data's verified archive ────────────────────────────────────────────────────────────────
def test_the_index_chains_are_read_from_market_datas_verified_archive_not_its_store(tmp_path):
    from backtest.tools import fetch_session_options as tool
    from shared.contracts.snapshot_archive import SnapshotArchiveUnavailable
    state, archive = tmp_path / "state", tmp_path / "archive"
    state.mkdir()
    _listing(state)
    write_chain_archive(archive, DAY, {"chain_snapshots": SNAPSHOTS})
    found = tool.index_chain_contracts(date(2026, 10, 16), state, width=10, archive=archive)
    assert len(found) == 42 and {c["expiry"] for c in found.values()} == {"2026-10-20"}
    strikes = sorted({c["strike"] for c in found.values()})
    assert (strikes[0], strikes[-1]) == (22650, 23650)            # 23150 +- 10 steps of 50
    with pytest.raises(SnapshotArchiveUnavailable, match="no option-chain archive"):   # not archived: unknown, never {}
        tool.index_chain_contracts(date(2026, 10, 16), state, archive=tmp_path / "elsewhere")
    gz = archive / DAY / "chain_snapshots.jsonl.gz"
    gz.write_bytes(gz.read_bytes()[:-3] + b"xyz")
    with pytest.raises(SnapshotArchiveUnavailable, match="checksum mismatch"):
        tool.index_chain_contracts(date(2026, 10, 16), state, archive=archive)


def test_an_unverified_chain_archive_fails_the_session_options_job():
    from backtest.tools import fetch_session_options as tool
    summary = {"contracts": 3, "index_chain": 0, "written": 3, "already": 0, "empty": 0, "failed": 0,
               "index_chain_unavailable": "no option-chain archive for 2026-10-16"}
    code, line = tool.verdict(summary)
    assert code == 1 and "UNAVAILABLE" in line and "no option-chain archive" in line


def test_the_kite_archive_copies_the_chain_archive_and_marks_an_unverified_one(tmp_path, monkeypatch):
    from backtest.tools import kite_archive
    rows = [{"snapshot_id": 2, "symbol": "NIFTY", "captured_at": "2026-10-16T15:39:00+05:30", "strike": 23150.0,
             "side": "CE", "ltp": 101.5, "oi": 10}]
    write_chain_archive(tmp_path / "archive", DAY, {"chain_snapshots": SNAPSHOTS, "chain_rows": rows})
    monkeypatch.setattr(kite_archive, "CHAIN_ARCHIVE", tmp_path / "archive")
    frame = kite_archive._chain_archive(DAY, "chain_rows")
    assert frame.to_dict("records") == rows                      # every archived column as stored (no date parsing)
    assert kite_archive._chain_archive(DAY, "index_snapshots") is None            # archived, no rows
    reason = kite_archive._chain_archive("2026-10-15", "chain_snapshots")
    manifest = kite_archive.write_day("2026-10-15", tmp_path / "box", data={"oi_chain": reason, "bars_1m": None})
    entry = next(f for f in manifest["files"] if f["dataset"] == "oi_chain")
    assert entry["missing"] and "no option-chain archive" in entry["unavailable"]


def test_no_backtest_file_names_the_chain_or_tracker_store():
    for rel in ("backtest/tools/fetch_session_options.py", "backtest/tools/kite_archive.py",
                "backtest/tools/raw_retention.py"):
        text = (CORE / rel).read_text(encoding="utf-8")
        assert "snapshots.db" not in text and "tracker.sqlite3" not in text and "import sqlite3" not in text, rel


# ── account rows: the trades API ──────────────────────────────────────────────────────────────────────────────────
@pytest.fixture()
def tracker(tmp_path, monkeypatch):
    """The trades day-archive route on a small tracker store, as an httpx client (FastAPI TestClient)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from trades.personal_routes import personal_router
    from trades.storage import TradeRepository
    db = tmp_path / "store.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE personal_positions (id TEXT, position_key TEXT, payload TEXT, opened_at TEXT, "
                     "first_seen TEXT, closed_at TEXT)")
        conn.executemany("INSERT INTO personal_positions VALUES (?,?,?,?,?,?)", [
            ("P1", "NFO:NIFTY26O2023150CE", json.dumps({"tradingsymbol": "NIFTY26O2023150CE"}), "2026-10-16T09:20:00",
             None, None),
            ("P2", "NSE:INFY", "{}", "2026-10-10T10:00:00", None, "2026-10-14T10:00:00")])   # closed before the day
        conn.execute("CREATE TABLE broker_orders (order_id TEXT, session TEXT)")
        conn.execute("INSERT INTO broker_orders VALUES ('O1', ?)", (DAY,))
        conn.execute("CREATE TABLE broker_order_events (order_id TEXT, status TEXT)")
        conn.execute("CREATE TABLE personal_events (at TEXT, kind TEXT)")
    app = FastAPI()
    app.include_router(personal_router(SimpleNamespace(repo=TradeRepository(db))))
    monkeypatch.setenv("TRADE_TRACKER_URL", "http://testserver")
    with TestClient(app) as client:
        yield client


def test_the_account_rows_come_from_the_trades_api(tracker, monkeypatch):
    from backtest.tools import kite_archive
    from shared.contracts import tracker_day_read
    rows = kite_archive.tracker_day(DAY, tracker)
    assert [r["id"] for r in rows["account_positions"]] == ["P1"]
    assert rows["account_position_advice"] is None                  # a store from before that table: null, not []
    assert rows["account_orders"] == [{"order_id": "O1", "session": DAY}] and rows["account_order_events"] == []
    monkeypatch.setattr(kite_archive, "tracker_day", lambda day, client=None: rows)
    data = kite_archive._account_rows(DAY)
    assert data["account_orders"]["order_id"].tolist() == ["O1"] and data["account_order_events"] is None
    assert "positions_held" not in data                               # the retention read is not archived


def test_an_unreadable_trades_answer_is_unavailable_never_an_empty_account_day(monkeypatch):
    from backtest.tools import kite_archive
    from shared.contracts import tracker_day_read
    with pytest.raises(tracker_day_read.TrackerDayUnavailable):
        tracker_day_read.check({"day": DAY, "datasets": {"account_positions": []}}, DAY)   # datasets missing
    with pytest.raises(tracker_day_read.TrackerDayUnavailable):
        tracker_day_read.check({"day": "2026-10-15", "datasets": {}}, DAY)               # another day
    monkeypatch.setenv("TRADE_TRACKER_URL", "")
    data = kite_archive._account_rows(DAY)
    assert set(data) == set(tracker_day_read.ARCHIVE_DATASETS)
    assert all(isinstance(v, str) and "not configured" in v for v in data.values())


def test_the_raw_retention_keeps_the_positions_held_that_day_from_the_trades_api(tracker, monkeypatch):
    from backtest.tools import raw_retention
    assert raw_retention.position_symbols(date(2026, 10, 16), tracker) == {"NFO", "NIFTY26O2023150CE"}
    monkeypatch.setenv("TRADE_TRACKER_URL", "")
    assert raw_retention.position_symbols(date(2026, 10, 16)) is None     # unknown: the day stays whole


# ── shared types and readers ──────────────────────────────────────────────────────────────────────────────────────
def test_daily_context_and_the_risk_yaml_reader_live_in_shared():
    from shared.contracts import daily_context, risk_rules
    from ideas.ideas import equity, risk_gate
    assert equity.DailyContext is daily_context.DailyContext                       # the ideas engine builds it
    assert not hasattr(risk_gate, "load_config") and not hasattr(risk_gate, "RISK_CONFIG")
    config, version = risk_rules.load_config()
    assert "idea_gate" in config and version
    for rel in ("backtest/selection/features.py", "backtest/core/certify.py"):
        assert not [m for m in _imports(rel) if m == "ideas" or m.startswith("ideas.")], rel
