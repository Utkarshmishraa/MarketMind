"""T-3864 (reopened 19 Nov 2026: 35 "Engine ticks read skipped" lines in market-data on 18 Nov, target under 5). What
still stopped the collector's answers: its tick spool called os.fsync once a second ON the event loop that answers
/ticks/latest and feeds every tick, and on this machine's disk a small fsync takes 3 ms at the median but 268 ms at
the 95th percentile in session (measured 19 Nov 10:09 IST; market-data gives up after 0.3 s). The engine's spool now
syncs in its own thread with the same policy (every append written and flushed before it returns; fsync about every
second; a finished hour file synced and closed there too), and /ticks/latest answers ready JSON instead of walking
every field of every quote. Each test fails on the old code. Fake disk calls, no sleeps, no Kite, no network."""
import asyncio
import os
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import fastapi  # noqa: F401
from fastapi.routing import APIRoute
from starlette.responses import Response

from collector.bars import IST
from collector.service import create_app
from collector.spool import SpoolWriter, replay_spool
from collector.types import Tick

UTC = timezone.utc
DAY = datetime(2026, 10, 6, tzinfo=IST).date()


def _tick(i, hour=10):
    ts = datetime(2026, 10, 6, hour, 15, 3, tzinfo=IST) + timedelta(seconds=i)
    return Tick(5, "X", ts.astimezone(UTC), ts.astimezone(UTC) + timedelta(milliseconds=3), 100.0 + i, 1000 + i, 5, None)


class _Disk:
    """Stands for os.fsync: records the thread of every call and, while ``hold`` is set, does not return."""

    def __init__(self, monkeypatch):
        self.threads, self.started, self.release = [], threading.Event(), threading.Event()
        self.hold, self.fail = False, False
        monkeypatch.setattr(os, "fsync", self)

    def __call__(self, fd):
        self.threads.append(threading.current_thread())
        self.started.set()
        if self.fail:
            raise OSError("disk error")
        if self.hold:
            assert self.release.wait(10), "the test never released the disk"


def test_an_append_never_waits_for_a_slow_disk(tmp_path, monkeypatch):
    disk = _Disk(monkeypatch)
    disk.hold = True
    w = SpoolWriter(tmp_path, fsync_every_s=0.01, background_sync=True)       # old: no such mode, fsync in the caller
    assert w.append(_tick(0)) == 1
    assert disk.started.wait(10)                      # the disk is busy with the first sync and stays busy
    assert w.append_many([_tick(1), _tick(2)]) == 3   # returns at once: the caller is never the one waiting
    assert list(replay_spool(tmp_path, DAY)) == [_tick(0), _tick(1), _tick(2)]   # written and flushed before it returned
    assert threading.current_thread() not in disk.threads
    disk.release.set()
    w.close()
    view = w.sync_view()
    assert view["background"] is True and view["count"] >= 2 and view["errors"] == 0
    assert list(replay_spool(tmp_path, DAY)) == [_tick(0), _tick(1), _tick(2)]


def test_a_finished_hour_file_is_synced_and_closed_off_the_callers_thread(tmp_path, monkeypatch):
    disk = _Disk(monkeypatch)
    w = SpoolWriter(tmp_path, fsync_every_s=3600, background_sync=True)       # the syncer never runs by itself here
    w.append(_tick(0, hour=10))
    w.append(_tick(1, hour=11))                       # the 10:00 file is finished; old: fsynced inline at the switch
    assert disk.threads == [] and len(w._retired) == 1
    old = w._retired[0]
    worker = threading.Thread(target=w.sync_now)
    worker.start()
    worker.join(10)
    assert old.closed and w._retired == [] and len(disk.threads) == 2 and set(disk.threads) == {worker}
    w.close()
    files = sorted(p.name for p in (tmp_path / "spool" / DAY.isoformat()).glob("ticks-*.ndjson"))
    assert files == ["ticks-10.ndjson", "ticks-11.ndjson"]
    assert list(replay_spool(tmp_path, DAY)) == [_tick(0, 10), _tick(1, 11)]


