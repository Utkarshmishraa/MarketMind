"""The server's news READ adapter (T-1159): AIAD owns news; /news keeps its shape and reads AIAD's store.

    writer = server (MARKETMIND_NEWS_WRITER=server, the rollback)  -> the old in-process feed (market_feed.list_news)
    writer = aiad, AIAD answers OK / STALE                          -> AIAD's page (contract aiad.news.v1) mapped to the
                                                                       legacy /news item shape the web already reads
    writer = aiad, AIAD off / refused / UNAVAILABLE / malformed     -> the last headlines in this server's own store,
                                                                       read-only, labelled STALE (never an error page)

Every answer carries `freshness` {status, source, reason, asOf, contract}. The call to AIAD is bounded
(NEWS_AIAD_TIMEOUT_SECONDS, default 2.5 s), so no MIA screen or decision ever waits on AIAD. The old store (news.db)
is kept unchanged as evidence until the owner verifies the move; nothing here writes to it.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

import ai_state   # T-1812: the one 'AI is off' answer (core/ai_state.py)
from src.core.swr import SWRCache, SafeReason
from src.services import ai_gateway, market_feed, market_state_service
from src.services.news_writer import server_writes

SCHEMA = "aiad.news.v1"
MAX_PAGE = 60   # AIAD's largest page (aiad.news.contracts.MAX_PAGE)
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
        "description": story.get("summary") or "No summary provided by source.",
        "source": " | ".join(s for s in shown if s),
        "url": story.get("url"),
        "publishedAt": story.get("published_at") or "",
        "signal": "INFORMATION",
        "confidence": None,
        "indiaImpact": [dict(c) for c in story.get("india_impact") or []],
        "tickers": list(story.get("symbols") or []),
        "region": story.get("region") or "GLOBAL",
        "marketCapBucket": story.get("market_cap_bucket") or "LARGE",
        "sectors": ["Macro"],
        "macroFactors": list(story.get("macro_factors") or []),
        "verification": {"verified": False, "sources": counted, "sourceCount": int(prov.get("source_count") or 0),
                         "clusterSize": int(prov.get("cluster_size") or 1)},
        "rankScore": float(story.get("rank_score") or 0.0),
        "whyThisCall": _WHY,
        "aiPreview": ai_preview(story.get("ai_summary"), counted),
    }


def ai_preview(summary: dict | None, counted: list[str]) -> dict:
    """T-2151: the story's AI summary from AIAD (aiad.news.v1 `ai_summary`) with its provider and model, or an honest
    'not summarised yet' (model NOT_RUN, no summary text) when AIAD has none. Never a made-up summary."""
    takeaways = [f"We checked {len(counted)} sources for this story: {', '.join(counted)}.",
                 "Informational coverage; possible India effects require confirmation from market data."]
    text = str((summary or {}).get("text") or "").strip()
    # T-2227: a summary is shown only when AIAD's one trade-words guard has checked it (``withheld`` False); a withheld one
    # says so, and one from an AIAD without the guard (no ``withheld`` field) is not shown at all (AI never suggests trades)
    if text and (summary or {}).get("withheld") is True:
        return {"model": str(summary.get("model") or "unknown"), "runId": "", "keyTakeaways": takeaways,
                "status": "WITHHELD", "provider": str(summary.get("provider") or "unknown"),
                "summary": "Summary withheld: it used trade words.", "summarisedAt": summary.get("created_at")}
    if text and (summary or {}).get("withheld") is not False:
        text = ""
    if not text:
        return {"model": "NOT_RUN", "runId": "", "keyTakeaways": takeaways, "status": "NOT_SUMMARISED_YET",
                "provider": None, "summary": None, "summarisedAt": None}
    return {"model": str(summary.get("model") or "unknown"), "runId": "", "keyTakeaways": [text, *takeaways],
            "status": "SUMMARISED", "provider": str(summary.get("provider") or "unknown"), "summary": text,
            "summarisedAt": summary.get("created_at")}


def to_legacy_page(body: dict) -> dict:
    """An AIAD page as the legacy /news payload (NewsListResponse) plus `freshness`."""
    ingestion = body.get("ingestion") or {}
    mood = body.get("market_mood") or {}
    return {
        "items": [to_legacy_item(s) for s in body.get("items") or []],
        "total": int(body.get("total") or 0),
        "page": dict(body["page"]),
        "marketMood": {"bias": mood.get("bias") or "balanced", "topFactors": list(mood.get("top_factors") or [])},
        "ingestion": {"sourceCount": int(ingestion.get("source_ok_count") or 0),
                      "activeSources": int(ingestion.get("source_total_count") or 0),
                      "sourcesCompleted": int(ingestion.get("source_total_count") or 0),
                      "totalRawFetched": int(ingestion.get("total_raw_fetched") or 0),
                      "dedupeMode": ingestion.get("dedupe_mode") or "aiad-cluster+alias",
                      "errors": list(ingestion.get("errors") or []), "refreshing": False},
        "fetchedAt": body.get("fetched_at"),
        "freshness": {"status": body.get("status"), "source": "aiad", "reason": body.get("reason"),
                      "asOf": body.get("fetched_at"), "contract": body.get("schema_version")},
    }


# T-1515 (owner 23 Oct 2026: every page too slow; /news took 3.9-4.0 s on every read): with the AIAD container
# stopped, its compose name ("ai") no longer resolves, and that DNS lookup takes ~4 s inside the server container on
# every call. httpx's timeout does not bound name resolution, so (1) the call runs in a worker and the caller waits at
# most _timeout(); (2) after a call that did not answer, AIAD is not asked again for AIAD_RETRY_SECONDS: the stored
# headlines are served at once, labelled STALE with the same reason. One retry per window finds AIAD back.
AIAD_RETRY_SECONDS = 60.0
_DOWN: dict[str, Any] = {}          # {"until": monotonic deadline, "why": reason}
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aiad-news")


def _aiad_get(params: dict):
    future = _POOL.submit(ai_gateway.request, "GET", "/v1/news", params=params, timeout=_timeout())
    try:
        return future.result(timeout=_timeout() + 0.5)
    except FutureTimeout as exc:
        raise TimeoutError("AI news read exceeded its deadline") from exc


def _from_aiad(params: dict) -> tuple[dict | None, str]:
    """AIAD's page in the legacy shape, or (None, why it could not be used)."""
    if not ai_gateway.configured():
        return None, "The AI service is not configured on this machine (no client token)"
    if _DOWN and time.monotonic() < _DOWN["until"]:
        return None, _DOWN["why"]
    try:
        response = _aiad_get(params)
    except Exception as exc:  # noqa: BLE001 - AIAD off / unreachable / timed out: fall back, never fail the page
        why = ai_state.unreachable_reason(exc) if ai_state.is_off(exc) else f"AI service did not answer ({type(exc).__name__})"
        _DOWN.update(until=time.monotonic() + AIAD_RETRY_SECONDS, why=why)
        return None, why
    _DOWN.clear()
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
    """AIAD gave no usable page; the reason is the message (never cached)."""

    safe_reason = "AI news page unavailable"


