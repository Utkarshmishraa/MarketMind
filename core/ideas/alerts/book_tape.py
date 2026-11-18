"""T-3741 (roadmap gap 6 / research brief 6.1): execution cost measured per alert, the book tape.

When a READY alert is sent (alert_sent_messages, written by ideas/alerts/service.py), this records the alerted contract's
order book at fire time and at +10, +30 and +60 s: the best bid and ask, the spread, and the cost of walking the book
(market_data.depth_cost) for the lots the alert shows (config/ideas.yaml option_lane.order_lots x the contract's lot
size), both ways: buying at the asks and selling at the bids, so the cost of either side of the trade is on record. One
append-only row per alert and moment (alert_book_tape, migration 16).

Where the book comes from: only what the ideas service already holds (liquidity.held_quote: the quote cache and the
contract's last live quote), never a new read: no Kite call, no Insight request, the quote cache and request pacing stay
as they are. A REST answer carries Kite's five levels (book DEPTH_5); a stream answer only the best level (TOP_ONLY); a
quote with no quantities is recorded with its prices and no walk. Each row keeps the quote's own exchange time and age;
older than the gate's quote age limit (ideas.yaml approval_quote.max_quote_age_seconds) it is STALE, never passed off as
the book of that moment. A moment the sampler was not running for (more than MAX_LAG_S late) is MISSED with no book, and
a moment after the F&O close (shared.session.quiet_since) is MARKET_CLOSED.

Never on the alert path: the Desk pass only calls ``kick``, which starts one background thread (never two) and returns at
once; the thread wakes every TICK_S while a moment is due and ends when none is. Failures are logged in plain words
through the service's logging (shared.observability) and retried on the next pass; nothing here gates, changes or
delays an alert. Decision support only: no order is placed, modified or cancelled.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import Callable

from market_data import depth_cost
from shared.contracts.money import rupees

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

OFFSETS_S = (0, 10, 30, 60)   # the moments after the send whose book is recorded (ticket T-3741: fire, +10, +30, +60 s)
TICK_S = 2.0                  # technical: how often the background sampler wakes while a moment is due
MAX_LAG_S = 8.0               # technical: a moment sampled later than this is MISSED (never a late book under its time)
OK, STALE, NO_QUOTE, MISSED, CLOSED = "OK", "STALE", "NO_QUOTE", "MISSED", "MARKET_CLOSED"
DEPTH_5, TOP_ONLY, NONE = "DEPTH_5", "TOP_ONLY", "NONE"

_COLUMNS = ("alert_id", "session", "idea_id", "tradingsymbol", "offset_s", "due_at", "sampled_at", "lag_s", "status",
            "book_basis", "quote_as_of", "quote_age_s", "quote_source", "bid", "ask", "mid", "spread", "spread_ticks",
            "tick", "lots", "lot_size", "quantity", "buy_json", "sell_json", "words")
_run_lock = threading.Lock()
_STOP = threading.Event()   # set only by tests (ends a sampler between its wakes)


def has_table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_book_tape'").fetchone() \
        is not None


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def _aware(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except (TypeError, ValueError):
        return None
    return at if at is not None and at.tzinfo is not None else None


# ── the readers the background run uses (tests pass fakes) ──

def read_held(tradingsymbol: str) -> dict | None:
    """The contract's newest quote this process already holds (memory only, no request)."""
    from ideas.ideas import liquidity
    quote, _age = liquidity.held_quote(tradingsymbol)
    return quote


def order_lots() -> int | None:
    """The lots every lane alert is priced at (config/ideas.yaml option_lane.order_lots); None when unreadable."""
    from ideas.ideas.option_lane import check
    from shared.contracts.ideas_params import load_params
    try:
        return int(check.settings(load_params())["order_lots"])
    except Exception as exc:  # noqa: BLE001 - recorded with no walk; the book itself is still recorded
        log.warning("Execution cost tape: the order size (option_lane.order_lots) could not be read (%s); books are "
                    "recorded without a depth walk until it can", type(exc).__name__)
        return None


def max_quote_age() -> float | None:
    from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds
    try:
        return quote_max_age_seconds()
    except QuoteAgeNotConfigured:
        return None   # no limit configured: every book is STALE (fails closed)


def market_quiet(now: datetime) -> bool:
    import shared.session
    return shared.session.quiet_since(now) is not None


# ── one book ──

def book_of(quote: dict | None) -> tuple[dict, str]:
    """(the book in Kite's ``depth`` shape, DEPTH_5 / TOP_ONLY / NONE) of one held quote."""
    quote = quote if isinstance(quote, dict) else {}
    depth = quote.get("depth") if isinstance(quote.get("depth"), dict) else {}
    if depth_cost.levels(depth.get("buy")) or depth_cost.levels(depth.get("sell")):
        return depth, DEPTH_5
    leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
    top = {"buy": [[leg.get("bidprice"), leg.get("bidQty")]], "sell": [[leg.get("askPrice"), leg.get("askQty")]]}
    if depth_cost.levels(top["buy"]) or depth_cost.levels(top["sell"]):
        return top, TOP_ONLY
    return {}, NONE


