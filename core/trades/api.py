from __future__ import annotations

import os
import asyncio
import sqlite3
import httpx
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import TRADES_DATA_DIR   # T-2508: the data keeps its folder (core/trade_tracker/data)
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from shared import memory_trim
from trades.storage import TradeRepository
from trades.lifecycle import TrackedSetup, PriceObservation

_DEFAULT_DB = TRADES_DATA_DIR / "tracker.sqlite3"
# T-261: max heartbeat silence per supervised loop (seconds). The delivery and quote loops pass every 2 s; the personal
# sync loop every PERSONAL_TRADES_POLL_SECONDS (3). Each limit is one slow pass (HTTP timeouts, busy DB) plus margin.
# The loops beat around the clock (they only skip work while the market is closed), so no warm-up exemption is needed.
_LOOP_SILENCE = {"deliver_events": 180.0, "monitor_quotes": 180.0}
_PERSONAL_SILENCE_MIN = 300.0


def _db_check(repo: TradeRepository, timeout: float = 0.5) -> tuple[bool, str | None]:
    """One read with a short busy timeout, the T-374 (M-008) liveness pattern of Orchestrator Repository.readable():
    it never takes the write lock and never waits the 30 s busy_timeout of Repository.connect(), so a long writer
    cannot make a health route hang (the Orchestrator probes the Tracker status with a 1.5 s timeout)."""
    try:
        connection = sqlite3.connect(repo.database_path, timeout=timeout)
        try:
            connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
            connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        finally:
            connection.close()
        return True, None
    except Exception as exc:   # sqlite3.Error / OSError: reported, never raised from a health route
        return False, f"{type(exc).__name__}: {exc}"[:200]


def _config_check(repo: TradeRepository, personal: Any) -> tuple[bool, str | None]:
    """T-261 /health/ready `config` check: the database path and the personal-sync settings are loaded (in-memory only,
    no I/O, never raises)."""
    if not str(getattr(repo, "database_path", "") or "").strip():
        return False, "database_path is not set"
    cfg = getattr(personal, "cfg", None)
    if cfg is None:
        return False, "personal-sync settings not loaded"
    return True, None


def _age_seconds(iso: str | None, now: datetime) -> float | None:
    if not iso:
        return None
    try:
        return round((now - datetime.fromisoformat(iso)).total_seconds(), 1)
    except (TypeError, ValueError):
        return None


