"""After-close job ``fundamentals_news`` (T-3747, owner 16 Nov 2026): fact extraction over the STORED news stream.

The filing refresh (fundamentals.job) reads nothing for most names: no company IR page is configured and the exchange
filings list only the four config companies. This job reads what MarketMind already holds instead:
1. the watch names: ai's watch list (holdings and today's ideas, GET /v1/news/briefings/watch) plus the config
   companies, at most ``news_stream.max_names``;
2. for each name, the stored stories of the last ``news_stream.days`` days whose MAIN subject is that name (GET /v1/news
   ``about``; a story that only mentions it is left out), newest first, at most ``max_stories_per_name``;
3. each story not yet stored: its provenance (link, publisher, publish time, a hash of the stored text) into the
   fundamentals store as a document of source ``news_stream``, and its stored text (title and summary, no new fetch)
   sent to ai for extraction (POST /v1/news/extract); the record is stored by the filing refresh's own rule
   (fundamentals.job._store_extraction: unknown stays unknown, never guessed).
No web request is made to any publisher (the text is the news store's). Off-market only (the same hold as the filing
refresh). Every failure is counted, never raised; AI off leaves the documents PENDING for the next night. Never an order.
The extractions show in News › Insights as "extracted facts" with their links (ai GET /v1/news/extractions).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Callable

import httpx

from fundamentals import intake
from fundamentals import job as filing_job
from fundamentals.config import load_config
from fundamentals.records import Company, FilingDocument
from fundamentals.store import Store

SOURCE_ID = "news_stream"
Reader = Callable[[str, dict], dict]


@dataclass
class StreamSummary:
    names: int = 0
    stories: int = 0
    new_documents: int = 0
    already: int = 0
    extracted: int = 0
    extraction_failed: int = 0
    order_events: int = 0
    facts: int = 0
    errors: list = field(default_factory=list)


def ai_reader(timeout: float, transport: httpx.BaseTransport | None = None) -> Reader:
    from shared.contracts.ai_client import client_token
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    token = client_token("SCHEDULER_AIAD_TOKEN_FILE")

    def get(path: str, params: dict) -> dict:
        if not token:
            raise RuntimeError("no AI client token")
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=5.0)) as client:
            resp = client.get(f"{base}{path}", params=params, headers={"Authorization": f"Bearer {token}"})
        resp.raise_for_status()
        return resp.json()
    return get


def watch_names(cfg: dict, read: Reader) -> list[str]:
    stream = cfg.get("news_stream") or {}
    names: list[str] = []
    try:
        names += [str(s).upper() for s in (read("/v1/news/briefings/watch", {}).get("symbols") or [])]
    except (httpx.HTTPError, RuntimeError, ValueError):
        pass
    names += [str(c.get("nse_symbol")).upper() for c in cfg.get("companies") or [] if c.get("nse_symbol")]
    return list(dict.fromkeys(n for n in names if n))[: int(stream.get("max_names", 25))]


def company_of(cfg: dict, symbol: str) -> Company:
    """The identity a watch name is stored under: a config company keeps its own name and exchange codes (T-3801: the
    stored-news job renamed "Bharat Electronics Limited" to "BEL"); any other name is its symbol."""
    entry = next((c for c in cfg.get("companies") or [] if str(c.get("nse_symbol") or "").upper() == symbol), None)
    if entry is None:
        return Company(nse_symbol=symbol, name=symbol)
    return Company(nse_symbol=symbol, bse_code=entry.get("bse_code"), isin=entry.get("isin"),
                   name=entry.get("name") or symbol)


def main_subject_stories(body: dict, symbol: str) -> list[dict]:
    """Stories whose main subject is ``symbol`` (``symbols``), with a link; newest first. Mentions are left out."""
    items = [i for i in (body.get("items") or []) if isinstance(i, dict) and i.get("url")
             and symbol in [str(s).upper() for s in i.get("symbols") or []]]
    return sorted(items, key=lambda i: str(i.get("published_at") or ""), reverse=True)


def story_text(item: dict) -> str:
    return "\n\n".join(x for x in (str(item.get("title") or "").strip(), str(item.get("summary") or "").strip()) if x)


def _published(item: dict) -> datetime | None:
    raw = item.get("published_at")
    if not raw:
        return None
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else None   # a time without a zone is not guessed


def run(cfg: dict, store: Store, *, now: datetime | None = None, read: Reader | None = None,
        extractor: filing_job.Extractor | None = None) -> StreamSummary:
    now = now or datetime.now(UTC)
    stream = cfg.get("news_stream") or {}
    timeout = float(cfg.get("ai_timeout_seconds", 120))
    read = read or ai_reader(min(timeout, 30.0))
    extract = extractor if extractor is not None else (filing_job.ai_extractor(timeout) if cfg.get("ai_extract", True) else None)
    hours = int(stream.get("days", 3)) * 24
    per_name = int(stream.get("max_stories_per_name", 5))
    out = StreamSummary()
    progress = filing_job.Summary()
    budget = int(stream.get("max_extractions_per_run", 12))   # AI calls per run: fits the job's timeout

    def extract_now(company_id: int, symbol: str, doc: dict, text: str) -> None:
        nonlocal budget
        if extract is None or not text or budget <= 0:
            return
        budget -= 1
        filing_job._extract_one(store, extract, progress, company_id, symbol, doc, text, now)

    for symbol in watch_names(cfg, read):
        out.names += 1
        try:
            body = read("/v1/news", {"about": symbol, "window_hours": hours, "limit": int(stream.get("page_limit", 60))})
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            out.errors.append(f"{symbol}: news {type(exc).__name__}")
            continue
        stories = main_subject_stories(body, symbol)[:per_name]
        out.stories += len(stories)
        if not stories:
            continue
        try:
            company_id = store.upsert_company(company_of(cfg, symbol), now)
        except ValueError as exc:   # a config code that differs from the stored one: this name is skipped, the run goes on
            out.errors.append(f"{symbol}: stored identity differs from the settings ({str(exc)[:120]}); its stories were skipped")
            continue
        for item in stories:
            text = story_text(item)
            known = store.find_document(url=item["url"])
            if known is not None:
                out.already += 1
                # an extraction that waited for the AI is tried again from the stored text (never the publisher)
                if known.get("source_id") == SOURCE_ID and known.get("extraction_state") == "PENDING":
                    extract_now(company_id, symbol, known, text)
                continue
            doc = FilingDocument(url=item["url"], source_id=SOURCE_ID, publisher=str(item.get("publisher") or "news")[:200],
                                 kind=intake._kind_for(item.get("topic"), item.get("title")), title=str(item.get("title") or "")[:400],
                                 published_at=_published(item), retrieved_at=now,
                                 sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), mime="text/plain",
                                 pages=None, bytes=len(text.encode("utf-8")))
            doc_id, created = store.add_document(company_id, doc)
            if not created:
                out.already += 1
                continue
            out.new_documents += 1
            extract_now(company_id, symbol, store.find_document(url=item["url"]), text)
    out.extracted, out.extraction_failed = progress.extracted, progress.extraction_failed
    out.order_events, out.facts = progress.order_events, progress.facts
    return out


def plain_line(s: StreamSummary) -> str:
    return (f"Stored news facts: {s.names} names, {s.stories} stories about them, {s.new_documents} new read "
            f"({s.already} already read), {s.extracted} extracted ({s.order_events} order events, {s.facts} figures), "
            f"{s.extraction_failed} waiting for the AI; problems: {len(s.errors)}"
            + (f" ({'; '.join(s.errors[:3])})." if s.errors else "."))


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    try:
        cfg = load_config()
    except (OSError, ValueError) as exc:
        print(f"Stored news facts: config unreadable ({exc})", flush=True)
        return filing_job.EXIT_CONFIG
    now = now or datetime.now(UTC)
    if not cfg.get("enabled") or not (cfg.get("news_stream") or {}).get("enabled"):
        print("Stored news facts: switched off (config/fundamentals.yaml)", flush=True)
        return 0
    if filing_job.held(now, cfg):
        print("Stored news facts: skipped, the market-day hold is on (off-market job only)", flush=True)
        return 0
    summary = run(cfg, Store(), now=now)
    from shared.contracts.batch_result import report
    report(summary.new_documents, detail=plain_line(summary))
    print(plain_line(summary), flush=True)
    print(json.dumps(summary.__dict__, default=str), flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
