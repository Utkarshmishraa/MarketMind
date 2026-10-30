"""T-1267 (diagnosis T-1265, 21 Oct session: desk monitor p50 1.3 s / p95 4.1 s in market hours).

Root causes pinned here: (1) the /monitor GET valued open option legs through the waiting quote read, so every rebuild
with an open leg waited for Insight's option-quote fetch (up to its 2 s OPTION_QUOTE_WAIT, the shared Kite quote budget
being full); (2) the full, desk and app-shell polls were separate builds of the same state with a 2 s reuse window and
the shell had no compact body to revalidate. Now: the GET reads exit quotes from the cache / WebSocket only (one
background refresh, the worker pass refreshes), each served quote says how old it is; one build serves every view for
MONITOR_REUSE_SECONDS; view=alerts is a compact body with its own ETag / 304.

Every position, quote and alert here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import logging
import time as _time
from types import SimpleNamespace

import pytest

from orchestrator import clock as clk
from orchestrator.ideas import liquidity, monitor, ws_quotes
from orchestrator.ideas.router import monitor_view
from orchestrator.ideas.router import shared as router_shared
from orchestrator.tests.test_monitor_links import at, position
from orchestrator.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

MONITOR = "/api/orchestrator/monitor"
PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
LEG = {"tradingsymbol": "IEX26OCT107PE", "strike": 107.0, "option_type": "PE", "lot_size": 4350}


def _quote(symbol="IEX26OCT107PE", at_="10:04:50"):
    return {"tradingsymbol": symbol, "source": "KITE_LIVE", "timestamp": at(at_).isoformat(), "lot_size": 4350,
            "strike": 107.0, "option_type": "PE",
            "leg": {"tradingsymbol": symbol, "bidprice": 1.99, "askPrice": 2.05, "lastPrice": 2.05,
                    "totalTradedVolume": 21750, "openInterest": 208800}}


@pytest.fixture
def slow_insight(monkeypatch):
    """Insight's option-quote batch takes 2 s (the OPTION_QUOTE_WAIT deadline hit on every 21 Oct read), then answers."""
    calls = []

    async def load_batch(symbols, client_factory):
        calls.append(list(symbols))
        await asyncio.sleep(2.0)
        now = clk.monotonic()
        answers = {s: (_quote(s), None) for s in symbols}
        for s, answer in answers.items():
            liquidity.CACHE[liquidity._quote_key(s)] = (now, answer)
        return answers

    async def no_ws(contracts, client_factory=None, timeout=1.5, **_kw):   # T-1148: display reads pass quiet=True
        return {}
    monkeypatch.setattr(liquidity, "_load_batch", load_batch)
    monkeypatch.setattr(ws_quotes, "fetch", no_ws)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    return calls


def test_no_wait_read_answers_at_once_and_starts_one_background_refresh(slow_insight):
    """Old code (the only read): the caller waited for the 2 s batch."""
    async def run():
        t = _time.monotonic()
        first = await liquidity.prefetch_contract_quotes([LEG], wait=False)
        took = _time.monotonic() - t
        again = await liquidity.prefetch_contract_quotes([LEG], wait=False)   # the flight is still running
        return first, again, took
    first, again, took = asyncio.run(run())
    assert took < 0.5, took
    quote, reason = first["IEX26OCT107PE"]
    assert quote is None and "being fetched in the background" in reason
    assert again["IEX26OCT107PE"][0] is None
    assert len(slow_insight) == 1                       # one background batch, shared, never one per read


def test_no_wait_read_labels_cached_and_stale_cached_quotes_with_their_age(slow_insight, monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(clk, "monotonic", lambda: clock["t"])   # T-1388: the clock seam
    liquidity.CACHE[liquidity._quote_key("IEX26OCT107PE")] = (1000.0, (_quote(), None))

    async def read():
        return (await liquidity.prefetch_contract_quotes([LEG], wait=False))["IEX26OCT107PE"]
    clock["t"] = 1004.0                                  # inside the 10 s TTL
    quote, _ = asyncio.run(read())
    assert quote["cache_read"] == {"read": "CACHE", "cache_age_s": 4.0} and slow_insight == []
    clock["t"] = 1030.0                                  # expired, inside the serve-stale window
    quote, _ = asyncio.run(read())
    assert quote["cache_read"] == {"read": "STALE_CACHE", "cache_age_s": 30.0}
    assert quote["timestamp"] == at("10:04:50").isoformat()   # its own exchange time, never restamped
    assert len(slow_insight) == 1                        # and a refresh was started
    clock["t"] = 1100.0                                  # past the window: nothing is shown as a price
    assert asyncio.run(read())[0] is None


def test_waiting_read_is_unchanged(slow_insight):
    """The worker pass and the approval-queue annotation still wait for the batch (no gate input changes)."""
    answer = asyncio.run(liquidity.prefetch_contract_quotes([LEG]))
    assert answer["IEX26OCT107PE"][0]["leg"]["bidprice"] == 1.99 and "cache_read" not in answer["IEX26OCT107PE"][0]


def _open_leg(monkeypatch):
    leg = {**position("pI", "IEX26OCT107PE", "09:30", ltp=2.05), "lot_size": 4350, "quantity": 4350}

    async def tracker(url, timeout):
        return {"items": [dict(leg)], "day": {"trades": 0}, "sync": {"last_sync_at": at("10:04:55").isoformat()}}, None
    monkeypatch.setattr(monitor, "tracker_positions", tracker)


def test_monitor_get_with_an_open_leg_never_waits_for_the_quote_and_labels_it(realistic, slow_insight, monkeypatch,
                                                                             caplog):  # noqa: F811
    """Old code: the GET awaited the 2 s batch (build p50 2.56 s live); the stage had no name in the slow log."""
    c, _store = realistic
    _open_leg(monkeypatch)
    monkeypatch.setattr(monitor_view, "MONITOR_SLOW_SECONDS", 0.0)
    t = _time.monotonic()
    with caplog.at_level(logging.WARNING, logger=monitor_view.__name__):
        response = c.get(MONITOR, params={"view": "desk"})
    took = _time.monotonic() - t
    assert response.status_code == 200 and took < 1.5, took
    row = response.json()["active"][0]
    assert row["exit_value"]["basis"] == "LTP" and row["exit_value"]["price"] == 2.05   # labelled fallback, not live
    assert "being fetched in the background" in row["exit_value"]["reason"]
    assert len(slow_insight) == 1
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("monitor_build_slow"))
    assert "build.exit_values=" in line, line


