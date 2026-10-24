"""T-1568 (23 Oct session: 47 decisions event-loop stalls over 2 s, review 24 Oct): work the decisions event loop did
again and again although its input had not changed. Each test fails on the old code:

* ``IdeasService.catalogue`` rebuilt tokens + ~90k option contracts from the same WatchMarket row list on the loop for
  every signal and pass (the 3.2 s 'ideas/service.py:471 catalogue' stall): now once per row list, in a worker thread;
* ``IdeasService.params`` parsed config/ideas.yaml (22 KB) on the loop on every call: now once per file content;
* ``MarketSessionEngine()`` passed the default calendar as an explicit path, a second market_schedule cache key, so it
  and every plain ``market_schedule.load()`` evicted each other and the schedule YAML was parsed again on the loop;
* the last three direct ``httpx.AsyncClient`` reads (the Tracker positions) built a TLS context each (CA bundle,
  ~30-40 ms of loop CPU): they share loopback_url's one context (guard: test_t1381_shared_tls_clients);
* the lag monitor now counts every late wake-up (over 100 ms / 500 ms / 2 s, max), not only the 2 s ones.
Fixture data only, no network."""
import asyncio
import ssl
import threading
import time
from datetime import date

import httpx
import yaml

import market_schedule
from orchestrator import loop_watchdog, loopback_url
from orchestrator.ideas import params as params_module
from orchestrator.ideas import service as service_module
from orchestrator.ideas.service import IdeasService


def _rows(n=2000):
    rows = [{"symbol": f"OPT{i}", "instrument_token": i, "exchange": "NFO", "segment": "NFO-OPT",
             "underlying": f"U{i % 20}", "expiry": "2026-10-27", "strike": 100.0 + i, "option_type": "CE",
             "lot_size": 50, "tick_size": 0.05} for i in range(n)]
    return rows + [{"symbol": "RELIANCE", "instrument_token": 738561, "exchange": "NSE", "segment": "NSE",
                    "tick_size": 0.1}]


class _Market:
    def __init__(self, rows):
        self.rows = rows

    async def catalogue(self):
        return self.rows


def _service(rows):
    svc = IdeasService.__new__(IdeasService)
    svc.watch_market = _Market(rows)
    return svc


def test_catalogue_is_built_once_per_row_list_and_off_the_loop(monkeypatch):
    builds = []
    real = service_module.set_instrument_ticks

    def counting(ticks):
        builds.append(threading.current_thread() is threading.main_thread())
        return real(ticks)
    monkeypatch.setattr(service_module, "set_instrument_ticks", counting)
    rows = _rows()
    svc = _service(rows)

    async def run():
        first = await svc.catalogue()
        for _ in range(5):
            again = await svc.catalogue()
        return first, again
    first, again = asyncio.run(run())
    assert len(builds) == 1, f"catalogue rebuilt {len(builds)} times from one unchanged row list"
    assert builds == [False], "the catalogue was built on the event-loop thread"
    assert first[0] == {"RELIANCE": 738561} and len(first[1]["U0"]) == 100
    assert again == first
    svc.watch_market.rows = _rows(40)        # WatchMarket reloaded (a new list): built again from the new rows
    tokens, contracts = asyncio.run(svc.catalogue())
    assert len(builds) == 2 and sum(len(v) for v in contracts.values()) == 40


def test_params_parse_ideas_yaml_once_per_content(monkeypatch, tmp_path):
    source = tmp_path / "ideas.yaml"
    source.write_text("config: 1\nstaged: {a: 1}\n", encoding="utf-8")
    monkeypatch.setattr(params_module, "DEFAULT_PATH", source)
    parses = []
    real = yaml.safe_load   # T-1669: params parses through config_cache, which calls yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda raw: parses.append(1) or real(raw))
    svc = _service([])
    one = svc.params()
    one["staged"]["a"] = 99                  # a caller changing its copy never changes the next caller's
    two = svc.params()
    svc.params()
    assert len(parses) == 1, f"ideas.yaml parsed {len(parses)} times for unchanged content"
    assert two["staged"]["a"] == 1 and two["config_version"] == one["config_version"]
    source.write_text("config: 2\nstaged: {a: 2}\n", encoding="utf-8")   # an edit applies on the next call
    assert svc.params()["staged"]["a"] == 2 and len(parses) == 2


def test_t1719_params_is_load_params_without_a_second_cache(monkeypatch):
    """T-1719: IdeasService.params kept its own ideas.yaml cache (bytes + result memo) on top of load_params, which
    already parses once per content (config_cache, T-1669). Every call now goes to load_params; a reintroduced
    service-side cache would answer the second call without it."""
    calls = []
    monkeypatch.setattr(service_module, "load_params", lambda: calls.append(1) or {"config_version": "x", "n": len(calls)})
    svc = _service([])
    assert svc.params()["n"] == 1 and svc.params()["n"] == 2 and len(calls) == 2


def test_session_engine_and_plain_load_share_one_schedule_parse(monkeypatch):
    from orchestrator.session import MarketSessionEngine
    parses = []
    real = market_schedule.parse_schedule
    monkeypatch.setattr(market_schedule, "parse_schedule", lambda *a, **k: parses.append(1) or real(*a, **k))
    market_schedule._CACHE.clear()
    plain = market_schedule.load()
    for _ in range(4):
        engine = MarketSessionEngine()
        market_schedule.load()
    assert len(parses) == 1, f"session schedule parsed {len(parses)} times (cache keys evicted each other)"
    day = date(2026, 10, 23)
    assert engine.schedule.is_trading_day(day) == plain.is_trading_day(day)
    assert engine.schedule.close_time(day, "FO") == plain.close_time(day, "FO")


def test_tracker_positions_read_builds_no_tls_context(monkeypatch):
    from orchestrator.ideas.monitor import tracker_positions
    built = []
    real = ssl.create_default_context
    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: built.append(1) or real(*a, **k))
    monkeypatch.setattr(loopback_url, "_TLS", None)

    async def handle(self, request):
        return httpx.Response(200, json={"items": []})
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)

    async def reads():
        for _ in range(5):
            body, reason = await tracker_positions("http://127.0.0.1:8002", 1.0)
            assert body == {"items": []} and reason is None
    asyncio.run(reads())
    assert len(built) == 1, f"{len(built)} TLS contexts for 5 Tracker reads"


def test_lag_monitor_counts_every_late_wake_up():
    counter = loop_watchdog.LagCounter()

    async def run():
        task = asyncio.ensure_future(loop_watchdog.lag_monitor(threshold=5.0, interval=0.02, counter=counter))
        await asyncio.sleep(0.1)
        time.sleep(0.25)                     # a blocking call on the loop
        await asyncio.sleep(0.1)
        task.cancel()
    asyncio.run(run())
    snap = counter.snapshot()
    assert snap["samples"] >= 3
    assert snap["lag_over_100ms"] == 1 and snap["lag_over_500ms"] == 0 and snap["lag_over_2000ms"] == 0
    assert 150 <= snap["max_lag_ms"] < 2000
    assert set(loop_watchdog.stats()) >= {"samples", "max_lag_ms", "lag_over_100ms", "lag_over_500ms",
                                         "lag_over_2000ms", "last_over_2000ms_at", "since"}
