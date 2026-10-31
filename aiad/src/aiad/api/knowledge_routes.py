"""Knowledge routes of the AIAD API (Structure B A1, T-2159: moved out of api/app.py create_app unchanged).

Two route tables over the one knowledge store (aiad/knowledge/store.py), registered by create_app at the places they
always had, so the app's route order is unchanged:
- service clients (`client_guard`, capability check, call log): /v1/knowledge/documents (publish and list), search,
  metrics, purge, intake (T-1206) and refresh (T-2143);
- AIAD's own UI (browser session `guard`): /v1/data/knowledge/search, documents, metrics.
Same paths, guards, limits and answers as before; nothing here calls a model.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request

from aiad.intelligence import request_log
from aiad.intelligence.library import find_documents, library_item
from aiad.intelligence.safety import ContextRejected, check_context
from aiad.knowledge import store as knowledge
from aiad.knowledge.contracts import KnowledgeBatch, KnowledgePurge
from aiad.security.redact import redact

_log = logging.getLogger(__name__)


def _now() -> datetime:
    """The route's clock (tests pin it)."""
    return datetime.now(UTC)


def _library_now(as_of: str | None) -> datetime:
    """The moment the library rule judges against: the search's as_of when given (future and age), else now."""
    if as_of:
        try:
            moment = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="as_of must be an ISO date-time") from exc
        if moment.tzinfo is None:
            raise HTTPException(status_code=422, detail="as_of requires an explicit timezone")
        return moment.astimezone(UTC)
    return _now()


def knowledge_search(q: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None) -> dict:
    try:
        return knowledge.search_knowledge(q, limit=limit, symbol=symbol, source_type=source_type, as_of=as_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def register_service_routes(app: FastAPI, *, client_guard: Callable, require_capability: Callable,
                            check_size: Callable, open_db: Callable, mia: Callable) -> None:
    """The service-client knowledge routes (moved from MIA, T-104): hosts publish documents and search; AIAD owns the
    store."""
    def log_call(client: str, capability: str, context: dict, result: dict, started: float,
                 status: str = "ok") -> dict | None:
        """T-117: knowledge calls appear in the Requests tab next to model requests. A call log that cannot be written
        never fails the call, but it is never silent either (T-2502): logged as a warning, and the answer says
        ``callLog: {recorded: false, reason}`` so the caller knows the Requests tab misses it."""
        try:
            conn = open_db()
            try:
                request_log.record(conn, client, capability, context, result, status=status,
                                   seconds=time.monotonic() - started)
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            reason = f"the request log could not be written ({type(exc).__name__})"
            _log.warning("knowledge_call_log_failed capability=%s client=%s error=%s", capability, client,
                         type(exc).__name__)
            return {"recorded": False, "reason": reason}
        return None

    def answer(out: dict, call_log: dict | None) -> dict:
        return {**out, "callLog": call_log} if call_log else out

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
        call_log = log_call(
            client, "knowledge/publish",
            {"documents": len(batch.documents),
             "source_types": sorted({d.source_type for d in batch.documents}),
             "source_keys": [d.source_key for d in batch.documents][:50]},
            {"status": "ok", "accepted": accepted, "rejected": [r for r in results if "rejected" in r][:20]},
            started, status="ok" if accepted or not results else "rejected")
        return answer({"client": client, "accepted": accepted, "results": results}, call_log)

    @app.get("/v1/knowledge/search")
    def knowledge_search_client(q: str = "", symbol: str | None = None, source_type: str | None = None,
                                limit: int = 5, as_of: str | None = None, news_only: bool = False,
                                history: bool = False, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "knowledge/search")
        started = time.monotonic()
        if news_only:   # the desk's library rule (T-2478): over-fetch, drop MIA's own records, future and old stories
            now = _library_now(as_of)
            cap = max(1, min(25, limit))
            if symbol and symbol.strip():   # the same tagged-then-mentioned rule the desk uses (T-2485, T-2493)
                kept = find_documents(lambda text, limit, **kw: knowledge_search(text, kw.get("symbol"), source_type, limit, as_of),
                                      symbol.strip().upper(), now, cap, per=25, history=history)[:cap]
                out = {"query": q, "limit": cap, "results": kept, "count": len(kept)}
            else:
                out = knowledge_search(q, symbol, source_type, 25, as_of)
                kept = [r for r in out.get("results") or [] if library_item(r, now, history=history)][:cap]
                out = {**out, "results": kept, "count": len(kept)}
        else:
            out = knowledge_search(q, symbol, source_type, limit, as_of)
        call_log = log_call(
            client, "knowledge/search",
            {"q": redact(q[:300]), "symbol": symbol, "source_type": source_type, "limit": limit, "as_of": as_of},
            {"status": "ok", "count": out.get("count"), "cache_hit": (out.get("cache") or {}).get("hit"),
             "results": [{"title": r.get("title"), "sourceType": r.get("sourceType"), "score": r.get("score")}
                         for r in out.get("results") or []]}, started)
        return answer(out, call_log)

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
        call_log = log_call(client, "knowledge/purge", {"source_type": body.source_type}, {"status": "ok", **out},
                            started)
        return answer(out, call_log)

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
        call_log = log_call(client, "knowledge/intake", {}, {"status": out.get("status")}, started,
                            status="ok" if out.get("status") == "OK" else "error")
        return answer(out, call_log)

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
        call_log = log_call(client, "knowledge/refresh", {}, {"status": out.get("status")}, started,
                            status="ok" if out.get("status") == "OK" else "error")
        return answer(out, call_log)


def register_ui_routes(app: FastAPI, *, guard: Callable) -> None:
    """Read-only views of the same store for AIAD's own UI (browser session token)."""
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
