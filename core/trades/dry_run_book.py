"""T-4130: the dry-run order book in the Tracker store (migration 19): every order MarketMind built and did NOT send,
with its SIMULATED Kite-shaped response, append-only, ``mode`` DRY_RUN on every row.

``run_session`` takes one session's paper-ledger rows (the ideas service's GET /api/ideas/paper-ledger/sessions/{day},
read by trades/dry_run_router.py), asks trades/dry_run_orders.py (the one owner of order intents) for each entered or
exited idea's orders, passes each through its Guard (kill switch, duplicate, day caps, rate limit), answers it with the
simulated response and stores request + response in one INSERT, one plain log line per order. Nothing here sends
anything: no HTTP client, no Kite client (trades/tests/test_t4130_dry_run_orders.py). ``day_view`` and ``summary`` are
the read API's bodies: the day's orders and how they would have gone (fills, slippage against the planned price, P&L),
labelled SIMULATED, like the paper log's daily performance.

Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only): every order also gets its pre-trade verdict (the checks of
trades/order_controls.py, the risk engine of trades/risk_engine.py, the rate planner of trades/order_rate.py), stored beside
the request as ``pre_trade`` in the response body; a failed check refuses the order (REFUSED, the request is kept). The
risk state each entry is judged on is read from this book AS OF the order's send time (a later exit never counts).
``reconcile_day`` runs the reconciliation plan (trades/order_reconcile.py) on the dry-run record only."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from trades import dry_run_orders as dro
from trades import order_controls, order_rate, order_reconcile, risk_engine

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
                now: Callable[[], datetime] = _now, *, limits: dict | None = None, freeze: dict | None = None,
                schedule=None) -> dict:
    """Build, check, simulate and store every new order of one session's paper rows. Idempotent: an idea's leg that
    already has its order is a DUPLICATE (not stored again). ``limits`` (risk_engine.build_limits) and ``freeze``
    (order_controls.load_freeze_limits) are the pre-trade inputs: none given = nothing is let through (fail closed).
    Returns {session, built, refused, items}."""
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
                          [dro._at(r["send_at"]) for r in done.values() if dro._at(r["send_at"])],
                          fingerprints={dro.request_fingerprint(json.loads(r["request_json"] or "{}")) for r in entries},
                          controls=_controls(conn, session, cfg, limits, freeze or {}, schedule),
                          own_rate={"per_minute": limits["own_orders_per_minute"], "per_day": limits["own_orders_per_day"]}
                          if limits else None)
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
    verdict = guard.last_verdict
    if refusal:
        body = {"label": dro.LABEL, "mode": dro.MODE, "pre_trade": verdict} if verdict else None
        if _insert(conn, intent, REFUSED, refusal, None, body, stamp):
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
    response = {**response, "pre_trade": verdict}
    _insert(conn, intent, SIMULATED, None, send_at, response, stamp)
    log.info("%s", dro.plain_line(timed, response, None))
    order = response.get("order") or {}
    return {"idea_id": intent["idea_id"], "leg": intent["leg"], "status": order.get("status") or _gtt_status(response),
            "average_price": order.get("average_price")}


def _controls(conn, session: str, cfg: dict | None, limits: dict | None, freeze: dict, schedule) -> dro.Controls:
    """The Guard's pre-trade run: the order checks and the risk engine for one intent at its send time, as one verdict
    {allowed, refusal, checks, risk, broker_state}. Without limits or settings nothing is let through (fail closed)."""
    def run(intent: dict, when: datetime) -> dict:
        checks = order_controls.evaluate(intent, when, tick=cfg["tick"] if cfg else 0.05, freeze=freeze, schedule=schedule)
        state = risk_state(conn, session, when, limits) if limits else None
        risk = risk_engine.assess({"leg": intent["leg"], "risk_rupees": intent.get("risk_rupees"), "lots": intent.get("lots")},
                                  state, limits)
        refusal = order_controls.first_failure(checks) or risk["refusal"]
        return {"allowed": refusal is None, "refusal": refusal, "send_at": dro._iso(when), "checks": checks + risk["checks"],
                "risk": {"exempt": risk["exempt"], "inputs": risk["inputs"], "limits": risk["limits"]},
                "broker_state": None if refusal else order_rate.classify_reply(200)["state"]}
    return run


def risk_state(conn, session: str, at: datetime, limits: dict) -> dict:
    """The risk engine's inputs AS OF ``at``, read from the book's own simulated fills: the session's open lots and open
    risk (entries filled by then and not yet exited; the risk is the entry's stored stop-distance risk), the session's booked
    day loss and the drawdown of the simulated gross P&L from its peak across all sessions (closed ideas, before charges).
    A later fill never counts (the book is built idea by idea, not in time order). Open risk None = an open entry has no
    stored risk (the engine then fails closed)."""
    entries: dict[tuple, dict] = {}
    exits: dict[tuple, dict] = {}
    for r in conn.execute("SELECT session, idea_id, leg, quantity, average_price, fill_at, request_json, response_json "
                          "FROM dry_run_orders WHERE outcome = 'SIMULATED' AND form = 'ORDER' AND status = 'COMPLETE' "
                          "AND leg IN ('ENTRY', 'EXIT') ORDER BY seq"):
        filled = dro._at(r["fill_at"])
        if filled is None or filled > at:
            continue
        (entries if r["leg"] == dro.ENTRY else exits)[(r["session"], r["idea_id"])] = {**dict(r), "filled": filled}
    closed: list[tuple] = []
    open_risk: float | None = 0.0
    open_lots: float | None = 0.0
    for key, entry in entries.items():
        side = json.loads(entry["request_json"] or "{}").get("transaction_type")
        out = exits.get(key)
        if out is not None:
            closed.append((out["filled"], key[0], dro.side_sign(side) * (out["average_price"] - entry["average_price"])
                           * entry["quantity"]))
        elif key[0] == session:
            body = json.loads(entry["response_json"] or "{}") or {}
            inputs = ((body.get("pre_trade") or {}).get("risk") or {}).get("inputs") or {}
            risk, lots = inputs.get("risk_rupees"), inputs.get("lots")
            open_risk = None if open_risk is None or risk is None else open_risk + float(risk)
            open_lots = None if open_lots is None or lots is None else open_lots + float(lots)
    day = sum(pnl for _, s, pnl in closed if s == session)
    peak = running = 0.0
    for _, _, pnl in sorted(closed):
        running += pnl
        peak = max(peak, running)
    return {"kill_switch": limits["kill_switch"], "loss_today_rupees": round(max(0.0, -day), 2),
            "drawdown_rupees": round(peak - running, 2),
            "open_risk_rupees": None if open_risk is None else round(open_risk, 2), "open_lots": open_lots}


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
    out["pre_trade"] = (out["response"] or {}).get("pre_trade")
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


# -- reconciliation on the dry-run record ---------------------------------------------------------------------------------
def _record_of(row: dict) -> dict | None:
    """One stored SIMULATED order as the reconciliation plan's record (a GTT has no order and no tag: not matched here)."""
    if row["form"] != "ORDER":
        return None
    req = json.loads(row["request_json"] or "{}")
    return {"tag": req.get("tag"), "tradingsymbol": req.get("tradingsymbol"), "transaction_type": req.get("transaction_type"),
            "quantity": req.get("quantity"), "price": req.get("price"), "status": row["status"],
            "sent_at": dro._at(row["send_at"]), "order_id": None}


def simulated_book(rows: list[dict]) -> list[dict]:
    """The order book the dry-run record implies: each stored response's ``order`` (Kite's order-book shape, SIMULATED)."""
    out = []
    for row in rows:
        body = json.loads(row["response_json"]) if row.get("response_json") and row["outcome"] == SIMULATED else {}
        order = body.get("order")
        if order:
            out.append({k: order.get(k) for k in ("order_id", "tag", "tradingsymbol", "transaction_type", "quantity", "price",
                                                  "status")})
    return out


def reconcile_day(repo, session: str, now: datetime, broker_orders: list[dict] | None = None) -> dict:
    """The reconciliation plan on the day's dry-run record. ``broker_orders`` None = the simulated book the record itself
    implies (a self-check of the record: unique tags, one order per tag, the same fields); a fake book can be passed to
    drill the mismatch classes. No broker is read."""
    with repo.connect() as conn:
        rows = stored(conn, session)
    records = [r for r in (_record_of(x) for x in rows if x["outcome"] == SIMULATED) if r]
    book = simulated_book(rows) if broker_orders is None else broker_orders
    return _envelope(session=session, **order_reconcile.reconcile(records, book, now))
