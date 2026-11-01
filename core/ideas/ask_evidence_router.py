"""Ask MarketMind (T-2450, owner decisions 30 Oct D1-D5; design docs/reviews/2026-10-30-app-and-ai-review.md section 3).

GET  /api/ideas/ask/evidence?symbol=  the facts card: computed here with NO AI, read-only, every part read in
     parallel with its own short deadline (ASK_PART_TIMEOUT_S) and served as soon as all parts answered or timed out:
     price + change with its time and source, the MarketMind levels (option walls, max pain, PCR) and the market trend
     (Insight confluence) from the ONE MarketContext (``get(wait=False)``: never waits on market-data and makes no new
     Kite call; the newest answer this process has, labelled), the newest live idea of that share with its checks, its
     family's backtest line (family_evidence), the F&O ban list and the newest library stories (AIAD knowledge search).
     A missing part says ``available: false`` with the reason; nothing is invented.
POST /api/ideas/ask  {question, symbol?, conversation_id?}: the same facts, then AIAD ``POST /v1/ask`` writes the
     answer; AIAD returns only sentences that passed its wording guard and figure check, with the provider label. The
     owner's positions are not part of these facts (owner-only data stays out of this first version).
POST /api/ideas/ask/stream  the same turn as server-sent events (T-2458): ``facts`` (the card, at once), then AIAD
     ``POST /v1/ask/stream`` relayed event by event (start, each checked sentence with its citation, done with the
     provider label). When AIAD cannot stream (not set up, unreachable, busy with another answer, an older AIAD) the
     JSON route answers and is sent as one ``answer`` event; a stream cut after it started ends with an ``error`` event.
MarketMind never places, modifies or cancels an order; the AI never approves, sizes or executes a trade.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

ASK_PART_TIMEOUT_S = 1.5      # each facts part: the card is served in under a second or two even when a source hangs
ASK_AI_WAIT_S = 115.0         # AIAD answers within 110 s (its own cap); under the web write proxy's 120 s
FAMILY_KEEP_S = 300.0         # the family backtest table changes only with a deploy or a research run
NEWS_LIMIT = 5
IDEAS_MAX = 300
SYMBOL_RE = r"^[A-Za-z0-9&_.-]{1,30}$"
MARKET_SYMBOL = "NIFTY"       # a question about "the market" reads the NIFTY context
NOT_AVAILABLE = "not available"
NEWS_BUILD_S = 8.0            # the library read itself may take longer than the card's deadline: it finishes behind it
NEWS_KEEP_S = 120.0           # a kept story list is the answer for this long; it is served at once while older
# T-1651: no-transform, or the web app's Next proxy (compress on) gzips the stream and holds every event until it ends
SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
ASK_STREAM_CUT = "the AI stopped answering part way; the sentences above passed their checks"
NEWS_STALE_S = 6 * 3600.0     # ... and a cold or slow library never blanks the card while any earlier list exists


def missing(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": f"{NOT_AVAILABLE}: {reason}"}


def price_part(ctx: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(ctx, dict) or not ctx.get("available"):
        why = (ctx or {}).get("detail") or (ctx or {}).get("reason") or "no market read for this symbol yet"
        return missing(str(why).replace("_", " ").lower())
    return {"available": True, "last": ctx.get("spot"), "previous_close": ctx.get("previous_close"),
            "change": ctx.get("spot_change"), "change_pct": ctx.get("spot_change_pct"),
            "source": ctx.get("source"), "as_of": ctx.get("as_of"), "live": bool(ctx.get("live")),
            "stale": bool(ctx.get("stale")), "refreshing": bool(ctx.get("refreshing"))}


def levels_part(ctx: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(ctx, dict) or not ctx.get("available"):
        return missing("no option levels for this symbol")
    walls = ctx.get("walls") or {}
    support, resistance = walls.get("support") or {}, walls.get("resistance") or {}
    pcr = ctx.get("pcr") or {}
    return {"available": True, "support": support.get("strike"), "resistance": resistance.get("strike"),
            "max_pain": (ctx.get("max_pain") or {}).get("strike"),
            "pcr": pcr.get("value") if isinstance(pcr, dict) else pcr,
            "pcr_reading": pcr.get("band") if isinstance(pcr, dict) else None,
            "expiry": ctx.get("expiry"), "source": "MarketMind levels from the option chain", "as_of": ctx.get("as_of")}


def trend_part(ctx: dict[str, Any] | None, nifty: dict[str, Any] | None = None) -> dict[str, Any]:
    """The Insight confluence when the market read has it; for NIFTY (and "the market") else the NIFTY context's own
    trend (the regime the ideas use), labelled with its time. Otherwise 'not available' with the reason."""
    conf = (ctx or {}).get("confluence") if isinstance(ctx, dict) else None
    if not isinstance(conf, dict) or not conf.get("bias"):
        summary = nifty.get("summary") if isinstance(nifty, dict) else None
        if isinstance(summary, dict) and summary.get("bias"):
            return {"available": True, "bias": summary.get("bias"), "reading": summary.get("text"),
                    "regime": summary.get("regime"), "source": "MarketMind NIFTY context (live regime of 5-minute bars)",
                    "as_of": nifty.get("as_of")}
        return missing("no market trend read for this symbol")
    return {"available": True, "bias": conf.get("bias"), "score": conf.get("score"),
            "source": "MarketMind confluence", "as_of": (ctx or {}).get("as_of")}


def idea_part(ideas: list[dict[str, Any]] | None, symbol: str | None) -> dict[str, Any]:
    from ideas.explain import idea_direction, idea_entered
    if not symbol:
        return missing("no share or index named")
    if ideas is None:
        return missing("the idea store was not read")
    mine = [i for i in ideas if str(i.get("symbol") or "").upper() == symbol]
    if not mine:
        return {"available": False, "reason": f"no MarketMind idea for {symbol} in the latest session"}
    i = mine[0]   # newest first
    gate = i.get("gate") if isinstance(i.get("gate"), dict) else {}
    checks = [{"name": c.get("label") or c.get("name"), "passed": c.get("passed", c.get("ok"))}
              for c in (gate.get("checks") or i.get("checks") or []) if isinstance(c, dict)][:8]
    return {"available": True, "idea_id": i.get("idea_id"), "family": i.get("family"), "status": i.get("status"),
            "view": idea_direction(i), "entered": idea_entered(i), "entry": i.get("entry"), "stop": i.get("stop"),
            "targets": (i.get("targets") or [])[:3], "session": i.get("opened_session"),
            "reasons": [str(r)[:160] for r in (i.get("reasons") or [])[:4]], "rule_checks": checks,
            "rule_checks_note": "MarketMind's own rule checks for this idea (rule results, not advice)",
            "other_ideas_today": len(mine) - 1}


def backtest_part(table: dict[str, Any] | None, family: str | None) -> dict[str, Any]:
    if not family:
        return missing("no live idea, so no idea family to show a backtest for")
    fam = ((table or {}).get("families") or {}).get(family)
    if not isinstance(fam, dict):
        return missing(f"no backtest record for the {family} family")
    edge = fam.get("edge") or {}
    return {"available": True, "family": fam.get("label") or family, "verdict": edge.get("verdict"),
            "verdict_reason": edge.get("verdict_reason"), "measure": edge.get("measure"), "n": edge.get("n"),
            "sessions": edge.get("sessions"), "as_of": edge.get("as_of"), "source": "MarketMind backtest studies",
            "note": "information only, never a gate"}


def ban_part(load: dict[str, Any] | None, symbol: str | None, day: str) -> dict[str, Any]:
    if load is None:
        return missing(f"no F&O ban list stored for {day}")
    names = [str(n).upper() for n in load.get("names") or []]
    out = {"available": True, "date": load.get("as_of_date") or day, "count": len(names), "source": "NSE F&O ban list"}
    if symbol:
        out["in_ban"] = symbol in names
    else:
        out["names"] = names[:20]
    return out


def news_part(found: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(found, dict):
        return missing("the news library did not answer")
    stories = [{"title": str(r.get("title") or "")[:200], "published_at": r.get("publishedAt"),
                "source": r.get("sourceName") or r.get("sourceType")}   # no URL: the AI's context check refuses opaque strings
               for r in found.get("results") or [] if isinstance(r, dict) and r.get("title")]
    stories.sort(key=lambda s: s.get("published_at") or "", reverse=True)
    if not stories:
        return {"available": False, "reason": "no stored story about this yet", "stories": []}
    return {"available": True, "stories": stories[:NEWS_LIMIT], "source": "MarketMind news library"}


async def _part(make: Callable[[], Awaitable[Any]], timeout: float, label: str) -> tuple[Any, str | None]:
    try:
        return await asyncio.wait_for(make(), timeout), None
    except asyncio.TimeoutError:
        return None, f"{label} did not answer within {timeout:g} s"
    except Exception as exc:   # noqa: BLE001 - a failed part is a stated gap on the card, never an error page
        log.warning("ask_evidence_part_failed part=%s error=%s", label, type(exc).__name__)
        return None, f"{label} failed ({type(exc).__name__})"


def _aiad() -> tuple[str, str]:
    from shared.contracts.aiad_client import client_token
    return os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), client_token()


async def aiad_news(symbol: str | None, timeout: float) -> dict[str, Any] | None:
    base, token = _aiad()
    if not token:
        raise RuntimeError("AI service not configured")
    from ideas.loopback_url import service_client
    params = {"q": symbol or "market", "limit": NEWS_LIMIT, "news_only": "true", **({"symbol": symbol} if symbol else {})}
    async with service_client(timeout) as client:
        r = await client.get(f"{base}/v1/knowledge/search", params=params, headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


async def aiad_ask(body: dict[str, Any]) -> dict[str, Any]:
    base, token = _aiad()
    if not token:
        return {"available": False, "reason": "the AI is not set up on this machine (no AI client token)"}
    from ideas.loopback_url import service_client, within
    try:
        async with service_client(ASK_AI_WAIT_S) as client:
            r = await within(client.post(f"{base}/v1/ask", json=body, headers={"Authorization": f"Bearer {token}"}),
                             ASK_AI_WAIT_S)
    except Exception as exc:   # noqa: BLE001 - AI off is a normal state: the facts stay on screen
        import ai_state
        return {"available": False, "reason": ai_state.unreachable_reason(exc)}
    if r.status_code != 200:
        return {"available": False, "reason": f"the AI could not answer (HTTP {r.status_code})"}
    return r.json()


class NoStream(Exception):
    """AIAD sent nothing to relay (not set up, unreachable, an HTTP error, busy): the JSON route answers instead."""


async def aiad_ask_stream(body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """AIAD ``POST /v1/ask/stream`` events in order. Raises NoStream before the first event when there is nothing to
    relay; AIAD's BUSY event (another answer holds the local model) counts as nothing."""
    base, token = _aiad()
    if not token:
        raise NoStream("the AI is not set up on this machine (no AI client token)")
    from ideas.loopback_url import service_client
    try:
        async with service_client(ASK_AI_WAIT_S) as client:
            async with client.stream("POST", f"{base}/v1/ask/stream", json=body,
                                     headers={"Authorization": f"Bearer {token}"}) as r:
                if r.status_code != 200:
                    raise NoStream(f"HTTP {r.status_code}")
                first = True
                async for line in r.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = json.loads(line[6:])
                    if first and event.get("type") == "error":
                        raise NoStream(str(event.get("code") or "error"))
                    first = False
                    yield event
    except httpx.ConnectError as exc:
        raise NoStream(type(exc).__name__) from exc


