"""T-3109: a News story's briefing for the drawer (GET /news/{id}/briefing): what the AI service stored for the story (its
checked summary, earlier related stories), plus the part core owns: the price reaction from recorded data.

Price reaction: the stock or index at the first report and now or at the close, from market-data's recorded bars
(GET /api/market/recorded: no Kite call in this read), each with its data time. Only bars that had ENDED by the moment are
used, so no later price can stand in for the price at the report and nothing after `now` is read. In a session the
collector's closed minutes (chart_stream_tail.StreamReader) bring "now" up to date; anything it cannot prove is left out.
It is a measurement next to a story, labelled so: it never says the news caused the move, and nothing decides on it.

Holdings and live ideas are not here: the browser already holds both from its own private reads, and this read stays free
of personal data (public in tests/ops/t2508_front_door_public_reads.json). The other direction carries symbols only:
`push_watch_soon` tells the AI service which stocks' stories to brief ahead, at most once per WATCH_SECONDS, in the
background, from the stored holdings snapshots (no Kite call) and the open positions' underlyings of every registered
Kite account, and today's ideas; a part whose read fails keeps its last good list, labelled with its read time (T-4079).

AI off, slow or without a briefing: "No briefing yet", labelled; the drawer has already opened. Every read is bounded.
"""
from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

import ai_state
import shared.session
from shared.contracts import market_data_client
from src.core.logging_config import get_logger
from src.services import ai_gateway, broker_positions

_log = get_logger("broker.news_briefing", component="NEWS")   # shared.observability transport

IST = shared.session.IST
SCHEMA = "aiad.news.briefing.v1"
NOT_YET = "No briefing yet"
NOT_CAUSE = "Price change since the first report, from recorded prices. It does not say the news caused the move."
AI_TIMEOUT_SECONDS = 2.5
PRICE_TIMEOUT_SECONDS = 1.5
MAX_SYMBOLS = 3
MARKET_INDEX = "NIFTY 50"     # a market-wide Indian story names no stock: its price line is the index's
LOOKBACK_DAYS = 7             # recorded days read before the first report (a long weekend, a holiday)
WATCH_SECONDS = 15 * 60       # the AI service's news run; the list changes slower than that
WATCH_RETRY_SECONDS = 60      # T-3870: a part still unread after a start-up (ideas restarting) is asked again after this
IDEAS_TIMEOUT_SECONDS = 2.0
_MINUTES = {"minute": 1, "5minute": 5}

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="aiad-briefing")


def _not_yet(key: str, reason: str | None) -> dict:
    return {"key": key, "status": "NOT_YET", "reason": reason, "symbols": [], "firstReportedAt": None,
            "known": {"status": "NOT_YET", "note": NOT_YET, "lines": [], "label": None, "provider": None, "model": None,
                      "createdAt": None, "dropped": 0},
            "related": {"status": "NONE", "how": None, "items": [], "note": None},
            "price": {"status": "NONE", "note": None, "moves": []}}


def _read_ai(key: str, owner: bool = False) -> tuple[dict | None, str | None]:
    if not ai_gateway.configured():
        return None, "The AI service is not configured on this machine"
    future = _pool.submit(ai_gateway.request, "GET", f"/v1/news/items/{key}/briefing",
                         params={"owner": "true"} if owner else None, timeout=AI_TIMEOUT_SECONDS)
    try:
        response = future.result(timeout=AI_TIMEOUT_SECONDS + 0.5)
    except FutureTimeout:
        return None, "The AI service did not answer in time"
    except Exception as exc:  # noqa: BLE001 - AI off or unreachable: no briefing yet, the drawer already shows the story
        return None, ai_state.unreachable_reason(exc) if ai_state.is_off(exc) else f"AI service did not answer ({type(exc).__name__})"
    if response.status_code == 404:
        return None, "The AI service does not hold this story"
    if response.status_code != 200:
        return None, f"AI service refused the briefing read (HTTP {response.status_code})"
    try:
        body = response.json()
    except ValueError:
        return None, "AI service answered a malformed briefing"
    if not isinstance(body, dict) or body.get("schema_version") != SCHEMA or "known" not in body:
        return None, str((body or {}).get("reason") or "AI service answered an unknown briefing") if isinstance(body, dict) else "AI service answered an unknown briefing"
    return body, None


# ---- price reaction ----

@dataclass(frozen=True)
class Bar:
    end_at: datetime
    close: float
    interval: str


def _day_end(day, schedule=None) -> datetime | None:
    """When a day candle's close was final: the F&O close of that day (the one session owner); None for a day it cannot say."""
    sched = schedule or shared.session.load()
    window = sched.window(day, "FO")
    return sched.at(day, window[1]) if window else None


