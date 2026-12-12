"""Insight data service (:8004) — the Insight API built from Kite instead of the remote Insight server (T-143).

Same paths and response shapes as the remote server for the endpoints the Insight UI and Orchestrator use.
Every Insight analytic (confluence, signal radar / trade guide, ATM signals, smart money, smart-OI, buildup lab,
price-vs-OI) is computed from the recorded snapshots (signals_api.py, atm_api.py, history_api.py); where data is missing
the payload says INSUFFICIENT_DATA with a reason (HTTP 200), nothing is invented.
Read-only: market-data GETs only; no order endpoint exists.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from shared import memory_trim
from shared.data_dirs import MARKET_DATA_CACHE_DIR   # T-2508: the cache keeps its folder (core/insight_data/.cache)

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from market_data.chain import SOURCE_LAST_SESSION, VIX, InsightData, market_session
from market_data.kite import CALLER, CALLER_HEADER, KiteClient, KiteError, caller_tag, read_cost as kite_read_cost
from shared.contracts.kite_session import active_session_file, logged_in_keys, read_session_credentials
from market_data.options import IST
from market_data.providers import KITE, KiteSource
from market_data.snapshots import Recorder, SnapshotStore, gap_note
from shared.contracts.kite_session import kite_login_headers

_STATUS_HTTP = {"UNCONFIGURED": 503, "TOKEN_EXPIRED": 503, "DISCONNECTED": 503, "MISSING": 404, "INVALID": 400,
                "UNSUPPORTED": 409, "PENDING": 503, "RATE_LIMITED": 503, "BUSY": 503}   # T-3506 BUSY: the Kite queue
_CALLER_HEADER_BYTES = CALLER_HEADER.lower().encode()
# Live 24 Oct: with Kite logged out, callers polled the same 503 every few seconds. A Kite-login answer is one clear
# state: 503 + the reason, Retry-After (the callers back off for it) and UNAVAILABLE_HEADER, which the request telemetry
# records so the Operations 5xx rate counts it as "waiting for a Kite login", not as a market-data fault.
KITE_LOGIN_STATES = ("UNCONFIGURED", "TOKEN_EXPIRED")
log = logging.getLogger(__name__)


def _error_headers(status: str, retry_after: float | None = None) -> dict[str, str] | None:
    if status == "RATE_LIMITED" and retry_after:   # committee review 13 Nov 2026: the key's rest after a Kite 429
        return {"Retry-After": str(max(1, round(retry_after)))}
    return kite_login_headers() if status in KITE_LOGIN_STATES else None


class _CallerTag:
    """T-1313: sets kite.CALLER from the request's X-MarketMind-Caller header for the whole request (pure ASGI, so the
    context reaches the endpoint and any Kite call it starts). No header: "unknown"."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        raw = next((v for k, v in scope.get("headers") or [] if k == _CALLER_HEADER_BYTES), b"")
        token = CALLER.set(caller_tag(raw.decode("latin-1")))
        try:
            await self.app(scope, receive, send)
        finally:
            CALLER.reset(token)


def history_cache_stats(kite) -> dict | None:
    """/health ``historical_cache``: the cache's LOGICAL counts (history_days, per caller in ``by_caller``) and, beside
    each caller's row, ``kite_http``: the Kite history requests the transport actually sent for it and how Kite answered
    (market_data.kite HTTP_COUNTS). ``kite_http`` (all callers) is the only count of real Kite history calls."""
    cache = getattr(kite, "candle_cache", None)
    if cache is None:
        return None
    stats = cache.stats()
    http = getattr(kite, "history_http", None) or {}
    for caller, row in http.items():
        stats["by_caller"].setdefault(caller, {})["kite_http"] = dict(row)
    total: dict[str, int] = {}
    for row in http.values():
        for name, n in row.items():
            total[name] = total.get(name, 0) + n
    stats["kite_http"] = total
    return stats


def memory_report(data, store) -> dict:
    """/health ``memory`` (T-4076, memory_budget.report); the reason instead when it cannot be read."""
    from market_data import memory_budget
    try:
        return memory_budget.report(data, store)
    except Exception as exc:   # the card shows the reason, the health answer still comes
        return {"status": "UNREADABLE", "reason": type(exc).__name__}


def _limiter_usage(kite=None) -> dict:
    """The shared Kite limiter's usage; the reason instead of numbers when it cannot be read. T-3408: every account
    key's own use (kite_limiter.usage_by_key), each with this process's per-key counters (``key_counters``)."""
    import kite_limiter
    try:
        return kite_limiter.usage_by_key(extra=key_counters(kite) if kite is not None else None)
    except Exception as exc:   # the card shows the reason, the health answer still comes
        return {"status": "UNREADABLE", "reason": type(exc).__name__, "families": {}}


