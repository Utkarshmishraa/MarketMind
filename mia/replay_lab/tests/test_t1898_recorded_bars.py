"""T-1898 (design P6(a)): per session, where a screen's bars come from: Kite history, the Kite data a missed session is
filled from, our own live recording (labelled "recorded live, not exchange history") or nothing. Before this module
nothing outside the day snapshot read market_minds/bars_1m, so a session only we recorded showed as plain missing."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from replay_lab.backtest import load_config
from replay_lab.backtest import recorded as rec
from replay_lab.backtest.data import KITE_RESAMPLED_1M, Cache
from replay_lab.sandbox import day_snapshot


def _candles(day: str, count: int, step: int) -> list[list]:
    start = datetime.fromisoformat(f"{day}T09:15:00")
    return [[(start + timedelta(minutes=i * step)).strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 101, 99, 100, 10]
            for i in range(count)]


def _write(path: Path, candles: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"candles": candles}), encoding="utf-8")


def _root(tmp_path: Path) -> Path:
    # Kite 5-minute cache: 1 Oct (older than the file tail), 20 and 21 Oct; the 1-minute archive holds a full 22 Oct;
    # our own recorder holds 23 Oct only.
    _write(tmp_path / "backtest/5minute/NIFTY_50.json",
           _candles("2026-10-01", 75, 5) + _candles("2026-10-20", 75, 5) + _candles("2026-10-21", 75, 5))
    _write(tmp_path / "minute_history/minute/NIFTY_50.json", _candles("2026-10-22", 375, 1))
    part = tmp_path / "market_minds/bars_1m/symbol=NIFTY_50/date=2026-10-23/part.parquet"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"")
    return tmp_path


def test_each_session_names_its_bar_source(tmp_path):
    root = _root(tmp_path)
    cfg = load_config()
    cache = Cache(root, cfg)
    for day, want in (("2026-10-21", rec.KITE), ("2026-10-01", rec.KITE), ("2026-10-22", KITE_RESAMPLED_1M),
                      ("2026-10-23", rec.RECORDED_LIVE), ("2026-10-26", rec.MISSING)):
        session = date.fromisoformat(day)
        assert rec.session_source(cache, "NIFTY 50", session, rec.recorded_symbols(root, session)) == want, day


def test_session_sources_labels_our_recording_and_maps_the_underlying(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(_root(tmp_path)))
    body = rec.session_sources(["NIFTY", ""], date(2026, 10, 23))
    assert body["status"] == "OK"
    assert body["symbols"] == {"NIFTY": {"source": "RECORDED_LIVE", "words": "recorded live, not exchange history"}}
    assert "never feed the backtest" in body["basis"]


def test_no_data_folder_is_unavailable_not_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "absent"))
    body = rec.session_sources(["NIFTY"], date(2026, 10, 23))
    assert body["status"] == "UNAVAILABLE" and body["symbols"] == {}


def test_day_snapshot_counts_recordings_through_the_one_reader(tmp_path):
    root = _root(tmp_path)
    assert not hasattr(day_snapshot, "_partition_coverage")
    got = rec.partition_coverage(root / rec.LIVE_DIRS["bars_1m_live"], "2026-10-23")
    assert (got["present"], got["symbols"], got["files"]) == (True, 1, 1)
