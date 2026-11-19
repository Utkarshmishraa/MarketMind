"""The server's news READ adapter (T-1159): the AI app is the one news writer; /news keeps its shape and reads it.

    the AI app answers OK / STALE                       -> its page (contract aiad.news.v1) mapped to the legacy /news
                                                           item shape the web already reads
    the AI app off / refused / UNAVAILABLE / malformed  -> the last headlines in this server's old store (news.db,
                                                           market_feed), read-only, labelled STALE (never an error page)

T-1257 (lead decision 1 Nov 2026): the server's own collector and the writer switch MARKETMIND_NEWS_WRITER are deleted.
The local copy (machine role dev) runs no news writer: its stored headlines say "stored news, not refreshed on the
local copy", never live.

Every answer carries `freshness` {status, source, reason, asOf, contract}. The call to the AI app is bounded
(NEWS_AIAD_TIMEOUT_SECONDS, default 2.5 s), so no screen or decision ever waits on it. Nothing here writes news.db.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import ai_state   # T-1812: the one 'AI is off' answer (core/ai_state.py)
from src.core.swr import Keeper, SWRCache, SafeReason
from src.services import ai_gateway, market_feed, market_state_service

SCHEMA = "aiad.news.v1"
MAX_PAGE = 60   # ai's largest page (aiad.news.contracts.MAX_PAGE)
_WHY = "Reported information; no trade recommendation."


def _timeout() -> float:
    try:
        return max(0.5, min(10.0, float(os.getenv("NEWS_AIAD_TIMEOUT_SECONDS", "2.5"))))
    except ValueError:
        return 2.5


def to_legacy_item(story: dict) -> dict:
    """One aiad.news.v1 story as the legacy /news item (NewsItem), keeping its dedup key and feed id for citations."""
    prov = story.get("provenance") or {}
    counted = list(prov.get("sources") or [])
    shown = list(prov.get("display_sources") or counted or [story.get("publisher") or ""])
    return {
        "id": story["dedup_key"],
        "dedupKey": story["dedup_key"],
        "sourceId": story.get("source_id"),
        "ingestedAt": story.get("ingested_at"),
        "title": story.get("title") or "Untitled story",
        "description": story.get("summary") or "",
        "source": " | ".join(s for s in shown if s),
        "publisher": story.get("publisher") or "",
        # T-3099: every outlet's report of this story (aiad.news.grouping), and whether any text beyond the headline exists
        "detail": story.get("detail"),
        "firstReportedAt": story.get("first_reported_at"),
        "reportCount": int(story.get("report_count") or 1),
        "reports": [{"id": r.get("dedup_key"), "title": r.get("title") or "", "publisher": r.get("publisher") or "",
                     "url": r.get("url"), "publishedAt": r.get("published_at") or "", "summary": r.get("summary") or ""}
                    for r in story.get("reports") or []],
        "url": story.get("url"),
        "publishedAt": story.get("published_at") or "",
        "signal": "INFORMATION",
        "confidence": None,
        "indiaImpact": [dict(c) for c in story.get("india_impact") or []],
        "tickers": list(story.get("symbols") or []),
        # owner 16 Nov 2026: the other stocks a list or roundup article names ("also mentioned in"), never its tickers
        "mentions": list(story.get("mentions") or []),
        # T-3738: the one resolver's answer, so a story with no main stock says why in words (never a guessed symbol)
        "entity": dict(story["entity"]) if isinstance(story.get("entity"), dict) else None,
        "region": story.get("region") or "GLOBAL",
        "marketCapBucket": story.get("market_cap_bucket") or "LARGE",
        "sectors": ["Macro"],
        "macroFactors": list(story.get("macro_factors") or []),
        "verification": {"verified": False, "sources": counted, "sourceCount": int(prov.get("source_count") or 0),
                         "clusterSize": int(prov.get("cluster_size") or 1)},
        "rankScore": float(story.get("rank_score") or 0.0),
        "whyThisCall": _WHY,
        "aiPreview": source_preview(counted),
        # T-3611 step 8: category, severity, the official / reported mark, sentiment, classified or pending, its event
        "marks": dict(story["marks"]) if isinstance(story.get("marks"), dict) else None,
    }


def source_preview(counted: list[str]) -> dict:
    """The story's computed lines (model NOT_RUN: no AI wrote them). T-3119: a story's one AI text is its cited briefing."""
    return {"model": "NOT_RUN", "runId": "", "keyTakeaways": [
        f"We checked {len(counted)} sources for this story: {', '.join(counted)}.",
        "Informational coverage; possible India effects require confirmation from market data."]}


def source_health(row: dict) -> dict:
    """T-3609: one feed's health from ai (aiad.news.health.view) in the page's camelCase shape."""
    return {"sourceId": str(row.get("source_id") or ""), "name": str(row.get("name") or row.get("source_id") or ""),
            "tier": row.get("tier") or "PUBLISHER", "kind": row.get("kind") or "", "state": row.get("state") or "",
            "health": row.get("health") or "NEVER_READ", "licence": row.get("licence") or "", "content": row.get("content") or "",
            "lastFetchAt": row.get("last_fetch_at"), "lastOkAt": row.get("last_ok_at"), "lastItemAt": row.get("last_item_at"),
            "lastItemsAt": row.get("last_items_at"),   # T-3738: its last good read (one that listed items)
            "lastError": row.get("last_error"), "lastErrorAt": row.get("last_error_at"),
            "consecutiveErrors": int(row.get("consecutive_errors") or 0), "itemsLast": int(row.get("items_last") or 0),
            # T-3611: the registry fields and the newest errors
            "classification": row.get("classification") or "", "attribution": row.get("attribution") or "",
            "retentionDays": row.get("retention_days"), "redistribution": row.get("redistribution") or "",
            "pollingSeconds": row.get("polling_seconds"),
            "errorHistory": [{"at": e.get("at"), "error": str(e.get("error") or "")} for e in row.get("error_history") or []
                             if isinstance(e, dict)]}


def to_legacy_page(body: dict) -> dict:
    """An ai page as the legacy /news payload (NewsListResponse) plus `freshness`."""
    ingestion = body.get("ingestion") or {}
    mood = body.get("market_mood") or {}
    return {
        "items": [to_legacy_item(s) for s in body.get("items") or []],
        "total": int(body.get("total") or 0),
        "reportsTotal": int(body.get("reports_total") or 0),
        "hiddenNotNews": int(body.get("hidden_not_news") or 0),
        "page": dict(body["page"]),
        "marketMood": {"bias": mood.get("bias") or "balanced", "topFactors": list(mood.get("top_factors") or [])},
        "ingestion": {"sourceCount": int(ingestion.get("source_ok_count") or 0),
                      "activeSources": int(ingestion.get("source_total_count") or 0),
                      "sourcesCompleted": int(ingestion.get("source_total_count") or 0),
                      "totalRawFetched": int(ingestion.get("total_raw_fetched") or 0),
                      "dedupeMode": ingestion.get("dedupe_mode") or "aiad-cluster+alias",
                      "errors": list(ingestion.get("errors") or []), "refreshing": False,
                      "sources": [source_health(s) for s in ingestion.get("sources") or [] if isinstance(s, dict)],
                      # T-3837: a plain sentence when the company names stories are matched with are not current
                      "namesNote": (ingestion.get("names") or {}).get("note")},
        "fetchedAt": body.get("fetched_at"),
        "freshness": {"status": body.get("status"), "source": "aiad", "reason": body.get("reason"),
                      "asOf": body.get("fetched_at"), "contract": body.get("schema_version")},
    }


# T-1515 (owner 23 Oct 2026: every page too slow; /news took 3.9-4.0 s on every read): with the ai container
# stopped, its compose name ("ai") no longer resolves, and that DNS lookup takes ~4 s inside the server container on
# every call. httpx's timeout does not bound name resolution, so (1) the call runs in a worker and the caller waits at
# most _timeout(); (2) after a call that did not answer, ai is not asked again for AIAD_RETRY_SECONDS: the stored
# headlines are served at once, labelled STALE with the same reason. One retry per window finds ai back.
AIAD_RETRY_SECONDS = 60.0
# T-4217 (live 19 Nov 2026, 16:05-16:22: ai answered HTTP 429 to the broker's reads and News printed "No configured news
# sources responded"): a 429 is ai's budget per calling service, not a failure of its news; the page says so in these words
SLOW_DOWN = "the AI service asked us to slow down"
_DOWN: dict[str, Any] = {}          # {"until": monotonic deadline, "why": reason}
_SLOW_LONG: dict[str, Any] = {}     # T-4174: the same for a long-window read that timed out (it holds only long reads)
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aiad-news")


# T-3099: a longer window than the page's default is grouped on its first read (30 days: about 3 s), the owner picked it
# and waits for it, so it gets more time; the default window is ready after every news run.
LONG_WINDOW_TIMEOUT_SECONDS = 10.0


def _aiad_get(params: dict):
    limit = _timeout() if int(params.get("window_hours") or 72) <= 72 else max(_timeout(), LONG_WINDOW_TIMEOUT_SECONDS)
    future = _POOL.submit(ai_gateway.request, "GET", "/v1/news", params=params, timeout=limit)
    try:
        return future.result(timeout=limit + 0.5)
    except FutureTimeout as exc:
        raise TimeoutError("AI news read exceeded its deadline") from exc


def _from_aiad(params: dict) -> tuple[dict | None, str]:
    """ai's page in the legacy shape, or (None, why it could not be used)."""
    if not ai_gateway.configured():
        return None, "The AI service is not configured on this machine (no client token)"
    if _DOWN and time.monotonic() < _DOWN["until"]:
        return None, _DOWN["why"]
    long_read = int(params.get("window_hours") or DEFAULT_WINDOW_HOURS) > DEFAULT_WINDOW_HOURS
    if long_read and _SLOW_LONG and time.monotonic() < _SLOW_LONG["until"]:
        return None, _SLOW_LONG["why"]
    try:
        response = _aiad_get(params)
    except Exception as exc:  # noqa: BLE001 - ai off / unreachable / timed out: fall back, never fail the page
        why = ai_state.unreachable_reason(exc) if ai_state.is_off(exc) else f"AI service did not answer ({type(exc).__name__})"
        if long_read and isinstance(exc, TimeoutError) and not ai_state.is_off(exc):
            # T-4174: a 30-day window is grouped on its first read (about 3 s, up to LONG_WINDOW_TIMEOUT_SECONDS): its
            # timeout says that read is slow, not that ai is down, so only long reads wait out the hold
            _SLOW_LONG.update(until=time.monotonic() + AIAD_RETRY_SECONDS, why=why)
            return None, why
        _DOWN.update(until=time.monotonic() + AIAD_RETRY_SECONDS, why=why)
        return None, why
    _DOWN.clear()
    if response.status_code == 429:   # T-4217: ai's budget per calling service; ask again after its Retry-After, serve what we hold
        try:
            wait = min(60.0, max(1.0, float(getattr(response, "headers", {}).get("Retry-After") or AIAD_RETRY_SECONDS)))
        except (TypeError, ValueError, AttributeError):
            wait = AIAD_RETRY_SECONDS
        _DOWN.update(until=time.monotonic() + wait, why=SLOW_DOWN)
        return None, SLOW_DOWN
    if response.status_code != 200:
        return None, f"AI service refused the news read (HTTP {response.status_code})"
    try:
        body = response.json()
        if body.get("schema_version") != SCHEMA:
            return None, f"AI service answered an unknown news schema ({body.get('schema_version')!r})"
        if body.get("status") not in {"OK", "STALE"}:
            return None, str(body.get("reason") or "AI news is unavailable")
        return to_legacy_page(body), ""
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, f"AI service answered a malformed news page ({type(exc).__name__})"


