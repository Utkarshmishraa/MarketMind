"""The news service API (compose service ``ai``): the stored news, filings, Drishti view and the news job's record.
Service clients only (bearer token); the one writer is the news job started by ``ai-router serve``. No model runs here.
"""
from __future__ import annotations

import hmac
import os
import re
import time
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from aiad.security import clients as client_registry
from aiad.security.clients import verify as verify_client
from aiad.storage.db import connect, default_data_dir, migrate

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


_SERVICE_HOST = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


def service_hosts() -> frozenset[str]:
    """T-795 (owner 15 Oct): in Docker, core reaches ai on the private compose network by its service name. Only the
    bearer-token SERVICE routes accept that one name (AI_SERVICE_HOST, a single DNS label such as 'aiad'); the
    browser-session routes stay loopback-only. Unset or malformed = loopback only (the default)."""
    name = os.environ.get("AI_SERVICE_HOST", "").strip().lower()
    return frozenset({name}) if _SERVICE_HOST.match(name) and name not in {"localhost"} else frozenset()


def _hostname(host_header: str) -> str:
    if host_header.startswith("["):  # IPv6 literal, optionally followed by :port
        return host_header.split("]", 1)[0] + "]"
    return host_header.split(":", 1)[0]


def _news_unreadable(exc: Exception) -> str:
    """The reason of a news read whose store did not answer; the store logs SQLite's own words (T-4161)."""
    from aiad.news import store as news_store
    return news_store.unreadable(exc)


class NewsExtractRequest(BaseModel):
    """One filing's text for aiad.news.extract (core's company research intake sends it; the text is never stored)."""
    model_config = {"extra": "forbid"}
    text: str = Field(min_length=1, max_length=400_000)
    title: str = Field(default="", max_length=400)
    url: str = Field(default="", max_length=2000)
    symbol: str = Field(default="", max_length=40)
    kind: str = Field(default="AUTO", pattern=r"^(AUTO|ORDER|RESULTS)$")
    published_at: str | None = Field(default=None, max_length=40)
    trailing_revenue_cr: float | None = Field(default=None, gt=0)


class NewsWatchKept(BaseModel):
    """T-4079: a part of the watch list the broker could not read this time and kept from an earlier read."""
    part: Literal["holdings", "positions", "ideas"]
    as_of: datetime


class NewsWatchRequest(BaseModel):
    symbols: list[str] = Field(max_length=500)
    kept: list[NewsWatchKept] = Field(default_factory=list, max_length=3)


CLIENT_REQUESTS_PER_MINUTE = 60


MAX_REQUEST_BYTES = 256 * 1024


