from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

import httpx
from market_observability.service_token import service_headers   # T-1190
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from orchestrator.candles import CandleManager, fetch_zerodha_candles
from orchestrator.instruments import contract_facts_worker, get_contract_facts, get_registry, insight_contract_fetch
from orchestrator.config import Settings, load_settings
from orchestrator.engine import DecisionEngine, provider_source_state, providers_agree
from orchestrator.forecast import ForecastEngine
from orchestrator.levels import LevelTracker
from orchestrator.pipeline import run_analysis
from orchestrator.kite_messages import KITE_LOGIN_MESSAGE
from orchestrator.providers import AUTH_FAILED, ProviderError, ProviderManager, kite_token_state
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository, utc_iso
from orchestrator.replay import ReplayRequest, KiteReplayRequest, replay_day, fetch_replay_session
from orchestrator.option_charts import TIMEFRAMES, alert_contract, chart_projection, sample_option_chart

_DASHBOARD_DIR = Path(__file__).resolve().parent / "dashboard"
_CHART_INTERVALS = {'1m', '3m', '5m', '15m', '60m', 'day', 'minute', '3minute', '5minute', '15minute', '30minute',
                    '60minute', 'week', 'month'}
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_UI_LIB_DIR = _PROJECT_ROOT / "web" / "lib"   # T-1398: shared one-layout core (copied into every python image with mia/)
_UI_CORE_NAME = re.compile(r"[a-z][a-z0-9-]*\.(js|css)")
_UI_SCRIPTS = frozenset({"ui-kpi", "ui-grid", "ui-drawer"})


def web_desk_url(request: Request) -> str:
    """T-1401: where a top-level visit to the Desk page goes: the web app's Desk page. Behind the web app's proxy (it sets
    x-forwarded-host) that is the same origin's /orchestrator; a direct visit to this service goes to MARKETMIND_WEB_URL
    (the web app's origin; default the same host on MARKETMIND_WEB_PORT, which compose sets from the stack's published
    port in deploy/docker/environments.json, T-1603)."""
    if request.headers.get("x-forwarded-host"):
        return "/orchestrator"
    base = os.environ.get("MARKETMIND_WEB_URL", "").strip().rstrip("/")
    if not base:
        host = request.url.hostname or "127.0.0.1"
        port = os.environ.get("MARKETMIND_WEB_PORT", "").strip() or "4000"
        base = f"{request.url.scheme}://{'[' + host + ']' if ':' in host else host}:{port}"
    return f"{base}/orchestrator"
_CANONICAL_PROVIDERS = {"ZERODHA", "INSIGHT"}
_INSTRUMENT_PATTERN = re.compile(
    r"^(NSE|BSE):([A-Z0-9][A-Z0-9&_-]*(?: [A-Z0-9&_-]+)*)$"
)


import logging as _logging

_log = _logging.getLogger(__name__)


def _build_daily_summary(decisions: list[dict[str, Any]], iso_date: str) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for d in decisions:
        tok = d.get("decision", "NO_TRADE")
        counts[tok] = counts.get(tok, 0) + 1
    alert_tokens = {"ALERT_CE", "ALERT_PE", "ARMED_CE", "ARMED_PE"}
    actionable = sum(v for k, v in counts.items() if k in alert_tokens)
    return {
        "date": iso_date,
        "instrument": "NIFTY",
        "total_decisions": len(decisions),
        "actionable_decisions": actionable,
        "decision_counts": counts,
        "generated_at": utc_iso(),
    }


def _snapshot_json(snapshot: Any) -> dict[str, Any]:
    return {
        "source": snapshot.metadata.source.value,
        "instrument": snapshot.metadata.instrument,
        "provider_instrument": snapshot.metadata.provider_instrument,
        "observed_at": utc_iso(snapshot.metadata.observed_at),
        "received_at": utc_iso(snapshot.metadata.received_at),
        "status": snapshot.metadata.status.value,
        "mode": snapshot.metadata.mode.value,
        "upstream_source": snapshot.metadata.upstream_source,
        "latency_ms": snapshot.metadata.latency_ms,
        "price": snapshot.price,
        "bid": snapshot.bid,
        "ask": snapshot.ask,
        "open": snapshot.open,
        "high": snapshot.high,
        "low": snapshot.low,
        "previous_close": snapshot.previous_close,
        "volume": snapshot.volume,
    }


_TRADING_MODES = ("SHADOW", "PAPER", "ALERT")


def _config_check(settings: Any) -> tuple[bool, str | None]:
    """T-261 /health/ready `config` check: the settings the service runs on are loaded and usable (a database path
    and a known trading mode). In-memory only, no I/O, never raises."""
    if settings is None:
        return False, "settings not loaded"
    if not str(getattr(settings, "database_path", "") or "").strip():
        return False, "database_path is not set"
    mode = getattr(settings, "trading_mode", None)
    if mode not in _TRADING_MODES:
        return False, f"trading_mode {mode!r} is not one of {', '.join(_TRADING_MODES)}"
    return True, None


