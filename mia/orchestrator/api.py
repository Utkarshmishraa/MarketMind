from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from orchestrator.candles import CandleManager, fetch_zerodha_candles
from orchestrator.instruments import get_registry
from orchestrator.config import Settings, load_settings
from orchestrator.engine import DecisionEngine, providers_agree
from orchestrator.forecast import ForecastEngine
from orchestrator.levels import LevelTracker
from orchestrator.pipeline import run_analysis
from orchestrator.providers import ProviderError, ProviderManager
from orchestrator.risk import RiskEngine
from orchestrator.storage import Repository, utc_iso
from orchestrator.replay import ReplayRequest, KiteReplayRequest, replay_day, fetch_replay_session
from orchestrator.option_charts import TIMEFRAMES, alert_contract, chart_projection, sample_option_chart

_DASHBOARD_DIR = Path(__file__).resolve().parent / "dashboard"
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_CANONICAL_PROVIDERS = {"ZERODHA", "FYERS"}
_INSTRUMENT_PATTERN = re.compile(
    r"^(NSE|BSE):([A-Z0-9][A-Z0-9&_-]*(?: [A-Z0-9&_-]+)*)$"
)
_DOCUMENTATION = {
    "readme": _PROJECT_ROOT / "readme.md",
    "athena-readme": _PROJECT_ROOT / "athena" / "README.md",
    "athena-deployment": _PROJECT_ROOT / "athena" / "docs" / "DEPLOYMENT.md",
    "athena-implementation-plan": (
        _PROJECT_ROOT / "athena" / "docs" / "MASTER_IMPLEMENTATION_PLAN.md"
    ),
    "athena-master-specification": (
        _PROJECT_ROOT / "athena" / "docs" / "architecture" / "Master_Specification.md"
    ),
}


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
    operations = Operations(repo, {
        'ATHENA': 'http://127.0.0.1:8000/api/runtime',
        'CLIENT': 'http://127.0.0.1:3000/orchestrator',
        'INSIGHT': f"{config.insight_base_url or 'http://127.0.0.1:4173'}/api/runtime",
        'ORCHESTRATOR': f'http://127.0.0.1:{config.port}/api/runtime',
        'TRACKER': f"{config.trade_tracker_url or 'http://127.0.0.1:8002'}/api/runtime",
        'NOTIFIER': f"{config.notification_service_url or 'http://127.0.0.1:8003'}/api/runtime",
    })
    telemetry = configure('ORCHESTRATOR', operations.accept)
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.inbox import forwarding_enabled, trade_event_text
    idea_store = IdeaStore(config.database_path, "LIVE")

    async def deliver_outbox():
        """Durable decision events wait in the approval inbox; nothing goes to the notifier unapproved."""
        import asyncio
        while True:
            notification_ready.clear()
            for event in await asyncio.to_thread(repo.pending_deliveries):
                if event.get("mode") == "SHADOW":
                    repo.accept_delivery(event["event_id"])
                    continue
                title, message = trade_event_text(event)
                try:
                    idea_store.inbox.accept(event_id=event["event_id"], source="ORCHESTRATOR",
                        category="TRADE", title=title, message=message, payload=event,
                        symbol=event.get("underlying") or event.get("instrument"),
                        event_at=event.get("event_timestamp"))
                except ValueError:
                    _log.warning("Outbox event %s conflicts with an existing inbox item", event["event_id"])
                repo.accept_delivery(event["event_id"])
            try:
                await asyncio.wait_for(notification_ready.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass

    async def forward_approved():
        """Approved live inbox items go to the notifier only while forwarding is switched on."""
        import asyncio
        import httpx
        async with httpx.AsyncClient(timeout=5) as client:
            while True:
                for item in await asyncio.to_thread(idea_store.inbox.pending_forward):
                    if not forwarding_enabled() or not config.notification_service_url:
                        if item["forward_status"] != "FORWARDING_DISABLED":
                            idea_store.inbox.mark_forward(item["event_id"], "FORWARDING_DISABLED")
                        continue
                    payload = {**item["payload"], "event_id": item["event_id"], "message": item["message"]}
                    payload.setdefault("mode", "ALERT")
                    try:
                        response = await client.post(
                            f"{config.notification_service_url.rstrip('/')}/api/telegram/alert", json=payload)
                        response.raise_for_status()
                        if response.json().get("status") == "accepted":
                            idea_store.inbox.mark_forward(item["event_id"], "FORWARDED")
                    except (httpx.HTTPError, ValueError):
                        break
                await asyncio.sleep(3)

    async def deliver_equity_handoffs():
        """Approved equity idea handoffs go to Trade Tracker for position monitoring."""
        import asyncio
        import httpx
        async with httpx.AsyncClient(timeout=3) as client:
            while True:
                if config.trade_tracker_url:
                    for handoff in await asyncio.to_thread(idea_store.pending_equity_handoffs):
                        try:
                            response = await client.post(
                                f"{config.trade_tracker_url.rstrip('/')}/api/equity-ideas", json=handoff)
                            response.raise_for_status()
                            if response.json().get("status") == "accepted":
                                await asyncio.to_thread(idea_store.accept_equity_handoff, handoff["idea_id"])
                        except (httpx.HTTPError, ValueError):
                            break
                await asyncio.sleep(5)

    async def deliver_handoffs():
        import asyncio
        import httpx
        async with httpx.AsyncClient(timeout=3) as client:
            while True:
                handoff_ready.clear()
                if config.trade_tracker_url:
                    for setup in await asyncio.to_thread(repo.pending_tracker_handoffs):
                        try:
                            response = await client.post(f"{config.trade_tracker_url.rstrip('/')}/api/trades", json=setup)
                            response.raise_for_status()
                            acknowledgement = response.json()
                            if acknowledgement.get('status') != 'accepted' or acknowledgement.get('trade_id') != setup['trade_id']:
                                break
                            await asyncio.to_thread(repo.accept_tracker_handoff, setup)
                            notification_ready.set()
                        except (httpx.HTTPError, ValueError):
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
        manager.initialize_health()
        if repo.latest_decision() is None:
            engine.create_decision()
        tasks = [asyncio.create_task(deliver_outbox()), asyncio.create_task(deliver_handoffs()),
                 asyncio.create_task(deliver_equity_handoffs()),
                 asyncio.create_task(operations.batch()), asyncio.create_task(forward_approved())]
        if os.getenv("IDEAS_WORKER_ENABLED", "true").lower() in {"1", "true", "yes"}:
            tasks.append(asyncio.create_task(ideas_service.worker()))
        yield
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        await manager.close()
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
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(CORSMiddleware, allow_origins=['http://127.0.0.1:3000', 'http://localhost:3000'],
        allow_methods=['GET', 'POST'],
        # Athena's tracedFetch adds correlation headers; without them preflights fail with HTTP 400.
        allow_headers=['Content-Type', 'X-Request-Id', 'X-Correlation-Id', 'X-Client-Page', 'X-Client-Action'])
    app.add_middleware(RequestTelemetry, client=telemetry)
    from market_observability.web_guard import install_cross_site_guard
    install_cross_site_guard(app)  # T-089: foreign sites cannot POST to approve, toggle or refresh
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

    app.include_router(operations.router())
    app.state.providers = manager
    app.state.decision_engine = engine
    app.state.candle_manager = candle_manager
    app.state.forecast_engine = forecast_engine
    app.state.risk_engine = risk_engine
    app.state.level_tracker = level_tracker
    app.state.trading_mode = config.trading_mode

    @app.get('/api/orchestrator/events')
    async def decision_stream():
        from fastapi.responses import StreamingResponse
        return StreamingResponse(decision_events.stream(), media_type='text/event-stream',
            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    # Small ephemeral candle cache; never a historical warehouse.
    from collections import OrderedDict
    import asyncio
    import time
    notification_ready = asyncio.Event()
    handoff_ready = asyncio.Event()
    replay_cache = OrderedDict()
    replay_lock = asyncio.Lock()
    option_chart_cache = OrderedDict()
    chart_semaphore = asyncio.Semaphore(2)
    from orchestrator.watch_market import WatchMarket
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
    ideas_service = IdeasService(config, manager, watch_market, idea_store, ban_list=ban_list_store)
    app.state.ideas_service = ideas_service
    app.include_router(build_ideas_router(config, ideas_service, idea_store))

    @app.get('/api/orchestrator/ban-list')
    async def get_ban_list():
        """Return the stored F&O derivatives ban list (most recent 90 day-entries)."""
        return {'entries': ban_list_store.list_all()}

    @app.post('/api/orchestrator/ban-list')
    async def set_ban_list(body: dict):
        """Replace the F&O derivatives ban list for a given date.

        Body: {"symbols": ["AAPL", "RELIANCE", ...], "as_of": "YYYY-MM-DD",
               "source": "NSE" | "MANUAL"}
        Symbols not in the list are automatically removed for that date.
        """
        from datetime import date as _date
        try:
            symbols = [str(s) for s in body.get('symbols', [])]
            raw_date = body.get('as_of') or datetime.now(timezone.utc).astimezone().date().isoformat()
            as_of = _date.fromisoformat(str(raw_date))
            source = str(body.get('source', 'MANUAL'))[:32]
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f'Invalid ban-list payload: {exc}') from exc
        ban_list_store.set_ban_list(symbols, as_of=as_of, source=source)
        return {'set': len(symbols), 'as_of': as_of.isoformat(), 'source': source}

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
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc
        cache_key = ('watch', instrument_token, timeframe)
        async with chart_semaphore:
            cached = option_chart_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < 60:
                return cached[1]
            key, token = manager.zerodha_credentials()
            now = datetime.now(timezone.utc)
            days = {'1m':7, '3m':14, '5m':14, '15m':30, '60m':60, 'day':365}[timeframe]
            try:
                candles = await fetch_zerodha_candles(client=manager.client,
                    api_base=config.zerodha_api_base_url, api_key=key, access_token=token,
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
            option_chart_cache[cache_key] = (time.monotonic(), result)
            while len(option_chart_cache) > 50:
                option_chart_cache.popitem(last=False)
            return result

    @app.get("/chart-library.js", include_in_schema=False)
    async def chart_library():
        return FileResponse(_PROJECT_ROOT / "Project insight" / "lightweight-charts.js", media_type="text/javascript")

    @app.get("/option-alerts.js", include_in_schema=False)
    async def option_alert_script():
        return FileResponse(_DASHBOARD_DIR / "option-alerts.js", media_type="text/javascript")

    @app.get('/workspace.js', include_in_schema=False)
    async def workspace_script():
        return FileResponse(_DASHBOARD_DIR / 'workspace.js', media_type='text/javascript')

    @app.get('/replay-view.js', include_in_schema=False)
    async def replay_view_script():
        return FileResponse(_DASHBOARD_DIR / 'replay-view.js', media_type='text/javascript')

    @app.get('/{name}.js', include_in_schema=False)
    async def operational_script(name: str):
        if name not in {'related-charts', 'trade-alarm', 'operations', 'dashboard', 'release-ui', 'ideas-view'}:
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
        evidence = repo.decision_evidence(decision_id)
        decision = repo.decision(decision_id)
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
        async with chart_semaphore:
            cached=option_chart_cache.get(key)
            if cached and time.monotonic()-cached[0]<60:
                return cached[1]
            api_key, access_token = manager.zerodha_credentials()
            if not api_key or not access_token:
                raise HTTPException(503,"Kite historical data credentials unavailable")
            now=datetime.now(timezone.utc)
            days={"1m":7,"3m":14,"5m":14,"15m":30,"60m":60,"day":365}[timeframe]
            try:
                candles=await fetch_zerodha_candles(client=manager.client,
                    api_base=config.zerodha_api_base_url,api_key=api_key,
                    access_token=access_token,instrument_token=int(contract["instrument_token"]),
                    interval=timeframe,from_dt=now-timedelta(days=days),to_dt=now)
            except PermissionError as exc:
                raise HTTPException(503,str(exc)) from exc
            candles=[c for c in candles if c.is_closed and c.close_time<=now][-500:]
            if not candles:
                raise HTTPException(503,"No option candles available — check Kite token and market hours")
            result=await asyncio.to_thread(chart_projection,candles,contract,timeframe)
            option_chart_cache[key]=(time.monotonic(),result)
            option_chart_cache.move_to_end(key)
            while len(option_chart_cache)>50:
                option_chart_cache.popitem(last=False)
            return result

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
            report = await asyncio.to_thread(replay_day, request, repo.decisions_for_date(key))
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
            return await asyncio.to_thread(replay_day, body, repo.decisions_for_date(str(body.session_date)))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(_DASHBOARD_DIR / "index.html")

    @app.get("/dashboard.css", include_in_schema=False)
    async def dashboard_css() -> FileResponse:
        return FileResponse(_DASHBOARD_DIR / "dashboard.css", media_type="text/css")

    @app.get("/dashboard.js", include_in_schema=False)
    async def dashboard_js() -> FileResponse:
        return FileResponse(
            _DASHBOARD_DIR / "dashboard.js",
            media_type="text/javascript",
        )

    @app.get("/documentation/{document_id}", include_in_schema=False)
    async def documentation(document_id: str) -> FileResponse:
        document = _DOCUMENTATION.get(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documentation not found")
        return FileResponse(document, media_type="text/markdown")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        """Aggregated platform health — checks all configured services."""
        import time
        now = datetime.now(timezone.utc)
        results: dict[str, str] = {"orchestrator": "healthy"}

        async def _probe(url: str, key: str) -> None:
            try:
                async with httpx.AsyncClient(timeout=3) as c:
                    r = await c.get(url)
                    results[key] = "healthy" if r.status_code < 400 else "degraded"
            except Exception:
                results[key] = "unreachable"

        athena_base = config.athena_api_url if hasattr(config, "athena_api_url") else "http://127.0.0.1:8000"
        insight_base = config.insight_base_url if config.insight_base_url else None
        tracker_base = config.tracker_url if hasattr(config, "tracker_url") else "http://127.0.0.1:8002"

        import asyncio as _asyncio
        probes = [
            _probe(f"{athena_base}/health", "athena"),
            _probe(f"{tracker_base}/api/tracker/status", "tracker"),
        ]
        if insight_base:
            probes.append(_probe(f"{insight_base}/api/fyers/status", "insight"))
        await _asyncio.gather(*probes, return_exceptions=True)

        try:
            key, token = manager.zerodha_credentials()
            zerodha = "configured" if key and token else "unconfigured"
        except (ProviderError, OSError):
            zerodha = "unavailable"
        last_dec = repo.latest_decision()
        last_update = last_dec.get("created_at") if last_dec else None

        # Required services decide the platform state; optional ones are reported but do not; deferred ones
        # are deliberately off (T-088 / T-070).
        required = ["orchestrator", "athena", "tracker"]
        optional = ["insight"] if insight_base else []
        overall = "healthy" if all(results.get(name) == "healthy" for name in required) else "degraded"

        return {
            "platform": overall,
            "required": required,
            "optional": optional,
            "deferred": ["notifier", "telegram"],
            "version": build_info("orchestrator"),
            "orchestrator": "healthy",
            "athena": results.get("athena", "unreachable"),
            "insight": results.get("insight", "unreachable"),
            "tracker": results.get("tracker", "unreachable"),
            "notifier": "deferred",
            "zerodha": zerodha,
            "telegram": "disabled",
            "last_market_update": last_update,
            "as_of": utc_iso(now),
        }

    @app.get("/api/orchestrator/status")
    async def status() -> dict[str, Any]:
        health_rows = [
            row
            for row in repo.provider_health()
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
                                      MarketSession.LATE_SESSION, MarketSession.CLOSING}
        for row in health_rows:
            upstream = str(row.get("upstream_source") or "")
            row["role"] = (f"pass-through of {upstream.split('/')[0].strip().title()} ({upstream})" if "/" in upstream
                           else "direct broker feed (Kite)" if row["source"] == "ZERODHA" else "direct feed")
            row["market_session"] = session_now.value
            if row["status"] == "VALID":
                row["interpretation"] = "Live and fresh"
            elif not market_open:
                row["interpretation"] = "Market closed: no fresh quotes are expected (not an outage)"
            else:
                row["interpretation"] = "Provider failing during market hours: check the last error"
        return {
            "service": "market-orchestrator",
            "status": "ready",
            "as_of": utc_iso(now),
            "mode": config.trading_mode,
            "providers": health_rows,
            "latest_decision": repo.latest_decision(),
        }

    @app.get("/api/orchestrator/providers")
    async def provider_health() -> list[dict[str, Any]]:
        return (await status())["providers"]

    @app.get("/api/providers/fyers/status")
    async def fyers_status() -> dict[str, Any]:
        try:
            return await manager.fetch_fyers_status()
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @app.get("/api/providers/fyers/market/indices")
    async def fyers_indices() -> dict[str, Any]:
        try:
            return dict(await manager.fetch_fyers_indices())
        except ProviderError as exc:
            status_code = (
                503 if exc.status.value in {"UNCONFIGURED", "DELAYED"} else 502
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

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
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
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

        api_key, access_token = manager.zerodha_credentials()
        if not api_key or not access_token:
            raise HTTPException(status_code=503, detail="Zerodha credentials not configured")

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
            # Try NFO catalogue for stock tokens
            from orchestrator.instruments import _NIFTY50_FALLBACK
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
                api_base=config.zerodha_api_base_url,
                api_key=api_key,
                access_token=access_token,
                instrument_token=token,
                interval=interval,
                from_dt=from_dt,
                to_dt=now,
            )
        except Exception as exc:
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

        # Compute EMA20 and EMA50 inline
        def _ema(closes: list[float], n: int) -> list[float | None]:
            result: list[float | None] = [None] * len(closes)
            if len(closes) < n:
                return result
            k = 2 / (n + 1)
            val = sum(closes[:n]) / n
            result[n - 1] = val
            for i in range(n, len(closes)):
                val = closes[i] * k + val * (1 - k)
                result[i] = val
            return result

        closes = [c.close for c in candles]
        ema20 = _ema(closes, 20)
        ema50 = _ema(closes, 50)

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
        results = await manager.refresh()

        provider_agreement = providers_agree(results, config)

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
        )

        decision = engine.create_decision(results, analysis)
        handoff_ready.set()
        notification_ready.set()
        decision_events.publish(decision)

        # Notification outbox was persisted atomically with the decision.

        return {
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
        ema44 = 24_390.80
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
                "reasons": ["EMA 20 > EMA 44 > EMA 200 — full bullish stack",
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
                "ema_44": ema44,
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
        market = repo.latest_snapshot("NIFTY")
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
        stored = repo.latest_regime_snapshot("NIFTY")
        if stored is None:
            return {
                "instrument": "NIFTY",
                "status": "UNAVAILABLE",
                "reason": "No regime data yet — trigger a refresh to compute it.",
            }
        return {
            "instrument": "NIFTY",
            "status": "LIVE",
            "as_of": utc_iso(datetime.now(timezone.utc)),
            **stored,
        }

    @app.get("/api/orchestrator/signals")
    async def signals() -> dict[str, Any]:
        snapshot = repo.latest_technical_snapshot("NIFTY", "5m")
        breadth = repo.latest_breadth_snapshot()
        if snapshot is None:
            return {
                "instrument": "NIFTY",
                "status": "UNAVAILABLE",
                "signals": [],
                "reason": "No technical data yet — trigger a refresh.",
            }
        return {
            "instrument": "NIFTY",
            "status": "LIVE",
            "as_of": utc_iso(datetime.now(timezone.utc)),
            "technical": snapshot,
            "breadth": breadth,
        }

    @app.get("/api/orchestrator/decision")
    async def decision() -> dict[str, Any]:
        current = repo.latest_decision()
        return current if current is not None else engine.create_decision()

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
        stored = repo.latest_forecast("NIFTY")
        return {
            "instrument": "NIFTY",
            "status": forecast_summary["status"],
            "setup": forecast_summary["forecast"],
            "stored": stored,
            "trading_mode": config.trading_mode,
            "as_of": utc_iso(datetime.now(timezone.utc)),
        }

    @app.get("/api/orchestrator/breadth")
    async def breadth() -> dict[str, Any]:
        stored = repo.latest_breadth_snapshot()
        if stored is None:
            return {
                "instrument": "NIFTY50_CONSTITUENTS",
                "status": "UNAVAILABLE",
                "reason": "No breadth data yet — trigger a refresh.",
            }
        return {
            "instrument": "NIFTY50_CONSTITUENTS",
            "status": "LIVE",
            "as_of": utc_iso(datetime.now(timezone.utc)),
            **stored,
        }

    @app.get("/api/orchestrator/options")
    async def options() -> dict[str, Any]:
        return {
            "instrument": "NIFTY",
            "status": "UNAVAILABLE",
            "contracts": [],
            "reason": "No live option-chain provider is configured.",
        }

    @app.get("/api/orchestrator/history")
    async def history(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return {
            "items": repo.decision_history(limit, offset),
            "limit": limit,
            "offset": offset,
        }

    @app.get('/api/orchestrator/evidence/{decision_id}/image')
    async def frozen_evidence_image(decision_id:str):
        from fastapi.responses import Response
        from orchestrator.evidence_image import render
        import asyncio
        evidence=repo.decision_evidence(decision_id)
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
            import httpx as _httpx

            try:
                async with _httpx.AsyncClient(timeout=5.0) as _c:
                    resp = await _c.get(
                        f"{tracker_url}/api/tracker/trades",
                        params={"limit": limit, "offset": offset},
                    )
                    resp.raise_for_status()
                    return resp.json()
            except Exception as exc:
                _log.warning("Trade Tracker proxy failed: %s", exc)
        return {"items": [], "limit": limit, "offset": offset, "status": "TRADE_TRACKER_UNAVAILABLE"}

    @app.get("/api/orchestrator/evidence/{decision_id}")
    async def evidence(decision_id: str) -> dict[str, Any]:
        found = repo.decision_evidence(decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision evidence not found")
        return found

    @app.get("/api/orchestrator/explanation/{decision_id}")
    async def explanation(decision_id: str) -> dict[str, Any]:
        found = repo.decision(decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        return found

    @app.get("/api/orchestrator/explanation/{decision_id}/ai")
    async def explanation_ai(decision_id: str) -> dict[str, Any]:
        """Plain-language, evidence-grounded explanation from AIAD (local models, advisory only)."""
        from orchestrator.aiad_text import AiadUnavailable, explain_decision
        found = repo.decision(decision_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Decision not found")
        try:
            out = await explain_decision(found)
        except AiadUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"AI explanation unavailable (AIAD): {exc}") from exc
        return {"decision_id": decision_id, "model": out["model"], "provider": "AIAD",
                "explanation": (out["analysis"] or {}).get("summary", ""), **out, "decision": found}

    @app.get("/api/orchestrator/explain/dashboard")
    async def explain_dashboard(question: str = Query(default="", max_length=500)) -> dict[str, Any]:
        """T-178: explain what the dashboard shows (mode, alert release, health, latest decision, market, risk day)
        with AIAD's grounded Q&A. Read-only and advisory: nothing here changes a decision or the release gate."""
        import httpx as _httpx
        from orchestrator.aiad_text import AiadUnavailable, answer
        from orchestrator.explain import dashboard_evidence
        self_url = f"http://127.0.0.1:{config.port}"
        sources = {"status": "/api/orchestrator/status", "release": "/api/orchestrator/release",
                   "market": "/api/orchestrator/market/nifty", "signals": "/api/orchestrator/signals",
                   "inbox": "/api/orchestrator/inbox?mode=live&limit=20", "operations": "/api/operations/summary",
                   "test_mode": "/api/orchestrator/test-mode", "history": "/api/orchestrator/history?limit=1"}
        parts: dict[str, Any] = {}
        async with _httpx.AsyncClient(timeout=8.0) as client:   # one slow source must not stall the explanation
            for name, path in sources.items():
                try:
                    r = await client.get(self_url + path)
                    parts[name] = r.json() if r.status_code == 200 else f"unavailable (HTTP {r.status_code})"
                except (_httpx.HTTPError, ValueError) as exc:
                    parts[name] = f"unavailable ({type(exc).__name__})"
            if config.trade_tracker_url:
                try:
                    r = await client.get(f"{config.trade_tracker_url.rstrip('/')}/api/tracker/risk-day")
                    parts["risk_day"] = r.json() if r.status_code == 200 else f"unavailable (HTTP {r.status_code})"
                except (_httpx.HTTPError, ValueError) as exc:
                    parts["risk_day"] = f"unavailable ({type(exc).__name__})"
        history = parts.pop("history", None)
        items = history if isinstance(history, list) else (history or {}).get("items") if isinstance(history, dict) else None
        parts["latest_decision"] = items[0] if items else None
        if isinstance(parts.get("status"), dict):
            parts["status"].pop("latest_decision", None)   # the compact latest_decision above replaces it
        evidence = dashboard_evidence(parts)
        q = question.strip() or ("Explain this dashboard in plain words: the mode, whether alerts can be released and "
                                 "why, service health, the latest decision and what blocked it, and today's risk state.")
        try:
            out = await answer(q, evidence, "dashboard")
        except AiadUnavailable as exc:
            raise HTTPException(status_code=503, detail=f"AI explanation unavailable (AIAD): {exc}") from exc
        return {"question": q, "provider": "AIAD", **out, "evidence": evidence}

    @app.post("/api/orchestrator/batch/daily")
    async def daily_batch(
        date: str | None = Query(default=None, description="ISO date YYYY-MM-DD, defaults to today"),
    ) -> dict[str, Any]:
        """Run post-market daily summary batch for the given date."""
        from datetime import date as _date
        iso_date = date or _date.today().isoformat()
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
