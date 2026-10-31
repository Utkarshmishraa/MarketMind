"""Spec 16 (market data): one line per subscription change, one gap_detected per gap (was two: collector + handler),
a persistence error is logged before the run stops; a lease renewal or an idle pass logs nothing. SIMULATED feed."""
from __future__ import annotations

import logging

import pytest

from signal_engine.tests.test_collector import make


def _events(caplog, name):
    return [r for r in caplog.records if getattr(r, "log_event", "") == name]


def test_watch_subscription_change_is_one_line_and_a_renewal_is_silent(tmp_path, caplog):
    c, _port, _spool = make(tmp_path)
    caplog.set_level(logging.INFO, logger="signal_engine.collector")
    c.want([5001, 5002])
    c._apply_watch()
    c.want([5001, 5002])   # renewal: nothing changes
    c._apply_watch()
    (line,) = _events(caplog, "watch_subscription_changed")
    assert line.log_fields == {"added": 2, "dropped": 0, "watching": 2, "cap": c.watch_max}


def test_a_reconnect_gap_with_a_handler_is_logged_once_by_the_handler(tmp_path, caplog):
    seen = []
    c, _port, _spool = make(tmp_path, on_gap=seen.append)
    caplog.set_level(logging.INFO, logger="signal_engine.collector")
    c._on_state("connected", "")
    c._apply_states()
    c._seen.add("AAA")
    c._last_tick_at = c._clock() - 600
    c._on_state("disconnected", "1006")
    c._apply_states()
    c._on_state("connected", "")
    c._apply_states()
    assert seen and _events(caplog, "gap_detected") == []   # the handler (signal_engine/service._on_gap) logs it
    assert len(_events(caplog, "ws_reconnected")) <= 1


def test_a_spool_write_error_is_logged_once_then_raised(tmp_path, caplog, monkeypatch):
    c, _port, spool = make(tmp_path)
    caplog.set_level(logging.INFO, logger="signal_engine.collector")

    def broken(_ticks):
        raise OSError("SIMULATED disk full")
    monkeypatch.setattr(spool, "append_many", broken)
    c._on_tick([{"instrument_token": 11, "last_price": 101.0, "exchange_timestamp": None}])
    with pytest.raises(OSError):
        c._drain_once(lambda _t: None)
    (line,) = _events(caplog, "tick_persist_failed")
    assert line.levelno == logging.WARNING and line.log_fields == {"error": "OSError", "ticks": 1}


def test_ticks_a_spool_write_error_lost_become_a_refilled_gap(tmp_path, monkeypatch):
    """T-2494: the drained batch reached neither disk nor the bars; it used to vanish with no gap and no count."""
    from signal_engine.tests.fake_ticker import ist, kite_tick
    events, clock = [], [ist(2026, 10, 6, 10, 0, 40).timestamp()]
    c, _port, spool = make(tmp_path, on_gap=events.append, clock=lambda: clock[0])

    def broken(_ticks):
        raise OSError("SIMULATED disk full")
    real = spool.append_many
    monkeypatch.setattr(spool, "append_many", broken)
    c._on_tick([kite_tick(11, ist(2026, 10, 6, 10, 0, 30), 101.0)])
    with pytest.raises(OSError):
        c._drain_once(lambda _t: None)
    monkeypatch.setattr(spool, "append_many", real)
    assert c.dropped == 1
    clock[0] = ist(2026, 10, 6, 10, 1, 1).timestamp()                     # the 10:00 minute has closed
    (ev,) = c._flush_overflow()
    assert ev.cause == "queue_overflow" and ev.symbols == ("AAA",) and ev.minutes == (ist(2026, 10, 6, 10, 0),)
    assert events == [ev]
