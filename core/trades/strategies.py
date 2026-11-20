"""T-3525 (owner 14 Nov 2026, multi-leg strategy platform, Phase 0): the strategy store of the trades service.

A strategy is one parent (strategy_instances) with its legs (strategy_legs) and its life (strategy_events), in the
Tracker database (migration 14). A leg REFERENCES what it is (a personal_positions row, an idea, a paper row); the fills
stay in the leg they belong to and are never copied. The vocabulary and the one combination rule are
shared.contracts.strategy_legs. A leg is in at most one strategy: the code refuses it and the table's UNIQUE leg_key
refuses it again.

What a read serves (``StrategyBook.view``):
  * the confirmed strategies (stored), each with its legs' P&L added once (combine) and its legs' state;
  * every open personal leg in no confirmed strategy as its one-leg strategy (IMPLICIT, derived on read, never stored,
    so there is nothing to migrate and nothing to repeat);
  * SUGGESTED groupings for the owner to confirm: open legs of one account and underlying opened within
    SUGGEST_WINDOW_MINUTES, and every protective hedge trades.hedges finds (its monitoring is unchanged).
A strategy's figure is a view of its legs: no day total adds it beside them. Decision support only: nothing here
places, modifies or cancels an order.

Phase 2 (T-3527, owner 14 Nov 2026):
  * ideas and paper strategies write through the same store (``confirm`` with source IDEA / PAPER): their legs are
    stated in full and checked like a personal leg (side, right and strike, one underlying, one strategy per leg); the
    entry price, quantity and underlying are kept on the leg row because trades holds no fill of them (migration 15);
  * each stored strategy's life is written from its legs (``settle``, once per type, idempotent): CLOSED when every leg
    closed before the last expiry instant, EXPIRED once that instant passed (shared.session.option_expiry_at), SETTLED
    once expired and every leg reads closed in the tracker;
  * the owner may ``dissolve`` a stored strategy: a DISSOLVED event keeps its legs, the legs are free again.
The payoff, mark, stress and margin read is trades/strategy_workbench.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, HTTPException

import shared.session
from shared.contracts import strategy_legs as sl
from shared.contracts.kite_names import option_is_index
from shared.session import SYSTEM_CLOCK
from trades import hedges
from trades.at_open import underlying_name
from shared.contracts.numeric import parse_number

# How close in time two legs on one underlying must open for the read to SUGGEST them as one strategy (the owner
# confirms; nothing is grouped without that). A house value, no exchange source: settings_registry.yaml code_constants.
SUGGEST_WINDOW_MINUTES = 15
PERSONAL = "PERSONAL_LEG"
LEGS_STATE_BASIS = "each leg's own status in the tracker"
FIGURES_BASIS = "each leg's stored realised (+ realised in earlier sessions) and open P&L at its last read"
STATED_REASON = "an idea or paper leg has no fill in the tracker: its P&L is the modelled mark, not a booked figure"

# Migration 14 of the Tracker chain (trades.migrations). leg_key = "<ref kind>:<ref id>" is UNIQUE: a leg in one
# strategy only. Marks, Greeks, margin snapshots and research runs are later phases (sl.LATER_PHASES): no table yet.
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS strategy_instances (strategy_id TEXT PRIMARY KEY, "
    "source TEXT NOT NULL CHECK (source IN ('IDEA','PERSONAL','PAPER')), source_ref TEXT, thesis TEXT, "
    "underlying TEXT, direction TEXT CHECK (direction IS NULL OR direction IN ('BULLISH','BEARISH','NEUTRAL')), "
    "horizon TEXT, family TEXT, status TEXT NOT NULL, account_id TEXT, origin TEXT NOT NULL, "
    "suggestion_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS strategy_legs (leg_key TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, "
    "ref_kind TEXT NOT NULL CHECK (ref_kind IN ('PERSONAL_LEG','IDEA','PAPER')), leg_ref TEXT NOT NULL, "
    "transaction_side TEXT NOT NULL CHECK (transaction_side IN ('BUY','SELL')), "
    "position_effect TEXT NOT NULL CHECK (position_effect IN ('OPEN','CLOSE')), "
    "instrument_type TEXT NOT NULL CHECK (instrument_type IN ('EQUITY','FUTURE','OPTION')), "
    "option_right TEXT CHECK (option_right IS NULL OR option_right IN ('CE','PE')), role TEXT NOT NULL, "
    "quantity_ratio INTEGER, lot_size REAL, expiry TEXT, strike REAL, exchange TEXT, tradingsymbol TEXT, "
    "instrument_token TEXT, seq INTEGER NOT NULL, added_at TEXT NOT NULL, "
    "CHECK ((instrument_type = 'OPTION') = (option_right IS NOT NULL AND strike IS NOT NULL)))",
    "CREATE INDEX IF NOT EXISTS idx_strategy_legs_strategy ON strategy_legs(strategy_id, seq)",
    "CREATE TABLE IF NOT EXISTS strategy_events (event_id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, "
    "type TEXT NOT NULL CHECK (type IN ('PROPOSED','QUALIFIED','PAPER','ENTERED','ADJUSTED','CLOSED','EXPIRED',"
    "'SETTLED')), at TEXT NOT NULL, detail TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_strategy_events_strategy ON strategy_events(strategy_id, at)",
)

# Migration 15 (T-3527): an idea's or paper strategy's legs keep their stated quantity, entry price and underlying
# (trades holds no fill of them; a personal leg's stay in its personal_positions row and these columns stay NULL), and a
# strategy can be DISSOLVED by the owner (SQLite cannot widen a CHECK in place: the events table is rebuilt, rows kept).
DISSOLVED = "DISSOLVED"
EVENT_TYPES = sl.EVENTS + (DISSOLVED,)
SCHEMA_V15 = (
    "ALTER TABLE strategy_legs ADD COLUMN quantity REAL",
    "ALTER TABLE strategy_legs ADD COLUMN entry_price REAL",
    "ALTER TABLE strategy_legs ADD COLUMN underlying TEXT",
    "CREATE TABLE strategy_events_v15 (event_id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, "
    f"type TEXT NOT NULL CHECK (type IN ({','.join(repr(t) for t in EVENT_TYPES)})), at TEXT NOT NULL, "
    "detail TEXT NOT NULL)",
    "INSERT INTO strategy_events_v15 (event_id, strategy_id, type, at, detail) "
    "SELECT event_id, strategy_id, type, at, detail FROM strategy_events",
    "DROP TABLE strategy_events",
    "ALTER TABLE strategy_events_v15 RENAME TO strategy_events",
    "CREATE INDEX IF NOT EXISTS idx_strategy_events_strategy ON strategy_events(strategy_id, at)",
)
# the event (and status) a stored strategy starts with: the owner's own legs ENTERED, an idea's PROPOSED, paper PAPER
FIRST_EVENT = {"PERSONAL": "ENTERED", "IDEA": "PROPOSED", "PAPER": "PAPER"}
STATED_KINDS = {"IDEA": "IDEA", "PAPER": "PAPER"}   # source -> the ref kind of its stated legs


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _when(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is None or at.tzinfo else at.replace(tzinfo=timezone.utc)


def leg_of(pos: dict, role: str = "SINGLE", side: str | None = None) -> dict:
    """A stored personal leg (personal_positions payload) as a strategy leg (raises ValueError when it cannot say what
    it is: no kind, an option with no right or strike, a side contradicting its quantity)."""
    return sl.leg({**pos, "underlying": underlying_name(pos) or None}, ref_kind=PERSONAL, leg_ref=str(pos["id"]),
                  role=role, side=side)


def stated_leg(raw: dict, ref_kind: str) -> dict:
    """An idea's or paper leg stated in full: {ref, role?, instrument_type, side, option_right?, strike?, expiry?,
    quantity (> 0; a negative one means SELL and must agree with the side), lot_size?, price (entry, >= 0), underlying,
    exchange?, tradingsymbol?, instrument_token?}. Checked like a personal leg; anything it cannot state is refused
    (ValueError), never guessed."""
    if not isinstance(raw, dict):
        raise ValueError("each leg is an object")
    ref = str(raw.get("ref") or raw.get("leg_ref") or "").strip()
    if not ref:
        raise ValueError(f"an {ref_kind.lower()} leg names what it references (ref)")
    qty = parse_number(raw.get("quantity"))
    stated = str(raw.get("transaction_side") or raw.get("side") or "").strip().upper()
    side = sl.side_of(raw) if qty is not None and qty < 0 else (stated or None)
    if side is None:
        raise ValueError(f"{ref}: the leg's side (BUY or SELL) is not stated")
    item = sl.leg(raw, ref_kind=ref_kind, leg_ref=ref, role=str(raw.get("role") or "SINGLE"), side=side)
    if item["quantity"] is None or item["quantity"] <= 0:
        raise ValueError(f"{ref}: a positive quantity")
    price = parse_number(raw.get("price") if raw.get("price") is not None else raw.get("entry_price"))
    if price is None or price < 0:
        raise ValueError(f"{ref}: the entry price (a number, 0 or more)")
    if item["instrument_type"] in ("OPTION", "FUTURE"):
        try:
            date.fromisoformat(str(item["expiry"] or ""))
        except ValueError:
            raise ValueError(f"{ref}: an option or future leg needs its expiry (YYYY-MM-DD)") from None
    if not item["underlying"]:
        raise ValueError(f"{ref}: the leg's underlying")
    return {**item, "entry_price": price}


def figures_of(pos: dict | None, key: str) -> dict:
    """One personal leg's P&L parts for ``combine``: realised (with what an earlier session booked) and open P&L (0 once
    closed). A missing leg or an unknown part is None, never 0."""
    if pos is None:
        return {"leg_key": key, "realised": None, "unrealised": None, "reason": "the leg is not in the tracker"}
    realised = parse_number(pos.get("realised"))
    before = (pos.get("carry_in") or {}).get("realised_before", 0.0) if pos.get("carry_in") else 0.0
    if realised is not None:   # what a carried leg booked in earlier sessions; unknown there = unknown here
        realised = None if parse_number(before) is None else round(realised + parse_number(before), 2)
    closed = str(pos.get("status")).upper() == "CLOSED"
    return {"leg_key": key, "realised": realised, "unrealised": 0.0 if closed else parse_number(pos.get("unrealised"))}


def legs_state(payloads: list[dict | None]) -> str:
    if any(p is None for p in payloads):
        return "UNKNOWN"
    states = {str(p.get("status")).upper() for p in payloads}
    return "OPEN" if "OPEN" in states else "CLOSED" if states == {"CLOSED"} else "UNKNOWN"


def expiry_instant(legs: list[dict], schedule=None) -> datetime | None:
    """The instant the whole strategy has expired: the last expiry instant of its legs (shared.session.option_expiry_at,
    each leg's index or stock option instant from its underlying, T-3597), or None when a leg never expires (a share),
    an expiry is unreadable or outside the calendar, or a leg's underlying is unknown."""
    if not legs or any(leg["instrument_type"] == "EQUITY" for leg in legs):
        return None
    try:
        return max(shared.session.option_expiry_at(
            date.fromisoformat(str(leg.get("expiry") or "")), schedule,
            index=option_is_index(leg.get("underlying"), leg.get("tradingsymbol"))) for leg in legs)
    except ValueError:   # an unreadable expiry, or a day the session calendar cannot state (ScheduleError)
        return None


def life_of(legs: list[dict], payloads: dict[str, dict], now: datetime, schedule=None) -> list[tuple[str, datetime]]:
    """The life events a strategy's legs say are due now, in order [(type, at)] (pure; the caller skips any already
    written). CLOSED: every leg reads closed in the tracker, the last close before the expiry instant. EXPIRED: the
    expiry instant passed (at it). SETTLED: expired and every leg now reads closed (at the last close, else now). An
    idea or paper leg has no tracker state: its strategy can only expire."""
    own = [payloads.get(leg["leg_ref"]) if leg["ref_kind"] == PERSONAL else None for leg in legs]
    closed = bool(legs) and all(p is not None and str(p.get("status")).upper() == "CLOSED" for p in own)
    closes = [_when(p.get("closed_at")) for p in own] if closed else []
    last_close = max(closes) if closes and None not in closes else None
    ends = expiry_instant(legs, schedule)
    if closed and (ends is None or (last_close is not None and last_close < ends) or now < ends):
        return [("CLOSED", last_close or now)]
    if ends is not None and now >= ends:
        return [("EXPIRED", ends)] + ([("SETTLED", last_close or now)] if closed else [])
    return []


ENDED_STATUSES = ("CLOSED", "EXPIRED", "SETTLED", DISSOLVED)


def _forward_day(now: datetime) -> date:
    return shared.session.countdown_day(now)   # T-4269: the same "today" as the Trades card's sessions left


def _rows_of(parent: dict, legs: list[dict]) -> list[dict]:
    return [{**leg, "underlying": leg.get("underlying") or parent.get("underlying")} for leg in legs]


def forward_of(parent: dict, legs: list[dict], now: datetime, *, feed: dict | None = None,
               horizon: date | None = None) -> dict | None:
    """T-3549 Part 4: what lies ahead of an open strategy (shared.contracts.forward_view: sessions to each expiry, the
    stock-option delivery-margin window, exchange holidays and the official scheduled events up to its last expiry, and
    what is not checked). T-3552 ``feed`` (the ideas forward event feed, ``ideas_feed``) and ``horizon`` (the longest
    open strategy's life and the next expiry): results, corporate actions (act-now when a leg is adjusted), the ban list
    and its MWPL level, each source said UNKNOWN when unread. None for an ended strategy. Information only: never a
    block."""
    if str(parent.get("status") or "").upper() in ENDED_STATUSES or not legs:
        return None
    from shared.contracts import forward_view, option_facts
    day = _forward_day(now)
    try:
        if feed is not None:
            return forward_view.forward(day, _rows_of(parent, legs), feed=feed, horizon=horizon)
        return forward_view.forward(day, _rows_of(parent, legs), events=option_facts.load_events())
    except Exception as exc:  # noqa: BLE001 - a calendar that cannot be read is said, never a guessed date
        return {"lines": [], "items": [], "error": f"the forward view could not be built: {type(exc).__name__}",
                "not_covered": forward_view.NOT_COVERED_WORDS}


FEED_TIMEOUT_S = 4.0   # the forward event read waits this long for ideas; then every source is said UNKNOWN
FEED_REUSE_S = 60.0    # one feed answer serves the strategies, workbench and portfolio reads of the same minute
_FEED_CACHE: dict[tuple, tuple[float, dict]] = {}
_FEED_LOCK = threading.Lock()   # T-4147: the reads run on worker threads; the cache is read and pruned under this lock


def ideas_feed(symbols: list[str], until: date, tradingsymbols: list[str], now: datetime) -> dict:
    """T-3552: the forward event feed from ideas (GET /api/ideas/forward-events, ideas/forward_events_router.py).
    A failed read is the feed with every source UNKNOWN and its reason (shared.contracts.forward_events.unreachable);
    a failure is never reused."""
    import os
    import time

    import httpx

    from shared.contracts import forward_events
    base = os.getenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:8001").rstrip("/")
    params = {"symbols": ",".join(symbols), "until": until.isoformat(), "tradingsymbols": ",".join(tradingsymbols)}
    key = tuple(sorted(params.items()))
    with _FEED_LOCK:
        held = _FEED_CACHE.get(key)
    if held is not None and time.monotonic() - held[0] < FEED_REUSE_S:
        return held[1]
    try:
        response = httpx.get(f"{base}/api/ideas/forward-events", params=params, timeout=FEED_TIMEOUT_S)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("contract") != forward_events.CONTRACT:
            raise ValueError("not a forward_events feed")
    except (httpx.HTTPError, ValueError) as exc:
        return forward_events.unreachable(f"the event read could not be reached ({type(exc).__name__})",
                                          as_of=now.isoformat())
    at = time.monotonic()
    with _FEED_LOCK:   # T-4147: one entry per question still inside its reuse time (as the workbench's event read, T-4219):
        # the strategies, workbench and portfolio reads ask different questions, and each wiped the others' answer
        for old in [k for k, (kept_at, _) in _FEED_CACHE.items() if at - kept_at >= FEED_REUSE_S]:
            del _FEED_CACHE[old]
        _FEED_CACHE[key] = (at, body)
    return body


def forward_inputs(leg_sets: list[list[dict]], now: datetime, read) -> tuple[dict | None, date | None]:
    """The one feed read for every open strategy and the horizon (forward_events.horizon_end: the longest open
    strategy's remaining life and the next listed expiry). ``read``: ``ideas_feed`` or a test double; None = no feed."""
    if read is None or not leg_sets:
        return None, None
    from shared.contracts import forward_events
    day = _forward_day(now)
    symbols = sorted({str(leg.get("underlying") or "").upper() for legs in leg_sets for leg in legs if leg.get("underlying")})
    contracts = sorted({str(leg.get("tradingsymbol") or "").upper() for legs in leg_sets for leg in legs
                        if leg.get("tradingsymbol")})
    until = forward_events.horizon_end(day, leg_sets) or day
    feed = read(symbols, until, contracts, now)
    horizon = forward_events.horizon_end(day, leg_sets, next_expiry=forward_events.next_master_expiry(
        (feed or {}).get("events") or [], day))
    return feed, horizon


class StrategyBook:
    """The strategies of the owner's trades, over the tracker's one repository (TradeRepository.connect).
    ``feed``: the forward event read (``ideas_feed`` in the service; None = the forward view without the feed)."""

    def __init__(self, repo, clock=SYSTEM_CLOCK, feed=None) -> None:
        self.repo, self.clock, self.feed = repo, clock, feed

    # ── reads ──
    def owned(self, conn) -> dict[str, str]:
        return {r["leg_key"]: r["strategy_id"] for r in conn.execute("SELECT leg_key, strategy_id FROM strategy_legs")}

    def payloads(self, conn, ids: list[str]) -> dict[str, dict]:
        """The personal_positions payloads of these position ids (missing ids left out)."""
        out: dict[str, dict] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            rows = conn.execute(f"SELECT id, payload FROM personal_positions WHERE id IN ({','.join('?' * len(part))})",
                                part).fetchall()
            out.update({r["id"]: json.loads(r["payload"]) for r in rows})
        return out

    def _stored(self, conn, strategy_id: str | None = None) -> list[dict]:
        where, args = ("WHERE strategy_id=?", (strategy_id,)) if strategy_id else ("", ())
        parents = [dict(r) for r in conn.execute(f"SELECT * FROM strategy_instances {where} ORDER BY created_at, "
                                                 "strategy_id", args)]
        for parent in parents:
            parent["legs"] = [dict(r) for r in conn.execute(
                "SELECT * FROM strategy_legs WHERE strategy_id=? ORDER BY seq", (parent["strategy_id"],))]
            parent["events"] = [{**dict(r), "detail": json.loads(r["detail"])} for r in conn.execute(
                "SELECT event_id, type, at, detail FROM strategy_events WHERE strategy_id=? ORDER BY at, event_id",
                (parent["strategy_id"],))]
        return parents

    def _forward_inputs(self, parents: list[dict], now: datetime) -> tuple[dict | None, date | None]:
        """One feed read for these strategies (open ones only) and their common horizon."""
        sets = [_rows_of(p, p["legs"]) for p in parents
                if p.get("legs") and str(p.get("status") or "").upper() not in ENDED_STATUSES]
        return forward_inputs(sets, now, self.feed)

    def _with_pnl(self, parent: dict, payloads: dict[str, dict],
                  forward_in: tuple[dict | None, date | None] | None = None) -> dict:
        now = self.clock.now()
        feed, horizon = forward_in if forward_in is not None else self._forward_inputs([parent], now)
        legs = [{k: v for k, v in leg.items() if k not in ("seq", "strategy_id")} for leg in parent["legs"]]
        own = [payloads.get(leg["leg_ref"]) if leg["ref_kind"] == PERSONAL else None for leg in legs]
        if not legs:   # dissolved: the legs are free again, the strategy has no figure of its own
            pnl = {"realised": None, "unrealised": None, "total": None, "legs_counted": 0, "unknown_legs": [],
                   "basis": sl.PNL_BASIS, "reason": "dissolved: its legs are free again"}
        else:
            pnl = sl.combine([figures_of(p, leg["leg_key"]) if leg["ref_kind"] == PERSONAL else
                              {"leg_key": leg["leg_key"], "realised": None, "unrealised": None}
                              for leg, p in zip(legs, own)])
            if any(leg["ref_kind"] != PERSONAL for leg in legs):
                pnl["reason"] = STATED_REASON
        return {**parent, "legs": legs, "structure": " + ".join(sl.exposure(leg) for leg in legs), "pnl": pnl,
                "forward": forward_of(parent, legs, now, feed=feed, horizon=horizon),
                "pnl_figures_basis": FIGURES_BASIS, "legs_state": legs_state(own) if legs else DISSOLVED,
                "legs_state_basis": LEGS_STATE_BASIS,
                "later": {name: None for name in sl.LATER_PHASES}, "later_reason": sl.LATER_PHASES}

    def view(self, now: datetime | None = None, schedule=None) -> dict:
        """Every stored strategy (not dissolved) with its combined P&L, each open leg in none as its one-leg strategy,
        and the groupings suggested for the owner to confirm (protective hedges first). The strategies' life events
        are brought up to date first (``settle``)."""
        now = now or self.clock.now()
        self.settle(now, schedule)
        with self.repo.connect() as conn:
            stored = [s for s in self._stored(conn) if s["status"] != DISSOLVED]
            owned = self.owned(conn)
            open_rows = [json.loads(r["payload"]) for r in conn.execute(
                "SELECT payload FROM personal_positions WHERE status='OPEN' ORDER BY first_seen, id")]
            refs = [leg["leg_ref"] for s in stored for leg in s["legs"] if leg["ref_kind"] == PERSONAL]
            payloads = self.payloads(conn, refs)
        singles, unreadable, free = [], [], []
        for pos in open_rows:
            key = sl.leg_key(PERSONAL, str(pos["id"]))
            if key in owned:
                continue
            try:
                one = sl.one_leg({**pos, "underlying": underlying_name(pos) or None}, source="PERSONAL",
                                 ref_kind=PERSONAL, leg_ref=str(pos["id"]),
                                 account_id=pos.get("account_id"), status="ENTERED")
            except ValueError as exc:   # the leg cannot say what it is: listed with the reason, never guessed
                unreadable.append({"leg_key": key, "reason": str(exc)})
                continue
            one["pnl"] = sl.combine([figures_of(pos, key)])
            singles.append(one)
            free.append(pos)
        # T-3552: one feed read and one horizon (the longest open strategy and the next expiry) for every open strategy
        forward_in = self._forward_inputs(stored + singles, now)
        strategies = [self._with_pnl(s, payloads, forward_in) for s in stored]
        for one in singles:
            one["forward"] = forward_of(one, one["legs"], now, feed=forward_in[0], horizon=forward_in[1])
        return {"as_of": _iso(now), "contract": sl.CONTRACT, "strategies": strategies, "single_legs": singles,
                "unreadable_legs": unreadable, "suggestions": suggestions(free, set(owned)),
                "label": "Your strategies: legs grouped by you; suggestions wait for your confirmation. "
                         "Decision support only, no orders placed"}

    def one(self, strategy_id: str) -> dict | None:
        with self.repo.connect() as conn:
            stored = self._stored(conn, strategy_id)
            if not stored:
                return None
            payloads = self.payloads(conn, [leg["leg_ref"] for leg in stored[0]["legs"] if leg["ref_kind"] == PERSONAL])
        return self._with_pnl(stored[0], payloads)

    # ── the life written from the legs ──
    def settle(self, now: datetime | None = None, schedule=None) -> list[dict]:
        """Write each stored strategy's due life events (``life_of``), each type once per strategy (its event id is the
        strategy and the type, so a repeat inserts nothing), and set its status to its newest life event. A strategy
        already CLOSED, SETTLED or DISSOLVED is left alone. Returns the events written."""
        now = now or self.clock.now()
        written: list[dict] = []
        with self.repo.connect() as conn:
            stored = self._stored(conn)
            live = [s for s in stored if s["status"] not in (DISSOLVED, "CLOSED", "SETTLED") and s["legs"]]
            if not live:
                return written
            payloads = self.payloads(conn, [leg["leg_ref"] for s in live for leg in s["legs"]
                                            if leg["ref_kind"] == PERSONAL])
            sched = schedule or shared.session.load()
            for parent in live:
                have = {e["type"] for e in parent["events"]}
                due = [(t, at) for t, at in life_of(_rows_of(parent, parent["legs"]), payloads, now, sched)
                       if t not in have]
                for type_, at in due:
                    event_id = hashlib.sha256(f"{parent['strategy_id']}|{type_}".encode()).hexdigest()[:24]
                    detail = {"by": "legs", "legs": [leg["leg_key"] for leg in parent["legs"]]}
                    if conn.execute("INSERT OR IGNORE INTO strategy_events (event_id, strategy_id, type, at, detail) "
                                    "VALUES (?,?,?,?,?)", (event_id, parent["strategy_id"], type_, _iso(at),
                                                           json.dumps(detail, sort_keys=True))).rowcount:
                        written.append({"strategy_id": parent["strategy_id"], "type": type_, "at": _iso(at)})
                if due:
                    conn.execute("UPDATE strategy_instances SET status=?, updated_at=? WHERE strategy_id=?",
                                 (due[-1][0], _iso(now), parent["strategy_id"]))
        return written

    # ── the owner's writes: confirm a grouping, dissolve one ──
    def confirm(self, body: dict, now: datetime | None = None) -> dict:
        """Store a strategy. ``source`` PERSONAL (default): ``legs`` = [{position_id, role?}] (personal legs of one
        account and one underlying). IDEA / PAPER: ``legs`` = the legs stated in full (``stated_leg``), ``source_ref``
        the idea or paper run. Optional thesis / direction / horizon / family / suggestion_id. An unknown personal leg
        raises LookupError, a leg already in another strategy ``Conflict``, anything else it cannot state ValueError.
        The same grouping confirmed again stores nothing new; a dissolved one confirmed again is stored again."""
        now = now or self.clock.now()
        source = str(body.get("source") or "PERSONAL").strip().upper()
        if source not in sl.SOURCES:
            raise ValueError(f"source {source}: one of {', '.join(sl.SOURCES)}")
        asked = body.get("legs")
        if not isinstance(asked, list) or not asked:
            raise ValueError("legs: a non-empty list" + (" of {position_id, role}" if source == "PERSONAL" else
                                                         " of stated legs"))
        with self.repo.connect() as conn:
            if source == "PERSONAL":
                ids = [str((a or {}).get("position_id") or "") for a in asked]
                payloads = self.payloads(conn, [i for i in ids if i])
                missing = [i for i in ids if i not in payloads]
                if missing:
                    raise LookupError(f"no personal leg {', '.join(missing) or '(empty id)'}")
                legs = [leg_of(payloads[i], role=str((a or {}).get("role") or "SINGLE")) for i, a in zip(ids, asked)]
                accounts = {payloads[i].get("account_id") or "primary" for i in ids}
                if len(accounts) > 1:
                    raise ValueError("a strategy holds the legs of one Kite account")
                account = accounts.pop()
            else:
                legs = [stated_leg(a, STATED_KINDS[source]) for a in asked]
                account = None
            strategy_id = "strat:" + hashlib.sha256("|".join(sorted(leg["leg_key"] for leg in legs)).encode()
                                                    ).hexdigest()[:16]
            taken = sl.conflicts([leg["leg_key"] for leg in legs], self.owned(conn), strategy_id)
            if taken:
                raise Conflict(f"already in a strategy (a leg belongs to one only): {', '.join(taken)}")
            row = conn.execute("SELECT status FROM strategy_instances WHERE strategy_id=?", (strategy_id,)).fetchone()
            if row is None or row["status"] == DISSOLVED:
                self._insert(conn, strategy_id, legs, {**body, "source": source}, account, now, again=row is not None)
        return self._stored_view(strategy_id)   # the same grouping confirmed again stores nothing new

    def _insert(self, conn, strategy_id: str, legs: list[dict], body: dict, account: str | None, now: datetime,
                again: bool = False) -> None:
        source = body["source"]
        parent = sl.strategy(strategy_id=strategy_id, source=source, legs=legs, origin=sl.CONFIRMED,
                             family=body.get("family"), thesis=body.get("thesis"), direction=body.get("direction"),
                             horizon=body.get("horizon"), status=FIRST_EVENT[source], account_id=account,
                             source_ref=None if body.get("source_ref") in (None, "") else str(body["source_ref"]))
        at = _iso(now)
        if again:   # a dissolved grouping confirmed again: the same parent, its legs back, its life goes on
            conn.execute("UPDATE strategy_instances SET status=?, updated_at=? WHERE strategy_id=?",
                         (parent["status"], at, strategy_id))
        else:
            conn.execute("INSERT INTO strategy_instances (strategy_id, source, source_ref, thesis, underlying, "
                         "direction, horizon, family, status, account_id, origin, suggestion_id, created_at, "
                         "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (strategy_id, parent["source"], parent["source_ref"], parent["thesis"], parent["underlying"],
                          parent["direction"], parent["horizon"], parent["family"], parent["status"],
                          parent["account_id"], parent["origin"], body.get("suggestion_id"), at, at))
        for seq, leg in enumerate(parent["legs"]):
            stated = leg["ref_kind"] != PERSONAL   # a personal leg's quantity and entry live in its tracker row
            conn.execute("INSERT INTO strategy_legs (leg_key, strategy_id, ref_kind, leg_ref, transaction_side, "
                         "position_effect, instrument_type, option_right, role, quantity_ratio, lot_size, expiry, "
                         "strike, exchange, tradingsymbol, instrument_token, seq, added_at, quantity, entry_price, "
                         "underlying) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (leg["leg_key"], strategy_id, leg["ref_kind"], leg["leg_ref"], leg["transaction_side"],
                          leg["position_effect"], leg["instrument_type"], leg["option_right"], leg["role"],
                          leg["quantity_ratio"], leg["lot_size"], leg["expiry"], leg["strike"], leg["exchange"],
                          leg["tradingsymbol"], leg["instrument_token"], seq, at,
                          leg["quantity"] if stated else None, leg.get("entry_price") if stated else None,
                          leg.get("underlying") if stated else None))
        self._event(conn, strategy_id, parent["status"], now, {"by": "owner", "source": source,
                                                               "suggestion_id": body.get("suggestion_id"),
                                                               "legs": [leg["leg_key"] for leg in legs]})

    def dissolve(self, strategy_id: str, body: dict | None = None, now: datetime | None = None) -> dict:
        """The owner dissolves a stored strategy: a DISSOLVED event keeps its legs as they were, the legs leave the
        strategy (free again: single legs, suggestions, another strategy). Nothing at the broker changes. An unknown
        strategy raises LookupError; dissolving one already dissolved writes nothing."""
        now = now or self.clock.now()
        reason = str((body or {}).get("reason") or "").strip()[:500] or None
        with self.repo.connect() as conn:
            row = conn.execute("SELECT status FROM strategy_instances WHERE strategy_id=?", (strategy_id,)).fetchone()
            if row is None:
                raise LookupError(f"strategy {strategy_id} not stored")
            if row["status"] != DISSOLVED:
                legs = [{k: v for k, v in dict(r).items() if k != "strategy_id"} for r in conn.execute(
                    "SELECT * FROM strategy_legs WHERE strategy_id=? ORDER BY seq", (strategy_id,))]
                self._event(conn, strategy_id, DISSOLVED, now, {"by": "owner", "reason": reason, "legs": legs})
                conn.execute("DELETE FROM strategy_legs WHERE strategy_id=?", (strategy_id,))
                conn.execute("UPDATE strategy_instances SET status=?, updated_at=? WHERE strategy_id=?",
                             (DISSOLVED, _iso(now), strategy_id))
        return self._stored_view(strategy_id)

    def _stored_view(self, strategy_id: str) -> dict:
        out = self.one(strategy_id)
        if out is None:
            raise LookupError(f"strategy {strategy_id} not stored")
        return out

    @staticmethod
    def _event(conn, strategy_id: str, type_: str, now: datetime, detail: dict) -> None:
        event_id = hashlib.sha256(f"{strategy_id}|{type_}|{_iso(now)}".encode()).hexdigest()[:24]
        conn.execute("INSERT OR IGNORE INTO strategy_events (event_id, strategy_id, type, at, detail) "
                     "VALUES (?,?,?,?,?)", (event_id, strategy_id, type_, _iso(now), json.dumps(detail, sort_keys=True)))


