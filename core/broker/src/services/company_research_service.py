from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from src.services.wealth_db import connect_db, db_path as _shared_db_path

_log = logging.getLogger(__name__)


def _db_path() -> str:
    return _shared_db_path()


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




def latest_fundamentals(symbol: str) -> dict | None:
    """The company figures the Position Intelligence checks read, from the research store only (T-4085: no third-party
    finance site). Returns None when the store holds no snapshot for the symbol, so every check stays "no data".

    A snapshot row is a filing-period figure set (research_fundamental_snapshots); percent columns stay percent.
    Growth is this period against the snapshot one year earlier (period end within ``_YEAR_TOLERANCE_DAYS`` of a year
    back), both read from the store: no growth is shown when that year-ago row is missing. Nothing here is a price
    multiple, an analyst view or a governance score: the store holds none."""
    try:
        symbol_up = _normalize_symbol(symbol)
        ensure_research_schema()
        with connect_db(_db_path(), timeout=5) as conn:
            rows = conn.execute(
                "SELECT period_end, revenue, pat, eps, roe, roce, debt_to_equity, operating_margin, promoter_holding, "
                "fii_holding, dii_holding FROM research_fundamental_snapshots WHERE symbol = ? "
                "ORDER BY period_end DESC", (symbol_up,)).fetchall()
            profile = conn.execute(
                "SELECT sector, industry FROM research_company_profiles WHERE symbol = ?", (symbol_up,)).fetchone()
    except Exception as exc:   # a missing or locked store reads as "no data", said in the log
        _log.warning("latest fundamentals: store read failed: %s", type(exc).__name__)
        return None
    if not rows:
        return None
    latest = rows[0]
    out: dict[str, Any] = {"source": "research_store", "periodEnd": latest[0]}
    for key, value in (("roePct", latest[4]), ("roce", latest[5]), ("debtToEquity", latest[6]),
                       ("operatingMarginPct", latest[7]), ("promoterHoldingPct", latest[8])):
        if value is not None:
            out[key] = float(value)
    if latest[9] is not None or latest[10] is not None:
        institutions = (latest[9] or 0.0) + (latest[10] or 0.0)
        out["institutionalHoldingPct"] = float(institutions)
    if latest[1] and latest[2] is not None:
        out["profitMarginPct"] = round(float(latest[2]) / float(latest[1]) * 100.0, 2)
    year_ago = _year_ago_row(rows)
    if year_ago is not None:
        if latest[1] is not None and year_ago[1]:
            out["revenueGrowthPct"] = round((float(latest[1]) / float(year_ago[1]) - 1.0) * 100.0, 2)
        if latest[2] is not None and year_ago[2] and float(year_ago[2]) > 0:
            out["earningsGrowthPct"] = round((float(latest[2]) / float(year_ago[2]) - 1.0) * 100.0, 2)
    if profile:
        out["sector"], out["industry"] = profile[0], profile[1]
    return out


_YEAR_TOLERANCE_DAYS = 20


def _year_ago_row(rows):
    """The snapshot one year before the newest (period end within the tolerance of 365 days back), or None."""
    from datetime import date
    try:
        newest = date.fromisoformat(str(rows[0][0])[:10])
    except ValueError:
        return None
    for row in rows[1:]:
        try:
            gap = (newest - date.fromisoformat(str(row[0])[:10])).days
        except ValueError:
            continue
        if abs(gap - 365) <= _YEAR_TOLERANCE_DAYS:
            return row
    return None


def get_evidence_coverage(symbol: str) -> list[dict[str, Any]]:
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

    # ── Ownership (from research pipeline: promoter/FII/DII) ───────────────
    ownership_score = 0
    if fund_row:
        ownership_fields = fund_row[7:]  # promoter_holding, fii_holding, dii_holding
        filled = sum(1 for v in ownership_fields if v is not None)
        ownership_score = round(filled / 3 * 100)

    # ── Governance (from research company profile) ─────────────────────────
    governance_score = 0
    if profile_row:
        try:
            mgmt_list = json.loads(profile_row[0] or "[]")
            governance_score = 60 if mgmt_list else 30
        except (json.JSONDecodeError, TypeError):
            governance_score = 30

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

