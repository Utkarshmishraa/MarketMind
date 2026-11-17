"""Read-only views of the company research store (T-3801, Research > Companies), served by the ideas service.

``fundamentals.sqlite3`` lives in the jobs-state volume (the jobs container writes it; ideas mounts it read-only), so
this module never creates a schema or writes: a missing file or table is "not there yet", said in words. Every figure
carries its source document (title, publisher, link, date) and how it was read; a fact the local model extracted is
labelled AI (method LLM) and is never "confirmed": the owner's rule (review of T-3801) is that only a person confirms
an AI figure, so one the AI found in the source is "AI read, number found in the source; needs review" and every
other AI figure "needs review". Ratios are the store's own calculators (fundamentals.metrics) over confirmed figures
only (accepted and read by fixed rules, never the AI). Information only, never advice or an order.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterator

from fundamentals import metrics
from fundamentals.store import db_path

TABLES = ("company", "filing_document", "financial_fact", "corporate_order_event", "corporate_order_backlog")
AI = "AI"
SOURCE_WORDS = {"ai_filings": "exchange filings", "bse_announcements": "BSE announcements",
                "company_ir": "company investor-relations pages", "news_stream": "stored news"}
DOC_COLUMNS = ("doc_id", "kind", "url", "source_id", "publisher", "title", "published_at", "retrieved_at",
               "extraction_state", "extraction_note")


@contextmanager
def _read(path: Path) -> Iterator:
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(path, busy_ms=500) as conn:
        conn.execute("PRAGMA query_only = ON")
        try:
            yield conn
        finally:
            conn.execute("PRAGMA query_only = OFF")   # the pooled connection is reused by this thread


def _ready(conn) -> bool:
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return all(t in have for t in TABLES)


def review(state: str | None, method: str | None) -> str:
    """CONFIRMED (accepted, read by fixed rules or typed by a person), AI_FOUND_IN_SOURCE (the AI read it and its number
    is in the document), NEEDS_REVIEW, or the stored state (REJECTED ...). An AI figure is never CONFIRMED."""
    if method == "LLM":
        return "AI_FOUND_IN_SOURCE" if state == "ACCEPTED" else "NEEDS_REVIEW"
    return "CONFIRMED" if state == "ACCEPTED" else str(state or "NEEDS_REVIEW")


def _label(method: str | None) -> str:
    return AI if method == "LLM" else "MEASURED" if method in ("XBRL", "TABLE", "RULE") else "MANUAL" if method == "MANUAL" else "UNKNOWN"


def companies(path: Path | str | None = None) -> dict:
    """{"state": OK | NO_STORE | EMPTY, "companies": [...]}: each company with how many documents, facts and order
    events the store holds for it, how many documents wait for the AI, and the newest date seen."""
    target = Path(path) if path else db_path()
    if not target.is_file():
        return {"state": "NO_STORE", "companies": []}
    with _read(target) as conn:
        if not _ready(conn):
            return {"state": "NO_STORE", "companies": []}
        rows = conn.execute(
            "SELECT c.company_id, c.nse_symbol, c.bse_code, c.isin, c.name, "
            "(SELECT COUNT(*) FROM filing_document d WHERE d.company_id = c.company_id) AS documents, "
            "(SELECT COUNT(*) FROM filing_document d WHERE d.company_id = c.company_id AND d.extraction_state = 'PENDING') AS waiting, "
            "(SELECT COUNT(*) FROM filing_document d WHERE d.company_id = c.company_id AND d.source_id = 'news_stream') AS news_documents, "
            "(SELECT COUNT(*) FROM financial_fact f WHERE f.company_id = c.company_id) AS facts, "
            "(SELECT COUNT(*) FROM corporate_order_event e WHERE e.company_id = c.company_id) AS order_events, "
            "(SELECT MAX(COALESCE(d.published_at, d.retrieved_at)) FROM filing_document d WHERE d.company_id = c.company_id) AS newest_document, "
            "(SELECT MAX(f.available_at) FROM financial_fact f WHERE f.company_id = c.company_id) AS newest_fact "
            "FROM company c ORDER BY c.nse_symbol, c.name").fetchall()
        has_state = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_state'").fetchone()
        refused = [{**dict(r), "source": SOURCE_WORDS.get(r["source_id"], r["source_id"])} for r in conn.execute(
            "SELECT source_id, reason, since FROM source_state WHERE state = 'DISABLED'")] if has_state else []
    out = []
    for r in rows:
        d = dict(r)
        d["newest"] = max([v for v in (d.pop("newest_document"), d.pop("newest_fact")) if v], default=None)
        out.append(d)
    return {"state": "OK" if out else "EMPTY", "companies": out, "sources_disabled": refused}


def owner_needs(cfg: dict) -> list[str]:
    """What the config (config/fundamentals.yaml) waits on from the owner or a switch, in plain words."""
    needs = []
    if not cfg.get("enabled"):
        needs.append("Company research is switched off in its settings.")
    if not cfg.get("ai_extract", True):
        needs.append("AI extraction is switched off in the settings: documents are stored without figures.")
    if not (cfg.get("news_stream") or {}).get("enabled"):
        needs.append("Facts from stored news are switched off in the settings.")
    no_ir = [str(c.get("nse_symbol") or c.get("name")) for c in cfg.get("companies") or [] if not c.get("ir_page")]
    if no_ir:
        needs.append("Investor-relations page not named yet for " + ", ".join(no_ir)
                     + ": their results and order-book pages are not read until the owner names them.")
    off = [sid for sid, s in (cfg.get("sources") or {}).items() if not (s or {}).get("enabled")]
    if off:
        needs.append("Sources switched off: " + ", ".join(SOURCE_WORDS.get(o, o) for o in off) + ".")
    return needs


def _doc(docs: dict, doc_id) -> dict | None:
    d = docs.get(doc_id)
    return {k: d[k] for k in ("doc_id", "title", "url", "publisher", "published_at", "source_id")} if d else None


def _ratios(facts: list[dict]) -> list[dict]:
    """The margins of the newest consolidated period with revenue, from CONFIRMED facts only (fundamentals.metrics):
    an AI figure never enters a confirmed ratio."""
    accepted = [f for f in facts if review(f["state"], f["method"]) == "CONFIRMED"]
    fs = metrics.FactSet(accepted)
    periods = sorted({(f["period_end"], f["period_type"], f["basis"]) for f in accepted if f["line_item"] == "revenue"},
                     reverse=True)
    if not periods:
        return []
    end, ptype, basis = periods[0]
    when = date.fromisoformat(end)
    revenue = fs.flow("revenue", when, ptype, basis)
    out = []
    for name, item, calc in (("EBITDA margin", "ebitda", metrics.ebitda_margin), ("Net margin", "pat", metrics.net_margin)):
        try:
            m = calc(fs.flow(item, when, ptype, basis), revenue).as_dict()
        except metrics.MixedInputs as exc:
            m = {"name": item, "value": None, "missing": [str(exc)]}
        out.append({**m, "kind": m.get("label", "COMPUTED"), "label": name, "period_end": end, "period_type": ptype})
    return out


def company(symbol: str, path: Path | str | None = None) -> dict:
    """One company's card: identity, every stored fact with its source document, the ratios, order events, order-book
    points and documents (newest first). {"state": NO_STORE | NOT_FOUND | OK}."""
    target = Path(path) if path else db_path()
    if not target.is_file():
        return {"state": "NO_STORE"}
    sym = str(symbol or "").strip().upper()
    with _read(target) as conn:
        if not _ready(conn):
            return {"state": "NO_STORE"}
        row = conn.execute("SELECT * FROM company WHERE nse_symbol = ? OR bse_code = ?", (sym, sym)).fetchone()
        if row is None:
            return {"state": "NOT_FOUND", "symbol": sym}
        cid = row["company_id"]
        docs = {r["doc_id"]: dict(r) for r in conn.execute(
            f"SELECT {', '.join(DOC_COLUMNS)} FROM filing_document WHERE company_id = ?", (cid,))}
        facts = [dict(r) for r in conn.execute(
            "SELECT * FROM financial_fact WHERE company_id = ? ORDER BY period_end DESC, line_item, available_at DESC",
            (cid,))]
        events = [dict(r) for r in conn.execute(
            "SELECT * FROM corporate_order_event WHERE company_id = ? ORDER BY COALESCE(announced_at, available_at) DESC",
            (cid,))]
        backlog = [dict(r) for r in conn.execute(
            "SELECT * FROM corporate_order_backlog WHERE company_id = ? ORDER BY as_of_date DESC, available_at DESC", (cid,))]
    newest: dict[tuple, dict] = {}
    for f in facts:   # per key the newest version (a restatement replaces, the older row stays in the store)
        newest.setdefault((f["line_item"], f["period_end"], f["period_type"], f["basis"]), f)
    shown = [{"line_item": f["line_item"], "period_end": f["period_end"], "period_type": f["period_type"],
              "basis": f["basis"], "value": f["value"], "unit": f["unit"], "currency": f["currency"],
              "value_norm": f["value_norm"], "norm_unit": f["norm_unit"], "state": f["state"], "review": review(f["state"], f["method"]), "label": _label(f["method"]),
              "restated": f["restates_fact_id"] is not None, "evidence": f["evidence"], "available_at": f["available_at"],
              "document": _doc(docs, f["doc_id"])} for f in newest.values()]
    order_rows = [{"announced_at": e["announced_at"], "kind": e["kind"], "status": e["status"], "firm": bool(e["firm"]),
                   "value_cr": e["value_cr"], "value": e["value"], "unit": e["unit"], "customer": e["customer"],
                   "segment": e["segment"], "label": _label(e["method"]), "review": review("ACCEPTED", e["method"]), "evidence": e["evidence"],
                   "source_url": e["source_url"], "document": _doc(docs, e["doc_id"])} for e in events]
    book = [{"as_of_date": b["as_of_date"], "segment": b["segment"], "order_book_cr": b["order_book_cr"],
             "order_inflow_cr": b["order_inflow_cr"], "reconcile_state": b["reconcile_state"],
             "document": _doc(docs, b["doc_id"])} for b in backlog]
    documents = sorted(docs.values(), key=lambda d: d.get("published_at") or d.get("retrieved_at") or "", reverse=True)
    return {"state": "OK", "company": {k: row[k] for k in ("nse_symbol", "bse_code", "isin", "name", "industry")},
            "facts": shown, "ratios": _ratios(list(newest.values())), "order_events": order_rows, "backlog": book,
            "documents": documents}
