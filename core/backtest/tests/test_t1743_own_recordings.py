"""T-1743 (docs/designs/backtest-data-freshness.md 1.4 / 2.4 / P6): our own session recordings (the signal engine's
1-minute bars and ticks, the option quote tapes) are not the Kite bar definition (1.4-3.9 % of bars differ, highs and
lows are missed, ~20 symbols are never recorded). They may appear only on labelled screens (Day Review, Replay day:
Codex's UI lane), never in the backtest cache, its statistics, the gate or a certification. And on an expiry day the
contracts of open ideas must be in the evening archive: Kite keeps no history of an expired contract, so if neither
Kite's bars nor our quotes / ticks hold them, that session is lost for good (INCIDENT).

Fixture data only; no Kite, no network, no orders."""
from __future__ import annotations

import json
import re

from backtest.core import load_config

OWN_RECORDINGS = re.compile(r"market_minds|live_sessions|bars_1m|ticks|quotes?_tape|_quotes\.ndjson|insight-data|"
                            r"snapshots\.db")


def test_no_backtest_input_is_an_own_recording():
    data = load_config()["data"]
    patterns = [p for paths in (data.get("existing") or {}).values() for p in paths]
    patterns += [str(p) for p in (data.get("evening_fill") or {}).values()]
    assert patterns and not [p for p in patterns if OWN_RECORDINGS.search(p)]


def test_the_backtest_code_never_opens_an_own_recording():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "core"
    for name in ("data.py", "engine.py", "stats.py", "incremental.py", "certify.py", "gate_store.py", "cli.py"):
        text = (root / name).read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        literals = re.findall(r"[\"']([^\"'\n]*)[\"']", code)
        assert not [s for s in literals if re.search(r"market_minds|live_sessions|_quotes\.ndjson", s)], name


# ── expiring contracts of open ideas in the evening archive ─────────────────────────────────────────────────────

def _frames():
    import pandas as pd
    return {"options_1m": pd.DataFrame([{"symbol": "NIFTY26OCT27000CE", "ts": "2026-10-27T09:15:00+0530"}]),
            "quotes_tape": pd.DataFrame([{"file": "desk_quotes", "r": "x", "q": {"tradingsymbol": "NIFTY26OCT26500PE"}}]),
            "ticks": None}


def test_each_expiring_contract_is_found_in_kite_bars_quotes_or_ticks():
    from backtest.tools import kite_archive
    expiring = {s: {"tradingsymbol": s} for s in ("NIFTY26OCT27000CE", "NIFTY26OCT26500PE", "NIFTY26OCT27500CE")}
    check = kite_archive.expiring_check(expiring, _frames())
    assert check["expected"] == 3 and check["missing"] == ["NIFTY26OCT27500CE"]
    assert check["present_in"]["NIFTY26OCT27000CE"] == ["options_1m"]
    assert check["present_in"]["NIFTY26OCT26500PE"] == ["quotes_tape"]


def test_the_manifest_records_the_check_and_the_job_fails_when_one_is_lost(tmp_path, monkeypatch):
    from shared.contracts import batch_result as batch_result
    from backtest.tools import kite_archive
    manifest = kite_archive.write_day("2026-10-27", tmp_path / "box", data=_frames(),
                                      expiring={"NIFTY26OCT27500CE": {"tradingsymbol": "NIFTY26OCT27500CE"}})
    assert manifest["expiring_contracts"]["missing"] == ["NIFTY26OCT27500CE"]
    out = tmp_path / "result.json"
    monkeypatch.setenv(batch_result.ENV, str(out))
    monkeypatch.setattr(kite_archive, "expiring_idea_contracts", lambda day, db=None: {"X": {}})
    monkeypatch.setattr(kite_archive, "write_day", lambda day, outbox, expiring=None, expiring_unavailable=None: {
        "files": [{"dataset": "bars_1m", "rows": 5}], "core_ok": True,
        "expiring_contracts": {"status": "OK", "expected": 1, "missing": ["X"], "present_in": {"X": []}}})
    # INCIDENT with its own exit code: a lost expired contract cannot be recovered, so no transient retry (old: 1)
    code = kite_archive.main(["--date", "2026-10-27", "--outbox", str(tmp_path / "box")])
    assert code == kite_archive.EXIT_UNRECOVERABLE != 1
    assert "expiring contracts of open ideas not archived" in json.loads(out.read_text())["detail"]


