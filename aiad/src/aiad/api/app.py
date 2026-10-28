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
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from aiad.analytics.trades import analyze_trades
from aiad.api.jobs import DEFAULT_DEADLINE_SECONDS, JobManager
from aiad.api.proposals import ProposalStore
from aiad.api.propose_stream import propose_events
from aiad.api import test_gate
from aiad.api.sse import stream_sync_events
from aiad.api.work_stream import thread_events
from aiad.context.repository import RepositoryIndex
from aiad.core.apply import apply_proposal
from aiad.core.chat import ChatMessage, stream_chat, trim_history
from aiad.core.doctor import run_doctor
from aiad.core.router import PrivacyMode, Risk, TaskProfile
from aiad.core.router import route as decide
from aiad.hardware.detector import snapshot
from aiad.hardware.planner import max_model_weight_for_gguf_probe, should_probe_gguf
from aiad.intelligence import market, request_log, trade_desk
from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector, ist_day
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.intelligence.safety import ContextRejected, check_context
from aiad.knowledge import store as knowledge
from aiad.knowledge.contracts import KnowledgeBatch, KnowledgePurge
from aiad.models.registry import build_registry
from aiad.models.trust import assess
from aiad.providers.ollama_discovery import discover
from aiad.reference import archive as reference_archive
from aiad.reference import compare as reference_compare
from aiad.reference import daily as reference_daily_job
from aiad.reference import ledger as reference_ledger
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


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    max_tokens: int = Field(default=700, ge=16, le=1200)
    model: str | None = Field(default=None, min_length=1, max_length=128)  # None = router decides


class ApplyRequest(BaseModel):
    proposal_id: str = Field(min_length=8, max_length=128)
    confirm: bool


class MarketExplainRequest(BaseModel):
    decision_id: str | None = Field(default=None, min_length=1, max_length=80)


class MarketAskRequest(BaseModel):
    """T-178: a question about MIA's trades; optionally focused on one idea or decision."""
    question: str = Field(min_length=3, max_length=500)
    idea_id: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.:-]+$")
    decision_id: str | None = Field(default=None, min_length=1, max_length=80)
    session: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    mode: Literal["live", "replay"] = "live"


class RetentionRequest(BaseModel):
    """T-159: change the request detail window. None = back to the machine default (AIAD_REQUEST_DETAIL_DAYS).
    Without confirm=true nothing changes; the answer shows what would be compacted."""
    request_detail_days: int | None = Field(default=None, ge=runtime_settings.REQUEST_DETAIL_RANGE[0],
                                            le=runtime_settings.REQUEST_DETAIL_RANGE[1])
    confirm: bool = False


