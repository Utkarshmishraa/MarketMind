from __future__ import annotations

import html
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from hashlib import sha1
from typing import Any

import httpx

from src.services.knowledge_client import ingest_document, search_knowledge
from src.services.wealth_db import connect_db, db_path as _shared_db_path

_log = logging.getLogger(__name__)


_DOC_FETCH_TIMEOUT_SECONDS = float(os.environ.get("RESEARCH_DOC_FETCH_TIMEOUT_SECONDS", "12"))
_DOC_FETCH_DEADLINE_SECONDS = float(os.environ.get("RESEARCH_DOC_FETCH_DEADLINE_SECONDS", "30"))   # F-8: wall clock for the whole fetch (slow-drip guard)
_SUPPORTED_EVENT_TYPES = {
    "exchange_filing",
    "annual_report",
    "quarterly_result",
    "investor_presentation",
    "transcript",
    "press_release",
    "news",
}


def _db_path() -> str:
    return _shared_db_path()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_research_schema() -> None:
    path = _db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with connect_db(path, timeout=15) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS research_company_profiles (
                symbol TEXT PRIMARY KEY,
                company_name TEXT NOT NULL,
                sector TEXT NOT NULL DEFAULT '',
                industry TEXT NOT NULL DEFAULT '',
                business_summary TEXT NOT NULL DEFAULT '',
                products_json TEXT NOT NULL DEFAULT '[]',
                competitors_json TEXT NOT NULL DEFAULT '[]',
                management_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS research_documents (
                symbol TEXT NOT NULL,
                document_id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_name TEXT NOT NULL DEFAULT '',
                source_key TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                event_label TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0,
                url TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                entity_facts_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS research_fundamental_snapshots (
                symbol TEXT NOT NULL,
                period_end TEXT NOT NULL,
                revenue REAL,
                pat REAL,
                eps REAL,
                roe REAL,
                roce REAL,
                debt_to_equity REAL,
                operating_margin REAL,
                promoter_holding REAL,
                fii_holding REAL,
                dii_holding REAL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                PRIMARY KEY(symbol, period_end)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_research_docs_symbol ON research_documents(symbol, published_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_research_docs_type ON research_documents(source_type, published_at DESC)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_research_fundamentals_symbol ON research_fundamental_snapshots(symbol, period_end DESC)"
        )
        conn.commit()


def _normalize_symbol(symbol: str) -> str:
    value = re.sub(r"[^A-Za-z0-9\-]", "", str(symbol or "").upper()).strip()
    if not value:
        raise ValueError("symbol is required")
    return value


def _normalize_source_type(source_type: str) -> str:
    normalized = re.sub(r"[^a-z0-9_]", "_", str(source_type or "").strip().lower())
    return normalized or "exchange_filing"


def _derive_event_label(source_type: str, title: str) -> str:
    source = _normalize_source_type(source_type)
    if source in {"annual_report", "quarterly_result", "investor_presentation"}:
        return "financial_update"
    if source in {"transcript", "press_release"}:
        return "management_update"
    if source == "exchange_filing":
        return "regulatory_filing"
    title_lc = str(title or "").lower()
    if "shareholding" in title_lc:
        return "ownership_change"
    if "board" in title_lc or "meeting" in title_lc:
        return "corporate_action"
    return "market_event"


def _strip_html(raw: str) -> str:
    text = re.sub(r"<script.*?>.*?</script>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style.*?>.*?</style>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


_MAX_DOC_BYTES = 2 * 1024 * 1024
_MAX_REDIRECTS = 3


def _public_https_url(url: str) -> str:
    """T-089 (SSRF): only https URLs whose host resolves to public addresses may be fetched."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Only public https document URLs can be fetched")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError("Document host does not resolve") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global or address.is_multicast:
            raise ValueError("Document URL points to a private or local address")
    return url


def _pinned_request(url: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """Codex review of T-089 (DNS rebinding): resolve and verify once, then connect to that exact address.
    The URL's host becomes the verified IP; the real name goes in Host and is used for TLS (SNI + certificate
    check), so HTTPX never resolves the name a second time."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit, urlunsplit

    _public_https_url(url)
    parts = urlsplit(url)
    infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    address = ipaddress.ip_address(infos[0][4][0])
    if not address.is_global or address.is_multicast:   # re-check the address actually used
        raise ValueError("Document URL points to a private or local address")
    host = f"[{address}]" if address.version == 6 else str(address)
    netloc = f"{host}:{parts.port}" if parts.port else host
    pinned = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    host_header = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
    return pinned, {"Host": host_header}, {"sni_hostname": parts.hostname}


def _fetch_url_text(url: str) -> tuple[str, list[str]]:
    warnings: list[str] = []
    target = str(url or "").strip()
    if not target:
        return "", warnings
    import time
    deadline = time.monotonic() + _DOC_FETCH_DEADLINE_SECONDS
    # F-8: trust_env=False so an HTTPS_PROXY in the environment cannot bypass the IP pinning above
    with httpx.Client(timeout=_DOC_FETCH_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            # every hop is re-checked and pinned to the verified address (no second DNS lookup at connect)
            pinned, headers, extensions = _pinned_request(target)
            with client.stream("GET", pinned, headers=headers, extensions=extensions) as streamed:
                if streamed.is_redirect:
                    target = str(httpx.URL(target).join(streamed.headers.get("location", "")))
                    continue
                streamed.raise_for_status()
                body = bytearray()
                for chunk in streamed.iter_bytes():
                    body.extend(chunk)
                    if time.monotonic() > deadline:
                        raise ValueError("Document fetch exceeded its time limit")
                    if len(body) > _MAX_DOC_BYTES:
                        raise ValueError("Document is larger than 2 MB")
                # iter_bytes() already decompressed the body; drop content-encoding so it is not decoded twice
                plain = {k: v for k, v in streamed.headers.items() if k.lower() not in ("content-encoding", "content-length")}
                response = httpx.Response(streamed.status_code, headers=plain, content=bytes(body),
                                          request=streamed.request)
            break
        else:
            raise ValueError("Too many redirects")
        content_type = str(response.headers.get("content-type") or "").lower()
        if "pdf" in content_type:
            warnings.append("pdf_fetch_detected: provide extracted body text for high-quality indexing")
            return "", warnings
        if "html" in content_type or target.lower().endswith((".htm", ".html")):
            return _strip_html(response.text), warnings
        return re.sub(r"\s+", " ", response.text).strip(), warnings


def _split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if not cleaned:
        return []
    return [part.strip() for part in re.split(r"(?<=[\.\!\?])\s+", cleaned) if part.strip()]


def _summarize_text(text: str) -> str:
    sentences = _split_sentences(text)
    if not sentences:
        return ""
    summary = " ".join(sentences[:3])
    return summary[:1000]


def _extract_entity_facts(text: str) -> dict[str, Any]:
    text_lc = str(text or "").lower()
    pct_matches = [float(match) for match in re.findall(r"(-?\d+(?:\.\d+)?)\s*%", text_lc)[:15]]
    rupee_mentions = [match for match in re.findall(r"(?:rs|inr|₹)\s*([0-9][0-9,\.]*)", text_lc)[:15]]
    keywords = {
        "revenue": "revenue" in text_lc or "sales" in text_lc,
        "pat": "pat" in text_lc or "profit after tax" in text_lc,
        "margin": "margin" in text_lc or "ebitda" in text_lc,
        "debt": "debt" in text_lc or "borrow" in text_lc,
        "guidance": "guidance" in text_lc or "outlook" in text_lc,
        "fii_dii": "fii" in text_lc or "dii" in text_lc,
    }
    return {
        "percentages": pct_matches,
        "rupeeMentions": rupee_mentions,
        "keywordHits": keywords,
    }


def upsert_company_profile(
    *,
    symbol: str,
    company_name: str,
    sector: str = "",
    industry: str = "",
    business_summary: str = "",
    products: list[str] | None = None,
    competitors: list[str] | None = None,
    management: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    now_iso = _now_iso()
    profile = {
        "symbol": symbol_up,
        "companyName": str(company_name or symbol_up).strip(),
        "sector": str(sector or "").strip(),
        "industry": str(industry or "").strip(),
        "businessSummary": str(business_summary or "").strip(),
        "products": [str(item).strip() for item in (products or []) if str(item).strip()],
        "competitors": [str(item).strip() for item in (competitors or []) if str(item).strip()],
        "management": [str(item).strip() for item in (management or []) if str(item).strip()],
        "metadata": dict(metadata or {}),
        "updatedAt": now_iso,
    }
    with connect_db(_db_path(), timeout=15) as conn:
        conn.execute(
            """
            INSERT INTO research_company_profiles
            (symbol, company_name, sector, industry, business_summary, products_json, competitors_json, management_json, metadata_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                company_name = excluded.company_name,
                sector = excluded.sector,
                industry = excluded.industry,
                business_summary = excluded.business_summary,
                products_json = excluded.products_json,
                competitors_json = excluded.competitors_json,
                management_json = excluded.management_json,
                metadata_json = excluded.metadata_json,
                updated_at = excluded.updated_at
            """,
            (
                profile["symbol"],
                profile["companyName"],
                profile["sector"],
                profile["industry"],
                profile["businessSummary"],
                json.dumps(profile["products"], ensure_ascii=True),
                json.dumps(profile["competitors"], ensure_ascii=True),
                json.dumps(profile["management"], ensure_ascii=True),
                json.dumps(profile["metadata"], ensure_ascii=True, sort_keys=True),
                now_iso,
            ),
        )
        conn.commit()
    return profile


def ingest_company_document(
    *,
    symbol: str,
    source_type: str,
    source_name: str,
    title: str,
    body: str | None,
    url: str | None,
    published_at: str | None,
    metadata: dict[str, Any] | None,
    source_key: str | None = None,
) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    source_type_norm = _normalize_source_type(source_type)
    if source_type_norm not in _SUPPORTED_EVENT_TYPES:
        source_type_norm = "exchange_filing"
    title_clean = str(title or "").strip()
    if len(title_clean) < 3:
        raise ValueError("title must have at least 3 characters")

    warnings: list[str] = []
    content = str(body or "").strip()
    if not content and url:
        fetched, fetch_warnings = _fetch_url_text(str(url))
        content = fetched
        warnings.extend(fetch_warnings)
    if not content:
        raise ValueError("body text is required; provide extracted text for PDF or unavailable sources")

    summary = _summarize_text(content)
    entity_facts = _extract_entity_facts(content)
    now_iso = _now_iso()
    published = str(published_at or now_iso).strip()
    doc_key = str(source_key or "").strip()
    if not doc_key:
        doc_key = sha1(f"{symbol_up}|{source_type_norm}|{title_clean}|{published}".encode("utf-8")).hexdigest()[:20]
    rag_result = ingest_document(
        source_type=source_type_norm,
        source_key=f"{symbol_up}:{doc_key}",
        title=title_clean,
        body=content,
        metadata=dict(metadata or {}),
        symbol=symbol_up,
        source_name=str(source_name or "").strip(),
        published_at=published,
        url=str(url or "").strip(),
    )
    document_id = str(rag_result.get("documentId") or "")
    if not document_id:
        raise ValueError("failed to index document into RAG")

    with connect_db(_db_path(), timeout=15) as conn:
        conn.execute(
            """
            INSERT INTO research_documents
            (symbol, document_id, source_type, source_name, source_key, title, summary, event_label, confidence, url, published_at, metadata_json, entity_facts_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(document_id) DO UPDATE SET
                symbol = excluded.symbol,
                source_type = excluded.source_type,
                source_name = excluded.source_name,
                source_key = excluded.source_key,
                title = excluded.title,
                summary = excluded.summary,
                event_label = excluded.event_label,
                confidence = excluded.confidence,
                url = excluded.url,
                published_at = excluded.published_at,
                metadata_json = excluded.metadata_json,
                entity_facts_json = excluded.entity_facts_json,
                updated_at = excluded.updated_at
            """,
            (
                symbol_up,
                document_id,
                source_type_norm,
                str(source_name or "").strip(),
                doc_key,
                title_clean,
                summary,
                _derive_event_label(source_type_norm, title_clean),
                0.72,
                str(url or "").strip(),
                published,
                json.dumps(dict(metadata or {}), ensure_ascii=True, sort_keys=True),
                json.dumps(entity_facts, ensure_ascii=True, sort_keys=True),
                now_iso,
                now_iso,
            ),
        )
        conn.commit()

    return {
        "symbol": symbol_up,
        "documentId": document_id,
        "chunkCount": int(rag_result.get("chunkCount") or 0),
        "updated": bool(rag_result.get("updated")),
        "indexedAt": str(rag_result.get("indexedAt") or now_iso),
        "summary": summary,
        "entityFacts": entity_facts,
        "warnings": warnings,
    }


def upsert_fundamental_snapshot(symbol: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    period_end = str(payload.get("periodEnd") or "").strip()
    if not period_end:
        raise ValueError("periodEnd is required")
    now_iso = _now_iso()
    with connect_db(_db_path(), timeout=15) as conn:
        conn.execute(
            """
            INSERT INTO research_fundamental_snapshots
            (symbol, period_end, revenue, pat, eps, roe, roce, debt_to_equity, operating_margin, promoter_holding, fii_holding, dii_holding, metadata_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, period_end) DO UPDATE SET
                revenue = excluded.revenue,
                pat = excluded.pat,
                eps = excluded.eps,
                roe = excluded.roe,
                roce = excluded.roce,
                debt_to_equity = excluded.debt_to_equity,
                operating_margin = excluded.operating_margin,
                promoter_holding = excluded.promoter_holding,
                fii_holding = excluded.fii_holding,
                dii_holding = excluded.dii_holding,
                metadata_json = excluded.metadata_json,
                updated_at = excluded.updated_at
            """,
            (
                symbol_up,
                period_end,
                payload.get("revenue"),
                payload.get("pat"),
                payload.get("eps"),
                payload.get("roe"),
                payload.get("roce"),
                payload.get("debtToEquity"),
                payload.get("operatingMargin"),
                payload.get("promoterHolding"),
                payload.get("fiiHolding"),
                payload.get("diiHolding"),
                json.dumps(payload.get("metadata") or {}, ensure_ascii=True, sort_keys=True),
                now_iso,
            ),
        )
        conn.commit()
    return get_company_fundamentals(symbol_up)


def _score_linear(value: float | None, min_value: float, max_value: float) -> float:
    if value is None:
        return 0.0
    if max_value <= min_value:
        return 0.0
    clipped = max(min_value, min(max_value, float(value)))
    return ((clipped - min_value) / (max_value - min_value)) * 100.0


def _pct_growth(current: float | None, previous: float | None) -> float | None:
    if current is None or previous in (None, 0):
        return None
    return ((float(current) - float(previous)) / abs(float(previous))) * 100.0


def _score_fundamentals(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    if not snapshots:
        return {
            "overall": 0.0,
            "growth": 0.0,
            "profitability": 0.0,
            "balanceSheet": 0.0,
            "ownershipTrend": 0.0,
            "coverage": 0.0,
            "checks": [],
        }
    latest = snapshots[0]
    previous = snapshots[1] if len(snapshots) > 1 else None

    rev_growth = _pct_growth(latest.get("revenue"), previous.get("revenue") if previous else None)
    pat_growth = _pct_growth(latest.get("pat"), previous.get("pat") if previous else None)
    growth = (
        (_score_linear(rev_growth, -20, 25) + _score_linear(pat_growth, -20, 30)) / 2
        if rev_growth is not None or pat_growth is not None
        else 0.0
    )
    profitability = (
        _score_linear(latest.get("roe"), 5, 30) * 0.45
        + _score_linear(latest.get("roce"), 6, 35) * 0.35
        + _score_linear(latest.get("operatingMargin"), 5, 35) * 0.20
    )
    debt_score = 100.0 - _score_linear(latest.get("debtToEquity"), 0, 2.5)
    balance_sheet = max(0.0, debt_score)
    ownership_delta = 0.0
    if previous:
        fii_delta = (latest.get("fiiHolding") or 0.0) - (previous.get("fiiHolding") or 0.0)
        dii_delta = (latest.get("diiHolding") or 0.0) - (previous.get("diiHolding") or 0.0)
        promoter_delta = (latest.get("promoterHolding") or 0.0) - (previous.get("promoterHolding") or 0.0)
        ownership_delta = fii_delta + dii_delta + promoter_delta * 0.25
    ownership = _score_linear(ownership_delta, -6, 6)

    coverage_fields = [
        latest.get("revenue"),
        latest.get("pat"),
        latest.get("roe"),
        latest.get("roce"),
        latest.get("debtToEquity"),
        latest.get("operatingMargin"),
        latest.get("promoterHolding"),
        latest.get("fiiHolding"),
        latest.get("diiHolding"),
    ]
    coverage = (sum(1 for value in coverage_fields if value is not None) / len(coverage_fields)) * 100.0

    overall = (
        growth * 0.30
        + profitability * 0.30
        + balance_sheet * 0.20
        + ownership * 0.20
    ) * (0.55 + (coverage / 100.0) * 0.45)
    checks = [
        {"name": "revenue_growth_pct", "value": rev_growth, "status": "ok" if (rev_growth or 0) > 0 else "weak"},
        {"name": "pat_growth_pct", "value": pat_growth, "status": "ok" if (pat_growth or 0) > 0 else "weak"},
        {"name": "roe", "value": latest.get("roe"), "status": "ok" if (latest.get("roe") or 0) >= 14 else "watch"},
        {
            "name": "debt_to_equity",
            "value": latest.get("debtToEquity"),
            "status": "ok" if (latest.get("debtToEquity") or 99) <= 0.7 else "watch",
        },
        {
            "name": "ownership_trend_delta",
            "value": ownership_delta,
            "status": "ok" if ownership_delta > 0 else "watch",
        },
    ]
    return {
        "overall": round(max(0.0, min(100.0, overall)), 2),
        "growth": round(max(0.0, min(100.0, growth)), 2),
        "profitability": round(max(0.0, min(100.0, profitability)), 2),
        "balanceSheet": round(max(0.0, min(100.0, balance_sheet)), 2),
        "ownershipTrend": round(max(0.0, min(100.0, ownership)), 2),
        "coverage": round(max(0.0, min(100.0, coverage)), 2),
        "checks": checks,
    }


def _row_to_snapshot(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "periodEnd": row[0],
        "revenue": row[1],
        "pat": row[2],
        "eps": row[3],
        "roe": row[4],
        "roce": row[5],
        "debtToEquity": row[6],
        "operatingMargin": row[7],
        "promoterHolding": row[8],
        "fiiHolding": row[9],
        "diiHolding": row[10],
        "metadata": json.loads(row[11] or "{}"),
    }


def get_company_fundamentals(symbol: str) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    with connect_db(_db_path(), timeout=15) as conn:
        rows = conn.execute(
            """
            SELECT period_end, revenue, pat, eps, roe, roce, debt_to_equity, operating_margin,
                   promoter_holding, fii_holding, dii_holding, metadata_json, updated_at
            FROM research_fundamental_snapshots
            WHERE symbol = ?
            ORDER BY period_end DESC
            LIMIT 12
            """,
            (symbol_up,),
        ).fetchall()
    snapshots = [_row_to_snapshot(row) for row in rows]
    score = _score_fundamentals(snapshots)
    return {
        "symbol": symbol_up,
        "snapshots": snapshots,
        "score": score,
        "updatedAt": rows[0][12] if rows else None,
    }


def _load_company_profile(symbol: str) -> dict[str, Any] | None:
    with connect_db(_db_path(), timeout=15) as conn:
        row = conn.execute(
            """
            SELECT symbol, company_name, sector, industry, business_summary, products_json, competitors_json, management_json, metadata_json, updated_at
            FROM research_company_profiles
            WHERE symbol = ?
            """,
            (_normalize_symbol(symbol),),
        ).fetchone()
    if not row:
        return None
    return {
        "symbol": row[0],
        "companyName": row[1],
        "sector": row[2],
        "industry": row[3],
        "businessSummary": row[4],
        "products": json.loads(row[5] or "[]"),
        "competitors": json.loads(row[6] or "[]"),
        "management": json.loads(row[7] or "[]"),
        "metadata": json.loads(row[8] or "{}"),
        "updatedAt": row[9],
    }


def get_company_timeline(symbol: str, limit: int = 25, source_type: str | None = None) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    safe_limit = max(1, min(100, int(limit)))
    params: list[Any] = [symbol_up]
    where = ["symbol = ?"]
    if source_type:
        where.append("source_type = ?")
        params.append(_normalize_source_type(source_type))
    with connect_db(_db_path(), timeout=15) as conn:
        rows = conn.execute(
            f"""
            SELECT document_id, source_type, source_name, title, summary, url, published_at, event_label, confidence
            FROM research_documents
            WHERE {' AND '.join(where)}
            ORDER BY published_at DESC, updated_at DESC
            LIMIT ?
            """,
            (*params, safe_limit),
        ).fetchall()
    return {
        "symbol": symbol_up,
        "count": len(rows),
        "items": [
            {
                "documentId": row[0],
                "sourceType": row[1],
                "sourceName": row[2],
                "title": row[3],
                "summary": row[4],
                "url": row[5],
                "publishedAt": row[6],
                "eventLabel": row[7],
                "confidence": float(row[8] or 0.0),
                "citations": [],
            }
            for row in rows
        ],
    }


def get_company_overview(symbol: str, limit: int = 8) -> dict[str, Any]:
    ensure_research_schema()
    symbol_up = _normalize_symbol(symbol)
    profile = _load_company_profile(symbol_up)
    fundamentals = get_company_fundamentals(symbol_up)
    timeline = get_company_timeline(symbol_up, limit=limit)
    with connect_db(_db_path(), timeout=15) as conn:
        source_rows = conn.execute(
            """
            SELECT source_type, COUNT(1)
            FROM research_documents
            WHERE symbol = ?
            GROUP BY source_type
            ORDER BY COUNT(1) DESC, source_type ASC
            """,
            (symbol_up,),
        ).fetchall()
    return {
        "symbol": symbol_up,
        "profile": profile,
        "fundamentals": fundamentals["score"] if fundamentals["snapshots"] else None,
        "documentCoverage": {
            "count": sum(int(row[1] or 0) for row in source_rows),
            "sourceTypes": [{"sourceType": row[0], "count": int(row[1] or 0)} for row in source_rows],
        },
        "latestEvents": timeline["items"],
    }


def ask_company(symbol: str, query: str, limit: int = 5) -> dict[str, Any]:
    symbol_up = _normalize_symbol(symbol)
    query_text = str(query or "").strip()
    if not query_text:
        raise ValueError("query is required")
    retrieval = search_knowledge(query_text, symbol=symbol_up, limit=max(1, min(10, int(limit))))
    results = retrieval.get("results") or []
    if not results:
        fallback = search_knowledge(symbol_up, symbol=symbol_up, limit=max(1, min(10, int(limit))))
        fallback_results = fallback.get("results") or []
        if fallback_results:
            retrieval = fallback
            results = fallback_results
    if not results:
        timeline = get_company_timeline(symbol_up, limit=3)
        timeline_items = timeline.get("items") or []
        timeline_citations = [
            {
                "chunkId": None,
                "chunkIndex": 0,
                "excerpt": str(item.get("summary") or item.get("title") or "")[:260],
                "score": float(item.get("confidence") or 0) / 100.0,
                "sourceName": item.get("sourceName") or item.get("sourceType"),
                "url": item.get("url") or "",
            }
            for item in timeline_items
        ]
        if timeline_citations:
            return {
                "symbol": symbol_up,
                "query": query_text,
                "answer": f"RAG retrieval returned no direct match. Latest company evidence: {timeline_citations[0]['excerpt']}",
                "confidence": round(float(timeline_items[0].get("confidence") or 0.0), 1),
                "citations": timeline_citations,
                "retrieval": retrieval.get("retrieval", {}),
            }
        return {
            "symbol": symbol_up,
            "query": query_text,
            "answer": "UNKNOWN: no indexed company evidence found for this query yet. Ingest filings or transcripts first.",
            "confidence": 0.0,
            "citations": [],
            "retrieval": retrieval.get("retrieval", {}),
        }

    best = results[0]
    snippets = []
    citations: list[dict[str, Any]] = []
    for row in results[:3]:
        citations.extend(row.get("citations") or [])
        if row.get("citations"):
            snippets.append(str(row["citations"][0].get("excerpt") or "").strip())
    answer_parts = [f"Top evidence from {best.get('sourceName') or best.get('sourceType')}: {snippets[0]}"] if snippets else []
    if len(snippets) > 1:
        answer_parts.append(f"Supporting evidence: {snippets[1]}")
    answer = " ".join(part for part in answer_parts if part).strip()
    if not answer:
        answer = "Evidence retrieved, but no concise excerpt was available. Review citations for details."
    return {
        "symbol": symbol_up,
        "query": query_text,
        "answer": answer,
        "confidence": float(best.get("confidence") or 0.0),
        "citations": citations[:8],
        "retrieval": retrieval.get("retrieval", {}),
    }


def get_evidence_coverage(symbol: str, fundamentals: dict | None = None) -> list[dict[str, Any]]:
    """
    Returns actual evidence coverage for each decision layer by querying all
    available data stores (research pipeline + market intelligence).

    Called by market_data_service to populate decisionCoverage so that
    build_technical_decision_envelope reflects real data availability rather than
    hardcoded fallback "Pending data" for every non-technical layer.
    """
    try:
        ensure_research_schema()
        symbol_up = _normalize_symbol(symbol)
        db = _db_path()
        with connect_db(db, timeout=5) as conn:
            fund_row = conn.execute(
                """
                SELECT revenue, pat, eps, roe, roce, debt_to_equity, operating_margin,
                       promoter_holding, fii_holding, dii_holding
                FROM research_fundamental_snapshots
                WHERE symbol = ?
                ORDER BY period_end DESC LIMIT 1
                """,
                (symbol_up,),
            ).fetchone()

            mgmt_doc_count = conn.execute(
                "SELECT COUNT(1) FROM research_documents WHERE symbol = ? AND source_type IN ('transcript','press_release','annual_report')",
                (symbol_up,),
            ).fetchone()[0] or 0

            profile_row = conn.execute(
                "SELECT management_json FROM research_company_profiles WHERE symbol = ?",
                (symbol_up,),
            ).fetchone()

    except Exception:
        return []

    # ── Fundamentals (from research pipeline) ──────────────────────────────
    fund_score = 0
    if fund_row:
        financial_fields = fund_row[:7]  # revenue..operating_margin
        filled = sum(1 for v in financial_fields if v is not None)
        fund_score = round(filled / 7 * 100)

    # ── Supplemental fundamentals from yfinance when research DB has no data ──
    if not fund_row and fundamentals:
        yf_fund_keys = ("trailingPE", "forwardPE", "returnOnEquity", "revenueGrowth",
                        "earningsGrowth", "debtToEquity", "operatingMargins")
        filled_yf = sum(1 for k in yf_fund_keys if fundamentals.get(k) is not None)
        if filled_yf > 0:
            fund_score = round(filled_yf / len(yf_fund_keys) * 100)

    # ── Ownership (from research pipeline: promoter/FII/DII) ───────────────
    ownership_score = 0
    if fund_row:
        ownership_fields = fund_row[7:]  # promoter_holding, fii_holding, dii_holding
        filled = sum(1 for v in ownership_fields if v is not None)
        ownership_score = round(filled / 3 * 100)

    # ── Supplemental ownership from yfinance when research DB has no data ──
    if not fund_row and fundamentals:
        try:
            from src.services.decision_evidence_service import get_ownership_evidence
            yf_ownership = get_ownership_evidence(fundamentals)
            if yf_ownership:
                ownership_score = int(yf_ownership.get("completion") or 100)
        except Exception as exc:   # R11-20: said, not swallowed; the layer stays at its research score
            _log.warning("evidence coverage: ownership evidence failed: %s", type(exc).__name__)

    # ── Governance (from research company profile) ─────────────────────────
    governance_score = 0
    if profile_row:
        try:
            mgmt_list = json.loads(profile_row[0] or "[]")
            governance_score = 60 if mgmt_list else 30
        except (json.JSONDecodeError, TypeError):
            governance_score = 30

    # ── Supplemental governance from yfinance when research DB has no data ──
    if not profile_row and fundamentals:
        try:
            from src.services.decision_evidence_service import get_governance_evidence
            yf_governance = get_governance_evidence(fundamentals)
            if yf_governance:
                governance_score = int(yf_governance.get("completion") or 100)
        except Exception as exc:   # R11-20: said, not swallowed; the layer stays at its research score
            _log.warning("evidence coverage: governance evidence failed: %s", type(exc).__name__)

    # ── News + Management commentary (from market_events / decision_evidence) ──
    # These use the live news scanner's output — once any news has been indexed
    # the layer becomes non-pending. If the corpus exists but nothing for this
    # symbol, it shows "Complete" with "No material news" (score 50).
    news_evidence: dict[str, Any] | None = None
    mgmt_evidence: dict[str, Any] | None = None
    market_evidence: dict[str, Any] | None = None
    try:
        from src.services.decision_evidence_service import (
            get_news_evidence,
            get_market_evidence,
            get_management_commentary_evidence,
        )
        news_evidence = get_news_evidence(symbol_up)
        market_evidence = get_market_evidence()
        # Also score management commentary from research pipeline docs
        if mgmt_doc_count > 0:
            pipeline_mgmt: dict[str, Any] = {
                "score": min(85, 55 + mgmt_doc_count * 6),
                "completion": 100,
                "commentaryCount": mgmt_doc_count,
            }
            mgmt_evidence = pipeline_mgmt
        else:
            mgmt_evidence = get_management_commentary_evidence(news_evidence)
    except Exception as exc:   # R11-20: said, not swallowed; the layers without evidence read "Pending data"
        _log.warning("evidence coverage: news / market / management evidence failed: %s", type(exc).__name__)

    def _from_evidence(evidence: dict[str, Any] | None, layer_name: str) -> dict[str, Any]:
        if not evidence:
            return {"layer": layer_name, "status": "pending_data", "displayStatus": "Pending data", "completion": 0}
        completion = int(evidence.get("completion") or 0)
        if completion >= 100:
            layer = {"layer": layer_name, "status": "available", "displayStatus": "Complete", "completion": 100}
        elif completion > 0:
            layer = {"layer": layer_name, "status": "partial", "displayStatus": "Partial", "completion": completion}
        else:
            layer = {"layer": layer_name, "status": "pending_data", "displayStatus": "Pending data", "completion": 0}
        return layer

    def _layer(name: str, score: int) -> dict[str, Any]:
        if score == 0:
            return {"layer": name, "status": "pending_data", "displayStatus": "Pending data", "completion": 0}
        elif score >= 100:
            return {"layer": name, "status": "available", "displayStatus": "Complete", "completion": 100}
        else:
            return {"layer": name, "status": "partial", "displayStatus": "Partial", "completion": score}

    from src.services import news_events

    return news_events.label_news_layer([
        {"layer": "Technical", "status": "available", "displayStatus": "Complete", "completion": 100},
        _from_evidence(market_evidence, "Market context"),
        _layer("Fundamentals", fund_score),
        _from_evidence(news_evidence, "News"),
        _layer("Ownership", ownership_score),
        _layer("Governance", governance_score),
        _from_evidence(mgmt_evidence, "Management commentary"),
    ])


def list_india_research_sources() -> list[dict[str, Any]]:
    return [
        {"name": "NSE Corporate Filings", "category": "official_filings", "url": "https://www.nseindia.com/companies-listing/corporate-filings-application", "priority": 1},
        {"name": "NSE Company Directory", "category": "official_filings", "url": "https://www.nseindia.com/companies-listing/corporate-filings-directory", "priority": 1},
        {"name": "BSE Corporate Filings", "category": "official_filings", "url": "https://www.bseindia.com/corporates.html", "priority": 1},
        {"name": "SEBI Corporate Filings Guide", "category": "regulator", "url": "https://www.sebi.gov.in/curation/corporate_filings.html", "priority": 1},
        {"name": "RBI", "category": "macro", "url": "https://www.rbi.org.in", "priority": 2},
        {"name": "Ministry of Finance", "category": "macro", "url": "https://finmin.gov.in", "priority": 2},
    ]
