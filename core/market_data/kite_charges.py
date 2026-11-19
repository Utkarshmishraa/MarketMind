"""T-3393: Kite's virtual contract note for executed fills, and how MarketMind's modelled charges compare with it.

``contract_note(kite, orders)``: Kite's charges calculation (``POST /charges/orders``, market_data/kite_calculations.py:
brokerage, STT, exchange, SEBI, stamp duty and GST per order; a calculation, nothing is ordered) for a list of executed
orders. ``GET /api/kite/charges/today`` prices the account's own fills of the day (Kite ``GET /trades``, grouped by
order: summed quantity, quantity-weighted average price) by Kite and by THE modelled formula (``option_charges``:
``charges`` for options, ``tariff_charges`` for futures and cash equity, with the fee schedule of the trade date), and
reports the difference per part and in total. A row Kite priced but the model cannot (an unknown segment, a missing
rate) is counted UNMODELLED, never a 0.

Mapping (Kite field -> modelled part): transaction_tax -> stt, exchange_turnover_charge -> exchange + ipft (the model
keeps IPFT apart; Kite's docs list no IPFT field), sebi_turnover_charge -> sebi, brokerage -> brokerage, stamp_duty ->
stamp_duty, gst.total -> gst, total -> total (the model's DP charge on a delivery sale is in its total only).
Fixed outcome codes, no Kite body or exception text in an answer or the log; the fills are the owner's own account
data inside the stack and are never logged.

T-3551 (owner 14 Nov 2026: "utilise kite api ... margin calculation and all those"): ``GET /api/kite/charges/legs``
prices HYPOTHETICAL legs (a strategy's legs at their entry prices) with the same calculation. Kite Connect v3 "Margin
calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-14): ``order_id`` "can be any random string
to calculate charges for an imaginary order" and ``average_price`` "should be non-zero". Each leg is priced ONCE (the
entry side; the exit is charged again when it happens). The modelled charges (option_charges) are always beside Kite's;
when Kite cannot answer (switched off, not logged in, refused) the answer says so with its fixed code and the costs are
the MODELLED ones, labelled; a leg neither can price is UNMODELLED, never a 0.

T-3849 (17 Nov 2026: the trades service's charges check showed Account B's answer under Account A too): ``?account=``
(a registered Kite account id) prices THAT account's own fills, read and calculated on its own key only (never another
logged-in key in its place: that account not logged in is SESSION_INVALID / KITE_NOT_CONFIGURED); the answer names
the ``account``. Without it: the main book's key, as before."""
from __future__ import annotations

import hashlib
import logging
import math
import time
from datetime import date, datetime

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

import option_charges
from market_data import kite_switches
from market_data.kite import IST, KiteError
from market_data.kite_calculations import CHARGES_ORDERS, calculate
# one outcome vocabulary and one cache window for the account calculations (order_margin's)
from market_data.order_margin import _CODES, CACHE_MAX, CACHE_SECONDS, OK, SESSION_INVALID, UNCONFIGURED, order_of
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS, SWITCHED_OFF
from shared.contracts.kite_session import account_of, kite_login_headers
from shared.observability.service_token import require_service_token

log = logging.getLogger(__name__)

ROUTE = "/api/kite/charges/today"
LEGS_ROUTE = "/api/kite/charges/legs"   # T-3551 (its callers: market_data_client.CHARGES_LEGS_PATH)
SOURCE = "KITE_CHARGES_CALCULATION"
MODEL_SOURCE = "MODELLED_CHARGES"
UNAVAILABLE = "KITE_CHARGES_UNAVAILABLE"
PART_MAP = (("stt", ("transaction_tax",)), ("exchange", ("exchange_turnover_charge",)),
            ("sebi", ("sebi_turnover_charge",)), ("brokerage", ("brokerage",)), ("stamp_duty", ("stamp_duty",)),
            ("gst", ("gst", "total")), ("total", ("total",)))
UNMODELLED = "UNMODELLED"


