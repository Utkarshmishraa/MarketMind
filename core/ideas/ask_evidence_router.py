"""Ask MarketMind (T-2450, owner decisions 30 Oct D1-D5; design docs/reviews/2026-10-30-app-and-ai-review.md section 3).

GET  /api/ideas/ask/evidence?symbol=  the facts card: computed here with NO AI, read-only, every part read in
     parallel with its own short deadline (ASK_PART_TIMEOUT_S) and served as soon as all parts answered or timed out:
     price + change with its time and source, the MarketMind levels (option walls, max pain, PCR) and the market trend
     (Insight confluence) from the ONE MarketContext (``get(wait=False)``: never waits on market-data and makes no new
     Kite call; the newest answer this process has, labelled), the newest live idea of that share with its checks, its
     family's backtest line (family_evidence), the F&O ban list and the newest library stories (ai knowledge search).
     A missing part says ``available: false`` with the reason; nothing is invented.
POST /api/ideas/ask  {question, symbol?, conversation_id?}: the same facts, then ai ``POST /v1/ask`` writes the
     answer; ai returns only sentences that passed its wording guard and figure check, with the provider label.
T-3045 a question naming a contract (ask_contract.find_contract: tradingsymbol or plain form) reads the facts of its
     underlying plus the contract's own: quote and modelled figures, events up to expiry, the arithmetic of what must
     happen, the known cost of each path, and the owner's own position. The position is owner-only: only the web server
     marks an owner's request (ask_contract.OWNER_READ_HEADER, lib/owner-private.mjs); without the mark it is not read.
POST /api/ideas/ask/stream  the same turn as server-sent events (T-2458): ``facts`` (the card, at once), then ai
     ``POST /v1/ask/stream`` relayed event by event (start, each checked sentence with its citation, done with the
     provider label). When ai cannot stream (not set up, unreachable, busy with another answer, an older ai) the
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
from datetime import date, datetime, timezone
from typing import Any, AsyncIterator, Awaitable, Callable

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ideas import ask_contract, ask_subject

log = logging.getLogger(__name__)

ASK_PART_TIMEOUT_S = 1.5      # each facts part: the card is served in under a second or two even when a source hangs
ASK_CONTRACT_PART_S = 3.0     # a contract's quote and the owner's position: a thin contract's quote may need one Kite read
ASK_AI_WAIT_S = 115.0         # ai answers within 110 s (its own cap); under the web write proxy's 120 s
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


def missing_reason(part: dict[str, Any]) -> str:
    return str(part.get("reason") or NOT_AVAILABLE).replace(f"{NOT_AVAILABLE}: ", "")


CLARIFY_ANSWER = {"available": True, "sentences": [], "citations": [], "sources": [], "withheld": None,
                  "provider": None, "clarify": True}   # T-3808: a clarifying question needs no AI turn


def needs_ai(card: dict[str, Any]) -> bool:
    """T-3808: a clarifying question, or a card about your own trades with nothing on it, has nothing to explain."""
    if card.get("subject") == "record":   # T-3778: a record that could not be read (or is private) has nothing to explain
        items = card.get("items") or {}
        return any(bool(items.get(name, {}).get("available")) for name in ("record", "idea_record"))
    return not card.get("clarify") and not (card.get("subject") == "own" and not card.get("items"))


def price_part(ctx: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(ctx, dict) or not ctx.get("available"):
        why = (ctx or {}).get("detail") or (ctx or {}).get("reason") or "no market read for this symbol yet"
        return missing(str(why).replace("_", " ").lower())
    return {"available": True, "last": ctx.get("spot"), "previous_close": ctx.get("previous_close"),
            "change": ctx.get("spot_change"), "change_pct": ctx.get("spot_change_pct"),
            "source": ctx.get("source"), "as_of": ctx.get("as_of"), "live": bool(ctx.get("live")),
            "stale": bool(ctx.get("stale")), "refreshing": bool(ctx.get("refreshing"))}


def stock_price_part(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """T-3045: the price of a stock outside the served option chains, from market-data's one quote route (the stream
    first). Live 6 Nov: IDFCFIRSTB read 'not read yet' for ever because the market read is built only from a chain."""
    last = (row or {}).get("last_price") if isinstance(row, dict) else None
    if not isinstance(last, (int, float)) or isinstance(last, bool) or last <= 0:
        return None
    close = (row.get("ohlc") or {}).get("close")
    change = round(last - close, 2) if isinstance(close, (int, float)) and close else None
    stream = row.get("stream") if isinstance(row.get("stream"), dict) else {}
    return {"available": True, "last": last, "previous_close": close, "change": change,
            "change_pct": round(change / close * 100, 2) if change is not None else None,
            "source": row.get("feed") or "KITE", "as_of": row.get("last_trade_time") or row.get("timestamp"),
            "live": stream.get("state") == "LIVE", "stale": False, "refreshing": False, "label": stream.get("label")}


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
    from ideas.ideas.level_check import stop_pair
    from shared.contracts.stop_words import stop_words
    if not symbol:
        return missing("no share or index named")
    if ideas is None:
        return missing("the idea store was not read")
    mine = [i for i in ideas if str(i.get("symbol") or "").upper() == symbol]
    if not mine:
        return {"available": False, "reason": f"no MarketMind idea for {symbol} in the latest session"}
    i = mine[0]   # newest first
    pair = stop_pair(i)   # the one reading of the idea's two stops (the Ideas card reads the same function)
    gate = i.get("gate") if isinstance(i.get("gate"), dict) else {}
    checks = [{"name": c.get("label") or c.get("name"), "passed": c.get("passed", c.get("ok"))}
              for c in (gate.get("checks") or i.get("checks") or []) if isinstance(c, dict)][:8]
    return {"available": True, "idea_id": i.get("idea_id"), "family": i.get("family"), "status": i.get("status"),
            "view": idea_direction(i), "entered": idea_entered(i), "entry": i.get("entry"),
            "stop": pair["stop_now"], "stop_at_entry": pair["stop_initial"] if pair["stop_trailed"] else None,
            "stop_words": stop_words(pair),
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
    from shared.contracts.ai_client import client_token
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
    """ai sent nothing to relay (not set up, unreachable, an HTTP error, busy): the JSON route answers instead."""


async def aiad_ask_stream(body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """ai ``POST /v1/ask/stream`` events in order. Raises NoStream before the first event when there is nothing to
    relay; ai's BUSY event (another answer holds the local model) counts as nothing."""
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
                 part_timeout: float = ASK_PART_TIMEOUT_S, tracker_url: str | None = None, positions_fn=None,
                 contract_quote_fn=None, stock_quote_fn=None, iv_history_fn=None, events_fn=None, known_root_fn=None,
                 now_fn=None, model_cfg: dict | None = None, trades_view_fn=None, trades_record_fn=None,
                 idea_records_fn=None) -> APIRouter:
    router = APIRouter()
    family_cache: dict[str, Any] = {}
    from ideas.read_flights import KeptAnswers
    news_kept = KeptAnswers(clock, NEWS_KEEP_S, NEWS_STALE_S, 32)   # kept story lists per symbol (T-2475)

    def today() -> str:
        if today_fn is not None:
            return today_fn()
        from ideas.clock import IST
        return datetime.now(IST).date().isoformat()

    def now() -> datetime:
        if now_fn is not None:
            return now_fn()
        from ideas.clock import IST
        return datetime.now(IST)

    async def context(symbol: str) -> dict:
        if context_fn is not None:
            return await context_fn(symbol)
        from ideas.market_context import shared_context
        svc = shared_context()
        if svc.answered(symbol):
            return await svc.get(symbol, wait=False)   # the newest answer this process has, labelled; no wait
        # T-3045 (live 6 Nov: 'not read yet' on the first question about any share nobody had opened): a first read is
        # waited for within the part's deadline and finishes behind it, so the next card has it
        task = asyncio.ensure_future(svc.get(symbol, wait=True))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        return await asyncio.shield(task)

    async def stock_quote(symbol: str) -> dict | None:
        if stock_quote_fn is not None:
            return await stock_quote_fn(symbol)
        from ideas.loopback_url import market_data_url, service_client
        instrument = f"NSE:{symbol}"
        async with service_client(part_timeout) as client:
            r = await client.get(f"{market_data_url()}/api/market/quotes", params={"symbols": instrument})
        r.raise_for_status()
        return (r.json().get("quotes") or {}).get(instrument)

    async def owner_positions() -> tuple[dict, dict]:
        """(GET /api/trades/personal/positions, GET .../prices): the trades service's own reads, for the owner only."""
        if positions_fn is not None:
            return await positions_fn()
        if not tracker_url:
            raise RuntimeError("Trade Tracker URL not configured")
        from ideas.loopback_url import service_client
        base = tracker_url.rstrip("/")
        async with service_client(ASK_CONTRACT_PART_S) as client:
            rows, prices = await asyncio.gather(client.get(f"{base}/api/trades/personal/positions"),
                                                client.get(f"{base}/api/trades/personal/prices"))
        rows.raise_for_status()
        return rows.json(), (prices.json() if prices.status_code == 200 else {})

    async def trades_view() -> dict:
        """T-3808: GET /api/trades/personal/view, the Trades page's one read (its open rows' figures as the page shows
        them), for the owner only."""
        if trades_view_fn is not None:
            return await trades_view_fn()
        if not tracker_url:
            raise RuntimeError("Trade Tracker URL not configured")
        from ideas.loopback_url import service_client
        async with service_client(ASK_CONTRACT_PART_S) as client:
            # T-4188 (live 19 Nov 2026: 'target and sl' listed only Account B's open leg): every Kite account's open rows, each
            # naming its account, never only the main book's
            r = await client.get(f"{tracker_url.rstrip('/')}/api/trades/personal/view", params={"account": "both"})
        r.raise_for_status()
        return r.json()

    async def trades_record() -> dict:
        """T-3778: GET /api/trades/personal/record, your closed trades by kind (each account its own record), owner only."""
        if trades_record_fn is not None:
            return await trades_record_fn()
        if not tracker_url:
            raise RuntimeError("Trade Tracker URL not configured")
        from ideas.loopback_url import service_client
        async with service_client(ASK_CONTRACT_PART_S) as client:
            r = await client.get(f"{tracker_url.rstrip('/')}/api/trades/personal/record", params={"account": "both"})
        r.raise_for_status()
        return r.json()

    async def record_facts(owner: bool, day: str, at: datetime, started: float) -> dict[str, Any]:
        """T-3778: a question about your own record: the figures are the trades service's record read, not the model's;
        the model only words them (ai checks every figure against this card). Only the owner has a record to ask about."""
        if not owner:
            item = {"available": False, "private": True, "reason": ask_contract.PRIVATE_LINE}
            return {"symbol": None, "subject": "record", "market_symbol": None, **card_head(day, at, started),
                    "items": {"record": item}, "not_answered": ask_contract.PRIVATE_LINE}
        body, err = await _part(trades_record, ASK_CONTRACT_PART_S, "your record")
        part, why = ask_subject.record_part(body) if not err else (None, err)
        card = {"symbol": None, "subject": "record", "market_symbol": None, **card_head(day, at, started), "items": {}}
        if part is None:
            card["items"] = {"record": missing(why)}
            card["not_answered"] = f"Your record could not be read ({why})."
        else:
            card["items"] = {"record": part}
        return card

    async def idea_records() -> tuple[Any, int]:
        """T-3778: the paper record of every idea type (paper_scores.type_records of the built ledger) and the reporting
        minimum; None when the ledger is not built or cannot be read (card_readiness.type_records says so, fails closed)."""
        if idea_records_fn is not None:
            return await idea_records_fn()
        from ideas.ideas import card_readiness
        from ideas.paper_scores import reporting_settings
        records = await asyncio.to_thread(card_readiness.type_records, getattr(idea_store, "database_path", None))
        return records, int(reporting_settings()["min_n"])

    async def idea_record_facts(day: str, at: datetime, started: float) -> dict[str, Any]:
        """T-3778: a question about how the ideas turned out, by idea type: the figures are the paper ledger's own
        (not the model's, not your trades); the model only words them and ai checks every figure against this card."""
        got, err = await _part(idea_records, ASK_CONTRACT_PART_S, "the idea record")
        part, why = ask_subject.idea_record_part(*got) if not err else (None, err)
        card = {"symbol": None, "subject": "record", "market_symbol": None, **card_head(day, at, started), "items": {}}
        if part is None:
            card["items"] = {"idea_record": missing(why)}
            card["not_answered"] = f"The idea record could not be read ({why})."
        else:
            card["items"] = {"idea_record": part}
        return card

    async def contract_quote(contract: dict) -> tuple[dict | None, str | None]:
        """One contract's quote through the one quote reader: the stream or cache at once, else one waiting read."""
        if contract_quote_fn is not None:
            return await contract_quote_fn(contract)
        from ideas.ideas import liquidity
        symbol = contract["tradingsymbol"]
        shown = (await liquidity.prefetch_contract_quotes([contract], wait=False)).get(symbol) or (None, None)
        if shown[0] is not None:
            return shown
        return (await liquidity.prefetch_contract_quotes([contract])).get(symbol) or (None, "no quote was returned")

    async def iv_history(underlying: str, day: str, current_iv: float | None) -> dict | None:
        from ideas import option_guide
        if iv_history_fn is not None:
            values = await iv_history_fn(underlying, day)
        else:
            from ideas.loopback_url import market_data_url, service_client
            from shared.contracts import market_data_client
            async with service_client(part_timeout) as client:
                values = await market_data_client.atm_iv_history(client, underlying, day, root=market_data_url())
        cfg = config_of()
        rank = option_guide.iv_percentile(option_guide.plausible_iv_history(values, cfg), current_iv,
                                          int(cfg["iv_history"]["min_days"]))
        return {"percentile": rank["value"], "sessions": rank["history_days"],
                "basis": "this underlying's recorded at-the-money IV per session"} if rank["value"] is not None else None

    async def event_check(underlying: str, expiry: date | None, at: datetime) -> dict | None:
        if events_fn is not None:
            return await events_fn(underlying, expiry)
        from ideas.ideas.event_check import for_card
        return await asyncio.to_thread(for_card, underlying=underlying, kind="OPTION", expiry=expiry, horizon=None, now=at)

    cfg_kept: dict[str, Any] = {}

    def config_of() -> dict:
        if model_cfg is not None:
            return model_cfg
        if "cfg" not in cfg_kept:
            from shared.contracts import option_facts
            cfg_kept["cfg"] = option_facts.load_config()
        return cfg_kept["cfg"]

    def known_root(root: str) -> bool:
        """A plain form's name: an index or an F&O underlying of Kite's list; the list unread: a stock word stays a word."""
        from shared.contracts import kite_names
        if kite_names.is_index(root):
            return True
        if known_root_fn is not None:
            return known_root_fn(root)
        if cfg_kept.get("universe_day") != today():   # the one reader of the list (the event check's), once a day
            from ideas.ideas.event_check import shared_inputs
            try:
                cfg_kept["universe"] = shared_inputs()["universe"]
            except Exception as exc:   # noqa: BLE001 - unread list: a plain form is not taken for a contract, and logged
                log.warning("ask_universe_unread error=%s", type(exc).__name__)
                cfg_kept["universe"] = None
            cfg_kept["universe_day"] = today()
        return root in (cfg_kept["universe"] or ())

    async def contract_parts(contract: dict, items: dict, table: Any, owner: bool, at: datetime) -> tuple[dict, dict]:
        """The contract's parts of the card (T-3045): (the contract as settled, its parts). The position is read and
        passed on only for the owner."""
        import shared.session
        from shared.contracts import option_facts
        day = at.astimezone(option_facts.IST).date()
        row, position = None, {"available": False, "private": True, "reason": ask_contract.PRIVATE_LINE}
        if owner:
            read, err = await _part(owner_positions, ASK_CONTRACT_PART_S, "your positions")
            if err:
                position = missing(err)
            else:
                body, prices = read
                row = ask_contract.match_position(body.get("items") if isinstance(body, dict) else None, contract)
                if row is not None:
                    row = ask_contract.overlay_price(row, prices)
                    if str(row.get("tradingsymbol") or "").upper() != contract["tradingsymbol"]:
                        contract = ask_contract.with_symbol(contract, str(row["tradingsymbol"]).upper())
                    contract = {**contract, "month_assumed": False, "name": row.get("display_name") or contract.get("name")}
                position = ask_contract.position_part(row, at)
        wanted = {**contract, **({k: row[k] for k in ("instrument_token", "lot_size", "expiry") if row.get(k)} if row else {})}
        got, q_err = await _part(lambda: contract_quote(wanted), ASK_CONTRACT_PART_S, "the contract's quote")
        quote, reason = got if got else (None, q_err)
        later = ask_contract.next_month_symbol(contract, day) if quote is None and row is None else None
        if later:
            moved = ask_contract.with_symbol(contract, later)
            got, _ = await _part(lambda: contract_quote(moved), ASK_CONTRACT_PART_S, "the contract's quote")
            if got and got[0] is not None:
                contract, quote, reason = moved, got[0], None
        q = ask_contract.quote_fields(quote)
        expiry = ask_contract.day_of((row or {}).get("expiry") or q["expiry"] or contract.get("expiry"))
        last = q["last"] if q["last"] is not None else (row or {}).get("ltp")
        cfg = config_of()
        spot = (items.get("price") or {}).get("last")
        spot = spot if spot is not None else (row or {}).get("underlying_ltp")   # the trades service's own read of it
        model = ask_contract.greeks(spot=spot, strike=contract.get("strike"), side=contract.get("option_type"), last=last,
                                    expiry=expiry, now=at, cfg=cfg, underlying=contract.get("underlying")
                                    ) if contract["kind"] == "OPTION" else {}
        (ranked, _), (check, ev_err) = await asyncio.gather(
            _part(lambda: iv_history(contract["underlying"], day.isoformat(), model.get("iv_pct")), part_timeout,
                  "the volatility history"),
            _part(lambda: event_check(contract["underlying"], expiry, at), part_timeout, "the event check"))
        left = shared.session.trading_sessions_to_expiry(day, expiry, holidays=option_facts.holidays()) if expiry else None
        card = ask_contract.contract_part(contract, quote, reason, row, model, ranked, left, expiry)
        family = None
        source = ((row or {}).get("levels") or {}).get("source") if row else None
        if isinstance(source, dict) and source.get("idea_id") and not items["idea"].get("available"):
            found, _ = await _part(lambda: asyncio.to_thread(idea_store.idea, source["idea_id"], "compact"), part_timeout,
                                   "the idea store")
            family = found.get("family") if isinstance(found, dict) else None
        parts = {"position": position, "contract": card,
                 "events": ask_contract.events_part(None if ev_err else check, expiry),
                 "arithmetic": ask_contract.arithmetic_part(contract, card, position, model, spot),
                 "paths": ask_contract.paths_part(contract, card, position, model, expiry, at, cfg)}
        if family:   # the family of the signal the owner's levels came from, when no idea is live today
            parts["backtest"] = {**backtest_part(table, family), "basis": "the idea family of the signal behind your levels"}
        return contract, parts

    async def ideas() -> list[dict]:
        from ideas.ideas.store_schema import LATEST_SESSION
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

    def card_head(day: str, at: datetime, started: float) -> dict[str, Any]:
        closed = ask_contract.market_note(at)
        return {"session": day, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "data_mode": (f"LAST GOOD values: {closed['note']} (decision support only: MarketMind never places orders)"
                              if closed else "LIVE session (decision support only: MarketMind never places orders)"),
                **({"market": closed} if closed else {}), "ai": False, "took_ms": round((clock() - started) * 1000)}

    async def own_open(owner: bool) -> tuple[dict, list[dict], list[dict]]:
        """T-3808: (the positions part, the open position rows, the live idea rows) as served; the positions only for
        the owner."""
        (view, view_err), (rows, ideas_err) = await asyncio.gather(
            _part(trades_view, ASK_CONTRACT_PART_S, "your open positions") if owner
            else _part(lambda: asyncio.sleep(0), part_timeout, "not the owner"),
            _part(ideas, part_timeout, "the idea store"))
        if not owner:
            part, positions = {"available": False, "private": True, "reason": ask_contract.PRIVATE_LINE}, []
        else:
            positions, why = ask_subject.position_rows(view) if not view_err else (None, view_err)
            part = ({"available": True, "source": ask_subject.POSITION_SOURCE,
                     "as_of": view.get("built_at") if isinstance(view, dict) else None}
                    if why is None else missing(why))
            positions = positions or []
        held = {str(p.get("symbol") or "").upper() for p in positions}
        live = [i for i in (ask_subject.idea_rows(rows) if not ideas_err else [])
                if str(i.get("tradingsymbol") or "").upper() not in held]   # a held idea is its position's block
        return part, positions, live

    async def own_facts(named: str | None, asked: str | None, owner: bool, day: str, at: datetime,
                        started: float, question: str | None = None) -> dict[str, Any] | None:
        """T-3808: a question about a trade's levels with no contract named: each open position (the Trades page's
        figures) and each live idea, narrowed to the share or index the question names; nothing open: one clarifying
        question. Only parts that answer are listed; what cannot be answered is said once."""
        part, positions, live = await own_open(owner)
        focus = named
        if not focus and asked and any(ask_subject.is_on(r, asked) for r in [*positions, *live]):
            focus = asked   # the panel's carried subject narrows only when something open is on it
        shown_p, shown_i = ask_subject.narrowed(positions, focus), ask_subject.narrowed(live, focus)
        if shown_p and not focus and not ask_subject.mentions_ideas(question):
            shown_i = []   # T-4254: a question naming no instrument answers for the OPEN positions only, never 16 more ideas
        items: dict[str, Any] = {}
        if shown_p:
            items["positions"] = {**part, "rows": shown_p, **ask_subject.pnl_total(shown_p)}
        if shown_i:
            items["live_ideas"] = {"available": True, "rows": shown_i, "source": ask_subject.IDEA_SOURCE}
        unanswered = None
        if part.get("available") is False and not part.get("private"):
            unanswered = f"Your open positions could not be read ({missing_reason(part)})."
        card = {"symbol": focus, "subject": "own", "market_symbol": None, **card_head(day, at, started), "items": items}
        if not items:
            if named:
                return None   # nothing open on the share or index named: its own facts answer, with that said once
            if not unanswered:
                card["clarify"] = {"question": ask_subject.CLARIFY_NONE if not (positions or live)
                                   else ask_subject.CLARIFY_PICK,
                                   "choices": ask_subject.choices(positions, live)}
        if unanswered:
            card["not_answered"] = unanswered
        return card

    async def facts(asked: str | None, question: str | None = None, owner: bool = False) -> dict[str, Any]:
        started = clock()
        day = today()
        at = now()
        contract = ask_contract.find_contract(asked, question, date.fromisoformat(day), known_root)
        note = None
        if not contract and question:   # T-3808: the subject the question gives, never a silent default
            named = ask_subject.named_symbol(question, known_root)
            if not named and ask_subject.asks_about_idea_outcomes(question):   # T-3778: how the idea types turned out (paper record)
                return await idea_record_facts(day, at, started)
            if ask_subject.asks_about_record(question):   # T-3778: your record by kind, before the open-trade levels
                return await record_facts(owner, day, at, started)
            if ask_subject.asks_about_own(question):
                card = await own_facts(named, asked, owner, day, at, started, question)
                if card is not None:
                    return card
                note = f"You have no open trade or live idea on {named}."
            if named:
                asked = named   # the question's own name wins over the panel's carried subject
            elif not asked and not ask_subject.asks_about_market(question):
                _, positions, live = await own_open(owner)
                if positions or live:
                    return {"symbol": None, "subject": "own", "market_symbol": None, **card_head(day, at, started),
                            "items": {}, "clarify": {"question": ask_subject.CLARIFY_PICK,
                                                     "choices": ask_subject.choices(positions, live)}}
        symbol = contract["underlying"] if contract else asked
        ctx_symbol = symbol or MARKET_SYMBOL
        (ctx, ctx_err), (rows, ideas_err), (table, fam_err), (ban, ban_err), (found, news_err), (nifty, _) = await asyncio.gather(
            _part(lambda: context(ctx_symbol), part_timeout, "the market read"),
            _part(ideas, part_timeout, "the idea store"),
            _part(family_table, part_timeout, "the backtest table"),
            _part(lambda: ban_load(day), part_timeout, "the ban list"),
            _part(lambda: news(symbol), part_timeout, "the news library"),
            _part(nifty_context, part_timeout, "the NIFTY context") if ctx_symbol == MARKET_SYMBOL or contract
            else _part(lambda: asyncio.sleep(0), part_timeout, "no NIFTY read needed"))
        idea = idea_part(rows, symbol) if not ideas_err else missing(ideas_err)
        items = {
            "price": price_part(ctx) if not ctx_err else missing(ctx_err),
            "levels": levels_part(ctx) if not ctx_err else missing(ctx_err),
            "trend": trend_part(None if ctx_err else ctx, nifty if ctx_symbol == MARKET_SYMBOL else None),
            "idea": idea,
            "backtest": backtest_part(table, idea.get("family")) if not fam_err else missing(fam_err),
            "ban_list": ban_part(ban, symbol, day) if not ban_err else missing(ban_err),
            "news": news_part(found) if not news_err else missing(news_err),
        }
        if symbol and not items["price"].get("available"):
            from shared.contracts import kite_names
            if not kite_names.is_index(symbol):   # a stock with no served chain still has a price (T-3045)
                row, _ = await _part(lambda: stock_quote(symbol), part_timeout, "the stock's quote")
                items["price"] = stock_price_part(row) or items["price"]
        if contract:
            items["market_trend"] = {**trend_part(None, nifty), "scope": "the whole market (NIFTY)"}
            contract, parts = await contract_parts(contract, items, None if fam_err else table, owner, at)
            items.update(parts)
        return {"symbol": symbol, "market_symbol": None if symbol else ctx_symbol,
                **({"contract": contract["tradingsymbol"], "contract_name": contract.get("name")} if contract else {}),
                **card_head(day, at, started), "items": items, **({"not_answered": note} if note else {})}

    def symbol_of(raw: str | None) -> str | None:
        value = (raw or "").strip().upper()
        if value and not re.match(SYMBOL_RE, value):
            raise HTTPException(422, "symbol must be a share or index name")
        return value or None

    def is_owner(request: Request) -> bool:
        """T-3045: only the web server sets this, for the owner (lib/owner-private.mjs); absent = not the owner."""
        return request.headers.get(ask_contract.OWNER_READ_HEADER) == "1"

    @router.get("/api/ideas/ask/evidence")
    async def ask_evidence(request: Request, symbol: str | None = Query(default=None, max_length=30),
                           question: str | None = Query(default=None, max_length=500)):
        return await facts(symbol_of(symbol), question, is_owner(request))

    @router.post("/api/ideas/ask")
    async def ask(body: AskBody, http: Request):
        card = await facts(symbol_of(body.symbol), body.question, is_owner(http))
        if not needs_ai(card):
            return {"facts": card, "answer": CLARIFY_ANSWER}
        request = {"question": body.question, "facts": card, "symbol": card["symbol"],
                   "conversation_id": body.conversation_id}
        answer = await (ask_fn(request) if ask_fn is not None else aiad_ask(request))
        return {"facts": card, "answer": answer}

    @router.post("/api/ideas/ask/stream")
    async def ask_stream(body: AskBody, http: Request):
        """T-2458: the facts card at once, then the answer sentence by sentence as ai checks it (module doc)."""
        card = await facts(symbol_of(body.symbol), body.question, is_owner(http))
        request = {"question": body.question, "facts": card, "symbol": card["symbol"],
                   "conversation_id": body.conversation_id}

        async def events():
            yield sse({"type": "facts", "facts": card})
            if not needs_ai(card):   # T-3808: a clarifying question or nothing to explain: no AI turn
                yield sse({"type": "done", "available": True, "clarify": True, "provider": None, "withheld": None})
                return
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
