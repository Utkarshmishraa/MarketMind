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