def sse(event: dict[str, Any]) -> str:
    return "data: " + json.dumps(event, separators=(",", ":"), default=str) + "\n\n"


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    symbol: str | None = Field(default=None, pattern=SYMBOL_RE)
    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


def build_router(idea_store, ban_list_store, *, repo=None, nifty_fn=None, context_fn=None, family_fn=None,
                 news_fn=None, ask_fn=None, ask_stream_fn=None, today_fn=None, clock: Callable[[], float] = time.monotonic,
                 part_timeout: float = ASK_PART_TIMEOUT_S) -> APIRouter:
    router = APIRouter()
    family_cache: dict[str, Any] = {}
    from ideas.read_flights import KeptAnswers
    news_kept = KeptAnswers(clock, NEWS_KEEP_S, NEWS_STALE_S, 32)   # kept story lists per symbol (T-2475)

    def today() -> str:
        if today_fn is not None:
            return today_fn()
        from ideas.clock import IST
        return datetime.now(IST).date().isoformat()

    async def context(symbol: str) -> dict:
        if context_fn is not None:
            return await context_fn(symbol)
        from ideas.market_context import shared_context
        return await shared_context().get(symbol, wait=False)   # never waits on market-data; no new Kite call

    async def ideas() -> list[dict]:
        from ideas.ideas.store import LATEST_SESSION
        return await asyncio.to_thread(idea_store.ideas, None, IDEAS_MAX, LATEST_SESSION, events="compact")

    async def family_table() -> dict:
        if family_fn is not None:
            return await family_fn()
        hit = family_cache.get("table")
        if hit and clock() - hit[0] < FAMILY_KEEP_S:
            return hit[1]
        from ideas.family_evidence import build
        table = await asyncio.to_thread(build)
        family_cache["table"] = (clock(), table)
        return table

    async def ban_load(day: str) -> dict | None:
        from datetime import date
        return await asyncio.to_thread(ban_list_store.load_for, date.fromisoformat(day))

    async def nifty_context() -> dict | None:
        if nifty_fn is not None:
            return await nifty_fn()
        return await asyncio.to_thread(repo.latest_nifty_context) if repo is not None else None

    async def news(symbol: str | None) -> dict | None:
        """The newest stories from a kept answer (T-2475). Cause of the blank card: the library read was cut at the
        card's deadline and thrown away, so a cold library never got to answer. The read now runs to its own longer
        deadline behind the card's (shielded) and is kept; an earlier kept list is served at once."""
        async def build():
            if news_fn is not None:
                return await news_fn(symbol)
            return await aiad_news(symbol, NEWS_BUILD_S)
        key = symbol or "market"
        hit = news_kept.peek(key, None, None)
        if hit is not None:
            how, answer = hit
            if how == "stale":
                news_kept.rebuild_behind(key, None, None, build)
            return answer
        task = asyncio.ensure_future(news_kept.build(key, None, None, build))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # a late failure is not an unhandled error
        return await asyncio.shield(task)

    async def facts(symbol: str | None) -> dict[str, Any]:
        started = clock()
        day = today()
        ctx_symbol = symbol or MARKET_SYMBOL
        (ctx, ctx_err), (rows, ideas_err), (table, fam_err), (ban, ban_err), (found, news_err), (nifty, _) = await asyncio.gather(
            _part(lambda: context(ctx_symbol), part_timeout, "the market read"),
            _part(ideas, part_timeout, "the idea store"),
            _part(family_table, part_timeout, "the backtest table"),
            _part(lambda: ban_load(day), part_timeout, "the ban list"),
            _part(lambda: news(symbol), part_timeout, "the news library"),
            _part(nifty_context, part_timeout, "the NIFTY context") if ctx_symbol == MARKET_SYMBOL
            else _part(lambda: asyncio.sleep(0), part_timeout, "no NIFTY read needed"))
        idea = idea_part(rows, symbol) if not ideas_err else missing(ideas_err)
        items = {
            "price": price_part(ctx) if not ctx_err else missing(ctx_err),
            "levels": levels_part(ctx) if not ctx_err else missing(ctx_err),
            "trend": trend_part(None if ctx_err else ctx, nifty),
            "idea": idea,
            "backtest": backtest_part(table, idea.get("family")) if not fam_err else missing(fam_err),
            "ban_list": ban_part(ban, symbol, day) if not ban_err else missing(ban_err),
            "news": news_part(found) if not news_err else missing(news_err),
        }
        return {"symbol": symbol, "market_symbol": None if symbol else ctx_symbol, "session": day,
                "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "data_mode": "LIVE session (decision support only: MarketMind never places orders)",
                "ai": False, "took_ms": round((clock() - started) * 1000), "items": items}

    def symbol_of(raw: str | None) -> str | None:
        value = (raw or "").strip().upper()
        if value and not re.match(SYMBOL_RE, value):
            raise HTTPException(422, "symbol must be a share or index name")
        return value or None

    @router.get("/api/ideas/ask/evidence")
    async def ask_evidence(symbol: str | None = Query(default=None, max_length=30)):
        return await facts(symbol_of(symbol))

    @router.post("/api/ideas/ask")
    async def ask(body: AskBody):
        symbol = symbol_of(body.symbol)
        card = await facts(symbol)
        request = {"question": body.question, "facts": card, "symbol": symbol,
                   "conversation_id": body.conversation_id}
        answer = await (ask_fn(request) if ask_fn is not None else aiad_ask(request))
        return {"facts": card, "answer": answer}

    @router.post("/api/ideas/ask/stream")
    async def ask_stream(body: AskBody):
        """T-2458: the facts card at once, then the answer sentence by sentence as AIAD checks it (module doc)."""
        symbol = symbol_of(body.symbol)
        card = await facts(symbol)
        request = {"question": body.question, "facts": card, "symbol": symbol,
                   "conversation_id": body.conversation_id}

        async def events():
            yield sse({"type": "facts", "facts": card})
            relayed = False
            try:
                async for event in (ask_stream_fn or aiad_ask_stream)(request):
                    relayed = True
                    yield sse(event)
                return
            except NoStream as exc:
                log.info("ask stream not available, answering in one piece: %s", exc)
            except Exception as exc:   # noqa: BLE001 - a cut stream keeps what was sent and says so
                if relayed:
                    log.warning("ask stream cut: %s", type(exc).__name__)
                    yield sse({"type": "error", "code": "CUT", "message": ASK_STREAM_CUT})
                    return
                log.info("ask stream failed before it started (%s): answering in one piece", type(exc).__name__)
            answer = await (ask_fn(request) if ask_fn is not None else aiad_ask(request))
            yield sse({"type": "answer", "answer": answer})

        return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)

    return router
