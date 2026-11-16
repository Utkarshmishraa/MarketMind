"""T-3420 (owner 12 Nov 2026 23:00): the SHADOW GTT plan of each open leg on the primary account (Account A).

For every open leg (option buy or sell, futures, equity) the plan is the set of Kite GTTs the system WOULD place right
after entry: one two-leg OCO per lot, its lower and upper triggers the leg's rule stop and one of its rule targets
(lot 1 -> T1, lot 2 -> T2, ...). As the price runs, the plan's stop moves (a "would modify" event, never looser); when a
real price later crosses a plan trigger, the plan records the exit it would have had at that price, after charges. The
Trades page shows the plan beside the owner's own GTTs and exits ("You vs system").

SHADOW ONLY: nothing here places, modifies or cancels an order or a GTT. No Kite write exists for it and none may be
added here (tests/ops/test_t2498_no_order_path.py); the plan is a record in the Tracker store.

Kite's GTT shape (Kite Connect v3 "GTT", https://kite.trade/docs/connect/v3/gtt/, retrieved 2026-11-12):
  type        "single" (one trigger value, the first order runs when it is reached) or "two-leg" (OCO: two trigger
              values; when either is reached its order runs and the other is cancelled)
  condition   {exchange, tradingsymbol, trigger_values: [..], last_price: the instrument's last price at placement}
  orders      [{exchange, tradingsymbol, transaction_type BUY|SELL, quantity, order_type "LIMIT", product, price}],
              the array index matching the trigger value's index; ``price`` is the LIMIT price the order runs at
  modify      the same parameters sent again for the trigger's id (the plan's "would modify" event)
  The docs' two-leg sample lists trigger_values ascending ([702, 798]) with last_price (742) between them; the plan keeps
  that rule: an OCO is placeable only while the last price lies strictly between its two triggers (otherwise one side
  would run at once). Zerodha support, GTT FAQ
  (https://support.zerodha.com/category/trading-and-markets/gtt/articles/what-is-the-good-till-triggered-gtt-feature,
  retrieved 2026-11-12): a sell GTT's limit price sits below its trigger and a buy GTT's above, for a better fill; OCO
  in F&O; index F&O GTTs take product NRML. A trigger is a price crossing; a LIMIT order may then fill at its limit or
  not at all. The plan's shadow exit is the price that crossed the trigger (labelled), never a fill.

Settings: config/tracker.yaml ``tracker.gtt_plan`` (UNCALIBRATED, ARCHITECT). Pure functions apart from ``record``
(one INSERT per event into the Tracker store) and ``load_config``."""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from shared.contracts.kite_session import PRIMARY_ACCOUNT
from trades.personal_rules import _iso
from shared.contracts.numeric import parse_number

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
KITE_GTT_DOC = {"url": "https://kite.trade/docs/connect/v3/gtt/", "title": "Kite Connect v3: GTT",
                "retrieved": "2026-11-12"}
ZERODHA_GTT_FAQ = {"url": "https://support.zerodha.com/category/trading-and-markets/gtt/articles/"
                          "what-is-the-good-till-triggered-gtt-feature",
                   "title": "Zerodha support: What is the Good Till Triggered (GTT) feature", "retrieved": "2026-11-12"}
SHADOW_LABEL = "System plan, shadow only: MarketMind places no GTT and no order"
WOULD_PLACE, WOULD_MODIFY, WOULD_TRIGGER = "WOULD_PLACE", "WOULD_MODIFY", "WOULD_TRIGGER"
EXIT_BASIS = "the price that crossed the trigger (a LIMIT order may fill at its limit or not at all)"

Charges = Callable[[float, float, float], "float | None"]


def load_config(path: Path | str | None = None) -> dict | None:
    """``tracker.gtt_plan`` or None (missing, switched off or invalid: no plan is built)."""
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("tracker") or {}).get("gtt_plan") or {}
    except (OSError, ValueError):
        return None
    cfg = {"enabled": raw.get("enabled") is True, "trail_step_r": parse_number(raw.get("trail_step_r")),
           "limit_buffer_pct": parse_number(raw.get("limit_buffer_pct")), "tick": parse_number(raw.get("tick"))}
    if not cfg["enabled"] or any(cfg[k] is None or cfg[k] <= 0 for k in ("trail_step_r", "tick")) \
            or cfg["limit_buffer_pct"] is None or cfg["limit_buffer_pct"] < 0:
        return None
    return cfg