class ModelWarmRequest(BaseModel):
    """T-1271: MIA's market-calendar answer for today (mia/market_schedule.py), sent by the server's Start AI relay.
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

    def open_db():
        conn = connect(database)
        migrate(conn)
        return conn

    app = FastAPI(title="AIAD", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)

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

    @app.post("/v1/chat", dependencies=[Depends(guard)])
    async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
        """Stream a reply from a local model chosen by the router. Local only."""
        try:
            trim_history(req.messages)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        def make_events():
            conn = open_db()
            try:
                yield from stream_chat(req.messages, conn, model=req.model, max_tokens=req.max_tokens)
            finally:
                conn.close()

        return StreamingResponse(
            stream_sync_events(request, inference, make_events),
            media_type="text/event-stream", headers=STREAM_HEADERS,
        )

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

    def submit_job(req: IntelligenceRequest, client: str) -> str:
        require_capability(client, f"{req.domain}/{req.task}")
        try:
            deadline = float(req.constraints.get("deadline_seconds", DEFAULT_DEADLINE_SECONDS))
        except (TypeError, ValueError):
            deadline = DEFAULT_DEADLINE_SECONDS

        priority = str(req.constraints.get("priority", "normal")).lower()

        def work(cancel: threading.Event) -> dict:
            conn = open_db()
            row = request_log.start(conn, client, req, priority)
            try:
                result = run_intelligence(req, conn, cancelled=cancel.is_set).model_dump(mode="json")
                request_log.finish(conn, row, result)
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

    # ---- knowledge (moved from MIA, T-104): hosts publish documents and search; AIAD owns the store ----

    def knowledge_search(q: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None) -> dict:
        try:
            return knowledge.search_knowledge(q, limit=limit, symbol=symbol, source_type=source_type, as_of=as_of)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def log_call(client: str, capability: str, context: dict, result: dict, started: float, status: str = "ok") -> None:
        """T-117: knowledge calls appear in the Requests tab next to model requests. Never fails the call."""
        try:
            conn = open_db()
            try:
                request_log.record(conn, client, capability, context, result, status=status,
                                   seconds=time.monotonic() - started)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001, S110 - logging is best effort
            pass

    @app.post("/v1/knowledge/documents")
    def knowledge_publish(batch: KnowledgeBatch, request: Request, client: str = Depends(client_guard)) -> dict:
        check_size(request)
        require_capability(client, "knowledge/publish")
        started = time.monotonic()
        results = []
        for doc in batch.documents:
            try:
                check_context(doc.model_dump())
            except ContextRejected as exc:
                results.append({"sourceKey": doc.source_key, "rejected": str(exc)})
                continue
            out = knowledge.ingest_document(**doc.model_dump())
            results.append({"sourceKey": doc.source_key, **out})
        accepted = sum(1 for r in results if "rejected" not in r)
        # Only document identities are logged, not bodies (the store itself keeps the documents).
        log_call(client, "knowledge/publish",
                 {"documents": len(batch.documents),
                  "source_types": sorted({d.source_type for d in batch.documents}),
                  "source_keys": [d.source_key for d in batch.documents][:50]},
                 {"status": "ok", "accepted": accepted, "rejected": [r for r in results if "rejected" in r][:20]},
                 started, status="ok" if accepted or not results else "rejected")
        return {"client": client, "accepted": accepted, "results": results}

    @app.get("/v1/knowledge/search")
    def knowledge_search_client(q: str = "", symbol: str | None = None, source_type: str | None = None,
                                limit: int = 5, as_of: str | None = None, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "knowledge/search")
        started = time.monotonic()
        out = knowledge_search(q, symbol, source_type, limit, as_of)
        log_call(client, "knowledge/search", {"q": redact(q[:300]), "symbol": symbol, "source_type": source_type,
                                              "limit": limit, "as_of": as_of},
                 {"status": "ok", "count": out.get("count"), "cache_hit": (out.get("cache") or {}).get("hit"),
                  "results": [{"title": r.get("title"), "sourceType": r.get("sourceType"), "score": r.get("score")}
                              for r in out.get("results") or []]}, started)
        return out

    @app.get("/v1/knowledge/documents")
    def knowledge_documents_client(limit: int = 20, symbol: str | None = None, source_type: str | None = None,
                                   client: str = Depends(client_guard)) -> dict:
        return knowledge.list_documents(limit=max(1, min(limit, 200)), symbol=symbol, source_type=source_type)

    @app.get("/v1/knowledge/metrics")
    def knowledge_metrics_client(client: str = Depends(client_guard)) -> dict:
        return knowledge.get_metrics()

    @app.post("/v1/knowledge/purge")
    def knowledge_purge(body: KnowledgePurge, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "knowledge/purge")
        started = time.monotonic()
        out = knowledge.purge_source_type(body.source_type)
        log_call(client, "knowledge/purge", {"source_type": body.source_type}, {"status": "ok", **out}, started)
        return out

    # T-1206: the knowledge intake (pull recent Orchestrator evidence into the store), run by MIA's jobs loop on the
    # batches.yaml schedule; the jobs image has no AIAD package and must not write AIAD's store, so it asks here.
    # One run at a time: a second request while one runs is 409 (the next slot tries again).
    intake_lock = threading.Lock()

    @app.post("/v1/knowledge/intake")
    def knowledge_intake(client: str = Depends(client_guard)) -> dict:
        require_capability(client, "knowledge/intake")
        if not intake_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="a knowledge intake run is already running")
        started = time.monotonic()
        try:
            from aiad.knowledge.intake import run_once
            out = run_once(mia())
        finally:
            intake_lock.release()
        log_call(client, "knowledge/intake", {}, {"status": out.get("status")}, started,
                 status="ok" if out.get("status") == "OK" else "error")
        return out

    @app.post("/v1/knowledge/refresh")
    def knowledge_refresh(client: str = Depends(client_guard)) -> dict:
        """T-2143: the index refresh (MIA's after-close chain job knowledge_refresh): FTS repair + optimise, expired
        query-cache rows, one recorded run. CPU only (hashed vectors, no embedding model). Same capability and the
        same one-at-a-time lock as the intake, since both write the knowledge store."""
        require_capability(client, "knowledge/intake")
        if not intake_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="a knowledge intake or refresh is already running")
        started = time.monotonic()
        try:
            out = knowledge.refresh_index()
        finally:
            intake_lock.release()
        log_call(client, "knowledge/refresh", {}, {"status": out.get("status")}, started,
                 status="ok" if out.get("status") == "OK" else "error")
        return out

    # ---- news (T-1158/T-1159): AIAD owns ingestion, dedup and the news store; hosts read with capability news/read ----

    @app.get("/v1/news")
    def news_page(region: str = "IN", large_only: bool = False, include_us_macro: bool = True, min_sources: int = 1,
                  offset: int = 0, limit: int = 18, window_hours: int = 72, client: str = Depends(client_guard)) -> dict:
        """A page of stored stories (contract aiad.news.v1). Never fetches feeds itself: the news job is the writer."""
        import sqlite3

        from aiad.news import contracts as news_contracts
        from aiad.news import store as news_store
        from aiad.news.writer import news_writer

        require_capability(client, "news/read")
        offset, limit = max(0, offset), max(1, min(news_contracts.MAX_PAGE, limit))
        try:
            conn = news_store.connect()
            try:
                body = news_store.page(conn, region=region, large_only=large_only, include_us_macro=include_us_macro,
                                       min_sources=max(1, min(100, min_sources)), offset=offset, limit=limit,
                                       window_hours=window_hours)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_contracts.unavailable(f"the AIAD news store could not be read ({type(exc).__name__})", offset, limit)
        return news_contracts.NewsPage.model_validate({**body, "writer": news_writer()}).model_dump(mode="json")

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

    def _aiad_jobs(conn) -> list[dict]:
        """The one job list (Jobs page and the operations summary): news (when AIAD writes the news), evidence intake,
        the reference comparison. A locked store leaves a job without history, never fails the read."""
        import sqlite3

        from aiad.api import operations_summary
        from aiad.knowledge.intake import recent_runs
        from aiad.news import job as news_job_module
        from aiad.news import store as news_store
        from aiad.news.writer import aiad_writes

        try:
            runs = recent_runs(20)
        except Exception:  # noqa: BLE001 - a locked knowledge store leaves the intake job without history
            runs = []
        try:
            refresh_runs = knowledge.index_runs(20)
        except sqlite3.Error:   # a locked store leaves the refresh job without history
            refresh_runs = []
        news = None
        if aiad_writes():
            try:
                nconn = news_store.connect()
                try:
                    news_runs = news_store.recent_runs(nconn, 20)
                finally:
                    nconn.close()
            except sqlite3.Error:
                news_runs = []
            news = operations_summary.news_job(news_runs, news_job_module.interval_seconds())
        return operations_summary.jobs_view(conn, runs, news=news, refresh_runs=refresh_runs)

    @app.get("/v1/operations/jobs")
    def operations_jobs(client: str = Depends(client_guard)) -> dict:
        """AIAD's scheduled jobs for a host's batch page (T-2142: the news job too, when AIAD writes the news)."""
        conn = open_db()
        try:
            return {"jobs": _aiad_jobs(conn)}
        finally:
            conn.close()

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

    def _models_for(snap):
        return build_registry(discover(include_gguf=should_probe_gguf(snap),
                                       max_model_weight_bytes=max_model_weight_for_gguf_probe(snap)))

    def _runtime_now() -> dict:
        conn = open_db()   # the background refresh thread opens its own connection
        try:
            return operations_summary.runtime_view(snapshot, _models_for,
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
                                            jobs=_aiad_jobs(conn), now=now)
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
        from aiad.reference.archive import archive_dir

        out = disk.report(database.parent, conn, knowledge_db=Path(knowledge._db_path()),
                          archive_dir=archive_dir(), models_bytes=models_bytes())
        out["retention"] = runtime_settings.request_detail_days(conn)
        out["mia"] = {"evidence_retention": "managed by MIA",
                      "detail": "MIA keeps its own decisions, ideas and paper trades; AIAD cannot read or change "
                                "MIA's retention (no MIA API exposes it)."}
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
    @app.get("/v1/data/knowledge/search", dependencies=[Depends(guard)])
    def knowledge_search_ui(q: str = "", symbol: str | None = None, source_type: str | None = None,
                            limit: int = 10, as_of: str | None = None) -> dict:
        return knowledge_search(q, symbol, source_type, limit, as_of)

    @app.get("/v1/data/knowledge/documents", dependencies=[Depends(guard)])
    def knowledge_documents_ui(limit: int = 50, symbol: str | None = None, source_type: str | None = None) -> dict:
        return knowledge.list_documents(limit=max(1, min(limit, 200)), symbol=symbol, source_type=source_type)

    @app.get("/v1/data/knowledge/metrics", dependencies=[Depends(guard)])
    def knowledge_metrics_ui() -> dict:
        return knowledge.get_metrics()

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
        """Convenience: submit and wait up to `wait` seconds; otherwise return 202 with the job id."""
        check_size(request)
        job_id = submit_job(req, client)
        deadline = time.monotonic() + min(120.0, max(0.0, wait))
        while time.monotonic() < deadline:
            job = jobs.get(job_id, client)
            if job is not None and job.is_finished:
                return job_view(job)
            time.sleep(0.1)
        response.status_code = 202
        return {"job_id": job_id, "status": "queued_or_running"}

    # ---- market (MIA) features: AIAD pulls, validates and analyzes; MIA is read-only input ----

    def mia() -> MiaConnector:
        try:
            return MiaConnector(mia_url, transport=mia_transport)
        except ConnectorError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    def pull(fn):
        try:
            return fn()
        except ConnectorError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    def decision_view(raw: dict) -> dict:
        ctx = market.DecisionContext.model_validate(raw)
        _evidence, quality = market.build_evidence(ctx, datetime.now(UTC))
        return {
            "decision_id": raw.get("decision_id"), "created_at": raw.get("created_at"),
            "instrument": ctx.instrument, "decision": ctx.decision, "mode": ctx.mode,
            "regime": (ctx.regime or {}).get("regime") or (ctx.setup or {}).get("regime"),
            "setup_state": (ctx.setup or {}).get("state"), "risk_status": (ctx.risk or {}).get("status"),
            "data_confidence": ctx.data_confidence, "data_quality": quality,
            "reasons": [redact(str(r)) for r in ctx.reasons[:6]],
        }

    def run_ui_logged(req: IntelligenceRequest, cancel_flag: threading.Event):
        """Analyses asked from AIAD's own UI are logged like service requests (client "aiad-ui", T-117)."""
        conn = open_db()
        row = request_log.start(conn, "aiad-ui", req, "normal")
        try:
            result = run_intelligence(req, conn, cancelled=cancel_flag.is_set)
            request_log.finish(conn, row, result.model_dump(mode="json"))
            return result
        except Exception:
            request_log.finish(conn, row, None, "the analysis failed unexpectedly")
            raise
        finally:
            conn.close()

    @app.get("/v1/market/status", dependencies=[Depends(guard)])
    def market_status() -> dict:
        connector = mia()
        health = connector.health()
        out: dict = {"mia_url": connector.base_url, **health, "decision": None}
        if health["reachable"]:
            try:
                out["decision"] = decision_view(connector.latest_decision())
            except ConnectorError as exc:
                out["decision_error"] = str(exc)
        return out

    @app.get("/v1/market/decisions", dependencies=[Depends(guard)])
    def market_decisions(limit: int = 20) -> dict:
        if not 1 <= limit <= 100:
            raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
        return {"decisions": [decision_view(d) for d in pull(lambda: mia().decision_history(limit))]}

    @app.get("/v1/market/analytics", dependencies=[Depends(guard)])
    def market_analytics() -> dict:
        """Deterministic statistics over MIA's paper trades. No model is involved."""
        trades, skipped = pull(lambda: mia().paper_trades())
        result = analyze_trades(trades).model_dump(mode="json")
        result["records_pulled"] = len(trades)
        result["records_unreadable"] = skipped
        result["note"] = (
            "Statistics describe past paper trades. They are not a prediction, and every figure "
            "carries its sample size."
        )
        return result

    # ---- reference alerts (Liquide): kept as evidence, compared daily, never changing MIA ----

    @app.get("/v1/reference/status", dependencies=[Depends(guard)])
    def reference_status() -> dict:
        conn = open_db()
        try:
            st = reference_archive.status()
            return {
                "alerts": reference_ledger.counts(conn),
                "cumulative": reference_compare.cumulative(conn),
                "archive": {"configured": st.configured, "available": st.available, "detail": st.detail,
                            "free_gb": round(st.free_bytes / 1e9, 1) if st.free_bytes else None},
            }
        finally:
            conn.close()

    @app.post("/v1/reference/alerts", dependencies=[Depends(guard)])
    def reference_add(alert: reference_ledger.ReferenceAlert) -> dict:
        conn = open_db()
        try:
            try:
                added = reference_ledger.add_alert(conn, alert)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"recorded": added}
        finally:
            conn.close()

    @app.post("/v1/reference/daily", dependencies=[Depends(guard)])
    def reference_daily(session: str | None = None) -> dict:
        try:
            day = datetime.fromisoformat(session).date() if session else datetime.now(UTC).astimezone(reference_compare.IST).date()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="session must be YYYY-MM-DD") from exc
        try:
            connector = MiaConnector(mia_url, transport=mia_transport)
        except ConnectorError:
            connector = None
        conn = open_db()
        try:
            return reference_daily_job.run_daily(conn, day, connector)
        finally:
            conn.close()

    def desk_material(session: str | None, mode: str) -> tuple[list[dict], list[dict], str, dict]:
        """Every decision and idea of one IST session (review S3: paged, not the last 200), plus completeness flags."""
        day = session or datetime.now(UTC).astimezone(reference_compare.IST).date().isoformat()
        connector = mia()
        if mode == "replay":   # 8 Oct: replay / TEST ideas only outside market hours (MIA's /test-mode; fails closed)
            gate = test_gate.status(connector)
            if not gate["available"]:
                raise HTTPException(status_code=409, detail=gate["reason"])
        store = "test" if mode == "replay" else "live"
        decisions, dec_complete = connector.session_decisions(day) if mode == "live" else ([], True)
        ideas, ideas_complete = connector.session_ideas(store, day)
        if mode == "live" and not decisions and not ideas:   # weekend/holiday: the latest session
            recent = connector.decision_history(1)
            last = ist_day(recent[0].get("created_at")) if recent else None
            if last and last != day:
                day = last
                decisions, dec_complete = connector.session_decisions(day)
                ideas, ideas_complete = connector.session_ideas("live", day)
        return decisions, ideas, day, {"decisions_complete": dec_complete, "ideas_complete": ideas_complete}

    def desk_personal(connector: MiaConnector, day: str, mode: str) -> dict:
        """S6: the user's own trades today (MIA's compact, read-only summary). Today only; unknown says why."""
        if mode != "live":
            return {"available": False, "reason": "not included in replay mode"}
        try:
            summary = connector.personal_summary()
        except ConnectorError as exc:
            return {"available": False, "reason": f"Trade Tracker summary unavailable: {exc}"}
        if summary.get("available") and summary.get("date") and summary.get("date") != day:
            return {"available": False, "reason": f"the Trade Tracker summary covers {summary.get('date')} only, "
                                                  f"not the session {day}"}
        return summary

    @app.get("/v1/market/test-mode", dependencies=[Depends(guard)])
    def market_test_mode() -> dict:
        """8 Oct: whether the Trade desk may offer Replay (TEST) now; closed during market hours or without MIA."""
        try:
            connector = MiaConnector(mia_url, transport=mia_transport)
        except ConnectorError:
            return test_gate.gate(None)
        return test_gate.status(connector)

    @app.get("/v1/market/desk", dependencies=[Depends(guard)])
    def market_desk(session: str | None = None, mode: str = "live") -> dict:
        """T-178: the trades, ideas and decisions of one session, compacted for the Trade desk panel."""
        if mode not in ("live", "replay"):
            raise HTTPException(status_code=422, detail="mode must be live or replay")
        decisions, ideas, day, meta = pull(lambda: desk_material(session, mode))
        compact = [trade_desk.compact_decision(d) for d in decisions]
        no_trade = [d for d in compact if d["decision"] == "NO_TRADE"]
        return {"session": day, "mode": mode, **meta,
                "data_mode": trade_desk.REPLAY_LABEL if mode == "replay" else trade_desk.LIVE_LABEL,
                "ideas_total": len(ideas), "decisions_total": len(decisions),
                # the panel's table still reads `stop` (= the current stop); the evidence names both stops
                # rehearsal 9 Oct: `levels` is what the table shows (no 0 levels; stop at entry + trailed stop; flags)
                "ideas": [{**trade_desk.compact_idea(i), "stop": i.get("stop"), "notify": i.get("notify"),
                           "levels": trade_desk.desk_levels(i)}
                          for i in ideas][:100],
                "decisions": [d for d in compact if d["decision"] not in trade_desk.NOT_A_TRADE][:50],
                "no_trade_summary": {"count": len(no_trade), "most_common_blocks": trade_desk.block_histogram(no_trade, top=10),
                                     "latest": no_trade[:3]},
                "block_meanings": trade_desk.GLOSSARY}

    @app.post("/v1/market/ask", dependencies=[Depends(guard)])
    async def market_ask(req: MarketAskRequest, request: Request) -> StreamingResponse:
        """T-178: answer a question about MIA's trades from MIA's own evidence with the local model (advisory)."""
        if req.mode == "replay":   # 8 Oct: refuse before streaming; replay / TEST only outside market hours
            gate = test_gate.status(mia())
            if not gate["available"]:
                raise HTTPException(status_code=409, detail=gate["reason"])
        cancel = threading.Event()

        def make_events():
            def work(emit, cancel_flag):
                emit({"type": "stage", "stage": "fetching"})
                connector = mia()
                decisions, ideas, day, meta = desk_material(req.session, req.mode)
                focus = None
                if req.idea_id:
                    focus = {"idea_review": connector.idea_review(req.idea_id)} if req.mode == "live" else \
                        {"idea": next((i for i in ideas if i.get("idea_id") == req.idea_id), None)}
                elif req.decision_id:
                    found = [d for d in decisions if d.get("decision_id") == req.decision_id] or \
                        [d for d in connector.decision_history(200) if d.get("decision_id") == req.decision_id]
                    focus = {"decision": trade_desk.compact_decision(found[0])} if found else None
                evidence = trade_desk.gather(decisions, ideas, focus, day, mode=req.mode,
                                             personal=desk_personal(connector, day, req.mode), **meta)
                sizes, totals = evidence["sample_sizes"], evidence["session_totals"]
                emit({"type": "evidence", "session": day, "mode": req.mode, "data_mode": evidence["data_mode"],
                      # whole-session counts; *_shown = how many items the model sees as a sample
                      "ideas": totals["ideas_total"], "ideas_shown": sizes["ideas_shown"],
                      "decisions": sizes["entry_decisions_total"], "decisions_shown": sizes["entry_decisions_shown"],
                      "no_trade": evidence["no_trade_summary"]["count"], "truncated": sizes["truncated"],
                      "personal": bool(evidence["personal_trades"].get("available")), "focus": bool(focus)})
                emit({"type": "stage", "stage": "analyzing"})
                result = run_ui_logged(
                    IntelligenceRequest(domain=trade_desk.DOMAIN, task=trade_desk.TASK_ANSWER,
                                        context={"question": req.question, "evidence": evidence}),
                    cancel_flag)
                emit({"type": "result", **result.model_dump(mode="json"), "evidence_used": evidence})

            def guarded(emit, cancel_flag):
                try:
                    work(emit, cancel_flag)
                except ConnectorError as exc:
                    emit({"type": "error", "code": "MIA", "message": str(exc)})

            return thread_events(guarded, cancel)

        return StreamingResponse(
            stream_sync_events(request, inference, make_events, cancel=cancel),
            media_type="text/event-stream", headers=STREAM_HEADERS,
        )

    @app.post("/v1/market/explain", dependencies=[Depends(guard)])
    async def market_explain(req: MarketExplainRequest, request: Request) -> StreamingResponse:
        """Explain a MIA decision (the latest unless decision_id is given) with a local model."""
        cancel = threading.Event()

        def make_events():
            def work(emit, cancel_flag):
                emit({"type": "stage", "stage": "fetching"})
                connector = mia()
                if req.decision_id:
                    found = [d for d in connector.decision_history(100) if d.get("decision_id") == req.decision_id]
                    if not found:
                        emit({"type": "error", "code": "NOT_FOUND", "message": "that decision was not found in MIA's recent history"})
                        return
                    context = found[0]
                else:
                    context = connector.latest_decision()
                emit({"type": "stage", "stage": "analyzing"})
                result = run_ui_logged(
                    IntelligenceRequest(domain="market", task="explain_decision", context=context), cancel_flag)
                emit({"type": "result", **result.model_dump(mode="json")})

            def guarded(emit, cancel_flag):
                try:
                    work(emit, cancel_flag)
                except ConnectorError as exc:
                    emit({"type": "error", "code": "MIA", "message": str(exc)})

            return thread_events(guarded, cancel)

        return StreamingResponse(
            stream_sync_events(request, inference, make_events, cancel=cancel),
            media_type="text/event-stream", headers=STREAM_HEADERS,
        )

    return app
