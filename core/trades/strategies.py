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
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from shared.contracts import strategy_legs as sl
from shared.session import SYSTEM_CLOCK
from trades import hedges
from trades.at_open import underlying_name
from trades.personal_rules import _num

# How close in time two legs on one underlying must open for the read to SUGGEST them as one strategy (the owner
# confirms; nothing is grouped without that). A house value, no exchange source: settings_registry.yaml code_constants.
SUGGEST_WINDOW_MINUTES = 15
PERSONAL = "PERSONAL_LEG"
LEGS_STATE_BASIS = "each leg's own status in the tracker"
FIGURES_BASIS = "each leg's stored realised (+ realised in earlier sessions) and open P&L at its last read"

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


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def leg_of(pos: dict, role: str = "SINGLE", side: str | None = None) -> dict:
    """A stored personal leg (personal_positions payload) as a strategy leg (raises ValueError when it cannot say what
    it is: no kind, an option with no right or strike, a side contradicting its quantity)."""
    return sl.leg({**pos, "underlying": underlying_name(pos) or None}, ref_kind=PERSONAL, leg_ref=str(pos["id"]),
                  role=role, side=side)


def figures_of(pos: dict | None, key: str) -> dict:
    """One personal leg's P&L parts for ``combine``: realised (with what an earlier session booked) and open P&L (0 once
    closed). A missing leg or an unknown part is None, never 0."""
    if pos is None:
        return {"leg_key": key, "realised": None, "unrealised": None, "reason": "the leg is not in the tracker"}
    realised = _num(pos.get("realised"))
    before = (pos.get("carry_in") or {}).get("realised_before", 0.0) if pos.get("carry_in") else 0.0
    if realised is not None:   # what a carried leg booked in earlier sessions; unknown there = unknown here
        realised = None if _num(before) is None else round(realised + _num(before), 2)
    closed = str(pos.get("status")).upper() == "CLOSED"
    return {"leg_key": key, "realised": realised, "unrealised": 0.0 if closed else _num(pos.get("unrealised"))}


def legs_state(payloads: list[dict | None]) -> str:
    if any(p is None for p in payloads):
        return "UNKNOWN"
    states = {str(p.get("status")).upper() for p in payloads}
    return "OPEN" if "OPEN" in states else "CLOSED" if states == {"CLOSED"} else "UNKNOWN"


