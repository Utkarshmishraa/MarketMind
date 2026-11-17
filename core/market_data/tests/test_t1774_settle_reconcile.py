"""T-1774 (MM-08): the settle reconciliation compares market-data's held minute bars with the later Kite archive.

shared.session.BAR_SETTLE_SECONDS is UNCALIBRATED; this report (disk only, no Kite call, nothing replaced) counts the
bars Kite changed after market-data held them as final. SIMULATED bars on Fri 23 Oct 2026; a temporary store and
archive; nothing else is read or written."""
from __future__ import annotations

import json
import sqlite3
import zlib
from datetime import date, datetime

from market_data import settle_reconcile as sr
from market_data.history_days import IST, DiskStore

DAY = date(2026, 10, 23)


def _store(tmp_path, rows, fetched_at):
    db = tmp_path / "cache" / "history_days.sqlite3"
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.executescript(DiskStore.SCHEMA)
    blob = zlib.compress(json.dumps(rows).encode())
    conn.execute("INSERT INTO history_days (token, interval, oi, day, lo, hi, settled, fetched_at, candles, rows, bytes, "
                 "used_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 ("256265", "minute", 0, DAY.isoformat(), "2026-10-23T09:15:00", "2026-10-23T15:29:00",
                  "2026-10-23T15:29:00", fetched_at, blob, len(rows), len(blob), fetched_at))
    conn.commit()
    conn.close()
    return db.parent


def _archive(tmp_path, rows):
    folder = tmp_path / "minute"
    folder.mkdir()
    (folder / "SIMNIFTY.json").write_text(json.dumps({"symbol": "SIMNIFTY", "instrument_token": 256265,
                                                      "interval": "minute", "candles": rows}), encoding="utf-8")
    return folder


def bar(hhmm, close, volume=100):
    return [f"2026-10-23T{hhmm}:00+0530", 100.0, 101.0, 99.0, close, volume]


def test_a_bar_changed_after_it_was_held_as_final_is_counted(tmp_path):
    fetched = datetime(2026, 10, 23, 10, 0, tzinfo=IST).timestamp()   # read at 10:00
    held = [bar("09:15", 100.5), bar("09:30", 100.0), bar("09:57", 100.2)]   # 09:57 bar: 120 s old when read
    later = [bar("09:15", 100.5), bar("09:30", 100.05), bar("09:57", 100.3, 140)]
    code, report = sr.run(DAY, _store(tmp_path, held, fetched), _archive(tmp_path, later), tmp_path / "out")
    assert code == 0 and report["status"] == "OK"
    assert report["bars_compared"] == 3 and report["bars_held_as_final"] == 2
    assert report["revised"] == 2 and report["revised_after_settle"] == 1 and report["revised_price_after_settle"] == 1
    assert report["largest_price_change"] == 0.05
    first = report["examples"][0]
    assert first["bar"] == "2026-10-23T09:30:00" and first["held_as_final"] is True
    assert first["price_change"] == {"close": 0.05} and first["volume_change"] == 0
    assert report["examples"][1]["held_as_final"] is False      # still inside the settle window: re-checked anyway
    written = json.loads((tmp_path / "out" / "settle-2026-10-23.json").read_text(encoding="utf-8"))
    assert written["label"].startswith("REPORT ONLY") and written["revised_after_settle"] == 1


def test_identical_bars_report_no_revision(tmp_path):
    rows = [bar("09:15", 100.5), bar("09:16", 100.6)]
    fetched = datetime(2026, 10, 23, 16, 0, tzinfo=IST).timestamp()
    code, report = sr.run(DAY, _store(tmp_path, rows, fetched), _archive(tmp_path, rows), tmp_path / "out")
    assert code == 0 and report["revised"] == 0 and report["bars_held_as_final"] == 2


def test_a_missing_input_is_reported_not_guessed(tmp_path):
    code, report = sr.run(DAY, tmp_path / "nothing", tmp_path / "minute", tmp_path / "out")
    assert code == 2 and report["status"] == "UNAVAILABLE" and "input missing" in report["reason"]
    assert (tmp_path / "out" / "settle-2026-10-23.json").exists()


def test_the_job_is_scheduled_off_market_and_report_only():
    import yaml
    from pathlib import Path
    jobs = yaml.safe_load((Path(sr.__file__).resolve().parents[1] / "config" / "batches.yaml").read_text(encoding="utf-8"))
    entry = next(j for j in jobs["jobs"] if j["name"] == "settle_reconcile")
    assert entry["module"] == "market_data.settle_reconcile" and entry["kite_heavy"] is False
    # T-2063: in the after-close chain, listed after minute_history (whose archive it reads)
    names = [j["name"] for j in jobs["jobs"]]
    assert names.index("minute_history") < names.index("settle_reconcile") and entry["trading_days_only"] is True