class _NoPage(SafeReason):
    """ai gave no usable page; the reason is the message (never cached)."""

    safe_reason = "AI news page unavailable"


def _load_page(key: tuple) -> dict:
    page, why = _from_aiad(dict(key))
    if page is None:
        raise _NoPage(why)
    return page


# T-1689 (24 Oct: /news 0.13-0.55 s per read): every read asked ai for the same page again. A page is reused for
# PAGE_FRESH_SECONDS and, up to PAGE_STALE_SECONDS old, served at once while one background read replaces it. The page
# keeps ai's own ``freshness`` (status, asOf = when ai fetched the news), so a reused page is labelled as it was.
PAGE_FRESH_SECONDS = 30.0
# T-2388 / T-2299 (live 29-30 Oct: /news p95 0.8-0.9 s, web-server 0.9 s): the News page and the Desk open a page
# minutes apart, so most reads came after the 120 s window and waited for ai's answer. ai ingests news once per run
# (AIAD_NEWS_INTERVAL_SECONDS, default 900 s: ai/src/aiad/news/job.py), so a page up to one run old is served at once
# while one background read replaces it; it keeps ai's own freshness label (asOf = ai's fetch time).
PAGE_STALE_SECONDS = 900.0
# T-2598 (live 1 Nov, Sunday: broker /news p95 962 ms, p50 145 ms; timed live, the first read after a 17-minute quiet
# spell took 1075 ms, the next nine 8-12 ms): off-market a reader comes back after more than PAGE_STALE_SECONDS (the
# half-hourly perf probe, an owner's occasional News view), so nearly every read waited for ai's answer. The one
# time-aware rule (market_state_service.stale_limit, as /session/today, T-2298): inside the watched hours of a trading
# day PAGE_STALE_SECONDS still applies; outside them the last page is served at once, keeping ai's own freshness label
# (asOf = ai's fetch time), while one background read replaces it.
_PAGES = SWRCache("aiad-news", _load_page, fresh_seconds=PAGE_FRESH_SECONDS,
                  stale_seconds=market_state_service.stale_limit(PAGE_STALE_SECONDS))