def _setting_text(value: Any) -> str:
    """The text form the settings registry documents (60.0 -> "60", True -> "true")."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def effective_settings() -> dict[str, Any]:
    """T-1915: registry id -> the value this Tracker process acts on and where it came from (environment or the
    code's default). Safety settings only; no secret, path or account value."""
    from trades.lifecycle import quote_max_age_seconds
    from trades.personal_config import PersonalConfig
    personal = PersonalConfig()
    rows = {"alerts.tracker_quote_age": ("TRACKER_QUOTE_MAX_AGE_SECONDS", quote_max_age_seconds(), "code default"),
            "alerts.personal_quote_age": ("PERSONAL_QUOTE_MAX_AGE_SECONDS", personal.quote_max_age_seconds,
                                          "config/tracker.yaml")}   # T-1930: its one source
    return {"service": "tracker", "settings": {
        sid: {"name": name, "value": _setting_text(value),
              "origin": "environment" if (os.environ.get(name) or "").strip() else f"{unset} (not set)"}
        for sid, (name, value, unset) in rows.items()}}


def create_app(repo: TradeRepository | None = None) -> FastAPI:
    _repo = repo or TradeRepository(
        Path(os.getenv("TRACKER_DB_PATH", str(_DEFAULT_DB))).expanduser()
    )

    async def deliver_events():
        """Lifecycle events go to the Orchestrator approval inbox, never straight to Telegram."""
        url = os.getenv("APPROVAL_INBOX_URL", "http://127.0.0.1:8001/api/ideas/inbox/events").strip()
        from trades.outbox import deliver_pending
        async with httpx.AsyncClient(timeout=5) as client:
            while True:
                supervisor.beat("deliver_events")   # T-261 heartbeat
                if url:
                    try:
                        # T-222 (F-05-5): a rejected event is retried, then FAILED; it never blocks later events.
                        await deliver_pending(_repo, client, url)
                        supervisor.report("deliver_events")   # T-1002: a good pass ends a failure streak
                    except Exception as error:
                        import logging
                        logging.getLogger(__name__).warning('tracker_outbox_failed',
                                                            extra={'error_class': type(error).__name__})
                        supervisor.report("deliver_events", error)
                await asyncio.sleep(2)

    async def monitor_quotes():
        from trades.monitor import poll_once, QuoteCache
        from trades.personal_config import quote_quiet_since
        cache = QuoteCache()   # T-374 (M-005): one quote per key per TTL, shared by every tracked item
        base=os.getenv('ORCHESTRATOR_API_BASE_URL','http://127.0.0.1:8001').rstrip('/')
        async with httpx.AsyncClient(timeout=4) as client:
            while True:
                supervisor.beat("monitor_quotes")   # T-261 heartbeat
                # time-awareness audit G5 #5: while the market is quiet no quote is read (the last observation stands);
                # T-2665: nor in the pre-open, where the ideas quote routes answer 503 (not an active session)
                now = datetime.now(timezone.utc)
                quiet = quote_quiet_since(now, _personal.cfg)
                # T-1002: the pass reports its outcome, so days of failures raise one incident instead of only warnings.
                try:
                    await poll_once(_repo,client,base,now=now,cache=cache,quiet=quiet)
                    supervisor.report("monitor_quotes")
                except Exception as error:
                    import logging
                    logging.getLogger(__name__).warning('tracker_monitor_failed',extra={'error_class':type(error).__name__})
                    supervisor.report("monitor_quotes", error)
                await asyncio.sleep(2)

    from trades.personal_trades import PersonalTracker
    from trades.personal_routes import personal_router
    from trades.pullback_read import pullback_router
    _personal = PersonalTracker(_repo)  # personal trades: the user's own positions, evidence only (PERSONAL)
    from trades.order_history import OrderRecorder
    _orders = OrderRecorder(_repo, _personal.cfg)   # T-977: shares the personal sync's the server / Orchestrator settings
    from trades.trades_view import TradesView, trades_view_router
    from trades.option_forwards import ChainForwards
    from trades.carry_check import CarryCheck
    from trades.strategy_workbench import ideas_event_risk as _event_read
    _carry = CarryCheck(_personal, events=_event_read)   # T-3772: the carry check, once a session at the carry time
    _view = TradesView(_personal, carry=_carry, orders=_orders, forwards=ChainForwards())   # owner 8 Nov 2026: the Trades page's one prepared read, rebuilt on change
    _carry.on_built = lambda: _view.on_change("carry_check")
    _orders.on_books_changed = lambda: _view.on_change("order_book")   # T-4081: the sync line names an unread order book
    from trades.analytics_router import PreparedAnalytics, analytics_router
    _analytics = PreparedAnalytics(_personal)   # owner 10 Nov 2026: Performance by period, prepared when trades change
    # T-261 (ADR-2): the Tracker's loops run under the same supervisor as the Orchestrator's: a crash is logged with its
    # traceback, recorded as an Operations incident (worker_failed) and restarted with back-off; heartbeats feed
    # /health/ready. T-2165: the Supervisor is shared plumbing (shared.observability); trades is off the decisions
    # engine path, so it runs on the one real clock.
    from shared.observability.client import configure
    from shared.observability.supervisor import Supervisor
    from shared.session import SYSTEM_CLOCK   # T-2167: the one real clock
    telemetry = configure('TRACKER')
    # T-1002: an event that names its own level (worker_recovered / supervisor_started are INFO) keeps it.
    supervisor = Supervisor(record=lambda event, data: telemetry.emit(event, **{'level': 'ERROR', **data}),
                            clock=SYSTEM_CLOCK)
    _personal.beat = lambda: supervisor.beat("personal_sync")
    _personal.report = supervisor.reporter("personal_sync")   # T-1002: pass outcomes -> one incident per streak
    personal_silence = max(_PERSONAL_SILENCE_MIN, 3 * max(_personal.cfg.poll_seconds, 5))
    from trades.dry_run_router import DryRunFeed, dry_run_router, session_now
    _dry_run = DryRunFeed(_repo)   # T-4130: the dry-run order path (built, never sent; SIMULATED responses)

    async def dry_run_pass():
        """T-4130: every poll_seconds, the current session's new paper entries and exits become dry-run orders
        (trades/dry_run_book.py). A failed pass is reported; nothing is ever sent."""
        async with httpx.AsyncClient(timeout=20) as client:
            while True:
                supervisor.beat("dry_run_orders")
                try:
                    await _dry_run.pass_once(client, session_now(datetime.now(timezone.utc)).isoformat())
                    supervisor.report("dry_run_orders")
                except Exception as error:
                    import logging
                    logging.getLogger(__name__).warning('tracker_dry_run_failed',
                                                        extra={'error_class': type(error).__name__})
                    supervisor.report("dry_run_orders", error)
                await asyncio.sleep(_dry_run.poll_seconds())


    # T-3020: the pages' first reads are built once at start-up through this app (shared/startup_warm.py, the one
    # runner); /health/live and /health/ready answer 503 "warming" until it ended or its bound passed
    from shared.startup_warm import DEFAULT_BOUND_S, StartupWarm, asgi_getter, enabled as warm_enabled
    from trades.startup_reads import trades_reads
    warm = StartupWarm(DEFAULT_BOUND_S, trades_reads(), on=warm_enabled(), service="trades")

    @asynccontextmanager
    async def lifespan(app_: FastAPI):
        _repo.initialize()
        _personal.initialize()   # T-494: run numbered personal-evidence migrations before the read routes start.
        _view.attach(asyncio.get_running_loop())   # every pass, tick and plan write rebuilds the Trades view
        _analytics.attach(asyncio.get_running_loop())   # a closed trade (or a new day) rebuilds the kept periods
        # T-3082: every minute the free memory glibc holds goes back (shared/memory_trim.py; this service has no pass)
        stop_trim = memory_trim.start_periodic(memory_trim.PERIODIC_SECONDS, "trades")
        supervisor.spawn("deliver_events", deliver_events, max_silence=_LOOP_SILENCE["deliver_events"])
        supervisor.spawn("monitor_quotes", monitor_quotes, max_silence=_LOOP_SILENCE["monitor_quotes"])
        supervisor.spawn("personal_sync", _personal.worker, max_silence=personal_silence)
        # 8 Oct 2026: live prices of the open positions from the Kite stream (signal engine :8005); not required for
        # readiness (without it the REST snapshot stays the price, labelled delayed).
        _personal.tick_beat = lambda: supervisor.beat("personal_ticks")
        supervisor.spawn("personal_ticks", _personal.tick_worker, required=False, max_silence=_PERSONAL_SILENCE_MIN)
        # T-1556: Kite order updates through live-signals (config/tracker.yaml account_reads: events); not required for
        # readiness (while it is down the account reads run at today's cadence)
        _personal.orders_beat = lambda: supervisor.beat("personal_order_updates")
        supervisor.spawn("personal_order_updates", _personal.order_updates_worker, required=False,
                         max_silence=_PERSONAL_SILENCE_MIN)
        # T-977: the owner's own orders (book + history), read-only through the server, in session only; not required for
        # readiness (without it the execution facts say UNAVAILABLE).
        _personal.on_order_update.append(_orders.wake)   # T-1556: an order update reads the order book now
        _orders.beat = lambda: supervisor.beat("order_history")
        _orders.report = supervisor.reporter("order_history")   # T-1002
        supervisor.spawn("order_history", _orders.worker, required=False,
                         max_silence=max(_PERSONAL_SILENCE_MIN, 3 * _orders.poll_seconds))
        # T-4130: not required for readiness (a stopped dry run hides no live fact)
        supervisor.spawn("dry_run_orders", dry_run_pass, required=False,
                         max_silence=max(_PERSONAL_SILENCE_MIN, 3 * _dry_run.poll_seconds()))
        warm.start(asgi_getter(app_))   # T-3020: last, so the reads find every loop and the migrated store in place
        try:
            yield
        finally:
            stop_trim.set()
            warm.stop()
            # T-222 (F-05-9): every worker, the personal one included, is awaited so none is destroyed while pending.
            await supervisor.stop(timeout=2.0)

    def readiness() -> dict[str, Any]:
        """T-261: ready = database answers a read through Repository.connect() AND every supervised loop is alive with
        a fresh heartbeat. The personal sync's last SUCCESSFUL read age is reported but does not gate readiness: a
        failed read means Kite/Orchestrator is unavailable (for example before the morning login), which a Tracker
        restart cannot fix, so gating on it would only cause restart loops."""
        now = datetime.now(timezone.utc)
        detail = supervisor.readiness()
        db_ok, db_error = _db_check(_repo)
        sync = _personal.state
        config_ok, config_error = _config_check(_repo, _personal)
        checks = {"workers": bool(detail["ready"]), "database": db_ok, "config": config_ok, "warm": warm.ready()}
        return {"ready": all(checks.values()), "service": "trade-tracker", "checks": checks,
                "failed_checks": [name for name, ok in checks.items() if not ok], "config_error": config_error,
                "failing_workers": [w["name"] for w in detail["failing"]], "failing": detail["failing"],
                "required_workers": detail["required"], "workers": supervisor.states(),
                "database_reachable": db_ok, "database_error": db_error, "startup_warm": warm.snapshot(),
                "personal_sync": {"market": sync.get("market"),
                                  "last_sync_at": sync.get("last_sync_at"),
                                  "last_sync_status": sync.get("last_sync_status"),
                                  "last_ok_sync_at": sync.get("last_ok_sync_at"),
                                  "seconds_since_last_ok_sync": _age_seconds(sync.get("last_ok_sync_at"), now),
                                  "last_error": sync.get("last_error"),
                                  "account_reads": sync.get("account_reads")},   # T-1556: mode, reason, counts
                "as_of": now.isoformat()}

    app = FastAPI(
        title="Trade Tracker",
        version="0.1.0",
        description="Paper trade log and P&L for MarketMind.",
        lifespan=lifespan,
    )
    # T-4204 (live 9 Dec 2026: /api/trades/status 2.5-57 s): the probes ran on the loop's shared worker threads, behind
    # every queued page read. They are cheap and must answer, so they have their own two threads.
    probe_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tracker-probe")

    async def probe() -> dict[str, Any]:
        return await asyncio.get_running_loop().run_in_executor(probe_pool, readiness)

    app.state.supervisor = supervisor   # T-261: readiness/tests read the loop states
    app.state.startup_warm = warm       # T-3020: readiness/tests read the warm pass
    from shared.observability.service_token import install_service_token_guard
    install_service_token_guard(app, 'trades')  # T-1190: every write needs the machine's service token
    # T-4132: the one HTTP chain (shared.observability.http_chain: the request id and http_request row, one console
    # line per answer with its perf-budget.json budget, every /api/trades body hidden, security headers, the 1 MiB
    # body limit, the cross-site guard, the one error shape). Installed after the token guard, so the guard's 401 also
    # passes through the chain (the chain's layers are outermost).
    from shared.observability.http_chain import install_http_chain
    install_http_chain(app, service="trades", telemetry=telemetry)
    from shared.observability.version import install_version_route
    install_version_route(app, 'tracker')
    @app.get("/api/trades/version", include_in_schema=False)
    async def front_door_version() -> dict:   # the web app reaches trades only under /api/trades: the morning check reads this
        from shared.observability.version import build_info
        return build_info('tracker')
    from trades.manual_trades import manual_trades_router
    app.include_router(manual_trades_router(_repo))  # T-166: evidence only, never a trading decision
    from trades.personal_watch import personal_watch_router
    app.include_router(personal_watch_router(_repo))  # T-3758: your own watch list on the server (evidence only, never an idea or an order)
    app.include_router(personal_router(_personal))  # personal trades: never a decision, never in risk_day
    app.include_router(trades_view_router(_view))  # owner 8 Nov 2026: the Trades page's one read, from memory
    app.include_router(analytics_router(_analytics))  # owner 9 Nov (restored): Performance by period, calendar, R buckets, rule adherence, what to fix; read-only
    from trades.record_by_kind import RecordByKind, record_router
    app.include_router(record_router(RecordByKind(_personal)))  # T-3760: your record per kind of trade (your own, not advice)
    app.include_router(dry_run_router(_dry_run))  # T-4130: dry-run orders, SIMULATED, nothing sent
    app.include_router(pullback_router(_personal))  # owner 7 Nov: the Pullback read panel, stored reads only
    from trades.at_open import holdings_router
    app.include_router(holdings_router(_personal))  # T-2959: the holdings at the GIFT NIFTY implied open (RESEARCH)
    from trades.holdings_hedges import hedge_read_router
    app.include_router(hedge_read_router(_personal))  # owner 16 Nov 2026: holdings + already hedged, for Ideas' hedge ideas
    from trades.strategies import StrategyBook, ideas_feed, strategies_router
    _strategies = StrategyBook(_repo, feed=ideas_feed)   # T-3552: the forward view reads the ideas event feed
    app.include_router(strategies_router(_strategies))  # T-3525: strategies (parent + legs); the owner confirms groupings
    from trades.strategy_workbench import Workbench, workbench_router
    from trades.strategy_workbench import ideas_event_risk   # T-3611 step 6: each held strategy's event risk
    from trades.day_range import DayRanges, LastCloses   # owner 15/16 Nov 2026: day range; off-market last close
    app.include_router(workbench_router(Workbench(_strategies, events=ideas_event_risk, day_range=DayRanges(),
                                                  last_close=LastCloses())))  # T-3527: payoff, Greeks, stress, margin (read only)
    from trades.portfolio_risk import PortfolioRisk, portfolio_risk_router
    _risk = PortfolioRisk(_personal, _strategies, events=ideas_event_risk, last_close=LastCloses())
    app.include_router(portfolio_risk_router(_risk))  # T-3528: portfolio risk, information only
    from trades.scenario import scenario_router
    from trades.day_score import DayScore, day_score_router
    app.include_router(day_score_router(DayScore(_personal)))  # T-3769: your day, scored (midday check-in, post-market review)
    app.include_router(scenario_router(_risk))  # T-3771: your open book under a chosen gap, IV change or days passing (SIMULATED)
    from trades.kite_calcs import kite_calcs_router
    app.include_router(kite_calcs_router())  # T-3397: the charges check and your Kite alerts (market-data reads, read only)

    @app.post("/api/trades")
    async def accept_setup(body: TrackedSetup):
        try:
            _repo.accept_setup(body)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"status": "accepted", "trade_id": body.trade_id}

    def _with_price_state(rows: list[dict]) -> list[dict]:
        """Each item with the Tracker's price-state word of its last observation ("market closed" off-market)."""
        from trades.monitor import price_state
        from trades.personal_config import quiet_since
        now = datetime.now(timezone.utc)
        quiet = quiet_since(now, _personal.cfg)
        return [{**row, "price_state": price_state(row, now, quiet)} for row in rows]

    @app.get("/api/trades/active")
    async def active_trades():
        terminal = {"TARGET_2_HIT", "STOP_HIT", "INVALIDATED", "EXPIRED"}
        return {"items": _with_price_state([row for row in _repo.tracked_trades() if row["state"] not in terminal])}

    @app.post("/api/trades/{trade_id}/observations")
    async def observe(trade_id: str, body: PriceObservation):
        try:
            return _repo.observe(trade_id, body, datetime.now(timezone.utc))
        except KeyError as exc:
            raise HTTPException(404, "Trade not found") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/trades/risk-day")
    async def risk_day(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        """Account-wide daily risk state (trades, consecutive losses, loss, last stop) for Orchestrator's risk engine."""
        from shared.contracts.session_date import ist_today
        day = date or ist_today().isoformat()   # the one IST date (was its own +05:30 offset here)
        return _repo.risk_day(day)

    @app.get("/api/trades/outbox")
    async def outbox_status(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        """Read-only outbox health: counts per outcome and the FAILED events with their reason (T-222)."""
        from trades.outbox import max_attempts
        return {**_repo.outbox_status(limit), "max_attempts": max_attempts()}

    # T-2681: the front door forwards /api/trades/<route> unchanged to this service, so the browser and the post-deploy
    # check (deploy/docker/services.json health_reads) read the probe at /api/trades/health/*; Docker and the watchdog
    # read the root /health/* inside the stack.
    @app.get("/api/trades/health/live")
    @app.get("/health/live")
    async def health_live():
        """T-261 liveness: the process is up and serving. T-3020: 503 "warming" while the start-up warm runs inside its
        bound, so the compose healthcheck says healthy only after it (web starts after trades is healthy)."""
        now = datetime.now(timezone.utc).isoformat()
        if warm.warming():
            return JSONResponse(status_code=503, content={"status": "warming", "service": "trade-tracker", "as_of": now})
        return {"status": "live", "service": "trade-tracker", "as_of": now}

    @app.get("/api/trades/health/ready")
    @app.get("/health/ready")
    async def health_ready():
        """T-261 readiness: 200 when ready, 503 naming the failing loops / database error otherwise."""
        body = await probe()
        return JSONResponse(status_code=200 if body["ready"] else 503, content=body)

    @app.get("/api/trades/settings-effective")
    async def settings_effective() -> dict[str, Any]:
        """T-1915: the Tracker's own effective safety settings (read-only), so the live policy check
        (scripts/settings_overview.py --verify-live) can verify what only this process can see."""
        return effective_settings()

    @app.get("/api/trades/status")
    async def status() -> dict[str, Any]:
        """T-261: real state (was a constant "ok"). HTTP 200 for compatibility with existing callers; `status` is
        "ok" only when ready, else "degraded", and `ready` is false (the watchdog's probe reads that flag)."""
        body = await probe()
        return {**body, "status": "ok" if body["ready"] else "degraded"}

    @app.post("/api/trades/paper-log")
    async def log_trade(body: dict[str, Any]) -> dict[str, Any]:
        """Log a paper trade from a decision token.

        Expected body: {decision_id, instrument, direction, state, lot_size, entry_price?,
                        exit_price?, pnl_points?, notes?}
        state: OPEN | CLOSED | INVALIDATED | CANCELLED
        """
        if type(body.get("lot_size")) is not int or body["lot_size"] <= 0:  # bool is an int subclass (Codex, T-146)
            # T-146: no silent default lot (it was 25; NIFTY's lot is 65) — rupee P&L would be wrong.
            raise HTTPException(422, "lot_size (contract lot from the instrument list) is required")
        trade_id = body.get("id") or str(uuid4())
        trade = {
            "id": trade_id,
            "created_at": body.get("created_at") or datetime.now(timezone.utc).isoformat(),
            "instrument": body.get("instrument", "NIFTY"),
            "direction": body.get("direction", "UNKNOWN"),
            "state": body.get("state", "OPEN"),
            "entry_price": body.get("entry_price"),
            "exit_price": body.get("exit_price"),
            "pnl_points": body.get("pnl_points"),
            "lot_size": body["lot_size"],
            "decision_id": body.get("decision_id"),
            "notes": body.get("notes", ""),
        }
        if trade["state"] == "CLOSED" and trade.get("entry_price") and trade.get("exit_price"):
            ep = float(trade["entry_price"])
            xp = float(trade["exit_price"])
            # Both CE and PE paper positions represent purchased option premiums.
            trade["pnl_points"] = round(xp - ep, 2)
        _repo.log_trade(trade)
        return {"status": "logged", "trade": trade}

    @app.get("/api/trades/paper-log")
    async def list_trades(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    ) -> dict[str, Any]:
        trades = _repo.list_trades(limit=limit, offset=offset, trade_date=date)
        return {"items": trades, "count": len(trades), "limit": limit, "offset": offset}

    @app.get("/api/trades/performance")
    async def performance(
        date: str | None = Query(default=None, description="ISO date YYYY-MM-DD, defaults to today"),
    ) -> dict[str, Any]:
        return _repo.daily_performance(date)

    return app