def parse_bars(raw: dict | None) -> list[Bar]:
    """market-data's recorded bars as (when the bar ended, close, interval). A row it cannot read is left out."""
    out: list[Bar] = []
    for interval, rows in (raw or {}).items():
        for row in rows or []:
            try:
                opened = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
                opened = opened if opened.tzinfo else opened.replace(tzinfo=IST)
                close = float(row[4])
            except (TypeError, ValueError, IndexError):
                continue
            if interval == "day":
                end = _day_end(opened.astimezone(IST).date())
            elif interval in _MINUTES:
                end = opened + timedelta(minutes=_MINUTES[interval])
            else:
                continue
            if end is not None and close > 0:
                out.append(Bar(end, close, interval))
    return out


def reaction(symbol: str, bars: list[Bar], first_at: datetime, now: datetime) -> dict:
    """One symbol's move: the last bar that had ended by the first report, and the last that has ended by `now`. A bar
    still open at either moment is never used, so no future price reaches this answer."""
    settled = [b for b in bars if b.end_at <= now]
    before = [b for b in settled if b.end_at <= first_at]
    if not before:
        return {"symbol": symbol, "status": "NO_RECORD", "start": None, "end": None, "pct": None}
    start = max(before, key=lambda b: (b.end_at, -_rank(b.interval)))
    start_row = {"price": start.close, "at": start.end_at.isoformat(), "interval": start.interval}
    after = [b for b in settled if b.end_at > start.end_at]
    if not after:
        return {"symbol": symbol, "status": "NO_BAR_SINCE", "start": start_row, "end": None, "pct": None}
    end = max(after, key=lambda b: (b.end_at, -_rank(b.interval)))
    quiet = shared.session.quiet_since(now)
    kind = "close" if quiet is not None and end.end_at.astimezone(IST).date() == quiet.astimezone(IST).date() else "latest"
    return {"symbol": symbol, "status": "OK", "start": start_row,
            "end": {"price": end.close, "at": end.end_at.isoformat(), "interval": end.interval, "kind": kind},
            "pct": round((end.close - start.close) / start.close * 100, 2)}


def _rank(interval: str) -> int:
    return {"minute": 0, "5minute": 1, "day": 2}.get(interval, 3)


async def _stream_minutes(token: int, since: datetime) -> list[Bar]:
    """Today's closed minutes on the collector's stream, in a session. Nothing when it cannot answer."""
    from shared.stream_minutes import StreamReader

    reader = StreamReader()
    if not reader.enabled():
        return []
    try:
        answer = await reader.minutes(token, since)
    finally:
        if reader._client is not None:
            await reader._client.aclose()
    return [Bar(row.open_time + timedelta(minutes=1), float(row.close), "minute") for row in answer[0]] if answer else []


def _recorded(symbol: str, first_at: datetime, now: datetime) -> tuple[list[Bar], int | None]:
    start = (first_at.astimezone(IST) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d 00:00:00")
    end = now.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
    response = httpx.get(market_data_client.recorded_url(), params={"symbol": symbol, "from": start, "to": end},
                         headers={"X-MarketMind-Caller": "news-briefing"}, timeout=PRICE_TIMEOUT_SECONDS)
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}")
    body = response.json()
    if not isinstance(body, dict) or body.get("provider") != "RECORDED":
        raise ValueError("not a recorded answer")
    return parse_bars(body.get("bars")), body.get("token")


def price_reaction(symbols: list[str], region: str | None, first_reported_at: str | None, now: datetime | None = None) -> dict:
    """{status, note, moves}. Up to MAX_SYMBOLS of the story's stocks; a market-wide Indian story reads the index. Never
    raises and never calls Kite: market-data's answer, or a plain line that no recorded price is at hand."""
    now = now or datetime.now(timezone.utc)
    try:
        first_at = datetime.fromisoformat(str(first_reported_at).replace("Z", "+00:00"))
    except ValueError:
        return {"status": "NONE", "note": "The story has no publication time to compare prices from.", "moves": []}
    first_at = first_at if first_at.tzinfo else first_at.replace(tzinfo=timezone.utc)
    names = list(symbols)[:MAX_SYMBOLS] or ([MARKET_INDEX] if region == "IN" else [])
    if not names:
        return {"status": "NONE", "note": "This story names no Indian stock or index.", "moves": []}
    in_session = shared.session.quiet_since(now) is None
    moves = []
    for name in names:
        try:
            bars, token = _recorded(name, first_at, now)
            if in_session and token:
                since = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
                bars += asyncio.run(_stream_minutes(int(token), since))
        except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
            _log.info("news_price_unavailable symbol=%s reason=%s", name, type(exc).__name__)
            moves.append({"symbol": name, "status": "UNAVAILABLE", "start": None, "end": None, "pct": None})
            continue
        moves.append(reaction(name, bars, first_at, now))
    return {"status": "OK" if any(m["status"] == "OK" for m in moves) else "NO_RECORD", "note": NOT_CAUSE, "moves": moves}