# T-3210 / T-3292 (perf probe 7-11 Nov: the News page read 0.5-1.1 s in session, 21-70 ms off-market): inside the watched
# hours a page older than PAGE_STALE_SECONDS made its reader wait for ai, and the News page's first read is two ai
# pages one after the other (T-3268: limit 120 = 2 x MAX_PAGE). Readers come back after longer than that in session (the
# two-hourly probe, the owner's News view now and then), so nearly every such read waited. Now a keeper re-reads, inside
# the watched hours only, every page read in the last PAGE_KEEP_READ_WITHIN_SECONDS once it is PAGE_KEEP_SECONDS old,
# ahead of the reads: what ai's news run changed (a run every 900 s, ai/src/aiad/news/job.py) reaches the kept page
# within PAGE_KEEP_SECONDS and no reader waits for it. A long window (over DEFAULT_WINDOW_HOURS: a 30-day group costs ai
# about 3 s) is not kept warm. Each page keeps ai's own freshness label (asOf = ai's fetch time).
PAGE_KEEP_SECONDS = 300.0
PAGE_KEEP_READ_WITHIN_SECONDS = 14400.0   # four hours: covers the two-hourly probe and an owner's occasional News view
KEEPER_TICK_SECONDS = 60.0
DEFAULT_WINDOW_HOURS = 72
# the keeper (src.core.swr.Keeper, shared with the Session checks): inside the watched hours of a trading day
# (market_state_service.watched: the one schedule rule, as the stale window above); a long window is not kept warm
KEEPER = Keeper("news-pages", _PAGES, PAGE_KEEP_SECONDS, PAGE_KEEP_READ_WITHIN_SECONDS, KEEPER_TICK_SECONDS,
                active=lambda: market_state_service.watched(market_state_service.ist_now()),
                wanted=lambda key: int(dict(key).get("window_hours") or DEFAULT_WINDOW_HOURS) <= DEFAULT_WINDOW_HOURS)