def _sign(side: Any) -> int:
    return -1 if str(side or "").upper() == "SELL" else 1


def _round_tick(value: float, tick: float, direction: int = 0) -> float:
    """Round to the price step: direction -1 down, +1 up, 0 nearest."""
    steps = value / tick
    steps = math.floor(steps + 1e-9) if direction < 0 else math.ceil(steps - 1e-9) if direction > 0 else round(steps)
    return round(steps * tick, 2)


def target_of_lots(lots: int, n_targets: int) -> list[int]:
    """Which target (0-based) each lot's OCO carries. Lots <= targets: lot i -> target i (the first ``lots`` targets).
    More lots than targets: as even as possible, the extra lots on the earliest targets (5 lots, 3 targets -> T1 T1 T2
    T2 T3)."""
    if lots <= 0 or n_targets <= 0:
        return []
    if lots <= n_targets:
        return list(range(lots))
    base, extra = divmod(lots, n_targets)
    out: list[int] = []
    for t in range(n_targets):
        out += [t] * (base + (1 if t < extra else 0))
    return out


def limit_price(trigger: float, exit_side: str, cfg: dict, tick: float) -> float:
    """The GTT order's LIMIT price: past the trigger toward a fill (a SELL below it, a BUY above it)."""
    pct = cfg["limit_buffer_pct"] / 100.0
    if exit_side == "SELL":
        return max(tick, _round_tick(trigger * (1 - pct), tick, -1))
    return _round_tick(trigger * (1 + pct), tick, 1)


def kite_gtt(pos: dict, quantity: float, stop: float, target: float, last_price: float | None, cfg: dict,
             tick: float) -> dict:
    """The two-leg OCO body Kite's GTT API takes (shape only: it is never sent). trigger_values ascending, each order at
    the index of its trigger."""
    exit_side = "SELL" if _sign(pos.get("side")) > 0 else "BUY"
    low, high = sorted((stop, target))
    order = lambda trigger: {"exchange": pos.get("exchange"), "tradingsymbol": pos.get("tradingsymbol"),  # noqa: E731
                             "transaction_type": exit_side, "quantity": int(quantity), "order_type": "LIMIT",
                             "product": pos.get("product"), "price": limit_price(trigger, exit_side, cfg, tick)}
    return {"type": "two-leg",
            "condition": {"exchange": pos.get("exchange"), "tradingsymbol": pos.get("tradingsymbol"),
                          "trigger_values": [low, high], "last_price": last_price},
            "orders": [order(low), order(high)]}


def placeable(gtt: dict) -> tuple[bool, str | None]:
    """Kite's OCO with the last price strictly between its two triggers (the docs' sample); else one side runs at once."""
    low, high = gtt["condition"]["trigger_values"]
    last = parse_number(gtt["condition"].get("last_price"))
    if last is None:
        return False, "no last price to place it against"
    if not low < last < high:
        return False, f"the price {last:g} is not between the stop and the target"
    return True, None


def _event(kind: str, at: datetime, price: float | None, lot: int | None, trigger: float | None, text: str,
           **detail: Any) -> dict:
    return {"kind": kind, "at": _iso(at), "price": price, "lot": lot, "trigger": trigger, "text": text,
            **({"detail": detail} if detail else {})}