def _stored(db, ideas):
    """The ideas store's stored rows in small (ideas + idea_events): what the shared stored-row reader reads (T-3022)."""
    import sqlite3
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE ideas (idea_id TEXT PRIMARY KEY, opened_session TEXT, entry_at TEXT, payload_json TEXT)")
        conn.execute("CREATE TABLE idea_events (idea_id TEXT, at TEXT, void_reason TEXT)")
        for n, idea in enumerate(ideas):
            idea = {**idea, "idea_id": f"i{n}"}
            conn.execute("INSERT INTO ideas VALUES (?,?,?,?)",
                         (idea["idea_id"], idea["opened_session"], idea["last_at"], json.dumps(idea)))
            conn.execute("INSERT INTO idea_events VALUES (?,?,NULL)", (idea["idea_id"], idea["last_at"]))
            # a voided later event is not the idea's last (the ideas read model skips voided events)
            conn.execute("INSERT INTO idea_events VALUES (?,?,'void')", (idea["idea_id"], "2026-12-31T10:00:00+00:00"))


def _idea(opened, expiry, status, last_at, symbol):
    return {"opened_session": opened, "status": status, "last_at": last_at,
            "contract": {"tradingsymbol": symbol, "expiry": expiry, "instrument_token": 1}}


def test_only_contracts_expiring_that_day_of_ideas_open_on_it(tmp_path):
    from backtest.tools import kite_archive
    db = tmp_path / "orchestrator.sqlite3"
    _stored(db, [_idea("2026-10-27", "2026-10-27", "CLOSED", "2026-10-27T09:40:00+00:00", "OPENED_TODAY"),
                 _idea("2026-10-23", "2026-10-27", "ACTIVE", "2026-10-26T10:00:00+00:00", "STILL_OPEN"),
                 _idea("2026-10-23", "2026-10-27", "CLOSED", "2026-10-26T10:00:00+00:00", "ENDED_BEFORE"),
                 _idea("2026-10-23", "2026-11-03", "ACTIVE", "2026-10-26T10:00:00+00:00", "NEXT_WEEK"),
                 _idea("2026-10-20", "2026-10-27", "EXPIRED", "2026-10-27T10:00:00+00:00", "ENDED_ON_EXPIRY")])
    found = kite_archive.expiring_idea_contracts("2026-10-27", db)
    assert sorted(found) == ["ENDED_ON_EXPIRY", "OPENED_TODAY", "STILL_OPEN"]
    contracts, why = kite_archive.expiring_for_day("2026-10-27", tmp_path / "missing.sqlite3")
    assert contracts is None and "not found" in why          # old: {} (a silent "none expiring")


def test_an_unreadable_idea_database_still_writes_the_day_and_says_unavailable(tmp_path, monkeypatch):
    """Batch 2 review (24 Oct): expiring_idea_contracts ran unwrapped before write_day, so a locked / old-schema idea
    database raised and the day's Parquet archive was never written."""
    import sqlite3
    from shared.contracts import batch_result as batch_result
    from backtest.tools import kite_archive

    def locked(day, db=None):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(kite_archive, "expiring_idea_contracts", locked)
    monkeypatch.setattr(kite_archive, "collect", lambda day: _frames())
    out = tmp_path / "result.json"
    monkeypatch.setenv(batch_result.ENV, str(out))
    code = kite_archive.main(["--date", "2026-10-27", "--outbox", str(tmp_path / "box")])
    folder = tmp_path / "box" / "date=2026-10-27"
    assert (folder / "options_1m.parquet").exists()                                  # old: nothing was written
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["expiring_contracts"]["status"] == "UNAVAILABLE"
    assert "database is locked" in manifest["expiring_contracts"]["reason"]
    assert code == 1 and "could not be checked" in json.loads(out.read_text())["detail"]   # a lock may clear: retried


def test_a_missing_idea_database_is_unavailable_not_ok(tmp_path):
    from backtest.tools import kite_archive
    contracts, why = kite_archive.expiring_for_day("2026-10-27", tmp_path / "nope.sqlite3")
    manifest = kite_archive.write_day("2026-10-27", tmp_path / "box", data=_frames(), expiring=contracts,
                                      expiring_unavailable=why)
    assert manifest["expiring_contracts"]["status"] == "UNAVAILABLE"            # old: expected 0, missing [] = OK