def _page(params: dict) -> tuple[dict | None, str]:
    """ai's page for ``params`` (a copy the caller may extend), or (None, why it could not be used)."""
    key = tuple(sorted(params.items()))
    KEEPER.note(key)
    try:
        page = _PAGES.get(key).value
    except _NoPage as exc:
        held = _PAGES.peek(key) if str(exc) == SLOW_DOWN else None
        if held is not None:   # T-4217: the last page ai gave, labelled, beats the old store (empty since its writer went)
            at = held.measured_at.isoformat(timespec="seconds")
            return {**held.value, "items": list(held.value["items"]),
                    "freshness": {**held.value["freshness"], "status": "STALE",
                                  "reason": f"{SLOW_DOWN}: showing the last headlines it gave, read {at}"}}, ""
        return None, str(exc)
    return {**page, "items": list(page["items"])}, ""


LOCAL_COPY_NEWS = "Stored news, not refreshed on the local copy"


def _tags(item: dict) -> set[str]:
    """The stocks a stored story is tagged with (strings or {symbol | ticker}), upper case. T-3583: the one story-symbol
    rule (web lib/story-match.ts, aiad.news.collector): a stock is matched by its tags, never by a word of the headline,
    so the exchange in "Live NSE/BSE Updates" is not BSE Ltd."""
    return {str(t if isinstance(t, str) else (t or {}).get("symbol") or (t or {}).get("ticker") or "").strip().upper()
            for t in item.get("tickers") or []} - {""}