def build(pos: dict, now: datetime, cfg: dict) -> dict | None:
    """The plan right after entry, from the leg's rule levels (``levels.stop`` and ``levels.targets``), or None while
    they are not known. Lots go to targets by ``target_of_lots``; the lots that share a target are ONE OCO of their
    combined quantity (3 lots, 3 targets: three OCOs of one lot; 5 lots: T1 2 lots, T2 2 lots, T3 1 lot). Equity has
    no lot size: one share counts as one lot. Each plan row is called a lot leg ("Lot 1" = the T1 OCO)."""
    levels = pos.get("levels") or {}
    if levels.get("status") != "AVAILABLE":
        return None
    sign = _sign(pos.get("side"))
    entry = parse_number(pos.get("anchor_entry")) if parse_number(pos.get("anchor_entry")) is not None else parse_number(pos.get("avg_price"))
    stop = parse_number(levels.get("stop"))
    targets = [t for t in (parse_number(v) for v in levels.get("targets") or []) if t is not None]
    qty = abs(parse_number(pos.get("quantity")) or 0)
    lot = parse_number(pos.get("lot_size")) or 1.0
    if entry is None or stop is None or not targets or not qty or sign * (entry - stop) <= 0:
        return None
    tick = parse_number(pos.get("tick_size")) or cfg["tick"]
    lots = max(1, int(round(qty / lot)))
    lot_qty = qty / lots
    ltp = parse_number(pos.get("ltp"))
    plan_lots, events = [], []
    assigned = target_of_lots(lots, len(targets))
    groups = [(t, assigned.count(t)) for t in sorted(set(assigned))]
    for n, (t, count) in enumerate(groups, start=1):
        gtt = kite_gtt(pos, lot_qty * count, stop, targets[t], ltp, cfg, tick)
        ok, why = placeable(gtt)
        row = {"n": n, "lots": count, "quantity": lot_qty * count, "target_name": f"T{t + 1}", "target": targets[t],
               "stop": stop,
               "state": "OPEN" if ok else "NOT_PLACED", "reason": why, "gtt": gtt, "exit": None}
        plan_lots.append(row)
        events.append(_event(WOULD_PLACE, now, ltp, n, stop,
                             f"Lot {n}: stop {stop:g} / {row['target_name']} {targets[t]:g}" if ok
                             else f"Lot {n}: would not place ({why})", target=targets[t], placed=ok))
    return {"version": 1, "built_at": _iso(now), "account": PRIMARY_ACCOUNT, "side": pos.get("side"), "entry": entry,
            "initial_stop": stop, "trail_stop": stop, "risk": abs(entry - stop), "peak": entry, "quantity": qty,
            "lots": plan_lots, "events": events, "tick": tick, "label": SHADOW_LABEL,
            "sources": [KITE_GTT_DOC, ZERODHA_GTT_FAQ]}


def _exit(lot: dict, price: float, now: datetime, how: str, entry: float, sign: int, charges: Charges | None) -> dict:
    gross = round(sign * (price - entry) * lot["quantity"], 2)
    cost = charges(entry, price, lot["quantity"]) if charges else None
    return {"at": _iso(now), "price": price, "how": how, "gross": gross, "charges": cost,
            "net": round(gross - cost, 2) if cost is not None else None, "basis": EXIT_BASIS}


def step(plan: dict, ltp: float | None, now: datetime, cfg: dict, charges: Charges | None = None) -> list[dict]:
    """One price read against the plan (mutates ``plan``, returns the new events). First the triggers in force (a stop
    or target crossed: the lot exits at that price, after charges), then the trail: each ``trail_step_r`` R the best
    price runs past the entry moves the stop of every open lot by the same distance, only ever toward the price."""
    if ltp is None:
        return []
    sign, entry, events = _sign(plan.get("side")), plan["entry"], []
    for lot in plan["lots"]:
        if lot["state"] != "OPEN":
            continue
        how = ("STOP" if sign * (ltp - lot["stop"]) <= 0 else "TARGET" if sign * (ltp - lot["target"]) >= 0 else None)
        if how is None:
            continue
        lot["exit"] = _exit(lot, ltp, now, how, entry, sign, charges)
        lot["state"] = "EXITED"
        trigger = lot["stop"] if how == "STOP" else lot["target"]
        events.append(_event(WOULD_TRIGGER, now, ltp, lot["n"], trigger,
                             f"Lot {lot['n']}: {'stop' if how == 'STOP' else lot['target_name']} {trigger:g} "
                             f"crossed at {ltp:g}", how=how, net=lot["exit"]["net"], gross=lot["exit"]["gross"]))
    plan["peak"] = ltp if sign * (ltp - plan["peak"]) > 0 else plan["peak"]
    open_lots = [lot for lot in plan["lots"] if lot["state"] == "OPEN"]
    unit = cfg["trail_step_r"] * plan["risk"]
    run = sign * (plan["peak"] - entry)
    if open_lots and unit > 0 and run >= unit:
        steps = math.floor(run / unit + 1e-9)
        candidate = _round_tick(plan["initial_stop"] + sign * steps * unit, plan["tick"], -sign)
        if sign * (candidate - plan["trail_stop"]) > 0 and sign * (ltp - candidate) > 0:   # never looser, never at once
            previous = plan["trail_stop"]
            plan["trail_stop"] = candidate
            for lot in open_lots:
                lot["stop"] = candidate
                tick = plan["tick"]
                lot["gtt"] = kite_gtt({"side": plan["side"], **{k: lot["gtt"]["condition"].get(k) for k in
                                                                ("exchange", "tradingsymbol")},
                                       "product": lot["gtt"]["orders"][0].get("product")},
                                      lot["quantity"], candidate, lot["target"], ltp, cfg, tick)
            events.append(_event(WOULD_MODIFY, now, ltp, None, candidate,
                                 f"Stop {previous:g} → {candidate:g} on {len(open_lots)} open lot"
                                 f"{'s' if len(open_lots) > 1 else ''} (best price {plan['peak']:g})",
                                 previous=previous, lots=[lot["n"] for lot in open_lots]))
    plan["events"].extend(events)
    return events


