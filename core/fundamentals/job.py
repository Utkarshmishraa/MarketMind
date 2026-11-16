"""After-close company research refresh (batches.yaml job ``fundamentals_refresh``; config/fundamentals.yaml).

    python -m fundamentals.job                     # one refresh of the watchlist
    python -m fundamentals.job --enable-source ID  # the owner re-enables a source that refused us (after reading why)

Off-market only: inside the hold window (shared.session anchors, jobs.blackout's one rule) on a day that is or may be
a session it exits SKIPPED at once, before any request. Per company: identity, then each enabled source's listing
(ai's stored exchange filings, BSE announcements, the company's IR page), each new document fetched politely
(fundamentals.intake), its text sent to ai for extraction (POST /v1/news/extract; text never stored), the accepted
order events and results facts stored with their evidence, and the order book reconciled. Every source, company and
the ai call fail on their own: one failure is counted and the rest goes on. This job runs in the jobs container only;
it never touches alerts, the collector or an order (exit 0 unless the store itself cannot be opened or the config is
unreadable: exit 2).
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Callable

import httpx

from fundamentals import backlog, intake
from fundamentals.metrics import FactSet
from fundamentals.records import (Basis, Company, FactState, FinancialFact, Method, OrderEvent, OrderKind, OrderStatus,
                                  PeriodType, UnitError)
from fundamentals.store import Store

CONFIG = Path(__file__).resolve().parents[1] / "config" / "fundamentals.yaml"
EXIT_CONFIG = 2
_RESULT_ITEMS = {"revenue": "revenue", "ebitda": "ebitda", "pat": "pat", "eps_diluted": "eps_diluted"}


def load_config(path: Path | str | None = None) -> dict:
    from config_cache import load_yaml
    block = (load_yaml(path or CONFIG) or {}).get("fundamentals")
    if not isinstance(block, dict):
        raise ValueError("config/fundamentals.yaml has no fundamentals block")
    return block


def sources_from(cfg: dict) -> dict[str, intake.SourceConfig]:
    out = {}
    for sid, s in (cfg.get("sources") or {}).items():
        out[sid] = intake.SourceConfig(sid, bool(s.get("enabled")), int(s.get("daily_request_cap", 0)),
                                       float(s.get("pause_seconds", 5)), str(s.get("publisher") or sid))
    return out


def held(now: datetime, cfg: dict, is_trading_day=None) -> bool:
    from jobs import blackout
    window = cfg.get("hold_ist") or {}
    if not window.get("start") or not window.get("end"):
        return True    # no window configured: fail closed (never guess market hours)
    return blackout.active(now, window["start"], window["end"], is_trading_day)


Extractor = Callable[[dict], dict]


def ai_extractor(timeout: float, transport: httpx.BaseTransport | None = None) -> Extractor:
    """POST one document's text to ai. Raises on AI off / HTTP errors; the caller isolates it."""
    from shared.contracts.ai_client import client_token
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token("SCHEDULER_AIAD_TOKEN_FILE")

    def run(body: dict) -> dict:
        if not token:
            raise RuntimeError("no AI client token")
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            resp = client.post(f"{base}/v1/news/extract", json=body, headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        return resp.json()
    return run


@dataclass
class Summary:
    status: str = "OK"
    companies: int = 0
    listed: int = 0
    new_documents: int = 0
    duplicates: int = 0
    refused: dict = field(default_factory=dict)
    extracted: int = 0
    extraction_failed: int = 0
    order_events: int = 0
    facts: int = 0
    reconciled: int = 0
    errors: list = field(default_factory=list)
    requests: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _trailing_revenue(store: Store, company_id: int, now: datetime) -> float | None:
    rows = store.facts_as_of(company_id, now, basis="CONSOLIDATED")
    ends = sorted({r["period_end"] for r in rows if r["line_item"] == "revenue"}, reverse=True)
    facts = FactSet(rows)
    for end in ends[:2]:
        q = facts.ttm("revenue", date.fromisoformat(end))
        if q.value:
            return q.value
    return None


def _store_extraction(store: Store, company_id: int, doc: dict, rec: dict, published: datetime | None,
                      now: datetime) -> tuple[int, int, str]:
    """(order events added, facts added, note) from one ai record. Only ACCEPTED / NEEDS_REVIEW records are used; a
    figure whose status, period, basis or unit is unknown is not stored (unknown stays unknown)."""
    state = rec.get("state")
    if state not in ("ACCEPTED", "NEEDS_REVIEW"):
        return 0, 0, f"extraction {state}: {rec.get('reject_reason') or ''}"
    method = Method.LLM if rec.get("method") == "LLM" else Method.RULE
    record = rec.get("record") or {}
    quote = next((e.get("quote", "") for e in rec.get("evidence") or [] if e.get("quote")), "")[:240]
    available = now
    if record.get("kind") == "ORDER" and record.get("order"):
        o = record["order"]
        if not o.get("status"):
            return 0, 0, "order status not stated: no event stored"
        event = OrderEvent(announced_at=published, kind=OrderKind(o.get("kind") or "WIN"),
                           status=OrderStatus(o["status"]), value=o.get("order_value"), unit=o.get("unit") or "CRORE",
                           currency=o.get("currency") or "INR", customer=o.get("customer"), segment=o.get("segment"),
                           duration_months=o.get("duration_months"), doc_id=doc["doc_id"], source_url=doc["url"],
                           evidence=quote, method=method, available_at=available)
        return (1 if store.add_order_event(company_id, event) else 0), 0, "order event"
    if record.get("kind") == "RESULTS" and record.get("results"):
        r = record["results"]
        if not (r.get("period_end") and r.get("period_type") and r.get("basis") and r.get("unit")):
            return 0, 0, "period, basis or unit not stated: no facts stored"
        added = 0
        for key, item in _RESULT_ITEMS.items():
            value = r.get(key)
            if value is None:
                continue
            fact = FinancialFact(line_item=item, period_end=date.fromisoformat(r["period_end"]),
                                 period_type=PeriodType(r["period_type"]), basis=Basis(r["basis"]), value=value,
                                 unit="INR" if item == "eps_diluted" else r["unit"], doc_id=doc["doc_id"],
                                 evidence=quote, method=method,
                                 state=FactState.ACCEPTED if state == "ACCEPTED" else FactState.NEEDS_REVIEW,
                                 available_at=available)
            try:
                _, how = store.add_fact(company_id, fact)
            except UnitError:
                continue
            added += how != "SAME"
        return 0, added, "results facts"
    return 0, 0, "nothing to store"


def _published(doc: dict) -> datetime | None:
    return datetime.fromisoformat(doc["published_at"].replace("Z", "+00:00")) if doc.get("published_at") else None


def _extract_one(store: Store, extract: Extractor, out: Summary, company_id: int, symbol: str, doc: dict, text: str,
                 now: datetime) -> None:
    """One document's text to ai and its record into the store. AI off or any HTTP failure: PENDING, counted."""
    published = _published(doc)
    try:
        rec = extract({"text": text[:400_000], "title": doc.get("title") or "", "url": doc["url"], "symbol": symbol,
                       "kind": "AUTO", "published_at": published.isoformat() if published else None,
                       "trailing_revenue_cr": _trailing_revenue(store, company_id, now)})
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        out.extraction_failed += 1
        store.set_extraction(doc["doc_id"], "PENDING", f"ai: {type(exc).__name__}")
        return
    events, facts, note = _store_extraction(store, company_id, doc, rec, published, now)
    out.extracted += 1
    out.order_events += events
    out.facts += facts
    store.set_extraction(doc["doc_id"], rec.get("state") or "UNKNOWN", note)


def refresh(cfg: dict, store: Store, *, now: datetime | None = None, transport: httpx.BaseTransport | None = None,
            extractor: Extractor | None = None, list_ai: Callable[[str, int], list] | None = None,
            sleep=None) -> Summary:
    now = now or datetime.now(UTC)
    out = Summary()
    fetcher = intake.PoliteFetcher(store, sources_from(cfg), transport=transport, now=lambda: now,
                                   **({"sleep": sleep} if sleep else {}))
    extract = extractor if extractor is not None else (
        ai_extractor(float(cfg.get("ai_timeout_seconds", 120))) if cfg.get("ai_extract", True) else None)
    list_ai = list_ai or (lambda symbol, days: intake.list_ai_filings(symbol, days=days))
    days = int(cfg.get("listing_days", 30))
    per_company = int(cfg.get("max_documents_per_company", 5))
    tolerance = float((cfg.get("reconcile") or {}).get("tolerance_pct", 2.0))
    sources = sources_from(cfg)
    try:
        for entry in (cfg.get("companies") or [])[: int(cfg.get("max_companies", 10))]:
            try:
                company = Company(nse_symbol=entry.get("nse_symbol"), bse_code=entry.get("bse_code"),
                                  isin=entry.get("isin"), name=entry["name"])
                company_id = store.upsert_company(company, now)
            except (ValueError, KeyError) as exc:
                out.errors.append(f"{entry.get('nse_symbol')}: identity {exc}"[:200])
                continue
            out.companies += 1
            listed: list[tuple[intake.ListedFiling, str]] = []
            plan = []
            if company.nse_symbol and sources.get("ai_filings") and sources["ai_filings"].enabled:
                plan.append(("ai_filings", lambda: list_ai(company.nse_symbol, days)))
            if company.bse_code and sources.get("bse_announcements") and sources["bse_announcements"].enabled:
                plan.append(("bse_announcements", lambda: intake.list_bse(fetcher, company.bse_code, days=days)))
            if entry.get("ir_page") and sources.get("company_ir") and sources["company_ir"].enabled:
                plan.append(("company_ir", lambda: intake.list_company_ir(fetcher, entry["ir_page"], company.name)))
            for sid, lister in plan:
                try:
                    listed += [(item, sid) for item in lister()]
                except intake.FetchRefused as exc:
                    out.refused[exc.reason] = out.refused.get(exc.reason, 0) + 1
                except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                    out.errors.append(f"{company.nse_symbol} {sid}: {type(exc).__name__}"[:200])
            out.listed += len(listed)
            fetched, this_run = 0, set()
            for item, sid in sorted(listed, key=lambda p: p[0].published_at or now, reverse=True):
                if fetched >= per_company:
                    break
                got = intake.intake(fetcher, store, company_id, item, sid)
                if got.status.startswith("REFUSED_"):
                    reason = got.status.removeprefix("REFUSED_")
                    out.refused[reason] = out.refused.get(reason, 0) + 1
                    continue
                if got.status == "DUPLICATE_CONTENT":
                    out.duplicates += 1
                if got.status != "NEW":
                    continue
                fetched += 1
                out.new_documents += 1
                this_run.add(got.doc_id)
                if got.text is not None and extract is not None:
                    _extract_one(store, extract, out, company_id, company.nse_symbol or "",
                                 store.find_document(url=item.url), got.text, now)
            # documents whose extraction waited for the AI (it was off): read again politely, within the same budget
            if extract is not None:
                # a stored-news document (fundamentals.news_stream, T-3747) is retried by that job from the news store,
                # never fetched from its publisher here
                for doc in [d for d in store.documents("PENDING") if d["company_id"] == company_id
                            and d["extraction_note"] and d["doc_id"] not in this_run and d.get("source_id") != "news_stream"]:
                    if fetched >= per_company:
                        break
                    fetched += 1
                    text = intake.reread(fetcher, doc)
                    if text:
                        _extract_one(store, extract, out, company_id, company.nse_symbol or "", doc, text, now)
            for row in backlog.reconcile_series(store.backlog_series(company_id, now), tolerance):
                if row["row_id"] is not None:
                    store.set_reconcile(row["row_id"], row["residual_cr"], row["state"])
                    out.reconciled += 1
    finally:
        out.requests = fetcher.requests
        fetcher.close()
    return out


def plain_line(s: Summary) -> str:
    refused = ", ".join(f"{k.lower().replace('_', ' ')} {v}" for k, v in sorted(s.refused.items())) or "none"
    return (f"Company research: {s.companies} companies, {s.new_documents} new filings read ({s.duplicates} copies "
            f"skipped), {s.order_events} order events and {s.facts} figures stored, {s.extraction_failed} extractions "
            f"waiting for the AI, {s.requests} web requests; refused: {refused}; problems: {len(s.errors)}.")


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        cfg = load_config()
    except (OSError, ValueError) as exc:
        print(f"Company research: config unreadable ({exc})", flush=True)
        return EXIT_CONFIG
    store = Store()
    if "--enable-source" in args:
        sid = args[args.index("--enable-source") + 1]
        store.enable_source(sid)
        print(f"Company research: source {sid} enabled again by the owner", flush=True)
        return 0
    now = now or datetime.now(UTC)
    if not cfg.get("enabled"):
        print("Company research: switched off (config/fundamentals.yaml enabled: false)", flush=True)
        return 0
    if held(now, cfg):
        print("Company research: skipped, the market-day hold is on (off-market job only)", flush=True)
        return 0
    summary = refresh(cfg, store, now=now)
    from shared.contracts.batch_result import report
    report(summary.new_documents, detail=plain_line(summary))
    print(plain_line(summary), flush=True)
    print(json.dumps(summary.as_dict(), default=str), flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