def _stored_page(region: str, linked_only: bool, about: str, offset: int, limit: int, **kw: Any) -> dict:
    """A page of the old store with T-3099's filters, which it does not know: filtered first, then cut, as ai does."""
    if not linked_only and not about and (region or "").upper() != "WORLD":
        return market_feed.list_news(region=region, offset=offset, limit=limit, **kw)
    region = (region or "").upper()
    payload = market_feed.list_news(region="ALL" if region == "WORLD" else region, offset=0, limit=100000, **kw)
    terms = [t.strip().upper() for t in about.split(",") if t.strip()]
    rows = [item for item in payload.get("items") or []
            if (region != "WORLD" or item.get("region") != "IN") and (not linked_only or item.get("tickers"))
            and (not terms or not set(terms).isdisjoint(_tags(item)))]
    more = offset + limit < len(rows)
    paged = rows[offset: offset + limit]
    return {**payload, "items": paged, "total": len(rows), "page": {
        "offset": offset, "limit": limit, "returned": len(paged), "hasMore": more, "nextOffset": offset + limit if more else None}}


def _stored(reason: str, **kw: Any) -> dict:
    """The last headlines in the server's own store, read-only, labelled STALE. T-1257: on the local copy (machine role
    dev, where no news writer runs) the label says so instead of the AI app's reason."""
    from shared.machine_role import machine_role
    payload = _stored_page(**kw)
    payload["ingestion"] = {**(payload.get("ingestion") or {}), "refreshing": False}
    local = machine_role()[0] == "dev"
    payload["freshness"] = {"status": "STALE", "source": "server-store",
                            "asOf": market_feed.stored_as_of(),
                            "reason": f"{LOCAL_COPY_NEWS} (read-only)" if local
                            else f"{reason}: showing stored headlines (read-only)" if reason == SLOW_DOWN
                            else f"{reason}; showing the last stored headlines (read-only)", "contract": None}
    return payload


FILTERS_NEED_AI = "the category, severity, official, source and sector filters need the AI news store"


def list_news(region: str, large_only: bool, include_us_macro: bool, min_sources: int, offset: int, limit: int,
              force: bool, window_hours: int = 72, linked_only: bool = False, about: str = "", category: str = "",
              severity: str = "", official_only: bool = False, source: str = "", sector: str = "",
              owner: bool = False) -> dict:
    """market_feed.list_news's signature and payload (the /news route and consolidation call it), plus T-3099's filters:
    region WORLD, linked_only (names a stock), about (comma-separated symbols or names); T-3611 step 8: category, severity,
    official_only, source, sector (ai's marks; a set one is sent, so the default page keeps its cache key).
    T-4067: ``owner`` (the web front door's owner mark, knowledge_controller) adds the owner-only sources' stories (BSE) to
    ai's page; it is sent only when true, so the public page keeps its cache key and never holds them."""
    kw = dict(region=region, large_only=large_only, include_us_macro=include_us_macro, min_sources=min_sources,
              offset=offset, limit=limit, force=False, window_hours=window_hours, linked_only=linked_only, about=about)
    marked = {k: v for k, v in (("category", category), ("severity", severity), ("source", source), ("sector", sector))
              if v} | ({"official_only": "true"} if official_only else {})
    query = {"region": region, "large_only": str(bool(large_only)).lower(),
             "include_us_macro": str(bool(include_us_macro)).lower(), "min_sources": min_sources,
             "window_hours": window_hours, "linked_only": str(bool(linked_only)).lower(), "about": about, **marked,
             **({"owner": "true"} if owner else {})}
    page, why = _page({**query, "offset": offset, "limit": min(limit, MAX_PAGE)})
    if page is None:
        stored = _stored(why, **kw)
        if marked:   # the old store has no marks: nothing is shown as matching a filter it cannot apply
            stored.update(items=[], total=0, page={"offset": offset, "limit": limit, "returned": 0, "hasMore": False,
                                                   "nextOffset": None})
            stored["freshness"] = {**stored["freshness"], "reason": f"{stored['freshness']['reason']}; {FILTERS_NEED_AI}"}
        return stored
    while len(page["items"]) < limit and page["page"].get("nextOffset") is not None:   # consolidation asks for 200
        more, _ = _page({**query, "offset": page["page"]["nextOffset"], "limit": min(limit - len(page["items"]), MAX_PAGE)})
        if more is None:
            break
        page["items"] += more["items"]
        page["page"] = {**more["page"], "offset": offset, "limit": limit, "returned": len(page["items"])}
    return page


