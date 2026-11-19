"""T-4119 (owner 19 Nov 2026: use the new sources of information to verify and understand the market's sentiment, so the
technical ideas can be judged with the news flow and the company's fundamentals beside them): the Drishti sentiment read of
a stock, its recent company facts and the MEASURED value of the provider's labels, on an idea card and in a sent alert's
evidence line.

The numbers come from the AI service's stored Drishti data (GET /v1/news/drishti/reads, aiad.news.drishti_reads: 0 credits,
no Drishti call, no Kite call), read at most once per ``refresh_seconds`` per stock by one request at a time with a short
timeout; an answer that cannot be read leaves the card without the lines (the last answer is kept for one more refresh
period). Sentences:
- "News on this name: 4 stories in 3 days: 3 negative, 1 positive, newest 2 h ago", then the provider's labels with what
  they measured so far ("negative labels so far: -0.50 % next session against the market (n 61, 6 sessions): no measured
  edge yet (too early to judge)"). A label is quoted as an edge only when the News > Drishti record says EDGE (enough
  sessions, an interval off zero, a hit rate above the placebo's); until then it says so. The labels are the PROVIDER's
  (an outside model): context, never a signal and never our own read.
- "Against the news flow: 3 of 4 recent stories negative": only when the stock's recent news is strong, points the other
  way from the idea AND its label is a measured edge (the idea's direction: ideas.desk_action._direction_of). A
  disagreement with an unmeasured label is said inside the news sentence ("against this side"), never as a warning.
- Company facts the provider saved (results out, the management call's tone, a block deal, an important filing) inside
  ``facts_days`` days, and the card's own event window (ideas/event_check.py: results, RBI policy, Budget) as "Event due:".

INFORMATION ONLY (D-006): no gate, score, size, approval or alert decision reads any of this; a card without the lines means
only that no Drishti story was stored for the stock (the provider's reads cover the traded universe in groups and a run
costs credits), never "quiet".
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime
from typing import Any

from ideas import clock as clk   # the one clock (the engine-path clock-seam guard)
from ideas.clock import IST

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

KEY = "news_sentiment"
SETTINGS_KEY = "news_sentiment"
LABEL = "Drishti labels"
FETCH_TIMEOUT_S = 1.5   # technical: a Desk read never waits longer for the lines
STATE_WORDS = {"EDGE": "measured edge", "NO_EDGE": "no measured edge", "EARLY": "no measured edge yet (too early to judge)",
               "TOO_FEW": "no measured edge yet (too few to judge)", "NONE": "no record kept yet"}
RESULT_CHARS = 150

_state: dict[str, Any] = {"names": {}, "facts": {}, "at": {}, "tried": {}, "record": None}
_lock: asyncio.Lock | None = None


def settings(params: dict | None = None) -> dict | None:
    """{window_days, refresh_seconds, facts_days} from config/ideas.yaml ``news_sentiment``; None when missing or out of range
    (no lines: an advisory that cannot be read is simply not shown)."""
    try:
        if params is None:
            from shared.contracts.ideas_params import load_params
            params = load_params()
        block = params[SETTINGS_KEY]
        days, refresh, facts = int(block["window_days"]), int(block["refresh_seconds"]), int(block["facts_days"])
        if not (1 <= days <= 14 and refresh >= 60 and 1 <= facts <= 45):
            raise ValueError(f"news_sentiment out of range: {block!r}")
        return {"window_days": days, "refresh_seconds": refresh, "facts_days": facts}
    except Exception:  # noqa: BLE001 - advisory only: no settings, no lines
        log.warning("news_sentiment_settings_unreadable", exc_info=True)
        return None


# ---- words (pure) ------------------------------------------------------------------------------------------------------

def _day(at: Any) -> str:
    try:
        return datetime.fromisoformat(str(at).replace("Z", "+00:00")).astimezone(IST).strftime("%d %b").lstrip("0")
    except ValueError:
        return "?"


def _clip(text: Any, size: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def measured_words(record: dict | None, lean: str | None) -> tuple[str, str]:
    """(sentence, state): what the News > Drishti record says about the ``lean`` label ('positive' / 'negative'); a mixed or
    missing lean says there is none to quote."""
    if lean not in ("positive", "negative"):
        return f"{LABEL}: no clear lean", "NONE"
    value = ((record or {}).get("values") or {}).get(lean) or {"state": "NONE"}
    state = value.get("state") or "NONE"
    word = STATE_WORDS.get(state, STATE_WORDS["NONE"])
    if state == "NONE" or value.get("mean") is None:
        return f"{lean.capitalize()} {LABEL.lower()}: {word}", state
    return (f"{lean.capitalize()} labels so far: {value['mean'] * 100:+.2f} % next session against the market "
            f"(n {value.get('n')}, {value.get('sessions')} sessions): {word}"), state


def fact_lines(facts: dict | None, facts_days: int) -> list[str]:
    """The company's recent saved facts in plain lines (results, the call's tone, a block deal, important filings)."""
    out: list[str] = []
    facts = facts or {}
    result, call = facts.get("result"), facts.get("concall")
    if result and result.get("days_ago", 999) <= facts_days:
        quarter = f" ({result['quarter']})" if result.get("quarter") else ""
        out.append(f"Results out {_day(result['at'])}{quarter}: {_clip(result.get('text'), RESULT_CHARS)}")
    if call and call.get("days_ago", 999) <= facts_days:
        out.append(f"{call['text']} ({_day(call['at'])})")
    deals = [d for d in facts.get("block_deals") or [] if d.get("days_ago", 999) <= facts_days]
    if deals:
        more = f" (+{len(deals) - 1} more)" if len(deals) > 1 else ""
        out.append(f"Block deal {_day(deals[0]['at'])}: {deals[0]['text']}{more}")
    filings = [a for a in facts.get("announcements") or [] if a.get("important") and a.get("days_ago", 999) <= facts_days]
    for a in filings[:2]:
        out.append(f"Filing {_day(a['at'])}: {a.get('category')}")
    return out


def build(direction: int | None, block: dict | None, facts_days: int, event: str | None = None) -> dict | None:
    """The card / alert fact of one stock from its ``block`` ({read, facts, record}), or None when there is nothing to say.
    ``direction``: +1 / -1 of the idea (None: no side, never judged); ``event``: the card's own event-window line."""
    read, facts = (block or {}).get("read"), (block or {}).get("facts")
    lines = fact_lines(facts, facts_days)
    stories = int((read or {}).get("stories") or 0)
    if not stories and not lines:
        return None   # nothing stored for this stock: the card's own event chip is enough
    if event:
        lines.append(f"Event due: {event}")
    out: dict = {"label": LABEL, "text": None, "tone": "info", "lean": None, "strong": False, "against": None,
                 "measured": None, "lines": lines, "disagrees": False}
    if stories:
        lean = read.get("lean")
        sentence, state = measured_words((block or {}).get("record"), lean)
        sign = {"positive": 1, "negative": -1}.get(lean)
        disagrees = bool(direction and sign and direction != sign)
        out.update(lean=lean, strong=bool(read.get("strong")), measured=state, disagrees=disagrees,
                   text=f"News on this name: {read['text']}{' (against this side)' if disagrees else ''} · {sentence}")
        if disagrees and read.get("strong") and state == "EDGE":
            out.update(against=f"Against the news flow: {read['counts'][lean]} of {stories} recent stories {lean}", tone="act")
    return out


