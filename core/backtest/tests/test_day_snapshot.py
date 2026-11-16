"""T-1386: the day snapshot copies exactly the session's LIVE rows (IST session dates across UTC / +05:30 stamps, test
rows and other days left out), writes a manifest whose gaps say DATA_GAP, and never changes a source file (bytes and
mtime, the live WAL included); it also runs inside the sandbox guard (read-only attach only)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from backtest.sandbox import day_snapshot

CORE = Path(__file__).resolve().parents[2]
D = "2026-10-22"
CE = "NIFTY26OCT22700CE"

ORCH_SCHEMA = """
CREATE TABLE ideas (idea_id TEXT PRIMARY KEY, mode TEXT, symbol TEXT, opened_session TEXT, payload_json TEXT);
CREATE TABLE idea_events (event_id TEXT PRIMARY KEY, idea_id TEXT, mode TEXT, type TEXT, at TEXT, code_commit TEXT);
CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT, test INTEGER, title TEXT);
CREATE TABLE idea_notify_log (event_id TEXT, idea_id TEXT, mode TEXT, session TEXT, shown INTEGER);
CREATE TABLE alerts (alert_id TEXT PRIMARY KEY, session TEXT, test INTEGER, kind TEXT);
CREATE TABLE alert_events (id INTEGER PRIMARY KEY, alert_id TEXT, at TEXT, action TEXT);
CREATE TABLE idea_outcomes (idea_id TEXT, mode TEXT, session TEXT, tradingsymbol TEXT, realised_r REAL);
CREATE TABLE config_snapshots (snapshot_id INTEGER PRIMARY KEY, session_date TEXT, captured_at TEXT, sha256 TEXT,
                               kind TEXT, files_json TEXT, config_id TEXT, code_commit TEXT, env_json TEXT);
"""
LEDGER_SCHEMA = """
CREATE TABLE paper_ledger (idea_id TEXT, session TEXT, provenance TEXT, tradingsymbol TEXT, net_r REAL);
CREATE TABLE paper_ledger_runs (session TEXT, built_at TEXT, tape_status TEXT);
CREATE TABLE alert_review_tags (session TEXT, idea_id TEXT, tag TEXT);
CREATE TABLE alert_review_runs (session TEXT, built_at TEXT);
"""
TRACKER_SCHEMA = """
CREATE TABLE personal_positions (id TEXT PRIMARY KEY, status TEXT, opened_at TEXT, first_seen TEXT, closed_at TEXT);
CREATE TABLE personal_events (event_id TEXT, position_id TEXT, at TEXT);
CREATE TABLE personal_trade_advice (position_id TEXT, version INTEGER, advice_json TEXT);
CREATE TABLE broker_orders (order_id TEXT PRIMARY KEY, session TEXT, tradingsymbol TEXT);
CREATE TABLE broker_order_events (order_id TEXT, seq INTEGER, at TEXT);
"""


def _db(path: Path, schema: str, rows: dict) -> sqlite3.Connection:
    """A WAL store left OPEN with its rows only in the -wal file (as the live stores are while the stack runs)."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.executescript(schema)
    for table, values in rows.items():
        for row in values:
            conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", row)
    conn.commit()
    return conn


def _state(folder: Path) -> dict:
    return {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(folder.iterdir()) if not p.name.endswith("-shm")}


