"""T-3520 (follow-ups of T-3475 and T-3485).

1. The Tracker's remaining collector readers: the order-update stream (OrderUpdateFeed, mode events) retried every 2 s
   all night and logged its failure, and the positions pass read each underlying's /indicators from the collector.
   While the rest cycle has stopped the collector (shared.collector_state, on the Tracker's calendar) neither asks:
   the stream's state reads "resting" with no failure line, the underlying reads "collector resting". Requests resume
   at the pre-open. Fixed clocks, a temporary watchdog folder, mocked transports (SIMULATED, no live service).
2. personal_levels._check_levels still opened two connect blocks on the event loop (the stop / target emits and the
   trail emit): a slow database froze every tick and page read. Both now run on a worker thread (asyncio.to_thread),
   in the same order, inside the pass's lock, through Repository.connect(). An asyncio heartbeat and a repository that
   records which thread connects prove it.
Fails on the old code: OrderUpdateFeed had no ``rested``, _underlying asked the collector, and _check_levels connected
on the loop thread."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, time as dtime
from types import SimpleNamespace

import httpx

from shared import collector_state
from trades import account_reads, stop_read
from trades.account_reads import AccountReadsConfig, OrderUpdateFeed
from trades.personal_config import collector_resting
from trades.personal_sync import SyncMixin
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import NOW, Upstream
from trades.tests.test_t3485_sync_off_loop import MAX_GAP_S, SLOW_S, heartbeat_during

FRI, MON = date(2026, 10, 30), date(2026, 11, 2)


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, dtime.fromisoformat(hhmm), IST)


def rest_folder(tmp_path, monkeypatch):
    (tmp_path / "state.json").write_text(json.dumps({"rest": {"collector_rested_session": "2026-10-30",
                                                              "collector_rest_confirmed": "2026-10-30"}}),
                                         encoding="utf-8")
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(tmp_path))
    return tmp_path


def counting(calls: list, status: int = 503, body: dict | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(status, json=body or {})
    return httpx.MockTransport(handler)


# ── 1. the order-update stream and the underlying read ──────────────────────────────────────────────────────────────
def test_the_order_update_stream_opens_nothing_and_logs_nothing_while_the_collector_rests(tmp_path, monkeypatch,
                                                                                           caplog):
    rest_folder(tmp_path, monkeypatch)
    cfg, calls, clock, downs = PersonalConfig(), [], {"now": ist(FRI, "18:00")}, []
    feed = OrderUpdateFeed("http://collector:8005", AccountReadsConfig(), transport=counting(calls), retry_s=0.01,
                           rested=lambda: collector_resting(clock["now"], cfg, reader="trades.order_updates"))

    async def drive():
        task = asyncio.create_task(feed.run(lambda updates: asyncio.sleep(0), on_down=lambda: downs.append(1)))
        await asyncio.sleep(0.2)
        assert calls == []                                                   # old code: a GET every retry_s
        assert feed.state()["state"] == "resting" and feed.state()["error"] is None and not feed.healthy()
        assert downs == [1]                                                  # one wake to today's cadence, not one per try
        clock["now"] = ist(MON, "09:05")                                     # the pre-open: asked again
        await asyncio.sleep(0.2)
        feed.stop()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    with caplog.at_level(logging.INFO, logger=account_reads.__name__):
        asyncio.run(drive())
    assert calls and feed.state()["state"] == "down"
    assert sum("tracker_order_updates_down" in r.getMessage() for r in caplog.records) == 0   # never connected


def test_the_underlying_read_says_collector_resting_without_asking(tmp_path, monkeypatch):
    rest_folder(tmp_path, monkeypatch)
    calls: list = []
    me = SimpleNamespace(cfg=PersonalConfig())

    async def read(at):
        async with httpx.AsyncClient(transport=counting(calls)) as client:
            return await SyncMixin._underlying(me, client, "NIFTY", at)

    got = asyncio.run(read(ist(FRI, "18:00")))
    assert calls == [] and got["reason"] == "collector resting" and got["ltp"] is None   # old code: GET /indicators
    asyncio.run(read(ist(MON, "09:05")))
    assert calls and calls[0].startswith("/indicators/")


# ── 2. the level emits off the event loop ───────────────────────────────────────────────────────────────────────────
class ThreadRepository(TradeRepository):
    """Once ``slow`` is set every connect() waits SLOW_S on its thread and records whether it ran on the loop's thread."""
    slow = False

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.on_loop: list[bool] = []

    @contextmanager
    def connect(self):
        if self.slow:
            self.on_loop.append(threading.current_thread() is threading.main_thread())
            time.sleep(SLOW_S)
        with super().connect() as conn:
            yield conn


def test_the_stop_target_and_trail_emits_run_off_the_event_loop_in_order(tmp_path, monkeypatch):
    repo = ThreadRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler))
    tracker.initialize()
    upstream.clock, upstream.fills = NOW, []
    asyncio.run(tracker.sync_once(NOW, price_alerts=False))
    pos = next(p for p in tracker._stored_open().values() if p.get("kind") == "OPTION" and p["side"] == "BUY")
    pos.update(ltp=61.0, peak=51.0, trail_state={**pos["trail_state"], "peak": 51.0})   # through T1 (60): a trail rung

    async def nothing(*_a, **_k):
        return None

    async def no_read(*_a, **_k):
        return stop_read.Read()

    async def trail_answer(_client, _pos, trail_state=None, plan_check=False):
        return {"status": "AVAILABLE", "trailing": {"moved": True, "trailing_stop": 51.0, "state": {"peak": 61.0}}}

    monkeypatch.setattr(tracker, "_stop_near_inputs", nothing)   # the price reads are their own suites
    monkeypatch.setattr(tracker, "_read_stop", no_read)
    monkeypatch.setattr(tracker, "_at_line", nothing)
    monkeypatch.setattr(tracker, "_levels", trail_answer)
    emitted: list[str] = []
    emit = tracker._emit

    def record(conn, p, kind, *a, **k):
        emitted.append(kind)
        return emit(conn, p, kind, *a, **k)

    monkeypatch.setattr(tracker, "_emit", record)
    repo.slow = True

    async def check():
        async with tracker._client() as client:
            await tracker._check_levels(client, pos, NOW)

    gap, _ = asyncio.run(heartbeat_during(check))
    assert emitted and emitted[0].startswith("TARGET_1") and emitted[-1] == "TRAIL_MOVED"   # same order as before
    assert pos["current_stop"] == 51.0
    assert len(repo.on_loop) >= 2 and not any(repo.on_loop)               # old code: both blocks on the loop thread
    assert gap < MAX_GAP_S, f"the loop stopped for {gap:.3f} s"
