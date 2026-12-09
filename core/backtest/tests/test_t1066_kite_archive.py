"""T-1066: the nightly bar fetch merges instead of overwriting; the Kite archive writes each day's datasets with
checksums, flags suspect bars without changing prices, and fails a trading day with no core market data."""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from backtest.tools import fetch_universe, kite_archive


def test_the_nightly_fetch_keeps_older_bars_and_takes_kites_latest_for_the_same_time(tmp_path):
    path = tmp_path / "SYM.json"
    path.write_text(json.dumps({"candles": [["2026-09-25T09:15:00+0530", 1, 2, 0.5, 1.5, 10],
                                            ["2026-10-16T09:15:00+0530", 5, 6, 4, 5.5, 50]]}), encoding="utf-8")
    merged = fetch_universe.merge_candles(path, [["2026-10-16T09:15:00+0530", 5, 7, 4, 6, 60],
                                                 ["2026-10-17T09:15:00+0530", 6, 7, 5, 6.5, 70]])
    assert [c[0][:10] for c in merged] == ["2026-09-25", "2026-10-16", "2026-10-17"]   # the 25 Sep bar survives
    assert merged[1][4] == 6                                                           # Kite's latest for 16 Oct


def test_sanitize_drops_duplicates_and_off_hours_and_flags_flat_zero_volume_bars():
    frame = pd.DataFrame([
        {"symbol": "A", "ts": "2026-10-16T09:15:00+0530", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 5, "oi": None},
        {"symbol": "A", "ts": "2026-10-16T09:15:00+0530", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 5, "oi": None},
        {"symbol": "A", "ts": "2026-10-16T08:00:00+0530", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 0, "oi": None},
        {"symbol": "A", "ts": "2026-10-16T09:20:00+0530", "open": 3, "high": 3, "low": 3, "close": 3, "volume": 0, "oi": None}])
    out = kite_archive.sanitize(frame)
    assert list(out["ts"]) == ["2026-10-16T09:15:00+0530", "2026-10-16T09:20:00+0530"]
    assert list(out["suspect"]) == [False, True]
    assert list(out["close"]) == [2, 3]                                                # prices unchanged
    day = pd.DataFrame([{"symbol": "A", "ts": "2026-10-16T00:00:00+0530", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 9, "oi": None}])
    assert len(kite_archive.sanitize(day, intraday=False)) == 1                        # a daily bar is never "off hours"


def test_a_day_is_written_with_checksums_and_an_empty_core_day_is_not_ok(tmp_path):
    bars = pd.DataFrame([{"symbol": "A", "ts": "2026-10-16T09:15:00+0530", "open": 1, "high": 2, "low": 1, "close": 2,
                          "volume": 5, "oi": None, "suspect": False}])
    manifest = kite_archive.write_day("2026-10-16", tmp_path, data={"bars_1m_live": bars, "ticks": None})
    day = tmp_path / "date=2026-10-16"
    entry = next(f for f in manifest["files"] if f["dataset"] == "bars_1m_live")
    assert entry["rows"] == 1 and hashlib.sha256((day / entry["file"]).read_bytes()).hexdigest() == entry["sha256"]
    assert manifest["core_ok"] is True and json.loads((day / "manifest.json").read_text())["date"] == "2026-10-16"
    empty = kite_archive.write_day("2026-10-15", tmp_path, data={"bars_1m_live": None, "ticks": None})
    assert empty["core_ok"] is False                                                   # never a quiet success


def test_the_archive_keeps_only_what_kite_cannot_give_back(tmp_path, monkeypatch):
    """Owner order 9 Dec 2026: stock, index and future candles are fetched again from Kite, so the archive (and with it
    the external drive) holds none. Old: collect() also wrote bars_1m / bars_5m / bars_15m / bars_day (and --base the
    whole candle history)."""
    day = "2026-12-09"
    for folder in ("minute_history/minute", "universe/5minute", "universe/15minute", "universe/day", "universe/options_minute"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "A.json").write_text(json.dumps({"symbol": "A", "candles": [[f"{day}T09:15:00+0530", 1, 2, 1, 2, 5]]}))
    monkeypatch.setattr(kite_archive, "DATA", tmp_path)
    monkeypatch.setattr(kite_archive, "_chain_archive", lambda d, t: None)
    monkeypatch.setattr(kite_archive, "_account_rows", lambda d: {})
    monkeypatch.setattr(kite_archive, "INSIGHT", tmp_path / "none")
    got = kite_archive.collect(day)
    assert not {"bars_1m", "bars_5m", "bars_15m", "bars_day"} & set(got)
    assert got["options_1m"] is not None and len(got["options_1m"]) == 1            # an option contract Kite cannot refetch once expired
    assert not hasattr(kite_archive, "write_base")
    assert "bars_1m_live" in kite_archive.CORE and "bars_1m" not in kite_archive.CORE