def create_app(db_path: Path | None = None) -> FastAPI:
    database = db_path or default_data_dir() / "aiad.sqlite3"
    hits: dict[str, deque[float]] = defaultdict(deque)  # per-client request times for rate limiting

    def open_db(any_thread: bool = False):
        conn = connect(database, any_thread=any_thread)
        migrate(conn)
        return conn

    app = FastAPI(title="MarketMind News", version="0.2.0", docs_url=None, redoc_url=None, openapi_url=None)

    # ---- service clients (for example the broker): bearer tokens ----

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
        # T-4217 (live 19 Nov 2026, 16:05 release: the broker's News and AI page reads were refused 429 for 15 minutes):
        # the broker, ideas, trades and jobs services all send the ONE client token `mia`, and the budget was counted
        # per token, so the four services' start-up reads and the verifiers' page reads shared 60 a minute. The budget
        # is per caller: the token AND the service address the call came from (each compose service has its own).
        now = time.monotonic()
        caller = f"{name}@{request.client.host if request.client else '?'}"
        window = hits[caller]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= CLIENT_REQUESTS_PER_MINUTE:
            retry = max(1, int(60.0 - (now - window[0])) + 1)
            raise HTTPException(status_code=429, detail="rate limit exceeded; slow down", headers={"Retry-After": str(retry)})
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

    def check_size(request: Request) -> None:
        try:
            declared = int(request.headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > MAX_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="request too large")

    @app.get("/v1/health")
    def health(client: str = Depends(client_guard)) -> dict:
        return {"ok": True}

    # ---- news (T-1158/T-1159): ai owns ingestion, dedup and the news store; hosts read with capability news/read ----

    @app.get("/v1/news")
    def news_page(region: str = "IN", large_only: bool = False, include_us_macro: bool = True, min_sources: int = 1,
                  offset: int = 0, limit: int = 18, window_hours: int = 72, linked_only: bool = False,
                  about: str = "", category: str = "", severity: str = "", official_only: bool = False,
                  source: str = "", sector: str = "", owner: bool = False, client: str = Depends(client_guard)) -> dict:
        """A page of stored stories (contract aiad.news.v1). Never fetches feeds itself: the news job is the writer.
        T-4067: ``owner`` (set by the broker from the web front door's owner mark) adds the owner-only sources' stories
        (BSE); without it they are not served, and the default is without it."""
        import sqlite3

        from aiad.news import contracts as news_contracts
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        offset, limit = max(0, offset), max(1, min(news_contracts.MAX_PAGE, limit))
        try:
            conn = news_store.connect()
            try:
                body = news_store.page(conn, region=region, large_only=large_only, include_us_macro=include_us_macro,
                                       min_sources=max(1, min(100, min_sources)), offset=offset, limit=limit,
                                       window_hours=window_hours, linked_only=linked_only, about=about,
                                       category=category[:40], severity=severity[:10], official_only=official_only,
                                       source=source[:80], sector=sector[:80], owner=owner)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_contracts.unavailable(_news_unreadable(exc), offset, limit)
        return news_contracts.NewsPage.model_validate(body).model_dump(mode="json")

    @app.get("/v1/news/symbols")
    def news_symbols(window_hours: int = 24, client: str = Depends(client_guard)) -> dict:
        """T-2778: how many stored stories name each NSE symbol in the last ``window_hours`` (the Desk's advisory
        "stock in play" label, read by the ideas service). Read-only; never fetches feeds."""
        import sqlite3

        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            conn = news_store.connect()
            try:
                return news_store.symbol_counts(conn, window_hours=window_hours)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"symbols": {}, "window_hours": window_hours, "as_of": None, "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/sources")
    def news_sources(client: str = Depends(client_guard)) -> dict:
        """T-3738: each feed's health (aiad.news.health.view: state, last good read, last error), for core's alert
        on an official source with no good read in session (ideas/alerts/news_sources.py). Read-only; never fetches."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import health as news_health
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        now = datetime.now(UTC)
        try:
            conn = news_store.connect()
            try:
                return {"as_of": now.isoformat(), "status": "OK", "sources": news_health.view(conn, now)}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"as_of": now.isoformat(), "status": "UNAVAILABLE", "sources": [],
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/filings")
    def news_filings(symbol: str, days: int = 30, client: str = Depends(client_guard)) -> dict:
        """The stored exchange filings that name ``symbol`` (link = the filing document), for core's company research
        intake (core/fundamentals/intake.py). Read-only; never fetches feeds."""
        import sqlite3

        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not symbol.strip() or len(symbol) > 40:
            raise HTTPException(status_code=422, detail="symbol is required (at most 40 characters)")
        try:
            conn = news_store.connect()
            try:
                return news_extract.filings_for(conn, symbol, days=days)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"symbol": symbol.upper(), "days": days, "items": [], "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc)}

    @app.post("/v1/news/extract")
    def news_extract_route(body: NewsExtractRequest, client: str = Depends(client_guard)) -> dict:
        """Financial facts from one filing's text (aiad.news.extract): sanitised, schema-locked local model with the rule
        reader as fallback, every number checked against the text, stored in news_extractions. The jobs client's run
        grant (knowledge/intake). A model failure never fails the call: the rule reader's record is returned, labelled."""
        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "knowledge/intake")
        conn = news_store.connect(timeout=10.0)
        try:
            return news_extract.extract_document(conn, text=body.text, title=body.title, url=body.url,
                                                 symbol=body.symbol, kind=body.kind, published_at=body.published_at,
                                                 trailing_revenue_cr=body.trailing_revenue_cr)
        finally:
            conn.close()

    @app.get("/v1/news/extractions")
    def news_extractions(symbol: str = "", since: str = "", limit: int = 200, client: str = Depends(client_guard)) -> dict:
        """The stored, accepted extraction records of ``symbol`` available at or after ``since`` (ISO), newest first:
        News › Insights' extracted facts (core ideas/mood/service.py). T-4050: the 16 Nov route cleanup deleted this read
        as a retired web-app route while the mood service still asked for it, so every name answered "not available"."""
        import sqlite3

        from aiad.news import extract as news_extract
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            conn = news_store.connect()
            try:
                items = news_extract.extractions(conn, symbol=symbol[:40], since=since[:40] or None, limit=limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"items": [], "status": "UNAVAILABLE", "reason": _news_unreadable(exc)}
        return {"items": items, "status": "OK", "schema_version": news_extract.SCHEMA_VERSION}

    @app.get("/v1/news/known_before")
    def news_known_before(at: str, lookback_hours: int = 72, source: str = "", limit: int = 500,
                          client: str = Depends(client_guard)) -> dict:
        """T-3609: the reports the store had first seen at or before ``at`` (ISO time), each as the version and topic
        version available then, never a later correction (replays and backtests). Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import history as news_history
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO date-time") from exc
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        ids = [s.strip() for s in source.split(",") if s.strip()] or None
        try:
            conn = news_store.connect()
            try:
                return news_history.known_before(conn, moment, lookback_hours=lookback_hours, source_ids=ids, limit=limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"schema_version": news_history.SCHEMA, "known_before": moment.isoformat(), "status": "UNAVAILABLE",
                    "reason": _news_unreadable(exc), "items": [], "returned": 0}

    @app.get("/v1/news/context")
    def news_context(at: str, symbol: str, side: str = "", lookback_hours: int = 24,
                     client: str = Depends(client_guard)) -> dict:
        """T-3611 step 5: one alert's news context as the store knew it at ``at`` (aiad.news.context): the events
        linked to ``symbol`` and their known effect against ``side`` (BULLISH / BEARISH). Information only. Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import context as news_context_read
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="at must be an ISO date-time") from exc
        if not symbol.strip():
            raise HTTPException(status_code=422, detail="symbol is required")
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        try:
            conn = news_store.connect()
            try:
                return news_context_read.read(conn, moment, symbol, side,
                                              lookback_hours=max(1, min(72, lookback_hours)))
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return news_context_read.build({"status": "UNAVAILABLE", "items": [],
                                            "reason": _news_unreadable(exc)},
                                           symbol, side, moment)

    @app.get("/v1/news/releases")
    def news_releases(since: str, limit: int = 200, client: str = Depends(client_guard)) -> dict:
        """T-3611: scheduled releases' own announcements as first seen (aiad.news.releases), for core market_events to
        pair with the scheduled time. Read-only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import releases as news_releases_store
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        try:
            moment = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="since must be an ISO date-time") from exc
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
        try:
            conn = news_store.connect()
            try:
                items = news_releases_store.since(conn, moment, limit)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"status": "UNAVAILABLE", "reason": _news_unreadable(exc),
                    "items": []}
        return {"status": "OK", "since": moment.isoformat(), "items": items}

    @app.get("/v1/news/events/{event_id}")
    def news_event(event_id: str, owner: bool = False, client: str = Depends(client_guard)) -> dict:
        """T-3611 step 8: one event as known now (aiad.news.marks.event_view): its status, every linked article version
        with its role (corrections and denials are rows of their own), published vs first-seen times, what it reaches."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import marks as news_marks
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"ev_[0-9a-f]{24}", event_id):
            raise HTTPException(status_code=404, detail="news event not found")
        try:
            conn = news_store.connect()
            try:
                body = news_marks.event_view(conn, event_id, datetime.now(UTC), owner=owner)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "reason": _news_unreadable(exc)}
        if body is None:
            raise HTTPException(status_code=404, detail="news event not found")
        return {"store_status": "OK", **body}

    @app.get("/v1/news/exposure")
    def news_exposure(symbol: str, client: str = Depends(client_guard)) -> dict:
        """T-3611 step 8: one instrument's modelled exposure links (aiad.news.marks.exposure_of): DIRECT drivers and its
        sector's drivers (INDIRECT). UNCALIBRATED; information only."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import marks as news_marks
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[A-Z0-9&\-]{1,30}", symbol.strip().upper()):
            raise HTTPException(status_code=422, detail="symbol must be an NSE symbol")
        try:
            conn = news_store.connect()
            try:
                return {"store_status": "OK", **news_marks.exposure_of(conn, symbol, datetime.now(UTC))}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "symbol": symbol.upper(), "links": [],
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/drishti/intelligence")
    def news_drishti_intelligence(days: int = 30, client: str = Depends(client_guard)) -> dict:
        """T-4119: every Drishti measure in one view (aiad.news.drishti_intel): label shares, abnormal next-session and
        next-3-session returns from market-data's recorded closes, by label with a seeded placebo, the OLS on the label
        score, the per-company table, the newest 100 items and freshness. Stored data only: 0 credits, no Kite call."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import drishti_intel
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not 1 <= days <= 180:
            raise HTTPException(status_code=422, detail="days must be 1 to 180")
        try:
            conn = news_store.connect()
            try:
                now = datetime.now(UTC)
                body = drishti_intel.view(conn, now, days=days)
                from aiad.news import drishti_reads
                if body.get("status") != "EMPTY" and days == drishti_reads.RECORD_DAYS:   # T-4119: the record the reads quote
                    drishti_reads.save_record(conn, body, now)
                return {"store_status": "OK", **body}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": drishti_intel.SCHEMA, "label": drishti_intel.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/drishti/reads")
    def news_drishti_reads(symbols: str, days: int = 3, aggregate: bool = False,
                           client: str = Depends(client_guard)) -> dict:
        """T-4119: the Drishti sentiment read of each asked company (comma list, at most 400) and, with ``aggregate``, of
        their distinct stories together (an index's members): counts by provider label, newest, recency-weighted score,
        the stored company facts (results, calls, filings, block deals) and the MEASURED value of the labels (the News ›
        Drishti table's verdict: edge / no edge / too early). Stored data only: 0 credits, no Kite call. Information only."""
        import re
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import drishti_intel, drishti_reads
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        names = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        if not names or len(names) > drishti_reads.MAX_SYMBOLS or not all(re.fullmatch(r"[A-Z0-9&\-]{1,30}", s) for s in names):
            raise HTTPException(status_code=422, detail="symbols must be 1 to 400 NSE symbols, comma separated")
        if not 1 <= days <= 30:
            raise HTTPException(status_code=422, detail="days must be 1 to 30")
        try:
            conn = news_store.connect()
            try:
                return {"store_status": "OK", **drishti_reads.reads(conn, datetime.now(UTC), names, days=days,
                                                                    aggregate=aggregate)}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": drishti_reads.SCHEMA, "label": drishti_intel.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/event_classes")
    def news_event_classes(days: int = 90, symbol: str = "", client: str = Depends(client_guard)) -> dict:
        """T-3749 (slice): the MEASURED past effect of each kind of official filing (aiad.news.event_classes): n filings,
        next-session and next-3-session return against the traded universe with a seeded placebo, from stored public
        filings and market-data's recorded closes (0 credits, no Kite call). With ``symbol``: that name's resolved
        filings of the last 24 hours, each with its kind's measured effect. Context, never a signal or a gate."""
        import sqlite3
        from datetime import UTC, datetime

        from aiad.news import event_classes
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not 1 <= days <= 180:
            raise HTTPException(status_code=422, detail="days must be 1 to 180")
        if symbol and not re.fullmatch(r"[A-Z0-9&\-]{1,30}", symbol.strip().upper()):
            raise HTTPException(status_code=422, detail="symbol must be an NSE symbol")
        now = datetime.now(UTC)
        try:
            conn = news_store.connect()
            try:
                body = event_classes.cached_view(conn, now, days=days)
                if symbol:
                    return {"store_status": "OK", **event_classes.today_for(conn, symbol, now, body)}
                return {"store_status": "OK", **body}
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"store_status": "UNAVAILABLE", "schema": event_classes.SCHEMA, "label": event_classes.LABEL,
                    "reason": _news_unreadable(exc)}

    @app.get("/v1/news/items/{key}")
    def news_item(key: str, owner: bool = False, client: str = Depends(client_guard)) -> dict:
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise HTTPException(status_code=404, detail="news item not found")
        conn = news_store.connect()
        try:
            story = news_store.get(conn, key, owner=owner)   # T-4067: an owner-only source's story is the owner's only
        finally:
            conn.close()
        if story is None:
            raise HTTPException(status_code=404, detail="news item not found")
        return story

    @app.post("/v1/news/briefings/watch")
    def news_watch_write(body: NewsWatchRequest, client: str = Depends(client_guard)) -> dict:
        """T-3109: your symbols (the broker's holdings and today's ideas), which mood and company research follow.
        Symbols only, no quantity; kept in the news store and used for nothing else. The run grant, as the knowledge intake."""
        from datetime import UTC, datetime

        from aiad.news import store as news_store

        require_capability(client, "knowledge/intake")
        conn = news_store.connect()
        try:
            kept = [{"part": k.part, "as_of": k.as_of.astimezone(UTC).isoformat()} for k in body.kept]
            return {"status": "OK", "symbols": news_store.save_watch(conn, body.symbols, datetime.now(UTC), kept=kept)}
        finally:
            conn.close()

    @app.get("/v1/news/briefings/watch")
    def news_watch_read(client: str = Depends(client_guard)) -> dict:
        """T-3747: the watch names (holdings and today's ideas, symbols only) for core's extraction over the stored news
        stream (core/fundamentals/news_stream.py). Read-only."""
        from aiad.news import store as news_store

        require_capability(client, "news/read")
        conn = news_store.connect()
        try:
            return {"status": "OK", "symbols": sorted(news_store.watch_symbols(conn)),
                    **news_store.watch_freshness(conn, datetime.now(UTC))}
        finally:
            conn.close()

    @app.get("/v1/operations/jobs")
    def operations_jobs(client: str = Depends(client_guard)) -> dict:
        """The news job and its recent runs, for a host's batch page. A locked store leaves it without history."""
        import sqlite3

        from aiad.news import job as news_job_module
        from aiad.news import store as news_store

        try:
            conn = news_store.connect()
            try:
                runs = news_store.recent_runs(conn, 20)
            finally:
                conn.close()
        except sqlite3.Error:
            runs = []
        return {"jobs": [news_job_module.job_view(runs)]}

    return app
