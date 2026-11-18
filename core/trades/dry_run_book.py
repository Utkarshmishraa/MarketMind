"""T-4130: the dry-run order book in the Tracker store (migration 19): every order MarketMind built and did NOT send,
with its SIMULATED Kite-shaped response, append-only, ``mode`` DRY_RUN on every row.

``run_session`` takes one session's paper-ledger rows (the ideas service's GET /api/ideas/paper-ledger/sessions/{day},
read by trades/dry_run_router.py), asks trades/dry_run_orders.py (the one owner of order intents) for each entered or
exited idea's orders, passes each through its Guard (kill switch, duplicate, day caps, rate limit), answers it with the
simulated response and stores request + response in one INSERT, one plain log line per order. Nothing here sends
anything: no HTTP client, no Kite client (trades/tests/test_t4130_dry_run_orders.py). ``day_view`` and ``summary`` are
the read API's bodies: the day's orders and how they would have gone (fills, slippage against the planned price, P&L),
labelled SIMULATED, like the paper log's daily performance."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from trades import dry_run_orders as dro

log = logging.getLogger("trades.personal_trades")   # the tracker's one logger (shared.observability configures it)

TABLE = "dry_run_orders"
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS dry_run_orders (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
    "mode TEXT NOT NULL DEFAULT 'DRY_RUN' CHECK (mode = 'DRY_RUN'), session TEXT NOT NULL, idea_id TEXT NOT NULL, "
    "leg TEXT NOT NULL CHECK (leg IN ('ENTRY','STOP','EXIT')), intent_key TEXT NOT NULL, "
    "outcome TEXT NOT NULL CHECK (outcome IN ('SIMULATED','REFUSED')), reason TEXT, form TEXT, "
    "planned_at TEXT, send_at TEXT, planned_price REAL, quantity INTEGER, request_json TEXT NOT NULL, "
    "response_json TEXT, status TEXT, average_price REAL, fill_at TEXT, slippage_points REAL, recorded_at TEXT NOT NULL)",
    # the duplicate-order guard in the store as well: one simulated order per idea and leg, one row per refusal reason
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_dry_run_one_order ON dry_run_orders(intent_key) WHERE outcome = 'SIMULATED'",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_dry_run_one_refusal ON dry_run_orders(intent_key, reason) "
    "WHERE outcome = 'REFUSED'",
    "CREATE INDEX IF NOT EXISTS idx_dry_run_session ON dry_run_orders(session, seq)",
    "CREATE TRIGGER IF NOT EXISTS dry_run_orders_no_update BEFORE UPDATE ON dry_run_orders "
    "BEGIN SELECT RAISE(ABORT, 'dry_run_orders is append-only (T-4130)'); END",
    "CREATE TRIGGER IF NOT EXISTS dry_run_orders_no_delete BEFORE DELETE ON dry_run_orders "
    "BEGIN SELECT RAISE(ABORT, 'dry_run_orders is append-only (T-4130)'); END",
)
SIMULATED, REFUSED = "SIMULATED", "REFUSED"


def model_slippage(costs: dict | None) -> dro.Slippage:
    """The one slippage model for a side priced from a bar (no recorded quote): option_charges.slippage_per_unit (the
    measured friction table, at least one tick) for an option; a future has no slippage line in costs.yaml (0, said so).
    None = UNAVAILABLE (the fill is then not claimed)."""
    import option_charges

    def slip(price: float, intent: dict, at: datetime | None) -> dict | None:
        symbol = intent.get("tradingsymbol")
        if str(intent.get("kind") or "OPTION") == "FUTURE":
            return {"per_unit": 0.0, "basis": "none: costs.yaml futures has no slippage line"}
        per_unit = option_charges.slippage_per_unit(price, None, costs, None, symbol, at)
        if per_unit is None:
            return None
        basis = option_charges._slippage_basis(price, None, costs, symbol, at)
        return {"per_unit": float(per_unit), "basis": f"{basis.get('basis')}: {basis.get('cell') or ''} "
                f"{basis.get('pct', '')}{' % of premium' if 'pct' in basis else ''}".strip()}
    return slip


def _now() -> datetime:
    return datetime.now(timezone.utc)


def stored(conn, session: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM dry_run_orders WHERE session = ? ORDER BY seq", (session,))]


def _insert(conn, intent: dict, outcome: str, reason: str | None, send_at: datetime | None, response: dict | None,
            now: datetime) -> bool:
    """One append-only row; False when the store already holds it (the same order, or the same refusal)."""
    order = (response or {}).get("order") or {}
    return conn.execute(
        "INSERT OR IGNORE INTO dry_run_orders (mode, session, idea_id, leg, intent_key, outcome, reason, form, planned_at, "
        "send_at, planned_price, quantity, request_json, response_json, status, average_price, fill_at, slippage_points, "
        "recorded_at) VALUES ('DRY_RUN', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (intent["session"], intent["idea_id"], intent["leg"], intent["intent_key"], outcome, reason, intent.get("form"),
         dro._iso(intent.get("send_at")), dro._iso(send_at), intent.get("planned_price"), intent.get("quantity"),
         json.dumps(intent.get("request") or {}, sort_keys=True, separators=(",", ":")),
         json.dumps(response, sort_keys=True, separators=(",", ":"), default=str) if response else None,
         order.get("status") or ((response or {}).get("gtt") or {}).get("status"), order.get("average_price") or None,
         order.get("exchange_timestamp"), dro.slippage_points(intent, order.get("average_price")),
         now.isoformat())).rowcount == 1


def _refuse_all(conn, session: str, rows: Iterable[dict], code: str, now: datetime) -> list[dict]:
    """The kill switch / off / bad settings: nothing is built; one refused row per idea (its entry), logged once."""
    out, new = [], 0
    for row in rows:
        if not row.get("idea_id"):
            continue
        intent = {"session": session, "idea_id": str(row["idea_id"]), "leg": dro.ENTRY,
                  "intent_key": dro.intent_key(row["idea_id"], dro.ENTRY), "request": {}, "form": None}
        new += _insert(conn, intent, REFUSED, code, None, None, now)
        out.append({"idea_id": intent["idea_id"], "leg": dro.ENTRY, "refused": code})
    if new:
        log.info("Dry run, nothing sent: %s for session %s (%d ideas).", dro.REFUSAL_TEXT[code], session, new)
    return out


def run_session(repo, session: str, rows: list[dict], cfg: dict | None, slippage: dro.Slippage,
                now: Callable[[], datetime] = _now) -> dict:
    """Build, check, simulate and store every new order of one session's paper rows. Idempotent: an idea's leg that
    already has its order is a DUPLICATE (not stored again). Returns {session, built, refused, items}."""
    stamp = now()
    live_rows = [r for r in rows if str(r.get("provenance") or "LIVE") == "LIVE" and r.get("idea_id")]
    with repo.connect() as conn:
        mode = dro.refusal_of_mode(cfg)
        if mode:
            return {"session": session, "mode": dro.MODE, "refused_all": mode,
                    "items": _refuse_all(conn, session, live_rows, mode, stamp)}
        before = stored(conn, session)
        done = {r["intent_key"]: r for r in before if r["outcome"] == SIMULATED}
        entries = [r for r in done.values() if r["leg"] == dro.ENTRY]
        guard = dro.Guard(cfg, set(done), len(entries),
                          sum(_value(r) for r in entries),
                          [dro._at(r["send_at"]) for r in done.values() if dro._at(r["send_at"])])
        items = []
        plans = []
        for row in live_rows:
            base, why = dro._base(row, cfg)
            if base is None:
                key = dro.intent_key(row["idea_id"], dro.ENTRY)
                if key not in done:
                    intent = {"session": session, "idea_id": str(row["idea_id"]), "leg": dro.ENTRY, "intent_key": key,
                              "request": {}, "form": None, "send_at": dro._at(row.get("entry_at"))}
                    if _insert(conn, intent, REFUSED, dro.UNBUILDABLE, None, {"label": dro.LABEL, "reason": why},
                               stamp):
                        log.info("%s", dro.plain_line(intent, None, dro.UNBUILDABLE) + f" {why}")
                    items.append({"idea_id": intent["idea_id"], "leg": dro.ENTRY, "refused": dro.UNBUILDABLE,
                                  "reason": why})
                continue
            plans.append(base)
        # entries first in time order, so the caps and the pacing follow the day as it ran
        for base in sorted(plans, key=lambda b: b["entry_at"]):
            items += _legs(conn, base, cfg, guard, done, slippage, stamp)
    built = sum(1 for i in items if not i.get("refused") and not i.get("duplicate"))
    return {"session": session, "mode": dro.MODE, "built": built,
            "refused": sum(1 for i in items if i.get("refused")), "items": items}


def _value(row: dict) -> float:
    try:
        req = json.loads(row.get("request_json") or "{}")
        return float(req.get("price") or 0) * float(req.get("quantity") or 0)
    except (TypeError, ValueError):
        return 0.0


def _one(conn, intent: dict, guard: dro.Guard, slippage: dro.Slippage, tick: float, stamp: datetime,
         resting: bool = False) -> dict:
    refusal, send_at = guard.check(intent)
    if refusal == dro.DUPLICATE:
        return {"idea_id": intent["idea_id"], "leg": intent["leg"], "duplicate": True}
    if refusal:
        if _insert(conn, intent, REFUSED, refusal, None, None, stamp):
            log.info("%s", dro.plain_line(intent, None, refusal))
        return {"idea_id": intent["idea_id"], "leg": intent["leg"], "refused": refusal}
    timed = {**intent, "send_at": send_at}
    if resting or intent["form"] == "GTT":
        response = dro.simulated_response(timed, None)
    else:
        seen = dro.recorded_price(intent["row"], intent["leg"]) if intent.get("row") else None
        if seen is not None and seen["at"] < send_at:
            seen = {**seen, "at": send_at}     # a paced order cannot fill before it is sent
        response = dro.simulated_response(timed, dro.fill_of(timed, seen, slippage, tick))
    _insert(conn, intent, SIMULATED, None, send_at, response, stamp)
    log.info("%s", dro.plain_line(timed, response, None))
    order = response.get("order") or {}
    return {"idea_id": intent["idea_id"], "leg": intent["leg"], "status": order.get("status") or _gtt_status(response),
            "average_price": order.get("average_price")}


def _gtt_status(response: dict) -> str | None:
    return (response.get("gtt") or {}).get("status")


def _legs(conn, base: dict, cfg: dict, guard: dro.Guard, done: dict, slippage: dro.Slippage, stamp: datetime) -> list:
    items = []
    tick = cfg["tick"]
    extra = {"row": base["row"], "kind": base["kind"]}
    entry_key = dro.intent_key(base["idea_id"], dro.ENTRY)
    if entry_key in done:
        entry_status, entry_avg = done[entry_key]["status"], done[entry_key]["average_price"]
        entry_fill_at = dro._at(done[entry_key]["fill_at"])
    else:
        item = _one(conn, {**dro.entry_intent(base, cfg), **extra}, guard, slippage, tick, stamp)
        items.append(item)
        entry_status, entry_avg = item.get("status"), item.get("average_price")
        entry_fill_at = None
        if entry_status == dro.COMPLETE:
            row = conn.execute("SELECT fill_at FROM dry_run_orders WHERE intent_key = ? AND outcome = 'SIMULATED'",
                               (entry_key,)).fetchone()
            entry_fill_at = dro._at(row["fill_at"]) if row else None
    if entry_status != dro.COMPLETE or entry_fill_at is None:
        return items            # no simulated position: nothing to protect or close
    stop = dro.stop_intent(base, cfg, entry_fill_at, float(entry_avg))
    if stop is not None:
        items.append(_one(conn, {**stop, **extra}, guard, slippage, tick, stamp, resting=True))
    closing = dro.exit_intent(base, cfg)
    if closing is not None:
        items.append(_one(conn, {**closing, **extra}, guard, slippage, tick, stamp))
    return [i for i in items if not i.get("duplicate")]


# -- the read API's bodies -------------------------------------------------------------------------------------------
def _row_view(row: dict) -> dict:
    out = {k: row[k] for k in ("seq", "mode", "session", "idea_id", "leg", "outcome", "reason", "form", "planned_at",
                               "send_at", "planned_price", "quantity", "status", "average_price", "fill_at",
                               "slippage_points", "recorded_at")}
    out["request"] = json.loads(row["request_json"] or "{}")
    out["response"] = json.loads(row["response_json"]) if row.get("response_json") else None
    if row["reason"]:
        out["reason_text"] = dro.REFUSAL_TEXT.get(row["reason"], row["reason"])
    return out


def _envelope(**body) -> dict:
    return {"label": dro.LABEL, "mode": dro.MODE, "simulated": True, "note": dro.NOTE,
            "orders_sent": 0, "sources": [dro.KITE_ORDERS_DOC, dro.KITE_GTT_DOC, dro.KITE_LIMITS_DOC], **body}


def day_view(repo, session: str) -> dict:
    with repo.connect() as conn:
        rows = stored(conn, session)
    return _envelope(session=session, count=len(rows), items=[_row_view(r) for r in rows])


def summary(repo, session: str) -> dict:
    """The day like the paper log's daily performance: orders built and refused, simulated fills, slippage against the
    planned price (per unit and in rupees), and the simulated P&L of each idea whose entry and exit both filled
    (gross, before charges: the paper ledger carries the after-cost figure)."""
    with repo.connect() as conn:
        rows = stored(conn, session)
    sim = [r for r in rows if r["outcome"] == SIMULATED]
    orders = [r for r in sim if r["form"] == "ORDER"]
    filled = [r for r in orders if r["status"] == dro.COMPLETE]
    slips = [r for r in filled if r["slippage_points"] is not None]
    slip_rupees = sum(r["slippage_points"] * (r["quantity"] or 0) for r in slips)
    by_idea: dict[str, dict] = {}
    for r in filled:
        by_idea.setdefault(r["idea_id"], {})[r["leg"]] = r
    ideas, pnl = [], 0.0
    for idea_id, legs in sorted(by_idea.items()):
        entry, closing = legs.get(dro.ENTRY), legs.get(dro.EXIT)
        if not entry:
            continue
        side = json.loads(entry["request_json"]).get("transaction_type")
        gross = None
        if closing:
            gross = round(dro.side_sign(side) * (closing["average_price"] - entry["average_price"]) * entry["quantity"], 2)
            pnl += gross
        ideas.append({"idea_id": idea_id, "side": side, "quantity": entry["quantity"],
                      "entry": entry["average_price"], "exit": closing["average_price"] if closing else None,
                      "state": "CLOSED" if closing else "OPEN", "gross_rupees": gross})
    closed = [i for i in ideas if i["state"] == "CLOSED"]
    return _envelope(
        session=session, orders_built=len(sim), orders_refused=sum(1 for r in rows if r["outcome"] == REFUSED),
        refusals={code: sum(1 for r in rows if r["reason"] == code) for code in sorted({r["reason"] for r in rows
                                                                                       if r["reason"]})},
        orders=len(orders), protective_gtts=sum(1 for r in sim if r["form"] == "GTT"),
        simulated_fills=len(filled), unfilled=sum(1 for r in orders if r["status"] == dro.OPEN_STATUS),
        resting_stops=sum(1 for r in orders if r["status"] == dro.TRIGGER_PENDING),
        slippage_points_mean=round(sum(r["slippage_points"] for r in slips) / len(slips), 4) if slips else None,
        slippage_rupees=round(slip_rupees, 2), closed_ideas=len(closed),
        winning_ideas=sum(1 for i in closed if (i["gross_rupees"] or 0) > 0),
        gross_pnl_rupees=round(pnl, 2), pnl_basis="gross: simulated fills x quantity, before charges", ideas=ideas)