class Conflict(ValueError):
    """The grouping would put a leg in a second strategy."""


def suggestions(open_legs: list[dict], taken: set[str]) -> list[dict]:
    """The groupings the owner may confirm: each protective hedge (trades.hedges, the same pairs its monitoring
    judges), then legs of one account and underlying opened close together (sl.suggest). Never stored."""
    out, used = [], set(taken)
    for owner in dict.fromkeys(p.get("account_id") for p in open_legs):
        mine = [{**p, "pnl": p.get("unrealised")} for p in open_legs if p.get("account_id") == owner]
        for found in hedges.find(mine):
            group = hedges.group_of(found)
            keys = [sl.leg_key(PERSONAL, i) for i in group["legs"]]
            if used.intersection(keys):
                continue
            used.update(keys)
            out.append({"suggestion_id": "suggest:" + group["id"], "origin": sl.SUGGESTED, "family": sl.PROTECTIVE_HEDGE,
                        "underlying": group["underlying"], "account_id": owner, "leg_keys": keys,
                        "roles": {sl.leg_key(PERSONAL, i): (hedges.PROTECTION if i in group["protection_ids"]
                                                            else hedges.BASE) for i in group["legs"]},
                        "why": group["what"], "strategy": group.get("strategy")})
    near = [{"leg_key": sl.leg_key(PERSONAL, str(p["id"])), "underlying": underlying_name(p) or None,
             "account_id": p.get("account_id"), "opened_at": p.get("opened_at") or p.get("first_seen")}
            for p in open_legs]
    out += sl.suggest(near, SUGGEST_WINDOW_MINUTES, used)
    return out


