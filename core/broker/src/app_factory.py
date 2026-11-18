from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from shared.data_dirs import BROKER_ENV_FILE

from fastapi import FastAPI

from src.api.routes import router
from src.api.wealth_routes import router as wealth_router
from src.controllers.fno_controller import router as fno_router

from src.core.logging_config import (
    configure_logging,
    get_logger,
)

from src.core.settings import (
    ensure_runtime_directories,
    get_settings,
)

from src.services.company_research_service import (
    ensure_research_schema,
)

from src.services.knowledge_repository import (
    ensure_knowledge_schema,
)

from src.services.knowledge_client import (
    ensure_rag_schema,
)

from src.services.wealth_db import (
    ensure_wealth_schema,
)


BODY_FRAME = 64 * 1024   # T-4132: the JSON fields or multipart headers around the largest upload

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




def max_body_bytes() -> int:
    """T-4132: the broker's request body limit: its largest upload, the session screenshot (``image_base64`` up to
    session_controller.Screenshot's max_length characters) or the tradebook CSV (TRADEBOOK_IMPORT_MAX_BYTES, 5 MiB
    unless set), plus BODY_FRAME for the JSON or multipart frame around it; never under the chain's 1 MiB default."""
    from shared.observability.http_chain import DEFAULT_MAX_BODY_BYTES
    from src.controllers.session_controller import Screenshot
    from src.services import broker_positions as bp
    image = max(m.max_length for m in Screenshot.model_fields["image_base64"].metadata
                if getattr(m, "max_length", None))
    tradebook = int(bp._env_float("TRADEBOOK_IMPORT_MAX_BYTES", 5 * 1024 * 1024))
    return max(DEFAULT_MAX_BODY_BYTES, image + BODY_FRAME, tradebook + BODY_FRAME)


async def warm_session_inputs(warm_inputs) -> bool:
    """T-3510: the Session checks' warm (SWRCache.warm: a lock, then a thread) runs off the event loop, so a held
    cache lock never blocks the lifespan and the requests behind it."""
    import asyncio
    return await asyncio.to_thread(warm_inputs)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()

    log.event(
        "application_starting",
        environment=settings.environment,
        data_dir=str(settings.data_dir),
        backtest_enabled=settings.backtest_enabled,
        backtest_years=settings.backtest_years,
    )

    # T-2984: every minute the free memory glibc holds goes back (shared/memory_trim.py; this service has no pass)
    from shared import memory_trim
    stop_trim = memory_trim.start_periodic(memory_trim.PERIODIC_SECONDS, "broker")
    # Decision-evidence intake for the knowledge store now runs in ai (aiad-knowledge-intake timer).
    workers_enabled = 'PYTEST_CURRENT_TEST' not in os.environ and 'pytest' not in __import__('sys').modules
    if workers_enabled:
        from src.services.trade_journal import start as start_journal, stop as stop_journal
        start_journal()
        from src.services import gateway_shadow
        gateway_shadow.start()   # T-1830 prep: gateway vs direct account reads, while MIA_KITE_GATEWAY_READS is off
        from src.services.chart_history_service import warm_parsed_caches
        warm_parsed_caches()   # T-1675: disk only, in the background; never delays startup or health
        from src.controllers import session_controller
        await warm_session_inputs(session_controller.warm_inputs)   # T-2738; T-3510: off the event loop
        session_controller.KEEPER.start()  # T-3257: ... and kept ahead of their readers in the watched hours
        from src.services import news_reader
        news_reader.KEEPER.start()   # T-3210: the read news pages re-read ahead of the reads in the watched hours
    # T-3020: last, the pages' first reads once through this app (shared/startup_warm.py; STARTUP_WARM_ENABLED=false
    # in the unit tests, tests/conftest.py); /health/live and /health/ready answer 503 "warming" until it ended or
    # its bound passed
    from shared.startup_warm import asgi_getter
    warm = getattr(app.state, "startup_warm", None)   # None: a bare app (create_app sets it; tests may not)
    if warm is not None:
        warm.start(asgi_getter(app))
    try:
        yield
    finally:
        stop_trim.set()
        if warm is not None:
            warm.stop()
        if workers_enabled:
            stop_journal()
            gateway_shadow.stop()
            news_reader.KEEPER.stop()
            session_controller.KEEPER.stop()
        from src.core import http_clients
        http_clients.close_all()   # T-2996: the shared upstream clients (dashboard quotes, ideas quotes)

    log.event(
        "application_shutdown_completed",
    )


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

    from shared.startup_warm import DEFAULT_BOUND_S, StartupWarm, enabled as warm_enabled
    from src.services.startup_reads import BROKER_READS, OPTIONAL_READS
    app.state.startup_warm = StartupWarm(DEFAULT_BOUND_S, BROKER_READS, on=warm_enabled(), service="broker",
                                         optional=OPTIONAL_READS)   # T-3020; T-3508: required reads must succeed

    from shared.observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'broker')  # T-1190: every write needs the machine's service token
    # T-4132: the one HTTP chain (shared.observability.http_chain): the request id and http_request row (was
    # logging_config.install_request_logging), one console line per answer with its perf-budget.json budget, the
    # portfolio, account and Kite bodies hidden, security headers, the body limit, the cross-site guard (T-089: its
    # loopback origins include :3000 and :8001) and the one error shape. After the token guard, so its 401 passes
    # through the chain too.
    from shared.observability.http_chain import install_http_chain
    install_http_chain(app, service="broker", telemetry=configure_logging(), max_body_bytes=max_body_bytes())
    from shared.observability.version import install_version_route
    install_version_route(app, 'server')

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
    )

    return app
