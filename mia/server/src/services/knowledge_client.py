"""MIA's side of the knowledge store, which lives in AIAD (moved 4 Oct 2026, T-104).

MIA decides WHAT is worth remembering (news it ingested, market events, ticker snapshots, Orchestrator
evidence, research documents) and publishes it to AIAD's knowledge API; searches are answered by AIAD.
Orchestrator decision evidence is pulled by AIAD itself (aiad-knowledge-intake timer).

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
            "reason": reason, "retrieval": {"provider": "AIAD"}}


def publish(documents: list[dict]) -> dict:
    """Send documents to AIAD in batches. Returns {"accepted", "rejected", "locked"}."""
    accepted = rejected = 0
    results: list[dict] = []
    if not ai_gateway.configured():
        return {"accepted": 0, "rejected": 0, "locked": True, "reason": "AIAD not configured", "results": []}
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
            source_type="market_news", source_key=item_id, title=str(item.get("title") or ""),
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


def _market_event_documents(conn: sqlite3.Connection, limit: int = 500) -> list[dict]:
    rows = conn.execute("""SELECT event_key, symbol, capture_date, captured_at, headline, ai_summary, impact,
        confidence, related_companies, tags, source, payload_json FROM market_events
        ORDER BY captured_at DESC LIMIT ?""", (limit,)).fetchall()
    docs = []
    for row in rows:
        payload = json.loads(row[11] or "{}")
        docs.append(_document(
            source_type="market_event", source_key=str(row[0]), title=str(row[4] or ""),
            body=" ".join([str(row[4] or ""), str(row[5] or ""), f"impact: {row[6]}", f"confidence: {row[7]}",
                           f"tickers: {row[1]}", f"tags: {row[9]}", f"source: {row[10]}"]),
            symbol=str(row[1] or ""), source_name=str(row[10] or "market"),
            published_at=str(row[3] or row[2] or _now_iso()), url=str(payload.get("url") or ""),
            metadata={"eventKey": row[0], "captureDate": row[2], "impact": row[6], "confidence": row[7],
                      "relatedCompanies": json.loads(row[8] or "[]"), "tags": json.loads(row[9] or "[]")}))
    return docs


def _ticker_snapshot_documents(conn: sqlite3.Connection, limit: int) -> list[dict]:
    rows = conn.execute("""SELECT symbol, company_name, exchange, last_signal, last_confidence, last_event_at,
        current_price, day_change_pct, support, resistance, last_snapshot, updated_at FROM ticker_universe
        WHERE active = 1 ORDER BY COALESCE(last_analyzed_at, updated_at) DESC LIMIT ?""", (limit,)).fetchall()
    docs = []
    for row in rows:
        symbol = str(row[0] or "").strip().upper()
        if not symbol:
            continue
        try:
            snap = json.loads(row[10] or "{}") if row[10] else {}
        except ValueError:
            snap = {}
        published_at = str(row[5] or row[11] or _now_iso())
        parts = [f"symbol: {symbol}", f"company: {row[1] or symbol}", f"exchange: {row[2] or 'NSE'}",
                 f"signal: {row[3] or 'WATCH'}", f"confidence: {round(float(row[4] or 0.0), 4)}"]
        for label, value in (("price", row[6]), ("day_change_pct", row[7]), ("support", row[8]), ("resistance", row[9])):
            if value is not None:
                parts.append(f"{label}: {value}")
        for key in ("summary", "trend"):
            text = str(snap.get(key) or (snap.get("note") if key == "summary" else "") or "").strip()
            if text:
                parts.append(f"{key}: {text}")
        docs.append(_document(
            source_type="ticker_snapshot", source_key=f"{symbol}:snapshot:{published_at[:10]}",
            title=f"{symbol} ticker snapshot", body=" | ".join(parts), symbol=symbol,
            source_name="ticker_intelligence", published_at=published_at,
            metadata={"companyName": row[1] or symbol, "exchange": row[2] or "NSE", "signal": row[3] or "WATCH",
                      "confidence": float(row[4] or 0.0), "currentPrice": row[6], "dayChangePct": row[7],
                      "support": row[8], "resistance": row[9], "snapshotPresent": bool(snap)}))
    return docs


def sync_knowledge(snapshot_limit: int = 300) -> dict:
    """Publish MIA's persisted market events and active ticker snapshots to AIAD."""
    docs: list[dict] = []
    try:
        with _connect_db() as conn:
            for builder, arg in ((_market_event_documents, 500), (_ticker_snapshot_documents, max(1, min(1000, int(snapshot_limit))))):
                try:
                    docs += builder(conn, arg)
                except sqlite3.OperationalError as exc:
                    if "no such table" not in str(exc).lower():
                        raise
    except sqlite3.OperationalError as exc:
        return {"status": "locked", "error": type(exc).__name__, "metrics": get_metrics()}
    result = publish(docs)
    return {"status": "unavailable" if result["locked"] else "ok", "published": result["accepted"],
            "rejected": result.get("rejected", 0),
            "snapshotDocumentsIndexed": sum(1 for d in docs if d["source_type"] == "ticker_snapshot"),
            "metrics": get_metrics()}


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
    return body if body is not None else _empty(query, limit, "AIAD knowledge service unavailable")


def list_documents(limit: int = 20, symbol: str | None = None, source_type: str | None = None) -> dict:
    body = _get("/v1/knowledge/documents", {"limit": limit, "symbol": symbol, "source_type": source_type})
    return body if body is not None else {"count": 0, "items": [], "status": "unavailable"}


def get_metrics() -> dict:
    body = _get("/v1/knowledge/metrics", {}, timeout=5.0)
    if body is not None:
        return {**body, "provider": "AIAD"}
    return {"service": "aiad-knowledge", "provider": "AIAD", "status": "unavailable", "offline": True,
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


def aiad_jobs() -> list[dict]:
    """AIAD's scheduled jobs for MIA's Batch page; one UNAVAILABLE row when AIAD cannot be asked."""
    body = _get("/v1/operations/jobs", {}, timeout=5.0)
    if body is None:
        return [{"id": "aiad-jobs", "name": "AIAD jobs (evidence intake, daily reference)", "owner": "AIAD",
                 "status": "UNAVAILABLE", "history": [], "result": {},
                 "coverage": "AIAD is not configured or not reachable; its jobs cannot be shown."}]
    return list(body.get("jobs") or [])
