"""MIA's side of the knowledge store, which lives in AIAD (moved 4 Oct 2026, T-104).

MIA publishes what it produces itself (news snapshots it ingested, research documents) to AIAD's knowledge
API; searches are answered by AIAD. Orchestrator decision evidence is pulled by AIAD itself (aiad-knowledge-intake),
and AIAD refreshes its index after the close (T-2143); the server's manual bulk republish is retired (T-2149).

When AIAD is unavailable: publishing returns {"locked": True} so callers retry later, searches return an
empty, explicitly unavailable result, and metrics say "offline". Deterministic MIA features never depend
on it.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone

import httpx

from src.services import ai_gateway
from src.services.wealth_db import connect_db, db_path

log = logging.getLogger(__name__)
_BATCH = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect_db(timeout: float | None = None) -> sqlite3.Connection:
    """MIA's own database (intake queue / checkpoints). Knowledge documents are not stored here."""
    return connect_db(db_path(), timeout=3 if timeout is None else timeout)


def ensure_rag_schema(timeout: float | None = None) -> bool:
    """Kept for the startup hook: the store's schema belongs to AIAD."""
    return True


def _empty(query: str, limit: int, reason: str) -> dict:
    return {"query": query, "limit": limit, "count": 0, "results": [], "status": "unavailable",
            "reason": reason, "retrieval": {"provider": "local AI"}}


def publish(documents: list[dict]) -> dict:
    """Send documents to AIAD in batches. Returns {"accepted", "rejected", "locked"}."""
    accepted = rejected = 0
    results: list[dict] = []
    if not ai_gateway.configured():
        return {"accepted": 0, "rejected": 0, "locked": True, "reason": "AI service not configured", "results": []}
    for start in range(0, len(documents), _BATCH):
        batch = documents[start:start + _BATCH]
        try:
            r = ai_gateway.request("POST", "/v1/knowledge/documents", json={"documents": batch}, timeout=30.0)
            r.raise_for_status()
            body = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("knowledge publish to AIAD failed: %s", type(exc).__name__)
            return {"accepted": accepted, "rejected": rejected, "locked": True, "reason": type(exc).__name__,
                    "results": results}
        accepted += int(body.get("accepted", 0))
        results += list(body.get("results", []))
        rejected += sum(1 for item in body.get("results", []) if "rejected" in item)
    return {"accepted": accepted, "rejected": rejected, "locked": False, "results": results}


def _document(*, source_type: str, source_key: str, title: str, body: str, metadata: dict | None = None,
              symbol: str = "", source_name: str = "", published_at: str = "", url: str = "") -> dict:
    return {"source_type": str(source_type or "generic").strip().lower(), "source_key": str(source_key)[:300],
            "title": str(title or "")[:500], "body": str(body or "")[:60000] or str(title or "-"),
            "symbol": str(symbol or "")[:40], "source_name": str(source_name or "")[:200],
            "published_at": str(published_at or "")[:40], "url": str(url or "")[:1000],
            "metadata": json.loads(json.dumps(metadata or {}, default=str))}


def ingest_document(**fields) -> dict:
    doc = _document(**fields)
    result = publish([doc])
    first = (result.get("results") or [{}])[0]
    out = {"documentId": f"{doc['source_type']}:{doc['source_key']}", "indexedAt": _now_iso(),
           "chunkCount": 0, **{k: v for k, v in first.items() if k != "sourceKey"},
           "updated": result["accepted"] > 0, "locked": result["locked"]}
    if result.get("rejected"):
        out["rejected"] = True
    return out


def index_market_snapshot(snapshot: dict) -> dict:
    """Publish MIA's ingested news items (MIA decides the document shape)."""
    docs = []
    for item in snapshot.get("items") or []:
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            continue
        symbols = [str(t or "").strip().upper() for t in (item.get("tickers") or []) if str(t or "").strip()]
        verification = item.get("verification") or {}
        docs.append(_document(
            # T-2493: one name for news in AIAD's library ('market_news' was the server's old copy; AIAD files any
            # 'market_news' it still receives as 'news')
            source_type="news", source_key=item_id, title=str(item.get("title") or ""),
            body=" ".join([str(item.get("description") or ""), str(item.get("whyThisCall") or ""),
                           " ".join(str(v) for v in (item.get("macroFactors") or [])[:6]),
                           " ".join(str(v) for v in verification.get("sources", [])[:6]),
                           " ".join(str(v) for v in (item.get("aiPreview") or {}).get("keyTakeaways", [])[:6])]),
            metadata={"signal": item.get("signal"), "confidence": item.get("confidence"),
                      "rankScore": item.get("rankScore"), "sourceCount": verification.get("sourceCount"),
                      "clusterSize": verification.get("clusterSize"), "tags": item.get("macroFactors") or [],
                      "region": item.get("region"), "marketCapBucket": item.get("marketCapBucket"),
                      "relatedCompanies": verification.get("sources", [])},
            symbol=symbols[0] if symbols else "", source_name=str(item.get("source") or ""),
            url=str(item.get("link") or ""),
            published_at=str(item.get("publishedAt") or snapshot.get("fetched_at") or _now_iso())))
    result = publish(docs) if docs else {"accepted": 0, "locked": False}
    return {"itemsIndexed": len(docs), "documentsUpdated": result["accepted"], "locked": result["locked"]}