def advance(plan: dict | None, pos: dict, now: datetime, cfg: dict, charges: Charges | None = None,
            price_ok: bool = True) -> tuple[dict | None, list[dict]]:
    """The tracker hook's one call: build the plan the first time the leg's rule levels are known, then step it with
    the leg's price (only a price ``price_ok`` says is a trade of today)."""
    events: list[dict] = []
    if plan is None:
        plan = build(pos, now, cfg)
        if plan is None:
            return None, []
        events += list(plan["events"])
    if price_ok:
        events += step(plan, parse_number(pos.get("ltp")), now, cfg, charges)
    return plan, events


def charges_for(pos: dict, costs_cfg: dict | None) -> Charges:
    """Round-trip charges of one plan lot (config/costs.yaml through fills_basis.charges, one order per side,
    labelled so); None when the rates are unknown."""
    from trades import fills_basis
    sign = _sign(pos.get("side"))

    def charges(entry: float, exit_: float, qty: float) -> float | None:
        open_v, close_v = entry * qty, exit_ * qty
        buy, sell = (open_v, close_v) if sign > 0 else (close_v, open_v)
        out = fills_basis.charges(pos.get("kind"), pos.get("product"), buy, sell, [open_v, close_v], costs_cfg,
                                  "PLAN_ONE_ORDER_PER_SIDE", exchange=pos.get("exchange"),
                                  tradingsymbol=pos.get("tradingsymbol"))
        return parse_number(out.get("total"))
    return charges


def owner_gtts(broker_gtt: dict | None) -> dict:
    """Your own Kite GTTs on this leg (the GET /gtt/triggers read the tracker already makes): stop and target triggers."""
    gtt = broker_gtt or {}
    triggers = gtt.get("triggers") or []
    stops = [t["trigger"] for t in triggers if t.get("label") == "STOP_TRIGGER"]
    targets = [t["trigger"] for t in triggers if t.get("label") == "TARGET_TRIGGER"]
    word = ("not read" if gtt.get("status") in (None, "UNAVAILABLE") else "none" if not triggers else "set")
    return {"word": word, "stops": stops, "targets": targets, "count": len({t.get("id") for t in triggers})}


def compare(plan: dict | None, you: dict, ltp: float | None, charges: Charges | None = None) -> dict | None:
    """You vs system on the plan's quantity. ``you``: {exit_price (None while open), net (after charges; an open leg's
    estimated at ``ltp``), open}. A plan lot still open is marked at ``ltp`` (estimated, labelled); a lot the plan could
    not place counts as held like yours (exit at your exit price, or ``ltp`` while open)."""
    if not plan:
        return None
    sign, entry = _sign(plan.get("side")), plan["entry"]
    nets, exits, open_lots = [], [], 0
    for lot in plan["lots"]:
        if lot["state"] == "EXITED":
            price, net = lot["exit"]["price"], lot["exit"]["net"]
        else:
            price = parse_number(you.get("exit_price")) if lot["state"] == "NOT_PLACED" and not you.get("open") else ltp
            open_lots += lot["state"] == "OPEN"
            if price is None:
                return {"state": "unknown", "help": "No price yet to value the plan's open lots."}
            gross = sign * (price - entry) * lot["quantity"]
            cost = charges(entry, price, lot["quantity"]) if charges else None
            net = round(gross - cost, 2) if cost is not None else None
        exits.append((price, lot["quantity"]))
        nets.append(net)
    qty = sum(q for _, q in exits)
    system_net = round(sum(nets), 2) if nets and None not in nets else None
    system_exit = round(sum(p * q for p, q in exits) / qty, 2) if qty else None
    you_net = parse_number(you.get("net"))
    diff = round(system_net - you_net, 2) if system_net is not None and you_net is not None else None
    word = ("not known" if diff is None else "system better" if diff > 0 else "you better" if diff < 0 else "same")
    return {"state": "ok", "you": {"exit_price": parse_number(you.get("exit_price")), "net": you_net, "open": bool(you.get("open"))},
            "system": {"exit_price": system_exit, "net": system_net, "open_lots": open_lots},
            "difference": diff, "word": word, "quantity": qty,
            "help": "After charges. The system's open lots and your open quantity are valued at the last price. "
                    "The system's exits are the prices that crossed its triggers, not fills."}


