"""Owner 11 Nov 2026 ("Trades used to show more information"): the open position's facts the old Trades card and trade
file showed, served again with each open row of the Trades view (trades/view_parts.py open_row), all the tracker's:

* ``risk``: the money at the stop in force ("₹4,200 to stop", or "stop keeps ₹1,800", or why it is not known) and the
  trade R now;
* ``chips``: expires today / in N sessions (near expiry), the MIS square-off time, carried;
* ``booked``: money already booked from lots sold (not in the open figure); ``estimate`` when the P&L is estimated
  from the average entry because the fills were not stored;
* ``file``: the trade file's cards: the targets with the ones reached, your stop moves, the profit steps per lot, the
  carry facts (expiry, holding cost, gap), the broker GTT, the time facts (plan exit, square-off, expires today), the
  state line, the product reconciliation and the last events; T-3772: the carry check (trades/carry_check.py).

Pure functions over one positions item: no I/O, no clock. Read-only and advisory: nothing here places, modifies or
cancels an order, and nothing blocks (D-006)."""
from __future__ import annotations

from typing import Any

from shared.contracts.numeric import parse_number
from trades.personal_rules import _fmt_price, under_average

NEAR_EXPIRY_SESSIONS = 3   # an expiry within this many sessions is a chip on the card (the old card's rule)
EVENTS_KEPT = 20           # the newest events in the file (the rest stay in the trade's record)


def _money(value: float) -> str:
    return f"₹{abs(value):,.0f}"


def risk(item: dict) -> dict:
    """{state: at_risk | keeps | unknown | no_stop, value, stop, text, help, r_now}: the money at the stop in force
    (tracker risk_now: from the average entry, charges and slippage in).

    T-3876 (17 Nov 2026, NIFTY JAN FUT: stop 24,810 on the card, "₹34,280 to stop" read as the distance from the price
    25,770): the figure is the result FROM THE AVERAGE ENTRY if the stop fills, so the text names that stop ("lost at stop
    24,810", "stop 24,810 keeps") and the help says the basis; ``stop`` is the same stop in force the row shows."""
    r = item.get("risk_now") if isinstance(item.get("risk_now"), dict) else {}
    r_now = parse_number(r.get("r_multiple_now"))
    stop = parse_number(r.get("stop"))
    if stop is None:
        return {"state": "no_stop", "value": None, "stop": None, "text": "No stop", "r_now": r_now}
    at = _fmt_price(stop)
    entry = parse_number(item.get("avg_price"))
    basis = f"from your average entry {_fmt_price(entry)}" if entry is not None else "from your average entry"
    value = parse_number(r.get("risk_at_stop"))
    gross = parse_number(r.get("gross_at_stop"))
    if value is None and gross is not None:
        # owner 12 Nov 2026 (NIFTY JAN FUT "Risk not known ... modelled for options only"): the charges are not modelled
        # for this leg, but side x (stop - average entry) x quantity is known: shown, named before charges (value stays
        # None, so no figure reads as the after-charges risk)
        help_ = "; ".join(x for x in (f"side x (stop {at} - average entry) x quantity, before charges", r.get("reason"))
                          if x)
        if gross >= 0:
            return {"state": "keeps", "value": None, "stop": stop, "text": f"Stop {at} keeps {_money(gross)} before charges",
                    "help": help_, "r_now": r_now}
        return {"state": "at_risk", "value": None, "stop": stop, "text": f"{_money(gross)} lost at stop {at} before charges",
                "help": help_, "r_now": r_now}
    if value is None:
        return {"state": "unknown", "value": None, "stop": stop, "text": "Risk not known",
                "help": r.get("reason") or r.get("text") or "The tracker did not send the risk at the stop.", "r_now": r_now}
    help_ = f"If the stop {at} fills: the result {basis}, charges and slippage in."
    if value <= 0:
        return {"state": "keeps", "value": value, "stop": stop, "text": f"Stop {at} keeps {_money(value)}", "help": help_,
                "r_now": r_now}
    return {"state": "at_risk", "value": value, "stop": stop, "text": f"{_money(value)} lost at stop {at}", "help": help_,
            "r_now": r_now}


