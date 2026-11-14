"""T-3584: Kite's text "message" / "error" events on the live stream reach the operations log (shared.observability
records with log_event / log_fields), redacted; ticks and order postbacks never log. Kite Connect v3 WebSocket,
https://kite.trade/docs/connect/v3/websocket/ (retrieved 2026-11-14): text messages are JSON {"type", "data"}.

Fails on the old code: the adapter set no ``on_message`` on the ticker, so these events were dropped unseen.
A fake ticker only (no network, no Kite)."""
from __future__ import annotations

import json
import logging

from collector import collector as coll
from collector.collector import KiteTickerAdapter
from collector.tests.test_collector import FakeKT


def _adapter():
    FakeKT.instances.clear()
    ad = KiteTickerAdapter(credentials=lambda: ("acct", "k", "tok-secret"), ticker_factory=FakeKT)
    ad.start([1], lambda t: None, lambda s, d: None)
    return ad, FakeKT.instances[-1]


def _events(caplog, name):
    return [r for r in caplog.records if getattr(r, "log_event", "") == name]


def test_broker_message_and_error_are_logged_redacted(caplog):
    ad, kt = _adapter()
    caplog.set_level(logging.INFO, logger="collector.collector")
    kt.on_message(kt, json.dumps({"type": "message", "data": "Exchange notice"}).encode(), False)
    kt.on_message(kt, json.dumps({"type": "error", "data": "bad access_token=tok-secret"}), False)
    (msg,) = _events(caplog, "kite_ws_message")
    assert msg.log_fields == {"kind": "message", "account": "acct", "text": "Exchange notice", "dropped_before": 0}
    (err,) = _events(caplog, "kite_ws_error_message")
    assert err.levelno == logging.WARNING and "tok-secret" not in err.log_fields["text"]
    assert "tok-secret" not in caplog.text


def test_ticks_orders_and_junk_never_log(caplog):
    ad, kt = _adapter()
    caplog.set_level(logging.DEBUG, logger="collector.collector")
    kt.on_message(kt, b"\x00\x01binary", True)
    kt.on_message(kt, json.dumps({"type": "order", "data": {"order_id": "1"}}), False)
    kt.on_message(kt, "not json", False)
    assert not _events(caplog, "kite_ws_message") and not _events(caplog, "kite_ws_error_message")


def test_a_flood_is_bounded_and_counted(caplog, monkeypatch):
    ad, kt = _adapter()
    caplog.set_level(logging.INFO, logger="collector.collector")
    clock = [1000.0]
    monkeypatch.setattr(coll.time, "monotonic", lambda: clock[0])
    for _ in range(coll.BROKER_TEXT_PER_MINUTE + 5):
        kt.on_message(kt, json.dumps({"type": "message", "data": "x"}), False)
    assert len(_events(caplog, "kite_ws_message")) == coll.BROKER_TEXT_PER_MINUTE
    clock[0] += 61
    kt.on_message(kt, json.dumps({"type": "message", "data": "y"}), False)
    assert _events(caplog, "kite_ws_message")[-1].log_fields["dropped_before"] == 5