def _load_page(key: tuple) -> dict:
    page, why = _from_aiad(dict(key))
    if page is None:
        raise _NoPage(why)
    return page


# T-1689 (24 Oct: /news 0.13-0.55 s per read): every read asked AIAD for the same page again. A page is reused for
# PAGE_FRESH_SECONDS and, up to PAGE_STALE_SECONDS old, served at once while one background read replaces it. The page
# keeps AIAD's own ``freshness`` (status, asOf = when AIAD fetched the news), so a reused page is labelled as it was.
PAGE_FRESH_SECONDS = 30.0
# T-2388 / T-2299 (live 29-30 Oct: /news p95 0.8-0.9 s, web-server 0.9 s): the News page and the Desk open a page
# minutes apart, so most reads came after the 120 s window and waited for AIAD's answer. AIAD ingests news once per run
# (AIAD_NEWS_INTERVAL_SECONDS, default 900 s: ai/src/aiad/news/job.py), so a page up to one run old is served at once
# while one background read replaces it; it keeps AIAD's own freshness label (asOf = AIAD's fetch time).
PAGE_STALE_SECONDS = 900.0
# T-2598 (live 1 Nov, Sunday: broker /news p95 962 ms, p50 145 ms; timed live, the first read after a 17-minute quiet
# spell took 1075 ms, the next nine 8-12 ms): off-market a reader comes back after more than PAGE_STALE_SECONDS (the
# half-hourly perf probe, an owner's occasional News view), so nearly every read waited for AIAD's answer. The one
# time-aware rule (market_state_service.stale_limit, as /session/today, T-2298): inside the watched hours of a trading
# day PAGE_STALE_SECONDS still applies; outside them the last page is served at once, keeping AIAD's own freshness label
# (asOf = AIAD's fetch time), while one background read replaces it.
_PAGES = SWRCache("aiad-news", _load_page, fresh_seconds=PAGE_FRESH_SECONDS,
                  stale_seconds=market_state_service.stale_limit(PAGE_STALE_SECONDS))