def chips(item: dict) -> list[dict]:
    """The card's chips that matter now: expiry near, the MIS square-off, carried from an earlier session."""
    tf = item.get("time_facts") if isinstance(item.get("time_facts"), dict) else {}
    out = []
    left = parse_number(tf.get("dte_trading"))
    if tf.get("expires_today"):
        out.append({"key": "expiry", "text": "Expires today", "tone": "act"})
    elif left is not None and left <= NEAR_EXPIRY_SESSIONS:
        out.append({"key": "expiry", "text": f"Expires in {left:.0f} session{'' if left == 1 else 's'}", "tone": "info"})
    if tf.get("mis_applies") and tf.get("mis_square_off_at"):
        out.append({"key": "square_off", "text": f"Square-off {str(tf['mis_square_off_at'])[11:16]}", "tone": "act"})
    if item.get("carried"):
        out.append({"key": "carried", "text": "Carried", "tone": "info"})
    return out


def booked(item: dict) -> str | None:
    """'booked ₹1,200 today, ₹300 earlier': money from lots already sold (not in the open figure, never lost)."""
    today, earlier = parse_number(item.get("booked_today")) or 0.0, parse_number(item.get("booked_earlier")) or 0.0
    parts = [f"{'+' if v > 0 else '-'}{_money(v)} {w}" for v, w in ((today, "today"), (earlier, "earlier")) if v]
    return f"booked {', '.join(parts)}" if parts else None


def estimate(item: dict) -> str | None:
    """The P&L is estimated from the average entry (fills not stored): say so, with the net if closed now."""
    if not str(item.get("gross_since_entry_basis") or "").startswith("ESTIMATE"):
        return None
    net = parse_number(item.get("net_since_entry_estimate"))
    tail = f"; if closed now about {'+' if net >= 0 else '-'}{_money(net)} after estimated charges" if net is not None else ""
    return f"Estimate from your average entry (fills not stored for this trade), before charges{tail}"


def partial_exit(item: dict) -> str | None:
    """'held 1 of 3 lots · realised +₹2,140 net · open +₹600 gross' for a position partly sold (the old file's line):
    the lots still held against the most held, what the sold lots made after their exit charges, and the open part."""
    qty, most, lot = parse_number(item.get("quantity")), parse_number(item.get("max_quantity")), parse_number(item.get("lot_size"))
    realised = parse_number(item.get("realised"))
    if str(item.get("status") or "OPEN").upper() != "OPEN" or ((most is None or qty is None or most <= abs(qty)) and not realised):
        return None
    qty = abs(qty) if qty is not None else None
    charges = parse_number((item.get("risk_inputs") or {}).get("partial_exit_charges")) if isinstance(item.get("risk_inputs"), dict) else None
    held = (f"held {qty / lot:,.0f} of {most / lot:,.0f} lots" if lot and qty is not None and most is not None
            else f"held qty {qty:,.0f} of {most:,.0f}" if qty is not None and most is not None else "held not known")
    sign = lambda v: f"{'+' if v >= 0 else '-'}{_money(v)}"   # noqa: E731
    sold = (f"realised {sign(realised - charges)} net" if realised is not None and charges is not None
            else f"realised {sign(realised)} gross (exit charges not known)" if realised is not None else "realised not known")
    open_ = parse_number(item.get("unrealised")) if parse_number(item.get("unrealised")) is not None else parse_number(item.get("pnl"))
    return " · ".join([held, sold, f"open {sign(open_)} gross" if open_ is not None else "open not known"])


def target_hits(item: dict) -> dict[int, dict]:
    """{target number: its recorded hit {n, at, level, traded}} of one leg: the tracker's ``level_hits.targets``
    (personal_rules.recorded_hits: a LIST of hits, each with its number ``n``). T-3887 (live 17 Nov: every passed
    target of the ladder and of Ask's own-trade facts had no hit time): the list was read as a {number: hit} mapping,
    a shape the tracker never serves, so no hit was ever found."""
    hits = (item.get("level_hits") or {}).get("targets") if isinstance(item.get("level_hits"), dict) else None
    return {h["n"]: h for h in hits or [] if isinstance(h, dict) and isinstance(h.get("n"), int)} \
        if isinstance(hits, list) else {}