class ChargesError(Exception):
    """Carries one fixed outcome code (never upstream text)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(float(value)) else None


def orders_from_fills(fills: list[dict]) -> list[dict]:
    """Kite /trades rows -> one executed order each (Kite's charges body): summed quantity, quantity-weighted average
    price. ``order_type`` is not on a fill; MARKET is sent (Kite prices the executed value, not the order type)."""
    grouped: dict[str, dict] = {}
    for fill in fills or []:
        qty, price = _number(fill.get("quantity")), _number(fill.get("average_price"))
        key = str(fill.get("order_id") or "")
        if not key or not qty or qty <= 0 or not price or price <= 0:
            continue
        row = grouped.setdefault(key, {"order_id": key, "exchange": str(fill.get("exchange") or "").upper(),
                                       "tradingsymbol": str(fill.get("tradingsymbol") or "").upper(),
                                       "transaction_type": str(fill.get("transaction_type") or "").upper(),
                                       "variety": "regular", "product": str(fill.get("product") or "").upper(),
                                       "order_type": "MARKET", "quantity": 0, "_value": 0.0,
                                       "_day": str(fill.get("fill_timestamp") or fill.get("order_timestamp") or "")[:10]})
        row["quantity"] += int(qty)
        row["_value"] += qty * price
    out = []
    for row in grouped.values():
        row["average_price"] = round(row["_value"] / row["quantity"], 4)
        out.append(row)
    return out


def kind_of(exchange: str, symbol: str) -> str | None:
    """OPTION / FUTURE / EQUITY of one Kite order by exchange and trading symbol; None for any other segment."""
    if exchange in ("NFO", "BFO"):
        return "OPTION" if symbol.endswith(("CE", "PE")) else "FUTURE" if symbol.endswith("FUT") else None
    return "EQUITY" if exchange in ("NSE", "BSE") else None


def modelled(order: dict, costs: dict) -> dict | None:
    """THE modelled charges of one executed order (option_charges), dated by its trade day; None when the model
    cannot price it."""
    exchange, symbol, side = order["exchange"], order["tradingsymbol"], order["transaction_type"]
    value = order["quantity"] * order["average_price"]
    buy, sell = (value, 0.0) if side == "BUY" else (0.0, value) if side == "SELL" else (None, None)
    kind = kind_of(exchange, symbol)
    if buy is None or kind is None:
        return None
    try:
        day = date.fromisoformat(order.get("_day") or "")
    except ValueError:
        day = datetime.now(IST).date()
    dated, _ = option_charges.schedule_for(costs, day)
    if kind == "OPTION":
        return option_charges.charges(buy, sell, dated, 1, exchange, symbol)
    return option_charges.tariff_charges(kind, order["product"], buy, sell, [value], dated, exchange, symbol)


def _kite_part(charges: dict, path: tuple[str, ...]) -> float | None:
    value = charges
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return _number(value)


def _parts(model: dict) -> dict:
    """The model's charges in Kite's parts (IPFT folded into the exchange charge, as Kite's docs list no IPFT field)."""
    return {"stt": model.get("stt"), "exchange": round((model.get("exchange") or 0) + (model.get("ipft") or 0), 2),
            "sebi": model.get("sebi"), "brokerage": model.get("brokerage"), "stamp_duty": model.get("stamp_duty"),
            "gst": model.get("gst"), "total": model.get("total")}


CALC_PREFIX = "mm-calc-"   # legs_of: an imaginary order of a hypothetical leg (no real order behind it)


def order_ref(order: dict) -> str | None:
    """T-3370 (a): a one-way reference of a REAL executed order (the first 16 hex of the SHA-256 of Kite's order id), so
    the trades service can record each order's check over time without holding the id; None for a hypothetical leg."""
    key = str(order.get("order_id") or "")
    if not key or key.startswith(CALC_PREFIX):
        return None
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def compare(orders: list[dict], kite_rows: list, costs: dict) -> dict:
    """Per order: Kite's parts, the modelled parts and the difference (model - Kite); the summary over priced rows.
    Kite's answer rows are matched to the orders by position and checked by symbol, side and quantity. T-3370: each row
    also carries its trade ``day`` and ``order_ref`` (None for a hypothetical leg)."""
    rows, kite_total, model_total, unmodelled, unmatched = [], 0.0, 0.0, 0, 0
    for i, order in enumerate(orders):
        answer = kite_rows[i] if isinstance(kite_rows, list) and i < len(kite_rows) else None
        head = {**{k: order[k] for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity",
                                         "average_price")},
                "day": order.get("_day") or None, "order_ref": order_ref(order)}
        if (not isinstance(answer, dict) or str(answer.get("tradingsymbol", "")).upper() != order["tradingsymbol"]
                or str(answer.get("transaction_type", "")).upper() != order["transaction_type"]
                or _number(answer.get("quantity")) != order["quantity"]
                or _number(_kite_part(answer.get("charges") or {}, ("total",))) is None):
            unmatched += 1
            rows.append({**head, "status": "UNMATCHED"})
            continue
        kite = {part: _kite_part(answer["charges"], path) for part, path in PART_MAP}
        model = modelled(order, costs)
        if model is None:
            unmodelled += 1
            rows.append({**head, "status": UNMODELLED, "kite": kite})
            continue
        ours = _parts(model)
        diff = {k: (round(ours[k] - kite[k], 2) if ours[k] is not None and kite[k] is not None else None)
                for k in ours}
        kite_total += kite["total"]
        model_total += ours["total"]
        rows.append({**head, "status": OK, "kite": kite, "model": ours, "diff": diff})
    priced = sum(r["status"] == OK for r in rows)
    gap = round(model_total - kite_total, 2)
    return {"orders": rows, "summary": {
        "priced": priced, "unmodelled": unmodelled, "unmatched": unmatched, "kite_total": round(kite_total, 2),
        "model_total": round(model_total, 2), "diff": gap,
        "diff_pct": round(100.0 * gap / kite_total, 2) if kite_total else None}}


async def contract_note(kite, orders: list[dict], account: str | None = None) -> list:
    """Kite's charges calculation for ``orders`` (Kite's body shape; private ``_`` keys are dropped), on ``account``'s
    own key when named. Raises ChargesError(code)."""
    body = [{k: v for k, v in o.items() if not k.startswith("_")} for o in orders]
    try:
        data = await calculate(kite, CHARGES_ORDERS, body, account=account)
    except KiteError as error:
        raise ChargesError(_CODES.get(error.status, UNAVAILABLE)) from None
    if not isinstance(data, list):
        raise ChargesError(UNAVAILABLE)
    return data


_cache: dict[str, dict] = {}


def clear_cache() -> None:
    _cache.clear()
    _legs_cache.clear()
    _legs_said["state"] = OK


async def today_report(kite, now=time.monotonic, account: str | None = None) -> dict:
    """The day's fills priced by Kite and by the model (cached CACHE_SECONDS per account, errors included). Raises
    ChargesError. T-3849: ``account`` reads that account's fills and calculation on its own key only."""
    slot = "today" if account is None else f"today|{account}"
    hit = _cache.get(slot)
    if hit and now() - hit["at"] < CACHE_SECONDS:
        if "error" in hit:
            raise ChargesError(hit["error"])
        return dict(hit["value"])
    try:
        try:
            fills = await (kite._get("/trades") if account is None else kite._get("/trades", account=account))
        except KiteError as error:
            raise ChargesError(_CODES.get(error.status, UNAVAILABLE)) from None
        orders = orders_from_fills(fills if isinstance(fills, list) else [])
        kite_rows = await contract_note(kite, orders, account) if orders else []
        value = {**compare(orders, kite_rows, option_charges.load_costs()), "source": SOURCE, "account": account,
                 "fetched_at": datetime.now(IST).isoformat(),
                 "basis": "Kite's charges calculation of the account's own fills today vs the modelled charges"}
    except ChargesError as error:
        _cache[slot] = {"at": now(), "error": error.code}
        log.warning("kite_charges status=%s", error.code)
        raise
    _cache[slot] = {"at": now(), "value": value}
    log.info("kite_charges status=%s", OK)
    return dict(value)


def legs_of(specs: list[str], day: date) -> list[dict]:
    """``EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT:PRICE`` per leg -> Kite's charges body rows (an imaginary order id per
    leg, ``average_price`` = the leg's price). ValueError on a bad leg (the route answers 422): the PRICE is required
    and positive (Kite: "should be non-zero"); every other part is checked like the margin reads (order_of)."""
    low, high = CALCULATION_LEGS
    if not low <= len(specs) <= high:
        raise ValueError(f"a charges read has {low} to {high} legs")
    out = []
    for i, spec in enumerate(specs):
        parts = str(spec).split(":")
        if len(parts) != 6 or not parts[3].isdigit():
            raise ValueError("a leg is EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT:PRICE")
        try:
            price = float(parts[5])
        except ValueError as error:
            raise ValueError("price must be a number") from error
        if not math.isfinite(price) or price <= 0:
            raise ValueError("price must be positive")
        order = order_of(parts[0], parts[1], parts[2], int(parts[3]), parts[4], price)
        out.append({"order_id": f"{CALC_PREFIX}{i + 1}", "exchange": order["exchange"],
                    "tradingsymbol": order["tradingsymbol"], "transaction_type": order["transaction_type"],
                    "variety": "regular", "product": order["product"], "order_type": "MARKET",
                    "quantity": order["quantity"], "average_price": price, "_day": day.isoformat()})
    return out


def modelled_only(orders: list[dict], costs: dict) -> dict:
    """The model's charges of each order (no Kite): MODELLED rows, UNMODELLED where the model cannot price one."""
    rows, total, unmodelled = [], 0.0, 0
    for order in orders:
        head = {k: order[k] for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity",
                                      "average_price")}
        model = modelled(order, costs)
        if model is None:
            unmodelled += 1
            rows.append({**head, "status": UNMODELLED})
            continue
        ours = _parts(model)
        total += ours["total"]
        rows.append({**head, "status": "MODELLED", "model": ours})
    return {"orders": rows, "summary": {"priced": 0, "unmodelled": unmodelled, "unmatched": 0, "kite_total": None,
                                        "model_total": round(total, 2) if len(rows) > unmodelled else None,
                                        "diff": None, "diff_pct": None}}


