"""T-3194 (owner 7 Nov 2026: "this fall to 20ema line is mostly hitting stop loss and our system keeps buzzing"): a stop of a
held position is read on a price a trader would believe, never on the last number that arrived.

What the stored data proved (volume backup of 6 Nov, personal_events and the candle store):
  * FORCEMOT 18250 CE 14:46 "Trailing stop hit 900 (traded 894.40)": the event says price_source KITE_REST_POSITIONS, read
    10 s after a stream tick at 1,057. 894.40 was the last print of 14:05-14:09 (25 quantity), every later 5-minute candle
    has volume 0 and carries it. Kite's positions last_price lagged; ``live_ticks.last_tick`` let any REST price that
    differs win over the silent tick (code review 23 Oct #2), and the stop check took it as a trade.
  * FORCEMOT 18250 CE 12:44: one stream print of 25 quantity, 985 -> 889.75; 934.25 next, then 895.45 on 75 quantity.
  * BANKNIFTY 58000 CE 6 Nov 09:15:02: 458.1 against the stop 473.2. The chain archive has the best bid through the stop
    at 09:15 (435.45) and 526.25 at 09:16: a real read, gone a minute later, so the book alone does not settle the open.

The rule (mirrored for a short: its exit side is the best ask):
  * A read on the good side of the stop clears the count. It never fires, whatever the book says.
  * In the opening wait (exits.stop_read.opening_wait_seconds after the session's open, shared.session through the Tracker)
    a read through the stop waits, unsounded, and is judged afresh when the wait ends: a real stop is late by the wait, never lost.
  * The exit side at or through the stop, fresh: the stop.
  * A trade through the stop counts once per trade time. ``confirm_prints`` trades in a row with no trade back on the good
    side: the stop. A trade older than ``stale_trade_seconds`` is no trade now (a zero-volume candle or a repeated
    packet carries it) and does not count.
  * A REST positions read through the stop while the stream's last tick of today is on the good side is checked with one
    option quote: its best bid or ask, with its age. No stream tick today at all: REST is the only price and stands.
  * Anything else through the stop is ``doubt``: "price not believable", raised once, and it keeps being read, so a real
    stop still fires on the next believable price. Never a false stop, never silence.

Pure: no I/O, no clock of its own, no market hours (the caller passes the end of the opening wait). Decision support only:
nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from shared.contracts.money import rupee_price
from trades.personal_rules import _parse
from shared.contracts.numeric import parse_number

STOP_PRICE_DOUBT = "STOP_PRICE_DOUBT"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "ideas.yaml"
TICK_SOURCES = ("KITE_WS_TICK", "KITE_WS_TICK_LAST", "KITE_WS_TICK_OLD")
REST_SOURCE = "KITE_REST_POSITIONS"
log = logging.getLogger(__name__)


def load_config(path: Path | str | None = None) -> dict | None:
    """exits.stop_read; None when missing or invalid (logged): every read through the stop then fires, as before this rule."""
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("exits") or {}).get("stop_read") or {}
    except (OSError, ValueError) as exc:
        log.warning("stop_read config unreadable (every read through a stop fires): %s", exc)
        return None
    keys = ("confirm_prints", "stale_trade_seconds", "book_max_age_seconds", "opening_wait_seconds", "quote_retry_seconds")
    cfg = {k: parse_number(raw.get(k)) for k in keys}
    if any(v is None or v < 0 for v in cfg.values()) or cfg["confirm_prints"] < 1:
        log.warning("stop_read config invalid (every read through a stop fires): %r", raw)
        return None
    return cfg


@dataclass(frozen=True)
class Read:
    hit: bool = False
    basis: str | None = None           # why the stop stands, in words for the alert
    doubt: str | None = None           # why the price is not believed, in words for the alert
    quiet: bool = False                # the opening wait: recorded in History, no sound
    ask_quote: bool = False            # one option quote would settle it
    facts: dict = field(default_factory=dict)


def _age(now: datetime, at) -> float | None:
    when = _parse(at) if isinstance(at, str) else at
    return None if when is None else max(0.0, (now - when).total_seconds())


def _age_words(seconds: float | None) -> str:
    if seconds is None:
        return "age unknown"
    return f"{seconds:.0f} s old" if seconds < 120 else f"{seconds / 60:.0f} min old"


def _exit_side(book: dict | None, sign: int, now: datetime, cfg: dict) -> tuple[float | None, float | None]:
    """(best bid of a long / best ask of a short, its age) while fresh; (None, age) otherwise."""
    if not isinstance(book, dict):
        return None, None
    price, age = parse_number(book.get("bid" if sign > 0 else "ask")), _age(now, book.get("at"))
    if price is None or price <= 0 or age is None or age > cfg["book_max_age_seconds"]:
        return None, age
    return price, age


def _book_words(price: float | None, age: float | None, sign: int) -> str:
    name = "best bid" if sign > 0 else "best ask"
    return f"no fresh {name}" if price is None else f"{name} {rupee_price(price)} ({_age_words(age)})"


def _state(pos: dict, stop: float) -> dict:
    """The count of this stop level, kept on the leg."""
    state = pos.get("stop_read")
    if not isinstance(state, dict) or parse_number(state.get("level")) != stop:
        state = {"level": stop, "prints": []}
        pos["stop_read"] = state
    return state


def clear(pos: dict) -> None:
    """A stop was recorded, or the price is back on the good side: nothing is in doubt any more."""
    pos.pop("stop_read", None)
    pos.pop("stop_doubt", None)


def judge(pos: dict, stop: float, sign: int, now: datetime, cfg: dict | None, opening_ends: datetime | None = None,
          quote: dict | None = None) -> Read:
    """The read of this leg's price against ``stop``. ``quote`` = an option quote {bid, ask, at} asked for after an
    ``ask_quote`` answer. Keeps its count on ``pos["stop_read"]``."""
    ltp = parse_number(pos.get("ltp"))
    if ltp is None:
        return Read()
    source = pos.get("price_source")
    if sign * (ltp - stop) > 0:
        if source in TICK_SOURCES:
            clear(pos)   # a trade back on the good side ends the run of trades through the stop
        return Read()
    if cfg is None:
        return Read(hit=True, basis="the price read")
    if opening_ends is not None and now < opening_ends:
        until = opening_ends.strftime("%H:%M:%S") if opening_ends.tzinfo is None else _ist_clock(opening_ends)
        return Read(quiet=True, doubt=f"{rupee_price(ltp)} at the open is through the stop {rupee_price(stop)}; read "
                                      f"again at {until}. The open's first prints are not read as a stop.",
                    facts={"basis": "OPENING_WAIT", "read_again_at": opening_ends.isoformat()})
    state = _state(pos, stop)
    bid, bid_age = _exit_side(pos.get("book"), sign, now, cfg)
    facts = {"price": ltp, "source": source, "exit_side": bid, "exit_side_age_s": bid_age}
    if source == REST_SOURCE:
        return _judge_rest(pos, stop, sign, now, cfg, state, ltp, quote, facts)
    traded_at = pos.get("price_traded_at")
    if not traded_at and not isinstance(pos.get("book"), dict):
        return Read(hit=True, basis="the stream's price (this packet has no trade time and no book)", facts=facts)
    if bid is not None and sign * (bid - stop) <= 0:
        return Read(hit=True, basis=_book_words(bid, bid_age, sign), facts=facts)
    traded_age = _age(now, traded_at)
    quantity = _print_quantity(pos)
    fresh = traded_age is not None and traded_age <= cfg["stale_trade_seconds"]
    if fresh and traded_at not in state["prints"]:
        state["prints"] = [*state["prints"], traded_at]
    facts.update(prints=len(state["prints"]), traded_age_s=traded_age, print_quantity=quantity)
    if fresh and len(state["prints"]) >= cfg["confirm_prints"]:
        return Read(hit=True, basis=f"{len(state['prints'])} trades in a row through it", facts=facts)
    book = _book_words(bid, bid_age, sign)
    if not fresh:
        return Read(doubt=f"the last trade {rupee_price(ltp)} is {_age_words(traded_age)} and through the stop "
                          f"{rupee_price(stop)}; {book}. An old price is not read as a stop.", facts=facts)
    size = f" on {quantity:g} quantity" if quantity else ""
    return Read(doubt=f"one trade at {rupee_price(ltp)}{size} is through the stop {rupee_price(stop)}; {book}. Not read as "
                      "a stop yet: a second trade through it, or the best price through it, is the stop.", facts=facts)


def _judge_rest(pos: dict, stop: float, sign: int, now: datetime, cfg: dict, state: dict, ltp: float, quote: dict | None,
                facts: dict) -> Read:
    tick = pos.get("last_tick") if isinstance(pos.get("last_tick"), dict) else None
    tick_ltp = parse_number((tick or {}).get("ltp"))
    if tick_ltp is None:
        return Read(hit=True, basis="Kite's positions read (no stream trade today to compare)", facts=facts)
    if sign * (tick_ltp - stop) <= 0:
        return Read(hit=True, basis="Kite's positions read and the stream's last trade", facts=facts)
    tick_age = _age(now, tick.get("traded") or tick.get("at"))
    facts.update(last_trade=tick_ltp, last_trade_age_s=tick_age)
    bid, bid_age = _exit_side(quote, sign, now, cfg)
    if bid is not None:
        facts.update(exit_side=bid, exit_side_age_s=bid_age)
        if sign * (bid - stop) <= 0:
            return Read(hit=True, basis=f"a Kite quote: {_book_words(bid, bid_age, sign)}", facts=facts)
    asked = _age(now, state.get("quote_asked_at"))
    ask = quote is None and (asked is None or asked >= cfg["quote_retry_seconds"])
    if ask:
        state["quote_asked_at"] = now.isoformat()
    return Read(ask_quote=ask, doubt=f"Kite's positions read says {rupee_price(ltp)}, through the stop {rupee_price(stop)}, "
                                     f"but the last stream trade was {rupee_price(tick_ltp)} ({_age_words(tick_age)}); "
                                     f"{_book_words(bid, bid_age, sign)}. A lagging read is not read as a stop.",
                facts=facts)


def _print_quantity(pos: dict) -> float | None:
    book = pos.get("book") if isinstance(pos.get("book"), dict) else {}
    now, before = parse_number(book.get("volume")), parse_number(book.get("previous_volume"))
    return now - before if now is not None and before is not None and now > before else None


def _ist_clock(at: datetime) -> str:
    from shared.contracts.session_date import IST
    return at.astimezone(IST).strftime("%H:%M:%S")


def opening_end(opened: datetime | None, cfg: dict | None) -> datetime | None:
    """The end of the opening wait from the session's open (the Tracker's one answer, shared.session); None: no wait."""
    if opened is None or cfg is None or not cfg["opening_wait_seconds"]:
        return None
    return opened + timedelta(seconds=cfg["opening_wait_seconds"])


def quote_body(body) -> dict | None:
    """{bid, ask, at} of a market-data option-quote body (one Kite /quote, the chain leg's field names); None when it has
    no time or no leg, so an unreadable answer is never taken for a book."""
    if not isinstance(body, dict) or not isinstance(body.get("leg"), dict) or not isinstance(body.get("timestamp"), str):
        return None
    return {"bid": parse_number(body["leg"].get("bidprice")), "ask": parse_number(body["leg"].get("askPrice")), "at": body["timestamp"]}
