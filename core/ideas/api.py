from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse

from ideas import bar_source
from ideas.candles import CandleManager
from ideas.instruments import contract_facts_worker, get_contract_facts, get_registry, insight_contract_fetch
from ideas.config import Settings, load_settings
from ideas.kite_messages import KITE_LOGIN_MESSAGE
from ideas.market_client import AUTH_FAILED, MarketClient, ProviderError, kite_token_state
from ideas.ideas.barcache import read_closed
from ideas.watch_market import OPTION_EXCHANGES
from ideas.ideas.risk_gate import DayRiskMeter
from ideas.storage import Repository, utc_iso
from ideas.clock import IST
from ideas.option_charts import TIMEFRAMES, chart_projection, sample_option_chart
from shared.contracts import trades_client   # T-2838: the one trades URL rule


def web_desk_url(request: Request) -> str:
    """T-1401: where a top-level visit to the Desk page goes: the web app's Desk page. Behind the web app's proxy (it sets
    x-forwarded-host) that is the same origin's /ideas; a direct visit to this service goes to MARKETMIND_WEB_URL
    (the web app's origin; default the same host on MARKETMIND_WEB_PORT, which compose sets from the stack's published
    port in deploy/docker/environments.json, T-1603)."""
    if request.headers.get("x-forwarded-host"):
        return "/ideas"
    base = os.environ.get("MARKETMIND_WEB_URL", "").strip().rstrip("/")
    if not base:
        host = request.url.hostname or "127.0.0.1"
        port = os.environ.get("MARKETMIND_WEB_PORT", "").strip() or "4000"
        base = f"{request.url.scheme}://{'[' + host + ']' if ':' in host else host}:{port}"
    return f"{base}/ideas"
_INSTRUMENT_PATTERN = re.compile(
    r"^(NSE|BSE):([A-Z0-9][A-Z0-9&_-]*(?: [A-Z0-9&_-]+)*)$"
)


import logging as _logging

_log = _logging.getLogger(__name__)
WATCH_CHART_CALLER = "desk-watch-chart"   # T-3051: not a bulk caller, so the normal Kite lane (kite_limits.yaml lanes)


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


def _config_check(settings: Any) -> tuple[bool, str | None]:
    """T-261 /health/ready `config` check: the settings the service runs on are loaded and usable (a database path
    is set). In-memory only, no I/O, never raises."""
    if settings is None:
        return False, "settings not loaded"
    if not str(getattr(settings, "database_path", "") or "").strip():
        return False, "database_path is not set"
    return True, None


