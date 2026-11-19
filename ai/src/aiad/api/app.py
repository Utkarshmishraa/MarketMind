"""Localhost API skeleton. Loopback-only, session token required, Host/Origin validated.

Localhost binding alone does not stop malicious websites, so every request is checked.
"""
from __future__ import annotations

import hmac
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from aiad.api.jobs import DEFAULT_DEADLINE_SECONDS, MAX_ANSWER_WAIT_SECONDS, JobManager, answer_budget
from aiad.api import channel_routes, knowledge_routes, model_rounds_routes, pullback_routes, second_opinion_routes
from aiad.api.sse import stream_sync_events
from aiad.core.doctor import run_doctor
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
from aiad.intelligence import request_log
from aiad.intelligence.connectors.core import ConnectorError, CoreConnector
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.knowledge import store as knowledge
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import discover
from aiad.security import clients as client_registry
from aiad.security.clients import verify as verify_client
from aiad.security.redact import redact
from aiad.storage import runtime_settings
from aiad.storage.db import connect, default_data_dir, migrate
from aiad.storage.observations import summary

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_SERVICE_HOST = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


def service_hosts() -> frozenset[str]:
    """T-795 (owner 15 Oct): in Docker, core reaches ai on the private compose network by its service name. Only the
    bearer-token SERVICE routes accept that one name (AIAD_SERVICE_HOST, a single DNS label such as 'aiad'); the
    browser-session routes stay loopback-only. Unset or malformed = loopback only (the default)."""
    name = os.environ.get("AIAD_SERVICE_HOST", "").strip().lower()
    return frozenset({name}) if _SERVICE_HOST.match(name) and name not in {"localhost"} else frozenset()


def _hostname(host_header: str) -> str:
    if host_header.startswith("["):  # IPv6 literal, optionally followed by :port
        return host_header.split("]", 1)[0] + "]"
    return host_header.split(":", 1)[0]


def _news_unreadable(exc: Exception) -> str:
    """The reason of a news read whose store did not answer; the store logs SQLite's own words (T-4161)."""
    from aiad.news import store as news_store
    return news_store.unreadable(exc)


class NewsExtractRequest(BaseModel):
    """One filing's text for aiad.news.extract (core's company research intake sends it; the text is never stored)."""
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=1, max_length=400_000)
    title: str = Field(default="", max_length=400)
    url: str = Field(default="", max_length=2000)
    symbol: str = Field(default="", max_length=40)
    kind: str = Field(default="AUTO", pattern=r"^(AUTO|ORDER|RESULTS)$")
    published_at: str | None = Field(default=None, max_length=40)
    trailing_revenue_cr: float | None = Field(default=None, gt=0)


class AskMarketMindRequest(BaseModel):
    """T-2450 Ask MarketMind: the question, MarketMind's facts (computed by core with no AI), an optional subject and the
    conversation to continue (kept in ai's database, never in the browser)."""
    question: str = Field(min_length=3, max_length=500)
    facts: dict = Field(default_factory=dict)
    symbol: str | None = Field(default=None, max_length=30, pattern=r"^[A-Za-z0-9&_.-]+$")
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


ASK_WAIT_SECONDS = 110.0      # under the web write proxy's 120 s; a slower answer says so instead of hanging


class NewsWatchKept(BaseModel):
    """T-4079: a part of the watch list the broker could not read this time and kept from an earlier read."""
    part: Literal["holdings", "positions", "ideas"]
    as_of: datetime


class NewsWatchRequest(BaseModel):
    symbols: list[str] = Field(max_length=500)
    kept: list[NewsWatchKept] = Field(default_factory=list, max_length=3)


class ModelWarmRequest(BaseModel):
    """T-1271: core's market-calendar answer for today (core/shared/session.py), sent by the server's Start AI relay.
    trading_day None = core's calendar does not cover the day (fail closed: not a session). G9: session_until = the end
    'HH:MM' IST of today's session window (kept as the keep-alive end); a trading day without it keeps the end the
    host watchdog already told today (aiad.core.warm.set_session_until)."""
    session_day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    trading_day: bool | None = None
    session_until: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
CLIENT_REQUESTS_PER_MINUTE = 60
MAX_REQUEST_BYTES = 256 * 1024


