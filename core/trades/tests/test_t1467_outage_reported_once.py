"""T-1467: a brief outage is ONE warning and one recovery line, not one warning per poll (Tracker side).

Live 23 Oct 12:25-12:31 IST (trades): 21 'Your Kite positions could not be read (is Kite logged in?)' lines
(ConnectError / ReadTimeout / ConnectTimeout from the Tracker's own read of the MarketMind server) and 2 'Order history
poll failed'. The cause was outside the code: the Docker host stalled (the host watchdog saw 0 containers at 12:27:43;
trades and market-data lines carry the same Docker timestamps to the millisecond, flushed together after the stall),
and both recovered on their own at their normal poll cadence (the retry path is the next poll). The code fault was the
reporting: every failed poll warned, nothing said when it ended, and the positions line blamed the Kite login for a
connection error. Now one WARN per outage with the error and the next try, repeats counted, and a recovery line.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import httpx

from shared.observability.console_text import text_line
from trades import order_history
from trades.tests.test_t400_alerts import NOW, open_b
from trades.tests.test_t408_watch_lost_restart import Down, make, poll


def _console(record) -> str:
    return text_line({"level": record.levelname, "message": record.getMessage(), "fields": {}})


def test_t1467_positions_outage_warns_once_and_logs_recovery(tmp_path, caplog):
    up = Down()
    open_b(up)
    repo, cfg, tracker = make(tmp_path, up)
    poll(tracker, up, NOW)
    up.refused = True
    with caplog.at_level(logging.INFO, logger="trades.personal_trades"):
        for k in range(1, 6):   # five failed polls ~3 s apart (the live pattern: one warning each before)
            poll(tracker, up, NOW + timedelta(seconds=3 * k))
        up.refused = False
        poll(tracker, up, NOW + timedelta(seconds=18))
    mine = [r for r in caplog.records if r.getMessage().startswith("personal_positions_unavailable")]
    warnings = [r for r in mine if r.levelno == logging.WARNING]
    assert len(warnings) == 1   # old code: 5
    line = _console(warnings[0])
    # T-3807: the class name in brackets, the retry state as plain clauses
    assert line.startswith("WARN  Your Kite positions could not be read: could not connect [ConnectError]; trying again in 3 s; "
                           "the last good positions stay on screen; said once until it works again")
    assert "is Kite logged in" not in line
    [recovered] = [r for r in mine if r.levelno == logging.INFO]
    assert recovered.getMessage().startswith("personal_positions_unavailable_recovered failures=5 ")
    assert "Your Kite positions are read again (5 failed reads" in _console(recovered)
    assert tracker.state["last_sync_status"] == "OK"


def test_t1467_order_history_outage_warns_once_and_logs_recovery(tmp_path, caplog, monkeypatch):
    up = Down()
    repo, cfg, _ = make(tmp_path, up)
    recorder = order_history.OrderRecorder(repo, cfg)
    results = iter([httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.ConnectError("refused"), None])

    async def poll_once(now=None):
        outcome = next(results)
        if outcome is not None:
            raise outcome
        return {}

    passes = {"n": 0}

    async def sleep(seconds):
        passes["n"] += 1
        if passes["n"] >= 4:
            raise asyncio.CancelledError

    recorder.poll_once = poll_once
    monkeypatch.setattr(order_history.asyncio, "sleep", sleep)
    with caplog.at_level(logging.INFO, logger=order_history.log.name):
        try:
            asyncio.run(recorder.worker())
        except asyncio.CancelledError:
            pass
    mine = [r for r in caplog.records if r.getMessage().startswith("order_history_poll_failed")]
    assert [r.levelno for r in mine] == [logging.WARNING, logging.INFO]   # old code: three warnings, no recovery
    assert "error=ConnectError next_try_s=120" in mine[0].getMessage()
    assert mine[1].getMessage().startswith("order_history_poll_failed_recovered failures=3 ")
