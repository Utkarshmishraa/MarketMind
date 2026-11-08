"""The Trades view's short lines (owner 9 Nov 2026, Trades rebuild round 2: more information in fewer words): the GIFT
NIFTY read of the next open, each open position's keep-the-gains line and its latest alert. Each is a few figures and
one word, with its sentence for the ? only; every figure is the tracker's (the at-open estimate of market-data, the
verdict of personal_rules, the recorded events). Pure functions over the positions body; never advice to place an
order, never a block (D-006)."""
from __future__ import annotations

from typing import Any

from trades.personal_rules import _num

GIFT_WORDS = {"UP": "up", "DOWN": "down", "FLAT": "flat"}
# the events that are an alert on your own trade (trades.personal_trades ALERT_CLASS and the pullback reads)
ALERT_TYPES = frozenset({"STOP_NEAR", "STOP_HIT", "TRAILING_STOP_HIT", "PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED", "WATCH_LOST",
                         "MIA_STOP_REACHED", "STOP_PRICE_DOUBT", "PULLBACK_READ", "PULLBACK_HOLDING", "PULLBACK_FAILING",
                         "PULLBACK_UNCLEAR", "TARGETS_EXTENDED", "PLAN_RESTARTED", "POSITION_ADDED"})
LEAD = "Your position (personal trade)"


def gift(positions: dict) -> dict:
    """The book's GIFT NIFTY line: the GIFT price, the implied open's gap and its time, and the read of the next open
    (up / down / flat), or "not available" with the reason. Research estimate, advisory only."""
    block = positions.get("at_open") or {}
    book = block.get("gift_read") or {}
    price, gap = _num(block.get("gift_ltp")), _num(block.get("implied_gap_pct"))
    if block.get("status") != "OK" or gap is None:
        return {"state": "ok", "price": price, "gap_pct": None, "at": block.get("gift_at") or block.get("read_at"),
                "word": "not available",
                "help": block.get("reason") or book.get("reason") or "No GIFT NIFTY estimate of the next open yet."}
    return {"state": "ok", "price": price, "gap_pct": round(gap, 2), "at": block.get("gift_at") or block.get("read_at"),
            "word": GIFT_WORDS.get(book.get("side"), "read") if book.get("state") == "READ" else "estimate",
            "help": block.get("line") or "NIFTY's next open as GIFT NIFTY implies it. A research estimate, advisory only."}


def gift_leg(item: dict) -> dict | None:
    """One leg's GIFT read in a word: with / against / no lean (the sentence for the ?)."""
    read = item.get("gift_read") or {}
    effect = read.get("effect")
    if not effect or effect == "NOT_AVAILABLE":
        return None
    return {"word": {"WITH": "with", "AGAINST": "against", "NO_LEAN": "no lean"}.get(effect, "read"), "help": read.get("words")}


def keep(item: dict) -> dict | None:
    """Keep the gains: the stop the rules would move to and what it locks (``verdict.advised_stop``), or that the stop
    in force already locks a gain, or to book part at the target reached. None when there is nothing to keep."""
    verdict = item.get("verdict") or {}
    entry, qty = _num(item.get("avg_price")), _num(item.get("quantity"))
    sign = -1 if str(item.get("side") or "").upper() == "SELL" else 1

    def locks(stop: float | None) -> float | None:
        return None if stop is None or entry is None or qty is None else round(sign * (stop - entry) * abs(qty), 2)
    advised = _num(verdict.get("advised_stop"))
    if advised is not None:
        return {"word": "trail", "stop": advised, "locks": locks(advised), "help": verdict.get("headline")}
    if verdict.get("action") == "BOOK":
        return {"word": "book part", "stop": None, "locks": None, "help": verdict.get("headline")}
    stop = _num((item.get("risk_now") or {}).get("stop"))
    held = locks(stop)
    if held is not None and held > 0:
        return {"word": "locked", "stop": stop, "locks": held, "help": "The stop in force is past your entry: this is kept if it fills."}
    return None


def latest_alert(item: dict) -> dict | None:
    """The newest alert recorded on this position (stop near or hit, plan exit, pullback read, ...), its time and words."""
    events = [e for e in item.get("events") or [] if isinstance(e, dict) and e.get("type") in ALERT_TYPES
              or (isinstance(e, dict) and str(e.get("type") or "").startswith("TARGET_") and str(e.get("type")).endswith("_HIT"))]
    if not events:
        return None
    e = max(events, key=lambda x: str(x.get("at") or ""))
    words: Any = e.get("summary") or e.get("message") or ""
    if isinstance(words, str) and words.startswith(LEAD):
        words = words.split(". ", 1)[-1]
    return {"type": e.get("type"), "at": e.get("at"), "help": words or None}
