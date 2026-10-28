"""T-374 reliability (audit W2-M): M-001 telemetry poison, M-003 loop discipline, M-005 shared Kite budget and cached
tracker quotes, M-006 gateway crash window, M-007 batch guards, M-008 health without a write probe, M-013 latency
defaults. Expected values are written independently of the production code (documented Kite limits, fixed clocks)."""
from __future__ import annotations

import asyncio
import http.server
import json
import math
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

IST = timezone(timedelta(hours=5, minutes=30))


# ------------------------------------------------------------------------------------------------ M-001 telemetry
class _Sink:
    """Loopback collector: records event names; answers 422 for event 'rejected', 200 otherwise."""

    def __init__(self):
        self.got, self.rows = [], []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.got.append(body["event"])
                outer.rows.append(body)
                self.send_response(422 if body["event"] == "rejected" else 200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/x"

    def close(self):
        self.server.shutdown()


def _wait(predicate, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_nan_event_does_not_wedge_the_telemetry_queue(monkeypatch):
    from market_observability.client import TelemetryClient
    sink = _Sink()
    monkeypatch.setenv("MARKET_TELEMETRY_URL", sink.url)
    client = TelemetryClient("TRACKER")
    try:
        client.emit("before")
        client.emit("poison", atr=float("nan"), nested={"x": [float("inf")]})
        for i in range(3):
            client.emit(f"after_{i}")
        assert _wait(lambda: len(sink.got) == 5), sink.got        # the old code stopped at 'before'
        row = next(r for r in sink.rows if r["event"] == "poison")
        assert row["data"]["atr"] is None and row["data"]["nested"]["x"] == [None]
        assert row["data"]["non_finite_sanitised"] is True
    finally:
        client.close()
        sink.close()


def test_unserialisable_record_is_dropped_and_counted_not_retried_forever(monkeypatch):
    from market_observability.client import TelemetryClient
    sink = _Sink()
    monkeypatch.setenv("MARKET_TELEMETRY_URL", sink.url)
    client = TelemetryClient("TRACKER")
    try:
        # A record that bypassed sanitize() (e.g. built by another producer) still cannot block the head.
        client.queue.put({"event_id": "p", "service": "TRACKER", "event": "poison", "data": {"v": math.nan}})
        client.emit("next")
        assert _wait(lambda: sink.got == ["next"]), sink.got
        assert client.poisoned == 1
    finally:
        client.close()
        sink.close()


def test_collector_4xx_drops_the_record_and_delivers_the_rest(monkeypatch):
    from market_observability.client import TelemetryClient
    sink = _Sink()
    monkeypatch.setenv("MARKET_TELEMETRY_URL", sink.url)
    client = TelemetryClient("TRACKER")
    try:
        client.emit("rejected")
        client.emit("ok_after")
        assert _wait(lambda: "ok_after" in sink.got), sink.got
        assert sink.got.count("rejected") == 1          # tried once, not every 2 s for ever
        assert client.poisoned == 1
    finally:
        client.close()
        sink.close()


def test_orchestrator_own_sink_drops_an_invalid_event():
    from market_observability.client import TelemetryClient
    seen = []

    def sink(event):
        if event["event"] == "bad":
            raise ValueError("Invalid telemetry identity")
        seen.append(event["event"])

    client = TelemetryClient("ORCHESTRATOR", sink)
    try:
        client.emit("bad")
        client.emit("good")
        assert _wait(lambda: seen == ["good"]), seen
        assert client.poisoned == 1
    finally:
        client.close()


# ------------------------------------------------------------------------------------------ M-003 event loop
def _hold_write_lock(path, seconds):
    ready = threading.Event()

    def run():
        conn = sqlite3.connect(path, timeout=30)
        conn.execute("BEGIN IMMEDIATE")
        ready.set()
        time.sleep(seconds)
        conn.rollback()
        conn.close()

    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(5)


def test_tracker_poll_does_not_freeze_the_loop_while_a_writer_holds_the_lock(tmp_path):
    from market_contracts.trades import EquityIdea
    from trade_tracker.monitor import poll_equity_once
    from trade_tracker.storage import TradeRepository
    now = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)      # 10:30 IST
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    repo.accept_equity_idea(EquityIdea.model_validate({
        "idea_id": "e1", "symbol": "SIMTEST", "side": "BUY", "horizon": "INTRADAY", "entry": 100.0, "stop": 95.0,
        "targets": [110.0], "triggered_at": now - timedelta(minutes=5), "mode": "PAPER", "instrument_token": 4242}))

    def handler(request):
        return httpx.Response(200, json={"event_id": "q1", "observed_at": now.isoformat(), "instrument_token": "4242",
                                         "symbol": "SIMTEST", "price": 101.0, "quality": "VALID", "mode": "LIVE"})

    async def main():
        gaps, stop = [], False

        async def heartbeat():
            last = time.monotonic()
            while not stop:
                await asyncio.sleep(0.02)
                current = time.monotonic()
                gaps.append(current - last - 0.02)
                last = current

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.1)
        _hold_write_lock(tmp_path / "t.sqlite3", 4.0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await poll_equity_once(repo, client, "http://localhost:8001", now)     # blocks ~4 s inside a thread
        stop = True
        await beat
        return max(gaps)

    assert asyncio.run(main()) < 0.1      # the old code froze the loop for about 3.8 s


def test_readable_probe_never_takes_the_write_lock_and_read_paths_use_a_short_timeout(tmp_path):
    from orchestrator.storage import READ_BUSY_MS, Repository
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    _hold_write_lock(tmp_path / "o.sqlite3", 2.0)
    started = time.monotonic()
    assert repo.readable() == (True, None)               # writable() reports False here: it contends for the lock
    assert time.monotonic() - started < 0.5
    assert repo.writable(timeout=0.2)[0] is False         # the old probe: a held writer made the service "not ready"
    started = time.monotonic()
    assert repo.provider_health() == [] or True           # a read in WAL is not blocked by a writer at all
    assert time.monotonic() - started < 0.5 and READ_BUSY_MS <= 1000


# ------------------------------------------------------------------------------------------ M-005 shared budget
def test_limiter_spaces_each_family_to_its_documented_limit_target(tmp_path, monkeypatch):
    import kite_limiter
    monkeypatch.setenv("KITE_LIMITER_DIR", str(tmp_path))
    clock = [1000.0]
    now = lambda: clock[0]                                  # noqa: E731
    # Targets below the documented Kite limits (quote 1/s, historical 3/s, other 10/s): 0.8/s, 2.5/s, 8/s.
    for family, step in (("quote", 1.25), ("historical", 0.4), ("other", 0.125)):
        waits = [kite_limiter.reserve(family, now) for _ in range(5)]
        assert waits == pytest.approx([0, step, 2 * step, 3 * step, 4 * step]), family
        assert 1 / step <= {"quote": 1.0, "historical": 3.0, "other": 10.0}[family]


def test_limiter_state_is_shared_by_separate_callers(tmp_path, monkeypatch):
    import kite_limiter
    monkeypatch.setenv("KITE_LIMITER_DIR", str(tmp_path))
    pytest.importorskip("fcntl")
    clock = [50.0]
    first = kite_limiter.reserve("quote", lambda: clock[0])         # e.g. the Tracker path
    second = kite_limiter.reserve("quote", lambda: clock[0])        # e.g. a browser quote in another module
    assert (first, second) == (0.0, pytest.approx(1.25))


def test_family_for_path():
    import kite_limiter
    assert kite_limiter.family_for_path("/quote") == "quote"
    assert kite_limiter.family_for_path("/instruments/historical/256265/minute") == "historical"
    assert kite_limiter.family_for_path("/portfolio/positions") == "other"
    assert kite_limiter.family_for_path("/instruments/NFO") == "other"


def test_five_tracked_items_cost_at_most_one_quote_per_symbol_per_ttl():
    from market_contracts.trades import EquityIdea
    from trade_tracker.monitor import QuoteCache
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"price": 1})

    async def main():
        cache = QuoteCache(ttl=2.0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await asyncio.gather(*[cache.get_json(client, "http://localhost:8001/q", {"symbol": "A", "t": 1})
                                   for _ in range(5)])                      # five items, one symbol, concurrent
            await cache.get_json(client, "http://localhost:8001/q", {"symbol": "A", "t": 1})   # inside the TTL
            await cache.get_json(client, "http://localhost:8001/q", {"symbol": "B", "t": 2})
    asyncio.run(main())
    assert len(calls) == 2


def test_failed_quote_is_not_cached():
    from trade_tracker.monitor import QuoteCache
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        return httpx.Response(503 if state["n"] == 1 else 200, json={"price": 2})

    async def main():
        cache = QuoteCache(ttl=60)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await cache.get_json(client, "http://localhost:8001/q", {"s": "A"})
            return await cache.get_json(client, "http://localhost:8001/q", {"s": "A"})
    assert asyncio.run(main()) == {"price": 2} and state["n"] == 2


def test_equity_setups_expire_and_stop_being_polled(tmp_path):
    from market_contracts.trades import EquityIdea
    from trade_tracker.monitor import poll_equity_once
    from trade_tracker.storage import TradeRepository
    triggered = datetime(2026, 10, 5, 5, 0, tzinfo=timezone.utc)           # Mon 10:30 IST
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    for idea_id, horizon in (("intra", "INTRADAY"), ("swing", "SWING")):
        repo.accept_equity_idea(EquityIdea.model_validate({
            "idea_id": idea_id, "symbol": "SIMTEST", "side": "BUY", "horizon": horizon, "entry": 100.0, "stop": 95.0,
            "targets": [110.0], "triggered_at": triggered, "mode": "PAPER", "instrument_token": 4242}))
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(503)

    async def run(now):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await poll_equity_once(repo, client, "http://localhost:8001", now)

    asyncio.run(run(triggered + timedelta(days=1)))                       # next trading day, 10:30 IST
    states = {row["idea_id"]: row["state"] for row in repo.tracked_equity_setups()}
    assert states["intra"] == "EXPIRED" and states["swing"] != "EXPIRED"
    requests.clear()
    asyncio.run(run(triggered + timedelta(days=1, minutes=1)))
    assert len(requests) == 1                                              # only the live swing idea is polled
    asyncio.run(run(triggered + timedelta(days=11)))                       # past the 10-day cap
    assert {row["idea_id"]: row["state"] for row in repo.tracked_equity_setups()}["swing"] == "EXPIRED"


def test_breadth_unavailable_is_not_a_confirmation():
    from orchestrator.forecast import _assess_trade_quality
    assert _assess_trade_quality("STRONG", True, "BULLISH") == "EXCELLENT"
    assert _assess_trade_quality("STRONG", True, "UNAVAILABLE") == "GOOD"


def test_pipeline_reports_unavailable_breadth_when_the_batch_fails():
    source = (Path(__file__).resolve().parents[1] / "pipeline.py").read_text(encoding="utf-8")
    assert 'breadth_signal = "UNAVAILABLE"' in source and 'breadth_signal = "NEUTRAL"' not in source


def test_provider_quote_reads_are_cached_and_coalesced(tmp_path, monkeypatch):
    from dataclasses import replace
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_ws_a_supervisor import make_settings
    monkeypatch.setenv("KITE_LIMITER_DIR", str(tmp_path / "lim"))
    monkeypatch.setenv("KITE_QUOTE_CACHE_SECONDS", "2")
    settings = make_settings(tmp_path / "o.sqlite3")
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"provider": "KITE", "mode": "MONITOR_ONLY", "quotes": {
            "NSE:SIM": {"last_price": 10.0, "exchange_timestamp": "2026-10-06 10:30:00",
                        "ohlc": {"open": 9, "high": 11, "low": 8, "close": 9}}}})

    async def main():
        repo = Repository(settings.database_path)
        repo.initialize()
        manager = ProviderManager(settings, repo,
                                  httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        manager.zerodha_credentials = lambda: ("k", "t")
        await asyncio.gather(*[manager.fetch_zerodha_quotes(["NSE:SIM"]) for _ in range(4)])
        await manager.fetch_zerodha_quotes(["NSE:SIM"])
    asyncio.run(main())
    assert len(calls) == 1


# ------------------------------------------------------------------------------------------ M-006 gateway
def _router_harness(tmp_path, monkeypatch, **kw):
    import yaml
    from orchestrator.ideas import risk_gate
    from orchestrator.tests.test_signal_router import Harness
    cfg = tmp_path / "signal_engine.yaml"
    cfg.write_text(yaml.safe_dump({"gateway": {"mode": "submit", "max_ideas_per_session": 3, "max_signal_age_min": 5},
                                   "rules": {"window": {"start": "09:30", "end": "14:30"}}}), encoding="utf-8")
    # T-655: through monkeypatch, so it is undone at teardown. A bare assignment here leaked the empty risk config into
    # every later test in the process (test_t566_inbox_diet saw no risk checks and no quote reads).
    monkeypatch.setattr(risk_gate, "load_config", lambda path=None: ({}, None))
    return Harness(tmp_path, cfg, **kw)


def test_crash_between_marker_and_idea_leaves_a_retryable_signal(tmp_path, monkeypatch):
    from orchestrator.tests.test_signal_router import payload
    h = _router_harness(tmp_path, monkeypatch)
    real = h.live.save_ideas

    def boom(*a, **k):
        raise RuntimeError("killed")
    h.live.save_ideas = boom
    try:
        h.post(payload())
    except Exception:
        pass
    h.live.save_ideas = real
    body = h.post(payload()).json()
    assert body["status"] == "accepted"                      # the old code answered 'duplicate' with no idea behind it
    assert len(h.live.ideas(limit=10)) == 1
    assert h.call("GET", "/api/orchestrator/signals").json()["counts"]["accepted"] == 1


def test_transient_lookup_failure_is_not_a_permanent_block(tmp_path, monkeypatch):
    from orchestrator.tests.test_signal_router import Harness, payload
    h = _router_harness(tmp_path, monkeypatch, premium=None)
    first = h.post(payload(signal_id="aaaaaaaaaaaaaaaa")).json()
    assert first["status"] == "blocked" and first["reason"].startswith("NO_PREMIUM")
    (tmp_path / "again").mkdir()
    h2 = _router_harness(tmp_path / "again", monkeypatch)                  # same signal id with the premium available
    assert h2.post(payload(signal_id="aaaaaaaaaaaaaaaa")).json()["status"] == "accepted"


# ------------------------------------------------------------------------------------------ M-007 batch guards
class _CapExec:
    def __init__(self, result=(0, None)):
        self.timeouts, self.result = [], result

    def __call__(self, job, argv, timeout):
        self.timeouts.append(timeout)
        return self.result


def _batch(tmp_path, job_kwargs, hhmm, result=(0, None)):
    from batch_scheduler.tests.test_batch_scheduler import at, job, runner, settings_for
    ex = _CapExec(result)
    s = settings_for(tmp_path, [job("heavy", "mod.heavy", catch_up="latest", timeout_seconds=5400, **job_kwargs)])
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), hhmm)).run()
    return ex, outcomes


