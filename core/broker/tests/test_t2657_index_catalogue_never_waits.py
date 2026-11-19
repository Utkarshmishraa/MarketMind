"""T-2657: the index catalogue read (GET /kite/dashboard/indices) never waits on a list rebuild while a last good
catalogue exists.

Root cause (perf probe 2 Nov: p50 1.8 ms, p95 760 ms): the first read of a session day, and the first after every
restart, fetched and parsed the whole NSE instrument dump on the request path. Now the last good catalogue (memory,
else its disk copy) is served at once, STALE when it is an earlier session's, while ONE background rebuild reads the
list; it is built once per list version, and the list is still read once per session day. All rows are SIMULATED.
"""
from __future__ import annotations

import json
import threading

import pytest

from src.services import instrument_catalogue as ic
from src.services.market_data import dashboard_market as market

TODAY = "2026-10-19"      # a Monday session
EARLIER = "2026-10-16"    # the Friday before

ROWS = [{"instrument_token": "256265", "tradingsymbol": "NIFTY 50", "name": "", "segment": "INDICES"},
        {"instrument_token": "260105", "tradingsymbol": "NIFTY BANK", "name": "", "segment": "INDICES"},
        {"instrument_token": "738561", "tradingsymbol": "RELIANCE", "name": "RELIANCE", "segment": "NSE"}]


@pytest.fixture()
def slow_list(monkeypatch):
    """The instrument list read blocks until ``release`` is set (a slow rebuild); every read is counted."""
    release, calls, started = threading.Event(), [], threading.Event()

    def fetch(exchange, client=None):
        calls.append(exchange)
        started.set()
        release.wait(10)
        return list(ROWS)

    monkeypatch.setattr(ic, "_fetch_catalogue", fetch)
    monkeypatch.setattr(ic, "_ist_day", lambda: TODAY)
    yield release, calls, started
    release.set()


def _store_earlier():
    market._catalogue_path().write_text(json.dumps({
        "schema_version": 1, "as_of": f"{EARLIER}T10:00:00+00:00", "ist_day": EARLIER, "source": "KITE_INSTRUMENTS",
        "mode": "MONITOR_ONLY", "indices": [{"instrument_token": 256265, "provider_symbol": "NSE:NIFTY 50",
                                             "symbol": "NIFTY 50", "display_name": "NIFTY 50", "has_members": True}]}),
        encoding="utf-8")


def _read_within(seconds: float) -> dict:
    out: dict = {}
    reader = threading.Thread(target=lambda: out.update(answer=market.catalogue()), daemon=True)
    reader.start()
    reader.join(seconds)
    assert not reader.is_alive(), "the catalogue read waited on the slow list rebuild"
    return out["answer"]


def test_a_slow_rebuild_does_not_delay_a_concurrent_read(slow_list):
    """Fails on the old code: catalogue() read the list inline, so the read blocked until the slow fetch ended."""
    release, calls, started = slow_list
    _store_earlier()                                   # the last good catalogue from before the restart
    first = _read_within(1.0)
    assert [r["symbol"] for r in first["indices"]] == ["NIFTY 50"]
    assert first["ist_day"] == EARLIER and first["quality"] == "STALE" and EARLIER in first["stale_reason"]
    again = _read_within(1.0)                          # a second read while the rebuild still runs
    assert again["ist_day"] == EARLIER
    # the rebuild thread runs on its own schedule: under a loaded gate it may not have reached the list read when the
    # second answer is already back (17 Nov gate: calls == []), so wait (bounded) for it to be IN the read
    assert started.wait(5), "the background rebuild never read the list"
    assert calls == ["NSE"]                            # one rebuild, not one per read
    release.set()
    market._catalogue_state["worker"].join(5)
    fresh = market.catalogue()
    assert fresh["ist_day"] == TODAY and "quality" not in fresh
    assert [r["symbol"] for r in fresh["indices"] if r.get("exchange") != "BSE"] == ["NIFTY 50", "NIFTY BANK"]   # T-4008: plus BSE rows
    assert calls == ["NSE"]                            # the list is still read once per session day
    stored = json.loads(market._catalogue_path().read_text(encoding="utf-8"))
    assert stored["ist_day"] == TODAY and len([r for r in stored["indices"] if r.get("exchange") != "BSE"]) == 2   # the next restart starts from today's


def test_built_once_per_list_version(slow_list):
    release, calls, _started = slow_list
    release.set()
    first = market.catalogue()                         # nothing stored anywhere: the first ever read waits once
    assert first is market.catalogue() and calls == ["NSE"]
    ic.refresh_instruments("NSE")                      # a new list version (new as_of)
    rebuilt = market.catalogue()
    assert rebuilt is not first and rebuilt["as_of"] == ic.cached_instrument_catalogue("NSE")["as_of"]


def test_a_failed_rebuild_keeps_serving_the_last_good_catalogue(monkeypatch):
    def down(exchange, client=None):
        raise ic.InstrumentsUnavailable("Insight data instrument list unreadable (ConnectError)")

    monkeypatch.setattr(ic, "_fetch_catalogue", down)
    monkeypatch.setattr(ic, "_ist_day", lambda: TODAY)
    _store_earlier()
    assert market.catalogue()["quality"] == "STALE"
    market._catalogue_state["worker"].join(5)
    assert market.catalogue()["ist_day"] == EARLIER   # never a 503 while a last good one exists