_legs_cache: dict[tuple, dict] = {}
_legs_said = {"state": OK}   # T-3858: the last legs state logged (a login-needed state is said once)


async def legs_report(kite, orders: list[dict], *, switched_off: bool = False, now=time.monotonic) -> dict:
    """Hypothetical legs priced by Kite's charges calculation and by the model. Never raises for a Kite failure: the
    answer's ``kite_state`` is OK or the fixed code, and ``source`` names whose numbers lead (Kite's, else MODELLED).
    One Kite call per leg set per CACHE_SECONDS (a failure is kept as long)."""
    key = tuple(tuple(sorted((k, v) for k, v in o.items() if k != "order_id")) for o in orders)
    costs = option_charges.load_costs()
    hit = _legs_cache.get(key)
    if switched_off:   # T-3418: the owner switched the charges reader off; Kite is not called
        kite_rows, state = None, SWITCHED_OFF
    elif hit and now() - hit["at"] < CACHE_SECONDS:
        kite_rows, state = hit["rows"], hit["state"]
    else:
        try:
            kite_rows, state = await contract_note(kite, orders), OK
        except ChargesError as error:
            kite_rows, state = None, error.code
        if len(_legs_cache) >= CACHE_MAX:   # bounded: a handful of strategies are asked at a time
            _legs_cache.clear()
        _legs_cache[key] = {"at": now(), "rows": kite_rows, "state": state}
        # T-3858 (live 17 Nov 04:38-06:59, Kite logged out: about 50 of these warnings, 6-7 per strategy-workbench
        # rebuild, one per leg set): a "Kite login needed" answer is ONE state, said once when it starts (the rule of
        # basket_margin, T-3641); every repeat until an answer comes back is debug only. The rejected token reaches
        # Kite at most once per REJECTED_TOKEN_RECHECK_S however many leg sets ask at once (market_data/kite.py).
        if state == SESSION_INVALID and _legs_said["state"] == SESSION_INVALID:
            log.debug("kite_charges_legs status=%s", state)
        else:
            (log.info if state == OK else log.warning)("kite_charges_legs status=%s", state)
        _legs_said["state"] = state
    entry = "each leg once at its price (the entry side; the exit is charged again when it happens)"
    if kite_rows is not None:
        value = {**compare(orders, kite_rows, costs), "source": SOURCE,
                 "basis": f"Kite's charges calculation (virtual contract note) of {entry}; the model beside it"}
    else:
        value = {**modelled_only(orders, costs), "source": MODEL_SOURCE,
                 "basis": f"MODELLED charges (MarketMind's cost model) of {entry}: Kite's calculation was not read"}
    return {**value, "kite_state": state, "fetched_at": datetime.now(IST).isoformat()}


