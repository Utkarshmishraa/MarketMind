"""T-2184 / T-2197 / T-1714 (live 29 Oct 2026: server /zerodha/candles/history p95 0.8-1.7 s in session, p50 ~250 ms).

Root cause (code + a synthetic 80 000-row file on the dev host): (1) every NEW intraday bar rewrote the whole display
file (json.dumps of 80 000 rows ~100 ms of GIL-held CPU, more under load) and so stalled every read of the server, once a
minute per open minute chart; (2) every top-up rebuilt and sorted a dict of the whole cache on the event loop for a tail
of one or two bars. Now an intraday file is written at most once per INTRADAY_FILE_WRITE_EVERY_S (the rows in between are
the parsed copy, so readers see every bar at once), and only the tail is merged. The tests fail on the old code: it wrote
the file for every new bar. Every candle is SIMULATED; no Kite, no network; the write clock is a fixed monotonic value.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import IST, _Resp, _seed

BAR = datetime(2026, 10, 26, 9, 15, tzinfo=IST)      # Monday: the seeded bars end Fri 23 Oct 15:25


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    for held in (svc._PARSED, svc._TAIL_FETCHED, getattr(svc, "_FILE_WRITTEN", {})):
        held.clear()
    yield
    for held in (svc._PARSED, svc._TAIL_FETCHED, getattr(svc, "_FILE_WRITTEN", {})):
        held.clear()


class Gateway:
    def __init__(self, rows):
        self.rows = rows

    async def get(self, url, headers=None, params=None):
        return _Resp({"provider": "KITE", "candles": self.rows})

    async def aclose(self):
        pass


def _kite(t: datetime, close: float) -> list:
    return [t.strftime("%Y-%m-%dT%H:%M:%S+0530"), close - 1, close + 2, close - 2, close, 0]


def _read(base, rows, now):
    svc._TAIL_FETCHED.clear()
    return asyncio.run(svc.get_candles("NIFTY", "5minute", now - timedelta(days=4), now,
                                       client_factory=lambda: Gateway(rows), cache_base=base, now=now))


def test_new_bars_inside_the_write_window_are_served_from_memory_and_written_once(tmp_path, monkeypatch):
    clock = {"t": 1_000.0}
    monkeypatch.setattr(svc, "_write_clock", lambda: clock["t"], raising=False)
    _seed(tmp_path, sessions=40)
    path = svc.cache_path("NIFTY", "5minute", tmp_path)
    saves = []
    real_save = svc.save_cache
    monkeypatch.setattr(svc, "save_cache", lambda *a, **k: (saves.append(a[0]), real_save(*a, **k)))
    bars = []
    for n in range(4):                                       # four new 5-minute bars, one minute apart on the clock
        bars.append(_kite(BAR + timedelta(minutes=5 * n), 25000.0 + n))
        out = _read(tmp_path, list(bars), BAR + timedelta(minutes=5 * n + 6))
        assert out["candles"][-1]["close"] == 25000.0 + n   # every reader sees the new bar at once
        clock["t"] += 60
    assert len(saves) == 1, "old: the 11 MB file was rewritten for every new bar"
    clock["t"] += getattr(svc, "INTRADAY_FILE_WRITE_EVERY_S", 300.0)         # the window has passed: the next new bar is written
    bars.append(_kite(BAR + timedelta(minutes=20), 25010.0))
    _read(tmp_path, list(bars), BAR + timedelta(minutes=26))
    assert len(saves) == 2
    svc._PARSED.clear()                                      # a restart: the file holds every bar written so far
    on_disk = {c["time"]: c["close"] for c in svc.load_cache("NIFTY", "5minute", tmp_path)}
    assert on_disk[int((BAR + timedelta(minutes=20)).timestamp())] == 25010.0
    assert svc._stamp(path) is not None


def test_a_restart_inside_the_window_reads_the_unwritten_bars_again_from_the_tail(tmp_path, monkeypatch):
    clock = {"t": 5_000.0}
    monkeypatch.setattr(svc, "_write_clock", lambda: clock["t"], raising=False)
    _seed(tmp_path, sessions=40)
    first = [_kite(BAR, 25000.0)]
    _read(tmp_path, first, BAR + timedelta(minutes=6))       # written (first write of this process)
    clock["t"] += 60
    second = first + [_kite(BAR + timedelta(minutes=5), 25001.0)]
    _read(tmp_path, second, BAR + timedelta(minutes=11))     # kept in memory only
    svc._PARSED.clear()                                      # restart: the 15:05 bar is not on disk yet ...
    assert int((BAR + timedelta(minutes=5)).timestamp()) not in {c["time"] for c in svc.load_cache("NIFTY", "5minute", tmp_path)}
    out = _read(tmp_path, second, BAR + timedelta(minutes=11))   # ... and the tail read from the newest bar brings it
    assert out["candles"][-1]["close"] == 25001.0 and out["source"] == "kite+cache"


def test_tail_merge_equals_a_merge_of_everything():
    cached = [{"time": t, "close": float(t)} for t in range(0, 1000, 5)]
    fresh = [{"time": 990, "close": 1.0}, {"time": 995, "close": 995.0}, {"time": 1000, "close": 2.0}]
    rows, added, moved = svc.merge_fetched(cached, fresh)
    everything = {c["time"]: c for c in cached} | {c["time"]: c for c in fresh}
    assert rows == [everything[t] for t in sorted(everything)]
    assert added and moved == {990}
    assert svc.merge_fetched(cached, [{"time": 995, "close": 995.0}]) == (cached, False, set())
    head_gap = [{"time": -5, "close": 0.0}]
    assert svc.merge_fetched(cached, head_gap)[0] == head_gap + cached