def create_app(data: InsightData | None = None, store: SnapshotStore | None = None, record: bool | None = None,
               sources: KiteSource | None = None) -> FastAPI:
    from contextlib import asynccontextmanager
    from datetime import datetime

    cache_dir = Path(os.getenv("INSIGHT_DATA_CACHE", str(MARKET_DATA_CACHE_DIR)))
    data = data or InsightData(KiteClient(cache_dir))
    store = store or SnapshotStore(cache_dir / "snapshots.db")
    recorder = Recorder(data, store)   # T-164 records Kite snapshots
    # Kite through this service is the one provider (owner 20 Oct); T-1166 removed the source selector
    sources = sources or KiteSource(data)
    if record is None:   # T-2122: the never-set INSIGHT_RECORD off switch is deleted; tests pass record=False
        record = True

    @asynccontextmanager
    async def lifespan(_app):
        from market_data import memory_budget
        memory_budget.pin_worker_threads()         # T-4043: the thread pool no longer follows the host's CPU count
        memory_budget.limit_sqlite_heap()          # T-4043: all SQLite page caches together stay inside one limit
        loop = asyncio.get_running_loop()

        def upkeep() -> None:   # T-4043 / T-3962: memory governor and the history file's upkeep, on the loop, once a minute
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(memory_budget.govern_once(data, store)))
        stop_trim = memory_trim.start_periodic(memory_trim.PERIODIC_SECONDS, "market-data", after=upkeep)   # T-2943: free glibc memory goes back
        async def recorded():
            CALLER.set("insight-recorder")          # T-1313: its Kite reads are tagged (this task's own context)
            await recorder.run()
        async def last_sessions_held():
            CALLER.set("insight-last-session")      # its once-a-day daily-candle reads are tagged
            await data.keep_last_sessions_held()
        task = asyncio.create_task(recorded()) if record else None   # T-164: minute snapshots in session
        # T-1086: the last completed sessions' daily candles reach the disk cache before Kite's token expires, without
        # waiting for a reader (live Sat 24 Oct: nothing held them, so the off-market index cards had no answer)
        held = asyncio.create_task(last_sessions_held()) if record else None

        async def warm_up(name: str, caller: str, run):
            """One start-up warm-up in the background (start-up and /health never wait for it); its tag on Kite reads."""
            CALLER.set(caller)
            try:
                return await run()
            except asyncio.CancelledError:
                raise
            except Exception as exc:    # never stops the service; logged with its reason, the first read builds instead
                log.warning("insight %s warm-up stopped (%s)", name, type(exc).__name__,
                            extra={"log_event": f"insight_{name}_warm_failed", "log_fields": {"error": type(exc).__name__}})

        async def chains():
            failed = {s: e for s, e in (await data.warm_chains()).items() if e}
            if failed:      # the first read of such a symbol builds it as before; logged, not hidden
                log.warning("insight chain warm-up failed for %s", ",".join(failed),
                            extra={"log_event": "insight_chain_warm_failed", "log_fields": failed})
        # T-1670: the Options page's first read after a deploy/restart is served from a warmed model
        warmed = _app.state.signal_warm_task = asyncio.create_task(
            warm_up("signal", "insight-signal-warm", _app.state.warm_signals))
        # T-1711 / T-1712: off-market, the first chain / OI-analytics read after a restart no longer waits for Kite.
        # A background Kite reader like the recorder, so it runs only where the recorder may (record).
        chain_warm = _app.state.chain_warm_task = asyncio.create_task(
            warm_up("chain", "insight-chain-warm", chains)) if record else None
        try:
            yield
        finally:
            stop_trim.set()
            for running in (task, held, warmed, chain_warm):
                if running:
                    running.cancel()
            close = getattr(data, "aclose", None)   # T-3510: the one engine client (a test double may have none)
            if close is not None:
                await close()
            _app.state.kite_use.flush()             # T-3872: the open window's counts are written before the stop

    app = FastAPI(title="Insight data (Kite)", lifespan=lifespan)
    app.state.data, app.state.store, app.state.recorder, app.state.sources = data, store, recorder, sources

    from shared.observability.client import configure
    telemetry = configure("INSIGHT_DATA")
    # T-3872: Kite calls (T-1313 who used the budget, T-1976 its lane and slot wait) and Kite-backed reads (T-1976:
    # caller, cache outcome, queue wait, data age) are counted and written once per group per window; a call Kite
    # did not answer 200 (T-2064: which refusal) and a failed read keep their own row (market_data.kite_use)
    from market_data.kite_use import KiteUse
    kite_use = app.state.kite_use = KiteUse(telemetry.emit)
    data.kite.request_observer, data.kite.upstream_observer = kite_use.request, kite_use.upstream
    # T-2273: a history read's missing bars of today from the collector's stream first; default off until proven live
    from market_data.stream_tail import from_environment
    data.kite.stream_tail = from_environment(lambda: getattr(data.kite, "_master", None))
    app.add_middleware(_CallerTag)
    # T-4132: the one HTTP chain (shared.observability.http_chain): the request id and http_request row
    # (RequestTelemetry, with its Kite-login UNAVAILABLE_HEADER tag), one console line per answer with its perf-budget.json market-data
    # budget, the account, margin, charges and Kite diagnostics bodies hidden, security headers, the 1 MiB body limit,
    # the cross-site guard and the one error shape (``detail`` kept). The KiteError handler below stays the more
    # specific one, so the closed-market and Kite-login 503 answers are unchanged.
    from shared.observability.http_chain import install_http_chain
    install_http_chain(app, service="market-data", telemetry=telemetry)
    # T-446: a session minute without a snapshot is recorded as snapshot_minute_missed {minute}
    recorder.on_event = lambda event, **fields: telemetry.emit(event, level="WARNING", **fields)
    from shared.observability.version import install_version_route
    install_version_route(app, "insight-data")

    @app.exception_handler(KiteError)
    async def kite_error(_request, exc: KiteError):
        content = {"detail": str(exc), "status": exc.status, "provider": "KITE"}
        if getattr(exc, "read", None) is not None:      # a history read: what it cost before it failed
            content["read"] = exc.read
        return JSONResponse(status_code=_STATUS_HTTP.get(exc.status, 502), headers=_error_headers(exc.status, getattr(exc, "retry_after", None)),
                            content=content)

    verify_lock, verified = asyncio.Lock(), {"key": None}

    @app.get("/health")
    async def health():
        """T-213/F11: the Kite token state comes from the last Kite call's result, not from the token merely
        being stored. A token not yet checked (new login, or nothing called Kite since today's 06:00 IST reset)
        is verified with one /quote call, at most once per token per day. HTTP stays 200: the service is up."""
        api_key, token = _session()
        state, detail = kite_token_state(data.kite, bool(api_key and token))
        key = (hashlib.sha256(token.encode()).hexdigest()[:16], kite_reset_day()) if token else None
        if key and state in ("UNVERIFIED", "EXPIRED") and verified["key"] != key:
            async with verify_lock:
                if verified["key"] != key:
                    verified["key"] = key
                    try:
                        await data.kite.quote([VIX])
                    except KiteError:
                        pass            # the client recorded the result; read it below
                    state, detail = kite_token_state(data.kite, True)
        return {"status": "ok" if state == "VALID" else "degraded", "service": "insight-data", "provider": "KITE",
                "kite_logged_in": state == "VALID", "kite_token_present": bool(api_key and token),
                "kite_token_state": state, "kite_token_detail": detail, "last_error": data.kite.last_error,
                "kite_login_timing": login_timing(session_saved_at()) if token else None,   # T-826
                "historical_cache": history_cache_stats(data.kite),
                "history_stream_tail": tail.counters if (tail := getattr(data.kite, "stream_tail", None)) else None,
                # T-1520: Kite calls this process was granted per endpoint class (one queue each, shared limiter)
                "kite_calls_by_family": dict(getattr(data.kite, "queue_granted", {}) or {}),
                # T-1976: per family, per caller: lane, calls, total / longest wait for the slot (where the time goes)
                "kite_queue_waits": {f: {c: dict(r) for c, r in rows.items()}
                                     for f, rows in (getattr(data.kite, "queue_waits", {}) or {}).items()},
                # T-3506: per family, reads the bounded Kite queue refused (full / waited past the lane's limit)
                "kite_queue_refused": {f: dict(r) for f, r in (getattr(data.kite, "queue_refused", {}) or {}).items()},
                # T-1554: the shared limiter's per-family use (every service's Kite call), for the System Kite-use card
                "kite_limiter_usage": (usage := _limiter_usage(data.kite)),
                # T-1716: quote reads, the shared batches that met them, their Kite calls, names that joined a call
                "kite_quote_batches": dict(getattr(data.kite, "quote_batches", {}) or {}),
                # reads answered TOKEN_EXPIRED without a Kite call (the token Kite rejected is not sent again)
                "kite_rejected_token_skips": getattr(data.kite, "rejected_skips", 0),
                # T-3391: which Kite keys market data runs on (ids, labels, roles; never a key or token)
                "kite_keys": kite_keys_status(data.kite, usage),
                # T-1973: atm-signals reads answered from memory (cached / previous batch) vs computed, refreshes run
                "atm_signals_board": dict(board.counters) if (board := getattr(app.state, "atm_board", None)) else None,
                # T-1148: /quotes instruments answered by the stream (live / quiet) vs Kite REST vs still pending
                "quotes_answered_by": dict(getattr(data, "quote_counts", {}) or {}),
                # T-4076: each cache's entries and estimated MB (measured weights), the caps' budget, resident memory
                "memory": memory_report(data, store)}

    @app.get("/api/market/session")
    async def session():
        return market_session()

    @app.get("/api/market/indices")
    async def indices():
        """Index rows; each row also carries ``last_session`` (T-1086): the latest completed session's move from Kite
        daily candles {date, close, change, change_pct, previous_date, previous_close, source}, or null with
        ``last_session_reason``. Before: it was attached only when the payload source was exactly "KITE", but the
        feed is labelled KITE_LIVE / KITE_CLOSED / KITE_STALE, so pre-open rows never had it (live check 22 Oct)."""
        try:
            result = await sources.indices()
        except KiteError as exc:
            # T-1086 (live Sat 24 Oct: Kite login expired; the Dashboard said 'Not available' while /charts showed
            # Friday): out of session the last completed session's close answers, labelled KITE_LAST_SESSION
            fallback = await data.last_session_indices(str(exc))
            if fallback is None:
                raise
            return {**fallback, "gift_nifty": await gift_payload()}
        if result.get("provider") == KITE:
            # The previous-session read and GIFT quote are independent. Share the
            # session result with the estimate, without putting the waits in series.
            session_task = asyncio.create_task(data.last_sessions())
            moves, gift = await asyncio.gather(session_task, gift_payload(session_task))
            none = {"last_session": None, "last_session_reason": "not an index this service tracks"}
            result["indices"] = [{**row, **moves.get(row.get("symbol"), none)} for row in result.get("indices", [])]
        else:
            gift = await gift_payload()
        return {**result, "gift_nifty": gift}

    from market_data import gift_nifty
    gift_store = gift_nifty.GiftStore(gift_nifty.store_path(cache_dir))
    nifty_instrument = (data.symbols.get("NIFTY") or {}).get("zerodha_symbol") or "NSE:NIFTY 50"
    gift_live = gift_nifty.GiftLive(data.kite, gift_store, nifty_instrument)
    app.state.gift_store, app.state.gift_last, app.state.gift_live = gift_store, None, gift_live

    def gift_view(live: dict | None = None, nifty_last: dict | None = None) -> dict:
        """T-2764: the one GIFT NIFTY estimate (RESEARCH until proven) with the strip's live value; ``nifty_last`` (NIFTY's
        last-session close) gives the labelled approximate basis when none was recorded; a config or store fault is its
        reason."""
        try:
            return gift_nifty.status_view(gift_store, gift_nifty.load_config(), datetime.now(IST), app.state.gift_last,
                                          live, nifty_last)
        except Exception as exc:  # noqa: BLE001 - the index list never fails for the estimate
            return {"status": "UNAVAILABLE", "reason": f"{type(exc).__name__}: {exc}"[:200], "label": gift_nifty.RESEARCH,
                    **(live or {})}

    async def gift_payload(session_task=None) -> dict:
        """T-2764 (owner 5 Nov 2026): GIFT NIFTY live like the other indices: the live value (at most one Kite quote per
        live.refresh_seconds, in the background) and the estimate. A live-read fault never fails the index list."""
        try:
            live = await gift_live.read(gift_nifty.load_config())
        except Exception as exc:  # noqa: BLE001 - the index list never fails for the GIFT row
            live = {"live": None, "live_error": f"{type(exc).__name__}: {exc}"[:200]}
        try:   # owner 5 Nov 2026: NIFTY's official last-session close (the same once-a-day read the index rows carry)
            moves = await (session_task if session_task is not None else data.last_sessions())
            nifty_last = (moves.get("NIFTY") or {}).get("last_session")
        except Exception:  # noqa: BLE001 - no close held = no approximate basis (the estimate says NO_BASIS)
            nifty_last = None
        return await asyncio.to_thread(gift_view, live, nifty_last)

    @app.get("/api/market/gift-nifty")
    async def gift_nifty_estimate():
        """T-2764: the GIFT NIFTY live value and the implied NIFTY open, its range and running score (RESEARCH until
        proven)."""
        return {**await gift_payload(), "provider": KITE, "mode": "MONITOR_ONLY"}

    @app.post("/api/market/gift-nifty/record")
    async def gift_nifty_record(slot: str | None = Query(default=None, pattern=r"^[a-z_]{1,24}$")):
        """T-2764: one GIFT NIFTY read (the jobs loop's fixed reads; ``slot`` names it, ``startup`` reads only when no
        read exists for the coming open): one read-only Kite /quote call, the checked quote stored, then the basis and
        score when due. Kite not logged in today = SKIPPED with no Kite call. Never an order."""
        result = await gift_nifty.record(data.kite, gift_store, gift_nifty.load_config(), nifty_instrument,
                                         datetime.now(IST),
                                         slot=slot, logged_in=kite_logged_in_today())
        app.state.gift_last = result
        if result.status == "REFUSED":
            log.warning("gift nifty refused: %s", result.detail,
                        extra={"log_event": "gift_nifty_refused", "log_fields": {"detail": result.detail[:200]}})
        return {"status": result.status, "detail": result.detail, "row": result.row, "basis": result.basis,
                "scored": result.scored}

    nifty_token = int((data.symbols.get("NIFTY") or {}).get("zerodha_token") or 0)

    @app.post("/api/market/gift-nifty/score")
    async def gift_nifty_score(session: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """T-2908: the daily score of one session from Kite history (the jobs after-close chain): one read-only GIFT
        NIFTY minute request and one NIFTY day request; every fixed read scored (gap-downs included), the reason kept
        for a read that cannot be. Kite not logged in today = SKIPPED with no Kite call. Never an order."""
        from datetime import date as _date
        if not nifty_token:
            raise KiteError("config/instruments.yaml holds no NIFTY token", "INVALID")
        result = await gift_nifty.score_session(data.kite, gift_store, gift_nifty.load_config(), nifty_token,
                                                _date.fromisoformat(session), datetime.now(IST),
                                                logged_in=kite_logged_in_today())
        return result

    @app.get("/api/market/instruments/{exchange}/as-of/{day}")
    async def instruments_as_of(exchange: str, day: str, symbol: str | None = None):
        """DF-1: what Kite listed on a past day (optionally one tradingsymbol). 404 until the master holds data."""
        from datetime import date as _date
        master = getattr(data.kite, "_master", None)
        if master is None:
            raise KiteError("instrument master not loaded yet", "MISSING")
        try:
            d = _date.fromisoformat(day)
        except ValueError as exc:
            raise KiteError("day must be YYYY-MM-DD", "INVALID") from exc
        rows = await asyncio.to_thread(master.as_of, exchange.upper(), d, symbol)
        return {"exchange": exchange.upper(), "as_of": d.isoformat(), "count": len(rows), "instruments": rows[:5000]}

    from market_data.encoded import KeptEncoding
    instrument_bodies = KeptEncoding()

    @app.get("/api/market/instruments/{exchange}")
    async def market_instruments(exchange: str):
        """Shared daily Kite instrument dump for downstream market-data consumers (T-287)."""
        exchange = exchange.upper()
        # 5 Nov evening: NSEIX (GIFT NIFTY's exchange, config/gift_nifty.yaml instrument.exchange) too: the GIFT gap
        # study (backtest.tools.gift_gap_study fetch) resolves the contract through this route and got 409
        if exchange not in {"NSE", "NFO", "BSE", "BFO", "NSEIX"}:
            raise KiteError("Unsupported instrument exchange", "UNSUPPORTED")
        # owner 10 Nov 2026: the encoded dump is kept until the held list changes (market_data/encoded.py)
        rows = await data.kite.instruments(exchange)
        raw = await instrument_bodies.body(exchange, rows, lambda r: {"exchange": exchange, "instruments": r,
                                                                       "provider": "KITE", "mode": "MONITOR_ONLY"})
        return Response(raw, media_type="application/json")

    @app.get("/api/market/stocks")
    async def market_stocks():
        """T-3610: the NSE stock list (symbol + company name) of the day's Kite NSE instrument list, for the Charts and
        Market insight search (was the broker's ticker scanner universe). ``day`` is the list's own session day."""
        from market_data.instrument_master import stock_list
        items = stock_list(await data.kite.instruments("NSE"))
        listed = (getattr(data.kite, "instruments_list", None) or {}).get("NSE") or {}
        return {"items": items, "count": len(items), "day": listed.get("day"), "provider": "KITE"}

    @app.get("/api/market/quotes")
    async def market_quotes(symbols: list[str] = Query(min_length=1, max_length=50)):
        """Shared bounded NSE quote batch; account data and option quotes use their dedicated routes (T-287).
        T-1148: answered from the engine's Kite WebSocket for every instrument it holds (``feeds``: KITE_WEBSOCKET, each
        body's ``stream`` block says LIVE or "last trade HH:MM"); Kite REST only for the rest, in the background
        (``pending``: still being fetched, ask again). Body shape per instrument: Kite /quote."""
        if len(symbols) > 50 or any(not re.fullmatch(r"NSE:[A-Z0-9 &._-]{1,60}", symbol) for symbol in symbols):
            raise KiteError("Quotes accept at most 50 NSE instruments", "INVALID")
        result = await data.quotes(symbols)
        return {**result, "provider": "KITE", "mode": "MONITOR_ONLY"}

    @app.get("/api/market/historical/{instrument_token}/{interval}")
    async def market_historical(instrument_token: int, interval: str,
                                from_: str = Query(alias="from", min_length=19, max_length=19),
                                to: str = Query(min_length=19, max_length=19), oi: bool = False,
                                recheck: bool = False, close_reread: bool = False, continuous: bool = False):
        """Bounded historical candles through the shared, rate-limited Kite client (T-287); held days are served from
        the T-1520 day-piece cache, identical concurrent misses share one Kite call (counters on /health).
        T-2636 ``recheck=true``: the range is read fresh from Kite once per token, interval and trading session; the
        body's ``readjusted`` says Kite re-adjusted the history (the token's held days were dropped).
        T-3186 ``close_reread=true``: the settled read of the newest day candles, after the morning login and before the
        pre-open; a corrected close keeps every held bar (``HistoryDays.reread_close``).
        T-3393 ``continuous=true``: Kite's continuous futures DAY candles for a live future's token (its expired
        contracts stitched by Kite), never from or into the held days; the body is labelled KITE_CONTINUOUS with the
        roll basis and the docs source (shared.contracts.kite_history.continuous_label)."""
        from market_data.kite import READ, SERVED
        served: list[str] = []
        SERVED.set(served)      # owner decision D2: the account ids whose keys made this read's Kite calls
        read: dict = {}
        READ.set(read)          # owner review brief: the answer says what this read cost (kite.read_cost)
        try:
            body = await _history_body(instrument_token, interval, from_, to, oi, recheck, close_reread, continuous)
        except KiteError as exc:
            exc.read = kite_read_cost(read)
            raise
        if isinstance(body, Response):
            return body
        body["read"] = kite_read_cost(read)
        # T-2273 (the busiest read: 45,806 a day): returned as a dict, FastAPI walked every candle value through
        # jsonable_encoder on the event loop before encoding it (375 bars ~1.1 ms, 7,500 bars ~24 ms; json.dumps
        # ~5x less). Candles are Kite JSON values (str / number), so they are encoded directly, same body.
        body.update(provider="KITE", mode="MONITOR_ONLY")
        if served:
            body["kite_accounts"] = sorted(set(served))
        return Response(json.dumps(body,
                                   separators=(",", ":")), media_type="application/json")

    async def _history_body(instrument_token: int, interval: str, from_: str, to: str, oi: bool, recheck: bool,
                            close_reread: bool, continuous: bool):
        from datetime import datetime
        if interval not in {"minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day"}:
            raise KiteError("Unsupported historical interval", "INVALID")
        try:
            start, end = datetime.fromisoformat(from_), datetime.fromisoformat(to)
        except ValueError as exc:
            raise KiteError("Historical range must use YYYY-MM-DD HH:MM:SS", "INVALID") from exc
        if start > end:
            raise KiteError("Historical range start must not follow end", "INVALID")
        if continuous:
            from shared.contracts.kite_history import CONTINUOUS_INTERVALS, continuous_label
            if interval not in CONTINUOUS_INTERVALS or recheck or close_reread:
                raise KiteError("Continuous history is day candles only, without recheck or close re-read", "INVALID")
            from market_data import kite_switches
            if await kite_switches.off("continuous"):   # T-3418: the owner switched this reader off
                return kite_switches.switched_off_answer()
            body = {"candles": await data.kite.historical_continuous(instrument_token, start, end),
                    **continuous_label(instrument_token)}
        elif recheck or close_reread:
            candles, readjusted = await data.kite.historical_read(instrument_token, interval, start, end, oi=oi,
                                                                  recheck=recheck, close_reread=close_reread)
            body = {"candles": candles, "readjusted": readjusted}
        else:
            body = {"candles": await data.kite.historical(instrument_token, interval, start, end, oi=oi)}
        return body

    @app.get("/api/market/recorded")
    async def market_recorded(symbol: str = Query(min_length=1, max_length=40),
                              from_: str = Query(alias="from", min_length=19, max_length=19),
                              to: str = Query(min_length=19, max_length=19),
                              interval: str | None = Query(default=None, pattern="^(minute|5minute|day)$")):
        """T-3109: the bars of one NSE stock or index that this service has ALREADY recorded in [from, to] IST, per
        interval: the held day pieces and the stored instrument master only, with NO Kite call. A News story's price
        reaction reads it; a stock with nothing held answers empty lists, labelled RECORDED, never a fetched bar.
        T-4119 ``interval``: only that interval's bars (the News page's Drishti view reads day closes of the whole traded
        universe; a month of minute bars per name is not sent for it). Omitted: all three, as before."""
        from datetime import datetime
        from shared.contracts.kite_names import index_root, index_spot_name, INDEX_EXCHANGE
        try:
            start, end = datetime.fromisoformat(from_), datetime.fromisoformat(to)
        except ValueError as exc:
            raise KiteError("Recorded range must use YYYY-MM-DD HH:MM:SS", "INVALID") from exc
        if start > end:
            raise KiteError("Recorded range start must not follow end", "INVALID")
        root = index_root(symbol)
        name, exchange = (index_spot_name(root), INDEX_EXCHANGE.get(root, "NSE")) if root else (symbol.strip().upper(), "NSE")
        master, cache = await asyncio.to_thread(_stored_master), getattr(data.kite, "candle_cache", None)
        rows = await asyncio.to_thread(master.as_of, exchange, end.date(), name) if master is not None else []
        rows = rows or (await asyncio.to_thread(master.as_of, exchange, start.date(), name) if master is not None else [])
        if not rows and master is not None:   # T-3792: the list stored before today
            rows = await asyncio.to_thread(master.latest, exchange, name, end.date())
        token = rows[0]["instrument_token"] if rows else None
        bars = {iv: (await cache.held(token, iv, start, end, False) if token and cache is not None else [])
                for iv in ((interval,) if interval else ("minute", "5minute", "day"))}
        # T-3792: the reader tells "the instrument list is not loaded yet" (a fresh service with no stored list: retry
        # later) apart from "nothing is recorded" and from a failed read
        state = "NOT_LOADED" if master is None else "NOT_LISTED" if token is None else "RECORDED"
        return {"symbol": name, "token": token, "bars": bars, "provider": "RECORDED", "kite_calls": 0, "state": state,
                "reason": {"NOT_LOADED": "market-data has no instrument list stored yet (it keeps one from its first "
                                         "list read of a session)",
                           "NOT_LISTED": f"{name} is not in market-data's stored {exchange} instrument list"}.get(state)}

    def _stored_master():
        """T-3792: the instrument master, opened from its stored file when this process has not folded a list yet. After
        every restart ``data.kite._master`` stays None until the first instruments(exchange) call, so the recorded read
        found no token and answered empty lists. The stored file is a disk read (NO Kite call); no file: None."""
        master = getattr(data.kite, "_master", None)
        if master is not None:
            return master
        from market_data.instrument_master import MASTER_FILE, InstrumentMaster
        cache_dir = getattr(data.kite, "cache_dir", None)
        path = Path(cache_dir) / MASTER_FILE if cache_dir is not None else None
        if path is None or not path.is_file():
            return None
        if getattr(data.kite, "_master", None) is None:   # the list's own fold may have set it meanwhile
            data.kite._master = InstrumentMaster(path)
        return data.kite._master

    @app.get("/api/market/option-chain-symbols")
    async def option_chain_symbols():
        """T-1566: the underlyings this service builds an option chain for (config/instruments.yaml rows with an
        option_root); any other symbol is answered 400 "Unknown symbol", so callers ask only for these."""
        return {"symbols": sorted(data.symbols), "provider": KITE}

    @app.get("/api/market/option-chain/{symbol}")
    async def option_chain(symbol: str, expiry: str | None = None):
        chain = await sources.option_chain(symbol, expiry)
        return {k: v for k, v in chain.items() if not k.startswith("_")}

    @app.get("/api/market/option-quote/{tradingsymbol}")
    async def option_quote(tradingsymbol: str):
        """T-526: one NFO option contract quoted from Kite (read-only /quote), leg fields as in the option chain.
        400 for a symbol that is not an unexpired NFO option."""
        return await data.option_quote(tradingsymbol)

    @app.get("/api/market/option-quotes")
    async def option_quotes(ts: str = Query(default="", max_length=4096),
                            max_wait_ms: int | None = Query(default=None, ge=0, le=2000)):
        """T-526 batching: ?ts=A,B,C (at most 100) in ONE Kite /quote call; per-symbol bodies as the single route.
        Unknown, non-option or expired symbols are listed in `invalid` and never sent to Kite.
        T-2893 ``max_wait_ms``: a reader nothing waits on (the strike probe) is answered within this, its contracts
        listed `pending` while the one Kite fetch runs; without it a first sight waits up to OPTION_QUOTE_WAIT."""
        symbols = [s for s in (part.strip() for part in ts.split(",")) if s]
        if not symbols:
            raise KiteError("ts is required: comma-separated NFO option tradingsymbols", "INVALID")
        if max_wait_ms is None:
            return await data.option_quotes(symbols)
        return await data.option_quotes(symbols, wait=max_wait_ms / 1000)

    @app.get("/api/instruments/{symbol}")
    async def instrument_facts(symbol: str):
        """Lot size, strike step, tick size and expiries from Kite (R-068 source of truth)."""
        return await sources.instrument_facts(symbol)

    @app.get("/api/oi/analytics/{symbol}")
    async def oi_analytics(symbol: str):
        try:
            result = await sources.oi_analytics(symbol)
        except KiteError as exc:
            # T-1086: out of session with no live Kite read, the last recorded session's chain says where the money
            # was (ATM strike, OI per strike), labelled KITE_LAST_SESSION; every other figure stays unknown (null)
            fallback = None if market_session()["is_market_open"] else await asyncio.to_thread(
                store.previous_chain_oi, symbol, datetime.now(IST).date().isoformat())
            if not fallback:
                raise
            return {"symbol": symbol.upper(), "spot_price": None, "atm_strike": fallback["atm_strike"], "pcr": None,
                    "pcr_atm_5": None, "max_pain": None, "walls": {}, "pressure": {}, "straddle": {}, "timeline": [],
                    "strike_comparison": [], "expiry": fallback.get("expiry"), "source": SOURCE_LAST_SESSION,
                    "provider": KITE, "timestamp": fallback["timestamp"], "oi_change_status": None,
                    "last_session": fallback, "live_error": str(exc)[:200],
                    "basis": "last recorded session's option chain (market closed, no live Kite read)"}
        day = (result.get("timestamp") or datetime.now(IST).isoformat())[:10]
        # T-2842 (perf probe 5 Nov: /api/oi/analytics over its 500 ms budget): the three snapshot-store reads below were
        # awaited one after another, each its own trip through the shared worker-thread pool (busy with the signal
        # models in session); they are independent reads of the WAL database, so they now run together.
        # One expiry: the chain this payload shows (the recorder keeps the two nearest; mixing them zigzagged).
        # T-2424: the gaps are the minutes the recorder did not capture, labelled (the chart shows the note).
        result["timeline"], result["timeline_gaps"], previous = await asyncio.gather(
            asyncio.to_thread(store.timeline, symbol, day, result.get("expiry")),
            asyncio.to_thread(store.gaps, day),
            asyncio.to_thread(store.previous_chain_oi, symbol, datetime.now(IST).date().isoformat(),
                              result.get("expiry")))
        result["timeline_status"] = gap_note(result["timeline_gaps"])
        if previous:
            result["last_session"] = previous
        return result

    @app.get("/api/snapshots/status")
    async def snapshot_status(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """What the T-164 recorder has stored for a day, and its last error."""
        day = date or datetime.now(IST).date().isoformat()
        return {**await asyncio.to_thread(store.summary, day), "recording": record,
                "last_minute": recorder.last_minute, "last_error": recorder.last_error,
                "missed_minutes": [m for m in recorder.missed if m.startswith(day)],
                "gaps": await asyncio.to_thread(store.gaps, day),
                "session": market_session()["session_state"]}

    @app.get("/api/snapshots/atm-iv-history")
    async def atm_iv_history(symbol: str = Query(..., pattern=r"^[A-Za-z0-9][A-Za-z0-9&_-]{0,29}$"),
                             before: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """T-2982: the recorded ATM IV of each session before ``before`` (the ideas option guide's IV percentile).
        Read-only, from this service's own snapshot store; no Kite read."""
        rows = await asyncio.to_thread(store.atm_iv_history, symbol, before)
        return {"symbol": symbol.upper(), "before": before,
                "basis": "last recorded snapshot of each session, ATM strike, CE and PE IV averaged, nearest expiry",
                "days": [{"day": d, "atm_iv": v} for d, v in rows]}

    @app.get("/api/snapshots/chain-facts")
    async def chain_facts(symbol: str = Query(..., pattern=r"^[A-Za-z0-9][A-Za-z0-9&_-]{0,29}$"),
                          at: str = Query(..., min_length=19, max_length=40)):
        """T-3651: the option-chain facts of ``symbol`` known before ``at`` (market_data/chain_facts.py), for the second
        opinion on an alert. Read-only, from this service's own snapshot store; no Kite read. Missing facts are UNKNOWN."""
        from market_data import chain_facts as cf
        try:
            when = datetime.fromisoformat(at)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO time") from exc
        if when.tzinfo is None:
            raise HTTPException(status_code=422, detail="at needs its offset")

        def read() -> dict:
            with store.connect() as conn:
                return cf.facts(conn, symbol, when)
        return await asyncio.to_thread(read)

    @app.get("/api/option-chart/active-strikes/{symbol}")
    async def active_strikes(symbol: str):
        return await sources.active_strikes(symbol)

    @app.get("/api/option-chart/candles/{symbol}")
    async def option_candles(symbol: str, option_type: str = "CE", strike: float | None = None,
                             interval: str = Query("5minute", pattern="^(minute|3minute|5minute|15minute|30minute|60minute)$")):
        return await sources.option_candles(symbol, strike, option_type, interval)

    async def provider_status() -> dict:
        """Kite session state: /api/provider/status (the Orchestrator) and the older /api/fyers/status alias the web
        client's Insight relay still allows (T-1165: the alias goes with that relay entry)."""
        api_key, token = _session()
        valid = None
        if api_key and token:
            try:
                await data.indices()
                valid = True
            except KiteError as exc:
                valid = False if exc.status == "TOKEN_EXPIRED" else None
        return {"provider": "KITE", "is_configured": bool(api_key), "has_token": bool(token),
                "token_valid": valid, "has_secret": None, "last_error": data.kite.last_error,
                "note": "Kite is this Insight's data source (T-143); log in from Settings"}

    @app.get("/api/fyers/status")
    async def fyers_status():
        return await provider_status()

    @app.get("/api/provider/status")
    async def kite_status():
        return await provider_status()

    from market_data import account_api
    account_api.install(app, data)            # T-1554 / T-1555: account reads + Kite permission probe (gateway)
    from market_data import order_margin
    order_margin.install(app, data)           # T-2518: Kite's margin calculation (one lot; calculation only, never an order)
    from market_data import kite_charges
    kite_charges.install(app, data)           # T-3393: Kite's contract-note charges of today's fills vs the modelled ones
    from market_data import basket_margin
    basket_margin.install(app, data)          # T-3393: Kite's basket margin of a hedge / spread (a calculation)
    from market_data import kite_api_probe
    kite_api_probe.install(app, data)         # T-3418: the owner's Kite API list Test button (one read-only call)
    from market_data import signals_api
    signals_api.install(app, data, store)    # confluence, decision, smart-money, atm-signals, smart-oi, buildup-lab, price-vs-oi

    @app.get("/api/market/option-context/{symbol}")
    async def option_context(symbol: str):
        """T-1955: the decisions market-context read of one underlying in ONE request: the served chain, the OI
        analytics derived from that same chain, the confluence (range 2) and the symbol's index row.

        Live 26-30 Oct: /api/oi/analytics p95 1.2-3.8 s in session. decisions read the analytics, the option chain, the
        confluence and the whole index list of a symbol as four concurrent requests; each served the chain again and
        the analytics read also summed the day's OI timeline and the previous session from the snapshot store, figures
        the market context never uses. Here the chain is served once and the analytics come from it; no timeline or
        previous-session read. A chain that cannot be served answers like the chain route (KiteError -> its HTTP
        status); a confluence or index row that cannot be had is null with its reason (as the separate reads were).
        T-2915 (perf probe 5 Nov: option-context over its 500 ms read budget): the three parts were read one after
        another, so the answer took the SUM of the chain, the confluence model and the index list; they are independent
        reads, so they now run together and the answer takes the slowest one."""
        async def confluence():
            try:
                return signals_api.confluence_payload(await app.state.signal_model(symbol, 2),
                                                      app.state.signal_cfg, 2), None
            except Exception as exc:  # noqa: BLE001 - reported as confluence_error (the separate read was a missing block)
                return None, f"{type(exc).__name__}: {exc}"[:200]

        async def index_row():
            try:
                return next((r for r in (await sources.indices()).get("indices", [])
                             if isinstance(r, dict) and r.get("symbol") == symbol.strip().upper()), None), None
            except KiteError as exc:
                return None, f"{type(exc).__name__}: {exc}"[:200]

        conf_task, index_task = asyncio.ensure_future(confluence()), asyncio.ensure_future(index_row())
        try:
            chain, analytics = await sources.chain_and_analytics(symbol)
        except BaseException:
            for task in (conf_task, index_task):
                task.cancel()
            raise
        (conf, conf_error), (index, index_error) = await asyncio.gather(conf_task, index_task)
        return {"symbol": symbol.strip().upper(), "provider": KITE,
                "chain": {k: v for k, v in chain.items() if not k.startswith("_")}, "analytics": analytics,
                "confluence": conf, "confluence_error": conf_error, "index": index, "index_error": index_error}

    return app


def _session() -> tuple[str | None, str | None]:
    """T-3391: (api_key, token) of the key that runs market data now: the first logged-in key (the book's, else a
    tracked one; shared.contracts.kite_session.key_order). One account: the primary session, as before."""
    rows = logged_in_keys(reader=read_session_credentials)
    return (rows[0][1], rows[0][2]) if rows else (None, None)


def key_counters(kite) -> dict:
    """T-3408: per account key, what this market-data process saw since its start: logged in or not, the Kite calls it
    sent on that key, the reads that moved away from it to another key (its session ended; committee review 13 Nov 2026:
    never because it was busy or answered 429) and every HTTP 429 it answered. Ids only."""
    from shared.contracts.kite_session import ACCOUNTS
    logged = {row[0] for row in logged_in_keys(reader=read_session_credentials)}
    calls = getattr(kite, "calls_by_account", {}) or {}
    moved = getattr(kite, "spills_by_account", {}) or {}
    limited = getattr(kite, "rate_limited_by_account", {}) or {}
    placed = getattr(kite, "read_spread_by_account", {}) or {}
    took = getattr(kite, "took_over_by_account", {}) or {}
    # owner decision 19 Nov 2026 (T-3857): reads the free-budget choice placed on the key, reads it took over after the
    # other key's 429
    return {a.id: {"logged_in": a.id in logged, "calls_since_start": calls.get(a.id, 0),
                   "moved_away": dict(moved.get(a.id) or {"session_ended": 0}),
                   "http_429": limited.get(a.id, 0), "spread_reads": placed.get(a.id, 0),
                   "took_over_429": took.get(a.id, 0)} for a in ACCOUNTS}


def kite_keys_status(kite, usage: dict | None = None) -> dict:
    """T-3391: each registered Kite account's key as market data uses it: logged in or not, its role, the calls it took
    and the reads that moved between keys. A key not logged in is said so: its share of the request budget is missing
    and every read runs on the other key. Ids and labels only. T-3408: ``use`` is the key's own request use per class
    (requests in the last minute against Kite's limit per minute) from ``usage`` (kite_limiter.usage_by_key)."""
    from shared.contracts.kite_session import ACCOUNTS
    use = {r.get("account"): r.get("families") for r in ((usage or {}).get("keys") or []) if isinstance(r, dict)}
    order = [row[0] for row in logged_in_keys(reader=read_session_credentials)]   # the book's key first
    logged = set(order)
    calls = getattr(kite, "calls_by_account", {}) or {}
    counters = key_counters(kite)
    rows = [{"account": a.id, "label": a.label, "role": a.role, "logged_in": a.id in logged,
             "calls": calls.get(a.id, 0), "moved_away": counters[a.id]["moved_away"],
             "http_429": counters[a.id]["http_429"], "spread_reads": counters[a.id]["spread_reads"],
             "took_over_429": counters[a.id]["took_over_429"], "use": use.get(a.id),
             "note": None if a.id in logged else
             (f"{a.label} is not logged in: its share of the Kite request budget is missing"
              + (", every read runs on the other key" if logged else ""))} for a in ACCOUNTS]
    spread = getattr(kite, "bulk_spread", None) or {}
    reads = getattr(kite, "read_spread", None) or {}
    return {"accounts": rows, "running_on": next((r["label"] for r in rows if order and r["account"] == order[0]), None),
            "moved_reads": dict(getattr(kite, "spills", {}) or {}),
            # owner decision D2: bulk history reads handed to each key in turn, and the keys out of the turn after a 429
            "bulk_history_spread": {"enabled": bool(spread.get("enabled")),
                                    "reads_by_account": dict(getattr(kite, "bulk_spread_by_account", {}) or {}),
                                    "benched": sorted(getattr(kite, "_bulk_benched", {}) or {})},
            # owner decision 19 Nov 2026 (T-3857): quote and urgent / normal history reads go on the key with the most
            # free budget in their family
            "read_spread": {"enabled": bool(reads.get("enabled")), "families": list(reads.get("families") or ()),
                            "reads_by_account": dict(getattr(kite, "read_spread_by_account", {}) or {}),
                            "took_over_429_by_account": dict(getattr(kite, "took_over_by_account", {}) or {})}}


def kite_reset_day(now=None) -> str:
    """The Kite token day: access tokens are reset at 06:00 IST, so a check before that says nothing after it (the one
    rule: shared.contracts.kite_session.token_day, T-2509)."""
    from datetime import datetime
    from shared.contracts.kite_session import token_day
    return token_day(now or datetime.now(IST))


FLUSH_SAFE_AFTER_IST = (7, 35)   # T-826: Kite's morning token flush ends ~07:30 IST (Kite Connect forum staff:
# https://kite.trade/forum/discussion/13884 and /4108, read 16 Oct 2026; the API docs only state the 06:00 expiry).


def login_timing(saved_at, now=None) -> dict:
    """T-826: was today's Kite session saved inside the morning flush window? ``saved_at`` = the session file's
    modification time (the login writes it; no credential is read). A login before 07:35 IST today may be wiped by
    Kite's flush (16 Oct: a 06:12 login was rejected by ~06:45), which leaves every option quote unavailable."""
    from datetime import datetime, time as dtime
    now = (now or datetime.now(IST)).astimezone(IST)
    if saved_at is None:
        return {"saved_at": None, "in_flush_window": None, "detail": "session save time unknown"}
    saved = saved_at.astimezone(IST)
    safe = dtime(*FLUSH_SAFE_AFTER_IST)
    early = saved.date() == now.date() and saved.time() < safe
    detail = (f"Kite login saved at {saved:%H:%M} IST, before {safe:%H:%M}: Kite's morning token flush (until ~07:30) can "
              f"invalidate it; log in again after {safe:%H:%M}") if early else f"Kite login saved at {saved:%Y-%m-%d %H:%M} IST"
    return {"saved_at": saved.isoformat(timespec="seconds"), "in_flush_window": early, "detail": detail}


def session_saved_at():
    """When the current Kite session was created: the ZERODHA_LOGIN_AT line the server writes with it (T-839), or None.
    16 Oct: the file's mtime moved on every server restart (10:09 for a 07:39 login), so it is not used. Only that one
    line is parsed; nothing else of the file is returned."""
    from datetime import datetime
    try:
        lines = active_session_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith("ZERODHA_LOGIN_AT="):
            try:
                moment = datetime.fromisoformat(line.split("=", 1)[1].strip().replace("Z", "+00:00"))
            except ValueError:
                return None
            return moment if moment.tzinfo else None
    return None


def kite_logged_in_today(now=None) -> bool:
    """T-2764: a Kite session exists for the current token day: a stored token, and its login (ZERODHA_LOGIN_AT) not
    from before today's 06:00 IST reset. Unknown login time = True (the Kite call itself then decides). No credential
    is returned or logged."""
    api_key, token = _session()
    if not (api_key and token):
        return False
    saved = session_saved_at()
    return saved is None or kite_reset_day(saved.astimezone(IST)) == kite_reset_day(now)


def kite_token_state(kite, has_token: bool) -> tuple[str, str]:
    """(state, detail) from the last Kite call: NOT_LOGGED_IN, EXPIRED (403 TokenException), UNREACHABLE (the call
    failed before Kite judged the token), VALID (Kite accepted it since today's 06:00 IST reset) or UNVERIFIED."""
    from datetime import datetime
    if not has_token:
        return "NOT_LOGGED_IN", "No Kite access token stored: log in from Settings"
    error = getattr(kite, "last_error", None) or ""
    if error.startswith("Kite session expired"):
        return "EXPIRED", "Kite rejected the access token (HTTP 403 TokenException): log in again from Settings"
    if error:
        return "UNREACHABLE", f"Last Kite call failed before the token could be checked: {error}"
    ok_at = getattr(kite, "last_ok_at", None)
    if ok_at and kite_reset_day(datetime.fromtimestamp(ok_at, IST)) == kite_reset_day():
        checked = datetime.fromtimestamp(ok_at, IST).isoformat(timespec="seconds")
        return "VALID", f"Kite accepted the access token on the last call ({checked})"
    return "UNVERIFIED", "Token stored but no Kite call has checked it since today's 06:00 IST reset"