# ---- the read ----

def _lines(known: dict) -> list[dict]:
    return [{"text": str(line.get("text") or ""),
             "citations": [{"ref": c.get("ref"), "id": c.get("key"), "publisher": c.get("publisher") or "", "url": c.get("url"),
                            "publishedAt": c.get("published_at")} for c in line.get("citations") or []]}
            for line in known.get("lines") or []]


def get_briefing(item_id: str, now: datetime | None = None, owner: bool = False) -> dict:
    """The drawer's answer, at once. Holds no personal data. T-4234: ``owner`` (the front door's owner mark) lets ai
    answer for an owner-only source's story (BSE); for anyone else ai answers 404 for one."""
    body, why = _read_ai(item_id, owner)
    if body is None:
        return _not_yet(item_id, why)
    known = body.get("known") or {}
    related = body.get("related") or {}
    return {"key": item_id, "status": "OK", "reason": None, "symbols": list(body.get("symbols") or []),
            "firstReportedAt": body.get("first_reported_at"),
            "known": {"status": known.get("status") or "NOT_YET", "note": known.get("note"), "lines": _lines(known),
                      "label": known.get("label"), "provider": known.get("provider"), "model": known.get("model"),
                      "createdAt": known.get("created_at"), "dropped": int(known.get("dropped") or 0)},
            "related": {"status": related.get("status") or "NONE", "how": related.get("how"), "note": related.get("note"),
                        "items": [{"id": r.get("key"), "title": r.get("title") or "", "publisher": r.get("publisher") or "",
                                   "url": r.get("url"), "publishedAt": r.get("published_at")} for r in related.get("items") or []]},
            "price": price_reaction(list(body.get("symbols") or []), body.get("region"), body.get("first_reported_at"), now)}


# ---- which stocks to brief ahead (symbols only) ----

# T-4079: three parts: your holdings (the stored snapshot, no Kite call), your open positions' underlyings (the broker's
# positions read: off-market its kept answer, no Kite call; in session one read-only GET per WATCH_SECONDS at most) and
# today's ideas. A part whose read fails keeps its last good symbols, and the push says which parts are kept and since
# when (the AI service serves that age with the list); a part never read is left out. When no part could be read and
# none is kept the push is skipped: the AI service keeps its last list instead of being told the list is empty.
# Reopened 19 Nov 2026: holdings and positions are read for EVERY registered Kite account (kite_limits.yaml accounts),
# each account's read kept on its own; before, only the primary account's names were on the list.

_watch_lock = threading.Lock()
_watch_at = {"last": None}
_kept_parts: dict[str, tuple[list[str], datetime]] = {}   # part -> (its last good symbols, when they were read)
WATCH_PARTS = ("holdings", "positions", "ideas")
_READ_ERRORS = (httpx.HTTPError, OSError, ValueError, KeyError, AttributeError, TypeError,
                broker_positions.KiteUnconfigured, broker_positions.KiteSessionInvalid, broker_positions.KiteUnavailable)


def _idea_symbols() -> list[str]:
    from src.services.market_regime import _base_url

    today = datetime.now(IST).date().isoformat()
    response = httpx.get(f"{_base_url()}/api/ideas/list", params={"mode": "live", "limit": 100, "session": today},
                         timeout=IDEAS_TIMEOUT_SECONDS)
    response.raise_for_status()   # T-4079: a refused read is a failed read, never "no ideas today"
    items = response.json().get("items")
    out = []
    for item in items or []:
        if isinstance(item, dict):
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else {}
            name = contract.get("underlying") or payload.get("underlying") or payload.get("symbol") or item.get("symbol")
            if isinstance(name, str) and name.strip():
                out.append(name.strip().upper())
    return out


def _accounts() -> tuple[str | None, ...]:
    """Every registered Kite account, the primary (None) first. T-4079 reopened (live 19 Nov 2026: 'Your names' empty
    while Account B held 13 stocks and had legs open on VBL and TECHM): holdings and positions were read for the
    primary account only, so on a machine with a second account its names never reached the list."""
    from src.services import kite_auth_service

    return (None, *kite_auth_service.other_accounts())


