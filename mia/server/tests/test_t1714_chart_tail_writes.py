"""T-1714 (24 Oct 2026, dev perf capture: server /zerodha/candles/history 1.25 s against 500 ms, measured after T-1675).

Root cause (measured on read-only copies of the live NIFTY files, SIMULATED gateway answers): in session every chart
read refetches the tail, and (1) the forming bar has always moved, so the whole display cache (NIFTY minute: 11 MB,
~80 000 rows) was serialised and rewritten on EVERY read (~120 ms per read on tmpfs); (2) a day file was rewritten on
every tail read even when nothing moved, because fetched day rows carry an ISO timestamp as ``date`` while the stored
rows carry YYYY-MM-DD, so every row compared unequal; the rewrite also dropped the parsed copy (a re-parse per read).
Now a day row is compared in its stored shape, and a move of only the forming bar is kept in memory: the file is
written when a new bar appears (or an older bar moved). These tests fail on the old code. Every candle is SIMULATED; no Kite, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import IST, _Resp, _seed
from tests.test_t1675_chart_tail_final import _seed_day

FRIDAY_1527 = datetime(2026, 10, 23, 15, 27, tzinfo=IST)      # in session: every read asks for the tail
FRIDAY_1100 = datetime(2026, 10, 23, 11, 0, tzinfo=IST)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    yield
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()


class Gateway:
    def __init__(self, rows):
        self.rows = rows

    async def get(self, url, headers=None, params=None):
        return _Resp({"provider": "KITE", "candles": self.rows})

    async def aclose(self):
        pass


def _kite(t: datetime, close: float) -> list:
    return [t.strftime("%Y-%m-%dT%H:%M:%S+0530"), close - 1, close + 2, close - 2, close, 0]


def _read(base, gateway, interval, now):
    return asyncio.run(svc.get_candles("NIFTY", interval, now - timedelta(days=4), now, client_factory=lambda: gateway,
                                       cache_base=base, now=now))


def test_an_unchanged_day_tail_does_not_rewrite_the_day_file(tmp_path):
    _seed_day(tmp_path)
    path = svc.cache_path("NIFTY", "day", tmp_path)
    last = svc.load_cache("NIFTY", "day", tmp_path)[-1]
    stamp, text = svc._stamp(path), path.read_text(encoding="utf-8")
    same = [datetime.fromtimestamp(last["time"], IST).strftime("%Y-%m-%dT%H:%M:%S+0530"), last["open"], last["high"],
            last["low"], last["close"], last["volume"]]
    for _ in range(3):
        out = _read(tmp_path, Gateway([same]), "day", FRIDAY_1100)
    assert svc._stamp(path) == stamp and path.read_text(encoding="utf-8") == text, "old: rewritten on every tail read"
    assert out["candles"][-1]["date"] == last["date"] == "2026-10-23"
    assert str(path) in svc._PARSED                         # old: the rewrite dropped the parsed copy


def test_a_moved_day_candle_is_still_served_in_the_stored_shape(tmp_path):
    _seed_day(tmp_path)
    moved = _read(tmp_path, Gateway([_kite(datetime(2026, 10, 23, tzinfo=IST), 25100.0)]), "day", FRIDAY_1100)
    assert moved["candles"][-1]["close"] == 25100.0 and moved["candles"][-1]["date"] == "2026-10-23"


def test_a_moved_forming_day_bar_reaches_the_shared_day_file_for_other_readers(tmp_path):
    """Batch 2 review (24 Oct): the forming day bar is the whole day, so the memory-only path kept the day file on the
    first read's value all session; data_fetcher and candle_sync read the raw file and never saw the current close."""
    import json
    _seed_day(tmp_path)
    path = svc.cache_path("NIFTY", "day", tmp_path)
    today = datetime(2026, 10, 23, tzinfo=IST)
    for close in (25100.0, 25150.0):
        svc._TAIL_FETCHED.clear()
        _read(tmp_path, Gateway([_kite(today, close)]), "day", FRIDAY_1100)
        on_disk = json.loads(path.read_text(encoding="utf-8"))   # another service reads the file, not this memory
        assert on_disk[-1]["date"] == "2026-10-23" and on_disk[-1]["close"] == close, "old: file kept the first value"


def test_a_forming_bar_move_is_served_without_rewriting_the_file_and_a_completed_bar_is_written(tmp_path):
    _seed(tmp_path, sessions=40)
    path = svc.cache_path("NIFTY", "5minute", tmp_path)
    bar = datetime(2026, 10, 23, 15, 25, tzinfo=IST)       # the newest cached bar, still forming at 15:27
    stamp = svc._stamp(path)
    for close in (25100.0, 25101.0, 25102.0):
        out = _read(tmp_path, Gateway([_kite(bar, close)]), "5minute", FRIDAY_1527)
        assert out["candles"][-1]["close"] == close         # the reader sees the moved bar at once
        assert svc._stamp(path) == stamp, "old: the whole file was rewritten for a forming-bar move"
    svc._TAIL_FETCHED.clear()
    after = FRIDAY_1527 + timedelta(minutes=4)               # 15:31: the 15:25 bar completed, 15:30 is forming
    out = _read(tmp_path, Gateway([_kite(bar, 25103.0), _kite(bar + timedelta(minutes=5), 25104.0)]), "5minute", after)
    assert svc._stamp(path) != stamp                         # a completed bar is written once
    svc._PARSED.clear()                                      # a restart: the file alone
    on_disk = {c["time"]: c["close"] for c in svc.load_cache("NIFTY", "5minute", tmp_path)}
    assert on_disk[int(bar.timestamp())] == 25103.0 and out["candles"][-1]["close"] == 25104.0


def test_after_a_restart_the_tail_is_read_again_from_the_last_bar_on_disk(tmp_path):
    _seed(tmp_path, sessions=40)
    bar = datetime(2026, 10, 23, 15, 25, tzinfo=IST)
    _read(tmp_path, Gateway([_kite(bar, 25100.0)]), "5minute", FRIDAY_1527)
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    out = _read(tmp_path, Gateway([_kite(bar, 25105.0)]), "5minute", FRIDAY_1527)
    assert out["candles"][-1]["close"] == 25105.0 and out["source"] == "kite+cache"
