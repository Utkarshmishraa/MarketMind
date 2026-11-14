"""T-3585: a Kite text {"type": "error"} frame is not a lost connection. pykiteconnect's ``_parse_text_message`` calls
``_on_error(ws, 0, data)`` for it while the socket stays open (kiteconnect/ticker.py, "Custom error with websocket error
code 0"); the adapter used to report on_state("error") for it, so the Collector marked a gap and logged ws_disconnected.
Fails on the old code: the code-0 on_error reached on_state. A fake ticker only (no network, no Kite)."""
from __future__ import annotations

import logging

from collector import collector as coll
from collector.collector import KiteTickerAdapter
from collector.tests.test_collector import FakeKT


def _adapter():
    FakeKT.instances.clear()
    states = []
    ad = KiteTickerAdapter(credentials=lambda: ("acct", "k", "tok"), ticker_factory=FakeKT)
    ad.start([1], lambda t: None, lambda s, d: states.append((s, d)))
    return ad, FakeKT.instances[-1], states


def test_a_text_error_frame_is_not_a_lost_connection():
    _ad, kt, states = _adapter()
    kt.on_error(kt, 0, "Invalid subscription")
    assert states == []


def test_a_real_socket_error_and_a_token_error_still_count():
    _ad, kt, states = _adapter()
    kt.on_error(kt, 1006, "connection was closed uncleanly")
    kt.on_error(kt, 0, "TokenException: invalid token")
    assert [s for s, _ in states] == ["error", "session_invalid"]


def test_the_library_line_for_a_text_error_is_dropped_once_logged_by_us(caplog):
    lib = logging.getLogger(coll._OwnCloseFilter.LOGGER)
    with caplog.at_level(logging.ERROR, logger=coll._OwnCloseFilter.LOGGER):
        lib.error("Connection error: {} - {}".format(0, "Invalid subscription"))
        lib.error("Connection error: {} - {}".format(1006, "unclean"))
    assert [r.getMessage() for r in caplog.records] == ["Connection error: 1006 - unclean"]