class StrategyBook:
    """The strategies of the owner's trades, over the tracker's one repository (TradeRepository.connect)."""

    def __init__(self, repo, clock=SYSTEM_CLOCK) -> None:
        self.repo, self.clock = repo, clock

    # ── reads ──
    def owned(self, conn) -> dict[str, str]:
        return {r["leg_key"]: r["strategy_id"] for r in conn.execute("SELECT leg_key, strategy_id FROM strategy_legs")}

    def _payloads(self, conn, ids: list[str]) -> dict[str, dict]:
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

    def _with_pnl(self, parent: dict, payloads: dict[str, dict]) -> dict:
        legs = [{k: v for k, v in leg.items() if k not in ("seq", "strategy_id")} for leg in parent["legs"]]
        own = [payloads.get(leg["leg_ref"]) if leg["ref_kind"] == PERSONAL else None for leg in legs]
        pnl = sl.combine([figures_of(p, leg["leg_key"]) for leg, p in zip(legs, own)])
        return {**parent, "legs": legs, "structure": " + ".join(sl.exposure(leg) for leg in legs), "pnl": pnl,
                "pnl_figures_basis": FIGURES_BASIS, "legs_state": legs_state(own), "legs_state_basis": LEGS_STATE_BASIS,
                "later": {name: None for name in sl.LATER_PHASES}, "later_reason": sl.LATER_PHASES}

    def view(self, now: datetime | None = None) -> dict:
        """Every confirmed strategy with its combined P&L, each open leg in none as its one-leg strategy, and the
        groupings suggested for the owner to confirm (protective hedges first)."""
        now = now or self.clock.now()
        with self.repo.connect() as conn:
            stored = self._stored(conn)
            owned = self.owned(conn)
            open_rows = [json.loads(r["payload"]) for r in conn.execute(
                "SELECT payload FROM personal_positions WHERE status='OPEN' ORDER BY first_seen, id")]
            refs = [leg["leg_ref"] for s in stored for leg in s["legs"] if leg["ref_kind"] == PERSONAL]
            payloads = self._payloads(conn, refs)
        strategies = [self._with_pnl(s, payloads) for s in stored]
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
        return {"as_of": _iso(now), "contract": sl.CONTRACT, "strategies": strategies, "single_legs": singles,
                "unreadable_legs": unreadable, "suggestions": suggestions(free, set(owned)),
                "label": "Your strategies: legs grouped by you; suggestions wait for your confirmation. "
                         "Decision support only, no orders placed"}

    def one(self, strategy_id: str) -> dict | None:
        with self.repo.connect() as conn:
            stored = self._stored(conn, strategy_id)
            if not stored:
                return None
            payloads = self._payloads(conn, [leg["leg_ref"] for leg in stored[0]["legs"] if leg["ref_kind"] == PERSONAL])
        return self._with_pnl(stored[0], payloads)

    # ── the one write: the owner confirms a grouping ──
    def confirm(self, body: dict, now: datetime | None = None) -> dict:
        """Store a strategy the owner confirmed: ``legs`` = [{position_id, role?}] (personal legs of one account and
        one underlying), optional thesis / direction / horizon / family / suggestion_id. An unknown leg raises
        LookupError, a leg already in another strategy ``Conflict``, anything else it cannot state ValueError. The same
        grouping confirmed again stores nothing new."""
        now = now or self.clock.now()
        asked = body.get("legs")
        if not isinstance(asked, list) or not asked:
            raise ValueError("legs: a non-empty list of {position_id, role}")
        ids = [str((a or {}).get("position_id") or "") for a in asked]
        with self.repo.connect() as conn:
            payloads = self._payloads(conn, [i for i in ids if i])
            missing = [i for i in ids if i not in payloads]
            if missing:
                raise LookupError(f"no personal leg {', '.join(missing) or '(empty id)'}")
            legs = [leg_of(payloads[i], role=str((a or {}).get("role") or "SINGLE")) for i, a in zip(ids, asked)]
            accounts = {payloads[i].get("account_id") or "primary" for i in ids}
            if len(accounts) > 1:
                raise ValueError("a strategy holds the legs of one Kite account")
            strategy_id = "strat:" + hashlib.sha256("|".join(sorted(leg["leg_key"] for leg in legs)).encode()
                                                    ).hexdigest()[:16]
            taken = sl.conflicts([leg["leg_key"] for leg in legs], self.owned(conn), strategy_id)
            if taken:
                raise Conflict(f"already in a strategy (a leg belongs to one only): {', '.join(taken)}")
            if not conn.execute("SELECT 1 FROM strategy_instances WHERE strategy_id=?", (strategy_id,)).fetchone():
                self._insert(conn, strategy_id, legs, body, accounts.pop(), now)
        return self._stored_view(strategy_id)   # the same grouping confirmed again stores nothing new

    def _insert(self, conn, strategy_id: str, legs: list[dict], body: dict, account: str, now: datetime) -> None:
        parent = sl.strategy(strategy_id=strategy_id, source="PERSONAL", legs=legs, origin=sl.CONFIRMED,
                             family=body.get("family"), thesis=body.get("thesis"), direction=body.get("direction"),
                             horizon=body.get("horizon"), status="ENTERED", account_id=account)
        at = _iso(now)
        conn.execute("INSERT INTO strategy_instances (strategy_id, source, source_ref, thesis, underlying, direction,"
                     " horizon, family, status, account_id, origin, suggestion_id, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (strategy_id, parent["source"], None, parent["thesis"], parent["underlying"],
                      parent["direction"], parent["horizon"], parent["family"], parent["status"],
                      parent["account_id"], parent["origin"], body.get("suggestion_id"), at, at))
        for seq, leg in enumerate(parent["legs"]):
            conn.execute("INSERT INTO strategy_legs (leg_key, strategy_id, ref_kind, leg_ref, transaction_side, "
                         "position_effect, instrument_type, option_right, role, quantity_ratio, lot_size, expiry, "
                         "strike, exchange, tradingsymbol, instrument_token, seq, added_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (leg["leg_key"], strategy_id, leg["ref_kind"], leg["leg_ref"], leg["transaction_side"],
                          leg["position_effect"], leg["instrument_type"], leg["option_right"], leg["role"],
                          leg["quantity_ratio"], leg["lot_size"], leg["expiry"], leg["strike"], leg["exchange"],
                          leg["tradingsymbol"], leg["instrument_token"], seq, at))
        self._event(conn, strategy_id, "ENTERED", now, {"by": "owner", "suggestion_id": body.get("suggestion_id"),
                                                        "legs": [leg["leg_key"] for leg in legs]})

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


def strategies_router(book: StrategyBook) -> APIRouter:
    """The strategies reads and the owner's one write (POST goes through the web write proxy with the service token,
    like every trades write). Owner-only reads: /api/trades/personal/ is in the web's owner-private list."""
    router = APIRouter()

    @router.get("/api/trades/personal/strategies")
    async def personal_strategies() -> dict[str, Any]:
        return await asyncio.to_thread(book.view)

    @router.get("/api/trades/personal/strategies/{strategy_id}")
    async def personal_strategy(strategy_id: str) -> dict[str, Any]:
        out = await asyncio.to_thread(book.one, strategy_id)
        if out is None:
            raise HTTPException(404, "strategy not found")
        return out

    @router.post("/api/trades/personal/strategies")
    async def confirm_strategy(body: dict = Body(...)) -> dict[str, Any]:
        """The owner confirms a grouping (a suggestion or legs picked by hand). Nothing is placed at the broker."""
        try:
            out = await asyncio.to_thread(book.confirm, body)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return out

    return router
