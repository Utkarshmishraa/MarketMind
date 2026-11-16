"""Localhost API skeleton. Loopback-only, session token required, Host/Origin validated.

Localhost binding alone does not stop malicious websites, so every request is checked.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from aiad.api.jobs import DEFAULT_DEADLINE_SECONDS, MAX_ANSWER_WAIT_SECONDS, JobManager, answer_budget
from aiad.api.proposals import ProposalStore
from aiad.api.propose_stream import propose_events
from aiad.api import knowledge_routes, model_rounds_routes, pullback_routes, second_opinion_routes
from aiad.api.sse import stream_sync_events
from aiad.context.repository import RepositoryIndex
from aiad.core.apply import apply_proposal
from aiad.core.doctor import run_doctor
from aiad.core.router import PrivacyMode, Risk, TaskProfile
from aiad.core.router import route as decide
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
from aiad.intelligence import request_log
from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.knowledge import store as knowledge
from aiad.models.registry import build_registry
from aiad.models.trust import assess
from aiad.providers.ollama_discovery import discover
from aiad.security import clients as client_registry
from aiad.security.clients import verify as verify_client
from aiad.security.redact import redact
from aiad.storage import disk, runtime_settings
from aiad.storage.db import connect, default_data_dir, migrate
from aiad.storage.observations import categories, recent, summary

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
_SERVICE_HOST = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


def service_hosts() -> frozenset[str]:
    """T-795 (owner 15 Oct): in Docker, MIA reaches AIAD on the private compose network by its service name. Only the
    bearer-token SERVICE routes accept that one name (AIAD_SERVICE_HOST, a single DNS label such as 'aiad'); the
    browser-session routes stay loopback-only. Unset or malformed = loopback only (the default)."""
    name = os.environ.get("AIAD_SERVICE_HOST", "").strip().lower()
    return frozenset({name}) if _SERVICE_HOST.match(name) and name not in {"localhost"} else frozenset()


def _hostname(host_header: str) -> str:
    if host_header.startswith("["):  # IPv6 literal, optionally followed by :port
        return host_header.split("]", 1)[0] + "]"
    return host_header.split(":", 1)[0]


class ApplyRequest(BaseModel):
    proposal_id: str = Field(min_length=8, max_length=128)
    confirm: bool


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
    """T-2450 Ask MarketMind: the question, MarketMind's facts (computed by MIA with no AI), an optional subject and the
    conversation to continue (kept in AIAD's database, never in the browser)."""
    question: str = Field(min_length=3, max_length=500)
    facts: dict = Field(default_factory=dict)
    symbol: str | None = Field(default=None, max_length=30, pattern=r"^[A-Za-z0-9&_.-]+$")
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


ASK_WAIT_SECONDS = 110.0      # under the web write proxy's 120 s; a slower answer says so instead of hanging


class NewsWatchRequest(BaseModel):
    symbols: list[str] = Field(max_length=500)


class RetentionRequest(BaseModel):
    """T-159: change the request detail window. None = back to the machine default (AIAD_REQUEST_DETAIL_DAYS).
    Without confirm=true nothing changes; the answer shows what would be compacted."""
    request_detail_days: int | None = Field(default=None, ge=runtime_settings.REQUEST_DETAIL_RANGE[0],
                                            le=runtime_settings.REQUEST_DETAIL_RANGE[1])
    confirm: bool = False


class ModelWarmRequest(BaseModel):
    """T-1271: MIA's market-calendar answer for today (core/shared/session.py), sent by the server's Start AI relay.
    trading_day None = MIA's calendar does not cover the day (fail closed: not a session). G9: session_until = the end
    'HH:MM' IST of today's session window (kept as the keep-alive end); a trading day without it keeps the end the
    host watchdog already told today (aiad.core.warm.set_session_until)."""
    session_day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    trading_day: bool | None = None
    session_until: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class ProposeRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    task: str = Field(min_length=3, max_length=2000)


STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
CLIENT_REQUESTS_PER_MINUTE = 60
MAX_REQUEST_BYTES = 256 * 1024


def create_app(
    token: str,
    allowed_origins: frozenset[str] = frozenset(),
    db_path: Path | None = None,
    mia_url: str | None = None,
    mia_transport=None,
    model_warmer=None,
) -> FastAPI:
    database = db_path or default_data_dir() / "aiad.sqlite3"
    index_dir = database.parent / "repo-index"
    inference = threading.Lock()  # one expensive local inference at a time (resource safety)
    proposals = ProposalStore()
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

    @app.get("/v1/models", dependencies=[Depends(guard)])
    def models() -> dict:
        return {"models": [m.model_dump(mode="json") for m in build_registry(discover())]}

    @app.get("/v1/status", dependencies=[Depends(guard)])
    def status() -> dict:
        report = run_doctor()
        data = report.model_dump(mode="json")
        data["warnings"] = [redact(w) for w in report.warnings]
        data["healthy"] = report.healthy
        return data

    @app.get("/v1/evidence", dependencies=[Depends(guard)])
    def evidence() -> dict:
        conn = open_db()
        try:
            return {"rows": summary(conn)}
        finally:
            conn.close()

    @app.get("/v1/trust", dependencies=[Depends(guard)])
    def trust() -> dict:
        conn = open_db()
        try:
            keys = conn.execute(
                "SELECT DISTINCT COALESCE(model_digest, model_id), model_id, task_category "
                "FROM capability_observations ORDER BY 2, 3"
            ).fetchall()
            out = []
            for key, model_id, category in keys:
                a = assess(conn, key, category)
                out.append({
                    **a.model_dump(mode="json"), "model_id": model_id, "pass_rate": a.pass_rate,
                })
            return {"assessments": out}
        finally:
            conn.close()

    @app.get("/v1/route", dependencies=[Depends(guard)])
    def route_preview(
        category: str,
        risk: Risk = Risk.LOW,
        privacy: PrivacyMode = PrivacyMode.ASK_BEFORE_CLOUD,
        security_sensitive: bool = False,
        attempts: int = 0,
        no_validator: bool = False,
    ) -> dict:
        """Read-only: shows the routing decision; never runs a model or calls a provider."""
        if not category.strip() or len(category) > 64:
            raise HTTPException(status_code=422, detail="invalid category")
        profile = TaskProfile(
            category=category.strip(), risk=risk, security_sensitive=security_sensitive,
            privacy_mode=privacy, local_attempts=max(0, min(attempts, 20)),
            validation_available=not no_validator,
        )
        conn = open_db()
        try:
            snap = snapshot()
            models = build_registry(discover(
                include_gguf=should_probe_gguf(snap),
                max_model_weight_bytes=max_model_weight_for_gguf_probe(snap),
            ))
            d = decide(profile, models, snap, conn)
        finally:
            conn.close()
        out = d.model_dump(mode="json")
        out["reason"] = redact(out["reason"])
        return out

    @app.get("/v1/projects", dependencies=[Depends(guard)])
    def projects() -> dict:
        """Attached projects (attach with `ai-router attach`). Roots are never taken from a request."""
        if not (index_dir / "repository-index.sqlite3").exists():
            return {"projects": []}
        index = RepositoryIndex(index_dir)
        try:
            rows = index.conn.execute(
                "SELECT p.project_id, p.root, (SELECT COUNT(*) FROM files f WHERE f.project_id = p.project_id), "
                "p.metadata FROM projects p ORDER BY p.root"
            ).fetchall()
        finally:
            index.close()

        def indexed_at(metadata: str) -> str | None:
            # T-156: the UI defaults to the most recently indexed project.
            try:
                value = json.loads(metadata).get("indexed_at")
            except (ValueError, AttributeError):
                return None
            return value if isinstance(value, str) else None

        return {
            "projects": [
                {"project_id": r[0], "root": r[1], "files": r[2], "indexed_at": indexed_at(r[3])}
                for r in rows
            ]
        }

    @app.post("/v1/propose", dependencies=[Depends(guard)])
    async def propose(req: ProposeRequest, request: Request) -> StreamingResponse:
        """Propose (never apply) a validated patch for a task in an attached project."""
        cancel = threading.Event()

        def make_events():
            return propose_events(
                index_dir, req.project_id, req.task.strip(), open_db, cancel, store=proposals
            )

        return StreamingResponse(
            stream_sync_events(request, inference, make_events, cancel=cancel),
            media_type="text/event-stream", headers=STREAM_HEADERS,
        )

    @app.post("/v1/apply", dependencies=[Depends(guard)])
    def apply(req: ApplyRequest) -> dict:
        """Write a previously proposed patch to the repository. Explicit, single-use, hash-checked."""
        if not req.confirm:
            raise HTTPException(status_code=422, detail="confirmation required")
        # Do not touch files while a proposal is being generated or indexed.
        if not inference.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="the local model is busy; try again in a moment")
        try:
            stored = proposals.take(req.proposal_id)  # single use: a replay finds nothing
            if stored is None:
                raise HTTPException(status_code=404, detail="proposal not found or expired; propose again")
            index = RepositoryIndex(index_dir)
            try:
                root = Path(index.project(stored.project_id).root)
                result = apply_proposal(root, stored.new_sources, stored.source_hashes)
                if result.ok:
                    try:
                        index.index(stored.project_id)
                    except Exception:  # noqa: BLE001 - write succeeded; report refresh separately
                        return {
                            **result.model_dump(),
                            "warnings": ["Files were applied, but index refresh failed. Reindex before another proposal."],
                        }
            except Exception as exc:
                raise HTTPException(status_code=500, detail="apply failed; no changes were reported") from exc
            finally:
                index.close()
            return result.model_dump()
        finally:
            inference.release()

    @app.get("/v1/runs", dependencies=[Depends(guard)])
    def runs(limit: int = 50, category: str | None = None, outcome: str | None = None) -> dict:
        """Recent recorded runs (usage and outcomes only; never prompts or replies)."""
        if not 1 <= limit <= 200:
            raise HTTPException(status_code=422, detail="limit must be between 1 and 200")
        if category is not None and not 1 <= len(category) <= 64:
            raise HTTPException(status_code=422, detail="invalid category")
        if outcome is not None and outcome not in {"pass", "fail", "completed", "error"}:
            raise HTTPException(status_code=422, detail="invalid outcome")
        conn = open_db()
        try:
            return {"runs": recent(conn, limit, category, outcome), "categories": categories(conn)}
        finally:
            conn.close()

    # ---- service clients (for example MIA): bearer tokens, separate from the browser session ----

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
        now = time.monotonic()
        window = hits[name]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= CLIENT_REQUESTS_PER_MINUTE:
            raise HTTPException(status_code=429, detail="rate limit exceeded; slow down")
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
        """T-2450 Ask MarketMind: MIA's facts in, the answer's checked sentences out (each passed the wording guard and
        the figure check), with library sources and the provider label. Runs as one high-priority job behind the
        single-inference lock (the same queue and request log as every analysis). Never an order, never advice."""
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
                    yield from ask.answer_stream(conn, client, body.question, body.facts, stream=stream, run=run,
                                                 conversation_id=body.conversation_id, symbol=body.symbol,
                                                 search=knowledge.search_knowledge)
                finally:
                    conn.close()

            return events()

        return StreamingResponse(stream_sync_events(request, inference, make_events),
                                 media_type="text/event-stream", headers=STREAM_HEADERS)

    # ---- knowledge (moved from MIA, T-104): hosts publish documents and search; AIAD owns the store ----

    knowledge_routes.register_service_routes(app, client_guard=client_guard, require_capability=require_capability,
                                             check_size=check_size, open_db=open_db, mia=lambda: mia())

    # ---- news (T-1158/T-1159): AIAD owns ingestion, dedup and the news store; hosts read with capability news/read ----

    @app.get("/v1/news")
    def news_page(region: str = "IN", large_only: bool = False, include_us_macro: bool = True, min_sources: int = 1,
                  offset: int = 0, limit: int = 18, window_hours: int = 72, linked_only: bool = False,
                  about: str = "", category: str = "", severity: str = "", official_only: bool = False,
                  source: str = "", sector: str = "", client: str = Depends(client_guard)) -> dict:
        """A page of stored stories (contract aiad.news.v1). Never fetches feeds itself: the news job is the writer."""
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
                                       source=source[:80], sector=sector[:80])
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_contracts.unavailable(f"the AI news store could not be read ({type(exc).__name__})", offset, limit)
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
                    "reason": f"the AI news store could not be read ({type(exc).__name__})"}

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
                    "reason": f"the AI news store could not be read ({type(exc).__name__})"}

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
    def news_extractions(symbol: str = "", since: str = "", state: str = "ACCEPTED", limit: int = 200,
                         client: str = Depends(client_guard)) -> dict:
        """Stored extraction records (newest first; ACCEPTED unless ``state`` names NEEDS_REVIEW or REJECTED)."""
        import sqlite3

        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if state not in ("ACCEPTED", "NEEDS_REVIEW", "REJECTED"):
            raise HTTPException(status_code=422, detail="state must be ACCEPTED, NEEDS_REVIEW or REJECTED")
        try:
            conn = news_store.connect()
            try:
                items = news_extract.extractions(conn, symbol=symbol[:40], since=since or None, state=state, limit=limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"items": [], "status": "UNAVAILABLE", "reason": f"the AI news store could not be read ({type(exc).__name__})"}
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
                    "reason": f"the AI news store could not be read ({type(exc).__name__})", "items": [], "returned": 0}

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
                                            "reason": f"the AI news store could not be read ({type(exc).__name__})"},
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
            return {"status": "UNAVAILABLE", "reason": f"the AI news store could not be read ({type(exc).__name__})",
                    "items": []}
        return {"status": "OK", "since": moment.isoformat(), "items": items}

    @app.get("/v1/news/events/{event_id}")
    def news_event(event_id: str, client: str = Depends(client_guard)) -> dict:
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
                body = news_marks.event_view(conn, event_id, datetime.now(UTC))
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "reason": f"the AI news store could not be read ({type(exc).__name__})"}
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
                    "reason": f"the AI news store could not be read ({type(exc).__name__})"}

    @app.get("/v1/news/items/{key}")
    def news_item(key: str, client: str = Depends(client_guard)) -> dict:
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise HTTPException(status_code=404, detail="news item not found")
        conn = news_store.connect()
        try:
            story = news_store.get(conn, key)
        finally:
            conn.close()
        if story is None:
            raise HTTPException(status_code=404, detail="news item not found")
        return story

    @app.get("/v1/news/items/{key}/briefing")
    def news_briefing(key: str, client: str = Depends(client_guard)) -> dict:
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
                body = news_briefing_module.view(conn, key)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"schema_version": news_briefing_module.SCHEMA, "key": key, "status": "UNAVAILABLE",
                    "reason": f"the AI news store could not be read ({type(exc).__name__})"}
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
            return {"status": "OK", "symbols": news_briefing_module.save_watch(conn, body.symbols, datetime.now(UTC))}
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
            return {"status": "OK", "symbols": sorted(news_briefing_module.watch_symbols(conn))}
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
        """AIAD's scheduled jobs for a host's batch page (T-2142: the news job too)."""
        return {"jobs": _aiad_jobs()}

    # T-1221: the board's Start AI button (through MIA's server). Loads the local model in Ollama; never a container.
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
        T-1271 / G9: ``session_day`` + ``trading_day`` (+ ``session_until``) are MIA's calendar answer: not a trading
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
        validation, knowledge, jobs). Built only from AIAD's existing stores; no path, prompt, answer or token.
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
        """Service-client requests for AIAD's Requests tab: capability, model, location, timing, status.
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

    # ---- T-159: data size, free disk space and the request detail window ----

    def models_bytes() -> int | None:
        try:
            installed = [m for m in build_registry(discover()) if m.installed]
        except Exception:  # noqa: BLE001 - Ollama down: the size is simply unknown
            return None
        return sum(m.size_bytes or 0 for m in installed) if installed else None

    def storage_view(conn) -> dict:
        out = disk.report(database.parent, conn, knowledge_db=Path(knowledge._db_path()), models_bytes=models_bytes())
        out["retention"] = runtime_settings.request_detail_days(conn)
        out["mia"] = {"evidence_retention": "managed by the ideas service",
                      "detail": "The ideas service keeps its own decisions, ideas and paper trades; the AI service cannot read or "
                                "change their retention (no ideas service API exposes it)."}
        return out

    @app.get("/v1/data/storage", dependencies=[Depends(guard)])
    def storage_ui() -> dict:
        conn = open_db()
        try:
            return storage_view(conn)
        finally:
            conn.close()

    @app.post("/v1/settings/retention", dependencies=[Depends(guard)])
    def retention_ui(body: RetentionRequest) -> dict:
        """Preview (confirm=false) or apply (confirm=true) a new request detail window. Applying compacts rows
        older than the new window right away (summary kept, evidence/answer text removed), never silently:
        the preview lists exactly what will be compacted."""
        conn = open_db()
        try:
            current = runtime_settings.request_detail_days(conn)
            target = body.request_detail_days if body.request_detail_days is not None else current["env_default"]
            preview = request_log.compaction_preview(conn, target)
            if not body.confirm:
                return {"applied": False, "current": current, "target_days": target, "preview": preview}
            setting = runtime_settings.set_request_detail_days(conn, body.request_detail_days)
            compacted = request_log.compact_old(conn, days=setting["value"])
            conn.commit()
            return {"applied": True, "current": setting, "target_days": setting["value"], "preview": preview,
                    "compacted": compacted}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            conn.close()

    # ---- T-117: model/hardware admission and the application registry ----

    @app.get("/v1/admission", dependencies=[Depends(guard)])
    def admission_ui() -> dict:
        from aiad.hardware import admission

        conn = open_db()
        try:
            snap = snapshot()
            models = build_registry(discover(
                include_gguf=should_probe_gguf(snap),
                max_model_weight_bytes=max_model_weight_for_gguf_probe(snap),
            ))
            return admission.status(snap, models, conn)
        finally:
            conn.close()

    @app.get("/v1/clients", dependencies=[Depends(guard)])
    def clients_ui() -> dict:
        """Registered applications (never tokens), their metadata and recent use."""
        from aiad.intelligence.runner import SUPPORTED

        conn = open_db()
        try:
            rows = client_registry.list_clients(conn)
            since = (datetime.now(UTC) - timedelta(days=7)).isoformat()
            use: dict[str, list[dict]] = {}
            for name, cap, state, n in conn.execute(
                    "SELECT client, capability, status, COUNT(*) FROM intelligence_requests WHERE created_at >= ? "
                    "GROUP BY client, capability, status", (since,)):
                use.setdefault(name, []).append({"capability": cap, "status": state, "count": n})
        finally:
            conn.close()
        capabilities = [f"{d}/{t}" for d, t in sorted(SUPPORTED)] + [
            "knowledge/publish", "knowledge/search", "knowledge/purge", "knowledge/intake"]
        for r in rows:
            r["requests_7d"] = use.get(r["name"], [])
        return {"clients": rows, "capabilities": capabilities,
                "note": "Clients are added and changed with `ai-router client add|set|revoke` on the server; "
                        "tokens are shown once at creation and stored only as hashes."}

    @app.get("/v1/data/requests/{row_id}", dependencies=[Depends(guard)])
    def request_detail_ui(row_id: int) -> dict:
        """One request with the exact evidence sent and the full answer."""
        conn = open_db()
        try:
            found = request_log.recent(conn, request_id=row_id)
        finally:
            conn.close()
        if not found:
            raise HTTPException(status_code=404, detail="request not found")
        return found[0]

    # Read-only views of the same store for AIAD's own UI (browser session token).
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

    # ---- market (MIA) features: AIAD pulls, validates and analyzes; MIA is read-only input ----

    def mia() -> MiaConnector:
        try:
            return MiaConnector(mia_url, transport=mia_transport)
        except ConnectorError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app