def create_app(
    settings: Settings | None = None,
    repository: Repository | None = None,
    market: MarketClient | None = None,
) -> FastAPI:
    config = settings or load_settings()
    repo = repository or Repository(config.database_path)
    market = market or MarketClient(config)   # T-2144: every market-data read goes through the one market client
    candle_manager = CandleManager()   # the NIFTY context's retained 5-minute bars (nifty_context_source)
    day_risk = DayRiskMeter()   # T-2144: the ADVISORY risk_today meter lives with the idea risk gate
    from ideas.events import DecisionEvents
    decision_events = DecisionEvents()
    from ideas.operations import Operations
    from shared.observability.client import configure, RequestTelemetry
    from ideas.operations import probe_targets
    operations = Operations(repo, probe_targets(config.insight_data_url, config.port, config.trade_tracker_url),
                            insight_base=config.insight_data_url)
    # T-1183: no notifier service; the Desk never forwards outside the app. T-1285: Docker-aware probe targets.
    telemetry = configure('ORCHESTRATOR', operations.accept)
    decision_events.telemetry = telemetry.emit   # T-586: SSE subscriber / resync counters (throttled, non-blocking)
    from ideas.operations import KiteTransitions
    kite_transitions = KiteTransitions()
    from ideas.config_snapshot import ConfigSnapshot
    config_snapshot = ConfigSnapshot(repo.connect, telemetry.emit)  # T-289 ADR-11: read-only
    # T-250 ADR-2: every background worker runs under one supervisor; incidents become Operations events.
    from shared.observability.supervisor import Supervisor
    from ideas import clock as engine_clock
    # T-1002: an event that names its own level (worker_recovered / supervisor_started are INFO) keeps it.
    # T-2165: the engine clock seam, so a sandbox run's simulated clock drives heartbeats and back-off.
    supervisor = Supervisor(record=lambda event, data: telemetry.emit(event, **{'level': 'ERROR', **data}),
                            clock=engine_clock)
    from ideas.ideas.store import IdeaStore
    idea_store = IdeaStore(config.database_path, "LIVE")
    from ideas.events import attach as attach_change_events
    attach_change_events(idea_store, decision_events)   # T-586: committed idea / inbox writes -> SSE change hints

    def _idea_regime():
        """T-279: idea evidence carries the live regime in the backtest gate's vocabulary, dated (rename only)."""
        from ideas import market_status, regime_vocab
        return regime_vocab.evidence_regime(repo.latest_regime_snapshot("NIFTY"),
                                            market_status.captured_at(repo, "regime", "NIFTY"))
    idea_store.regime_source = _idea_regime

    async def lapse_sweeper():
        """T-229: pending approval items and approved-waiting links lapse on time even when nobody has the page open
        (monitoring.sweep_seconds). Status changes with a reason only; nothing is deleted or forwarded."""
        import asyncio
        from ideas.ideas import monitor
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

    # T-2198: the Desk's reads are built once at start-up (off the request path); /health/ready waits for it, bounded
    from ideas import startup_warm
    from shared import startup_warm as shared_warm   # T-3020: the one warm runner (broker and trades use it too)
    warm = shared_warm.StartupWarm(getattr(config, "startup_warm_seconds", 20.0), startup_warm.WARM_READS,
                                   on=shared_warm.enabled(), service="ideas", optional=startup_warm.OPTIONAL_READS)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        import asyncio
        import os
        repo.initialize()
        idea_store.initialize()
        for create_tables in getattr(app.state, "startup_schema", ()):   # T-948: bookkeeping tables, never made by a GET
            create_tables()
        bind = getattr(app.state, "desk_ai_bind_loop", None)
        if bind is not None:   # T-1812: the AI note's pre-generation needs the loop before the first read
            bind(asyncio.get_running_loop())
        try:   # T-1358: say at startup when this code's backtest version has no results (entry checks without figures)
            from ideas import backtest_version_watch
            await asyncio.to_thread(backtest_version_watch.log_at_startup, idea_store.connect)
        except Exception:  # noqa: BLE001 - a status line never stops the start
            import logging
            logging.getLogger(__name__).warning("backtest_version_watch_failed", exc_info=True)
        # T-250 ADR-2: supervised workers; a crash is logged with traceback, recorded, restarted with back-off and
        # shown in /health. Worker coroutines are unchanged.
        sv = supervisor
        # T-261: every loop with a heartbeat declares max_silence = one slow pass + margin (passes are 2-5 s apart;
        # the lapse sweeper beats while it waits, so its configured interval does not matter). A silent loop turns
        # `stale` -> /health/ready 503. Loops run 24 h a day, so there is no warm-up or off-session exemption.
        sv.spawn("operations_probe", operations.batch, required=False)
        sv.spawn("lapse_sweeper", lapse_sweeper, max_silence=300)
        # T-948: the day's first Kite capital read is stored here, not by GET /risk-budget.
        if os.getenv("CAPITAL_SNAPSHOT_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            from ideas import risk_budget_router as _rbr
            sv.spawn("capital_snapshot", lambda: _rbr.snapshot_worker(sleep=lambda s: sv.nap("capital_snapshot", s)),
                     required=False, max_silence=900)
        # T-2144: the NIFTY context on market time (shared.session via MarketSessionEngine); nothing off-market
        sv.spawn("nifty_context", nifty_source.loop, max_silence=300)
        # T-530: stall watchdog. A loop lag > 2 s is logged as event_loop_lag (event_loop_lag_ms); the sentinel thread
        # logs event_loop_blocked with the loop thread's stack while a stall is still going on. Observers only.
        from ideas import loop_watchdog
        sentinel = loop_watchdog.StallSentinel()
        sentinel.start()
        loop_watchdog.install_gc_pauses()   # live 2 Nov: each garbage collection's pause, in /status event_loop.gc
        from ideas import gc_policy   # T-2677: a slow full collection freezes the long-lived heap it just walked
        gc_policy.install(loop_watchdog.GC)
        from ideas import memory_policy   # T-2943: the live process's own memory bounds (measured, in that module)
        memory_policy.bound_daily_contexts()
        memory_policy.pin_worker_threads()
        sv.spawn("loop_watchdog", lambda: loop_watchdog.lag_monitor(sentinel=sentinel), required=False)
        if shared_warm.enabled():   # the service's self-reads (off under tests: a view then builds on its first read)
            sv.spawn("system_views", lambda: app.state.system_views.worker(sleep=lambda s: sv.nap("system_views", s)),
                     required=False, max_silence=300)
        if os.getenv("IDEAS_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            # T-261: the fast loop beats per pass and every 30 s while it waits; 900 s covers a stale-day scan (~235
            # symbols at 2 requests/s) plus one fast pass, so only a hung loop turns stale.
            sv.spawn("ideas_worker", lambda: ideas_service.worker(beat=lambda: sv.beat("ideas_worker")),
                     max_silence=900)
            # P4: a worker that beats while every fast pass fails is alive but DEGRADED (/health/ready degraded)
            sv.add_degraded_check("ideas_fast_pass", ideas_service.fast_pass_degraded)
            sv.spawn("picks_board", lambda: app.state.picks_service.worker(sleep=lambda s: sv.nap("picks_board", s)),
                     required=False, max_silence=600)   # R-093 (same switch as the ideas worker)
            from ideas.ideas import early_exit as early_exit_module   # M-002: early-exit warnings are evaluated here, not by a browser GET
            sv.spawn("early_exit_worker", lambda: early_exit_module.worker(idea_store, getattr(config, "trade_tracker_url", None),
                     sleep=lambda s: sv.nap("early_exit_worker", s)), required=False, max_silence=600)
            # owner 10 Nov 2026: each new card's quote and gate verdict, recorded when the card arrives (journal.CardRecorder)
            from ideas.ideas.journal import CardRecorder

            async def card_verdicts():
                recorder = CardRecorder(idea_store, beat=lambda: sv.beat("card_verdicts"))
                recorder.attach(getattr(idea_store, "change_bus", None), asyncio.get_running_loop())
                await recorder.run()
            sv.spawn("card_verdicts", card_verdicts, required=False, max_silence=600)
            # owner 16 Nov 2026: experimental hedges for holdings and option sell ideas, on their own slow cadence, off
            # the alert path (a failure is this loop's state, never an alert's wait)
            from ideas.experimental_ideas import ExperimentalIdeas
            experimental = ExperimentalIdeas(ideas_service)
            sv.spawn("experimental_ideas", lambda: experimental.worker(sleep=lambda s: sv.nap("experimental_ideas", s)),
                     required=False, max_silence=900)
            # T-953: observed-signal bar outcomes are stored here after the time exit (for the strategy register).
            sv.spawn("observed_outcomes", lambda: app.state.observed_signals.worker(
                sleep=lambda s: sv.nap("observed_outcomes", s),
                bars_source=lambda: app.state.observed_bars(app.state.ideas_service)
                if getattr(app.state, "ideas_service", None) else None), required=False, max_silence=900)
        # T-968: the shared market-context cache (NIFTY, BANKNIFTY) is refreshed every ~60 s in session hours only, so
        # the first Desk open after a quiet spell does not wait ~6 s on a cold Insight. No Insight read when closed.
        from ideas import market_context as _mctx
        if _mctx.warm_enabled():
            sv.spawn("market_context_warm", lambda: _mctx.warm_worker(sleep=lambda s: sv.nap("market_context_warm", s)),
                     required=False, max_silence=300)
        from ideas.mood import recorder as _mood_rec   # T-3747: the mood's fixed-time reads and their outcomes
        if _mood_rec.enabled() and getattr(app.state, "mood_service", None):
            sv.spawn("mood_recorder", lambda: _mood_rec.worker(app.state.mood_service, sleep=lambda s: sv.nap("mood_recorder", s)),
                     required=False, max_silence=600)
        # T-189: Kite contract facts (lot, strike step, expiries) load now and refresh daily / after 08:35 IST.
        if os.getenv("CONTRACT_FACTS_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            sv.spawn("contract_facts", lambda: contract_facts_worker(insight_contract_fetch(market)), required=False)
        # T-223: SIGTERM must end the decision SSE streams at once; uvicorn waits for open responses before it
        # runs this shutdown, which held every systemd stop until the 20 s SIGKILL.
        from shared.observability.supervisor import stop_tasks
        from ideas.shutdown import on_exit_signal
        restore_signals = on_exit_signal(decision_events.close)
        # T-2803: FastAPI's per-endpoint source lookup (inspect.getsourcelines) once now, off the loop, not on each
        # route's first request
        from ideas.http_perf import warm_endpoint_sources
        await asyncio.to_thread(warm_endpoint_sources, app)
        # T-2198: last, so the warm reads find every loop and cache they read already in place
        from ideas import loopback_url
        warm.start(shared_warm.asgi_getter(app, loopback_url.service_client))   # T-2234: the one client factory
        try:
            yield
        finally:
            warm.stop()
            restore_signals()
            sentinel.stop()
            decision_events.close()
            from ideas import aiad_validation
            aiad_validation.shutdown()
            await supervisor.stop(timeout=2.0)
            try:
                await asyncio.wait_for(market.close(), timeout=1.0)
            except Exception:  # includes TimeoutError; a stuck client must not hold the stop
                _log.warning("Provider client did not close cleanly during shutdown")
            await asyncio.to_thread(telemetry.close)

    app = FastAPI(
        title="Market ideas service",
        version="0.1.0",
        description="Local-first, read-only market evidence orchestration.",
        lifespan=lifespan,
    )
    app.state.repository = repo

    @app.exception_handler(ProviderError)
    async def provider_failure(_, exc: ProviderError):
        return JSONResponse(status_code=503, content={"detail": str(exc), "status": exc.status.value})
    app.add_middleware(RequestTelemetry, client=telemetry)
    from shared.observability.web_guard import install_cross_site_guard
    install_cross_site_guard(app)  # T-089: foreign sites cannot POST to approve, toggle or refresh
    from shared.observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'ideas')  # T-1190: every write needs the machine's service token
    from ideas.security_guards import install_security_headers
    install_security_headers(app)  # T-290 FT-36: frame-ancestors / X-Frame-Options
    from shared.observability.version import build_info, install_version_route
    install_version_route(app, 'orchestrator')

    # T-250 V5: gzip JSON/JS/CSS/HTML (history 530 KB -> ~15 KB). Added last = outermost. The SSE stream and PNG
    # evidence images bypass it: compression would buffer the event stream.
    from ideas.http_perf import ChartCache, SelectiveGZip, sqlite_version
    app.add_middleware(SelectiveGZip, minimum_size=1024)
    # T-1564: the live store's write version for the list reads' 304 (every announced change + any commit to the file)
    app.state.read_version = lambda: (decision_events.seq, sqlite_version(config.database_path))
    app.state.startup_warm = warm

    # T-442: a GET / HEAD never writes. While one is answered the kept contract check (contract_validity memory) is
    # only read; the background lapse sweep and the write paths keep it current. Pure ASGI, so the flag reaches the
    # endpoint and the worker threads it starts (asyncio.to_thread / the threadpool copy the context).
    from ideas import contract_validity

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
    app.state.market = market
    app.state.candle_manager = candle_manager
    app.state.day_risk = day_risk

    app.state.decision_events = decision_events

    @app.get('/api/ideas/events')
    async def decision_stream(request: Request, last_event_id: str | None = Query(default=None, max_length=64)):
        """T-586: decisions + small change hints. Resume with the Last-Event-ID header (EventSource sends it on
        reconnect) or ?last_event_id= (first connect). Contract: docs/ARCHITECTURE.md section 11."""
        from fastapi.responses import StreamingResponse
        resume = (request.headers.get('last-event-id') or last_event_id or '')[:64] or None
        # T-1651: no-transform, or the web app's Next proxy (compress on) gzips the stream and holds every frame
        # until the stream ends (measured 24 Oct through /api/ideas and the old /api/ideas rewrite)
        return StreamingResponse(decision_events.stream(resume), media_type='text/event-stream',
            headers={'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})

    @app.get('/api/ideas/events/stats')
    async def decision_stream_stats():
        """T-586: subscriber, drop and resync counters of the event stream (in memory; no SQLite)."""
        return decision_events.stats()

    # Small ephemeral candle cache; never a historical warehouse.
    import asyncio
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
    from ideas.watch_market import WatchMarket, UnknownInstrument
    watch_market = WatchMarket(market)
    from ideas.tracker_quotes import router as tracker_quote_router
    app.include_router(tracker_quote_router(market, watch_market))
    from ideas.universe import IndexUniverse
    index_universe = IndexUniverse(market.client, repo)
    from ideas.ban_list import BanListStore
    ban_list_store = BanListStore(config.database_path)
    ban_list_store.initialize()
    from ideas.ideas.service import IdeasService
    from ideas.ideas.router import build_router as build_ideas_router
    # T-1429: the day's closed bars persist next to the decisions database, so a restart starts warm
    from ideas.ideas.service import BAR_CACHE_FILE
    ideas_service = IdeasService(config, market, watch_market, idea_store, ban_list=ban_list_store,
                                 bar_cache_path=Path(config.database_path).with_name(BAR_CACHE_FILE))
    app.state.ideas_service = ideas_service
    app.state.supervisor = supervisor
    # T-2144: the one producer of the NIFTY market context (card, desk watch bias, paper replay, live regime snapshot)
    from ideas.nifty_context_source import NiftyContextSource
    nifty_source = NiftyContextSource(config, repo, market, candles=candle_manager,
                                      beat=lambda: supervisor.beat("nifty_context"),
                                      report=supervisor.reporter("nifty_context"),
                                      # T-289 ADR-11: config hash + SQLite write in a thread, never on the event loop
                                      after_refresh=lambda: asyncio.to_thread(config_snapshot.check))
    app.state.nifty_context_source = nifty_source
    app.include_router(ideas_router := build_ideas_router(config, ideas_service, idea_store))
    from ideas.desk_view_router import build_router as build_desk_view_router, detail_reader as desk_detail_reader, watch_inputs   # T-3266: the Desk's one prepared read
    watch_live: dict = {}   # T-3287: the premarket router's watchlist-live read, set once that router is built below
    app.include_router(build_desk_view_router(ideas_router.monitor_snapshot, getattr(idea_store, "change_bus", None),
                                              indices=lambda: getattr(market, "last_indices", None),
                                              watch=lambda: watch_inputs(watch_live.get("read"), idea_store,
                                                                         datetime.now(timezone.utc),
                                                                         ideas_service.next_up.view),
                                              detail=lambda event_id: desk_detail_reader(ideas_router, event_id)))
    from ideas.ideas.next_up import build_router as build_next_up_router; app.include_router(build_next_up_router(ideas_service.next_up.view))   # owner 12 Nov 2026: the Charts Next up rows
    from ideas.signal_router import build_router as build_signal_router  # R-084 signal engine gateway
    app.include_router(signal_gateway := build_signal_router(config, ideas_service, idea_store))
    from ideas.desk_day import build_router as build_desk_day_router; app.include_router(build_desk_day_router(idea_store))   # 8 Oct user decisions: new-idea sound policy, ranked shortlist, NSE calendar
    from ideas.desk_ai_explain import build_router as build_desk_ai_router; desk_ai = build_desk_ai_router(idea_store); app.state.desk_ai_bind_loop = desk_ai.bind_loop; app.include_router(desk_ai)   # owner 9 Nov (restored): the Desk's AI note on the selected idea, labelled AI, advisory, read-only
    from ideas.personal_closed_router import build_router as build_personal_closed_router; app.include_router(build_personal_closed_router(getattr(config, "trade_tracker_url", None)))   # 8 Oct: full closed-leg records for the desk Review card, read-only
    from ideas.personal_summary_router import build_router as build_personal_summary_router; app.include_router(build_personal_summary_router(getattr(config, "trade_tracker_url", None)))   # review S6 (8 Oct): compact read-only personal-trades summary for AIAD's trade desk
    from ideas.service_restart import build_router as build_service_restart_router; app.include_router(build_service_restart_router())   # T-1519: System › Health Restart button: records ONE request for the host watchdog (no Docker here)
    from ideas.personal_day_review import build_router as build_day_review_router; app.include_router(build_day_review_router(getattr(config, "trade_tracker_url", None), idea_store, config.database_path))   # T-1323 evening review: your trades vs MIA's paper ideas, facts only, read-only
    from ideas.holding_review import build_router as build_holding_review_router; app.include_router(build_holding_review_router(config.database_path))   # T-3427 holding review per account (RESEARCH, not advice), the after-close job's kept answer, read-only
    from ideas.personal_prices_router import build_router as build_personal_prices_router; app.include_router(build_personal_prices_router(getattr(config, "trade_tracker_url", None)))   # 8 Oct: live position prices (Kite stream) for the desk, read-only
    from ideas.ask_evidence_router import build_router as build_ask_router; app.include_router(build_ask_router(idea_store, ban_list_store, repo=repo, tracker_url=getattr(config, "trade_tracker_url", None)))   # T-2450 Ask MarketMind: the facts card (no AI, read-only) + the checked AIAD answer
    from ideas.observed_signals_source import build_service as build_observed, kite_bars_fetch; app.state.observed_signals, app.state.observed_bars = build_observed(idea_store), kite_bars_fetch   # T-953: observed signals' outcomes, stored by a worker for the strategy register (T-3266: the board read went with the old Desk)
    from ideas.ideas.picks import PicksService; app.state.picks_service = PicksService(idea_store, ideas_service)   # R-093 picks: the game plan reads them (T-3266: GET /picks went with the old Desk)
    from ideas.premarket_plan_router import build_router as build_premarket_plan_router; app.include_router(premarket_router := build_premarket_plan_router(repo, idea_store, app.state.picks_service, ban_list_store, market, config))   # T-337 game plan, read-only
    from ideas.mood.service import build_router as build_mood_router, shared_service as mood_service; app.include_router(build_mood_router(idea_store, market)); app.state.mood_service = lambda: mood_service(market, idea_store)   # T-3747 market mood per index and stock, information only (never a gate)
    watch_live["read"] = premarket_router.watchlist_live   # T-3287: the Desk's Watch band
    from ideas.quote_tape_router import build_router as build_quote_tape_router; app.include_router(build_quote_tape_router())   # T-977 recorded book at a moment (Tracker execution facts), read-only
    from ideas.paper_ledger_router import build_router as build_paper_ledger_router; app.include_router(build_paper_ledger_router(config.database_path))   # T-829/T-830 paper ledger (PAPER / SIMULATED), read-only
    from ideas.alert_review_router import build_router as build_alert_review_router; app.include_router(build_alert_review_router(config.database_path))   # T-1343 nightly alert review flaw board (PAPER / SIMULATED), read-only
    from ideas.day_review_router import build_router as build_day_review_feedback_router; app.include_router(build_day_review_feedback_router(idea_store, config.database_path, getattr(config, "trade_tracker_url", None)))   # T-1594 Day review: the session's cards after the close + the owner's marks (PAPER / SIMULATED)
    from ideas.backtest_view import build_router as build_backtest_view_router; app.include_router(build_backtest_view_router(config.database_path, idea_store))   # T-3273 Backtest page: one prepared read per tab (families, my-strategies owner only, research-rules), read-only
    from ideas.backtest_summary import build_router as build_backtest_summary_router; app.include_router(build_backtest_summary_router())   # T-2873 the owner go-live button and its press record
    from ideas.day_runs_router import build_router as build_day_runs_router; app.include_router(build_day_runs_router())   # T-1392 Test a day: the runner via the jobs spool + the read-only TEST API (SIMULATED)
    from ideas.setup_test_router import build_router as build_setup_test_router; app.include_router(build_setup_test_router())   # T-3103 Backtest > Test a setup: owner only, through the jobs spool; never changes an alert
    from ideas.user_strategies_router import build_router as build_user_strategies_router; app.include_router(build_user_strategies_router())   # T-1242/T-1245 the user's own strategies: RESEARCH / USER, strategy_lab store only
    from ideas.why_quiet import build_router as build_why_quiet_router; app.include_router(build_why_quiet_router(idea_store))   # T-1060 why no alert: per family, ideas vs alerts vs held back, read-only
    from ideas.alert_acks import AlertAcks; from ideas.alert_acks_router import build_router as build_alert_acks_router; app.include_router(build_alert_acks_router(alert_acks := AlertAcks(repo))); alert_acks.change_bus = decision_events   # T-283 ack/snooze + session mode
    from ideas.alerts.router import build_router as build_alerts_router; app.include_router(build_alerts_router(idea_store, alert_acks))   # T-911 the one alert read API (Desk, app shell, AIAD) + ack by alert id
    from ideas.alert_history import AlertHistory, default_source, default_states, idea_contracts; from ideas.alert_history_router import build_router as build_alert_history_router; app.include_router(build_alert_history_router(alert_history := AlertHistory(repo, default_source(idea_store), states=default_states(idea_store), contracts=idea_contracts(idea_store)))); alert_history.change_bus = decision_events   # R-101 alert history + daily alert cap
    # T-948: the tables these routes keep are created once at startup (lifespan), so a first GET never writes.
    from ideas import aiad_validation as _aiad_validation, capital_snapshot as _capital_snapshot, observed_signals as _observed
    app.state.startup_schema = (lambda: _aiad_validation.ensure_schema(repo), alert_acks.ensure, alert_history.ensure,
                                signal_gateway.ensure_schema, lambda: _observed.initialize(idea_store),
                                app.state.picks_service.initialize, lambda: _capital_snapshot.initialize(repo))

    @app.get('/api/ideas/ban-list')
    async def get_ban_list():
        """Return the stored F&O derivatives ban list (most recent 90 day-entries)."""
        return {"entries": await asyncio.to_thread(ban_list_store.list_all),
                "loads": await asyncio.to_thread(ban_list_store.list_loads)}  # T-216: incl. "no bans" lists

    @app.post('/api/ideas/ban-list')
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
            from ideas.ban_list import SOURCES as _BAN_SOURCES, ist_today as _ban_today, normalise_symbols
            symbols = normalise_symbols(body.get('symbols', []))
            raw_date = body.get('as_of') or datetime.now(IST).date().isoformat()  # IST trading day (F-7)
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

    from ideas.ban_list_router import build_router as build_ban_list_router   # T-396 state + Retry NSE fetch
    app.include_router(ban_list_router := build_ban_list_router(ban_list_store))
    app.state.ban_state = ban_list_router.ban_state   # T-2509: the board header's ban-list item (the same state read)
    from ideas.forward_events_router import build_router as build_forward_events_router
    app.include_router(build_forward_events_router(ban_list_store, idea_store=idea_store))   # T-3552 / T-3611 step 6

    # T-216: after-close batch failures, UNAVAILABLE event sources and a missing F&O ban list, read-only.
    from ideas.batch_health import build_router as build_batch_health_router
    app.include_router(build_batch_health_router(ban_list_store, operations, idea_store))
    # the System page's prepared views: each part built when its data changes (worker in lifespan), served from memory
    from ideas.system_view.parts import system_parts
    from ideas.system_view.router import build_router as build_system_view_router
    app.state.system_views = system_parts(app, operations=operations, ban_store=ban_list_store, idea_store=idea_store,
                                          tracker_url=config.trade_tracker_url)
    app.include_router(build_system_view_router(app.state.system_views))
    from ideas.storage_view import build_router as build_storage_router   # T-1516 System > Storage, read-only
    app.include_router(build_storage_router())
    from ideas.data_collection import build_router as build_data_collection_router   # T-2124 System data collection, read-only
    app.include_router(data_collection_router := build_data_collection_router())
    app.state.data_collection_view = data_collection_router.data_collection_view   # T-2509: the board header's capture
    from ideas.reliability_day import ReliabilityView, read_engine_minutes, build_router as build_reliability_router   # T-2443 System › Health daily reliability numbers, read-only
    app.include_router(build_reliability_router(ReliabilityView(idea_connect=idea_store.connect, ops_connect=operations.store.connect, insight_url=config.insight_data_url,
                                                                engine=read_engine_minutes)))   # T-2457: the collector's per-minute counts
    from ideas.ideas.trade_evidence_log import build_router as build_trade_evidence_router   # T-2591: a trade's assessment record, read-only
    app.include_router(build_trade_evidence_router(idea_store))
    from ideas.market_context import router as market_context_router   # R-089 / T-314: Insight analytics, information only
    app.include_router(market_context_router())
    from ideas.option_guide_router import build_router as option_guide_router; app.include_router(option_guide_router(config.insight_data_url))   # R-092 / T-316: information-only option guide
    from ideas.settings_overview import router as settings_overview_router; app.include_router(settings_overview_router(config))   # R-091: read-only settings catalogue
    from ideas.config_context import router as config_context_router; app.include_router(config_context_router())   # T-1208: the web's one config/context read (schedule, calendar, rules, facts, Insight context), read-only
    from ideas.risk_budget_router import build_router as build_risk_budget_router; app.include_router(build_risk_budget_router(repo, getattr(config, "trade_tracker_url", None), config.insight_data_url))   # T-323 / T-400: computed sizing display, no enforcement
    from ideas.research_loop_router import build_router as build_research_loop_router; app.include_router(build_research_loop_router(repo, config.database_path))   # T-2733 research loop: read + owner-only approve / reject / roll back (ui_prefs)
    from ideas.runtime_switches import build_router as build_switches_router; app.include_router(build_switches_router(repo))   # T-2430: the owner's live option-bar switches (ui_prefs; owner-only POST), read every pass
    from ideas.system_view.kite_api import build_router as build_kite_api_router; app.include_router(build_kite_api_router())   # T-3418: the owner's Kite API list (switches, one-call test), owner only

    @app.get('/api/ideas/watch/catalogue')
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

    @app.get('/api/ideas/watch/contracts')
    async def watch_contracts(underlying: str = Query(min_length=1, max_length=80)):
        try:
            rows = await watch_market.catalogue()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {'items': [r for r in rows if r['exchange'] == 'NFO' and r['underlying'] == underlying],
            'mode': 'WATCH_ONLY'}

    @app.get('/api/ideas/watch/search')
    async def watch_search(q: str = Query('', max_length=80)):
        """The Research page's option contract search over the catalogue in memory (no Kite call per search)."""
        from ideas import clock as clk
        from ideas.contract_search import search
        try:
            rows = await watch_market.catalogue()
        except ValueError as exc:
            raise HTTPException(503, 'the Kite instrument list is not loaded yet; try again shortly') from exc
        return {'items': search(rows, q, clk.today()), 'query': q, 'mode': 'WATCH_ONLY',
            'source': 'Kite instrument list (in memory; no Kite call per search)'}

    @app.get('/api/ideas/watch/related')
    async def related_market(instrument_token: int = Query(gt=0)):
        try:
            selected = await watch_market.resolve(instrument_token)
            rows = await watch_market.catalogue()
        except UnknownInstrument as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        from ideas.watch_market import related_instruments
        return {'items': related_instruments(selected, rows), 'mode': 'WATCH_ONLY',
                'quote_poll_seconds': 5, 'candle_poll_seconds': 60}

    @app.get('/api/ideas/watch/chart')
    async def watch_chart(instrument_token: int = Query(gt=0), timeframe: str = '5m'):
        from datetime import timedelta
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
                # T-1976: on the bar grid, closed bars only (barcache.read_closed): market-data serves held bars.
                # T-3051: the one bar path (today from the stream when it holds the contract) and the owner's chart in
                # the normal Kite lane (its tag), no longer behind the bulk candle refresh.
                history = bar_source.insight_history(market.client, strict=False, caller=WATCH_CHART_CALLER)
                option = ({"option_contract": True, "option_source": bar_source.option_bars_source(ideas_service.params()),
                           "lease": getattr(ideas_service, "_lease_read", None)}   # T-2892: on the stream, not history
                          if instrument['exchange'] in OPTION_EXCHANGES else {})

                async def read(token, interval, start, end):
                    return await bar_source.read_candles(token, interval, start, end, history=history,
                                                         engine=ideas_service.engine_bars, client=market.client,
                                                         caller=WATCH_CHART_CALLER, **option)
                candles = await read_closed(read, instrument_token, timeframe, now-timedelta(days=days), now)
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

    def require_sample_session():
        from ideas.release import sample_availability
        availability = sample_availability()
        if not availability['enabled']:
            raise HTTPException(403, availability['reason'])
        return availability

    @app.get("/api/ideas/demo/option-chart")
    async def demo_option_chart(option_type: str = "PE", timeframe: str = "5m"):
        require_sample_session()
        try:
            return sample_option_chart(option_type,timeframe)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from exc

    @app.get("/", include_in_schema=False)
    async def root_page(request: Request):
        # T-1401 / T-1645 (owner 24 Oct: the old framed Desk is deleted): the Desk is the web app's Ideas page; a visit
        # to this service's root is sent there. T-2838: the retired Dashboard name's /dashboard route is deleted.
        return RedirectResponse(web_desk_url(request), status_code=302)

    health_probe_cache: dict[str, Any] = {}   # T-374 (M-008): outbound probe results shared for a few seconds
    ready_db_read: dict[str, Any] = {}        # T-3510: the one /health/ready database read in flight

    # T-2681: the front door forwards /api/ideas/<route> unchanged to this service, so the browser and the post-deploy
    # check (deploy/docker/services.json health_reads) read the probe at /api/ideas/health/*; Docker and the watchdog
    # read the root /health/* inside the stack.
    @app.get("/api/ideas/health/live")
    @app.get("/health/live")
    async def health_live():
        """T-261 liveness: the process is up and serving; no I/O. T-3020: 503 "warming" while the start-up warm runs
        inside its bound (shared/startup_warm.py), so the compose healthcheck says healthy only after it."""
        now = datetime.now(timezone.utc).isoformat()
        if warm.warming():
            return JSONResponse(status_code=503, content={"status": "warming", "service": "orchestrator", "as_of": now})
        return {"status": "live", "service": "orchestrator", "as_of": now}

    @app.get("/api/ideas/health/ready")
    @app.get("/health/ready")
    async def health_ready():
        """T-261 readiness: 200 only when every REQUIRED supervised worker is alive with a fresh heartbeat and the
        database answers a read; otherwise 503 naming the failing loops. Loops run around the clock (they idle
        outside the session but keep beating), so there is no warm-up or off-session exemption to apply here."""
        import asyncio as _asyncio
        detail = supervisor.readiness()
        # T-3510: ONE database read in flight at a time: a probe that times out leaves its thread running (a thread
        # cannot be cancelled), so the next probe joins that read instead of starting another thread behind it.
        # repo.readable itself is bounded by its SQLite timeout / busy_timeout (0.5 s).
        task = ready_db_read.get("task")
        if task is None or task.done():
            task = ready_db_read["task"] = _asyncio.ensure_future(_asyncio.to_thread(repo.readable))
        try:
            db_ok, db_error = await _asyncio.wait_for(_asyncio.shield(task), 2.0)
        except (TimeoutError, _asyncio.TimeoutError):
            db_ok, db_error = False, "database read did not answer within 2 s"
        config_ok, config_error = _config_check(config)
        # T-2198 / T-3508: not ready until the start-up warm settled AND the Desk's reads (required) succeeded
        checks = {"workers": bool(detail["ready"]), "database": db_ok, "config": config_ok, "warm": warm.ready()}
        ready = all(checks.values())
        body = {"ready": ready, "service": "orchestrator", "checks": checks,
                "failed_checks": [name for name, ok in checks.items() if not ok], "config_error": config_error,
                "failing_workers": [w["name"] for w in detail["failing"]],
                "failing": detail["failing"], "required_workers": detail["required"],
                "degraded": detail["degraded"], "degraded_detail": detail["degraded_detail"],   # P4: not a gate
                "workers_without_heartbeat": detail["without_heartbeat"],
                "database_readable": db_ok, "database_error": db_error, "startup_warm": warm.snapshot(),
                "as_of": datetime.now(timezone.utc).isoformat()}
        return JSONResponse(status_code=200 if ready else 503, content=body)

    # T-585: the same aggregate under the proxied prefix. The desk page is served behind the client (the published web port), which
    # proxies /api/ideas/* but not /health, so the old health bar's /health read was a 404 there (every service red).
    @app.get("/api/ideas/health")
    @app.get("/health")
    async def health() -> dict[str, Any]:
        """Aggregated platform health — checks all configured services.

        T-212: `zerodha` is the Kite session state (connected / expired / unverified / unconfigured), not merely "a
        token is stored"; T-2144: the market-data service (the only Kite market-data client) judges the token, this
        service makes no Kite call of its own. An expired session makes the platform degraded, before the open too.
        `insight` is MIA's Kite-built Insight data service (INSIGHT_DATA_BASE_URL, :8004) and is healthy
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
                r = await market.client.get(url, timeout=1.5)
                results[key] = "healthy" if r.status_code < 400 else "degraded"
            except Exception:
                results[key] = "unreachable"

        insight_witness: dict[str, Any] = {}

        async def _probe_insight_data(base: str) -> None:
            try:
                r = await market.client.get(f"{base}/health", timeout=1.5)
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

        from ideas.loopback_url import require_loopback
        server_base = require_loopback(
            getattr(config, "server_api_url", None) or os.getenv("SERVER_INTERNAL_URL"),
            "http://127.0.0.1:8000", "SERVER_INTERNAL_URL")
        from ideas.market_client import INSIGHT_DATA_DEFAULT
        # T-409: the configured data service, else the local one (:8004) - the probe now runs even when the URL is unset
        insight_data_base = config.insight_data_url or INSIGHT_DATA_DEFAULT
        tracker_base = require_loopback(
            getattr(config, "tracker_url", None) or getattr(config, "trade_tracker_url", None),
            trades_client.DEFAULT_URL, trades_client.URL_ENV)

        def _probes():
            # built only when they will run: creating them on a cache hit left un-awaited coroutines (a RuntimeWarning
            # on every cached /health call, 8 Oct)
            out = [_probe(f"{server_base}/health", "server"), _probe(f"{tracker_base}/api/trades/status", "tracker")]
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
            key, token = market.zerodha_credentials()
            has_credentials: bool | None = bool(key and token)
        except (ProviderError, OSError):
            has_credentials = None
        if has_credentials is None:
            kite = {"state": "unavailable", "checked_at": None, "detail": "Kite credential file could not be read"}
        else:
            kite = kite_token_state(insight_witness, has_credentials=has_credentials, now=now)
        zerodha = kite["state"]
        transition = kite_transitions.observe(zerodha)   # T-446: one event per Kite transition
        if transition:
            telemetry.emit("kite_state_changed", level="WARNING", **transition)
        last_context = await _bounded(repo.latest_nifty_context, None)   # T-2144: the NIFTY context's last record
        last_update = last_context.get("as_of") if last_context else None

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
            from ideas.session import MarketSessionEngine
            return MarketSessionEngine().schedule_status()

        return {
            "ready": ready,
            "ready_detail": {"failed_workers": bad_workers, "database_writable": db_ok, "database_error": db_error,
                             "degraded": [d["name"] for d in supervisor.degraded()]},   # P4: not a gate
            "workers": supervisor.states(),
            "nifty_context": nifty_source.status(),   # T-2144: last run / next run / last error of the NIFTY context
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

    async def tracker_day_state() -> dict[str, Any] | None:
        """The Trade Tracker's account-wide day state for the ADVISORY risk_today meter (T-362 / D-006: never a gate);
        None when it cannot be read (the meter then reads unavailable). T-2144: read here, not by the retired cycle."""
        base = config.trade_tracker_url
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(3.0) as client:
                response = await client.get(f"{base.rstrip('/')}/api/trades/risk-day")
                response.raise_for_status()
                return response.json()
        try:
            return await within(call(), 3.0)
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            _log.warning("Trade Tracker day state unavailable; the advisory day meter reads unavailable")
            return None

    @app.get("/api/ideas/status")
    async def status() -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        latest = await asyncio.to_thread(repo.latest_nifty_context)
        if getattr(config, "trade_tracker_url", None):   # no Tracker configured: the meter stays unavailable
            day_risk.sync_daily_state(await tracker_day_state())
        from ideas import loop_watchdog
        return {
            "service": "market-orchestrator",
            "status": "ready",
            "as_of": utc_iso(now),
            # T-2144: the NIFTY context's refresh state and its latest record time (the retired cycle's scheduler)
            "nifty_context": {**nifty_source.status(), "latest_as_of": (latest or {}).get("as_of")},
            "risk_today": day_risk.risk_today(),     # T-340 polish: top-bar daily loss / trades meter (read-only)
            "event_loop": loop_watchdog.stats(),        # T-1568: how often the loop woke late since the start
        }

    @app.get("/api/ideas/contract-facts")
    async def contract_facts() -> dict[str, Any]:
        """T-189: Kite contract facts per option underlying — source, lot, strike step, expiries, fetch times,
        state (FRESH / CONTRACT_FACTS_MISSING / _STALE / _EARLY), last error and config drift."""
        return get_contract_facts().status(get_registry().option_roots())

    @app.get("/api/ideas/providers/insight/status")
    async def insight_status() -> dict[str, Any]:
        try:
            return await market.fetch_insight_status()
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @app.get("/api/ideas/market/indices")
    async def market_indices() -> dict[str, Any]:
        """T-213: index levels, India VIX and breadth from MIA's Kite-built Insight data service (:8004), with the
        Orchestrator's verdict (status, source timestamp, age). The dashboard index strip reads this.
        An unavailable provider is a state, not a failed request: HTTP 200 with status UNAVAILABLE, no index rows
        and the reason (e.g. "Kite session expired"); dashboards show '--' (same pattern as the scanner proxy's
        engine: UNREACHABLE)."""
        try:
            return await market.served_kite_indices()   # T-3262: a kept answer, re-labelled on every read
        except ProviderError as exc:
            return {
                "status": "UNAVAILABLE",
                "provider_status": exc.status.value,
                "detail": str(exc),
                "source": None,
                "indices": [],
                "orchestrator": {"status": "UNAVAILABLE", "observed_at": None, "feed": "INSIGHT_DATA",
                                 "label": "Kite via Insight data (unavailable)", "note": str(exc)},
            }

    @app.get("/api/ideas/market/quotes")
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
            quotes = await market.fetch_zerodha_quotes(instruments)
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

    @app.get("/api/ideas/demo")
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

    @app.get("/api/ideas/market/regime")
    async def market_regime() -> dict[str, Any]:
        stored = await asyncio.to_thread(repo.latest_regime_snapshot, "NIFTY")
        if stored is None:
            return {
                "instrument": "NIFTY",
                "status": "UNAVAILABLE",
                "reason": "No regime data yet — trigger a refresh to compute it.",
            }
        from ideas import market_status, regime_vocab   # T-282 / T-279
        captured = await asyncio.to_thread(market_status.captured_at, repo, "regime", "NIFTY")
        return {
            "instrument": "NIFTY",
            **stored,
            **market_status.data_status(captured),
            "canonical_regime": regime_vocab.evidence_regime(stored, captured),
        }

    @app.get("/api/ideas/ai-validations")
    async def ai_validations(limit: int = 50, decision_id: str | None = None) -> dict[str, Any]:
        """AIAD's advisory analysis of signals (read-only; never affects decisions)."""
        from ideas import aiad_validation
        limit = max(1, min(limit, 500))
        return {**aiad_validation.summary(repo),
                "validations": aiad_validation.list_validations(repo, limit, decision_id)}

    @app.get("/api/ideas/options")
    async def options(
        symbol: str = Query(default="NIFTY", min_length=1, max_length=30,
                            pattern=r"^[A-Z0-9][A-Z0-9&_-]{0,29}$"),
    ) -> dict[str, Any]:
        """T-292 FT-39: pass through Kite's option chain from the loopback Insight data service."""
        try:
            payload = await market.fetch_insight_options(symbol=symbol)
        except ProviderError as exc:
            return {
                "instrument": symbol,
                "status": "UNAVAILABLE",
                "provider": "KITE",
                "provider_label": "Kite via Insight data (unavailable)",
                "strikes": [],
                "reason": str(exc),
            }
        provider = str(payload.get("provider") or "KITE")
        return {
            **payload,
            "instrument": payload.get("symbol") or symbol,
            "provider": provider,
            "provider_label": f"{provider} via Insight data",
        }

    @app.get("/api/ideas/history")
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

    @app.get('/api/ideas/evidence/{decision_id}/image')
    async def frozen_evidence_image(decision_id:str):
        from fastapi.responses import Response
        from ideas.evidence_image import render
        import asyncio
        evidence=await asyncio.to_thread(repo.decision_evidence,decision_id)
        if not evidence:
            raise HTTPException(404,'Frozen evidence unavailable')
        try:
            png=await asyncio.to_thread(render,evidence)
        except (ValueError,KeyError,TypeError) as error:
            raise HTTPException(409,f'Cannot render frozen evidence ({type(error).__name__})') from error
        return Response(png,media_type='image/png',headers={'Cache-Control':'private, max-age=86400'})

    @app.get("/api/ideas/paper-trades")
    async def paper_trades(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        tracker_url = config.trade_tracker_url
        if tracker_url:
            from ideas.loopback_url import service_client, within

            async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
                async with service_client(5.0) as _c:
                    resp = await _c.get(
                        f"{tracker_url}/api/trades/paper-log",
                        params={"limit": limit, "offset": offset},
                    )
                    resp.raise_for_status()
                    return resp.json()

            try:
                return await within(call(), 5.0)
            except Exception as exc:
                _log.warning("Trade Tracker proxy failed: %s", exc)
        return {"items": [], "limit": limit, "offset": offset, "status": "TRADE_TRACKER_UNAVAILABLE"}

    @app.get("/api/ideas/evidence/{decision_id}")
    async def evidence(decision_id: str) -> dict[str, Any]:
        found = await asyncio.to_thread(repo.decision_evidence, decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision evidence not found")
        return found

    @app.post("/api/ideas/batch/daily")
    async def daily_batch(
        date: str | None = Query(default=None, description="ISO date YYYY-MM-DD, defaults to today"),
    ) -> dict[str, Any]:
        """Run post-market daily summary batch for the given date."""
        from datetime import date as _date
        from shared.contracts.session_date import ist_today
        iso_date = date or ist_today().isoformat()   # T-443: the IST session date, not the host's
        try:                       # FT-34: a malformed date used to return an empty "ok" summary
            _date.fromisoformat(iso_date)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="date must be a valid YYYY-MM-DD") from exc
        decisions = repo.decisions_for_date(iso_date)
        summary = _build_daily_summary(decisions, iso_date)
        repo.save_daily_summary(summary)
        return {"status": "ok", "summary": summary}

    @app.get("/api/ideas/batch/daily")
    async def daily_batch_history(
        limit: int = Query(default=30, ge=1, le=90),
    ) -> dict[str, Any]:
        summaries = repo.list_daily_summaries(limit)
        return {"items": summaries, "count": len(summaries)}

    return app
