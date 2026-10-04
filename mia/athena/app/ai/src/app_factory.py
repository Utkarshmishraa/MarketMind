from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core.events import EventBus, MarketIngestedEvent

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
from src.services import ollama_client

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

from src.services.rag_repository import (
    ensure_rag_schema,
)

from src.services.ticker_intelligence_service import (
    start_background_scanner,
)

from src.services.wealth_db import (
    ensure_wealth_schema,
)


log = get_logger(
    "athena.app",
    component="STARTUP",
)


def _preload_env_local() -> None:
    """Load .env.local without overriding shell/container variables."""

    env_path = (
        Path(__file__).resolve().parents[1]
        / ".env.local"
    )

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


async def _preload_ollama_model() -> None:
    settings = get_settings()

    started = time.perf_counter()

    log.event(
        "ollama_preload_started",
        component="AI",
        model=settings.ollama_model,
    )

    try:
        await asyncio.to_thread(
            ollama_client.preload_model,
            settings.ollama_model,
        )

    except Exception as exc:
        elapsed_ms = (
            time.perf_counter() - started
        ) * 1000

        log.exception_event(
            "ollama_preload_failed",
            component="AI",
            model=settings.ollama_model,
            duration_ms=round(
                elapsed_ms,
                2,
            ),
            error_type=type(exc).__name__,
            error=str(exc),
        )

        return

    elapsed_ms = (
        time.perf_counter() - started
    ) * 1000

    log.event(
        "ollama_preload_completed",
        component="AI",
        model=settings.ollama_model,
        duration_ms=round(
            elapsed_ms,
            2,
        ),
    )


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
        ollama_model=settings.ollama_model,
    )

    if (
        "PYTEST_CURRENT_TEST" not in os.environ
        and settings.ollama_model
    ):
        asyncio.create_task(
            _preload_ollama_model()
        )

    bridge_enabled = 'PYTEST_CURRENT_TEST' not in os.environ and 'pytest' not in __import__('sys').modules
    if bridge_enabled:
        from src.services.knowledge_bridge import start as start_bridge, stop as stop_bridge
        start_bridge()
        from src.services.trade_journal import start as start_journal, stop as stop_journal
        start_journal()
    try:
        yield
    finally:
        if bridge_enabled:
            stop_bridge()
            stop_journal()

    log.event(
        "application_shutdown_completed",
    )


def create_app() -> FastAPI:
    # Environment must be loaded before settings.
    _preload_env_local()

    # Logging comes before every other subsystem.
    configure_logging()

    settings = get_settings()

    ensure_runtime_directories(settings)

    app = FastAPI(
        title="Athena AI Service",
        lifespan=lifespan,
    )

    install_request_logging(app)

    allowed_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8001",
        "http://127.0.0.1:8001",
    ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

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

    if (
        settings.news_ingestion_enabled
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

    log.event(
        "application_ready",
        schemas=schema_results,
        routes_registered=True,
        background_scanner=(
            settings.scanner_enabled
        ),
        news_ingestion=(
            settings.news_ingestion_enabled
        ),
    )

    return app