def _holding_symbols(account: str | None = None) -> list[str]:
    """One account's stored holdings (its own snapshot, no Kite call); None = the primary account."""
    from src.services.zerodha_service import _load_snapshot_holdings, _snapshot_path

    path = _snapshot_path() if account is None else _snapshot_path(account)
    if not path.exists():   # T-4079: no snapshot is a failed read, never "no holdings"
        raise FileNotFoundError("holdings snapshot")
    rows = _load_snapshot_holdings() if account is None else _load_snapshot_holdings(account)
    return [str(h.get("symbol")).strip().upper() for h in rows if h.get("symbol")]


def _position_symbols(account: str | None = None) -> list[str]:
    """T-4079: the underlyings of one account's open positions (an option's or future's stock or index, an equity's own
    symbol); None = the primary account."""
    body = broker_positions.positions() if account is None else broker_positions.positions(account=account)
    return [str(row["underlying"]).strip().upper() for row in body.get("open") or []
            if isinstance(row, dict) and isinstance(row.get("underlying"), str) and row["underlying"].strip()]


def _part_reads(part: str, given: Any) -> list[tuple[str, Any]]:
    """(kept-key, read) of one part: holdings and positions are one read per registered Kite account, each kept on its
    own, so one account's failed read never drops the other account's names; ideas is one read."""
    if given is not None:
        return [(part, given)]
    if part == "ideas":
        return [(part, _idea_symbols)]
    own = _holding_symbols if part == "holdings" else _position_symbols
    return [(part if account is None else f"{part}:{account}", (lambda a=account: own() if a is None else own(a)))
            for account in _accounts()]


def watch_list(*, holdings: Any = None, positions: Any = None, ideas: Any = None, now: datetime | None = None) -> dict:
    """Your stocks, your open positions' underlyings (every registered Kite account's) and today's ideas' stocks,
    symbols only. Returns {"symbols", "kept": [{"part", "as_of"}], "missing": [part]}: a failed read keeps its last good
    list (a part's `as_of` is its oldest kept read); a part is missing only when none of its reads ever answered."""
    wall = now or datetime.now(timezone.utc)
    symbols: set[str] = set()
    kept: list[dict] = []
    missing: list[str] = []
    given = {"holdings": holdings, "positions": positions, "ideas": ideas}
    for part in WATCH_PARTS:
        answered, kept_at = 0, []
        for key, read in _part_reads(part, given[part]):
            try:
                got = sorted(set(read()))
            except _READ_ERRORS as exc:
                _log.info("news_watch_read_failed part=%s reason=%s", key, type(exc).__name__)
                with _watch_lock:
                    last = _kept_parts.get(key)
                if last is not None:
                    symbols.update(last[0])
                    kept_at.append(last[1])
                continue
            with _watch_lock:
                _kept_parts[key] = (got, wall)
            symbols.update(got)
            answered += 1
        if kept_at:
            kept.append({"part": part, "as_of": min(kept_at).astimezone(timezone.utc).isoformat()})
        elif not answered:
            missing.append(part)
    return {"symbols": sorted(symbols), "kept": kept, "missing": missing}


def _push_watch() -> None:
    watch = watch_list()
    if watch["missing"]:
        # T-3870 (17 Nov: 'News watch read failed: ConnectError' at 03:37, 06:50, 08:02 and 11:02, each while ideas was
        # restarting): a part with no read yet leaves its names out of this list; the next push is WATCH_RETRY_SECONDS
        # away, not a whole WATCH_SECONDS
        with _watch_lock:
            _watch_at["last"] = time.monotonic() - (WATCH_SECONDS - WATCH_RETRY_SECONDS)
    if len(watch["missing"]) == len(WATCH_PARTS):
        _log.info("news_watch_not_sent reason=no_part_read")   # the AI service keeps its last list
        return
    try:
        response = ai_gateway.request("POST", "/v1/news/briefings/watch",
                                      json={"symbols": watch["symbols"], "kept": watch["kept"]}, timeout=AI_TIMEOUT_SECONDS)
        if response.status_code != 200:
            _log.info("news_watch_refused status=%s", response.status_code)
    except Exception as exc:  # noqa: BLE001 - AI off: stories are then briefed when they are opened, nothing else changes
        _log.info("news_watch_not_sent reason=%s", type(exc).__name__)


def push_watch_soon(clock=time.monotonic) -> bool:
    """A news read asks for this; one background push at most every WATCH_SECONDS. The read never waits for it."""
    if not ai_gateway.configured():
        return False
    with _watch_lock:
        if _watch_at["last"] is not None and clock() - _watch_at["last"] < WATCH_SECONDS:
            return False
        _watch_at["last"] = clock()
    _pool.submit(_push_watch)
    return True
