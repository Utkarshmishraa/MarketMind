from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from shared.data_dirs import BROKER_ENV_FILE

from fastapi import FastAPI

from src.events import EventBus, MarketIngestedEvent

from src.api.routes import router
from src.api.wealth_routes import router as wealth_router
from src.controllers.fno_controller import router as fno_router

from src.core.logging_config import (
    configure_logging,
    get_logger,
    install_request_logging,
)

from src.core.settings import (
    ensure_runtime_directories,
    get_settings,
)

from src.services import market_feed
from src.services import news_writer

from src.services.company_research_service import (
    ensure_research_schema,
)

from src.services.event_sinks import (
    persist_market_ingested_event,
    project_market_knowledge,
    update_market_ingested_metrics,
)

from src.services.knowledge_repository import (
    ensure_knowledge_schema,
)

from src.services.knowledge_client import (
    ensure_rag_schema,
)

from src.services.ticker_intelligence_service import (
    start_background_scanner,
)

from src.services.wealth_db import (
    ensure_wealth_schema,
)


log = get_logger(
    "server.app",
    component="STARTUP",
)


def _preload_env_local() -> None:
    """Load .env.local without overriding shell/container variables."""

    env_path = Path(os.environ.get(
        "SERVER_KITE_ENV_FILE",
        str(BROKER_ENV_FILE),   # T-2508: the file keeps its place (core/server/.env.local)
    )).expanduser()

    if not env_path.exists():
        return

    loaded = 0

    for raw_line in env_path.read_text(
        encoding="utf-8"
    ).splitlines():

        line = raw_line.strip()

        if (
            not line
            or line.startswith("#")
            or "=" not in line
        ):
            continue

        key, value = line.split(
            "=",
            1,
        )

        key = key.strip()

        if not key or key in os.environ:
            continue

        os.environ[key] = (
            value.strip()
            .strip('"')
            .strip("'")
        )

        loaded += 1

    if loaded:
        log.event(
            "environment_loaded",
            source=".env.local",
            variables_loaded=loaded,
        )


def _bootstrap_schema(
    name: str,
    fn,
    *,
    kwargs: dict | None = None,
) -> bool:
    """Run one schema bootstrap with useful lifecycle logging."""

    started = time.perf_counter()

    log.event(
        "schema_bootstrap_started",
        component="STORAGE",
        schema=name,
    )

    try:
        if kwargs:
            fn(**kwargs)
        else:
            fn()

    except Exception as exc:
        elapsed_ms = (
            time.perf_counter() - started
        ) * 1000

        log.exception_event(
            "schema_bootstrap_failed",
            component="STORAGE",
            schema=name,
            duration_ms=round(
                elapsed_ms,
                2,
            ),
            error_type=type(exc).__name__,
            error=str(exc),
        )

        return False

    elapsed_ms = (
        time.perf_counter() - started
    ) * 1000

    log.event(
        "schema_bootstrap_completed",
        component="STORAGE",
        schema=name,
        duration_ms=round(
            elapsed_ms,
            2,
        ),
    )

    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()

    log.event(
        "application_starting",
        environment=settings.environment,
        data_dir=str(settings.data_dir),
        scanner_enabled=settings.scanner_enabled,
        news_ingestion_enabled=(
            settings.news_ingestion_enabled
        ),
        backtest_enabled=settings.backtest_enabled,
        backtest_years=settings.backtest_years,
    )

    # Decision-evidence intake for the knowledge store now runs in AIAD (aiad-knowledge-intake timer).
    workers_enabled = 'PYTEST_CURRENT_TEST' not in os.environ and 'pytest' not in __import__('sys').modules
    if workers_enabled:
        from src.services.trade_journal import start as start_journal, stop as stop_journal
        start_journal()
        from src.services import gateway_shadow
        gateway_shadow.start()   # T-1830 prep: gateway vs direct account reads, while MIA_KITE_GATEWAY_READS is off
        from src.services.chart_history_service import warm_parsed_caches
        warm_parsed_caches()   # T-1675: disk only, in the background; never delays startup or health
    try:
        yield
    finally:
        if workers_enabled:
            stop_journal()
            gateway_shadow.stop()

    log.event(
        "application_shutdown_completed",
    )


def news_scheduler_enabled(settings) -> bool:
    """T-1159: the server's news clock runs only as the rollback writer (MARKETMIND_NEWS_WRITER=server)."""
    return bool(settings.news_ingestion_enabled) and news_writer.server_writes()