def test_monitor_get_serves_a_stale_cached_exit_quote_marked_stale(realistic, slow_insight, monkeypatch):  # noqa: F811
    c, _store = realistic
    _open_leg(monkeypatch)
    liquidity.CACHE[liquidity._quote_key("IEX26OCT107PE")] = (clk.monotonic() - 30.0, (_quote(), None))
    exit_value = c.get(MONITOR).json()["active"][0]["exit_value"]
    assert exit_value["basis"] == "BEST_BID" and exit_value["price"] == 1.99
    assert exit_value["stale"] is True and exit_value["quote_read"]["read"] == "STALE_CACHE"
    assert exit_value["quote_read"]["cache_age_s"] >= 30.0
    assert exit_value["as_of"] == at("10:04:50").isoformat() and exit_value["age_s"] == 10.0


def test_worker_pass_refreshes_the_exit_quotes(monkeypatch):
    from orchestrator.ideas import early_exit as ee
    seen = {}

    async def build(*args, **kwargs):
        seen.update(kwargs)
        return {"active": []}
    asyncio.run(ee.run_once(SimpleNamespace(mode="LIVE"), None, build=build))
    assert seen.get("quotes") is liquidity.prefetch_contract_quotes   # the waiting read (old code: no quotes at all)


def _count_builds(monkeypatch) -> list:
    calls, real = [], monitor.build_monitor

    async def counted(*a, **k):
        calls.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(monitor, "build_monitor", counted)
    return calls


def test_full_desk_and_alerts_views_share_one_build(realistic, monkeypatch):  # noqa: F811
    """Old code: one build per (mode, segment, view): the shell's full poll and the desk poll rebuilt the same state."""
    c, _store = realistic
    calls = _count_builds(monkeypatch)
    full, desk, alerts = c.get(MONITOR), c.get(MONITOR, params={"view": "desk"}), c.get(MONITOR, params={"view": "alerts"})
    assert [r.status_code for r in (full, desk, alerts)] == [200, 200, 200]
    assert len(calls) == 1
    assert full.json()["as_of"] == desk.json()["as_of"] == alerts.json()["as_of"]
    assert c.get(MONITOR, params={"view": "desk"}).content == desk.content and len(calls) == 1
    assert router_shared.MONITOR_REUSE_SECONDS == 5.0    # old: 2 s


def test_alerts_view_is_compact_with_its_own_etag_and_304(realistic, monkeypatch):  # noqa: F811
    """Old code: view=alerts was refused (422); the shell had only the full body to poll."""
    c, store = realistic
    store.inbox.accept(event_id="p-stop", source="TRACKER", category="PERSONAL_TRADE", title="STOP_HIT · X",
                       message="SIMULATED", payload={"event_type": "STOP_HIT", "position_id": "p1"},
                       event_at=at("10:01").isoformat(), status="ALERT_ONLY")
    first = c.get(MONITOR, params={"view": "alerts"})
    assert first.status_code == 200, first.text
    body = first.json()
    # T-1269: the rows the shell evaluates, under the full body's key names (contract: test_t1269_alerts_view_contract)
    assert body["view"] == "alerts" and "closed_today" not in body and set(body["queue"]) == {"items"}
    assert any(a["event_id"] == "p-stop" for a in body["alerts"])
    assert len(first.content) < 4000, len(first.content)
    etag = first.headers["etag"]
    assert etag.startswith('"alerts-')
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    again = c.get(MONITOR, params={"view": "alerts"}, headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == etag
    store.inbox.accept(event_id="p-stop-2", source="TRACKER", category="PERSONAL_TRADE", title="STOP_HIT · Y",
                       message="SIMULATED", payload={"event_type": "STOP_HIT", "position_id": "p2"},
                       event_at=at("10:03").isoformat(), status="ALERT_ONLY")
    changed = c.get(MONITOR, params={"view": "alerts"}, headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    assert len(changed.json()["alerts"]) == len(body["alerts"]) + 1