def _page(params: dict) -> tuple[dict | None, str]:
    """AIAD's page for ``params`` (a copy the caller may extend), or (None, why it could not be used)."""
    try:
        page = _PAGES.get(tuple(sorted(params.items()))).value
    except _NoPage as exc:
        return None, str(exc)
    return {**page, "items": list(page["items"])}, ""


def _stored(reason: str, **kw: Any) -> dict:
    """The last headlines in the server's own store, read-only, labelled STALE."""
    payload = market_feed.list_news(**kw)
    payload["ingestion"] = {**(payload.get("ingestion") or {}), "refreshing": False}
    payload["freshness"] = {"status": "STALE", "source": "server-store", "asOf": market_feed.stored_as_of(),
                            "reason": f"{reason}; showing the last stored headlines (read-only)", "contract": None}
    return payload


def list_news(region: str, large_only: bool, include_us_macro: bool, min_sources: int, offset: int, limit: int,
              force: bool, window_hours: int = 72) -> dict:
    """Same signature and payload as market_feed.list_news (the /news route and consolidation call it)."""
    kw = dict(region=region, large_only=large_only, include_us_macro=include_us_macro, min_sources=min_sources,
              offset=offset, limit=limit, force=False, window_hours=window_hours)
    if server_writes():   # rollback: the server is the writer again, everything as before T-1159
        payload = market_feed.list_news(**{**kw, "force": force})
        payload["freshness"] = {"status": "OK", "source": "server", "asOf": payload.get("fetchedAt"), "reason": None, "contract": None}
        return payload
    query = {"region": region, "large_only": str(bool(large_only)).lower(),
             "include_us_macro": str(bool(include_us_macro)).lower(), "min_sources": min_sources,
             "window_hours": window_hours}
    page, why = _page({**query, "offset": offset, "limit": min(limit, MAX_PAGE)})
    if page is None:
        return _stored(why, **kw)
    while len(page["items"]) < limit and page["page"].get("nextOffset") is not None:   # consolidation asks for 200
        more, _ = _page({**query, "offset": page["page"]["nextOffset"], "limit": min(limit - len(page["items"]), MAX_PAGE)})
        if more is None:
            break
        page["items"] += more["items"]
        page["page"] = {**more["page"], "offset": offset, "limit": limit, "returned": len(page["items"])}
    return page


def get_news_item(item_id: str, force: bool) -> dict | None:
    """One story's detail: AIAD's story by dedup key, else the stored legacy item (old ids are kept as evidence)."""
    if server_writes():
        return market_feed.get_news_item(item_id=item_id, force=force)
    if ai_gateway.configured() and len(item_id) == 32:
        try:
            response = ai_gateway.request("GET", f"/v1/news/items/{item_id}", timeout=_timeout())
            if response.status_code == 200:
                item = to_legacy_item(response.json())
                return {**item, "aiAnalysis": {
                    "model": item["aiPreview"]["model"], "provider": item["aiPreview"]["provider"],
                    "summary": item["aiPreview"]["summary"], "runId": "", "thesis": _WHY,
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
        except Exception:  # noqa: BLE001 - AIAD off: fall through to the stored item
            pass
    return market_feed.get_news_item(item_id=item_id, force=False)


def recent_items(limit: int = 200) -> list[dict]:
    """The current stories (legacy shape) for consolidation and deep dives: AIAD's, else the stored ones."""
    return list_news(region="ALL", large_only=False, include_us_macro=True, min_sources=1, offset=0,
                     limit=limit, force=False).get("items", [])