def view(plan: dict | None, you: dict, ltp: float | None, broker_gtt: dict | None,
         charges: Charges | None = None) -> dict | None:
    """The Trades page block: lots, current trail stop, last events, owner's GTTs, You vs system."""
    if not plan:
        return None
    return {"label": plan.get("label"), "built_at": plan.get("built_at"), "trail_stop": plan.get("trail_stop"),
            "initial_stop": plan.get("initial_stop"), "peak": plan.get("peak"),
            "lots": [{"n": lot["n"], "lots": lot.get("lots", 1), "quantity": lot["quantity"], "target_name": lot["target_name"],
                      "target": lot["target"], "stop": lot["stop"], "state": lot["state"], "reason": lot.get("reason"),
                      "exit": lot.get("exit"), "triggers": lot["gtt"]["condition"]["trigger_values"],
                      "limits": [o["price"] for o in lot["gtt"]["orders"]]} for lot in plan.get("lots") or []],
            "events": list(plan.get("events") or [])[-12:], "yours": owner_gtts(broker_gtt),
            "vs": compare(plan, you, ltp, charges)}


def leg_view(pos: dict, contract: dict, costs_cfg) -> dict | None:
    """T-3420: the leg's shadow GTT plan block (trades/gtt_plan.view) with "You vs system": a closed leg's own exit and
    net after charges; an open leg's since-entry gross less the estimated exit charges at the last price."""
    plan = pos.get("gtt_plan")
    if not plan:
        return None
    charges = charges_for(pos, costs_cfg)
    ltp = parse_number(pos.get("ltp"))
    if pos.get("status") == "OPEN":
        gross, entry, qty = parse_number(contract.get("gross_since_entry")), parse_number(pos.get("avg_price")), abs(parse_number(pos.get("quantity")) or 0)
        cost = charges(entry, ltp, qty) if None not in (entry, ltp) and qty else None
        you = {"exit_price": None, "open": True,
               "net": round(gross - cost, 2) if gross is not None and cost is not None else None}
    else:
        you = {"exit_price": parse_number(pos.get("exit_price")), "open": False, "net": parse_number(contract.get("net_since_entry"))}
    return view(plan, you, ltp, pos.get("broker_gtt"), charges)


def record(conn, position_id: str, events: list[dict], seq_from: int) -> None:
    """Write each new shadow event to the Tracker store (gtt_shadow_events; migration 12). ``seq_from`` = the index of
    the first new event in the plan's own event list, so a re-run writes nothing twice."""
    for i, e in enumerate(events):
        conn.execute("INSERT OR IGNORE INTO gtt_shadow_events (event_id, position_id, seq, kind, at, lot, price, "
                     "trigger_price, payload) VALUES (?,?,?,?,?,?,?,?,?)",
                     (f"{position_id}|{seq_from + i}", position_id, seq_from + i, e["kind"], e["at"], e.get("lot"),
                      e.get("price"), e.get("trigger"), json.dumps(e, sort_keys=True, allow_nan=False)))


def day_summary(rows: list[dict]) -> list[dict]:
    """History's "System GTT plan vs you" per day: the closed legs of each day that had a plan (``row['gtt']`` = the
    compare block), your net and the system's, summed."""
    days: dict[str, dict] = {}
    for r in rows:
        vs = r.get("gtt")
        if not r.get("day") or not isinstance(vs, dict) or vs.get("state") != "ok":
            continue
        d = days.setdefault(r["day"], {"day": r["day"], "legs": 0, "you": 0.0, "system": 0.0, "unknown": 0})
        d["legs"] += 1
        if vs["you"]["net"] is None or vs["system"]["net"] is None:
            d["unknown"] += 1
            continue
        d["you"] = round(d["you"] + vs["you"]["net"], 2)
        d["system"] = round(d["system"] + vs["system"]["net"], 2)
    out = []
    for d in sorted(days.values(), key=lambda d: d["day"], reverse=True):
        d["difference"] = round(d["system"] - d["you"], 2)
        d["word"] = "system better" if d["difference"] > 0 else "you better" if d["difference"] < 0 else "same"
        out.append(d)
    return out
