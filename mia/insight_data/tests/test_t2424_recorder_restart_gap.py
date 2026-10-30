"""T-2424: a Recorder that starts in session after minutes it did not capture (market-data restarted: crash, watchdog,
emergency hotfix) stores those minutes as a labelled gap, never a silent hole and never a filled bar."""
from __future__ import annotations

import asyncio
from datetime import datetime

from insight_data import snapshots
from insight_data.options import IST

MONDAY = (2026, 10, 5)                                   # a verified trading day


class _Data:
    async def option_chain(self, symbol, expiry=None, recorded=False):
        return {"symbol": symbol, "expiry": "2026-10-06", "expiry_list": ["2026-10-06"], "source": "KITE_LIVE",
                "strikes": []}

    async def indices(self):
        return {"source": "KITE_LIVE", "indices": [{"symbol": "NIFTY", "last": 22400.0}]}


def _at(h, m, s=5):
    return datetime(*MONDAY, h, m, s, tzinfo=IST)


def _after_11(store):
    return [g for g in store.gaps("2026-10-05") if g["time"] > "11:00"]


def _recorder(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY",))
    store = snapshots.SnapshotStore(tmp_path / "snapshots.db")
    return snapshots.Recorder(_Data(), store), store


def test_a_restart_in_session_stores_the_missed_minutes_as_a_labelled_gap(tmp_path, monkeypatch):
    first, store = _recorder(tmp_path, monkeypatch)
    asyncio.run(first.record_once(_at(11, 0)))
    asyncio.run(first.record_once(_at(11, 1)))
    second = snapshots.Recorder(_Data(), store)          # market-data restarted: a new Recorder, no memory of 11:01
    asyncio.run(second.record_once(_at(11, 5)))          # 11:02, 11:03, 11:04 were not captured
    gaps = _after_11(store)
    assert [g["time"] for g in gaps] == ["11:02", "11:03", "11:04"]
    assert {g["reason"] for g in gaps} == {snapshots.GAP_RESTART}
    assert store.summary("2026-10-05")["symbols"]["NIFTY"]["snapshots"] == 3       # no bar filled in for the gap
    assert snapshots.gap_note(gaps) == ("Not recorded (no data stored for these minutes, nothing filled in): "
                                        "11:02-11:04 (market-data restarted)")


def test_the_first_start_of_the_day_in_session_gaps_back_to_the_open(tmp_path, monkeypatch):
    recorder, store = _recorder(tmp_path, monkeypatch)
    asyncio.run(recorder.record_once(_at(9, 18)))
    assert [g["time"] for g in store.gaps("2026-10-05")] == ["09:15", "09:16", "09:17"]


def test_the_chart_read_returns_the_gap_and_a_later_backfill_removes_it(tmp_path, monkeypatch):
    first, store = _recorder(tmp_path, monkeypatch)
    asyncio.run(first.record_once(_at(11, 0)))
    asyncio.run(snapshots.Recorder(_Data(), store).record_once(_at(11, 3)))        # 11:01, 11:02 missed
    assert [g["time"] for g in _after_11(store)] == ["11:01", "11:02"]
    store.save_indices(_at(11, 1, 0).replace(second=0), {"indices": [{"symbol": "NIFTY", "last": 1.0}]})
    assert [g["time"] for g in _after_11(store)] == ["11:02"]              # recorded from a real source: no gap


def test_a_pass_skipped_inside_one_process_is_a_gap_too(tmp_path, monkeypatch):
    recorder, store = _recorder(tmp_path, monkeypatch)
    asyncio.run(recorder.record_once(_at(11, 0)))
    asyncio.run(recorder.record_once(_at(11, 3)))
    gaps = store.gaps("2026-10-05")
    assert [(g["time"], g["reason"]) for g in gaps if g["time"] > "10:59"] == [
        ("11:01", snapshots.GAP_SKIPPED), ("11:02", snapshots.GAP_SKIPPED)]


def test_off_market_start_records_no_gap(tmp_path, monkeypatch):
    recorder, store = _recorder(tmp_path, monkeypatch)
    for off in (datetime(2026, 10, 4, 11, 0, tzinfo=IST), _at(8, 30), _at(16, 30)):   # Sunday, before open, after close
        assert asyncio.run(recorder.record_once(off)) == 0
    assert store.gaps("2026-10-05") == [] and store.gaps("2026-10-04") == []