def _prices(quote: dict, book: dict) -> tuple[float | None, float | None]:
    bids, asks = depth_cost.book_sides(book)
    leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
    bid = bids[0][0] if bids else _num(leg.get("bidprice"))
    ask = asks[0][0] if asks else _num(leg.get("askPrice"))
    return (bid if bid and bid > 0 else None), (ask if ask and ask > 0 else None)


def _walk(book: dict, side: str, quantity: float | None, tick: float | None, why_none: str) -> dict:
    if quantity is None:
        return {"status": "NO_SIZE", "reason": why_none}
    try:
        return depth_cost.walk(book, side, quantity, tick=tick)
    except ValueError as exc:
        return {"status": "NO_SIZE", "reason": str(exc)}


def _words(offset: int, row: dict, buy: dict) -> str:
    when = "At the alert" if offset == 0 else f"+{offset} s"
    if row["status"] == MISSED:
        return f"{when}: book not recorded (the sampler ran {row['lag_s']:.0f} s late)"
    if row["status"] == CLOSED:
        return f"{when}: market closed, no book"
    if row["status"] == NO_QUOTE:
        return f"{when}: no quote held for this contract"
    bid, ask = row["bid"], row["ask"]
    head = f"{when}: bid {bid:.2f}, ask {ask:.2f}" if bid and ask else f"{when}: one-sided book"
    if row["status"] == STALE:
        head += f" (quote {row['quote_age_s']:.0f} s old)" if row["quote_age_s"] is not None else " (quote time unknown)"
    if buy.get("cost_vs_mid_rs") is None:
        return head
    ticks = f", {buy['cost_vs_mid_ticks']:g} ticks a unit" if buy.get("cost_vs_mid_ticks") is not None else ""
    lots = row["lots"]
    tail = "; the known levels do not hold it" if buy.get("depth_exhausted") else ""
    return (f"{head}; buying {lots} lot{'s' if lots != 1 else ''} ({row['quantity']:g}) costs {rupees(buy['cost_vs_mid_rs'])}"
            f" over the middle{ticks}{tail}")


def sample(msg: dict, offset: int, now: datetime, *, read: Callable = read_held, lots: int | None = None,
           age_limit: float | None = None, quiet: Callable = market_quiet) -> dict:
    """The row of one sent alert at one moment (``offset`` s after its send), sampled at ``now``."""
    contract = (msg.get("evidence") or {}).get("contract") or {}
    symbol = str(contract.get("tradingsymbol") or "").upper()
    due = _aware(msg["sent_at"]) + timedelta(seconds=offset)
    lag = (now - due).total_seconds()
    tick, lot = _num(contract.get("tick_size")), _num(contract.get("lot_size"))
    row = {"alert_id": msg["alert_id"], "session": msg["session"], "idea_id": msg["idea_id"], "tradingsymbol": symbol,
           "offset_s": int(offset), "due_at": due.isoformat(), "sampled_at": now.isoformat(), "lag_s": round(lag, 3),
           "status": NO_QUOTE, "book_basis": NONE, "quote_as_of": None, "quote_age_s": None, "quote_source": None,
           "bid": None, "ask": None, "mid": None, "spread": None, "spread_ticks": None, "tick": tick, "lots": lots,
           "lot_size": lot, "quantity": None, "buy_json": "{}", "sell_json": "{}"}
    buy: dict = {}
    if lag > MAX_LAG_S:
        row["status"] = MISSED
    elif quiet(now):
        row["status"] = CLOSED
    else:
        quote = read(symbol)
        if isinstance(quote, dict):
            book, basis = book_of(quote)
            bid, ask = _prices(quote, book)
            stamp = _aware(quote.get("timestamp"))
            age = (now - stamp).total_seconds() if stamp else None
            fresh = age is not None and age_limit is not None and age <= age_limit
            quantity = lots * lot if lots and lot else None
            why = "no lot size for this contract" if lot is None else "the order size could not be read"
            buy = _walk(book, depth_cost.BUY, quantity, tick, why)
            sell = _walk(book, depth_cost.SELL, quantity, tick, why)
            mid = (bid + ask) / 2 if bid and ask else None
            row.update(status=OK if fresh else STALE, book_basis=basis, quote_as_of=stamp.isoformat() if stamp else None,
                       quote_age_s=round(age, 3) if age is not None else None, quote_source=quote.get("source"),
                       bid=bid, ask=ask, mid=round(mid, 6) if mid else None,
                       spread=round(ask - bid, 6) if mid else None,
                       spread_ticks=round((ask - bid) / tick, 4) if mid and tick else None, quantity=quantity,
                       buy_json=json.dumps(buy), sell_json=json.dumps(sell))
    row["words"] = _words(int(offset), row, buy)[:300]
    return row