@pytest.fixture()
def fixture_day(tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    orch = live / "decisions.sqlite3"
    tracker = tmp_path / "tracker-ro" / "personal.sqlite3"
    tracker.parent.mkdir()
    keep = [
        _db(orch, ORCH_SCHEMA, {
            "ideas": [("A", "LIVE", "NIFTY", D, "{}"), ("B", "LIVE", "ABB", "2026-10-21", "{}"),
                      ("C", "LIVE", "ABB", "2026-10-21", "{}"), ("T", "TEST", "NIFTY", D, "{}")],
            "idea_events": [("e1", "A", "LIVE", "NEW_IDEA", f"{D}T09:20:00+05:30", "abc1234"),
                            ("e2", "B", "LIVE", "STOP_HIT", "2026-10-21T23:00:00+00:00", "abc1234"),  # 04:30 IST on D
                            ("e3", "C", "LIVE", "NEW_IDEA", "2026-10-21T10:00:00+05:30", "abc1234"),
                            ("e4", "A", "LIVE", "EXPIRED", f"{D}T20:00:00+00:00", "abc1234"),          # next IST day
                            ("e5", "T", "TEST", "NEW_IDEA", f"{D}T09:30:00+05:30", "abc1234")],
            "notification_inbox": [("n1", f"{D}T04:00:00+00:00", 0, "live"), ("n2", f"{D}T04:00:00+00:00", 1, "test"),
                                   ("n3", "2026-10-21T04:00:00+00:00", 0, "old")],
            "idea_notify_log": [("e1", "A", "LIVE", D, 1), ("e3", "C", "LIVE", "2026-10-21", 1)],
            "alerts": [("al1", D, 0, "IDEA"), ("al2", D, 1, "IDEA"), ("al3", "2026-10-21", 0, "IDEA")],
            "alert_events": [(1, "al1", f"{D}T04:00:00+00:00", "FIRED"), (2, "al2", f"{D}T04:00:00+00:00", "FIRED"),
                             (3, "al3", "2026-10-21T04:00:00+00:00", "FIRED")],
            "idea_outcomes": [("A", "LIVE", D, CE, 1.2), ("C", "LIVE", "2026-10-21", "ABB", -1.0)],
            "config_snapshots": [(1, "2026-10-21", "2026-10-21T03:30:00+00:00", "s", "BASELINE", "[]", "cfg21",
                                  "dcb18e0b", "{}")],
        }),
        _db(day_snapshot.ledger_path(orch), LEDGER_SCHEMA, {
            "paper_ledger": [("A", D, "LIVE", CE, 0.9), ("A", D, "REPLAY", CE, 0.5), ("C", "2026-10-21", "LIVE", "ABB", -1)],
            "paper_ledger_runs": [(D, f"{D}T11:00:00+00:00", "UNAVAILABLE")],
            "alert_review_tags": [(D, "A", "LATE_ENTRY"), ("2026-10-21", "C", "CHASED")],
            "alert_review_runs": [(D, f"{D}T11:00:00+00:00")],
        }),
        _db(tracker, TRACKER_SCHEMA, {
            "personal_positions": [("p1", "CLOSED", f"{D}T04:00:00+00:00", f"{D}T04:00:01+00:00", f"{D}T05:00:00+00:00"),
                                   ("p2", "CLOSED", "2026-10-20T04:00:00+00:00", None, "2026-10-21T05:00:00+00:00"),
                                   ("p3", "OPEN", "2026-10-20T04:00:00+00:00", None, None)],
            "personal_trade_advice": [("p1", 1, "{}"), ("p1", 2, "{}"), ("p2", 1, "{}"), ("p3", 1, "{}")],
            "personal_events": [("pe1", "p1", f"{D}T04:00:00+00:00"), ("pe2", "p2", "2026-10-21T05:00:00+00:00")],
            "broker_orders": [("o1", D, CE), ("o2", "2026-10-21", CE)],
            "broker_order_events": [("o1", 1, f"{D}T09:31:00+05:30"), ("o2", 1, "2026-10-21T09:31:00+05:30")],
        }),
    ]
    data = tmp_path / "replay-data"
    minute = data / "minute_history" / "minute"
    minute.mkdir(parents=True)
    candles = [[f"{D}T09:{m:02d}:00+0530", 1, 2, 0.5, 1.5, 10] for m in range(15, 60)] + \
              [[f"{D}T15:29:00+0530", 1, 2, 0.5, 1.5, 10], ["2026-10-21T09:15:00+0530", 1, 2, 0.5, 1.5, 10]]
    (minute / "ABB.json").write_text(json.dumps({"symbol": "ABB", "candles": candles,
                                                 "quality": {"validated_at": f"{D}T16:20:21+05:30"}}), encoding="utf-8")
    session = data / "live_sessions" / D
    session.mkdir(parents=True)
    tape = [{"r": f"{D}T09:{m:02d}:00+05:30", "q": {"tradingsymbol": CE}} for m in range(15, 60)] + \
           [{"r": f"{D}T10:{m:02d}:00+05:30", "q": {"tradingsymbol": CE}} for m in range(30, 60)]   # hole, ends 10:59
    (session / "desk_quotes.ndjson").write_text("\n".join(json.dumps(r) for r in tape) + "\nnot json\n",
                                                encoding="utf-8")
    yield {"orch": orch, "tracker": tracker, "data": data, "live": live, "out": tmp_path / "snap"}
    for conn in keep:
        conn.close()


def _rows(snapshot: Path, table: str, column: str) -> list:
    with sqlite3.connect(f"{snapshot.resolve().as_uri()}?mode=ro", uri=True) as conn:
        return sorted(r[0] for r in conn.execute(f"SELECT {column} FROM {table}"))


AFTER_CLOSE = datetime(2026, 10, 23, 2, 0, tzinfo=timezone.utc)


def test_day_snapshot_copies_only_the_sessions_live_rows(fixture_day):
    m = day_snapshot.snapshot_day(date.fromisoformat(D), fixture_day["out"], fixture_day["orch"],
                                  tracker_db=fixture_day["tracker"], data_dir=fixture_day["data"], now=AFTER_CLOSE)
    snap = fixture_day["out"] / "live_day.sqlite3"
    assert _rows(snap, "ideas", "idea_id") == ["A", "B"]                       # C: other day, T: TEST mode
    assert _rows(snap, "idea_events", "event_id") == ["e1", "e2"]              # UTC stamp 04:30 IST is the session
    assert _rows(snap, "notification_inbox", "event_id") == ["n1"]
    assert _rows(snap, "idea_notify_log", "event_id") == ["e1"]
    assert _rows(snap, "alerts", "alert_id") == ["al1"]
    assert _rows(snap, "alert_events", "alert_id") == ["al1"]
    assert _rows(snap, "idea_outcomes", "idea_id") == ["A"]
    assert _rows(snap, "paper_ledger", "provenance") == ["LIVE"]
    assert _rows(snap, "alert_review_tags", "tag") == ["LATE_ENTRY"]
    assert _rows(snap, "tracker_personal_positions", "id") == ["p1", "p3"]     # alive during the session
    assert _rows(snap, "tracker_personal_trade_advice", "position_id") == ["p1", "p1", "p3"]   # T-1828: their advice
    assert _rows(snap, "tracker_broker_orders", "order_id") == ["o1"]
    assert _rows(snap, "tracker_broker_order_events", "order_id") == ["o1"]
    assert _rows(snap, "config_snapshots", "config_id") == ["cfg21"]           # the config in force, said as a gap
    assert m["tables"]["ideas"] == 2 and m["tables"]["tracker_personal_events"] == 1
    with sqlite3.connect(snap) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"   # one file, opens mode=ro
    on_disk = json.loads((fixture_day["out"] / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(m))


def test_day_snapshot_manifest_reports_coverage_and_gaps(fixture_day):
    m = day_snapshot.snapshot_day(date.fromisoformat(D), fixture_day["out"], fixture_day["orch"],
                                  tracker_db=fixture_day["tracker"], data_dir=fixture_day["data"], now=AFTER_CLOSE)
    codes = {g["code"] for g in m["gaps"]}
    assert m["status"] == "DATA_GAP" and m["label"].startswith("LIVE RECORD")
    assert m["calendar"]["state"] == "OPEN"
    assert m["bars"]["minute"]["symbols"] == 1 and m["bars"]["minute"]["bars"] == 46   # not the 21 Oct bar
    assert m["bars"]["minute"]["first"] == f"{D}T09:15:00+0530" and m["bars"]["minute"]["last"] == f"{D}T15:29:00+0530"
    tape = m["quote_tape"]["desk_quotes.ndjson"]
    assert tape["lines"] == 75 and tape["contracts"] == 1 and tape["bad_lines"] == 1
    assert tape["first"] == f"{D}T09:15:00+05:30" and tape["last"] == f"{D}T10:59:00+05:30"
    assert tape["holes"] == [[f"{D}T09:59:00+05:30", f"{D}T10:30:00+05:30"]]
    assert m["option_contracts"]["live_used"] == 1 and m["option_contracts"]["live_used_without_bars"] == [CE]
    assert m["option_contracts"]["live_used_without_bars_or_tape"] == []
    assert {"BARS_MISSING", "QUOTE_TAPE_HOLE", "QUOTE_TAPE_EARLY_END", "QUOTE_TAPE_BAD_LINES", "OPTION_BARS_MISSING",
            "CONFIG_SNAPSHOT_NOT_ON_DAY"} <= codes
    assert "QUOTE_TAPE_LATE_START" not in codes and "SESSION_NOT_CLOSED" not in codes
    assert m["config"]["snapshots"][0]["code_commit"] == "dcb18e0b" and m["config"]["event_code_commits"] == ["abc1234"]
    assert "CLEAR" not in json.dumps(m)


def test_no_data_folder_says_only_that_nothing_was_checked(fixture_day, tmp_path):
    """T-3186: DATA_DIR_UNSET came with a false "OPTION_BARS_MISSING, 93 of 93": nothing had looked for the bars."""
    m = day_snapshot.snapshot_day(date.fromisoformat(D), tmp_path / "nodata", fixture_day["orch"],
                                  tracker_db=fixture_day["tracker"], data_dir=None, now=AFTER_CLOSE)
    codes = {g["code"] for g in m["gaps"]}
    assert "DATA_DIR_UNSET" in codes
    assert not codes & {"OPTION_BARS_MISSING", "OPTION_CONTRACT_UNCOVERED"}


def test_day_snapshot_says_partial_before_the_close_and_missing_stores(fixture_day, tmp_path):
    m = day_snapshot.snapshot_day(date.fromisoformat(D), tmp_path / "early", fixture_day["orch"],
                                  tracker_db=tmp_path / "absent.sqlite3", data_dir=fixture_day["data"],
                                  now=datetime(2026, 10, 22, 6, 0, tzinfo=timezone.utc))
    codes = {g["code"] for g in m["gaps"]}
    assert {"SESSION_NOT_CLOSED", "TRACKER_STORE_UNAVAILABLE"} <= codes
    assert m["tables"]["tracker_broker_orders"] is None                         # unknown, not zero
    # no quote tape at all on a trading day is its own gap
    empty = tmp_path / "empty-data"
    (empty / "live_sessions" / D).mkdir(parents=True)
    m2 = day_snapshot.snapshot_day(date.fromisoformat(D), tmp_path / "notape", fixture_day["orch"],
                                   tracker_db=fixture_day["tracker"], data_dir=empty, now=AFTER_CLOSE)
    assert "QUOTE_TAPE_MISSING" in {g["code"] for g in m2["gaps"]}


def test_day_snapshot_leaves_every_source_file_unchanged(fixture_day):
    before = (_state(fixture_day["live"]), _state(fixture_day["tracker"].parent), _state(fixture_day["data"] / "live_sessions" / D))
    assert any(name.endswith("-wal") and os.path.getsize(fixture_day["live"] / name) for name in before[0])   # rows in WAL
    day_snapshot.snapshot_day(date.fromisoformat(D), fixture_day["out"], fixture_day["orch"],
                              tracker_db=fixture_day["tracker"], data_dir=fixture_day["data"], now=AFTER_CLOSE)
    after = (_state(fixture_day["live"]), _state(fixture_day["tracker"].parent), _state(fixture_day["data"] / "live_sessions" / D))
    assert after == before


def test_day_snapshot_cli_needs_a_store_and_writes_under_live_sessions(fixture_day, monkeypatch, capsys):
    monkeypatch.delenv("ORCHESTRATOR_DB_PATH", raising=False)
    with pytest.raises(SystemExit):
        day_snapshot.main(["--session", D, "--out", str(fixture_day["out"])])
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(fixture_day["orch"]))
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(fixture_day["data"]))
    assert day_snapshot.main(["--session", D, "--tracker-db", str(fixture_day["tracker"])]) == 0
    assert (fixture_day["data"] / "live_sessions" / D / "live_day.sqlite3").is_file()
    assert json.loads(capsys.readouterr().out)["session"] == D


def test_day_snapshot_runs_inside_the_sandbox_guard(fixture_day):
    """Inside the guard (writes only to the output dir, sources attachable only read-only) the snapshot still works."""
    out = fixture_day["out"]
    sources = [fixture_day["orch"], day_snapshot.ledger_path(fixture_day["orch"]), fixture_day["tracker"]]
    child = textwrap.dedent("""
        import json, sys
        from datetime import date, datetime, timezone
        from pathlib import Path
        from backtest.sandbox import guard, day_snapshot
        out, orch, ledger, tracker, data = (Path(p) for p in sys.argv[1:6])
        guard.install(out, [orch, ledger, tracker])
        m = day_snapshot.snapshot_day(date(2026, 10, 22), out, orch, ledger, tracker, data,
                                      now=datetime(2026, 10, 23, 2, 0, tzinfo=timezone.utc))
        print(json.dumps({"ideas": m["tables"]["ideas"], "violations": guard.violations()}))
    """)
    proc = subprocess.run([sys.executable, "-c", child, str(out), *map(str, sources), str(fixture_day["data"])],
                          cwd=CORE, env={**os.environ, "PYTHONPATH": str(CORE)}, capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result == {"ideas": 2, "violations": []}