def create_app() -> FastAPI:
    # Environment must be loaded before settings.
    _preload_env_local()
    from src.services.kite_auth_service import sync_insight_kite_session
    sync_insight_kite_session()

    # Logging comes before every other subsystem.
    configure_logging()

    settings = get_settings()

    ensure_runtime_directories(settings)

    app = FastAPI(
        title="MarketMind server",
        lifespan=lifespan,
    )

    install_request_logging(app)

    from shared.observability.web_guard import install_cross_site_guard
    install_cross_site_guard(app)  # T-089 (its loopback origins include :3000 and :8001)
    from shared.observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'broker')  # T-1190: every write needs the machine's service token
    from shared.observability.version import install_version_route
    install_version_route(app, 'server')

    event_bus = EventBus()

    app.state.event_bus = event_bus
    app.state.last_market_ingestion_event = None

    app.state.market_ingestion_metrics = {
        "count": 0,
        "lastEventAt": None,
        "lastSourceCount": 0,
        "lastReturned": 0,
        "lastTotal": 0,
        "lastDedupeMode": "unknown",
    }

    async def on_market_ingested(event) -> None:
        app.state.last_market_ingestion_event = (
            event.model_dump()
        )

    async def on_market_ingested_persist(event) -> None:
        await persist_market_ingested_event(event)

    async def on_market_ingested_metrics(event) -> None:
        await update_market_ingested_metrics(
            app,
            event,
        )

    event_bus.subscribe(
        "MarketIngested",
        on_market_ingested,
    )

    event_bus.subscribe(
        "MarketIngested",
        on_market_ingested_persist,
    )

    event_bus.subscribe(
        "MarketIngested",
        project_market_knowledge,
    )

    event_bus.subscribe(
        "MarketIngested",
        on_market_ingested_metrics,
    )

    def _publish_market_ingested(
        snapshot_payload: dict,
    ) -> None:

        items = (
            snapshot_payload.get("items")
            if isinstance(
                snapshot_payload,
                dict,
            )
            else []
        )

        ingestion = (
            snapshot_payload.get("ingestion")
            if isinstance(
                snapshot_payload,
                dict,
            )
            else {}
        )

        page = (
            snapshot_payload.get("page")
            if isinstance(
                snapshot_payload,
                dict,
            )
            else {}
        )

        event = MarketIngestedEvent(
            sender="ai.scheduler.news",
            payload={
                "total": (
                    snapshot_payload.get(
                        "total",
                        0,
                    )
                    if isinstance(
                        snapshot_payload,
                        dict,
                    )
                    else 0
                ),
                "returned": (
                    page.get(
                        "returned",
                        len(items)
                        if isinstance(
                            items,
                            list,
                        )
                        else 0,
                    )
                    if isinstance(
                        page,
                        dict,
                    )
                    else 0
                ),
                "sourceCount": (
                    ingestion.get(
                        "sourceCount",
                        0,
                    )
                    if isinstance(
                        ingestion,
                        dict,
                    )
                    else 0
                ),
                "dedupeMode": (
                    ingestion.get(
                        "dedupeMode",
                        "unknown",
                    )
                    if isinstance(
                        ingestion,
                        dict,
                    )
                    else "unknown"
                ),
                "snapshot": {
                    "items": (
                        items
                        if isinstance(
                            items,
                            list,
                        )
                        else []
                    ),
                    "fetched_at": (
                        snapshot_payload.get(
                            "fetchedAt"
                        )
                        if isinstance(
                            snapshot_payload,
                            dict,
                        )
                        else None
                    ),
                },
            },
        )

        try:
            loop = asyncio.get_running_loop()

        except RuntimeError:
            asyncio.run(
                event_bus.publish(event)
            )

        else:
            loop.create_task(
                event_bus.publish(event)
            )

    market_feed.configure_ingestion_event_publisher(
        _publish_market_ingested
    )

    # ------------------------------------------------------------------
    # Existing storage schemas
    # ------------------------------------------------------------------

    schema_results: dict[str, bool] = {}

    schema_results["wealth"] = _bootstrap_schema(
        "wealth",
        ensure_wealth_schema,
    )

    schema_results["knowledge"] = _bootstrap_schema(
        "knowledge",
        ensure_knowledge_schema,
    )

    schema_results["research"] = _bootstrap_schema(
        "research",
        ensure_research_schema,
    )

    schema_results["rag"] = _bootstrap_schema(
        "rag",
        ensure_rag_schema,
        kwargs={"timeout": 5.0},
    )

    app.state.schema_bootstrap = schema_results

    # ------------------------------------------------------------------
    # Background services
    # ------------------------------------------------------------------

    if (
        settings.scanner_enabled
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        log.event(
            "ticker_scanner_starting",
            component="SCANNER",
        )

        try:
            start_background_scanner()

            log.event(
                "ticker_scanner_started",
                component="SCANNER",
            )

        except Exception as exc:
            log.exception_event(
                "ticker_scanner_start_failed",
                component="SCANNER",
                error_type=type(exc).__name__,
                error=str(exc),
            )

    # T-1159: AIAD is the news writer; this server registers its old clock only as the rollback
    # (MARKETMIND_NEWS_WRITER=server), so exactly one writer is registered for any configuration.
    log.event(
        "news_writer",
        component="NEWS",
        writer=news_writer.news_writer(),
    )

    if (
        news_scheduler_enabled(settings)
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        log.event(
            "news_scheduler_starting",
            component="NEWS",
        )

        try:
            market_feed.start_news_ingestion_scheduler()

            log.event(
                "news_scheduler_started",
                component="NEWS",
            )

        except Exception as exc:
            log.exception_event(
                "news_scheduler_start_failed",
                component="NEWS",
                error_type=type(exc).__name__,
                error=str(exc),
            )

    app.include_router(router)
    app.include_router(wealth_router)
    app.include_router(fno_router)
    from src.controllers.development_controller import router as development_router
    app.include_router(development_router)
    from src.controllers.session_controller import router as session_router
    app.include_router(session_router)

    log.event(
        "application_ready",
        schemas=schema_results,
        routes_registered=True,
        background_scanner=(
            settings.scanner_enabled
        ),
        news_ingestion=(
            news_scheduler_enabled(settings)
        ),
    )

    return app