# ── the writer (the background run; tests call ``sample_in`` directly with fakes and a fixed clock) ──

def _done(conn: sqlite3.Connection, session: str) -> set[tuple[str, int]]:
    return {(r[0], int(r[1])) for r in conn.execute("SELECT alert_id, offset_s FROM alert_book_tape WHERE session=?",
                                                    (session,))}


def _single_contract(msg: dict) -> bool:
    evidence = msg.get("evidence") or {}
    legs = evidence.get("legs")
    return bool(((evidence.get("contract") or {}).get("tradingsymbol"))) and not (isinstance(legs, list) and len(legs) > 1)


def sample_in(conn: sqlite3.Connection, session: str, now: datetime, *, read: Callable | None = None,
              lots: Callable | None = None, age_limit: Callable | None = None, quiet: Callable | None = None) -> dict:
    """One run over ``session``'s sent single-contract alerts: every moment that is due and not yet recorded gets its
    row. Returns counts by status plus ``pending`` (moments not yet due: the sampler keeps waking while any is).
    The readers default to this module's own (held quotes, the configured order size and quote age limit, the session)."""
    from ideas.alerts import service
    read, lots = read or read_held, lots or order_lots
    age_limit, quiet = age_limit or max_quote_age, quiet or market_quiet
    counts = {"pending": 0}
    if not has_table(conn) or not service.has_sent_messages(conn):
        return counts
    done = _done(conn, session)
    settings: dict = {}
    for msg in service.sent_messages(conn, session=session):
        if not _single_contract(msg) or _aware(msg.get("sent_at")) is None:
            continue
        sent = _aware(msg["sent_at"])
        for offset in OFFSETS_S:
            if (msg["alert_id"], offset) in done:
                continue
            if now < sent + timedelta(seconds=offset):
                counts["pending"] += 1
                continue
            if not settings:   # read once per run, and only when a moment is due
                settings.update(lots=lots(), age_limit=age_limit())
            row = sample(msg, offset, now, read=read, lots=settings["lots"], age_limit=settings["age_limit"],
                         quiet=quiet)
            conn.execute(f"INSERT OR IGNORE INTO alert_book_tape ({','.join(_COLUMNS)}) VALUES"
                         f" ({','.join('?' * len(_COLUMNS))})", tuple(row[c] for c in _COLUMNS))
            counts[row["status"]] = counts.get(row["status"], 0) + 1
            if row["status"] in (MISSED, NO_QUOTE):
                log.info("Execution cost tape: %s %s", row["tradingsymbol"], row["words"])
    return counts


def rows_of(conn: sqlite3.Connection, alert_id: str) -> list[dict]:
    """The recorded moments of one alert, in order (read only)."""
    if not has_table(conn):
        return []
    cur = conn.execute(f"SELECT {','.join(_COLUMNS)} FROM alert_book_tape WHERE alert_id=? ORDER BY offset_s",
                       (alert_id,))
    out = []
    for r in cur.fetchall():
        row = dict(zip(_COLUMNS, r))
        row["buy"], row["sell"] = json.loads(row.pop("buy_json") or "{}"), json.loads(row.pop("sell_json") or "{}")
        out.append(row)
    return out


def _pause() -> bool:
    """Wait TICK_S between runs; True when the sampler is told to stop (tests)."""
    return _STOP.wait(TICK_S)


def kick(store, *, read: Callable | None = None) -> bool:
    """Start the background sampler (never two at once) and return at once: the Desk pass never waits for a book.
    False when one is already running. The sampler runs while any moment is due and ends when none is."""
    if not _run_lock.acquire(blocking=False):
        return False
    from ideas import clock
    from ideas.clock import IST

    def run() -> None:
        try:
            while True:
                now = clock.now()
                try:
                    with store.connect() as conn:
                        counts = sample_in(conn, now.astimezone(IST).date().isoformat(), now, read=read)
                except Exception as exc:  # noqa: BLE001 - information only: the next Desk pass starts it again
                    log.warning("Execution cost tape: could not record the order book of sent alerts (%s); the next "
                                "Desk pass tries again", type(exc).__name__)
                    return
                if not counts.get("pending") or _pause():
                    return
        finally:
            _run_lock.release()
    threading.Thread(target=run, name="alert-book-tape", daemon=True).start()
    return True


__all__ = ["kick", "sample_in", "sample", "book_of", "rows_of", "OFFSETS_S"]