def targets(item: dict) -> list[dict]:
    """Each target with the time it was reached (the recorded level hits), so a level reached and left is never shown
    as still to come. T-4031 (live 19 Nov: "Target 1 reached 09:45 · 183.75" under the 184.61 entry, at a negative
    net): a target at or under the average entry after adds (personal_rules.under_average, the verdict's rule) carries
    no 'reached' time, whatever an earlier event recorded; ``under_average`` says why."""
    levels = item.get("levels") if isinstance(item.get("levels"), dict) else {}
    hits = target_hits(item)
    sign = -1 if str(item.get("side") or "").upper() == "SELL" else 1
    out = []
    for n, value in enumerate(levels.get("targets") or [], start=1):
        price = parse_number(value)
        if price is None:
            continue
        if under_average(price, item.get("avg_price"), sign):
            out.append({"n": n, "price": price, "hit_at": None, "under_average": True})
            continue
        out.append({"n": n, "price": price, "hit_at": (hits.get(n) or {}).get("at")})
    # owner 12 Nov 2026 ("Nifty fut targets are not available"): the targets the rule's extension will add after the
    # last one is reached (trades.target_extension.planned), shown from the start and labelled planned
    plan = levels.get("planned") if isinstance(levels.get("planned"), dict) else {}
    start = plan.get("from_n") if isinstance(plan.get("from_n"), int) else len(out) + 1
    for n, value in enumerate(plan.get("targets") or [], start=start):
        price = parse_number(value)
        if price is not None and not any(t["n"] == n for t in out):
            out.append({"n": n, "price": price, "hit_at": None, "planned": True, "label": plan.get("label")})
    return out


def _pick(block: Any, keys: tuple) -> dict | None:
    return {k: block.get(k) for k in keys if block.get(k) is not None} if isinstance(block, dict) else None


def file_facts(item: dict) -> dict:
    """The open trade file's cards (see the module note); a block the tracker did not send is absent."""
    plan = item.get("user_plan") if isinstance(item.get("user_plan"), dict) else {}
    steps = item.get("profit_steps") if isinstance(item.get("profit_steps"), dict) else {}
    events = [e for e in item.get("events") or [] if isinstance(e, dict)]
    return {
        "targets": targets(item),
        "stop_moves": [m for m in plan.get("moves") or [] if isinstance(m, dict)],
        "profit_steps": {"steps": [s for s in steps.get("steps") or [] if isinstance(s, dict)],
                         "underlying_label": steps.get("underlying_label")} if steps.get("steps") else None,
        # T-3400: an expired contract (T-3398) has no expiry-today, plan-exit or MIS clock left (live 12 Nov: the
        # settled SENSEX leg still showed 'Expires today' and 'Plan exit in 0 min')
        "time": None if isinstance(item.get("expired"), dict) else _pick(item.get("time_facts"), (
            "plan_exit_applies", "carry", "expires_today", "expiry_note", "dte_trading", "plan_exit_at",
            "minutes_to_plan_exit", "mis_applies", "mis_square_off_at", "mis_note", "auto_square_off_charge")),
        "gtt": _pick(item.get("broker_gtt"), ("status", "triggers", "stop", "target", "label")),
        "state_line": item.get("state_line"), "partial": partial_exit(item),
        "reconciliation": _pick(item.get("product_reconciliation"), ("from_product", "to_product")),
        "events": [{"type": e.get("type"), "at": e.get("at"), "price": parse_number(e.get("price")),
                    "summary": e.get("summary") or None} for e in events[-EVENTS_KEPT:]],
        "lot_size": parse_number(item.get("lot_size")), "expiry": item.get("expiry"),
        # T-3772: the carry check (gap risk tonight, events before the next open, decay to the next open, your hold
        # rule), the newest stored read with its time; none on an expired contract
        "carry_check": None if isinstance(item.get("expired"), dict) or not isinstance(item.get("carry_check"), dict)
        else item["carry_check"],
    }