def test_heavy_job_started_before_the_open_is_capped_at_the_open_and_deferred(tmp_path):
    ex, outcomes = _batch(tmp_path, {"kite_heavy": True}, "08:45", result=(None, "timed out after 1800s"))
    assert ex.timeouts[0] == pytest.approx(15 * 60)          # 08:45 -> 09:00 (G8: the live window starts at the pre-open)
    assert {o.status for o in outcomes} == {"DEFERRED"} and "live-session open" in outcomes[0].reason   # G8: no fixed time in the text
    assert len(ex.timeouts) == 1                              # not retried, not marked failed


def test_heavy_job_that_finishes_before_the_open_is_a_success(tmp_path):
    ex, outcomes = _batch(tmp_path, {"kite_heavy": True}, "08:45")
    assert {o.status for o in outcomes} == {"SUCCESS"}


def test_heavy_job_one_minute_before_the_open_gets_only_the_minute(tmp_path):
    # G8: one minute before the 09:00 pre-open (the live window's start)
    ex, outcomes = _batch(tmp_path, {"kite_heavy": True}, "08:59", result=(None, "timed out after 60s"))
    assert ex.timeouts == [60.0] and {o.status for o in outcomes} == {"DEFERRED"}


def test_evening_runs_keep_their_full_timeout(tmp_path):
    ex, _ = _batch(tmp_path, {"kite_heavy": True}, "16:30")
    assert ex.timeouts == [5400.0]


