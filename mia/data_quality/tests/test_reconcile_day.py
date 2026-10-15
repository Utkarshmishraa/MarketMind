"""DF-5 nightly reconciliation: engine live bars vs Kite historical for one session (synthetic files)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from data_quality import reconcile_day
from signal_engine.types import Bar

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 10, 15)


def write_history(tmp_path, closes):
    rows = [[f"2026-10-15T09:{15 + i:02d}:00+0530", c, c + 1, c - 1, c, 100] for i, c in enumerate(closes)]
    d = tmp_path / "minute"
    d.mkdir()
    (d / "SBIN.json").write_text(json.dumps({"symbol": "SBIN", "kind": "STOCK", "candles": rows}), encoding="utf-8")
    return d


def engine(closes):
    return [Bar("SBIN", "1m", datetime(2026, 10, 15, 9, 15 + i, tzinfo=IST), c, c + 1, c - 1, c, 100, "TICKS")
            for i, c in enumerate(closes)]


def test_matching_session_reports_ok(tmp_path, monkeypatch):
    hist = write_history(tmp_path, [100, 101, 102])
    monkeypatch.setattr(reconcile_day, "engine_bars", lambda root, syms, day: ({"SBIN": engine([100, 101, 102])}, None))
    out = reconcile_day.run(DAY, hist, tmp_path, tmp_path / "rec")
    assert out["status"] == "OK" and out["compared"] == 3 and (tmp_path / "rec" / "2026-10-15.json").exists()


def test_differences_and_missing_minutes_are_reported_not_fixed(tmp_path, monkeypatch):
    hist = write_history(tmp_path, [100, 101, 102])
    monkeypatch.setattr(reconcile_day, "engine_bars", lambda root, syms, day: ({"SBIN": engine([100, 105])}, None))
    out = reconcile_day.run(DAY, hist, tmp_path, tmp_path / "rec")
    assert out["status"] == "MISMATCH" and out["mismatched"] >= 1 and out["missing_in_engine"] == 1
    assert json.loads((hist / "SBIN.json").read_text())["candles"][1][4] == 101      # history untouched


def test_unreadable_engine_store_is_unavailable_not_ok(tmp_path, monkeypatch):
    hist = write_history(tmp_path, [100])
    monkeypatch.setattr(reconcile_day, "engine_bars", lambda root, syms, day: ({}, "engine store unavailable: X"))
    out = reconcile_day.run(DAY, hist, tmp_path, tmp_path / "rec")
    assert out["status"] == "UNAVAILABLE"
