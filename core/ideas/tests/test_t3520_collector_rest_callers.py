"""T-3520 (follow-up of T-3475): the remaining on-demand readers of the collector in the ideas service (the reliability
day's /capture/minutes, System > Data collection's /health, the signal-engine / scanner / indicators proxies, the
WebSocket option quotes, a card's /indicators read, Today's picks, the market context's ATR) kept asking the collector
while the rest cycle had stopped it for the night: a ConnectTimeout per read and an 'unreachable' on the page. Now each
asks shared.collector_state.resting first: no request, no failure, a plain 'resting' where a page shows it. Requests
resume at the pre-open. Fixed clocks (Fri 30 Oct 2026 18:00 IST after the confirmed rest, Mon 2 Nov 09:05 IST
pre-open), a temporary watchdog folder, mocked transports (no live service). Fails on the old code: every reader made
its request."""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest

import shared.session
from ideas import clock as clk, data_collection, loopback_url, reliability_day
from ideas.ideas import card_risk, ws_quotes
from ideas.tests.test_scanner_proxy import SCANNER_BODY, fake_httpx
from ideas.tests.test_signal_router import Harness, cfg_file  # noqa: F401  (fixture re-export)
from ideas.tests.test_t3475_collector_rest import RESTED, watchdog
from shared import collector_state

IST = shared.session.IST
FRI_EVENING = datetime(2026, 10, 30, 18, 0, tzinfo=IST)   # after the close and the collector's confirmed rest
MON_PRE_OPEN = datetime(2026, 11, 2, 9, 5, tzinfo=IST)


@pytest.fixture
def rested(tmp_path, monkeypatch):
    d = watchdog(tmp_path, RESTED)
    monkeypatch.setenv(collector_state.STATE_DIR_ENV, str(d))
    return d


def at(moment, coro_fn):
    async def run():
        with clk.use(clk.ManualClock(moment)):
            return await coro_fn()
    return asyncio.run(run())


def test_the_reliability_day_does_not_ask_for_the_minutes_while_the_collector_rests(rested, monkeypatch):
    calls = fake_httpx(monkeypatch, 200, {"minutes": {}})
    assert at(FRI_EVENING, lambda: reliability_day.read_engine_minutes("2026-10-30")) == (None, "collector resting")
    assert calls == []                                                         # old code: one GET /capture/minutes
    line = reliability_day.engine_resting(reliability_day.engine_minutes((None, "collector resting"), FRI_EVENING.date(),
                                                                         FRI_EVENING, shared.session.load()),
                                          FRI_EVENING.date(), FRI_EVENING, shared.session.load(), rested, None, None)
    assert line["status"] == "resting" and "resting" in line["why"].lower()
    at(MON_PRE_OPEN, lambda: reliability_day.read_engine_minutes("2026-11-02"))
    assert any(c[0] == "get" and "/capture/minutes" in c[1] for c in calls)   # the pre-open: asked again


def test_data_collection_does_not_ask_health_and_says_resting(rested, monkeypatch):
    asked = []
    monkeypatch.setattr(data_collection, "_engine_health", lambda: asked.append(1) or (None, "ConnectTimeout"))
    view = data_collection.collect(FRI_EVENING)
    assert asked == []                                                         # old code: one GET /health
    assert view["ticks"]["state"] == "resting" and "resting" in view["ticks"]["text"].lower()


def test_signal_router_proxies_say_resting_without_asking(rested, tmp_path, cfg_file, monkeypatch):
    calls = fake_httpx(monkeypatch, 200, SCANNER_BODY)
    h = Harness(tmp_path, cfg_file("observe"), clock=FRI_EVENING)
    scanner = h.call("GET", "/api/ideas/scanner").json()
    assert scanner["engine"] == "RESTING" and scanner["reason"] == "ENGINE_RESTING" and scanner["rising"] == []
    indicators = h.call("GET", "/api/ideas/indicators/RELIANCE")
    assert indicators.status_code == 503 and indicators.json()["detail"] == "collector resting"
    health = h.call("GET", "/api/ideas/signal-engine").json()["health"]
    assert health["status"] == "RESTING" and health["detail"] == "collector resting"
    assert [c for c in calls if c[0] == "get"] == []                           # old code: three engine GETs


def test_ws_quotes_and_card_indicators_are_not_asked_while_the_collector_rests(rested, monkeypatch):
    calls = fake_httpx(monkeypatch, 200, {"ltp": 1})
    opened = []

    def factory(timeout):
        opened.append(timeout)
        raise AssertionError("the collector was asked while it rests")

    contract = {"instrument_token": 12345, "tradingsymbol": "NIFTY25NOV22500CE"}
    assert at(FRI_EVENING, lambda: ws_quotes.fetch({"NIFTY25NOV22500CE": contract}, factory)) == {}
    assert opened == [] and ws_quotes.LAST_FAILURE.get() is None   # a rest is not a failure: no WARN, REST answers
    assert at(FRI_EVENING, lambda: card_risk.indicators("NIFTY")) is None
    assert calls == []                                                         # old code: one GET /indicators


def test_picks_board_says_resting_and_makes_no_engine_read(rested, tmp_path):
    from ideas.tests.test_picks import make_service
    asked = []

    async def fetch(path):
        asked.append(path)
        return None

    service, _ = make_service(tmp_path, fetch, when=FRI_EVENING)
    view = asyncio.run(service.evaluate(force=True, persist=False))
    assert asked == []                                                         # old code: GET /scanner
    assert view["engine"] == "RESTING"
    assert any("resting" in n for n in view.get("notes") or [])


def test_market_context_skips_the_atr_read_while_the_collector_rests(rested):
    from ideas.tests.test_market_context import insight, service
    requests: list[str] = []
    svc = service(insight(requests, engine={"tf": {"15m": {"atr14": 40.0}}}))
    body = at(FRI_EVENING, lambda: svc._fetch("NIFTY"))
    assert body["available"] and body.get("atr") is None
    assert not [u for u in requests if ":8005" in u]                           # old code: GET /indicators/NIFTY
    requests.clear()
    at(MON_PRE_OPEN, lambda: svc._fetch("NIFTY"))
    assert [u for u in requests if ":8005" in u]                               # the pre-open: asked again