def create_app(
    settings: Settings | None = None,
    repository: Repository | None = None,
    providers: ProviderManager | None = None,
) -> FastAPI:
    config = settings or load_settings()
    repo = repository or Repository(config.database_path)
    manager = providers or ProviderManager(config, repo)
    engine = DecisionEngine(config, repo)
    candle_manager = CandleManager()
    forecast_engine = ForecastEngine()
    risk_engine = RiskEngine()
    level_tracker = LevelTracker()
    from orchestrator.events import DecisionEvents
    decision_events = DecisionEvents()
    from orchestrator.operations import Operations
    from market_observability.client import configure, RequestTelemetry
    from orchestrator.operations import probe_targets
    operations = Operations(repo, probe_targets(config.insight_data_url, config.port, config.trade_tracker_url))
    # T-1183: no notifier service; the Desk never forwards outside the app. T-1285: Docker-aware probe targets.
    telemetry = configure('ORCHESTRATOR', operations.accept)
    decision_events.telemetry = telemetry.emit   # T-586: SSE subscriber / resync counters (throttled, non-blocking)
    from orchestrator.operations import KiteTransitions
    kite_transitions = KiteTransitions()
    from orchestrator.config_snapshot import ConfigSnapshot
    config_snapshot = ConfigSnapshot(repo.connect, telemetry.emit)  # T-289 ADR-11: read-only
    # T-250 ADR-2: every background worker runs under one supervisor; incidents become Operations events.
    from orchestrator.supervisor import Supervisor
    # T-1002: an event that names its own level (worker_recovered / supervisor_started are INFO) keeps it.
    supervisor = Supervisor(record=lambda event, data: telemetry.emit(event, **{'level': 'ERROR', **data}))
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.inbox import trade_event_text
    idea_store = IdeaStore(config.database_path, "LIVE")
    from orchestrator.events import attach as attach_change_events
    attach_change_events(idea_store, decision_events)   # T-586: committed idea / inbox writes -> SSE change hints

    def _idea_regime():
        """T-279: idea evidence carries the live regime in the backtest gate's vocabulary, dated (rename only)."""
        from orchestrator import market_status, regime_vocab
        return regime_vocab.evidence_regime(repo.latest_regime_snapshot("NIFTY"),
                                            market_status.captured_at(repo, "regime", "NIFTY"))
    idea_store.regime_source = _idea_regime

    async def deliver_outbox():
        """Durable decision events wait in the approval inbox. T-1183: an approval is recorded only; nothing is forwarded."""
        import asyncio
        while True:
            supervisor.beat("deliver_outbox")   # T-261 heartbeat: one per pass
            notification_ready.clear()
            for event in await asyncio.to_thread(repo.pending_deliveries):
                if event.get("mode") == "SHADOW":
                    await asyncio.to_thread(repo.accept_delivery, event["event_id"])   # T-374 (M-003)
                    continue
                title, message = trade_event_text(event)
                try:
                    await asyncio.to_thread(lambda: idea_store.inbox.accept(event_id=event["event_id"], source="ORCHESTRATOR",
                        category="TRADE", title=title, message=message, payload=event,
                        symbol=event.get("underlying") or event.get("instrument"),
                        event_at=event.get("event_timestamp")))
                except ValueError:
                    _log.warning("Outbox event %s conflicts with an existing inbox item", event["event_id"])
                    # T-446: recorded with both payload hashes instead of dropped silently
                    conflict = await asyncio.to_thread(idea_store.inbox.conflict_record, event["event_id"], event)
                    telemetry.emit("outbox_conflict", level="WARNING", **conflict)
                await asyncio.to_thread(repo.accept_delivery, event["event_id"])
            try:
                await asyncio.wait_for(notification_ready.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass

    async def deliver_equity_handoffs():
        """Approved equity idea handoffs go to Trade Tracker for position monitoring."""
        import asyncio
        import httpx
        from orchestrator.loopback_url import service_client, within
        async with service_client(3) as client:   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline per post
            while True:
                supervisor.beat("deliver_equity_handoffs")   # T-261 heartbeat
                if config.trade_tracker_url:
                    for handoff in await asyncio.to_thread(idea_store.pending_equity_handoffs):
                        try:
                            response = await within(client.post(
                                f"{config.trade_tracker_url.rstrip('/')}/api/equity-ideas", json=handoff,
                                headers=service_headers()), 3)   # T-1190
                            response.raise_for_status()
                            if response.json().get("status") == "accepted":
                                await asyncio.to_thread(idea_store.accept_equity_handoff, handoff["idea_id"])
                        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
                            break
                await asyncio.sleep(5)

    async def lapse_sweeper():
        """T-229: pending approval items and approved-waiting links lapse on time even when nobody has the page open
        (monitoring.sweep_seconds). Status changes with a reason only; nothing is deleted or forwarded."""
        import asyncio
        from orchestrator.ideas import monitor
        while True:
            try:
                seconds = monitor.load_monitoring()["sweep_seconds"]
            except monitor.MonitoringConfigError as exc:
                _log.warning("inbox_lapse_sweep_skipped reason=%s", exc)
                seconds = 60
            await supervisor.nap("lapse_sweeper", seconds)   # T-261: beats while it waits
            try:
                rows = watch_market.snapshot()[0]
                await asyncio.to_thread(monitor.sweep, idea_store, None, rows)
                cfg = monitor.load_monitoring()
                await asyncio.to_thread(monitor.lapse_waiting, idea_store, monitor.clock(), cfg, rows)
                supervisor.report("lapse_sweeper")   # T-1002
            except Exception as exc:   # one failed pass never stops the loop
                _log.warning("inbox_lapse_sweep_failed error=%s", type(exc).__name__,
                             extra={"error_class": type(exc).__name__})
                supervisor.report("lapse_sweeper", exc)

    async def deliver_handoffs():
        import asyncio
        import httpx
        from orchestrator.loopback_url import service_client, within
        async with service_client(3) as client:   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline per post
            while True:
                supervisor.beat("deliver_handoffs")   # T-261 heartbeat
                handoff_ready.clear()
                if config.trade_tracker_url:
                    for setup in await asyncio.to_thread(repo.pending_tracker_handoffs):
                        try:
                            response = await within(client.post(f"{config.trade_tracker_url.rstrip('/')}/api/trades",
                                                                json=setup, headers=service_headers()), 3)   # T-1190
                            response.raise_for_status()
                            acknowledgement = response.json()
                            if acknowledgement.get('status') != 'accepted' or acknowledgement.get('trade_id') != setup['trade_id']:
                                break
                            await asyncio.to_thread(repo.accept_tracker_handoff, setup)
                            notification_ready.set()
                        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
                            break
                try:
                    await asyncio.wait_for(handoff_ready.wait(), timeout=2)
                except asyncio.TimeoutError:
                    pass

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        import asyncio
        import os
        repo.initialize()
        idea_store.initialize()
        # T-488: the TEST store (replay.sqlite3) gets the same numbered migrations at every start, used or not
        # (live 24 Oct: user_version 3 while the code was at 5). A failure there never stops the live service.
        try:
            from orchestrator import test_mode
            test_mode.migrate_store()
        except Exception:  # noqa: BLE001 - the TEST store must not block the live start
            import logging
            logging.getLogger(__name__).warning("test_store_migration_failed", exc_info=True)
        for create_tables in getattr(app.state, "startup_schema", ()):   # T-948: bookkeeping tables, never made by a GET
            create_tables()
        manager.initialize_health()
        try:   # T-1358: say at startup when this code's backtest version has no results (entry checks without figures)
            from orchestrator import backtest_version_watch
            await asyncio.to_thread(backtest_version_watch.log_at_startup, idea_store.connect)
        except Exception:  # noqa: BLE001 - a status line never stops the start
            import logging
            logging.getLogger(__name__).warning("backtest_version_watch_failed", exc_info=True)
        if repo.latest_decision() is None:
            engine.create_decision()
        # T-487 (01 D7, P1-14): continue today's NIFTY setup from the last forecasts row, or mark it
        # FORECAST_RESET_BY_RESTART (NO_SETUP until re-established), before the decision scheduler starts.
        from orchestrator.forecast import rehydrate as rehydrate_forecast
        rehydrate_forecast(forecast_engine, repo)
        # T-250 ADR-2: supervised workers; a crash is logged with traceback, recorded, restarted with back-off and
        # shown in /health. Worker coroutines are unchanged.
        sv = supervisor
        # T-261: every loop with a heartbeat declares max_silence = one slow pass + margin (passes are 2-5 s apart;
        # the lapse sweeper beats while it waits, so its configured interval does not matter). A silent loop turns
        # `stale` -> /health/ready 503. Loops run 24 h a day, so there is no warm-up or off-session exemption.
        sv.spawn("deliver_outbox", deliver_outbox, max_silence=180)
        sv.spawn("deliver_handoffs", deliver_handoffs, max_silence=180)
        sv.spawn("deliver_equity_handoffs", deliver_equity_handoffs, max_silence=180)
        sv.spawn("operations_probe", operations.batch, required=False)
        sv.spawn("lapse_sweeper", lapse_sweeper, max_silence=300)
        # T-948: the day's first Kite capital read is stored here, not by GET /risk-budget.
        if os.getenv("CAPITAL_SNAPSHOT_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            from orchestrator import risk_budget_router as _rbr
            sv.spawn("capital_snapshot", lambda: _rbr.snapshot_worker(sleep=lambda s: sv.nap("capital_snapshot", s)),
                     required=False, max_silence=900)
        # T-250 ADR-1: the NIFTY decision cycle runs here, not in a browser.
        sv.spawn("decision_scheduler", decision_scheduler.loop, max_silence=300)
        # T-530: stall watchdog. A loop lag > 2 s is logged as event_loop_lag (event_loop_lag_ms); the sentinel thread
        # logs event_loop_blocked with the loop thread's stack while a stall is still going on. Observers only.
        from orchestrator import loop_watchdog
        sentinel = loop_watchdog.StallSentinel()
        sentinel.start()
        sv.spawn("loop_watchdog", lambda: loop_watchdog.lag_monitor(sentinel=sentinel), required=False)
        if os.getenv("IDEAS_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            # T-261: the fast loop beats per pass and every 30 s while it waits; 900 s covers a stale-day scan (~235
            # symbols at 2 requests/s) plus one fast pass, so only a hung loop turns stale.
            sv.spawn("ideas_worker", lambda: ideas_service.worker(beat=lambda: sv.beat("ideas_worker")),
                     max_silence=900)
            # P4: a worker that beats while every fast pass fails is alive but DEGRADED (/health/ready degraded)
            sv.add_degraded_check("ideas_fast_pass", ideas_service.fast_pass_degraded)
            sv.spawn("picks_board", lambda: app.state.picks_service.worker(sleep=lambda s: sv.nap("picks_board", s)),
                     required=False, max_silence=600)   # R-093 (same switch as the ideas worker)
            from orchestrator.ideas import early_exit as early_exit_module   # M-002: early-exit warnings are evaluated here, not by a browser GET
            sv.spawn("early_exit_worker", lambda: early_exit_module.worker(idea_store, getattr(config, "trade_tracker_url", None),
                     sleep=lambda s: sv.nap("early_exit_worker", s)), required=False, max_silence=600)
            # T-953: observed-signal bar outcomes are stored here after the time exit, not by GET /observed-signals.
            sv.spawn("observed_outcomes", lambda: app.state.observed_signals.worker(
                sleep=lambda s: sv.nap("observed_outcomes", s),
                bars_source=lambda: app.state.observed_bars(app.state.ideas_service)
                if getattr(app.state, "ideas_service", None) else None), required=False, max_silence=900)
        # T-968: the shared market-context cache (NIFTY, BANKNIFTY) is refreshed every ~60 s in session hours only, so
        # the first Desk open after a quiet spell does not wait ~6 s on a cold Insight. No Insight read when closed.
        from orchestrator import market_context as _mctx
        if _mctx.warm_enabled():
            sv.spawn("market_context_warm", lambda: _mctx.warm_worker(sleep=lambda s: sv.nap("market_context_warm", s)),
                     required=False, max_silence=300)
        # T-189: Kite contract facts (lot, strike step, expiries) load now and refresh daily / after 08:35 IST.
        if os.getenv("CONTRACT_FACTS_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            sv.spawn("contract_facts", lambda: contract_facts_worker(insight_contract_fetch(manager)), required=False)
        # T-223: SIGTERM must end the decision SSE streams at once; uvicorn waits for open responses before it
        # runs this shutdown, which held every systemd stop until the 20 s SIGKILL.
        from orchestrator.shutdown import on_exit_signal, stop_tasks
        restore_signals = on_exit_signal(decision_events.close)
        try:
            yield
        finally:
            restore_signals()
            sentinel.stop()
            decision_events.close()
            from orchestrator import aiad_validation
            aiad_validation.shutdown()
            await supervisor.stop(timeout=2.0)
            try:
                await asyncio.wait_for(manager.close(), timeout=1.0)
            except Exception:  # includes TimeoutError; a stuck client must not hold the stop
                _log.warning("Provider client did not close cleanly during shutdown")
            await asyncio.to_thread(telemetry.close)

    app = FastAPI(
        title="Market Orchestrator",
        version="0.1.0",
        description="Local-first, read-only market evidence orchestration.",
        lifespan=lifespan,
    )
    app.state.repository = repo

    @app.exception_handler(ProviderError)
    async def provider_failure(_, exc: ProviderError):
        return JSONResponse(status_code=503, content={"detail": str(exc), "status": exc.status.value})
    app.add_middleware(RequestTelemetry, client=telemetry)
    from market_observability.web_guard import install_cross_site_guard
    install_cross_site_guard(app)  # T-089: foreign sites cannot POST to approve, toggle or refresh
    from market_observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'decisions')  # T-1190: every write needs the machine's service token
    from orchestrator.security_guards import install_security_headers
    install_security_headers(app)  # T-290 FT-36: frame-ancestors / X-Frame-Options
    from market_observability.version import build_info, install_version_route
    install_version_route(app, 'orchestrator')

    @app.middleware("http")
    async def revalidate_dashboard_assets(request, call_next):
        """Dashboard HTML/JS/CSS must revalidate so an updated workspace is never served from a stale cache."""
        response = await call_next(request)
        path = request.url.path
        if path in {"/", "/dashboard"} or path.endswith((".js", ".css", ".html")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    # T-250 V5: gzip JSON/JS/CSS/HTML (history 530 KB -> ~15 KB). Added last = outermost. The SSE stream and PNG
    # evidence images bypass it: compression would buffer the event stream.
    from orchestrator.http_perf import ChartCache, SelectiveGZip, sqlite_version
    app.add_middleware(SelectiveGZip, minimum_size=1024)
    # T-1564: the live store's write version for the list reads' 304 (every announced change + any commit to the file)
    app.state.read_version = lambda: (decision_events.seq, sqlite_version(config.database_path))

    # T-442: a GET / HEAD never writes. While one is answered the kept contract check (contract_validity memory) is
    # only read; the background lapse sweep and the write paths keep it current. Pure ASGI, so the flag reaches the
    # endpoint and the worker threads it starts (asyncio.to_thread / the threadpool copy the context).
    from orchestrator import contract_validity

    class ReadOnlyRequests:
        def __init__(self, app):
            self.inner = app

        async def __call__(self, scope, receive, send):
            if scope.get("type") != "http" or scope.get("method") not in ("GET", "HEAD"):
                return await self.inner(scope, receive, send)
            flag = contract_validity.read_only_requests()
            token = flag.set(True)
            try:
                await self.inner(scope, receive, send)
            finally:
                flag.reset(token)
    app.add_middleware(ReadOnlyRequests)

    app.include_router(operations.router())
    app.state.providers = manager
    app.state.decision_engine = engine
    app.state.candle_manager = candle_manager
    app.state.forecast_engine = forecast_engine
    app.state.risk_engine = risk_engine
    app.state.level_tracker = level_tracker
    app.state.trading_mode = config.trading_mode

    app.state.decision_events = decision_events

    @app.get('/api/orchestrator/events')
    async def decision_stream(request: Request, last_event_id: str | None = Query(default=None, max_length=64)):
        """T-586: decisions + small change hints. Resume with the Last-Event-ID header (EventSource sends it on
        reconnect) or ?last_event_id= (first connect). Contract: docs/ORCHESTRATOR_EVENTS.md."""
        from fastapi.responses import StreamingResponse
        resume = (request.headers.get('last-event-id') or last_event_id or '')[:64] or None
        # T-1651: no-transform, or the web app's Next proxy (compress on) gzips the stream and holds every frame
        # until the stream ends (measured 24 Oct through /mia-backend/orchestrator and the old /api/orchestrator rewrite)
        return StreamingResponse(decision_events.stream(resume), media_type='text/event-stream',
            headers={'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})

    @app.get('/api/orchestrator/events/stats')
    async def decision_stream_stats():
        """T-586: subscriber, drop and resync counters of the event stream (in memory; no SQLite)."""
        return decision_events.stats()

    # Small ephemeral candle cache; never a historical warehouse.
    from collections import OrderedDict
    import asyncio
    import time
    notification_ready = asyncio.Event()
    handoff_ready = asyncio.Event()
    replay_cache = OrderedDict()
    replay_lock = asyncio.Lock()
    chart_cache = ChartCache(max_entries=50)    # T-250 V6: lifetime follows the bar interval; stale-on-error
    chart_locks: dict = {}
    app.state.chart_cache = chart_cache
    chart_semaphore = asyncio.Semaphore(2)

    async def serve_chart(key, timeframe, build):
        """Fresh cache hit first (never queued behind Kite fetches); one fetch per key; on any failure serve the last
        good candles marked `stale` (with reason and age), never fabricated data. No earlier result: the error stands."""
        hit = chart_cache.fresh(key)
        if hit is not None:
            return hit
        if len(chart_locks) > 200:
            for stale_key in [k for k, v in chart_locks.items() if not v.locked()]:
                del chart_locks[stale_key]
        async with chart_locks.setdefault(key, asyncio.Lock()):
            hit = chart_cache.fresh(key)
            if hit is not None:
                return hit
            try:
                async with chart_semaphore:
                    result = await build()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - Kite/HTTP/provider failures all degrade to stale candles
                detail = exc.detail if isinstance(exc, HTTPException) else f"{type(exc).__name__}: {exc}"
                stale = chart_cache.stale(key, str(detail))
                if stale is None:
                    raise
                _log.warning("chart_served_stale key=%s reason=%s", key[0] if isinstance(key, tuple) else key,
                             type(exc).__name__)
                return stale
            chart_cache.put(key, result, timeframe)
            return result
    from orchestrator.watch_market import WatchMarket, UnknownInstrument
    watch_market = WatchMarket(manager)
    from orchestrator.tracker_quotes import router as tracker_quote_router
    app.include_router(tracker_quote_router(manager, watch_market))
    from orchestrator.universe import IndexUniverse
    index_universe = IndexUniverse(manager.client, repo)
    from orchestrator.ban_list import BanListStore
    ban_list_store = BanListStore(config.database_path)
    ban_list_store.initialize()
    from orchestrator.ideas.service import IdeasService
    from orchestrator.ideas.router import build_router as build_ideas_router
    # T-1429: the day's closed bars persist next to the decisions database, so a restart starts warm
    # (IDEAS_BAR_CACHE_PERSIST=false keeps the cache in memory only, as before)
    from orchestrator.ideas.service import BAR_CACHE_FILE
    persist_bars = os.getenv("IDEAS_BAR_CACHE_PERSIST", "true").strip().lower() not in ("0", "false", "no", "off")
    ideas_service = IdeasService(config, manager, watch_market, idea_store, ban_list=ban_list_store,
                                 bar_cache_path=Path(config.database_path).with_name(BAR_CACHE_FILE)
                                 if persist_bars else None)
    app.state.ideas_service = ideas_service
    # T-250 ADR-1: one single-flight cycle runner shared by the server-side scheduler and POST /refresh.
    from orchestrator.decision_scheduler import CycleRunner, DecisionScheduler
    cycle_runner = CycleRunner(lambda trigger: run_decision_cycle(trigger))
    decision_scheduler = DecisionScheduler(
        cycle_runner, beat=lambda: supervisor.beat("decision_scheduler"),
        report=supervisor.reporter("decision_scheduler"),   # T-1002: failed cycles in a row -> one incident
        # T-260: an in-session gap longer than interval + tolerance is an Operations fault event (not a restart).
        record_fault=lambda data: telemetry.emit("decision_scheduler_gap", level="WARNING", **data))
    app.state.supervisor, app.state.cycle_runner = supervisor, cycle_runner
    app.state.decision_scheduler = decision_scheduler
    app.include_router(build_ideas_router(config, ideas_service, idea_store))
    from orchestrator.signal_router import build_router as build_signal_router  # R-084 signal engine gateway
    app.include_router(signal_gateway := build_signal_router(config, ideas_service, idea_store))
    from orchestrator.desk_day import build_router as build_desk_day_router; app.include_router(build_desk_day_router(idea_store))   # 8 Oct user decisions: new-idea sound policy, ranked shortlist, NSE calendar
    from orchestrator.nifty_context_router import build_router as build_nifty_context_router; app.include_router(build_nifty_context_router(repo, idea_store, config))   # T-409 U1: NIFTY market-context card, read-only
    from orchestrator.desk_watch_router import build_router as build_desk_watch_router; app.include_router(build_desk_watch_router(repo, idea_store, config, ideas_service))   # 9 Oct demo: stable NIFTY bias, rule's contract + checks, morning watchlist, read-only
    from orchestrator.personal_closed_router import build_router as build_personal_closed_router; app.include_router(build_personal_closed_router(getattr(config, "trade_tracker_url", None)))   # 8 Oct: full closed-leg records for the desk Review card, read-only
    from orchestrator.personal_summary_router import build_router as build_personal_summary_router; app.include_router(build_personal_summary_router(getattr(config, "trade_tracker_url", None)))   # review S6 (8 Oct): compact read-only personal-trades summary for AIAD's trade desk
    from orchestrator.service_restart import build_router as build_service_restart_router; app.include_router(build_service_restart_router())   # T-1519: System › Health Restart button: records ONE request for the host watchdog (no Docker here)
    from orchestrator.personal_day_review import build_router as build_day_review_router; app.include_router(build_day_review_router(getattr(config, "trade_tracker_url", None), idea_store, config.database_path))   # T-1323 evening review: your trades vs MIA's paper ideas, facts only, read-only
    from orchestrator.personal_prices_router import build_router as build_personal_prices_router; app.include_router(build_personal_prices_router(getattr(config, "trade_tracker_url", None)))   # 8 Oct: live position prices (Kite stream) for the desk, read-only
    from orchestrator.desk_ai_router import build_router as build_desk_ai_router; app.include_router(build_desk_ai_router(repo, idea_store, getattr(config, "trade_tracker_url", None)))   # 9 Oct demo: desk AI assistant (AIAD explain / ask / debrief), advisory, read-only
    from orchestrator.observed_signals_router import build_router as build_observed_router; app.include_router(observed_router := build_observed_router(idea_store)); app.state.observed_signals, app.state.observed_bars = observed_router.observed_service, observed_router.observed_bars   # T-333 (R-098) observed-signals live board, read-only; T-953 its outcomes are stored by a worker
    from orchestrator.family_evidence import build_router as build_family_evidence_router; app.include_router(build_family_evidence_router())   # T-870 / T-872: each idea family's rule basis + latest measured edge, read-only, never a gate
    from orchestrator.ideas.picks import PicksService; from orchestrator.picks_router import build_router as build_picks_router; app.state.picks_service = PicksService(idea_store, ideas_service); app.include_router(build_picks_router(app.state.picks_service))   # R-093 picks board
    from orchestrator.premarket_plan_router import build_router as build_premarket_plan_router; app.include_router(build_premarket_plan_router(repo, idea_store, app.state.picks_service, ban_list_store, manager, config))   # T-337 game plan, read-only
    from orchestrator.session_outcomes_router import build_router as build_session_outcomes_router; app.include_router(build_session_outcomes_router(idea_store, getattr(config, "trade_tracker_url", None)))   # T-236 (R-082) session outcomes
    from orchestrator.quote_tape_router import build_router as build_quote_tape_router; app.include_router(build_quote_tape_router())   # T-977 recorded book at a moment (Tracker execution facts), read-only
    from orchestrator.paper_ledger_router import build_router as build_paper_ledger_router; app.include_router(build_paper_ledger_router(config.database_path))   # T-829/T-830 paper ledger (PAPER / SIMULATED), read-only
    from orchestrator.alert_review_router import build_router as build_alert_review_router; app.include_router(build_alert_review_router(config.database_path))   # T-1343 nightly alert review flaw board (PAPER / SIMULATED), read-only
    from orchestrator.day_review_router import build_router as build_day_review_feedback_router; app.include_router(build_day_review_feedback_router(idea_store, config.database_path, getattr(config, "trade_tracker_url", None)))   # T-1594 Day review: the session's cards after the close + the owner's marks (PAPER / SIMULATED)
    from orchestrator.strategy_register import build_router as build_strategy_register_router; app.include_router(build_strategy_register_router(config.database_path, idea_store))   # owner 22 Oct: rules and strategies with their results and changelog, read-only
    from orchestrator.backtest_summary import build_router as build_backtest_summary_router; app.include_router(build_backtest_summary_router())   # T-1021 Backtest page: per-family results, read-only
    from orchestrator.replay_check import build_router as build_replay_check_router; app.include_router(build_replay_check_router())
    from orchestrator.user_strategies_router import build_router as build_user_strategies_router; app.include_router(build_user_strategies_router())   # T-1242/T-1245 the user's own strategies: RESEARCH / USER, strategy_lab store only
    from orchestrator.why_quiet import build_router as build_why_quiet_router; app.include_router(build_why_quiet_router(idea_store))   # T-1060 why no alert: per family, ideas vs alerts vs held back, read-only   # T-1049 Backtest page: replay one recorded day through the alert service (own low-priority process, temp DBs)
    from orchestrator.alert_acks import AlertAcks; from orchestrator.alert_acks_router import build_router as build_alert_acks_router; app.include_router(build_alert_acks_router(alert_acks := AlertAcks(repo))); alert_acks.change_bus = decision_events   # T-283 ack/snooze + session mode
    from orchestrator.alerts.router import build_router as build_alerts_router; app.include_router(build_alerts_router(idea_store, alert_acks))   # T-911 the one alert read API (Desk, app shell, AIAD) + ack by alert id
    from orchestrator.alert_history import AlertHistory, default_source; from orchestrator.alert_history_router import build_router as build_alert_history_router; app.include_router(build_alert_history_router(alert_history := AlertHistory(repo, default_source(idea_store))))   # R-101 alert history + daily alert cap
    # T-948: the tables these routes keep are created once at startup (lifespan), so a first GET never writes.
    from orchestrator import aiad_validation as _aiad_validation, capital_snapshot as _capital_snapshot, observed_signals as _observed
    app.state.startup_schema = (lambda: _aiad_validation.ensure_schema(repo), alert_acks.ensure, alert_history.ensure,
                                signal_gateway.ensure_schema, lambda: _observed.initialize(idea_store),
                                app.state.picks_service.initialize, lambda: _capital_snapshot.initialize(repo))

    @app.get('/api/orchestrator/ban-list')
    async def get_ban_list():
        """Return the stored F&O derivatives ban list (most recent 90 day-entries)."""
        return {"entries": await asyncio.to_thread(ban_list_store.list_all),
                "loads": await asyncio.to_thread(ban_list_store.list_loads)}  # T-216: incl. "no bans" lists

    @app.post('/api/orchestrator/ban-list')
    async def set_ban_list(body: dict):
        """Replace the F&O derivatives ban list for a given date.

        Body: {"symbols": ["AAPL", "RELIANCE", ...], "as_of": "YYYY-MM-DD",
               "source": "NSE" | "MANUAL"}
        Symbols not in the list are automatically removed for that date.
        T-396 optional: "header_trade_date" (the pasted file's own trade date; must equal as_of) and
        "require_today": true (the Session page's paste fallback: refused unless as_of is today's IST date).
        """
        from datetime import date as _date
        try:
            from orchestrator.ban_list import SOURCES as _BAN_SOURCES, ist_today as _ban_today, normalise_symbols
            symbols = normalise_symbols(body.get('symbols', []))
            raw_date = body.get('as_of') or datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()  # IST trading day (F-7)
            as_of = _date.fromisoformat(str(raw_date))
            source = str(body.get('source', 'MANUAL')).upper()[:32]
            if source not in _BAN_SOURCES:
                raise ValueError(f'source must be one of {", ".join(_BAN_SOURCES)}')
            header = _date.fromisoformat(str(body['header_trade_date'])) if body.get('header_trade_date') else None
            if header is not None and header != as_of:
                raise ValueError(f'the list names trade date {header.isoformat()}, not {as_of.isoformat()}')
            if body.get('require_today') and as_of != _ban_today():
                raise ValueError(f'refused: the list is for trade date {as_of.isoformat()}, not today ({_ban_today().isoformat()})')
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f'Invalid ban-list payload: {exc}') from exc
        await asyncio.to_thread(ban_list_store.set_ban_list, symbols, as_of=as_of, source=source,
                                file_trade_date=header)   # T-374 (M-003)
        return {'set': len(symbols), 'as_of': as_of.isoformat(), 'source': source}

    from orchestrator.ban_list_router import build_router as build_ban_list_router   # T-396 state + Retry NSE fetch
    app.include_router(build_ban_list_router(ban_list_store))

    # T-216: after-close batch failures, UNAVAILABLE event sources and a missing F&O ban list, read-only.
    from orchestrator.batch_health import build_router as build_batch_health_router
    app.include_router(build_batch_health_router(ban_list_store, operations, idea_store))
    from orchestrator.storage_view import build_router as build_storage_router   # T-1516 System > Storage, read-only
    app.include_router(build_storage_router())
    from orchestrator.market_context import router as market_context_router   # R-089 / T-314: Insight analytics, information only
    app.include_router(market_context_router())
    from orchestrator.option_guide_router import build_router as option_guide_router; app.include_router(option_guide_router(config.insight_data_url))   # R-092 / T-316: information-only option guide
    from orchestrator.settings_overview import router as settings_overview_router; app.include_router(settings_overview_router(config))   # R-091: read-only settings catalogue
    from orchestrator.config_context import router as config_context_router; app.include_router(config_context_router())   # T-1208: the web's one config/context read (schedule, calendar, rules, facts, Insight context), read-only
    from orchestrator.risk_budget_router import build_router as build_risk_budget_router; app.include_router(build_risk_budget_router(repo, getattr(config, "trade_tracker_url", None)))   # T-323 / T-400: computed sizing display, no enforcement

    @app.get('/api/orchestrator/watch/catalogue')
    async def watch_catalogue():
        try:
            rows = await watch_market.catalogue()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        membership = await index_universe.snapshot()
        configured = {r['symbol'] for r in membership['members']}
        indices = [r for r in rows if r['segment'] == 'INDICES']
        stocks = [r for r in rows if r['exchange'] == 'NSE' and r['symbol'] in configured]
        return {'indices': indices, 'stocks': stocks,
            'option_underlyings': sorted({r['underlying'] for r in rows if r['exchange'] == 'NFO'}),
            'stock_scope': 'OFFICIAL_NIFTY50', 'membership': membership,
            'mode': 'WATCH_ONLY', 'cache_ttl_seconds': 3600}

    @app.get('/api/orchestrator/watch/contracts')
    async def watch_contracts(underlying: str = Query(min_length=1, max_length=80)):
        try:
            rows = await watch_market.catalogue()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {'items': [r for r in rows if r['exchange'] == 'NFO' and r['underlying'] == underlying],
            'mode': 'WATCH_ONLY'}

    @app.get('/api/orchestrator/watch/related')
    async def related_market(instrument_token: int = Query(gt=0)):
        try:
            selected = await watch_market.resolve(instrument_token)
            rows = await watch_market.catalogue()
        except UnknownInstrument as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        from orchestrator.watch_market import related_instruments
        return {'items': related_instruments(selected, rows), 'mode': 'WATCH_ONLY',
                'quote_poll_seconds': 5, 'candle_poll_seconds': 60}

    @app.get('/api/orchestrator/watch/chart')
    async def watch_chart(instrument_token: int = Query(gt=0), timeframe: str = '5m'):
        from datetime import timedelta
        from orchestrator.candles import fetch_zerodha_candles
        if timeframe not in TIMEFRAMES:
            raise HTTPException(422, 'Unsupported timeframe')
        try:
            instrument = await watch_market.resolve(instrument_token)
        except UnknownInstrument as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        cache_key = ('watch', instrument_token, timeframe)

        async def build():
            now = datetime.now(timezone.utc)
            days = {'1m':7, '3m':14, '5m':14, '15m':30, '60m':60, 'day':365}[timeframe]
            try:
                candles = await fetch_zerodha_candles(client=manager.client,
                    instrument_token=instrument_token, interval=timeframe,
                    from_dt=now-timedelta(days=days), to_dt=now)
            except PermissionError as exc:
                raise HTTPException(503, str(exc)) from exc
            candles = [c for c in candles if c.is_closed and c.close_time <= now][-500:]
            if not candles:
                raise HTTPException(503, 'No closed candles returned — check Kite token and market hours')
            result = await asyncio.to_thread(chart_projection, candles, instrument, timeframe)
            result['mode'] = 'WATCH_ONLY'
            result['price_axis'] = 'OPTION_PREMIUM' if instrument['exchange'] == 'NFO' else 'UNDERLYING_PRICE'
            return result

        return await serve_chart(cache_key, timeframe, build)

    @app.get("/chart-library.js", include_in_schema=False)
    async def chart_library():
        return FileResponse(_DASHBOARD_DIR / "vendor" / "lightweight-charts.js", media_type="text/javascript")   # T-901: vendored here

    @app.get("/option-alerts.js", include_in_schema=False)
    async def option_alert_script():
        return FileResponse(_DASHBOARD_DIR / "option-alerts.js", media_type="text/javascript")

    @app.get('/workspace.js', include_in_schema=False)
    async def workspace_script():
        return FileResponse(_DASHBOARD_DIR / 'workspace.js', media_type='text/javascript')

    @app.get('/replay-view.js', include_in_schema=False)
    async def replay_view_script():
        return FileResponse(_DASHBOARD_DIR / 'replay-view.js', media_type='text/javascript')

    # T-1398 (T-1394 section 5): the one-layout components. The shared core (mia/web/lib/ui-core: layoutCards, ages, KPI
    # state, breakpoints, ui.css) and the layout numbers (mia/web/lib/ui-layout.js) are ONE copy for web and Desk; the
    # Desk loads them from here as static files. Read-only, allow-listed names only (no path from the request).
    @app.get('/ui-tokens.css', include_in_schema=False)
    async def ui_tokens_css():
        return FileResponse(_DASHBOARD_DIR / 'ui-tokens.css', media_type='text/css')

    @app.get('/ui-layout.js', include_in_schema=False)
    async def ui_layout_script():
        return FileResponse(_UI_LIB_DIR / 'ui-layout.js', media_type='text/javascript')

    @app.get('/ui-core/{name}', include_in_schema=False)
    async def ui_core_file(name: str):
        match = _UI_CORE_NAME.fullmatch(name)
        path = _UI_LIB_DIR / 'ui-core' / name
        if not match or not path.is_file():
            raise HTTPException(404, 'File unavailable')
        return FileResponse(path, media_type='text/css' if match.group(1) == 'css' else 'text/javascript')

    @app.get('/{name}.js', include_in_schema=False)
    async def operational_script(name: str):
        if name not in {'related-charts', 'trade-alarm', 'operations', 'dashboard', 'release-ui', 'context-panel', 'alert-acks', 'alerts-fx', 'coach',
                        'desk-live-prices', 'desk-poll', 'desk-format', 'desk-rows', 'desk-model', 'desk-v2', 'desk-review', 'desk-tour', 'desk-ai', 'desk-watch', 'desk-view', 'desk-quick-view'} and name not in _UI_SCRIPTS:   # T-389 shared poller + desk v2 (+ Review view, tour); T-886 desk-view; T-1655 desk-rows
            raise HTTPException(404, 'Script unavailable')
        return FileResponse(_DASHBOARD_DIR / f'{name}.js', media_type='text/javascript')

    def require_sample_session():
        from orchestrator.release import sample_availability
        availability = sample_availability()
        if not availability['enabled']:
            raise HTTPException(403, availability['reason'])
        return availability

    @app.get('/api/orchestrator/release')
    async def release_readiness():
        from orchestrator.release import release_status
        return release_status(config, repo)

    @app.get("/api/orchestrator/demo/option-chart")
    async def demo_option_chart(option_type: str = "PE", timeframe: str = "5m"):
        require_sample_session()
        try:
            return sample_option_chart(option_type,timeframe)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc

    @app.get("/api/orchestrator/alerts/{decision_id}/chart")
    async def option_alert_chart(decision_id: str, timeframe: str = "5m"):
        from datetime import timedelta
        from orchestrator.candles import fetch_zerodha_candles
        if timeframe not in TIMEFRAMES:
            raise HTTPException(422,"Supported timeframes: 1m, 3m, 5m, 15m, 60m, day")
        evidence = await asyncio.to_thread(repo.decision_evidence, decision_id)
        decision = await asyncio.to_thread(repo.decision, decision_id)
        if not evidence or not decision:
            raise HTTPException(404,"Alert evidence not found")
        if decision["decision"] not in {"ALERT_CE","ALERT_PE"}:
            raise HTTPException(422,"Option chart requires an entry alert")
        try:
            contract = alert_contract(evidence)
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc
        if contract["option_type"] != ("CE" if decision["decision"]=="ALERT_CE" else "PE"):
            raise HTTPException(409,"Alert direction does not match contract")
        key=(decision_id,timeframe)

        async def build():
            api_key, access_token = manager.zerodha_credentials()
            if not api_key or not access_token:
                raise HTTPException(503,"Kite historical data credentials unavailable")
            now=datetime.now(timezone.utc)
            days={"1m":7,"3m":14,"5m":14,"15m":30,"60m":60,"day":365}[timeframe]
            try:
                candles=await fetch_zerodha_candles(client=manager.client,
                    instrument_token=int(contract["instrument_token"]),
                    interval=timeframe,from_dt=now-timedelta(days=days),to_dt=now)
            except PermissionError as exc:
                raise HTTPException(503,str(exc)) from exc
            candles=[c for c in candles if c.is_closed and c.close_time<=now][-500:]
            if not candles:
                raise HTTPException(503,"No option candles available — check Kite token and market hours")
            return await asyncio.to_thread(chart_projection,candles,contract,timeframe)

        return await serve_chart(key, timeframe, build)

    @app.post("/api/orchestrator/replay/kite")
    async def replay_kite(body: KiteReplayRequest):
        key = str(body.session_date)
        try:
            async with replay_lock:
                cached = replay_cache.get(key)
                if cached and time.monotonic() - cached[0] < 300:
                    request = cached[1]
                else:
                    request = await fetch_replay_session(manager.client, config, body.session_date)
                    replay_cache[key] = (time.monotonic(), request)
                    replay_cache.move_to_end(key)
                    while len(replay_cache) > 5:
                        replay_cache.popitem(last=False)
            decisions = await asyncio.to_thread(repo.decisions_for_date, key)
            evidence_by_id = {}
            for decision in decisions:
                decision_id = decision.get("decision_id")
                bundle_id = decision.get("evidence_bundle_id")
                if decision_id and bundle_id == decision_id:
                    evidence_by_id[bundle_id] = await asyncio.to_thread(repo.decision_evidence, bundle_id)
            report = await asyncio.to_thread(replay_day, request, decisions, evidence_by_id)
            report["source"] = "ZERODHA_KITE_HISTORICAL"
            report["cache_ttl_seconds"] = 300
            return report
        except PermissionError as exc:
            raise HTTPException(503, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

        except OSError as exc:
            raise HTTPException(503, "Saved broker session is unavailable") from exc
        except Exception as exc:  # noqa: BLE001 — say what failed instead of a bare 500 (RTX report, 5 Oct)
            _log.exception("Kite replay %s failed", key)
            raise HTTPException(500, f"Replay failed: {type(exc).__name__}: {str(exc)[:200]}") from exc

    @app.post("/api/orchestrator/replay/day")
    async def replay_session(body: ReplayRequest):
        try:
            import asyncio
            key = str(body.session_date)
            decisions = await asyncio.to_thread(repo.decisions_for_date, key)
            evidence_by_id = {}
            for decision in decisions:
                decision_id = decision.get("decision_id")
                bundle_id = decision.get("evidence_bundle_id")
                if decision_id and bundle_id == decision_id:
                    evidence_by_id[bundle_id] = await asyncio.to_thread(repo.decision_evidence, bundle_id)
            return await asyncio.to_thread(replay_day, body, decisions, evidence_by_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    async def dashboard(request: Request):
        # T-1401 (owner 23 Oct: "no standalone application opening"): the Desk lives only inside the web app's shell
        # (/orchestrator frames this page). A browser's top-level visit (Sec-Fetch-Dest: document) is sent to the web
        # app's Desk page; the frame (Sec-Fetch-Dest: iframe) and non-browser reads get the page as before.
        if request.headers.get("sec-fetch-dest", "").lower() == "document":
            return RedirectResponse(web_desk_url(request), status_code=302)
        return FileResponse(_DASHBOARD_DIR / "index.html")

    @app.get("/dashboard.css", include_in_schema=False)
    async def dashboard_css() -> FileResponse:
        return FileResponse(_DASHBOARD_DIR / "dashboard.css", media_type="text/css")

    @app.get("/alerts-fx.css", include_in_schema=False)
    async def alerts_fx_css() -> FileResponse:   # T-341: urgent-event effects (presentation only)
        return FileResponse(_DASHBOARD_DIR / "alerts-fx.css", media_type="text/css")

    @app.get("/desk-v2.css", include_in_schema=False)
    async def desk_v2_css() -> FileResponse:   # T-389 desk v2 (behind ?desk=v2)
        return FileResponse(_DASHBOARD_DIR / "desk-v2.css", media_type="text/css")

    @app.get("/desk-watch.css", include_in_schema=False)
    async def desk_watch_css() -> FileResponse:   # 9 Oct demo: NIFTY bias + morning watchlist (presentation only)
        return FileResponse(_DASHBOARD_DIR / "desk-watch.css", media_type="text/css")

    @app.get("/coach.css", include_in_schema=False)
    async def coach_css() -> FileResponse:   # T-340
        return FileResponse(_DASHBOARD_DIR / "coach.css", media_type="text/css")

    @app.get("/coach-content.json", include_in_schema=False)
    async def coach_content() -> FileResponse:   # T-340: editable coach text
        return FileResponse(_DASHBOARD_DIR / "coach-content.json", media_type="application/json")

    @app.get("/dashboard.js", include_in_schema=False)
    async def dashboard_js() -> FileResponse:
        return FileResponse(
            _DASHBOARD_DIR / "dashboard.js",
            media_type="text/javascript",
        )

    health_probe_cache: dict[str, Any] = {}   # T-374 (M-008): outbound probe results shared for a few seconds

    @app.get("/health/live")
    async def health_live() -> dict[str, Any]:
        """T-261 liveness: the process is up and serving. Always 200 while it answers; no I/O."""
        return {"status": "live", "service": "orchestrator", "as_of": datetime.now(timezone.utc).isoformat()}

    @app.get("/health/ready")
    async def health_ready():
        """T-261 readiness: 200 only when every REQUIRED supervised worker is alive with a fresh heartbeat and the
        database answers a read; otherwise 503 naming the failing loops. Loops run around the clock (they idle
        outside the session but keep beating), so there is no warm-up or off-session exemption to apply here.
        Decision-scheduler cadence gaps (T-260) are counted in the body but do not gate readiness."""
        import asyncio as _asyncio
        detail = supervisor.readiness()
        try:
            db_ok, db_error = await _asyncio.wait_for(_asyncio.to_thread(repo.readable), 2.0)
        except (TimeoutError, _asyncio.TimeoutError):
            db_ok, db_error = False, "database read did not answer within 2 s"
        config_ok, config_error = _config_check(config)
        checks = {"workers": bool(detail["ready"]), "database": db_ok, "config": config_ok}
        ready = all(checks.values())
        body = {"ready": ready, "service": "orchestrator", "checks": checks,
                "failed_checks": [name for name, ok in checks.items() if not ok], "config_error": config_error,
                "failing_workers": [w["name"] for w in detail["failing"]],
                "failing": detail["failing"], "required_workers": detail["required"],
                "degraded": detail["degraded"], "degraded_detail": detail["degraded_detail"],   # P4: not a gate
                "workers_without_heartbeat": detail["without_heartbeat"],
                "database_readable": db_ok, "database_error": db_error,
                "scheduler_gap_faults": decision_scheduler.gap_faults,
                "last_scheduler_gap_fault": decision_scheduler.last_gap_fault,
                "as_of": datetime.now(timezone.utc).isoformat()}
        return JSONResponse(status_code=200 if ready else 503, content=body)

    # T-585: the same aggregate under the proxied prefix. The desk page is served behind the client (the published web port), which
    # proxies /api/orchestrator/* but not /health, so the old health bar's /health read was a 404 there (every service red).
    @app.get("/api/orchestrator/health")
    @app.get("/health")
    async def health() -> dict[str, Any]:
        """Aggregated platform health — checks all configured services.

        T-212: `zerodha` is the Kite session state from the last Kite call (connected / expired / unverified /
        unconfigured), not merely "a token is stored"; an expired session makes the platform degraded, before the
        open too. `insight` is MIA's Kite-built Insight data service (INSIGHT_DATA_BASE_URL, :8004) and is healthy
        only while its Kite token is valid (owner 20 Oct: the remote reference feed and its probe are retired)."""
        import asyncio as _asyncio
        import time as _time
        now = datetime.now(timezone.utc)
        results: dict[str, str] = {"orchestrator": "healthy"}
        details: dict[str, str] = {}

        async def _bounded(fn, default):
            # 8 Oct: /health must answer fast even while a writer holds the database (M-008); a slow read reports
            # unknown instead of waiting behind the lock.
            try:
                return await _asyncio.wait_for(_asyncio.to_thread(fn), 1.0)
            except (TimeoutError, _asyncio.TimeoutError):
                return default

        async def _probe(url: str, key: str) -> None:
            try:
                r = await manager.client.get(url, timeout=1.5)
                results[key] = "healthy" if r.status_code < 400 else "degraded"
            except Exception:
                results[key] = "unreachable"

        insight_witness: dict[str, Any] = {}

        async def _probe_insight_data(base: str) -> None:
            try:
                r = await manager.client.get(f"{base}/health", timeout=1.5)
                body = r.json() if r.status_code < 400 else {}
            except Exception:
                results["insight"], details["insight"] = "unreachable", "Insight data service (Kite) did not answer"
                return
            if r.status_code >= 400 or not isinstance(body, dict):
                results["insight"], details["insight"] = "degraded", f"Insight data service returned HTTP {r.status_code}"
                return
            state = body.get("kite_token_state")
            if state is None:   # older service: only "token stored" is known
                state = "UNVERIFIED" if body.get("kite_logged_in") and not body.get("last_error") else "UNREACHABLE"
            insight_witness.update(state=state, detail=body.get("kite_token_detail"))
            results["insight"] = "healthy" if state == "VALID" else "degraded"
            details["insight"] = body.get("kite_token_detail") or f"Kite token state: {state}"

        from orchestrator.loopback_url import require_loopback
        server_base = require_loopback(
            getattr(config, "server_api_url", None) or os.getenv("SERVER_INTERNAL_URL"),
            "http://127.0.0.1:8000", "SERVER_INTERNAL_URL")
        from orchestrator.providers import INSIGHT_DATA_DEFAULT
        # T-409: the configured data service, else the local one (:8004) - the probe now runs even when the URL is unset
        insight_data_base = config.insight_data_url or INSIGHT_DATA_DEFAULT
        tracker_base = require_loopback(
            getattr(config, "tracker_url", None) or getattr(config, "trade_tracker_url", None),
            "http://127.0.0.1:8002", "TRADE_TRACKER_URL")

        def _probes():
            # built only when they will run: creating them on a cache hit left un-awaited coroutines (a RuntimeWarning
            # on every cached /health call, 8 Oct)
            out = [_probe(f"{server_base}/health", "server"), _probe(f"{tracker_base}/api/tracker/status", "tracker")]
            if insight_data_base:
                out.append(_probe_insight_data(insight_data_base))
            return out
        # M-008: /health is polled by the dashboard, the launchers and the watchdog; the outbound probes (short timeouts)
        # are shared for HEALTH_PROBE_CACHE_SECONDS (default 10) so a poll costs no network work.
        try:
            probe_ttl = float(os.getenv("HEALTH_PROBE_CACHE_SECONDS", "") or 10)
        except ValueError:
            probe_ttl = 10.0
        cached_probes = health_probe_cache.get("probes")
        if cached_probes and _time.monotonic() - cached_probes[0] < probe_ttl:
            results.update(cached_probes[1]); details.update(cached_probes[2]); insight_witness.update(cached_probes[3])
        else:
            await _asyncio.gather(*_probes(), return_exceptions=True)
            health_probe_cache["probes"] = (_time.monotonic(), dict(results), dict(details), dict(insight_witness))

        try:
            key, token = manager.zerodha_credentials()
            has_credentials: bool | None = bool(key and token)
        except (ProviderError, OSError):
            has_credentials = None
        if has_credentials is None:
            kite = {"state": "unavailable", "checked_at": None, "detail": "Kite credential file could not be read"}
        else:
            env_file = config.server_kite_env_file
            try:
                saved_at = datetime.fromtimestamp(env_file.stat().st_mtime, timezone.utc) if env_file.is_file() else None
            except OSError:
                saved_at = None
            row = next((r for r in await _bounded(repo.provider_health, []) if r["source"] == "ZERODHA"), None)
            kite = kite_token_state(row, has_credentials=has_credentials, now=now, credentials_saved_at=saved_at)
            # No recent Orchestrator call: the Insight data service checks the same session file.
            witness = insight_witness.get("state")
            if kite["state"] == "unverified" and witness in {"VALID", "EXPIRED"}:
                kite = {**kite, "state": "connected" if witness == "VALID" else "expired",
                        "detail": f"{insight_witness.get('detail') or witness} (checked by the Insight data service)"}
        zerodha = kite["state"]
        transition = kite_transitions.observe(zerodha)   # T-446: one event per Kite transition
        if transition:
            telemetry.emit("kite_state_changed", level="WARNING", **transition)
        last_dec = await _bounded(repo.latest_decision, None)
        last_update = last_dec.get("created_at") if last_dec else None

        # Required services decide the platform state; optional ones are reported but do not.
        # An expired Kite session also degrades it (T-212).
        required = ["orchestrator", "server", "tracker"]
        optional = ["insight"] if insight_data_base else []
        # T-250 ADR-2: real readiness. A required worker that is failed/stale, or a database that cannot take a
        # write, makes this service (and so the platform) degraded. HTTP status and existing keys are unchanged.
        workers_ok, bad_workers = supervisor.ready()
        db_ok, db_error = await _asyncio.to_thread(repo.readable)   # M-008: read probe, never a write lock
        ready = workers_ok and db_ok
        results["orchestrator"] = "healthy" if ready else "degraded"
        overall = ("healthy" if all(results.get(name) == "healthy" for name in required) and zerodha != "expired"
                   else "degraded")

        def _session_schedule_status() -> dict[str, Any]:
            from orchestrator.session import MarketSessionEngine
            return MarketSessionEngine().schedule_status()

        return {
            "ready": ready,
            "ready_detail": {"failed_workers": bad_workers, "database_writable": db_ok, "database_error": db_error,
                             "scheduler_gap_faults": decision_scheduler.gap_faults,   # T-260: counted, not a gate
                             "degraded": [d["name"] for d in supervisor.degraded()]},   # P4: not a gate
            "workers": supervisor.states(),
            "scheduler": decision_scheduler.status(),
            # T-360: today's exchange session schedule (UNVERIFIED -> no new alerts; reasons and sources shown).
            "session_schedule": _session_schedule_status(),
            "platform": overall,
            "required": required,
            "optional": optional,
            "version": build_info("orchestrator"),
            "orchestrator": results["orchestrator"],
            "server": results.get("server", "unreachable"),
            "insight": results.get("insight", "unreachable" if insight_data_base else "unconfigured"),
            "insight_detail": details.get("insight"),
            "tracker": results.get("tracker", "unreachable"),
            "zerodha": zerodha,
            "zerodha_detail": kite["detail"],
            "zerodha_checked_at": kite["checked_at"],
            "last_market_update": last_update,
            "as_of": utc_iso(now),
        }

    @app.get("/api/orchestrator/status")
    async def status() -> dict[str, Any]:
        health_rows = [
            row
            for row in await asyncio.to_thread(repo.provider_health)
            if row["source"] in _CANONICAL_PROVIDERS
        ]
        now = datetime.now(timezone.utc)
        for row in health_rows:
            last_success = row.get("last_success_at")
            if last_success:
                elapsed = (
                    now - datetime.fromisoformat(last_success).astimezone(timezone.utc)
                ).total_seconds()
                row["stale_seconds"] = max(0, round(elapsed, 2))
                if elapsed > config.freshness_seconds and row["status"] == "VALID":
                    row["status"] = "STALE"
            else:
                row["stale_seconds"] = None
        # MIA-T-105: say what a row means — pass-through vs direct, and closed market vs a failing provider.
        from orchestrator.session import MarketSession, MarketSessionEngine
        session_now = MarketSessionEngine().current_session(now)
        market_open = session_now in {MarketSession.PRE_MARKET, MarketSession.OPENING, MarketSession.ACTIVE,
                                      MarketSession.LATE_SESSION, MarketSession.CLOSING, MarketSession.CLOSING_AUCTION}
        for row in health_rows:
            upstream = str(row.get("upstream_source") or "")
            row["role"] = (f"pass-through of {upstream.split('/')[0].strip().title()} ({upstream})" if "/" in upstream
                           else "direct broker feed (Kite)" if row["source"] == "ZERODHA" else "direct feed")
            row["market_session"] = session_now.value
            error = str(row.get("last_error") or "")
            if row["status"] == "VALID":
                row["interpretation"] = "Live and fresh"
            elif error == AUTH_FAILED:
                # T-212 / F4: an auth failure is an outage whatever the session; it must be fixed before the open.
                row["interpretation"] = (f"Outage: Kite rejected the session token. {KITE_LOGIN_MESSAGE}"
                                         if row["source"] == "ZERODHA" else
                                         "Outage: the upstream rejected its credentials, its session needs a new login")
            elif row["status"] == "UNCONFIGURED":
                row["interpretation"] = "Not configured"
            elif row["status"] == "DISCONNECTED" and not market_open:
                row["interpretation"] = (f"Outage: provider unreachable ({error or 'no detail'}), "
                                         "not explained by the closed market")
            elif not market_open:
                row["interpretation"] = "Market closed: no fresh quotes are expected (not an outage)"
            else:
                row["interpretation"] = "Provider failing during market hours: check the last error"
        from orchestrator import loop_watchdog
        return {
            "service": "market-orchestrator",
            "status": "ready",
            "as_of": utc_iso(now),
            "mode": config.trading_mode,
            "providers": health_rows,
            "latest_decision": await asyncio.to_thread(repo.latest_decision),
            "scheduler": decision_scheduler.status(),   # T-250: last_run_at / next_run_at / last_error
            "risk_today": risk_engine.risk_today(),     # T-340 polish: top-bar daily loss / trades meter (read-only)
            "event_loop": loop_watchdog.stats(),        # T-1568: how often the loop woke late since the start
        }

    @app.get("/api/orchestrator/contract-facts")
    async def contract_facts() -> dict[str, Any]:
        """T-189: Kite contract facts per option underlying — source, lot, strike step, expiries, fetch times,
        state (FRESH / CONTRACT_FACTS_MISSING / _STALE / _EARLY), last error and config drift."""
        return get_contract_facts().status(get_registry().option_roots())

    @app.get("/api/orchestrator/providers")
    async def provider_health() -> list[dict[str, Any]]:
        return (await status())["providers"]

    @app.get("/api/providers/insight/status")
    async def insight_status() -> dict[str, Any]:
        try:
            return await manager.fetch_insight_status()
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @app.get("/api/providers/insight/market/indices")
    async def insight_indices() -> dict[str, Any]:
        """Pass-through of the Insight data service's index feed (the INSIGHT cross-check). The dashboard strip reads
        /api/market/indices (Kite) instead (T-213)."""
        try:
            body = dict(await manager.fetch_insight_indices())
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
        # T-213: an upstream *_LIVE label without any source timestamp is not evidence of a live feed.
        rows = body.get("indices") if isinstance(body.get("indices"), list) else []
        stamped = any(body.get(k) for k in ("timestamp", "updatedAt", "as_of")) or any(
            isinstance(r, dict) and r.get("timestamp") for r in rows)
        if not stamped:
            verdict = dict(body.get("orchestrator") or {})
            body["orchestrator"] = {**verdict, "observed_at": None, "received_at": verdict.get("observed_at"),
                                    "label_verified": False,
                                    "note": f"Upstream label '{body.get('source')}' has no source timestamp: not verified live"}
        return body

    @app.get("/api/market/indices")
    async def market_indices() -> dict[str, Any]:
        """T-213: index levels, India VIX and breadth from MIA's Kite-built Insight data service (:8004), with the
        Orchestrator's verdict (status, source timestamp, age). The dashboard index strip reads this.
        An unavailable provider is a state, not a failed request: HTTP 200 with status UNAVAILABLE, no index rows
        and the reason (e.g. "Kite session expired"); dashboards show '--' (same pattern as the scanner proxy's
        engine: UNREACHABLE)."""
        try:
            return await manager.fetch_kite_indices()
        except ProviderError as exc:
            return {
                "status": "UNAVAILABLE",
                "provider_status": exc.status.value,
                "detail": str(exc),
                "source": None,
                "indices": [],
                "orchestrator": {"status": "UNAVAILABLE", "observed_at": None, "feed": "INSIGHT_DATA",
                                 "label": "Kite via MIA Insight data (unavailable)", "note": str(exc)},
            }

    @app.get("/api/market/quotes")
    async def market_quotes(
        symbols: Annotated[list[str], Query()],
    ) -> dict[str, Any]:
        if not symbols:
            raise HTTPException(
                status_code=422, detail="At least one symbol is required"
            )
        if len(symbols) > 50:
            raise HTTPException(
                status_code=422,
                detail="A quote batch may contain at most 50 instruments",
            )

        instruments: list[str] = []
        for raw_symbol in symbols:
            instrument = raw_symbol.strip().upper()
            if len(instrument) > 60 or not _INSTRUMENT_PATTERN.fullmatch(instrument):
                raise HTTPException(
                    status_code=422,
                    detail=f"Invalid NSE/BSE instrument: {raw_symbol}",
                )
            if instrument not in instruments:
                instruments.append(instrument)

        if not instruments:
            raise HTTPException(
                status_code=422, detail="No unique symbols were supplied"
            )
        try:
            quotes = await manager.fetch_zerodha_quotes(instruments)
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            # F7-02: a rejected Kite token reads the same everywhere (not the internal "Provider authentication failed").
            raise HTTPException(status_code=status_code,
                                detail=KITE_LOGIN_MESSAGE if str(exc) == AUTH_FAILED else str(exc)) from exc
        quote_statuses = {quote["status"] for quote in quotes}
        result_status = (
            "LIVE"
            if "VALID" in quote_statuses
            else "STALE"
            if "STALE" in quote_statuses
            else "UNAVAILABLE"
        )
        return {
            "source": "ZERODHA",
            "status": result_status,
            "as_of": utc_iso(datetime.now(timezone.utc)),
            "quotes": quotes,
        }

    @app.get("/api/orchestrator/chart-data")
    async def chart_data(
        symbol: str = "NIFTY",
        interval: str = "5minute",
        days: int = 2,
    ) -> dict[str, Any]:
        """Return Zerodha OHLCV candles for the requested symbol and interval.

        symbol  : instrument id from the registry (NIFTY, BANKNIFTY, ...) or
                  a Zerodha NSE/BSE symbol like 'NSE:RELIANCE'
        interval: minute | 3minute | 5minute | 15minute | 30minute | 60minute | day | week | month
        days    : number of calendar days of history (1–60)
        """
        if days < 1 or days > 60:
            raise HTTPException(status_code=422, detail="days must be between 1 and 60")
        # FT-34: an unknown interval was forwarded and silently answered with 5-minute candles.
        if interval not in _CHART_INTERVALS:
            raise HTTPException(status_code=422, detail="Unsupported interval")

        api_key, access_token = manager.zerodha_credentials()
        if not api_key or not access_token:
            raise HTTPException(status_code=503, detail=KITE_LOGIN_MESSAGE)

        # Resolve instrument token
        registry = get_registry()
        token: int | None = None
        clean_symbol = symbol.strip().upper()

        inst = registry.get(clean_symbol)
        if inst and inst.zerodha_token:
            token = inst.zerodha_token
        elif clean_symbol == "NIFTY":
            token = 256265
        elif clean_symbol == "BANKNIFTY":
            token = 260105
        elif clean_symbol == "FINNIFTY":
            token = 257801
        else:
            raise HTTPException(
                status_code=404,
                detail=f"No instrument token found for '{symbol}'. "
                       "Supported: NIFTY, BANKNIFTY, FINNIFTY, and configured instruments. "
                       "Check config/instruments.yaml to add more."
            )

        from datetime import timedelta as _td
        now = datetime.now(timezone.utc)
        from_dt = now - _td(days=days)

        try:
            candles = await fetch_zerodha_candles(
                client=manager.client,
                instrument_token=token,
                interval=interval,
                from_dt=from_dt,
                to_dt=now,
            )
        except Exception as exc:
            text = str(exc)
            if "403" in text or "TokenException" in text or "access_token" in text.lower():
                raise HTTPException(status_code=503, detail=KITE_LOGIN_MESSAGE) from exc
            raise HTTPException(status_code=502, detail=f"Zerodha fetch failed: {exc}") from exc

        # Convert to lightweight-charts compatible format
        bars = [
            {
                "time": int(c.open_time.timestamp()),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
            }
            for c in candles
        ]

        # EMA20 and EMA50 from the one indicator implementation (T-958, market_contracts.indicators)
        from market_contracts.indicators import ema as _shared_ema

        closes = [c.close for c in candles]
        ema20 = _shared_ema(closes, 20)
        ema50 = _shared_ema(closes, 50)

        indicators = {
            "ema20": [
                {"time": int(c.open_time.timestamp()), "value": v}
                for c, v in zip(candles, ema20)
                if v is not None
            ],
            "ema50": [
                {"time": int(c.open_time.timestamp()), "value": v}
                for c, v in zip(candles, ema50)
                if v is not None
            ],
        }

        return {
            "symbol": clean_symbol,
            "interval": interval,
            "from": from_dt.isoformat(),
            "to": now.isoformat(),
            "candles": bars,
            "indicators": indicators,
            "count": len(bars),
        }

    @app.post("/api/orchestrator/refresh")
    async def refresh() -> dict[str, Any]:
        """Manual "Refresh now" (T-250 ADR-1): joins a cycle already running, and is answered from the last cycle
        when called again within REFRESH_MIN_INTERVAL_SECONDS. The scheduled cycle needs no browser."""
        return await cycle_runner.run("manual")

    async def run_decision_cycle(trigger: str) -> dict[str, Any]:
        results = await manager.refresh()

        provider_agreement = providers_agree(results, config)
        source_state = provider_source_state(results, config)   # T-409 / U2: single live source (Kite) is usable

        analysis = await run_analysis(
            http_client=manager.client,
            settings=config,
            repo=repo,
            candle_manager=candle_manager,
            forecast_engine=forecast_engine,
            risk_engine=risk_engine,
            level_tracker=level_tracker,
            provider_agreement=provider_agreement,
            provider_manager=manager,
            source_state=source_state,
        )

        decision = await asyncio.to_thread(engine.create_decision, results, analysis)   # sync SQLite: off the loop
        # T-564: config hash + SQLite write (config_snapshots, provenance) in a thread, never on the event loop
        await asyncio.to_thread(config_snapshot.check)   # T-289: baseline at the first cycle; CHANGED later
        handoff_ready.set()
        notification_ready.set()
        decision_events.publish(decision)

        # Notification outbox was persisted atomically with the decision.

        return {
            "trigger": trigger,
            "decision": decision,
            "analysis_status": analysis.get("status", "UNAVAILABLE"),
            "provider_results": [
                {
                    "source": result["source"],
                    "status": result["status"],
                    "latency_ms": result["latency_ms"],
                    "error": result["error"],
                    "snapshot": (
                        _snapshot_json(result["snapshot"])
                        if result["snapshot"] is not None
                        else None
                    ),
                }
                for result in results
            ],
        }

    @app.get("/api/orchestrator/demo")
    async def demo_snapshot() -> dict[str, Any]:
        """Deterministic SIMULATED snapshot for dashboard evaluation when markets
        are closed or credentials are not configured. Never treat as live data."""
        require_sample_session()
        import random
        r = random.Random(42)  # deterministic seed so repeated calls produce same shape
        _t = datetime.now(timezone.utc).isoformat()
        close = 24_513.50
        vwap  = 24_488.20
        ema20 = 24_450.10
        ema50 = 24_390.80
        ema200= 23_820.00
        atr   = 82.40
        rsi   = 62.5
        return {
            "mode": "SIMULATED",
            "warning": "This is DEMO data. Do NOT act on it.",
            "as_of": _t,
            "nifty": {
                "price": close,
                "change": +148.30,
                "change_pct": +0.61,
                "high": 24_568.90,
                "low": 24_410.00,
                "previous_close": 24_365.20,
                "mode": "SIMULATED",
            },
            "regime": {
                "regime": "TRENDING_BULLISH",
                "confidence": "STRONG",
                "trend_score": 4,
                "ema_alignment": "BULLISH",
                "supertrend_signal": "BULLISH",
                "price_vs_vwap": "ABOVE",
                "rsi_zone": "BULLISH",
                "breadth_signal": "NEUTRAL",
                "reasons": ["EMA 20 > EMA 50 > EMA 200 — full bullish stack",
                            "Price above VWAP — intraday bias bullish",
                            "Supertrend bullish"],
                "conflicts": [],
                "mode": "SIMULATED",
            },
            "direction": {
                "bias": "CE_BIAS",
                "strength": "STRONG",
                "data_confidence": "HIGH",
                "contributing_factors": ["Price above VWAP", "EMA alignment bullish",
                                          "Supertrend bullish", "RSI in bullish zone"],
                "opposing_factors": [],
                "block_reasons": [],
                "mode": "SIMULATED",
            },
            "technical": {
                "close": close,
                "vwap": vwap,
                "ema_20": ema20,
                "ema_50": ema50,
                "ema_200": ema200,
                "atr": atr,
                "atr_pct": round(atr / close * 100, 3),
                "rsi": rsi,
                "supertrend_direction": 1,
                "supertrend_value": 24_320.00,
                "bollinger_middle": 24_450.00,
                "bollinger_upper": 24_632.00,
                "bollinger_lower": 24_268.00,
                "bollinger_percent_b": 0.74,
                "candle_count": 78,
                "sufficient_data": True,
                "mode": "SIMULATED",
            },
            "breadth": {
                "advance": 32,
                "decline": 18,
                "adr": 1.78,
                "pct_above_vwap": 68.0,
                "signal": "NEUTRAL",
                "data_coverage": 1.0,
                "mode": "SIMULATED",
            },
            "setup": {
                "state": "WATCH_CE",
                "direction": "CE",
                "watch_level": 24_570.00,
                "entry_trigger": 24_619.14,
                "invalidation": vwap,
                "quality": "GOOD",
                "warnings": [],
                "mode": "SIMULATED",
            },
            "risk": {
                "decision": "ALLOWED",
                "blocks": [],
                "warnings": ["Breadth OI data unavailable — weight redistributed"],
                "mode": "SIMULATED",
            },
        }

    @app.get("/api/orchestrator/market/nifty")
    async def market_nifty() -> dict[str, Any]:
        market = await asyncio.to_thread(repo.latest_snapshot, "NIFTY")
        if market is None:
            return {
                "instrument": "NIFTY",
                "status": "MISSING",
                "observations": [],
            }
        market["observations"] = [
            observation
            for observation in market["observations"]
            if observation["source"] in _CANONICAL_PROVIDERS
        ]
        return market

    @app.get("/api/orchestrator/market/regime")
    async def market_regime() -> dict[str, Any]:
        stored = await asyncio.to_thread(repo.latest_regime_snapshot, "NIFTY")
        if stored is None:
            return {
                "instrument": "NIFTY",
                "status": "UNAVAILABLE",
                "reason": "No regime data yet — trigger a refresh to compute it.",
            }
        from orchestrator import market_status, regime_vocab   # T-282 / T-279
        captured = await asyncio.to_thread(market_status.captured_at, repo, "regime", "NIFTY")
        return {
            "instrument": "NIFTY",
            **stored,
            **market_status.data_status(captured),
            "canonical_regime": regime_vocab.evidence_regime(stored, captured),
        }

    @app.get("/api/orchestrator/signals")
    async def signals() -> dict[str, Any]:
        snapshot = await asyncio.to_thread(repo.latest_technical_snapshot, "NIFTY", "5m")
        breadth = await asyncio.to_thread(repo.latest_breadth_snapshot)
        if snapshot is None:
            return {
                "instrument": "NIFTY",
                "status": "UNAVAILABLE",
                "signals": [],
                "reason": "No technical data yet — trigger a refresh.",
            }
        from orchestrator import market_status   # T-282
        captured = await asyncio.to_thread(market_status.captured_at, repo, "breadth")
        return {
            "instrument": "NIFTY",
            **market_status.data_status(captured),
            "technical": snapshot,
            "breadth": ({**breadth, **market_status.rank_contributors(breadth.get("top_contributors"))}
                        if breadth else breadth),
        }

    @app.get("/api/orchestrator/decision")
    async def decision() -> dict[str, Any]:
        current = await asyncio.to_thread(repo.latest_decision)
        # T-442: a GET never writes. Startup saves the first decision; on an empty database this read builds the same
        # initial decision without saving it (same shape; AIAD's connector validates it).
        return current if current is not None else await asyncio.to_thread(engine.create_decision, persist=False)

    @app.get("/api/orchestrator/ai-validations")
    async def ai_validations(limit: int = 50, decision_id: str | None = None) -> dict[str, Any]:
        """AIAD's advisory analysis of signals (read-only; never affects decisions)."""
        from orchestrator import aiad_validation
        limit = max(1, min(limit, 500))
        return {**aiad_validation.summary(repo),
                "validations": aiad_validation.list_validations(repo, limit, decision_id)}

    @app.get("/api/orchestrator/setup")
    async def setup() -> dict[str, Any]:
        forecast_summary = forecast_engine.summary_dict()
        stored = await asyncio.to_thread(repo.latest_forecast, "NIFTY")
        return {
            "instrument": "NIFTY",
            "status": forecast_summary["status"],
            "setup": forecast_summary["forecast"],
            "stored": stored,
            "restart": forecast_summary["restart"],             # T-487: RESTORED / FORECAST_RESET_BY_RESTART / CLEAN_START
            "reset_marker": forecast_summary["reset_marker"],   # T-487: set while NO_TRADE awaits a new setup
            "trading_mode": config.trading_mode,
            "as_of": utc_iso(datetime.now(timezone.utc)),
        }

    @app.get("/api/orchestrator/breadth")
    async def breadth() -> dict[str, Any]:
        stored = await asyncio.to_thread(repo.latest_breadth_snapshot)
        if stored is None:
            return {
                "instrument": "NIFTY50_CONSTITUENTS",
                "status": "UNAVAILABLE",
                "reason": "No breadth data yet — trigger a refresh.",
            }
        from orchestrator import market_status   # T-282
        captured = await asyncio.to_thread(market_status.captured_at, repo, "breadth")
        return {
            "instrument": "NIFTY50_CONSTITUENTS",
            **stored,
            **market_status.rank_contributors(stored.get("top_contributors")),
            **market_status.data_status(captured),
        }

    @app.get("/api/orchestrator/options")
    async def options(
        symbol: str = Query(default="NIFTY", min_length=1, max_length=30,
                            pattern=r"^[A-Z0-9][A-Z0-9&_-]{0,29}$"),
    ) -> dict[str, Any]:
        """T-292 FT-39: pass through Kite's option chain from the loopback Insight data service."""
        try:
            payload = await manager.fetch_insight_options(symbol=symbol)
        except ProviderError as exc:
            return {
                "instrument": symbol,
                "status": "UNAVAILABLE",
                "provider": "KITE",
                "provider_label": "Kite via MIA Insight data (unavailable)",
                "strikes": [],
                "reason": str(exc),
            }
        provider = str(payload.get("provider") or "KITE")
        return {
            **payload,
            "instrument": payload.get("symbol") or symbol,
            "provider": provider,
            "provider_label": f"{provider} via MIA Insight data",
        }

    @app.get("/api/orchestrator/history")
    async def history(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        view: str | None = Query(default=None, pattern="^full$"),
    ) -> dict[str, Any]:
        # T-566: list rows carry the NIFTY context card compacted (2.6 KB -> under 1 KB per row; 523 KB of a 200-row
        # read on 9 Oct). view=full returns the stored decisions unchanged.
        def read() -> list[dict[str, Any]]:
            rows = repo.decision_history(limit, offset)
            return rows if view == "full" else [_list_decision(d) for d in rows]
        return {
            "items": await asyncio.to_thread(read),
            "limit": limit,
            "offset": offset,
            "view": view or "list",
        }

    def _list_decision(decision: Any) -> Any:
        """T-566: a decision row for a list read. Its nifty_context keeps the card's summary, levels, notes, time and
        kind, the integrity status and the source state (every field a list reader uses: AIAD trade desk
        compact_nifty_context, option alerts, dashboard audit); the per-check integrity detail is left out."""
        ctx = decision.get("nifty_context") if isinstance(decision, dict) else None
        if not isinstance(ctx, dict):
            return decision
        integrity = ctx.get("integrity") if isinstance(ctx.get("integrity"), dict) else {}
        source = ctx.get("source") if isinstance(ctx.get("source"), dict) else {}
        compact = {k: ctx[k] for k in ("as_of", "kind", "information_only", "entry_alerts", "notes", "summary", "levels")
                   if k in ctx}
        compact["integrity"] = {k: integrity[k] for k in ("status", "evidence_usable", "phase") if k in integrity}
        compact["source"] = {k: source[k] for k in ("state", "keys") if k in source}
        compact["view"] = "compact"
        return {**decision, "nifty_context": compact}

    @app.get("/api/orchestrator/history/latest")
    async def history_latest(after: str | None = Query(default=None, max_length=80),
                             limit: int = Query(default=20, ge=1, le=50)) -> dict[str, Any]:
        """T-250 V1: the alarm's cheap poll. Entry-alert decisions newer than `after` (a decision id) only; an
        unchanged state is a ~100-byte response. `poll_seconds` is the interval the client should use."""
        latest_id, items = await asyncio.to_thread(repo.decisions_after, after, limit)
        try:
            poll = max(10.0, float(os.getenv("ALARM_POLL_SECONDS", "") or 30))
        except ValueError:
            poll = 30.0
        return {"latest_id": latest_id, "items": items, "poll_seconds": poll}

    @app.get('/api/orchestrator/evidence/{decision_id}/image')
    async def frozen_evidence_image(decision_id:str):
        from fastapi.responses import Response
        from orchestrator.evidence_image import render
        import asyncio
        evidence=await asyncio.to_thread(repo.decision_evidence,decision_id)
        if not evidence:
            raise HTTPException(404,'Frozen evidence unavailable')
        try:
            png=await asyncio.to_thread(render,evidence)
        except (ValueError,KeyError,TypeError) as error:
            raise HTTPException(409,f'Cannot render frozen evidence ({type(error).__name__})') from error
        return Response(png,media_type='image/png',headers={'Cache-Control':'private, max-age=86400'})

    @app.get("/api/orchestrator/paper-trades")
    async def paper_trades(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        tracker_url = config.trade_tracker_url
        if tracker_url:
            from orchestrator.loopback_url import service_client, within

            async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
                async with service_client(5.0) as _c:
                    resp = await _c.get(
                        f"{tracker_url}/api/tracker/trades",
                        params={"limit": limit, "offset": offset},
                    )
                    resp.raise_for_status()
                    return resp.json()

            try:
                return await within(call(), 5.0)
            except Exception as exc:
                _log.warning("Trade Tracker proxy failed: %s", exc)
        return {"items": [], "limit": limit, "offset": offset, "status": "TRADE_TRACKER_UNAVAILABLE"}

    @app.get("/api/orchestrator/evidence/{decision_id}")
    async def evidence(decision_id: str) -> dict[str, Any]:
        found = await asyncio.to_thread(repo.decision_evidence, decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision evidence not found")
        return found

    @app.get("/api/orchestrator/explanation/{decision_id}")
    async def explanation(decision_id: str) -> dict[str, Any]:
        found = await asyncio.to_thread(repo.decision, decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        return found

    @app.get("/api/orchestrator/explanation/{decision_id}/ai")
    async def explanation_ai(decision_id: str) -> dict[str, Any]:
        """Plain-language, evidence-grounded explanation from AIAD (local models, advisory only)."""
        from orchestrator.aiad_text import AiadUnavailable, explain_decision
        found = await asyncio.to_thread(repo.decision, decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        try:
            out = await explain_decision(found)
        except AiadUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"AI explanation unavailable (AIAD): {exc}") from exc
        return {"decision_id": decision_id, "model": out["model"], **out,
                "provider": out["provider"]["label"], "provider_detail": out["provider"],   # S8: from model_path
                "explanation": (out["analysis"] or {}).get("summary", ""), "decision": found}

    @app.post("/api/orchestrator/batch/daily")
    async def daily_batch(
        date: str | None = Query(default=None, description="ISO date YYYY-MM-DD, defaults to today"),
    ) -> dict[str, Any]:
        """Run post-market daily summary batch for the given date."""
        from datetime import date as _date
        from market_contracts.session_date import ist_today
        iso_date = date or ist_today().isoformat()   # T-443: the IST session date, not the host's
        try:                       # FT-34: a malformed date used to return an empty "ok" summary
            _date.fromisoformat(iso_date)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="date must be a valid YYYY-MM-DD") from exc
        decisions = repo.decisions_for_date(iso_date)
        summary = _build_daily_summary(decisions, iso_date)
        repo.save_daily_summary(summary)
        return {"status": "ok", "summary": summary}

    @app.get("/api/orchestrator/batch/daily")
    async def daily_batch_history(
        limit: int = Query(default=30, ge=1, le=90),
    ) -> dict[str, Any]:
        summaries = repo.list_daily_summaries(limit)
        return {"items": summaries, "count": len(summaries)}

    return app