def install(app: FastAPI, data) -> None:
    @app.get(ROUTE, dependencies=[Depends(require_service_token())])   # T-3511: the stack's services only
    async def kite_charges_today(account: str | None = Query(default=None, max_length=16)):
        """The day's fills: Kite's contract-note charges against the modelled ones; 503 with a fixed code when Kite
        cannot answer. T-3849: ``account`` = that registered account's own fills on its own key. No order is placed,
        modified or cancelled."""
        no_store = {"Cache-Control": "no-store"}
        if account is not None and account_of(account) is None:
            raise HTTPException(status_code=404, detail="unknown Kite account")
        if await kite_switches.off("charges"):   # T-3418: the owner switched this reader off; Kite is not called
            return kite_switches.switched_off_answer()
        try:
            return JSONResponse(await today_report(data.kite, account=account), headers=no_store)
        except ChargesError as error:
            login = kite_login_headers() if error.code in (SESSION_INVALID, UNCONFIGURED) else {}
            return JSONResponse({"detail": error.code}, status_code=503, headers={**no_store, **login})

    @app.get(LEGS_ROUTE, dependencies=[Depends(require_service_token())])   # the stack's services only (T-3511)
    async def kite_charges_legs(leg: list[str] = Query(min_length=CALCULATION_LEGS[0],
                                                       max_length=CALCULATION_LEGS[1])):
        """T-3551: the charges of hypothetical legs (a strategy at its entry prices): Kite's virtual contract note where
        it answers, else the MODELLED charges labelled with Kite's fixed code. Nothing is ordered."""
        try:
            orders = legs_of(leg, datetime.now(IST).date())
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        body = await legs_report(data.kite, orders, switched_off=await kite_switches.off("charges"))
        return JSONResponse(body, headers={"Cache-Control": "no-store"})