def _relay(path: str, params: dict | None = None, timeout: float | None = None) -> tuple[int, dict]:
    """T-3611 step 8: one bounded read of ai's event / exposure views; (status, body). ai off is a labelled body."""
    if not ai_gateway.configured():
        return 200, {"store_status": "UNAVAILABLE", "reason": "The AI service is not configured on this machine (no client token)"}
    wait = timeout or _timeout()
    future = _POOL.submit(ai_gateway.request, "GET", path, params=params or {}, timeout=wait)
    try:
        response = future.result(timeout=wait + 0.5)
    except Exception as exc:  # noqa: BLE001 - ai off / unreachable / timed out: said, never an error page
        why = ai_state.unreachable_reason(exc) if ai_state.is_off(exc) else f"AI service did not answer ({type(exc).__name__})"
        return 200, {"store_status": "UNAVAILABLE", "reason": why}
    if response.status_code in (404, 422):
        return response.status_code, {}
    if response.status_code != 200:
        return 200, {"store_status": "UNAVAILABLE", "reason": f"AI service refused the read (HTTP {response.status_code})"}
    try:
        return 200, response.json()
    except ValueError:
        return 200, {"store_status": "UNAVAILABLE", "reason": "AI service answered a malformed body"}


def get_event(event_id: str, owner: bool = False) -> tuple[int, dict]:
    """One news event with its articles (corrections apart), published vs first-seen, what it reaches.
    T-4234: ``owner`` lets ai list an owner-only source's articles (BSE); without it ai leaves them out."""
    return _relay(f"/v1/news/events/{event_id}", {"owner": "true"} if owner else None)


def get_exposure(symbol: str) -> tuple[int, dict]:
    """One instrument's modelled exposure links (DIRECT drivers, its sector's drivers INDIRECT), UNCALIBRATED."""
    return _relay("/v1/news/exposure", {"symbol": symbol})


# T-4119: the Drishti view reads the traded universe's recorded day closes from market-data on its first open (a few
# hundred disk reads there, cached in ai for 10 minutes), so it gets a longer wait than a page read.
DRISHTI_VIEW_TIMEOUT = 20.0


def get_drishti_intelligence(days: int) -> tuple[int, dict]:
    """T-4119: ai's Drishti view (label shares, abnormal returns, placebo, regression, per company, newest items)."""
    return _relay("/v1/news/drishti/intelligence", {"days": days}, timeout=DRISHTI_VIEW_TIMEOUT)


def get_event_classes(days: int, symbol: str = "") -> tuple[int, dict]:
    """T-3749: ai's measured past effect of each kind of official filing (or, with ``symbol``, that name's filings of the
    last 24 hours with their kind's effect). Stored filings and recorded closes: 0 credits, no Kite call."""
    return _relay("/v1/news/event_classes", {"days": days, **({"symbol": symbol} if symbol else {})},
                  timeout=DRISHTI_VIEW_TIMEOUT)


def get_news_item(item_id: str, force: bool, owner: bool = False) -> dict | None:
    """One story's detail: ai's story by dedup key, else the stored legacy item (old ids are kept as evidence).
    T-4067: ``owner`` lets ai serve an owner-only source's story (BSE); without it ai answers 404 for one."""
    if ai_gateway.configured() and len(item_id) == 32:
        try:
            response = ai_gateway.request("GET", f"/v1/news/items/{item_id}", params={"owner": "true"} if owner else None,
                                          timeout=_timeout())
            if response.status_code == 200:
                item = to_legacy_item(response.json())
                return {**item, "aiAnalysis": {
                    "model": item["aiPreview"]["model"], "runId": "", "thesis": _WHY,
                    "confidenceRationale": "Source coverage is not a calibrated confidence or trading probability.",
                    "keyTakeaways": item["aiPreview"]["keyTakeaways"],
                    "riskFlags": ["Market conditions can change quickly. Re-check before taking action."],
                    "explain": {"inSimpleWords": _WHY, "whyThisSuggestion": _WHY}},
                    "fullSpec": {"objective": "AI news ingestion (aiad.news.v1): fetch, dedupe, attribute, serve.",
                                 "pipeline": ["fetch-rss", "normalize", "dedupe", "source-attribution", "store", "serve"],
                                 "localModel": "NOT_RUN", "sourceConsensus": item["verification"]},
                    "recommendation": {"priority": "INFORMATION", "reason": "News does not generate trade recommendations.",
                                       "confidence": 0, "risk": "Effects require confirmation", "financial_impact": "Not quantified",
                                       "suggested_action": "Read original sources and verify market context",
                                       "deadline": "Not applicable"}}
        except Exception:  # noqa: BLE001 - ai off: fall through to the stored item
            pass
    return market_feed.get_news_item(item_id=item_id, force=False)

