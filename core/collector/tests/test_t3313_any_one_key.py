"""T-3313 (owner 12 Nov 2026): the collector streams on ANY one Kite key, the one in the primary session file, re-read
at every connection start; swapping it to another Zerodha account is config only. A further registered account never
reaches the collector unless it is the key logged in (T-3391: test_t3391_stream_any_key.py). Fake ticker; no Kite."""
from __future__ import annotations

import inspect

from collector import collector as collector_mod
from collector.collector import KiteTickerAdapter
from shared.contracts.kite_session import active_session_credentials


class Ticker:
    made: list = []

    def __init__(self, api_key, access_token, reconnect=True):
        Ticker.made.append((api_key, access_token))

    def connect(self, threaded=True):
        pass

    def close(self, *a, **k):
        pass

    def stop_retry(self):
        pass


def test_t3313_the_stream_runs_on_account_a_alone_then_on_account_b_alone():
    held = {"creds": ("keyA", "tokA")}
    Ticker.made = []
    port = KiteTickerAdapter(credentials=lambda: held["creds"], ticker_factory=Ticker)
    port.start([256265], lambda ticks: None, lambda state, detail: None)
    port.stop()
    held["creds"] = ("keyB", "tokB")                 # the primary session file now holds account B's key
    port.start([256265], lambda ticks: None, lambda state, detail: None)
    port.stop()
    assert Ticker.made == [("keyA", "tokA"), ("keyB", "tokB")]


def test_t3313_the_stream_reads_the_key_that_runs_the_app():
    """T-3391: the collector's default reader is the one active-key reader (the book's key, else a logged-in tracked
    key); with one account registered that is the primary session, as T-3313 had it."""
    assert inspect.signature(KiteTickerAdapter.__init__).parameters["credentials"].default is active_session_credentials
    assert inspect.signature(collector_mod.Collector.__init__).parameters["credentials"].default is active_session_credentials
