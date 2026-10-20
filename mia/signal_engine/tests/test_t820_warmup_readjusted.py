"""T-820: after Kite re-adjusts a symbol's history (corporate action), the warm-up never mixes the store's live-recorded
(never adjusted) sessions into the adjusted archive: a split would otherwise put pre-split prices beside adjusted ones."""
import json
from datetime import date

from signal_engine import backfill, warmup

NEW_DAY = [["2026-10-16T09:15:00+0530", 50.0, 51.0, 49.5, 50.5, 1000]]       # adjusted archive (post 1:2 split)
OLD_DAY = [["2026-10-15T09:15:00+0530", 100.0, 102.0, 99.0, 101.0, 500]]    # live-recorded, never adjusted


def _file(tmp_path, readjusted):
    path = tmp_path / "SPLITCO.json"
    meta = {"symbol": "SPLITCO", "candles": NEW_DAY}
    if readjusted:
        meta["readjusted"] = {"detected_at": "2026-10-17T07:00:00+05:30", "moved": ["2026-10-15 101->50.5"]}
    path.write_text(json.dumps(meta), encoding="utf-8")
    return path


def _store(monkeypatch):
    old = warmup._candles_to_bars("SPLITCO", OLD_DAY, "LIVE")
    monkeypatch.setattr(backfill, "view_bars", lambda root, symbol, upto=None, **kw: old)


def test_a_readjusted_file_is_the_whole_series(tmp_path, monkeypatch):
    _store(monkeypatch)
    bars = warmup.load_minute_history(_file(tmp_path, readjusted=True), date(2026, 10, 20), store_root=tmp_path)
    assert {b.ts_open.date() for b in bars} == {date(2026, 10, 16)}
    assert max(b.c for b in bars) < 60   # no unadjusted 101 beside the adjusted 50.5


def test_without_a_readjustment_older_store_sessions_still_fill_gaps(tmp_path, monkeypatch):
    _store(monkeypatch)
    bars = warmup.load_minute_history(_file(tmp_path, readjusted=False), date(2026, 10, 20), store_root=tmp_path)
    assert {b.ts_open.date() for b in bars} == {date(2026, 10, 15), date(2026, 10, 16)}
