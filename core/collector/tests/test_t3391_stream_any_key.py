"""T-3391 (owner 12 Nov 2026 18:30): the collector's stream runs on whichever Kite key is logged in: the book's key
first, else the tracked one, re-read at every connection start. Code only: it reaches the live collector with an
off-market collector deploy. Temp session files with placeholder values, fake ticker; no Kite."""
from __future__ import annotations

from collector.collector import KiteTickerAdapter
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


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


def test_t3391_the_stream_runs_on_the_tracked_key_alone_then_moves_to_the_book(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    primary, book = tmp_path / "session.env", tmp_path / "session.second.env"
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(primary))
    monkeypatch.delenv("SERVER_KITE_ENV_FILE_SECOND", raising=False)
    primary.write_text("ZERODHA_API_KEY=keyO\nZERODHA_ACCESS_TOKEN=tokO\n", encoding="utf-8")
    Ticker.made = []
    port = KiteTickerAdapter(ticker_factory=Ticker)            # the default reader: the key that runs the app
    port.start([256265], lambda ticks: None, lambda state, detail: None)
    port.stop()
    book.write_text("ZERODHA_API_KEY=keyM\nZERODHA_ACCESS_TOKEN=tokM\n", encoding="utf-8")   # the book logs in
    port.start([256265], lambda ticks: None, lambda state, detail: None)
    port.stop()
    assert Ticker.made == [("keyO", "tokO"), ("keyM", "tokM")]    # old code: the primary file only, so tokO twice