def test_the_job_reports_its_result_to_the_batch_runner(tmp_path, monkeypatch):
    # live 19 Oct 05:46: the runner logged "exited 0 but reported no result" because main() never called report()
    import json
    from shared.contracts import batch_result as batch_result
    from backtest.tools import kite_archive
    out = tmp_path / "result.json"
    monkeypatch.setenv(batch_result.ENV, str(out))
    none = {"status": "OK", "expected": 0, "missing": [], "present_in": {}}   # T-1743: no expiring idea contract
    monkeypatch.setattr(kite_archive, "expiring_idea_contracts", lambda day, db=None: {})
    monkeypatch.setattr(kite_archive, "write_day", lambda day, outbox, expiring=None, expiring_unavailable=None: {
        "files": [{"dataset": "bars_1m_live", "rows": 5}], "core_ok": True, "expiring_contracts": none})
    assert kite_archive.main(["--date", "2026-10-16", "--outbox", str(tmp_path / "box")]) == 0
    assert json.loads(out.read_text())["produced"] == 1
    monkeypatch.setattr(kite_archive, "write_day", lambda day, outbox, expiring=None, expiring_unavailable=None: {
        "files": [], "core_ok": False, "expiring_contracts": none})
    assert kite_archive.main(["--date", "2026-10-16", "--outbox", str(tmp_path / "box")]) == 1
    assert json.loads(out.read_text())["produced"] == 0


def test_t3028_a_day_with_an_external_drive_receipt_is_never_rewritten(tmp_path):
    """T-3028: after Mirror-Archive.ps1's receipt the D: day is the only copy once the live stores dropped the raw day
    (5 sessions); a catch-up run of the batch for that day must not rewrite it from the now-empty stores."""
    bars = pd.DataFrame([{"symbol": "A", "ts": "2026-10-16T09:15:00+0530", "open": 1, "high": 2, "low": 1, "close": 2,
                          "volume": 5, "oi": None, "suspect": False}])
    first = kite_archive.write_day("2026-10-16", tmp_path, data={"bars_1m_live": bars, "ticks": None})
    (tmp_path / "date=2026-10-16" / "mirrored.json").write_text("{}", encoding="utf-8")
    again = kite_archive.write_day("2026-10-16", tmp_path, data={"bars_1m_live": None, "ticks": None})
    assert again == first and again["core_ok"] is True
    assert (tmp_path / "date=2026-10-16" / "bars_1m_live.parquet").is_file()
    # lead review 6 Nov: a fuller write (every dataset at least as many rows) replaces it and drops the receipt, so
    # Mirror-Archive.ps1 makes a new verified copy; a short or seeded day never blocks the prune forever
    more = pd.concat([bars, bars.assign(ts="2026-10-16T09:16:00+0530")], ignore_index=True)
    fuller = kite_archive.write_day("2026-10-16", tmp_path, data={"bars_1m_live": more, "ticks": None})
    assert next(f for f in fuller["files"] if f["dataset"] == "bars_1m_live")["rows"] == 2
    assert not (tmp_path / "date=2026-10-16" / "mirrored.json").exists()
    assert json.loads((tmp_path / "date=2026-10-16" / "manifest.json").read_text())["files"] == fuller["files"]
    (tmp_path / "date=2026-10-16" / "mirrored.json").write_text("{}", encoding="utf-8")
    shorter = kite_archive.write_day("2026-10-16", tmp_path, data={"bars_1m_live": bars, "ticks": None})
    assert shorter == fuller and (tmp_path / "date=2026-10-16" / "mirrored.json").exists()
    assert not list(tmp_path.glob(".tmp-*"))

def _tick_day(market_minds, iso):
    folder = market_minds / "ticks" / "symbol=RELIANCE" / f"date={iso}"
    folder.mkdir(parents=True)
    (folder / "part.parquet").write_bytes(b"x")


