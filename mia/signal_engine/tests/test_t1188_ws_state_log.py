"""T-1188 (spec 16): one INFO line per Kite feed connect with the subscribed counts; ticks never log at INFO."""
from __future__ import annotations

import logging

from signal_engine.tests.test_collector import make


def test_each_connect_logs_one_line_with_subscription_counts_and_ticks_log_nothing(tmp_path, caplog):
    c, _port, _spool = make(tmp_path)
    caplog.set_level(logging.INFO, logger="signal_engine.collector")
    c._on_state("connected", "")
    c._apply_states()
    c._on_state("disconnected", "1006 closed")
    c._on_state("connected", "")
    c._apply_states()
    connected = [r for r in caplog.records if getattr(r, "log_event", "") == "ws_connected"]
    assert len(connected) == 2
    assert connected[0].log_fields == {"subscribed": len(c.universe.tokens), "watch": 0, "reconnects": 0,
                                       "pinned": len(c._pinned)}   # T-1314: the pinned core count
    assert connected[1].log_fields["reconnects"] == 1
    before = len(caplog.records)
    c._apply_states()   # no state change -> no line
    assert len(caplog.records) == before
