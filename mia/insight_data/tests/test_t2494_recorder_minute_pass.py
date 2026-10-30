"""T-2494 (market-data ingestion audit, 31 Oct 2026): the minute Recorder never loses a minute to one symbol's error,
to its own sleep arithmetic or to a slow half-minute refresh, and a Recorder that was down at the close labels the
session's tail. SIMULATED chains, fixed clocks, a temporary snapshots.db; no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from insight_data import snapshots
from insight_data.options import IST

MONDAY = (2026, 10, 5)                                   # a verified trading day (F&O close 15:40)


def _at(h, m, s=5, us=0):
    return datetime(*MONDAY, h, m, s, us, tzinfo=IST)


class _Data:
    """NIFTY answers a second expiry that is not the one asked (the Recorder's own ValueError); BANKNIFTY is fine."""

    def __init__(self):
        self.indices_read = 0

    async def option_chain(self, symbol, expiry=None, recorded=False):
        listed = ["2026-10-06", "2026-10-13"]
        got = "2026-10-06" if symbol == "NIFTY" else (expiry or "2026-10-06")
        return {"symbol": symbol, "expiry": got, "expiry_list": listed, "source": "KITE_LIVE", "strikes": []}

    async def indices(self):
        self.indices_read += 1
        return {"source": "KITE_LIVE", "indices": [{"symbol": "NIFTY", "last": 22400.0}]}


def _recorder(tmp_path, monkeypatch, symbols=("NIFTY", "BANKNIFTY"), data=None):
    monkeypatch.setattr(snapshots, "SYMBOLS", symbols)
    store = snapshots.SnapshotStore(tmp_path / "snapshots.db")
    return snapshots.Recorder(data or _Data(), store), store


def test_one_symbols_unexpected_error_does_not_lose_the_rest_of_the_minute(tmp_path, monkeypatch):
    data = _Data()
    recorder, store = _recorder(tmp_path, monkeypatch, data=data)
    saved = asyncio.run(recorder.record_once(_at(11, 0)))
    # old code: the ValueError for NIFTY's second expiry escaped record_once: BANKNIFTY, the indices and last_minute lost
    assert saved == 2                                                  # BANKNIFTY's two expiries
    assert set(store.summary("2026-10-05")["symbols"]) == {"BANKNIFTY"}
    assert data.indices_read == 1 and store.summary("2026-10-05")["index_minutes"] == 1
    assert recorder.last_minute == _at(11, 0, 0).isoformat()
    assert recorder.last_error.startswith("NIFTY: ValueError")


def test_the_next_pass_is_never_a_minute_late():
    minute = _at(10, 0, 0)
    assert snapshots.next_pass_delay(_at(10, 0, 40), minute) == 22.0          # normal: 10:01:02
    # old rule (60 - second + 2): ending at 10:01:00.5 slept 62 s to 10:02:02 and 10:01 was never recorded
    assert snapshots.next_pass_delay(_at(10, 1, 0, 500_000), minute) == 1.5
    assert snapshots.next_pass_delay(_at(10, 1, 5), minute) == 0.0             # overran: record 10:01 at once


class _Clock:
    def __init__(self, at):
        self.at = at
        parent = self

        class D(datetime):
            @staticmethod
            def now(tz=None):
                return parent.at
        self.cls = D


def test_a_pass_that_ran_into_the_next_minute_skips_the_refresh(monkeypatch):
    clock = _Clock(_at(10, 1, 5))
    monkeypatch.setattr(snapshots, "datetime", clock.cls)
    slept, calls = [], []

    class Data:
        async def refresh_read_chains(self):
            calls.append(1)
            return ["k"]

    async def sleep(seconds):
        slept.append(seconds)

    recorder = snapshots.Recorder(Data(), None)
    # old code: second 5 < 32, so it slept to 10:01:32 and the loop then skipped the 10:01 pass
    assert asyncio.run(recorder.refresh_at_half_minute(sleep, minute=_at(10, 0, 0))) == []
    assert slept == [] and calls == []


def test_a_slow_refresh_is_waited_for_only_until_the_next_pass(monkeypatch):
    clock = _Clock(_at(10, 0, 10))
    monkeypatch.setattr(snapshots, "datetime", clock.cls)
    finished = []

    class Data:
        async def refresh_read_chains(self):
            await asyncio.sleep(5)                       # a Kite rebuild stuck in the quote queue
            finished.append(1)
            return ["k"]

    async def sleep(seconds):
        clock.at = _at(10, 0, 59, 900_000)               # the half-minute wait ends late: 0.1 s left in the minute

    async def run():
        recorder = snapshots.Recorder(Data(), None)
        started = asyncio.get_running_loop().time()
        out = await recorder.refresh_at_half_minute(sleep, minute=_at(10, 0, 0))
        return out, asyncio.get_running_loop().time() - started

    out, took = asyncio.run(run())
    assert out == [] and took < 2 and finished == []      # old code: waited the full 5 s rebuild before the next pass


def test_a_recorder_down_at_the_close_labels_the_sessions_tail(tmp_path, monkeypatch):
    first, store = _recorder(tmp_path, monkeypatch, symbols=("BANKNIFTY",))
    asyncio.run(first.record_once(_at(15, 30)))
    restarted = snapshots.Recorder(_Data(), store)       # market-data came back after the close
    assert asyncio.run(restarted.record_once(_at(16, 30))) == 0
    tail = [g for g in store.gaps("2026-10-05") if g["time"] > "15:30"]
    # old code: 15:31-15:39 were a silent hole (a pass labels only the minutes before it, and none ran in session)
    assert [g["time"] for g in tail] == [f"15:{m}" for m in range(31, 40)]
    assert {g["reason"] for g in tail} == {snapshots.GAP_DOWN_AT_CLOSE}
    asyncio.run(restarted.record_once(_at(16, 31)))
    assert len([g for g in store.gaps("2026-10-05") if g["time"] > "15:30"]) == 9   # once, never duplicated


def test_a_full_session_and_the_next_morning_add_no_tail_gap(tmp_path, monkeypatch):
    recorder, store = _recorder(tmp_path, monkeypatch, symbols=("BANKNIFTY",))
    asyncio.run(recorder.record_once(_at(15, 38)))
    asyncio.run(recorder.record_once(_at(15, 39)))                     # the last F&O minute
    asyncio.run(recorder.record_once(_at(15, 40)))                     # closed
    asyncio.run(recorder.record_once(datetime(2026, 10, 6, 8, 50, tzinfo=IST)))   # next morning, before the pre-open
    assert [g for g in store.gaps("2026-10-05") if g["time"] > "15:37"] == []


def test_the_tail_of_a_session_seen_only_next_morning_is_labelled(tmp_path, monkeypatch):
    recorder, store = _recorder(tmp_path, monkeypatch, symbols=("BANKNIFTY",))
    asyncio.run(recorder.record_once(_at(15, 36)))
    restarted = snapshots.Recorder(_Data(), store)
    asyncio.run(restarted.record_once(datetime(2026, 10, 6, 8, 50, tzinfo=IST) + timedelta(seconds=1)))
    assert [g["time"] for g in store.gaps("2026-10-05") if g["time"] > "15:36"] == ["15:37", "15:38", "15:39"]