def test_off_session_tick_days_are_archived_the_normal_way_once(tmp_path):
    """Owner log Sat 14 Nov 2026: Sat 17 Oct and the 20 Oct holiday held recorded ticks, but the trading-day walk never
    archived them, so the collector's tick prune kept them for good. Old code: no such day was ever archived."""
    from datetime import date
    mm, outbox = tmp_path / "market_minds", tmp_path / "outbox"
    for iso in ("2026-10-16", "2026-10-17", "2026-10-20", "2026-11-08", "2026-11-14"):
        _tick_day(mm, iso)                       # Fri session, Sat, holiday, Sun Muhurat session, Sat after ``until``
    assert kite_archive.off_session_tick_days(mm, outbox, date(2026, 11, 13)) == ["2026-10-17", "2026-10-20"]
    (outbox / "date=2026-10-17").mkdir(parents=True)
    (outbox / "date=2026-10-17" / "manifest.json").write_text("{}", encoding="utf-8")
    assert kite_archive.off_session_tick_days(mm, outbox, date(2026, 11, 13)) == ["2026-10-20"]   # once: then it has one
    assert kite_archive.off_session_tick_days(tmp_path / "none", outbox, date(2026, 11, 13)) == []


def test_the_nightly_run_adds_the_off_session_tick_days_to_its_sessions(tmp_path, monkeypatch):
    import shared.contracts.batch_result as batch_result
    _tick_day(tmp_path / "market_minds", "2026-10-17")
    written = []
    monkeypatch.setattr(kite_archive, "DATA", tmp_path)
    monkeypatch.setattr(kite_archive, "trading_days", lambda since, until: ["2026-11-13"])
    monkeypatch.setattr(kite_archive, "expiring_for_day", lambda day: ({}, None))
    monkeypatch.setattr(kite_archive, "write_day", lambda day, outbox, **kw: written.append(day) or {
        "files": [{"dataset": "ticks", "rows": 1}], "core_ok": True, "expiring_contracts": {"missing": []}})
    monkeypatch.setattr(kite_archive, "reduced_pass", lambda outbox: {"added": {}, "retired": {}, "errors": []})
    monkeypatch.setattr(batch_result, "report", lambda *a, **kw: None)
    assert kite_archive.main(["--outbox", str(tmp_path / "outbox")]) == 0
    assert written == ["2026-10-17", "2026-11-13"]

def test_t3824_the_batch_date_run_also_archives_the_off_session_tick_days_up_to_that_day(tmp_path, monkeypatch):
    """T-3824: core/config/batches.yaml runs kite_archive with --date {session}; the old main() added the off-session
    tick days only without --date, so Sat 17 Oct and the 20 Oct holiday were never archived in production."""
    import shared.contracts.batch_result as batch_result
    for iso in ("2026-10-17", "2026-10-20", "2026-11-14"):              # Sat, holiday, a Sat after the asked day
        _tick_day(tmp_path / "market_minds", iso)
    written = []
    monkeypatch.setattr(kite_archive, "DATA", tmp_path)
    monkeypatch.setattr(kite_archive, "expiring_for_day", lambda day: ({}, None))
    monkeypatch.setattr(kite_archive, "write_day", lambda day, outbox, **kw: written.append(day) or {
        "files": [{"dataset": "ticks", "rows": 1}], "core_ok": True, "expiring_contracts": {"missing": []}})
    monkeypatch.setattr(kite_archive, "reduced_pass", lambda outbox: {"added": {}, "retired": {}, "errors": []})
    monkeypatch.setattr(batch_result, "report", lambda *a, **kw: None)
    assert kite_archive.main(["--date", "2026-11-13", "--outbox", str(tmp_path / "outbox")]) == 0
    assert written == ["2026-10-17", "2026-10-20", "2026-11-13"]         # never 14 Nov: later than the asked day
    for iso in ("2026-10-17", "2026-10-20"):                             # archived once: the next run skips them
        (tmp_path / "outbox" / f"date={iso}").mkdir(parents=True)
        (tmp_path / "outbox" / f"date={iso}" / "manifest.json").write_text("{}", encoding="utf-8")
    written.clear()
    assert kite_archive.main(["--date", "2026-11-13", "--outbox", str(tmp_path / "outbox")]) == 0
    assert written == ["2026-11-13"]