def _get(path: str, params: dict, timeout: float = 10.0) -> dict | None:
    if not ai_gateway.configured():
        return None
    try:
        r = ai_gateway.request("GET", path, params={k: v for k, v in params.items() if v not in (None, "")},
                               timeout=timeout)
        if r.status_code == 422:
            raise ValueError(r.json().get("detail", "invalid request"))
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as exc:
        log.info("knowledge request to AIAD failed: %s", type(exc).__name__)
        return None


def search_knowledge(query: str, *, limit: int = 5, symbol: str | None = None, source_type: str | None = None,
                     as_of=None) -> dict:
    if as_of is not None and not isinstance(as_of, str):
        as_of = as_of.isoformat()
    if as_of:
        parsed = datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("as_of requires an explicit timezone")
    body = _get("/v1/knowledge/search", {"q": query or "", "limit": max(1, min(25, int(limit or 5))),
                                         "symbol": symbol, "source_type": source_type, "as_of": as_of})
    return body if body is not None else _empty(query, limit, "AI knowledge service unavailable")


def list_documents(limit: int = 20, symbol: str | None = None, source_type: str | None = None) -> dict:
    body = _get("/v1/knowledge/documents", {"limit": limit, "symbol": symbol, "source_type": source_type})
    return body if body is not None else {"count": 0, "items": [], "status": "unavailable"}


def get_metrics() -> dict:
    body = _get("/v1/knowledge/metrics", {}, timeout=5.0)
    if body is not None:
        return {**body, "provider": "local AI"}
    return {"service": "aiad-knowledge", "provider": "local AI", "status": "unavailable", "offline": True,
            "documents": {"count": 0, "chunks": 0, "queryCacheEntries": 0, "latestIndexedAt": None,
                          "latestIndexedAgeSeconds": None, "sourceTypes": []}}


def purge_source_type(source_type: str) -> dict:
    if not ai_gateway.configured():
        return {"sourceType": source_type, "documents": 0, "locked": True}
    try:
        r = ai_gateway.request("POST", "/v1/knowledge/purge", json={"source_type": source_type}, timeout=30.0)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        return {"sourceType": source_type, "documents": 0, "locked": True, "error": type(exc).__name__}


def _read_aiad_jobs(_key=None) -> list[dict]:
    body = _get("/v1/operations/jobs", {}, timeout=5.0)
    if body is None:
        return [{"id": "aiad-jobs", "name": "AI jobs (evidence intake, daily reference)", "owner": "MarketMind AI",
                 "status": "UNAVAILABLE", "history": [], "result": {},
                 "coverage": "The AI service is not configured or not reachable; its jobs cannot be shown."}]
    return list(body.get("jobs") or [])


# T-3288 (in-app timing 9 Nov 19:06: /operations/batches 573 ms; 11 Nov 05:28: 883 ms): every Jobs read asked the AI
# service for its job list while it waited (up to 5 s; slow while the AI service starts after the night rest or is
# busy with its news run). The answer is kept JOBS_FRESH_SECONDS and, up to JOBS_STALE_SECONDS, served at once while ONE
# background read replaces it (src/core/swr.py); each job row carries the AI service's own run times. Keyed on whether
# the AI service is configured, so a configuration change is never served from before it.
JOBS_FRESH_SECONDS = 30.0
JOBS_STALE_SECONDS = 900.0
_JOBS = None


def aiad_jobs() -> list[dict]:
    """AIAD's scheduled jobs for MIA's Batch page; one UNAVAILABLE row when AIAD cannot be asked."""
    global _JOBS
    if _JOBS is None:
        from src.core.swr import SWRCache
        _JOBS = SWRCache("aiad-jobs", _read_aiad_jobs, fresh_seconds=JOBS_FRESH_SECONDS,
                         stale_seconds=JOBS_STALE_SECONDS, max_keys=2)
    return [dict(job) for job in _JOBS.get(ai_gateway.configured()).value]
