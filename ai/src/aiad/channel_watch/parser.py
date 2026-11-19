"""The channel's message classification (ported from the R-117 audit's kinds) and the one record per trade life.

A post is one of: an IDEA (a contract with at least an entry, a target or a stop), a WATCHLIST (contracts the channel is
watching, posted minutes before an idea), an UPDATE of a trade (entry activated, target hit, stop moved, stop hit,
partial booking, profit booked, exit with or without a price, exit at cost, invalidated, hold, wait), OTHER (outlooks,
reports, polls, notices: known chatter that is not a trade) or UNKNOWN. UNKNOWN is kept raw and flagged, never guessed.

The grammar is keyword based and conservative. It was written from the audit's structured fields (R-117 trades.json: the
audit store holds no message text), so the first real day must be recorded and its unknown share read before trusting
it: a format this grammar does not know is stored raw and counted, not forced into a kind.

One TRADE record per idea, with its whole life (audit field names): events, target hits, partial bookings, stop updates
and the outcome name the audit used. An update is linked to its trade by the message it replies to, else by the contract
it names, else by the single open trade of the underlying it names; an update that links to nothing stays unlinked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aiad.channel_watch.contracts import Contract, Parsed, Post

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_MON = "(?:" + "|".join(MONTHS) + ")"
_NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"
_NOT_UNDERLYING = {"BUY", "SELL", "ABOVE", "BELOW", "NEW", "OPTIONS", "OPTION", "TRADE", "IDEA", "POSTED", "ON", "LIQUIDE", "APP",
                   "WATCHLIST", "WATCH", "LIST", "FOR", "THE", "AND", "CE", "PE", "FUT", "CALL", "PUT", "AT", "NEAR", "ENTRY",
                   "TARGET", "TARGETS", "SL", "STOP", "LOSS", "EXIT", "BOOK", "HOLD", "TODAY", "CMP", "ALERT", "RS", "INR"}
_SIDES = {"CE": "CE", "CALL": "CE", "PE": "PE", "PUT": "PE"}

_OPTION = re.compile(rf"\b(?P<und>[A-Z][A-Z0-9&\-]{{1,19}})\s+(?:(?P<mon1>{_MON})\s+)?(?P<strike>{_NUM})\s*(?P<side>CE|PE|CALL|PUT)\b"
                     rf"(?:\s+(?P<mon2>{_MON})\b)?")
_FUTURE = re.compile(rf"\b(?P<und>[A-Z][A-Z0-9&\-]{{1,19}})\s+(?:(?P<mon>{_MON})\s+)?FUT(?:URES?)?\b")
_EXPIRY_DAY = re.compile(rf"\b(?P<day>\d{{1,2}})\s*(?:ST|ND|RD|TH)?\s*(?P<mon>{_MON})\b")
_ACTION = re.compile(r"\b(BUY|SELL)\b")
_ENTRY = re.compile(rf"(?P<how>@|\bAT\b|\bABOVE\b|\bBELOW\b|\bNEAR\b|\bCMP\b|\bENTRY\b|\bONLY ABOVE\b)\s*[:\-]?\s*(?:RS\.?|INR|₹)?\s*(?P<p>{_NUM})")
_TARGETS = re.compile(rf"\b(?:TARGETS?|TGTS?|TGT|TP)\s*[:\-]?\s*(?P<l>{_NUM}(?:\s*(?:/|,|-|&|AND|\|)\s*{_NUM})*)")
_TARGET_N = re.compile(rf"\bT(?P<n>[1-5])\s*[:\-]?\s*(?P<p>{_NUM})")
_STOP = re.compile(rf"\b(?:STOP\s*LOSS|STOPLOSS|SL)\s*[:\-]?\s*(?:RS\.?|INR|₹)?\s*(?P<p>{_NUM})")
_WATCHLIST = re.compile(r"\bWATCH\s*LIST\b|\bWATCHLIST\b|\bON\s+WATCH\b|\bWATCHING\b")
_STOP_TO = re.compile(rf"\b(?:SL|STOP\s*LOSS|STOPLOSS)\s*(?:TO|NOW|MOVED\s+TO|TRAIL(?:ED)?\s+TO|REVISED\s+TO|AT)\s*[:\-]?\s*"
                      rf"(?P<to>COST|ENTRY|NO\s+LOSS|{_NUM})")
_STOP_HIT = re.compile(r"\b(?:SL|STOP\s*LOSS|STOPLOSS)\s*(?:HIT|TRIGGERED|TRIGGER)\b")
_TARGET_HIT = re.compile(r"\b(?:TARGET|TGT|T)\s*(?P<n>[1-5])?\s*(?:HIT|ACHIEVED|DONE|REACHED|COMPLETE[D]?)\b")
_TARGET_HIT2 = re.compile(r"\b(?:HIT|ACHIEVED|DONE|REACHED)\s+(?:TARGET|TGT)\s*(?P<n>[1-5])?\b")
_BOOK_PARTIAL = re.compile(r"\bBOOK(?:ED)?\s+(?:SOME|PARTIAL|PART|HALF|50\s*%|25\s*%|75\s*%)|\bPARTIAL\s+(?:PROFIT\s+)?BOOK")
_BOOK_PROFIT = re.compile(r"\bBOOK(?:ED)?\s+(?:FULL\s+|ALL\s+|REMAINING\s+|THE\s+)?PROFITS?\b|\bPROFITS?\s+BOOK(?:ED)?\b")
_EXIT_COST = re.compile(r"\bEXIT(?:ED)?\s+(?:AT\s+|@\s*|ON\s+)?(?:COST|ENTRY)\b|\bCOST\s*(?:TO|2)\s*COST\b|\bNO\s+LOSS\s+EXIT\b")
_EXIT_PRICE = re.compile(rf"\bEXIT(?:ED)?\s*(?:AT|@|NEAR|ABOVE|BELOW)\s*[:\-]?\s*(?:RS\.?|INR|₹)?\s*(?P<p>{_NUM})")
_EXIT_ALERT = re.compile(r"\bEXIT\s+ALERT\b")
_EXIT_PLAIN = re.compile(r"\bEXIT\b")
_INVALID = re.compile(r"\bINVALID(?:ATED)?\b|\bSETUP\s+(?:FAILED|INVALID)\b|\bNOT\s+TRIGGERED\b|\bCANCEL(?:L?ED)?\b")
_HOLD = re.compile(r"\bHOLD\b")
_WAIT = re.compile(r"\bWAIT\b")
_ENTRY_DONE = re.compile(r"\b(?:ENTRY\s+)?(?:ACTIVATED|TRIGGERED)\b|\bENTRY\s+DONE\b")
_PRICE_IN_UPDATE = re.compile(rf"(?:@|\bAT\b|\bNOW\b|\bLTP\b|\bPRICE\b)\s*[:\-]?\s*(?:RS\.?|INR|₹)?\s*(?P<p>{_NUM})")
# chatter that is known not to be a trade (the audit's other kinds): never "unknown"
_OTHER = re.compile(r"\bOUTLOOK\b|\bPRE[\s\-]?MARKET\b|\bPOST[\s\-]?MARKET\b|\bPOLL\b|\bBAN\s+LIST\b|\bWEBINAR\b|\bLIVE\s+SESSION\b|"
                    r"\bSUBSCRIBE\b|\bDOWNLOAD\b|\bGOOD\s+MORNING\b|\bPERFORMANCE\b|\bCHART\b|\bPRICING\b|\bJOIN\b|\bHAPPY\b")


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _contracts(upper: str) -> list[Contract]:
    out: list[Contract] = []
    for m in _OPTION.finditer(upper):
        und = m.group("und")
        if und in _NOT_UNDERLYING or und in MONTHS:
            continue
        mon = m.group("mon1") or m.group("mon2")
        span = upper[max(0, m.start() - 12): m.end() + 14]
        day = None
        for dm in _EXPIRY_DAY.finditer(span):
            if mon is None or dm.group("mon") == mon:
                mon, day = dm.group("mon"), int(dm.group("day"))
                break
        out.append(Contract(und, _SIDES[m.group("side")], _num(m.group("strike")), mon, day))
    if out:
        return out
    for m in _FUTURE.finditer(upper):
        und = m.group("und")
        if und in _NOT_UNDERLYING or und in MONTHS:
            continue
        out.append(Contract(und, "FUT", None, m.group("mon"), None))
    return out


def _entry(upper: str, after: int) -> tuple[str | None, float | None]:
    m = _ENTRY.search(upper, after)
    if m is None:
        return None, None
    how = m.group("how")
    kind = "trigger_above" if how in ("ABOVE", "ONLY ABOVE") else "trigger_below" if how == "BELOW" else "at_price"
    return kind, _num(m.group("p"))


def _targets(upper: str) -> list[float]:
    found = _TARGETS.search(upper)
    if found:
        return [_num(n) for n in re.findall(_NUM, found.group("l"))]
    numbered = {int(m.group("n")): _num(m.group("p")) for m in _TARGET_N.finditer(upper)}
    return [numbered[k] for k in sorted(numbered)]


def _update_kinds(upper: str) -> tuple[list[str], dict[str, Any]]:
    kinds: list[str] = []
    extra: dict[str, Any] = {}
    hit = _TARGET_HIT.search(upper) or _TARGET_HIT2.search(upper)
    if hit:
        n = int(hit.group("n")) if hit.group("n") else None
        kinds.append(f"target{n}" if n else "target")
        extra["target_n"] = n
    if _STOP_HIT.search(upper):
        kinds.append("sl_hit")
    to = _STOP_TO.search(upper)
    if to:
        kinds.append("sl_update")
        raw = to.group("to")
        extra["stop_to"] = "cost" if raw.split()[0] in ("COST", "ENTRY", "NO") else _num(raw)
    if _BOOK_PARTIAL.search(upper):
        kinds.append("book_partial")
    elif _BOOK_PROFIT.search(upper):
        kinds.append("book_profit")
    if _EXIT_COST.search(upper):
        kinds.append("exit_cost")
    else:
        priced = _EXIT_PRICE.search(upper)
        if priced:
            kinds += ["book_final", "exit_price"]
            extra["exit_price"] = _num(priced.group("p"))
        elif _EXIT_ALERT.search(upper):
            kinds.append("exit_alert")
        elif _EXIT_PLAIN.search(upper):
            kinds += ["book_final", "exit_plain"]
    if _INVALID.search(upper):
        kinds.append("invalid")
    if _ENTRY_DONE.search(upper):
        kinds.append("entry")
    if _HOLD.search(upper):
        kinds.append("hold")
    if _WAIT.search(upper):
        kinds.append("wait")
    return kinds, extra


def parse(text: str) -> Parsed:
    """Classify one message. Pure: same text, same answer."""
    raw = (text or "").strip()
    if not raw:
        return Parsed("other", flags=["empty"])
    upper = raw.upper()
    contracts = _contracts(upper)
    action = _ACTION.search(upper)
    if _WATCHLIST.search(upper) and contracts:
        return Parsed("watchlist", contracts=contracts)
    targets, stop_found = _targets(upper), _STOP.search(upper)
    if contracts and (action or (targets and stop_found)):
        first = contracts[0]
        # the entry, targets and stop are read from the text AFTER the contract, so a stop named in an earlier line of a
        # many-contract post does not leak into this one; a post of several contracts keeps its first (flagged)
        start = _OPTION.search(upper) or _FUTURE.search(upper)
        entry_type, entry = _entry(upper, start.end() if start else 0)
        stop = _num(stop_found.group("p")) if stop_found else None
        flags = []
        if action is None:
            flags.append("no BUY or SELL word: the direction is not stated")
        if len(contracts) > 1:
            flags.append("several contracts in one post: the first is used")
        if first.side == "FUT":
            flags.append("future: no option evidence")
        if entry is None and not targets and stop is None:
            flags.append("incomplete: no entry, target or stop read")
        elif entry is None:
            flags.append("no entry price read")
        return Parsed("idea", contract=first, contracts=contracts, action=action.group(1) if action else None, entry_type=entry_type, entry=entry,
                      targets=targets, stop=stop, flags=flags)
    kinds, extra = _update_kinds(upper)
    if kinds:
        price = extra.get("exit_price")
        if price is None:
            p = _PRICE_IN_UPDATE.search(upper)
            price = _num(p.group("p")) if p else None
        return Parsed("update", contract=contracts[0] if contracts else None, contracts=contracts, event_kinds=kinds,
                      price=price, stop_to=extra.get("stop_to"), target_n=extra.get("target_n"))
    if _OTHER.search(upper):
        return Parsed("other")
    return Parsed("unknown", flags=["format not recognised: kept raw"])


# ---- one record per trade life --------------------------------------------------------------------------------

CLOSING = {"book_final", "book_profit", "exit_cost", "sl_hit", "invalid"}


@dataclass
class Trade:
    """One idea with its whole life (the audit's trade record, same field names where they exist)."""
    trade_id: str
    idea_post_id: str
    idea_time: datetime
    contract: Contract
    action: str | None
    entry_type: str | None
    entry: float | None
    targets: list[float]
    stop: float | None
    watch_time: datetime | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    target_hits: list[dict[str, Any]] = field(default_factory=list)
    partials: list[dict[str, Any]] = field(default_factory=list)
    stop_updates: list[dict[str, Any]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    closed: bool = False
    close_time: datetime | None = None
    close_price: float | None = None

    @property
    def outcome(self) -> str:
        """The audit's outcome names (R-117): how the channel itself says the trade ended."""
        kinds = {k for e in self.events for k in e["kinds"]}
        if "invalid" in kinds:
            return "invalidated"
        if "sl_hit" in kinds:
            return "stop hit"
        if "exit_cost" in kinds:
            return "partial then cost exit" if self.partials else "cost exit"
        if "exit_price" in kinds:
            return "exit at price"
        if "exit_plain" in kinds:
            return "exit without price"
        if "exit_alert" in kinds:
            return "exit alert (no price)"
        if "book_final" in kinds or "book_profit" in kinds:
            return "book profit"
        if self.target_hits:
            return f"target {max(h['n'] or 1 for h in self.target_hits)}"
        if self.partials:
            return "partial only"
        return "no closing post"

    @property
    def priced(self) -> bool:
        """True when the entry is a premium the channel gave as a price (a trigger on the underlying is not)."""
        return self.entry_type == "at_price" and self.entry is not None and self.entry > 0

    @property
    def claimed_first_booking(self) -> float | None:
        """The first price at which the channel said it booked or hit a target."""
        for e in self.events:
            if e["price"] is not None and {"book_partial", "target", "target1", "target2", "target3"} & set(e["kinds"]):
                return e["price"]
        return None

    @property
    def claimed_points_final(self) -> float | None:
        """Their closing price minus their entry, when both are priced (cost exit = 0)."""
        if not self.priced:
            return None
        if "cost exit" in self.outcome:
            return 0.0
        return round(self.close_price - self.entry, 2) if self.close_price is not None else None

    def to_dict(self) -> dict[str, Any]:
        """A JSON-safe copy (what the store keeps and the card reads)."""
        iso = lambda d: d.isoformat(timespec="seconds") if d else None  # noqa: E731
        return {"trade_id": self.trade_id, "idea_post_id": self.idea_post_id, "idea_time": iso(self.idea_time),
                "contract": self.contract.to_dict(), "action": self.action, "entry_type": self.entry_type, "entry": self.entry,
                "targets": self.targets, "stop": self.stop, "watch_time": iso(self.watch_time), "events": self.events,
                "target_hits": self.target_hits, "partials": self.partials, "stop_updates": self.stop_updates, "flags": self.flags,
                "closed": self.closed, "close_time": iso(self.close_time), "close_price": self.close_price,
                "outcome": self.outcome, "claimed_first_booking": self.claimed_first_booking,
                "claimed_points_final": self.claimed_points_final}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Trade":
        """Rebuild a trade from ``to_dict`` (the store reloads the open ones when the watcher starts)."""
        c = raw["contract"]
        day = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
        return cls(raw["trade_id"], raw["idea_post_id"], datetime.fromisoformat(raw["idea_time"]),
                   Contract(c["underlying"], c["side"], c.get("strike"), c.get("month"), c.get("expiry_day")), raw["action"],
                   raw.get("entry_type"), raw.get("entry"), list(raw.get("targets") or []), raw.get("stop"),
                   day(raw.get("watch_time")), list(raw.get("events") or []), list(raw.get("target_hits") or []),
                   list(raw.get("partials") or []), list(raw.get("stop_updates") or []), list(raw.get("flags") or []),
                   bool(raw.get("closed")), day(raw.get("close_time")), raw.get("close_price"))


@dataclass
class Applied:
    """What applying one post did: the post's kind, the trade it touched (None for chatter) and how an update was linked."""
    kind: str
    trade: Trade | None = None
    linked_by: str | None = None
    unlinked: bool = False
    flags: list[str] = field(default_factory=list)


class TradeBook:
    """The trades of the watch, in memory, fed one post at a time. The store persists each trade after every change."""

    WATCH_BEFORE_MINUTES = 60   # a watchlist older than this does not count as the idea's watchlist

    def __init__(self, trades: list[Trade] | None = None) -> None:
        self.trades: dict[str, Trade] = {t.trade_id: t for t in trades or []}
        self._post_trade: dict[str, str] = {t.idea_post_id: t.trade_id for t in trades or []}
        self._watch: list[tuple[datetime, set[tuple[str, float | None, str]]]] = []

    def open_trades(self) -> list[Trade]:
        """Trades that have not ended, newest first."""
        return sorted((t for t in self.trades.values() if not t.closed), key=lambda t: t.idea_time, reverse=True)

    def _find(self, post: Post, parsed: Parsed) -> tuple[Trade | None, str | None]:
        if post.reply_to and post.reply_to in self._post_trade:
            return self.trades[self._post_trade[post.reply_to]], "reply"
        open_ = self.open_trades()
        if parsed.contract is not None:
            for t in open_:
                if t.contract.key() == parsed.contract.key():
                    return t, "contract"
            same = [t for t in open_ if t.contract.underlying == parsed.contract.underlying]
            if len(same) == 1:
                return same[0], "underlying"
        words = set(re.findall(r"[A-Z][A-Z0-9&\-]{1,19}", post.text.upper()))
        named = [t for t in open_ if t.contract.underlying in words]
        if len(named) == 1:
            return named[0], "name"
        return None, None

    def apply(self, post: Post, parsed: Parsed | None = None) -> Applied:
        """Apply one post: a watchlist is remembered, an idea opens a trade, an update joins its trade's life."""
        parsed = parsed or parse(post.text)
        if parsed.kind == "watchlist":
            self._watch.append((post.at, {c.key() for c in parsed.contracts}))
            return Applied("watchlist")
        if parsed.kind == "idea":
            return self._open(post, parsed)
        if parsed.kind == "update":
            return self._join(post, parsed)
        return Applied(parsed.kind, flags=list(parsed.flags))

    def _open(self, post: Post, parsed: Parsed) -> Applied:
        trade_id = f"C{post.at.strftime('%Y%m%d')}-{post.post_id}"
        if trade_id in self.trades:
            return Applied("idea", self.trades[trade_id], flags=["post already applied"])
        watched = [at for at, keys in self._watch if parsed.contract.key() in keys
                   and 0 <= (post.at - at).total_seconds() <= self.WATCH_BEFORE_MINUTES * 60]
        trade = Trade(trade_id, post.post_id, post.at, parsed.contract, parsed.action, parsed.entry_type, parsed.entry,
                      parsed.targets, parsed.stop, max(watched) if watched else None, flags=list(parsed.flags))
        if parsed.entry_type in ("trigger_above", "trigger_below"):
            trade.flags.append("the entry is a trigger level, not a premium price")
        self.trades[trade_id] = trade
        self._post_trade[post.post_id] = trade_id
        return Applied("idea", trade, flags=list(trade.flags))

    def _join(self, post: Post, parsed: Parsed) -> Applied:
        trade, how = self._find(post, parsed)
        if trade is None:
            return Applied("update", unlinked=True, flags=["update not linked to any trade"])
        kinds = list(parsed.event_kinds)
        event: dict[str, Any] = {"time": post.at.isoformat(timespec="seconds"), "kinds": kinds, "price": parsed.price,
                                 "post_id": post.post_id}
        if parsed.stop_to is not None:
            event["stop_to"] = parsed.stop_to
        if parsed.target_n is not None:
            event["target_n"] = parsed.target_n
        trade.events.append(event)
        self._post_trade[post.post_id] = trade.trade_id
        _absorb(trade, event)
        return Applied("update", trade, linked_by=how)

    def edit(self, post: Post, parsed: Parsed | None = None) -> Applied | None:
        """The channel edited a post we already applied: its trade follows the new text (an idea's levels, an update's event). None when
        the post is not part of any trade (a watchlist, chatter, an unlinked update): the caller then only keeps the new text."""
        parsed = parsed or parse(post.text)
        trade = self.trades.get(self._post_trade.get(post.post_id, ""))
        if trade is None:
            return None
        if post.post_id == trade.idea_post_id:
            if parsed.kind != "idea":
                if "edited: the post no longer reads as an idea" not in trade.flags:
                    trade.flags.append("edited: the post no longer reads as an idea")
                return Applied("idea", trade, flags=list(trade.flags))
            trade.contract, trade.action = parsed.contract, parsed.action
            trade.entry_type, trade.entry, trade.targets, trade.stop = parsed.entry_type, parsed.entry, parsed.targets, parsed.stop
            trade.flags = list(parsed.flags) + (["the entry is a trigger level, not a premium price"] if parsed.entry_type in ("trigger_above", "trigger_below") else [])
            trade.flags.append("edited by the channel")
            return Applied("idea", trade, flags=list(trade.flags))
        event = next((e for e in trade.events if e.get("post_id") == post.post_id), None)
        if event is None or parsed.kind != "update":
            return Applied("update", trade, flags=["edited: the post no longer reads as an update"] if event else [])
        event["kinds"], event["price"] = list(parsed.event_kinds), parsed.price
        event.pop("stop_to", None)
        if parsed.stop_to is not None:
            event["stop_to"] = parsed.stop_to
        event["target_n"] = parsed.target_n
        _rebuild(trade)
        return Applied("update", trade, flags=["edited by the channel"])


def _absorb(trade: Trade, event: dict[str, Any]) -> None:
    """Fold one event into the trade's derived lists (target hits, partial bookings, stop updates, the close)."""
    kinds = event["kinds"]
    at = datetime.fromisoformat(event["time"])
    if any(k.startswith("target") for k in kinds):
        n = event.get("target_n") or next((int(k[6:]) for k in kinds if re.fullmatch(r"target\d", k)), None) or 1
        trade.target_hits.append({"n": n, "time": event["time"], "price": event["price"]})
    if "book_partial" in kinds:
        trade.partials.append({"time": event["time"], "price": event["price"]})
    if "sl_update" in kinds:
        trade.stop_updates.append({"time": event["time"], "to": event.get("stop_to")})
    if CLOSING & set(kinds) and not trade.closed:
        trade.closed, trade.close_time, trade.close_price = True, at, event["price"]


def _rebuild(trade: Trade) -> None:
    """Recompute the derived lists from the events (after one event was edited)."""
    trade.target_hits, trade.partials, trade.stop_updates = [], [], []
    trade.closed, trade.close_time, trade.close_price = False, None, None
    for event in trade.events:
        _absorb(trade, event)