def create_app(
    token: str,
    allowed_origins: frozenset[str] = frozenset(),
    db_path: Path | None = None,
    core_url: str | None = None,
    core_transport=None,
    model_warmer=None,
) -> FastAPI:
    database = db_path or default_data_dir() / "aiad.sqlite3"
    inference = threading.Lock()  # one expensive local inference at a time (resource safety)
    jobs = JobManager(inference)
    hits: dict[str, deque[float]] = defaultdict(deque)  # per-client request times for rate limiting

    def open_db(any_thread: bool = False):
        conn = connect(database, any_thread=any_thread)
        migrate(conn)
        return conn

    app = FastAPI(title="MarketMind AI", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)

    def guard(request: Request, x_aiad_token: str | None = Header(default=None)) -> None:
        # browser-session routes: loopback only (T-1225 retired the ai-web page container that reached them by name)
        if _hostname(request.headers.get("host", "")) not in ALLOWED_HOSTS:
            raise HTTPException(status_code=403, detail="host not allowed")
        origin = request.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            raise HTTPException(status_code=403, detail="origin not allowed")
        if not x_aiad_token or not hmac.compare_digest(x_aiad_token, token):
            raise HTTPException(status_code=401, detail="missing or invalid session token")

    @app.get("/v1/health", dependencies=[Depends(guard)])
    def health() -> dict:
        report = run_doctor()
        return {"ok": report.healthy, "warnings": [redact(w) for w in report.warnings]}

    @app.get("/v1/hardware", dependencies=[Depends(guard)])
    def hardware() -> dict:
        return snapshot().model_dump(mode="json")

    @app.get("/v1/evidence", dependencies=[Depends(guard)])
    def evidence() -> dict:
        conn = open_db()
        try:
            return {"rows": summary(conn)}
        finally:
            conn.close()

    # ---- service clients (for example core): bearer tokens, separate from the browser session ----

    service_names = service_hosts()

    def client_guard(request: Request, authorization: str | None = Header(default=None)) -> str:
        if _hostname(request.headers.get("host", "")) not in ALLOWED_HOSTS | service_names:
            raise HTTPException(status_code=403, detail="host not allowed")
        if request.headers.get("origin") is not None:
            raise HTTPException(status_code=403, detail="service endpoints are not for browsers")
        scheme, _, token = (authorization or "").partition(" ")
        conn = open_db()
        try:
            name = verify_client(conn, token if scheme.lower() == "bearer" else None, "intelligence")
        finally:
            conn.close()
        if name is None:
            raise HTTPException(status_code=401, detail="missing, invalid or revoked client token")
        # T-4217 (live 19 Nov 2026, 16:05 release: the broker's News and AI page reads were refused 429 for 15 minutes):
        # the broker, ideas, trades and jobs services all send the ONE client token `mia`, and the budget was counted
        # per token, so the four services' start-up reads and the verifiers' page reads shared 60 a minute. The budget
        # is per caller: the token AND the service address the call came from (each compose service has its own).
        now = time.monotonic()
        caller = f"{name}@{request.client.host if request.client else '?'}"
        window = hits[caller]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= CLIENT_REQUESTS_PER_MINUTE:
            retry = max(1, int(60.0 - (now - window[0])) + 1)
            raise HTTPException(status_code=429, detail="rate limit exceeded; slow down", headers={"Retry-After": str(retry)})
        window.append(now)
        return name

    def require_capability(client: str, capability: str) -> None:
        """T-128: a client with a capability allow-list may only use those capabilities (no list = all)."""
        conn = open_db()
        try:
            allowed = client_registry.allowed_capabilities(conn, client)
        finally:
            conn.close()
        if not client_registry.capability_allowed(allowed, capability):
            raise HTTPException(status_code=403, detail=f"capability {capability} is not granted to client {client}")

    def submit_job(req: IntelligenceRequest, client: str, on_result=None) -> str:
        require_capability(client, f"{req.domain}/{req.task}")
        try:
            deadline = float(req.constraints.get("deadline_seconds", DEFAULT_DEADLINE_SECONDS))
        except (TypeError, ValueError):
            deadline = DEFAULT_DEADLINE_SECONDS
        # T-2451: a caller's time budget bounds the queue wait and every model attempt (one timeout chain)
        budget = answer_budget(req.constraints)
        run_kw: dict = {}
        if budget is not None:
            deadline = min(deadline, budget)
            run_kw["deadline"] = time.monotonic() + budget

        priority = str(req.constraints.get("priority", "normal")).lower()

        def work(cancel: threading.Event) -> dict:
            conn = open_db()
            row = request_log.start(conn, client, req, priority)
            try:
                result = run_intelligence(req, conn, cancelled=cancel.is_set, **run_kw).model_dump(mode="json")
                request_log.finish(conn, row, result)
                if on_result is not None:
                    on_result(conn, result)
                return result
            except Exception:
                request_log.finish(conn, row, None, "the analysis failed unexpectedly")
                raise
            finally:
                conn.close()

        try:
            return jobs.submit(client, work, deadline, priority=priority)
        except OverflowError as exc:
            raise HTTPException(status_code=429, detail="too many jobs are queued") from exc

    pullback_routes.register(app, client_guard=client_guard, require_capability=require_capability, open_db=open_db,
                             submit_job=submit_job)
    second_opinion_routes.register(app, client_guard=client_guard, require_capability=require_capability,
                                   state_dir=lambda: database.parent / "second_opinion")
    model_rounds_routes.register(app, client_guard=client_guard)   # T-3650: the AI page's training rounds (read-only)
    channel_routes.register(app, client_guard=client_guard, require_capability=require_capability)   # T-4238: the channel watch's reads

    def job_view(job) -> dict:
        view: dict = {"job_id": job.job_id, "status": job.status}
        if job.result is not None:
            view["result"] = job.result
        if job.error:
            view["error"] = job.error
        return view

    def check_size(request: Request) -> None:
        try:
            declared = int(request.headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > MAX_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="request too large")

    @app.post("/v1/intelligence/jobs", status_code=202)
    def create_job(req: IntelligenceRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        check_size(request)
        return {"job_id": submit_job(req, client), "status": "queued"}

    @app.get("/v1/intelligence/jobs/{job_id}")
    def get_job(job_id: str, client: str = Depends(client_guard)) -> dict:
        job = jobs.get(job_id, client)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job_view(job)

    @app.delete("/v1/intelligence/jobs/{job_id}")
    def cancel_job(job_id: str, client: str = Depends(client_guard)) -> dict:
        return {"cancelled": jobs.cancel(job_id, client)}

    @app.post("/v1/ask")
    def ask_marketmind(body: AskMarketMindRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        """T-2450 Ask MarketMind: core's facts in, the answer's checked sentences out (each passed the wording guard and
        the figure check), with library sources and the provider label. Runs as one high-priority job behind the
        single-inference lock (the same queue and request log as every analysis). Never an order, never advice."""
        from aiad.api.model_warm import ensure_warm
        from aiad.intelligence import ask
        from aiad.intelligence.contracts import IntelligenceResult

        check_size(request)
        require_capability(client, "market/answer_question")

        def run(req: IntelligenceRequest) -> IntelligenceResult:
            job_id = submit_job(req, client)
            deadline = time.monotonic() + ASK_WAIT_SECONDS
            while time.monotonic() < deadline:
                job = jobs.get(job_id, client)
                if job is not None and job.is_finished:
                    if job.result is not None:
                        return IntelligenceResult.model_validate(job.result)
                    break
                time.sleep(0.1)
            else:
                jobs.cancel(job_id, client)
            return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
                                      warnings=["the local AI did not answer in time; the facts above are complete"])

        ensure_warm(model_warmer)   # T-4254: a cold model is loaded first, not left to pass the Ask's deadline
        conn = open_db()
        try:
            return ask.answer(conn, client, body.question, body.facts, run=run, conversation_id=body.conversation_id,
                              symbol=body.symbol, search=knowledge.search_knowledge)
        finally:
            conn.close()

    @app.post("/v1/ask/stream")
    async def ask_marketmind_stream(body: AskMarketMindRequest, request: Request,
                                    client: str = Depends(client_guard)) -> StreamingResponse:
        """T-2458: the same Ask turn with the local model's reply streamed as server-sent events (start, sentence,
        done; ask.answer_stream). Each sentence is sent once it is complete and has passed its checks, with its
        code-derived citation; the provider label comes with the done event. Behind the one single-inference lock
        (a busy lock is a BUSY event: the caller uses POST /v1/ask, which queues). The local run goes through the one
        gate and observation record (core.local_run.run_task_stream); the request log row is written as for a job.
        When nothing can be streamed (cloud first, no local model now) the job's own function answers inside the lock
        already held. Never an order, never advice."""
        from aiad.api.model_warm import ensure_warm
        from aiad.intelligence import ask, runner
        from aiad.intelligence.contracts import IntelligenceResult

        check_size(request)
        require_capability(client, "market/answer_question")

        def make_events():
            conn = open_db(any_thread=True)   # stream_sync_events runs each step in a worker thread, one at a time

            def stream(req: IntelligenceRequest):
                row, final, model = None, None, None
                gen = runner.stream_desk(req, conn)
                try:
                    for kind, value in gen:
                        if kind == "inputs":
                            row = request_log.start(conn, client, req, "high")
                        elif kind == "model":
                            model = value
                        elif kind == "result":
                            final = value
                        yield kind, value
                finally:
                    gen.close()
                    if row is not None:
                        if final is not None:
                            request_log.finish(conn, row, final.model_dump(mode="json"))
                        else:   # stopped at a withheld sentence, or no local model (the job function answers)
                            request_log.finish(conn, row, {
                                "status": "unavailable", "usage": {},
                                "model_path": [{"model_id": model, "outcome": "fail", "location": "local"}] if model else [],
                                "warnings": ["the streamed answer stopped: a sentence failed its check" if model
                                             else "no local model to stream; answered without streaming"]})

            def run(req: IntelligenceRequest) -> IntelligenceResult:
                row = request_log.start(conn, client, req, "high")
                try:
                    result = run_intelligence(req, conn, deadline=time.monotonic() + ASK_WAIT_SECONDS)
                except Exception:
                    request_log.finish(conn, row, None, "the analysis failed unexpectedly")
                    raise
                request_log.finish(conn, row, result.model_dump(mode="json"))
                return result

            def events():
                try:
                    ensure_warm(model_warmer)   # T-4254: a cold model is loaded first, not left to pass the Ask's deadline
                    yield from ask.answer_stream(conn, client, body.question, body.facts, stream=stream, run=run,
                                                 conversation_id=body.conversation_id, symbol=body.symbol,
                                                 search=knowledge.search_knowledge)
                finally:
                    conn.close()

            return events()

        return StreamingResponse(stream_sync_events(request, inference, make_events),
                                 media_type="text/event-stream", headers=STREAM_HEADERS)

    # ---- knowledge (moved from core, T-104): hosts publish documents and search; ai owns the store ----

    knowledge_routes.register_service_routes(app, client_guard=client_guard, require_capability=require_capability,
                                             check_size=check_size, open_db=open_db, mia=lambda: mia())

    # ---- news (T-1158/T-1159): ai owns ingestion, dedup and the news store; hosts read with capability news/read ----

    @app.get("/v1/news")
    def news_page(region: str = "IN", large_only: bool = False, include_us_macro: bool = True, min_sources: int = 1,
                  offset: int = 0, limit: int = 18, window_hours: int = 72, linked_only: bool = False,
                  about: str = "", category: str = "", severity: str = "", official_only: bool = False,
                  source: str = "", sector: str = "", owner: bool = False, client: str = Depends(client_guard)) -> dict:
        """A page of stored stories (contract aiad.news.v1). Never fetches feeds itself: the news job is the writer.
        T-4067: ``owner`` (set by the broker from the web front door's owner mark) adds the owner-only sources' stories
        (BSE); without it they are not served, and the default is without it."""
        import sqlite3

        from aiad.news import contracts as news_contracts
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        offset, limit = max(0, offset), max(1, min(news_contracts.MAX_PAGE, limit))
        try:
            conn = news_store.connect()
            try:
                body = news_store.page(conn, region=region, large_only=large_only, include_us_macro=include_us_macro,
                                       min_sources=max(1, min(100, min_sources)), offset=offset, limit=limit,
                                       window_hours=window_hours, linked_only=linked_only, about=about,
                                       category=category[:40], severity=severity[:10], official_only=official_only,
                                       source=source[:80], sector=sector[:80], owner=owner)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_contracts.unavailable(_news_unreadable(exc), offset, limit)
        return news_contracts.NewsPage.model_validate(body).model_dump(mode="json")

    @app.get("/v1/news/symbols")
    def news_symbols(window_hours: int = 24, client: str = Depends(client_guard)) -> dict:
        """T-2778: how many stored stories name each NSE symbol in the last ``window_hours`` (the Desk's advisory
        "stock in play" label, read by the ideas service). Read-only; never fetches feeds."""
        import sqlite3

        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            conn = news_store.connect()
            try:
                return news_store.symbol_counts(conn, window_hours=window_hours)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"symbols": {}, "window_hours": window_hours, "as_of": None, "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/sources")
    def news_sources(client: str = Depends(client_guard)) -> dict:
        """T-3738: each feed's health (aiad.news.health.view: state, last good read, last error), for core's alert
        on an official source with no good read in session (ideas/alerts/news_sources.py). Read-only; never fetches."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import health as news_health
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        now = datetime.now(UTC)
        try:
            conn = news_store.connect()
            try:
                return {"as_of": now.isoformat(), "status": "OK", "sources": news_health.view(conn, now)}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"as_of": now.isoformat(), "status": "UNAVAILABLE", "sources": [],
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/filings")
    def news_filings(symbol: str, days: int = 30, client: str = Depends(client_guard)) -> dict:
        """The stored exchange filings that name ``symbol`` (link = the filing document), for core's company research
        intake (core/fundamentals/intake.py). Read-only; never fetches feeds."""
        import sqlite3

        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not symbol.strip() or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="symbol is required (at most 40 characters)")
        try:
            conn = news_store.connect()
            try:
                return news_extract.filings_for(conn, symbol, days=days)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"symbol": symbol.upper(), "days": days, "items": [], "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc)}

    @app.post("/v1/news/extract")
    def news_extract_route(body: NewsExtractRequest, client: str = Depends(client_guard)) -> dict:
        """Financial facts from one filing's text (aiad.news.extract): sanitised, schema-locked local model with the rule
        reader as fallback, every number checked against the text, stored in news_extractions. The jobs client's run
        grant (knowledge/intake). A model failure never fails the call: the rule reader's record is returned, labelled."""
        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "knowledge/intake")
        conn = news_store.connect(timeout=10.0)
        try:
            return news_extract.extract_document(conn, text=body.text, title=body.title, url=body.url,
                                                 symbol=body.symbol, kind=body.kind, published_at=body.published_at,
                                                 trailing_revenue_cr=body.trailing_revenue_cr)
        finally:
            conn.close()

    @app.get("/v1/news/extractions")
    def news_extractions(symbol: str = "", since: str = "", limit: int = 200, client: str = Depends(client_guard)) -> dict:
        """The stored, accepted extraction records of ``symbol`` available at or after ``since`` (ISO), newest first:
        News › Insights' extracted facts (core ideas/mood/service.py). T-4050: the 16 Nov route cleanup deleted this read
        as a retired web-app route while the mood service still asked for it, so every name answered "not available"."""
        import sqlite3

        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            conn = news_store.connect()
            try:
                items = news_extract.extractions(conn, symbol=symbol[:40], since=since[:40] or None, limit=limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"items": [], "status": "UNAVAILABLE", "reason": _news_unreadable(exc)}
        return {"items": items, "status": "OK", "schema_version": news_extract.SCHEMA_VERSION}

    @app.get("/v1/news/known_before")
    def news_known_before(at: str, lookback_hours: int = 72, source: str = "", limit: int = 500,
                          client: str = Depends(client_guard)) -> dict:
        """T-3609: the reports the store had first seen at or before ``at`` (ISO time), each as the version and topic
        version available then, never a later correction (replays and backtests). Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import history as news_history
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO date-time") from exc
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        ids = [s.strip() for s in source.split(",") if s.strip()] or None
        try:
            conn = news_store.connect()
            try:
                return news_history.known_before(conn, moment, lookback_hours=lookback_hours, source_ids=ids, limit=limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"schema_version": news_history.SCHEMA, "known_before": moment.isoformat(), "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc), "items": [], "returned": 0}

    @app.get("/v1/news/context")
    def news_context(at: str, symbol: str, side: str = "", lookback_hours: int = 24,
                     client: str = Depends(client_guard)) -> dict:
        """T-3611 step 5: one alert's news context as the store knew it at ``at`` (aiad.news.context): the events
        linked to ``symbol`` and their known effect against ``side`` (BULLISH / BEARISH). Information only. Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import context as news_context_read
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO date-time") from exc
        if not symbol.strip():
            raise HTTPException(status_code=422, detail="symbol is required")
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        try:
            conn = news_store.connect()
            try:
                return news_context_read.read(conn, moment, symbol, side,
                                              lookback_hours=max(1, min(72, lookback_hours)))
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_context_read.build({"status": "UNAVAILABLE", "items": [],
                                            "reason": _news_unreadable(exc)},
                                           symbol, side, moment)

    @app.get("/v1/news/releases")
    def news_releases(since: str, limit: int = 200, client: str = Depends(client_guard)) -> dict:
        """T-3611: scheduled releases' own announcements as first seen (aiad.news.releases), for core market_events to
        pair with the scheduled time. Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import releases as news_releases_store
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="since must be an ISO date-time") from exc
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        try:
            conn = news_store.connect()
            try:
                items = news_releases_store.since(conn, moment, limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"status": "UNAVAILABLE", "reason": _news_unreadable(exc),
                    "items": []}
        return {"status": "OK", "since": moment.isoformat(), "items": items}

    @app.get("/v1/news/events/{event_id}")
    def news_event(event_id: str, owner: bool = False, client: str = Depends(client_guard)) -> dict:
        """T-3611 step 8: one event as known now (aiad.news.marks.event_view): its status, every linked article version
        with its role (corrections and denials are rows of their own), published vs first-seen times, what it reaches."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import marks as news_marks
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"ev_[0-9a-f]{24}", event_id):
            raise HTTPException(status_code=404, detail="news event not found")
        try:
            conn = news_store.connect()
            try:
                body = news_marks.event_view(conn, event_id, datetime.now(UTC), owner=owner)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "reason": _news_unreadable(exc)}
        if body is None:
            raise HTTPException(status_code=404, detail="news event not found")
        return {"store_status": "OK", **body}

    @app.get("/v1/news/exposure")
    def news_exposure(symbol: str, client: str = Depends(client_guard)) -> dict:
        """T-3611 step 8: one instrument's modelled exposure links (aiad.news.marks.exposure_of): DIRECT drivers and its
        sector's drivers (INDIRECT). UNCALIBRATED; information only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import marks as news_marks
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[A-Z0-9&\-]{1,30}", symbol.strip().upper()):
            raise HTTPException(status_code=422, detail="symbol must be an NSE symbol")
        try:
            conn = news_store.connect()
            try:
                return {"store_status": "OK", **news_marks.exposure_of(conn, symbol, datetime.now(UTC))}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "symbol": symbol.upper(), "links": [],
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/drishti/intelligence")
    def news_drishti_intelligence(days: int = 30, client: str = Depends(client_guard)) -> dict:
        """T-4119: every Drishti measure in one view (aiad.news.drishti_intel): label shares, abnormal next-session and
        next-3-session returns from market-data's recorded closes, by label with a seeded placebo, the OLS on the label
        score, the per-company table, the newest 100 items and freshness. Stored data only: 0 credits, no Kite call."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import drishti_intel
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not 1 <= days <= 180:
            raise HTTPException(status_code=422, detail="days must be 1 to 180")
        try:
            conn = news_store.connect()
            try:
                now = datetime.now(UTC)
                body = drishti_intel.view(conn, now, days=days)
                from aiad.news import drishti_reads
                if body.get("status") != "EMPTY" and days == drishti_reads.RECORD_DAYS:   # T-4119: the record the reads quote
                    drishti_reads.save_record(conn, body, now)
                return {"store_status": "OK", **body}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": drishti_intel.SCHEMA, "label": drishti_intel.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/drishti/reads")
    def news_drishti_reads(symbols: str, days: int = 3, aggregate: bool = False,
                           client: str = Depends(client_guard)) -> dict:
        """T-4119: the Drishti sentiment read of each asked company (comma list, at most 400) and, with ``aggregate``, of
        their distinct stories together (an index's members): counts by provider label, newest, recency-weighted score,
        the stored company facts (results, calls, filings, block deals) and the MEASURED value of the labels (the News ›
        Drishti table's verdict: edge / no edge / too early). Stored data only: 0 credits, no Kite call. Information only."""
        import re
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import drishti_intel, drishti_reads
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        names = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if not names or len(names) > drishti_reads.MAX_SYMBOLS or not all(re.fullmatch(r"[A-Z0-9&\-]{1,30}", s) for s in names):
            raise HTTPException(status_code=422, detail="symbols must be 1 to 400 NSE symbols, comma separated")
        if not 1 <= days <= 30:
            raise HTTPException(status_code=422, detail="days must be 1 to 30")
        try:
            conn = news_store.connect()
            try:
                return {"store_status": "OK", **drishti_reads.reads(conn, datetime.now(UTC), names, days=days,
                                                                    aggregate=aggregate)}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": drishti_reads.SCHEMA, "label": drishti_intel.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/event_classes")
    def news_event_classes(days: int = 90, symbol: str = "", client: str = Depends(client_guard)) -> dict:
        """T-3749 (slice): the MEASURED past effect of each kind of official filing (aiad.news.event_classes): n filings,
        next-session and next-3-session return against the traded universe with a seeded placebo, from stored public
        filings and market-data's recorded closes (0 credits, no Kite call). With ``symbol``: that name's resolved
        filings of the last 24 hours, each with its kind's measured effect. Context, never a signal or a gate."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import event_classes
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not 1 <= days <= 180:
            raise HTTPException(status_code=422, detail="days must be 1 to 180")
        if symbol and not re.fullmatch(r"[A-Z0-9&\-]{1,30}", symbol.strip().upper()):
            raise HTTPException(status_code=422, detail="symbol must be an NSE symbol")
        now = datetime.now(UTC)
        try:
            conn = news_store.connect()
            try:
                body = event_classes.cached_view(conn, now, days=days)
                if symbol:
                    return {"store_status": "OK", **event_classes.today_for(conn, symbol, now, body)}
                return {"store_status": "OK", **body}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": event_classes.SCHEMA, "label": event_classes.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/items/{key}")
    def news_item(key: str, owner: bool = False, client: str = Depends(client_guard)) -> dict:
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise HTTPException(status_code=404, detail="news item not found")
        conn = news_store.connect()
        try:
            story = news_store.get(conn, key, owner=owner)   # T-4067: an owner-only source's story is the owner's only
        finally:
            conn.close()
        if story is None:
            raise HTTPException(status_code=404, detail="news item not found")
        return story

    @app.get("/v1/news/items/{key}/briefing")
    def news_briefing(key: str, owner: bool = False, client: str = Depends(client_guard)) -> dict:
        """T-3109: a story's briefing as stored right now (its checked summary, earlier related stories), at once: a read
        never waits for a model. A missing one is asked for (bounded queue); "no briefing yet" is an answer, not an error."""
        import sqlite3

        from aiad.news import briefing as news_briefing_module
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise HTTPException(status_code=404, detail="news item not found")
        try:
            conn = news_store.connect()
            try:
                # T-4234: an owner-only source's story (BSE) has no briefing for anyone else, even with its key
                body = news_briefing_module.view(conn, key) if news_store.visible(conn, key, owner=owner) else None
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"schema_version": news_briefing_module.SCHEMA, "key": key, "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc)}
        if body is None:
            raise HTTPException(status_code=404, detail="news item not found")
        return body

    @app.post("/v1/news/briefings/watch")
    def news_briefing_watch(body: NewsWatchRequest, client: str = Depends(client_guard)) -> dict:
        """T-3109: the symbols whose stories get a briefing before anyone opens them (the broker's holdings, today's ideas).
        Symbols only, no quantity; kept in the news store and used for nothing else. The run grant, as the knowledge intake."""
        from datetime import UTC, datetime

        from aiad.news import briefing as news_briefing_module
        from aiad.news import store as news_store

        require_capability(client, "knowledge/intake")
        conn = news_store.connect()
        try:
            kept = [{"part": k.part, "as_of": k.as_of.astimezone(UTC).isoformat()} for k in body.kept]
            return {"status": "OK", "symbols": news_briefing_module.save_watch(conn, body.symbols, datetime.now(UTC), kept=kept)}
        finally:
            conn.close()

    @app.get("/v1/news/briefings/watch")
    def news_briefing_watch_read(client: str = Depends(client_guard)) -> dict:
        """T-3747: the watch names (holdings and today's ideas, symbols only) for core's extraction over the stored news
        stream (core/fundamentals/news_stream.py). Read-only."""
        from aiad.news import briefing as news_briefing_module
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        conn = news_store.connect()
        try:
            return {"status": "OK", "symbols": sorted(news_briefing_module.watch_symbols(conn)),
                    **news_briefing_module.watch_freshness(conn, datetime.now(UTC))}
        finally:
            conn.close()

    @app.post("/v1/news/embed")
    def news_embed(client: str = Depends(client_guard)) -> dict:
        """T-3109 / T-3119: the after-close chain job news_vectors: Qwen's day is done, so the day's reports get their
        meaning vectors (one queued task, aiad.news.briefing). The jobs client's run grant (knowledge/intake)."""
        from aiad.news import briefing as news_briefing_module

        require_capability(client, "knowledge/intake")
        return {"status": "OK", "queued": news_briefing_module.embed_after_close()}

    def _aiad_jobs() -> list[dict]:
        """The one job list (Jobs page and the operations summary): news (the AI app is the one writer), evidence intake,
        the knowledge index refresh. A locked store leaves a job without history, never fails the read."""
        import sqlite3

        from aiad.api import operations_summary
        from aiad.knowledge.intake import recent_runs
        from aiad.news import job as news_job_module
        from aiad.news import store as news_store

        try:
            runs = recent_runs(20)
        except Exception:  # noqa: BLE001 - a locked knowledge store leaves the intake job without history
            runs = []
        try:
            refresh_runs = knowledge.index_runs(20)
        except sqlite3.Error:   # a locked store leaves the refresh job without history
            refresh_runs = []
        try:
            nconn = news_store.connect()
            try:
                news_runs = news_store.recent_runs(nconn, 20)
            finally:
                nconn.close()
        except sqlite3.Error:
            news_runs = []
        news = operations_summary.news_job(news_runs, news_job_module.interval_seconds())
        return operations_summary.jobs_view(runs, news=news, refresh_runs=refresh_runs)

    @app.get("/v1/operations/jobs")
    def operations_jobs(client: str = Depends(client_guard)) -> dict:
        """ai's scheduled jobs for a host's batch page (T-2142: the news job too)."""
        return {"jobs": _aiad_jobs()}

    # T-1221: the board's Start AI button (through core's server). Loads the local model in Ollama; never a container.
    if model_warmer is None:
        from aiad.api.model_warm import ModelWarmer, loaded_models
        from aiad.core.warm import warm as warm_model

        model_warmer = ModelWarmer(warm_model, loaded_models)

    @app.get("/v1/model")
    def model_state(client: str = Depends(client_guard)) -> dict:
        """loaded | idle | loading | unavailable, with checked_at (read-only)."""
        return model_warmer.state()

    @app.post("/v1/model/warm", status_code=202)
    def model_warm(body: ModelWarmRequest | None = None, client: str = Depends(client_guard)) -> dict:
        """Start loading the session model (bounded keep-alive, aiad.core.warm). 429 while one runs or within a minute.
        T-1271 / G9: ``session_day`` + ``trading_day`` (+ ``session_until``) are core's calendar answer: not a trading
        day (or unknown) clears today's keep-alive end, so the model is kept only for the idle keep-alive; a start also
        clears the host's `mm ai off` marker in the data dir."""
        from aiad.api.model_warm import clear_manual_off
        from aiad.core.warm import set_session_until
        from aiad.storage.db import default_data_dir

        require_capability(client, "model/warm")
        if body is not None and body.session_day:
            if body.trading_day is not True:
                set_session_until(body.session_day, None)
            elif body.session_until:
                set_session_until(body.session_day, body.session_until)
        clear_manual_off(default_data_dir())
        started, state = model_warmer.start()
        if not started:
            raise HTTPException(status_code=429, detail="a model start is already running or ran under a minute ago")
        return {**state, "started": True}
    from aiad.api import operations_summary
    from aiad.hardware import admission

    def _discover_for(snap):
        return discover(include_gguf=should_probe_gguf(snap), max_model_weight_bytes=max_model_weight_for_gguf_probe(snap))

    def _runtime_now() -> dict:
        conn = open_db()   # the background refresh thread opens its own connection
        try:
            # T-2474: the discovery result itself goes in, so the runtime's reachability is kept (build_registry drops it)
            return operations_summary.runtime_view(snapshot, _discover_for, lambda found: build_registry(found),
                                                   lambda snap, models: admission.status(snap, models, conn))
        finally:
            conn.close()

    def _indexed_since(start_iso: str) -> int:
        with knowledge._connect_db(timeout=2.0) as kconn:
            return int(kconn.execute(knowledge.INDEXED_SINCE_SQL, (start_iso,)).fetchone()[0])

    # T-1296: the slow facts (GPU probe, Ollama, knowledge store) are served from the last read, refreshed in the background
    runtime_cache = operations_summary.CachedView(_runtime_now)
    knowledge_cache = operations_summary.CachedView(
        lambda: operations_summary.knowledge_view(knowledge.get_metrics, _indexed_since, datetime.now(UTC),
                                                  knowledge.index_state))

    @app.get("/v1/operations/summary")
    def operations_summary_client(client: str = Depends(client_guard)) -> dict:
        """T-1215: one read-only summary for a host's AI admin board (runtime, queue, requests, latency, errors,
        validation, knowledge, jobs). Built only from ai's existing stores; no path, prompt, answer or token.
        T-1296: runtime and knowledge come from the last background read (`checked_at`, `age_seconds`), so a busy
        model never makes this read slow."""
        now = datetime.now(UTC)
        runtime = runtime_cache.get()
        know = knowledge_cache.get()
        conn = open_db()
        try:
            return operations_summary.build(conn, queue=jobs.counts(), runtime=runtime, knowledge=know,
                                            jobs=_aiad_jobs(), now=now)
        finally:
            conn.close()

    @app.get("/v1/data/requests", dependencies=[Depends(guard)])
    def requests_ui(limit: int = 50, kind: str | None = None, status: str | None = None,
                    client: str | None = None) -> dict:
        """Service-client requests for ai's Requests tab: capability, model, location, timing, status.
        Filters (T-117): kind = intelligence | text | knowledge, status, client."""
        if kind is not None and kind not in request_log.KINDS:
            raise HTTPException(status_code=422, detail="kind must be intelligence, text or knowledge")
        for value in (status, client):
            if value is not None and not (1 <= len(value) <= 40):
                raise HTTPException(status_code=422, detail="invalid filter")
        conn = open_db()
        try:
            return {"items": request_log.recent(conn, limit, kind=kind, status=status, client=client),
                    "facets": request_log.facets(conn),
                    "retention": runtime_settings.request_detail_days(conn)}
        finally:
            conn.close()

    # Read-only views of the same store for ai's own UI (browser session token).
    knowledge_routes.register_ui_routes(app, guard=guard)

    @app.get("/v1/intelligence/status")
    def intelligence_status(client: str = Depends(client_guard)) -> dict:
        """What a service client may show its users: capabilities, local models, GPU. No paths or secrets."""
        from aiad.intelligence.runner import SUPPORTED

        snap = snapshot()
        installed = [m for m in build_registry(discover()) if m.installed]
        from aiad.providers import cli_agents

        return {
            "client": client,
            "capabilities": [f"{d}/{t}" for d, t in sorted(SUPPORTED)],
            "local_only": not cli_agents.cloud_enabled(),
            "provider_order": cli_agents.provider_order(),
            "models": [{"id": m.id, "parameter_size": m.parameter_size, "resident": m.resident,
                        "capabilities": m.verified_capabilities or m.declared_capabilities} for m in installed],
            "gpu": [{"name": g.name, "vram_total": g.vram_total, "vram_free": g.vram_free,
                     "utilization_percent": g.utilization_percent} for g in snap.gpus],
        }

    @app.post("/v1/intelligence/analyze")
    def analyze(
        req: IntelligenceRequest, request: Request, response: Response, wait: float = 60.0,
        client: str = Depends(client_guard),
    ) -> dict:
        """Convenience: submit and wait up to `wait` seconds (at most MAX_ANSWER_WAIT_SECONDS); otherwise return 202
        with the job id for a caller that polls. T-2451: a caller that sends its time budget
        (`constraints.budget_seconds`) and waits for all of it gets an answer inside it: the result, or "timed_out"
        with the job cancelled, never a 202 it would not collect while the GPU keeps working."""
        check_size(request)
        budget = answer_budget(req.constraints)
        job_id = submit_job(req, client)
        limit = min(MAX_ANSWER_WAIT_SECONDS, max(0.0, wait))
        waits_whole_budget = budget is not None and limit >= budget
        if budget is not None:
            limit = min(limit, budget)
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            job = jobs.get(job_id, client)
            if job is not None and job.is_finished:
                return job_view(job)
            time.sleep(0.1)
        job = jobs.get(job_id, client)
        if job is not None and job.is_finished:
            return job_view(job)
        if waits_whole_budget:
            jobs.cancel(job_id, client)   # no further attempt starts; a running model call ends at its cut timeout
            return {"job_id": job_id, "status": "timed_out",
                    "error": f"no answer within the caller's time budget ({budget:.0f} s); the request was stopped"}
        response.status_code = 202
        return {"job_id": job_id, "status": "queued_or_running"}

    # ---- market (core) features: ai pulls, validates and analyzes; core is read-only input ----

    def mia() -> CoreConnector:
        try:
            return CoreConnector(core_url, transport=core_transport)
        except ConnectorError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app