def alert_words(block: dict | None, direction: int | None) -> str | None:
    """The one sentence a sent alert's evidence line adds, from the news context read at send time (its ``drishti`` block);
    None when the alert's stock had no stored story then."""
    got = build(direction, block, facts_days=14)
    if not got or not got["text"]:
        return None
    return (got["against"] + " · " if got["against"] else "") + got["text"]


# ---- the AI service's read, per stock, cached ---------------------------------------------------------------------------

async def fetch_reads(symbols: list[str], days: int) -> dict | None:
    """The AI service's Drishti reads of ``symbols`` (stored data only), or None (not set up, not answering, not 200)."""
    from shared.contracts.ai_client import client_token
    from ideas.loopback_url import service_client
    token = client_token()
    if not token:
        return None
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    async with service_client(FETCH_TIMEOUT_S) as client:
        r = await client.get(f"{base}/v1/news/drishti/reads", params={"symbols": ",".join(symbols), "days": days},
                             headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


def _held(symbols: list[str], cfg: dict, mono: float) -> dict[str, dict]:
    """{symbol: {read, facts, record}} of the symbols whose answer is younger than two refresh periods."""
    out = {}
    for s in symbols:
        at = _state["at"].get(s)
        if at is not None and mono - at < 2 * cfg["refresh_seconds"]:
            out[s] = {"read": _state["names"].get(s), "facts": _state["facts"].get(s), "record": _state["record"]}
    return out


async def reads(cfg: dict, symbols: list[str], mono: float | None = None, fetch=None) -> dict[str, dict]:
    """The held answer of each symbol, those older than ``refresh_seconds`` asked for again in ONE request (one at a time;
    a failed request is retried once per period)."""
    global _lock
    mono = clk.monotonic() if mono is None else mono
    refresh = cfg["refresh_seconds"]
    need = [s for s in symbols if mono - _state["at"].get(s, -1e9) >= refresh and mono - _state["tried"].get(s, -1e9) >= refresh]
    if not need:
        return _held(symbols, cfg, mono)
    _lock = _lock or asyncio.Lock()
    if _lock.locked():   # another read is fetching: this one uses what is held (never waits)
        return _held(symbols, cfg, mono)
    async with _lock:
        for s in need:
            _state["tried"][s] = mono
        try:
            body = await asyncio.wait_for((fetch or fetch_reads)(need, cfg["window_days"]), FETCH_TIMEOUT_S + 0.5)
        except Exception as exc:  # noqa: BLE001 - advisory only: the cards go without the lines
            log.warning("news_sentiment_fetch_failed error=%s", type(exc).__name__)
            body = None
        if isinstance(body, dict) and isinstance(body.get("names"), dict):
            _state["record"] = body.get("record")
            for s in need:
                _state["names"][s] = body["names"].get(s)
                _state["facts"][s] = (body.get("facts") or {}).get(s)
                _state["at"][s] = mono
    return _held(symbols, cfg, mono)


# ---- the cards ----------------------------------------------------------------------------------------------------------

def stock_of(item: dict) -> str | None:
    """The stock a card is about (ideas.news_in_play.symbol_of), None for an index: an index has no company stories."""
    from ideas import news_in_play
    from shared.contracts.kite_names import is_index
    sym = news_in_play.symbol_of(item)
    return None if not sym or is_index(sym) else sym


def direction_of(item: dict) -> int | None:
    """+1 / -1 of the idea (desk_action._direction_of: a bought call is bullish, a bought put bearish); None without one."""
    from ideas.ideas import desk_action
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    return desk_action._direction_of(pay, contract)


def event_line(item: dict) -> str | None:
    """The card's own event window as one phrase ('results on 28 Nov'), when one is in the window."""
    check = item.get("event_check") if isinstance(item.get("event_check"), dict) else {}
    return str(check["detail"]) if check.get("state") == "EVENT_IN_WINDOW" and check.get("detail") else None


def mark_with(items: list[dict], held: dict[str, dict] | None, cfg: dict) -> int:
    """Pure (tested): stamp item[KEY] on every stock card the answer has something for; clear it on the others. Returns how
    many cards got the lines."""
    marked = 0
    for item in items:
        item.pop(KEY, None)
        if item.get("test"):
            continue
        sym = stock_of(item)
        got = build(direction_of(item), (held or {}).get(sym), cfg["facts_days"], event_line(item)) if sym else None
        if got is not None:
            item[KEY] = got
            marked += 1
    return marked


async def mark(items: list[dict]) -> None:
    """Stamp the lines on a live Desk read's cards (card_annotation.annotate_gate). Never raises."""
    try:
        cfg = settings()
        if cfg is None or not items:
            return
        symbols = sorted({s for s in (stock_of(i) for i in items if not i.get("test")) if s})
        mark_with(items, await reads(cfg, symbols) if symbols else {}, cfg)
    except Exception:  # noqa: BLE001 - advisory only
        log.warning("news_sentiment_mark_failed", exc_info=True)


def display(item: dict, plain) -> tuple[list[dict], list[str]]:
    """(chips, lines) a card shows from item[KEY] (``plain``: desk_view.plain): the against-the-flow chip when it applies,
    the news sentence and the facts as lines."""
    fact = item.get(KEY) if isinstance(item.get(KEY), dict) else None
    if not fact:
        return [], []
    chips = [{"text": "Against the news flow", "tone": "act", "title": plain(fact["against"], 240)}] if fact.get("against") else []
    lines = [plain(x, 220) for x in ([fact["against"]] if fact.get("against") else []) + ([fact["text"]] if fact.get("text") else [])
             + list(fact.get("lines") or [])]
    return chips, [x for x in lines if x]