def test_a_failed_sync_is_counted_and_tried_again(tmp_path, monkeypatch):
    disk = _Disk(monkeypatch)
    w = SpoolWriter(tmp_path, fsync_every_s=3600, background_sync=True)
    w.append(_tick(0))
    disk.fail = True
    assert w.sync_now() == 0 and w.fsync_errors == 1 and w._dirty is True     # still owed to the disk
    disk.fail = False
    assert w.sync_now() == 1 and w._dirty is False
    assert w.sync_now() == 0                          # nothing new: no disk call
    w.close()


def test_sync_every_append_and_the_default_writer_still_sync_in_the_caller(tmp_path, monkeypatch):
    disk = _Disk(monkeypatch)
    strict = SpoolWriter(tmp_path / "a", fsync_every_s=0, background_sync=True)   # 0 = every append: always inline
    strict.append(_tick(0))
    assert strict.background_sync is False and disk.threads == [threading.current_thread()]
    strict.close()
    plain = SpoolWriter(tmp_path / "b")
    assert plain.background_sync is False and plain._syncer is None
    plain.close()


def test_the_engine_syncs_its_spool_in_the_background_and_health_says_how_long_the_disk_took(tmp_path):
    from collector.tests.test_service import at, make_engine

    async def run():
        eng, _port, _gw = make_engine(tmp_path, [at(10, 0, 5)])
        await eng.start()
        assert not eng.disabled, eng.universe_error
        mode = eng.spool.background_sync              # old: the engine's spool fsynced on the event loop
        view = eng.health()["disk"]["spool_fsync"]
        await eng.shutdown()
        return mode, view

    mode, view = asyncio.run(run())
    assert mode is True
    assert view["background"] is True and view["every_s"] == 1.0 and {"last_ms", "max_ms", "slow", "errors"} <= set(view)


class _Col:
    """SIMULATED collector with one watched quote, shaped as Collector._note_watch keeps it."""

    def want(self, tokens, tier="D"):
        return []

    def watch_view(self, tokens):
        row = {"ltp": 101.5, "exchange_ts": "2026-10-06T04:30:00+00:00", "last_trade_ts": None,
               "recv_ts": "2026-10-06T04:30:00.200000+00:00", "recv_epoch": 1791261000.2, "bid": 101.45, "ask": 101.55,
               "age_s": 0.4}
        return {"ws": {"state": "connected", "connected": True}, "ticks": {str(t): row for t in tokens},
                "subscribed": list(tokens)}


def test_ticks_latest_answers_ready_json_with_the_same_body():
    app = create_app(SimpleNamespace(collector=_Col(), disabled=False))
    route = next(r for r in app.routes if isinstance(r, APIRoute) and r.path == "/ticks/latest")
    reply = asyncio.run(route.endpoint(tokens="7,8", tier="C"))
    assert isinstance(reply, Response)                # old: a dict, converted field by field on the event loop
    import json
    body = json.loads(reply.body)
    assert set(body) == {"ws", "ticks", "subscribed", "refused", "as_of"} and body["refused"] == []
    assert body["ticks"]["7"] == _Col().watch_view([7])["ticks"]["7"] and body["subscribed"] == [7, 8]
    assert reply.media_type == "application/json"


def test_a_failed_open_of_the_next_hour_file_loses_nothing_and_retires_the_old_file_once(tmp_path, monkeypatch):
    """Review 19 Nov: the finished hour file went to the syncer but stayed the writer's current handle; when opening the
    next hour's file failed (disk, permissions), the next append retired the same handle again and flushed it after the
    syncer had closed it. Now the handle belongs to the syncer alone and the next append simply tries the open again."""
    _Disk(monkeypatch)
    w = SpoolWriter(tmp_path, fsync_every_s=3600, background_sync=True)
    w.append(_tick(0, hour=10))
    blocked = tmp_path / "spool" / DAY.isoformat() / "ticks-11.ndjson"
    blocked.mkdir()                                   # opening it as a file fails
    try:
        w.append(_tick(1, hour=11))
        raise AssertionError("the open should have failed")
    except OSError:
        pass
    assert len(w._retired) == 1
    assert w.sync_now() == 1 and w._retired == []     # the old file is fsynced and closed once
    blocked.rmdir()
    assert w.append(_tick(2, hour=11)) == 2           # the writer carries on in the new file
    w.close()
    assert list(replay_spool(tmp_path, DAY)) == [_tick(0, 10), _tick(2, 11)]