def _answer(fn, *args):
    """Run a book write in a thread and say a refusal plainly: 404 unknown, 409 a leg in another strategy, 422 the
    rest."""
    async def run():
        try:
            return await asyncio.to_thread(fn, *args)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return run()


def strategies_router(book: StrategyBook) -> APIRouter:
    """The strategies reads and the owner's writes (POST goes through the web write proxy with the service token, like
    every trades write). Owner-only: /api/trades/personal/ is in the web's owner-private list."""
    router = APIRouter()

    @router.get("/api/trades/personal/strategies")
    async def personal_strategies() -> dict[str, Any]:
        return await asyncio.to_thread(book.view)

    @router.post("/api/trades/personal/strategies")
    async def confirm_strategy(body: dict = Body(...)) -> dict[str, Any]:
        """The owner confirms a grouping (a suggestion or legs picked by hand), or an idea / paper strategy is stored
        with its stated legs. Nothing is placed at the broker."""
        return await _answer(book.confirm, body)

    @router.post("/api/trades/personal/strategies/{strategy_id}/dissolve")
    async def dissolve_strategy(strategy_id: str, body: dict | None = Body(None)) -> dict[str, Any]:
        """T-3527: the owner dissolves a strategy (its legs are free again; the event keeps them). Nothing at the
        broker changes."""
        return await _answer(book.dissolve, strategy_id, body or {})

    return router
