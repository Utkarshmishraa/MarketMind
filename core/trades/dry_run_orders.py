"""T-4130 (owner 19 Nov 2026 night, algo readiness before the static IP): THE ONE OWNER OF ORDER INTENTS.

For every idea the paper ledger entered or exited, this module builds the exact Kite Connect order request a live
system would send (and the stop-loss order or GTT that would protect it), answers it with a Kite-shaped response
labelled SIMULATED, and decides whether the safety rules let it through. It SENDS NOTHING:
  * no live mode exists here: ``MODES`` is ("DRY_RUN",); the kill switch (config ``dry_run_only``, default true) can
    only refuse, never switch anything on;
  * this module imports no HTTP client, no socket and no Kite client, and calls no Kite client method
    (trades/tests/test_t4130_dry_run_orders.py reads its source; tests/ops/test_t2498_no_order_path.py covers every file);
  * a request is a plain dict: the shape Kite would take, kept as evidence in the Tracker store (trades/dry_run_book.py).

Kite's order request (Kite Connect v3 "Orders", https://kite.trade/docs/connect/v3/orders/, the field list as read for
config/kite_api_catalogue.yaml on 2026-11-12, row order_place; not re-read on 19 Nov: no network in this build):
  variety (path)     regular here (amo / co / iceberg / auction are not used)
  exchange           NSE, BSE, NFO, BFO, ...: NFO for NSE F&O, BFO for SENSEX / BANKEX F&O, NSE for cash stocks
  tradingsymbol      the instrument's trading symbol
  transaction_type   BUY or SELL
  quantity           units (for F&O: lots x the lot size), here lots x the lot size the ledger recorded on that date
  product            CNC (cash delivery), NRML (F&O carry), MIS (intraday)
  order_type         MARKET, LIMIT, SL (stop-loss limit), SL-M; the intents here build LIMIT and SL only (no MARKET:
                     no market order is sent unprotected). The request builder ALSO takes MARKET and SL-M, but only with
                     ``market_protection`` -1 or above 0 up to 100 (0 is rejected by Kite; order_controls states the rule)
  market_protection  MARKET and SL-M only (Kite docs, read 21 Nov 2026); LIMIT and SL carry none
  price              the LIMIT price (SL: the limit after the trigger)
  trigger_price      the SL trigger (0 for LIMIT)
  validity           DAY (IOC / TTL not used)
  disclosed_quantity 0 = all of it shown
  tag                optional, "alphanumeric, max 20 chars" per the docs: MarketMind's own id of the idea and leg
GTT (Kite Connect v3 "GTT", https://kite.trade/docs/connect/v3/gtt/, retrieved 2026-11-12): a held (NRML / CNC) position
is protected by a two-leg OCO (stop and first target) in the one GTT shape of trades/gtt_plan.py (kite_gtt).

Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only; stages 1-2 wait for the readiness gate): every order also passes
the pre-trade checks (trades/order_controls.py: session, price band, tick, freeze quantity, market protection, tag), the rate
planner (trades/order_rate.py) and the risk engine (trades/risk_engine.py), run by ``Guard``; the verdict is stored beside the
request. A same-request duplicate ENTRY (identical contract, side, quantity, type and prices) is refused as well as a same-key one.

Pure functions only (no clock, no store, no I/O apart from ``load_config``)."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.numeric import parse_number
from trades import order_controls, order_rate, risk_engine
from trades.gtt_plan import _round_tick as round_tick, kite_gtt

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "tracker.yaml"
KITE_ORDERS_DOC = {"url": "https://kite.trade/docs/connect/v3/orders/", "title": "Kite Connect v3: Orders",
                   "retrieved": "2026-11-12",
                   "note": "field list as read for config/kite_api_catalogue.yaml (order_place); not re-read 19 Nov"}
KITE_GTT_DOC = {"url": "https://kite.trade/docs/connect/v3/gtt/", "title": "Kite Connect v3: GTT", "retrieved": "2026-11-12"}
KITE_LIMITS_DOC = {"url": "https://kite.trade/docs/connect/v3/exceptions/", "title": "Kite Connect v3: Exceptions and errors "
                   "(rate limits: orders 10 a second, 400 a minute, 5000 a day, 25 modifications per order)",
                   "retrieved": "2026-11-21"}
# The order request's fields, in the docs' order (the request dict carries exactly these keys, nothing else)
REQUEST_FIELDS = ("variety", "exchange", "tradingsymbol", "transaction_type", "quantity", "product", "order_type", "price",
                "trigger_price", "validity", "disclosed_quantity", "tag")
MARKET_FIELD = "market_protection"      # MARKET and SL-M requests only
MODES = ("DRY_RUN",)                      # the only mode: there is no live mode to switch on
MODE = MODES[0]
LABEL = "SIMULATED"
NOTE = "DRY RUN: MarketMind built this order and sent nothing; the response is SIMULATED from recorded data."
ENTRY, STOP, EXIT = "ENTRY", "STOP", "EXIT"
LEGS = (ENTRY, STOP, EXIT)
# Kite order statuses this simulation answers with (Kite Connect v3 "Orders": order statuses)
COMPLETE, OPEN_STATUS, TRIGGER_PENDING = "COMPLETE", "OPEN", "TRIGGER PENDING"
GTT_ACTIVE = "active"
# The paper ledger's fill bases that are a recorded quote (ideas/paper_ledger.py QUOTED_ENTRY / QUOTED_EXIT: the ideas
# API's contract): such a price is the next real tick; any other basis is a bar (candle) price.
QUOTED_BASES = frozenset({"ALERT_QUOTE", "TAPE", "LANE_ASK", "TAPE_BID_TOUCH", "TAPE_BID_AFTER"})
SETTLED_EXIT = "EXPIRY_SETTLEMENT"       # ideas/paper_ledger.py: the exchange settles it, no order is sent

# refusal codes (one plain sentence each in REFUSAL_TEXT)
KILLED, DISABLED, BAD_CONFIG = "LIVE_MODE_DOES_NOT_EXIST", "DRY_RUN_OFF", "CONFIG_INVALID"
DUPLICATE, RATE_LIMIT, COUNT_CAP, VALUE_CAP = "DUPLICATE", "RATE_LIMIT", "ENTRY_COUNT_CAP", "ENTRY_VALUE_CAP"
UNBUILDABLE = "NOT_BUILDABLE"
DUPLICATE_REQUEST = "DUPLICATE_REQUEST"
REFUSAL_TEXT = {
    KILLED: "kill switch: dry_run_only is not true, and no live mode exists, so nothing is built",
    DISABLED: "dry-run orders are switched off",
    BAD_CONFIG: "the dry-run settings are missing or invalid, so nothing is built",
    DUPLICATE: "this idea's leg already has an order",
    RATE_LIMIT: "the order-rate limit would push it too far past its planned time",
    COUNT_CAP: "the day's entry-order count cap is reached",
    VALUE_CAP: "the day's entry-order value cap would be passed",
    UNBUILDABLE: "the paper row lacks a field the order needs",
    DUPLICATE_REQUEST: "an identical request (same contract, side, quantity, type and prices) already exists",
    **order_controls.TEXT, **risk_engine.TEXT, **order_rate.TEXT,
}

Slippage = Callable[[float, dict, datetime | None], "dict | None"]


# -- settings -------------------------------------------------------------------------------------------------------
def load_config(path: Path | str | None = None) -> dict | None:
    """``tracker.dry_run_orders`` validated, or None (missing or invalid: fail closed, nothing is built). The kill switch
    is returned as read: a False value is valid config whose every order is refused (``refusal_of_mode``)."""
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("tracker") or {}).get("dry_run_orders")
    except (OSError, ValueError):
        return None
    return validate_config(raw)


def validate_config(raw: Any) -> dict | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("enabled"), bool) or not isinstance(raw.get("dry_run_only"), bool):
        return None
    cfg = {"enabled": raw["enabled"], "dry_run_only": raw["dry_run_only"]}
    for key in ("min_seconds_between_orders", "max_pacing_seconds", "max_entry_orders_per_day",
                "max_entry_value_rupees_per_day", "lots_per_order", "limit_buffer_pct", "tick", "poll_seconds"):
        value = parse_number(raw.get(key))
        if value is None or value < 0 or isinstance(raw.get(key), bool):
            return None
        cfg[key] = value
    # at most one order a second (Kite allows 10 a second; T-4130 keeps well below it)
    if cfg["min_seconds_between_orders"] < 1 or cfg["tick"] <= 0 or cfg["lots_per_order"] < 1 \
            or cfg["lots_per_order"] != int(cfg["lots_per_order"]) or cfg["poll_seconds"] <= 0:
        return None
    cfg["lots_per_order"] = int(cfg["lots_per_order"])
    cfg["max_entry_orders_per_day"] = int(cfg["max_entry_orders_per_day"])
    return cfg


def refusal_of_mode(cfg: dict | None) -> str | None:
    """The kill switch, checked before anything is built: None = dry run allowed; else the refusal code."""
    if cfg is None:
        return BAD_CONFIG
    if cfg.get("dry_run_only") is not True:
        return KILLED
    if not cfg.get("enabled"):
        return DISABLED
    return None


# -- pure helpers ---------------------------------------------------------------------------------------------------
def _at(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def side_sign(side: Any) -> int:
    return -1 if str(side or "").upper() == "SELL" else 1


def opposite(side: str) -> str:
    return "SELL" if side == "BUY" else "BUY"


def exchange_of(row: dict) -> str | None:
    """NFO for NSE F&O, BFO for SENSEX / BANKEX F&O (the BSE index derivatives), NSE for a cash stock."""
    kind = str(row.get("kind") or "").upper()
    symbol = str(row.get("tradingsymbol") or row.get("symbol") or "").upper()
    if kind in ("OPTION", "FUTURE"):
        return "BFO" if symbol.startswith(("SENSEX", "BANKEX")) else "NFO"
    if kind == "EQUITY":
        return "NSE"
    return None


def product_of(row: dict) -> str | None:
    """MIS for an intraday idea; else NRML (F&O carried) or CNC (a cash stock delivered)."""
    kind = str(row.get("kind") or "").upper()
    if str(row.get("horizon") or "").upper() == "INTRADAY":
        return "MIS"
    return {"OPTION": "NRML", "FUTURE": "NRML", "EQUITY": "CNC"}.get(kind)


def order_tag(idea_id: Any, leg: str) -> str:
    """Kite's ``tag``: alphanumeric, at most 20 characters. "MM" + leg letter + 17 hex of the idea id and leg, so the
    tag names one leg of one idea and nothing else."""
    digest = hashlib.sha1(f"{idea_id}|{leg}".encode()).hexdigest()
    return ("MM" + leg[0] + digest)[:order_controls.TAG_MAX]


def simulated_order_id(intent_key: str) -> str:
    """A fake order id that can never be mistaken for Kite's (Kite's are digits): SIM + 15 hex."""
    return "SIM" + hashlib.sha1(intent_key.encode()).hexdigest()[:15]


def intent_key(idea_id: Any, leg: str) -> str:
    """The duplicate-order key: one order per idea and leg, ever."""
    return f"{idea_id}|{leg}"


def request_fingerprint(request: dict) -> str:
    """The same request means the same fingerprint: every field except the tag (two ideas asking for the same contract, side,
    quantity, type and prices are ONE request, so the second never goes out)."""
    import json
    body = {k: v for k, v in (request or {}).items() if k != "tag"}
    return hashlib.sha1(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def marketable_limit(planned: float, side: str, cfg: dict) -> float:
    """A LIMIT price ``limit_buffer_pct`` past the planned price toward a fill, on the tick: a BUY rounded up, a SELL
    rounded down (never below one tick)."""
    pct, tick = cfg["limit_buffer_pct"] / 100.0, cfg["tick"]
    if side == "BUY":
        return round_tick(planned * (1 + pct), tick, 1)
    return max(tick, round_tick(planned * (1 - pct), tick, -1))


def stop_trigger(stop: float, exit_side: str, tick: float) -> float:
    """The SL trigger on the tick, rounded toward the position (a SELL stop up, a BUY stop down): the loss never passes
    the planned stop because of rounding."""
    return round_tick(stop, tick, 1 if exit_side == "SELL" else -1)


def kite_order_request(*, exchange: str, tradingsymbol: str, transaction_type: str, quantity: int, product: str,
                  order_type: str, price: float, trigger_price: float, tag: str,
                  market_protection: float | None = None) -> dict:
    """The Kite order request, exactly REQUEST_FIELDS (variety regular, validity DAY, everything shown); a MARKET or SL-M
    request adds ``market_protection`` (-1 or above 0 up to 100: Kite rejects 0), LIMIT and SL carry none."""
    if transaction_type not in ("BUY", "SELL") or order_type not in ("LIMIT", "SL", "MARKET", "SL-M") or quantity <= 0:
        raise ValueError("not an order this module builds")
    if order_controls.tag_error(tag):
        raise ValueError("Kite's tag is alphanumeric, at most 20 characters")
    wrong = order_controls.market_protection_error(order_type, market_protection)
    if wrong:
        raise ValueError(wrong)
    body = {"variety": "regular", "exchange": exchange, "tradingsymbol": tradingsymbol,
            "transaction_type": transaction_type, "quantity": int(quantity), "product": product,
            "order_type": order_type, "price": 0 if order_type in order_controls.MARKET_TYPES else price,
            "trigger_price": trigger_price if order_type in ("SL", "SL-M") else 0,
            "validity": "DAY", "disclosed_quantity": 0, "tag": tag}
    request = {k: body[k] for k in REQUEST_FIELDS}
    if order_type in order_controls.MARKET_TYPES:
        request[MARKET_FIELD] = market_protection
    return request


# -- intents from one paper-ledger row -------------------------------------------------------------------------------
def _base(row: dict, cfg: dict) -> tuple[dict | None, str | None]:
    """The facts every leg of a row needs, or (None, why)."""
    exchange, product = exchange_of(row), product_of(row)
    symbol = str(row.get("tradingsymbol") or (row.get("symbol") if row.get("kind") == "EQUITY" else "") or "").strip()
    side = str(row.get("side") or "BUY").upper()
    lot = parse_number(row.get("lot_size"))
    planned = parse_number(row.get("card_entry"))
    entry_at = _at(row.get("entry_at"))
    if str(row.get("kind") or "").upper() == "EQUITY":
        return None, "a stock row: the paper ledger states no share count, so no quantity is invented"
    missing = [name for name, value in (("exchange", exchange), ("product", product), ("tradingsymbol", symbol),
                                        ("lot_size", lot), ("card_entry", planned), ("entry_at", entry_at)) if not value]
    if missing or side not in ("BUY", "SELL") or (lot is not None and (lot <= 0 or lot != int(lot))):
        return None, "missing or invalid: " + ", ".join(missing or ["side / lot_size"])
    return {"idea_id": str(row["idea_id"]), "session": str(row.get("session") or ""), "exchange": exchange,
            "product": product, "tradingsymbol": symbol, "side": side, "lot_size": int(lot),
            "quantity": int(lot) * cfg["lots_per_order"], "planned": float(planned), "entry_at": entry_at,
            "stop": parse_number(row.get("stop")), "target": parse_number(row.get("target_1")),
            "kind": str(row.get("kind")).upper(), "row": row}, None


def _intent(base: dict, leg: str, send_at: datetime, planned: float | None, request: dict, form: str, **extra) -> dict:
    return {"idea_id": base["idea_id"], "session": base["session"], "leg": leg,
            "intent_key": intent_key(base["idea_id"], leg), "send_at": send_at, "planned_price": planned,
            "form": form, "request": request, "quantity": base["quantity"], "side": request.get("transaction_type"),
            "tradingsymbol": base["tradingsymbol"], **extra}


def entry_intent(base: dict, cfg: dict) -> dict:
    """The entry: a marketable LIMIT at the card's entry, at the idea's entry time."""
    price = marketable_limit(base["planned"], base["side"], cfg)
    req = kite_order_request(exchange=base["exchange"], tradingsymbol=base["tradingsymbol"], transaction_type=base["side"],
                        quantity=base["quantity"], product=base["product"], order_type="LIMIT", price=price,
                        trigger_price=0, tag=order_tag(base["idea_id"], ENTRY))
    stop = base["stop"]
    risk = side_sign(base["side"]) * (base["planned"] - stop) * base["quantity"] if stop is not None else None
    return _intent(base, ENTRY, base["entry_at"], base["planned"], req, "ORDER", value=round(price * base["quantity"], 2),
                   risk_rupees=round(risk, 2) if risk is not None and risk > 0 else None,
                   lots=base["quantity"] // base["lot_size"])


def _sl_request(base: dict, stop: float, cfg: dict, leg: str) -> dict:
    exit_side = opposite(base["side"])
    trigger = stop_trigger(stop, exit_side, cfg["tick"])
    limit = marketable_limit(trigger, exit_side, cfg)
    return kite_order_request(exchange=base["exchange"], tradingsymbol=base["tradingsymbol"], transaction_type=exit_side,
                         quantity=base["quantity"], product=base["product"], order_type="SL", price=limit,
                         trigger_price=trigger, tag=order_tag(base["idea_id"], leg))


def stop_intent(base: dict, cfg: dict, filled_at: datetime, fill_price: float) -> dict | None:
    """The protection placed right after the entry fills: an intraday (MIS) position gets a DAY stop-loss order (SL);
    a held one (NRML / CNC) a two-leg GTT (stop and first target; a DAY order would lapse at the close). None: the
    row has no valid stop."""
    stop, target, sign = base["stop"], base["target"], side_sign(base["side"])
    if stop is None or sign * (base["planned"] - stop) <= 0:
        return None
    if base["product"] != "MIS" and target is not None and sign * (target - base["planned"]) > 0:
        position = {"exchange": base["exchange"], "tradingsymbol": base["tradingsymbol"], "side": base["side"],
                    "product": base["product"]}
        gtt = kite_gtt(position, base["quantity"], round_tick(stop, cfg["tick"]), round_tick(target, cfg["tick"]),
                       fill_price, {"limit_buffer_pct": cfg["limit_buffer_pct"]}, cfg["tick"])
        return _intent(base, STOP, filled_at, stop, gtt, "GTT")
    return _intent(base, STOP, filled_at, stop, _sl_request(base, stop, cfg, STOP), "ORDER")


def exit_intent(base: dict, cfg: dict) -> dict | None:
    """The order that closes a CLOSED paper row at its exit time: a stop exit is the stop order triggered (SL at the
    level the row stopped at); a target exit a LIMIT at the target; any other exit (time, end of day) a marketable
    LIMIT at the recorded exit price. None: the row is open, or the exchange settled it at expiry (no order)."""
    row = base["row"]
    exit_at, exit_type = _at(row.get("exit_at")), str(row.get("exit_type") or "").upper()
    if str(row.get("status") or "").upper() != "CLOSED" or exit_at is None or not exit_type or exit_type == SETTLED_EXIT:
        return None
    exit_side = opposite(base["side"])
    if exit_type in STOP_HIT_KINDS:
        level = parse_number(row.get("exit_level")) or base["stop"]
        if level is None:
            return None
        return _intent(base, EXIT, exit_at, level, _sl_request(base, level, cfg, EXIT), "ORDER", exit_type=exit_type)
    if exit_type.startswith("TARGET") and base["target"] is not None:
        planned = base["target"]
        price = round_tick(planned, cfg["tick"], -1 if exit_side == "SELL" else 1)
    else:
        planned = parse_number(row.get("exit_fill"))
        if planned is None:
            return None
        price = marketable_limit(planned, exit_side, cfg)
    req = kite_order_request(exchange=base["exchange"], tradingsymbol=base["tradingsymbol"], transaction_type=exit_side,
                        quantity=base["quantity"], product=base["product"], order_type="LIMIT", price=price,
                        trigger_price=0, tag=order_tag(base["idea_id"], EXIT))
    return _intent(base, EXIT, exit_at, planned, req, "ORDER", exit_type=exit_type)


# -- the simulated response -----------------------------------------------------------------------------------------
def recorded_price(row: dict, leg: str) -> dict | None:
    """The next real price the stored data holds for this leg: the paper ledger's own fill of that side, which is the
    first recorded quote at or after the time (basis TAPE / ALERT_QUOTE / LANE_ASK / TAPE_BID_*) or else a bar price.
    {price, at, basis, quoted} or None."""
    if leg == ENTRY:
        price, basis = parse_number(row.get("entry_fill")), row.get("entry_fill_basis")
        at = _at(row.get("entry_quote_at")) or _at(row.get("entry_at"))
    elif leg == EXIT:
        price, basis, at = parse_number(row.get("exit_fill")), row.get("exit_fill_basis"), _at(row.get("exit_at"))
    else:
        return None
    if price is None or price <= 0 or at is None:
        return None
    return {"price": price, "at": at, "basis": str(basis or "BAR"), "quoted": str(basis or "") in QUOTED_BASES}


def fill_of(intent: dict, seen: dict | None, slippage: Slippage, tick: float) -> dict:
    """Where the order would have filled. A recorded quote is the touch a marketable order trades at (its half-spread is
    inside it); a bar price pays the one slippage model's side (option_charges.slippage_per_unit via ``slippage``),
    against the order. A BUY fills only at or below its limit, a SELL at or above; an SL exit triggers at its trigger
    and then is a LIMIT too (a gap past the limit leaves it OPEN: the risk a live stop-limit carries).
    {status, average_price, fill_at, fill_basis, slippage_basis}."""
    req, side = intent["request"], intent["side"]
    if seen is None:
        return {"status": OPEN_STATUS, "average_price": 0, "fill_at": None, "fill_basis": "no recorded price after the "
                "order time: unfilled", "slippage_basis": None}
    price, sign = float(seen["price"]), side_sign(side)
    slip_basis = "QUOTED: the recorded touch (its half-spread is in the price)"
    if not seen["quoted"]:
        modelled = slippage(price, intent, seen["at"])
        if modelled is None:
            return {"status": OPEN_STATUS, "average_price": 0, "fill_at": None, "fill_basis": f"{seen['basis']}: the "
                    "slippage model has no figure for this contract (UNAVAILABLE), so no fill is claimed",
                    "slippage_basis": None}
        price = price + sign * float(modelled["per_unit"])
        slip_basis = modelled["basis"]
    price = round_tick(price, tick, sign)          # a fill is on the tick, rounded against us
    limit = float(req["price"])
    if (side == "BUY" and price > limit + 1e-9) or (side == "SELL" and price < limit - 1e-9):
        return {"status": OPEN_STATUS, "average_price": 0, "fill_at": None,
                "fill_basis": f"{seen['basis']}: the price {price:g} was past the limit {limit:g}: unfilled",
                "slippage_basis": slip_basis}
    return {"status": COMPLETE, "average_price": price, "fill_at": seen["at"], "fill_basis": seen["basis"],
            "slippage_basis": slip_basis}


def simulated_response(intent: dict, fill: dict | None) -> dict:
    """A Kite-shaped answer marked SIMULATED: the place call's {status, data: {order_id}} (a GTT: {trigger_id}) and the
    order as Kite's order book would show it. ``fill`` None: a protective order resting (SL: TRIGGER PENDING; GTT
    active)."""
    sim_id = simulated_order_id(intent["intent_key"])
    sent = _iso(intent["send_at"])
    common = {"label": LABEL, "simulated": True, "mode": MODE, "note": NOTE}
    if intent["form"] == "GTT":
        return {**common, "status": "success", "data": {"trigger_id": sim_id},
                "gtt": {"id": sim_id, "status": GTT_ACTIVE, "type": intent["request"]["type"], "created_at": sent,
                        "condition": intent["request"]["condition"], "orders": intent["request"]["orders"]}}
    req = intent["request"]
    if fill is None:
        status, avg, filled_at, basis, slip = TRIGGER_PENDING, 0, None, "a resting stop-loss order", None
    else:
        status, avg, filled_at = fill["status"], fill["average_price"], fill["fill_at"]
        basis, slip = fill["fill_basis"], fill["slippage_basis"]
    done = status == COMPLETE
    return {**common, "status": "success", "data": {"order_id": sim_id},
            "order": {"order_id": sim_id, "status": status, "variety": req["variety"], "exchange": req["exchange"],
                      "tradingsymbol": req["tradingsymbol"], "transaction_type": req["transaction_type"],
                      "order_type": req["order_type"], "product": req["product"], "validity": req["validity"],
                      "quantity": req["quantity"], "filled_quantity": req["quantity"] if done else 0,
                      "pending_quantity": 0 if done else req["quantity"], "disclosed_quantity": req["disclosed_quantity"],
                      "price": req["price"], "trigger_price": req["trigger_price"], "average_price": avg,
                      "order_timestamp": sent, "exchange_timestamp": _iso(filled_at) if done else None,
                      "tag": req["tag"], "status_message": None},
            "fill_basis": basis, "slippage_basis": slip}


def slippage_points(intent: dict, average_price: float | None) -> float | None:
    """What the fill cost against the planned price, per unit: positive = worse (a BUY above, a SELL below)."""
    planned = intent.get("planned_price")
    if not average_price or planned is None:
        return None
    return round(side_sign(intent["side"]) * (float(average_price) - float(planned)), 4)


# -- the safety rules -----------------------------------------------------------------------------------------------
class Pacer:
    """The order-rate limit: no two send times closer than ``gap`` seconds. ``peek(at)`` returns the earliest send time
    at or after ``at`` that keeps the gap from every send already made (stored ones included), or None when that is
    more than ``max_delay`` seconds after ``at`` (refused RATE_LIMIT; ``bounded`` False: a risk-reducing order is
    spaced however far); ``commit`` records it. ``admit`` = both. The orders are spaced, never bunched."""

    def __init__(self, gap: float, max_delay: float, sent: list[datetime] | None = None):
        if gap < 1:
            raise ValueError("the order-rate limit is at most one order a second")
        self.gap, self.max_delay = timedelta(seconds=gap), timedelta(seconds=max_delay)
        self.sent = sorted(sent or [])

    def peek(self, at: datetime, bounded: bool = True) -> datetime | None:
        when = at
        moved = True
        while moved:
            moved = False
            for s in self.sent:
                if abs(s - when) < self.gap:
                    when, moved = s + self.gap, True
        if bounded and when - at > self.max_delay:
            return None
        return when

    def commit(self, when: datetime) -> None:
        self.sent = sorted([*self.sent, when])

    def admit(self, at: datetime, bounded: bool = True) -> datetime | None:
        when = self.peek(at, bounded)
        if when is not None:
            self.commit(when)
        return when


Controls = Callable[[dict, datetime], dict]


class Guard:
    """Every safety rule an intent passes before it is answered, in order: the kill switch, the duplicate guard (one
    order per idea and leg, and one entry per identical request), the day's entry caps (an OWNER PREFERENCE: count and value;
    a stop or an exit of an entered position is never refused by them), the order-rate limit (spacing, then the planner's
    per-minute and per-day counts: Kite's hard limits for every order, the own ceilings for an entry) and, at the send
    time, the pre-trade ``controls`` (session, band, freeze, market protection, tag, risk engine: ``controls(intent, when)``
    returns the verdict dict {allowed, refusal, ...}). ``check`` returns (refusal code or None, send time); the verdict of
    the controls, when they ran, is ``last_verdict``. State changes only when every rule passes."""

    def __init__(self, cfg: dict | None, done_keys: set[str], entries: int, entry_value: float, sent: list[datetime], *,
                 fingerprints: set[str] | None = None, controls: Controls | None = None, own_rate: dict | None = None):
        self.cfg, self.done = cfg, set(done_keys)
        self.entries, self.entry_value = entries, float(entry_value)
        self.pacer = Pacer(cfg["min_seconds_between_orders"], cfg["max_pacing_seconds"], sent) if cfg else None
        self.fingerprints, self.controls, self.own_rate = set(fingerprints or ()), controls, own_rate
        self.last_verdict: dict | None = None

    def check(self, intent: dict) -> tuple[str | None, datetime | None]:
        self.last_verdict = None
        mode = refusal_of_mode(self.cfg)
        if mode:
            return mode, None
        if intent["intent_key"] in self.done:
            return DUPLICATE, None
        entry = intent["leg"] == ENTRY
        # only an ENTRY can be a second copy: a stop and the stop-hit exit are one order seen twice, by design
        fingerprint = request_fingerprint(intent.get("request") or {})
        if entry and fingerprint in self.fingerprints:
            return DUPLICATE_REQUEST, None
        if entry:
            if self.entries + 1 > self.cfg["max_entry_orders_per_day"]:
                return COUNT_CAP, None
            if self.entry_value + float(intent.get("value") or 0) > self.cfg["max_entry_value_rupees_per_day"]:
                return VALUE_CAP, None
        # an entry spaced too far past its time is refused; a stop or an exit is only spaced, never refused
        when = self.pacer.peek(intent["send_at"], bounded=entry)
        if when is None:
            return RATE_LIMIT, None
        over = order_rate.plan(self.pacer.sent, when, own=self.own_rate, entry=entry)
        if over:
            return over[0], None
        if self.controls is not None:
            self.last_verdict = self.controls(intent, when)
            if not self.last_verdict["allowed"]:
                return self.last_verdict["refusal"], None
        self.pacer.commit(when)
        self.done.add(intent["intent_key"])
        if entry:
            self.fingerprints.add(fingerprint)
            self.entries += 1
            self.entry_value += float(intent.get("value") or 0)
        return None, when


def plain_line(intent: dict, response: dict | None, refusal: str | None) -> str:
    """The one log line per order, in plain words."""
    req = intent.get("request") or {}
    what = (f"{intent.get('leg', '?').lower()} of idea {intent.get('idea_id')}: "
            f"{intent.get('side') or req.get('transaction_type') or ''} {intent.get('quantity') or ''} "
            f"{intent.get('tradingsymbol') or ''}").strip()
    if refusal:
        return f"Dry run, nothing sent: refused the {what} ({REFUSAL_TEXT.get(refusal, refusal)})."
    if intent.get("form") == "GTT":
        return f"Dry run, nothing sent: built a GTT (stop and target) for the {what}; simulated as active."
    order = (response or {}).get("order") or {}
    price = f"{req.get('order_type')} {req.get('price')}" + (f" trigger {req.get('trigger_price')}"
                                                             if req.get("order_type") == "SL" else "")
    if order.get("status") == COMPLETE:
        return (f"Dry run, nothing sent: {what} {price}; simulated fill {order.get('average_price')} at "
                f"{order.get('exchange_timestamp')} ({response.get('fill_basis')}).")
    return f"Dry run, nothing sent: {what} {price}; simulated {order.get('status', '').lower()}."