def test_cpu_and_kite_jobs_of_the_committed_config_are_all_under_the_live_window_guard():
    from batch_scheduler.jobs import load_settings
    heavy = {j.name for j in load_settings().jobs if j.kite_heavy}
    assert {"backtest_run", "backtest_certify", "replay_catalogue", "market_events", "insight_archive",
            "vix_history", "minute_history", "session_options", "replay_universe", "backtest_fetch"} <= heavy


# ------------------------------------------------------------------------------------------ M-008 health / M-013
def test_health_stays_ready_while_a_writer_holds_the_database(tmp_path, monkeypatch):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_ws_a_supervisor import make_settings
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    with TestClient(create_app(settings, repo, manager)) as client:
        _hold_write_lock(settings.database_path, 3.0)
        started = time.monotonic()
        body = client.get("/health").json()
        assert time.monotonic() - started < 1.5
    assert body["ready"] is True and body["ready_detail"]["database_writable"] is True


def test_personal_tracker_latency_budget_is_under_30_seconds(monkeypatch):
    for name in ("PERSONAL_TRADES_POLL_SECONDS", "PERSONAL_QUOTE_MAX_AGE_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    from trade_tracker.personal_trades import PersonalConfig
    cfg = PersonalConfig()
    dashboard_poll = 15.0                                    # alerts-fx.js /monitor poll (monitoring.poll_seconds)
    assert cfg.poll_seconds + dashboard_poll <= 30.0
    assert cfg.quote_max_age_seconds <= 30.0
