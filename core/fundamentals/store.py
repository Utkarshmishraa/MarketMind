"""``fundamentals.sqlite3``: the company research store (jobs-owned, domain company_fundamentals).

Path: ``MM_FUNDAMENTALS_DB``, else ``<MIA_JOBS_STATE_DIR>/fundamentals/fundamentals.sqlite3`` (the jobs-state volume),
else the backtest data folder of a checkout. Every connection through ``shared.observability.sqlite_pool`` (WAL +
busy_timeout). Times are stored as UTC ISO text so an as-of comparison is a plain string comparison.

Versioning: a financial fact is keyed by (company, line item, period end, period type, basis). A later document
with a DIFFERENT value for that key is a restatement: a new row whose ``restates_fact_id`` names the row it replaces;
the old row stays. An as-of read returns, per key, the newest row available at that time, so it never sees a later
filing or restatement. The same value again (another copy of the filing) adds nothing.

Documents: one row per content hash (sha256) and per URL; the body is never stored (facts and short quotes only).
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime
from pathlib import Path

from fundamentals.records import (BacklogPoint, Company, FilingDocument, FinancialFact, OrderEvent, UnitError,
                                  NORMAL_UNIT)

SCHEMA = """
CREATE TABLE IF NOT EXISTS company (
    company_id INTEGER PRIMARY KEY, nse_symbol TEXT UNIQUE, bse_code TEXT UNIQUE, isin TEXT UNIQUE,
    name TEXT NOT NULL, industry TEXT, fy_end_month INTEGER NOT NULL, as_of TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS filing_document (
    doc_id INTEGER PRIMARY KEY, company_id INTEGER REFERENCES company(company_id), kind TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL, publisher TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    published_at TEXT, retrieved_at TEXT NOT NULL, sha256 TEXT NOT NULL, mime TEXT NOT NULL DEFAULT '',
    pages INTEGER, bytes INTEGER NOT NULL DEFAULT 0,
    extraction_state TEXT NOT NULL DEFAULT 'PENDING', extraction_note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS filing_document_sha ON filing_document(sha256);
CREATE TABLE IF NOT EXISTS financial_fact (
    fact_id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES company(company_id),
    line_item TEXT NOT NULL, statement TEXT NOT NULL, period_end TEXT NOT NULL, period_type TEXT NOT NULL,
    basis TEXT NOT NULL, value REAL, unit TEXT NOT NULL, currency TEXT NOT NULL, value_norm REAL, norm_unit TEXT,
    audited INTEGER, restates_fact_id INTEGER REFERENCES financial_fact(fact_id), doc_id INTEGER, page INTEGER,
    evidence TEXT NOT NULL DEFAULT '', method TEXT NOT NULL, state TEXT NOT NULL, available_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS financial_fact_key ON financial_fact(company_id, line_item, period_end, period_type, basis);
CREATE TABLE IF NOT EXISTS corporate_order_event (
    event_id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES company(company_id), announced_at TEXT,
    kind TEXT NOT NULL, status TEXT NOT NULL, firm INTEGER NOT NULL, value REAL, unit TEXT NOT NULL, currency TEXT NOT NULL,
    value_cr REAL, customer TEXT, customer_type TEXT, segment TEXT, duration_months REAL, doc_id INTEGER,
    source_url TEXT, evidence TEXT NOT NULL DEFAULT '', method TEXT NOT NULL, available_at TEXT NOT NULL,
    dedup_key TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS corporate_order_backlog (
    row_id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES company(company_id), as_of_date TEXT NOT NULL,
    segment TEXT NOT NULL, order_book_cr REAL, order_inflow_cr REAL, revenue_executed_cr REAL, cancellations_cr REAL,
    adjustments_cr REAL, basis TEXT NOT NULL, doc_id INTEGER, evidence TEXT NOT NULL DEFAULT '',
    available_at TEXT NOT NULL, reconcile_residual_cr REAL, reconcile_state TEXT,
    UNIQUE (company_id, as_of_date, segment, available_at));
CREATE TABLE IF NOT EXISTS fetch_log (
    source_id TEXT NOT NULL, day TEXT NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY (source_id, day));
CREATE TABLE IF NOT EXISTS source_state (
    source_id TEXT PRIMARY KEY, state TEXT NOT NULL, reason TEXT NOT NULL, since TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS http_cache (
    url TEXT PRIMARY KEY, etag TEXT, last_modified TEXT, sha256 TEXT, status INTEGER, fetched_at TEXT NOT NULL);
"""


def db_path() -> Path:
    override = os.environ.get("MM_FUNDAMENTALS_DB", "").strip()
    if override:
        return Path(override)
    state = os.environ.get("MIA_JOBS_STATE_DIR", "").strip()
    if state:
        return Path(state) / "fundamentals" / "fundamentals.sqlite3"
    from shared.data_dirs import BACKTEST_DATA_DIR
    return BACKTEST_DATA_DIR / "fundamentals" / "fundamentals.sqlite3"


def utc_iso(at: datetime) -> str:
    if at.tzinfo is None:
        raise ValueError("a time without a zone is refused (it would be read as UTC or IST by guess)")
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _event_key(company_id: int, event: OrderEvent, value_cr: float | None) -> str:
    """One announcement = one event: the same company, day, kind and value (a re-post under another link, or the same
    filing read from two sources) is a duplicate. NULL-safe, unlike a UNIQUE over nullable columns."""
    from hashlib import sha256
    value = "null" if value_cr is None else f"{value_cr:.4f}"
    day = event.announced_at.astimezone(UTC).date().isoformat() if event.announced_at else f"unknown|{event.source_url}"
    parts = (str(company_id), day, event.kind.value, value,
             f"{(event.customer or '').strip().lower()}|{event.source_url or ''}" if value_cr is None else "")
    return sha256("|".join(parts).encode()).hexdigest()


def _iso_day(d: date) -> str:
    return d.isoformat()


class Store:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else db_path()
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def connect(self):
        from shared.observability.sqlite_pool import pooled_connection
        return pooled_connection(self.path)

    # ---- identity ----
    def upsert_company(self, company: Company, now: datetime) -> int:
        """The company's id, matched on any of NSE symbol, BSE code or ISIN; missing ids are filled, never replaced."""
        with self.connect() as conn:
            row = conn.execute("SELECT company_id, nse_symbol, bse_code, isin FROM company WHERE nse_symbol = ? OR "
                               "bse_code = ? OR isin = ?", (company.nse_symbol, company.bse_code, company.isin)).fetchone()
            if row is None:
                cur = conn.execute("INSERT INTO company (nse_symbol, bse_code, isin, name, industry, fy_end_month, as_of) "
                                   "VALUES (?,?,?,?,?,?,?)", (company.nse_symbol, company.bse_code, company.isin,
                                   company.name, company.industry, company.fy_end_month, utc_iso(now)))
                return int(cur.lastrowid)
            for col in ("nse_symbol", "bse_code", "isin"):
                new = getattr(company, col)
                if new and row[col] and row[col] != new:
                    raise ValueError(f"identity conflict on {col}: stored {row[col]}, given {new}")
            conn.execute("UPDATE company SET nse_symbol = COALESCE(nse_symbol, ?), bse_code = COALESCE(bse_code, ?), "
                         "isin = COALESCE(isin, ?), name = ?, industry = COALESCE(?, industry) WHERE company_id = ?",
                         (company.nse_symbol, company.bse_code, company.isin, company.name, company.industry,
                          row["company_id"]))
            return int(row["company_id"])

    def company(self, *, nse_symbol: str | None = None, bse_code: str | None = None, isin: str | None = None) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM company WHERE nse_symbol = ? OR bse_code = ? OR isin = ?",
                               ((nse_symbol or "").upper() or None, bse_code, isin)).fetchone()
            return dict(row) if row else None

    # ---- financial facts ----
    def add_fact(self, company_id: int, fact: FinancialFact) -> tuple[int, str]:
        """(fact_id, NEW | RESTATED | SAME). A different value for a known key is kept as a restatement row."""
        try:
            norm = fact.normalised()
            norm_unit = NORMAL_UNIT[fact.kind]
        except UnitError:
            norm, norm_unit = None, None
        key = (company_id, fact.line_item, _iso_day(fact.period_end), fact.period_type.value, fact.basis.value)
        with self.connect() as conn:
            prev = conn.execute("SELECT fact_id, value, unit, currency FROM financial_fact WHERE company_id = ? AND line_item = ? "
                                "AND period_end = ? AND period_type = ? AND basis = ? ORDER BY available_at DESC, "
                                "fact_id DESC LIMIT 1", key).fetchone()
            if prev is not None and prev["value"] == fact.value and prev["unit"] == fact.unit \
                    and prev["currency"] == fact.currency:
                return int(prev["fact_id"]), "SAME"
            cur = conn.execute(
                "INSERT INTO financial_fact (company_id, line_item, statement, period_end, period_type, basis, value, "
                "unit, currency, value_norm, norm_unit, audited, restates_fact_id, doc_id, page, evidence, method, state, "
                "available_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (*key[:2], fact.statement.value, *key[2:], fact.value, fact.unit, fact.currency, norm, norm_unit,
                 None if fact.audited is None else int(fact.audited), prev["fact_id"] if prev else None, fact.doc_id,
                 fact.page, fact.evidence, fact.method.value, fact.state.value, utc_iso(fact.available_at)))
            return int(cur.lastrowid), "RESTATED" if prev is not None else "NEW"

    def facts_as_of(self, company_id: int, as_of: datetime, *, basis: str | None = None,
                    period_type: str | None = None, accepted_only: bool = True) -> list[dict]:
        """Per key, the newest fact available at ``as_of`` (never a later filing or restatement)."""
        where = ["company_id = ?", "available_at <= ?"]
        args: list = [company_id, utc_iso(as_of)]
        if basis:
            where.append("basis = ?"); args.append(basis)
        if period_type:
            where.append("period_type = ?"); args.append(period_type)
        if accepted_only:
            where.append("state = 'ACCEPTED'")
        sql = (f"SELECT * FROM financial_fact WHERE {' AND '.join(where)} ORDER BY line_item, period_end, period_type, "
               "basis, available_at, fact_id")
        latest: dict[tuple, dict] = {}
        with self.connect() as conn:
            for row in conn.execute(sql, args):
                latest[(row["line_item"], row["period_end"], row["period_type"], row["basis"])] = dict(row)
        return list(latest.values())

    def fact_history(self, company_id: int, line_item: str, period_end: date, period_type: str, basis: str) -> list[dict]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM financial_fact WHERE company_id = ? AND line_item = ? AND period_end = ? AND period_type = ? "
                "AND basis = ? ORDER BY available_at, fact_id", (company_id, line_item, _iso_day(period_end), period_type,
                                                                 basis))]

    # ---- orders and backlog ----
    def add_order_event(self, company_id: int, event: OrderEvent) -> int | None:
        """The event id, or None when the same announcement is already stored."""
        try:
            value_cr = event.value_cr()
        except UnitError:
            value_cr = None
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO corporate_order_event (company_id, announced_at, kind, status, firm, value, unit, "
                "currency, value_cr, customer, customer_type, segment, duration_months, doc_id, source_url, evidence, "
                "method, available_at, dedup_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (company_id, utc_iso(event.announced_at) if event.announced_at else None, event.kind.value, event.status.value, int(event.firm),
                 event.value, event.unit, event.currency, value_cr, event.customer, event.customer_type, event.segment,
                 event.duration_months, event.doc_id, event.source_url, event.evidence, event.method.value,
                 utc_iso(event.available_at), _event_key(company_id, event, value_cr)))
            return int(cur.lastrowid) if cur.rowcount else None

    def order_events(self, company_id: int, start: datetime, end: datetime, as_of: datetime) -> list[dict]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM corporate_order_event WHERE company_id = ? AND announced_at > ? AND announced_at <= ? "
                "AND available_at <= ? ORDER BY announced_at", (company_id, utc_iso(start), utc_iso(end), utc_iso(as_of)))]

    def add_backlog(self, company_id: int, point: BacklogPoint) -> int | None:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO corporate_order_backlog (company_id, as_of_date, segment, order_book_cr, "
                "order_inflow_cr, revenue_executed_cr, cancellations_cr, adjustments_cr, basis, doc_id, evidence, "
                "available_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (company_id, _iso_day(point.as_of), point.segment, point.order_book_cr, point.order_inflow_cr,
                 point.revenue_executed_cr, point.cancellations_cr, point.adjustments_cr, point.basis, point.doc_id,
                 point.evidence, utc_iso(point.available_at)))
            return int(cur.lastrowid) if cur.rowcount else None

    def backlog_series(self, company_id: int, as_of: datetime, segment: str = "TOTAL") -> list[dict]:
        """Per date, the newest backlog row available at ``as_of``, oldest date first."""
        latest: dict[str, dict] = {}
        with self.connect() as conn:
            for row in conn.execute("SELECT * FROM corporate_order_backlog WHERE company_id = ? AND segment = ? AND "
                                    "available_at <= ? ORDER BY as_of_date, available_at, row_id",
                                    (company_id, segment, utc_iso(as_of))):
                latest[row["as_of_date"]] = dict(row)
        return [latest[k] for k in sorted(latest)]

    def set_reconcile(self, row_id: int, residual: float | None, state: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE corporate_order_backlog SET reconcile_residual_cr = ?, reconcile_state = ? WHERE row_id = ?",
                         (residual, state, row_id))

    # ---- documents ----
    def find_document(self, *, url: str | None = None, sha256: str | None = None) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM filing_document WHERE url = ? OR sha256 = ? ORDER BY doc_id LIMIT 1",
                               (url, sha256)).fetchone()
            return dict(row) if row else None

    def add_document(self, company_id: int | None, doc: FilingDocument) -> tuple[int, bool]:
        """(doc_id, created). The same URL or the same content hash (a copy under another link) is one document."""
        known = self.find_document(url=doc.url, sha256=doc.sha256)
        if known is not None:
            return int(known["doc_id"]), False
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO filing_document (company_id, kind, url, source_id, publisher, title, published_at, "
                "retrieved_at, sha256, mime, pages, bytes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (company_id, doc.kind.value, doc.url, doc.source_id, doc.publisher, doc.title,
                 utc_iso(doc.published_at) if doc.published_at else None, utc_iso(doc.retrieved_at), doc.sha256,
                 doc.mime, doc.pages, doc.bytes))
            return int(cur.lastrowid), True

    def set_extraction(self, doc_id: int, state: str, note: str = "") -> None:
        with self.connect() as conn:
            conn.execute("UPDATE filing_document SET extraction_state = ?, extraction_note = ? WHERE doc_id = ?",
                         (state, note[:300], doc_id))

    def documents(self, state: str | None = None) -> list[dict]:
        with self.connect() as conn:
            if state:
                return [dict(r) for r in conn.execute("SELECT * FROM filing_document WHERE extraction_state = ? "
                                                      "ORDER BY doc_id", (state,))]
            return [dict(r) for r in conn.execute("SELECT * FROM filing_document ORDER BY doc_id")]

    # ---- request accounting and source state (the polite fetcher) ----
    def requests_today(self, source_id: str, day: str) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT requests FROM fetch_log WHERE source_id = ? AND day = ?", (source_id, day)).fetchone()
            return int(row["requests"]) if row else 0

    def count_request(self, source_id: str, day: str) -> int:
        with self.connect() as conn:
            conn.execute("INSERT INTO fetch_log (source_id, day, requests) VALUES (?, ?, 1) ON CONFLICT(source_id, day) "
                         "DO UPDATE SET requests = requests + 1", (source_id, day))
            return int(conn.execute("SELECT requests FROM fetch_log WHERE source_id = ? AND day = ?",
                                    (source_id, day)).fetchone()["requests"])

    def source_state(self, source_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM source_state WHERE source_id = ?", (source_id,)).fetchone()
            return dict(row) if row else None

    def disable_source(self, source_id: str, reason: str, now: datetime) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO source_state (source_id, state, reason, since) VALUES (?, 'DISABLED', ?, ?) "
                         "ON CONFLICT(source_id) DO UPDATE SET state = 'DISABLED', reason = excluded.reason, "
                         "since = excluded.since", (source_id, reason[:300], utc_iso(now)))

    def enable_source(self, source_id: str) -> None:
        """The owner's reset after reading why a source refused us (``python -m fundamentals.job --enable-source``)."""
        with self.connect() as conn:
            conn.execute("DELETE FROM source_state WHERE source_id = ?", (source_id,))

    def cache_entry(self, url: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM http_cache WHERE url = ?", (url,)).fetchone()
            return dict(row) if row else None

    def put_cache(self, url: str, *, etag: str | None, last_modified: str | None, sha256: str | None, status: int,
                  now: datetime) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO http_cache (url, etag, last_modified, sha256, status, fetched_at) VALUES (?,?,?,?,?,?) "
                         "ON CONFLICT(url) DO UPDATE SET etag = excluded.etag, last_modified = excluded.last_modified, "
                         "sha256 = excluded.sha256, status = excluded.status, fetched_at = excluded.fetched_at",
                         (url, etag, last_modified, sha256, status, utc_iso(now)))
