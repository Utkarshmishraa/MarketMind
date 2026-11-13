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
data inside the stack and are never logged."""
from __future__ import annotations

import logging
import math
import time
from datetime import date, datetime

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

import option_charges
from market_data import kite_switches
from market_data.kite import IST, KiteError
from market_data.kite_calculations import CHARGES_ORDERS, calculate
# one outcome vocabulary and one cache window for the account calculations (order_margin's)
from market_data.order_margin import _CODES, CACHE_SECONDS, OK, SESSION_INVALID, UNCONFIGURED
from shared.contracts.kite_session import kite_login_headers
from shared.observability.service_token import require_service_token

log = logging.getLogger(__name__)

ROUTE = "/api/kite/charges/today"
SOURCE = "KITE_CHARGES_CALCULATION"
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


def compare(orders: list[dict], kite_rows: list, costs: dict) -> dict:
    """Per order: Kite's parts, the modelled parts and the difference (model - Kite); the summary over priced rows.
    Kite's answer rows are matched to the orders by position and checked by symbol, side and quantity."""
    rows, kite_total, model_total, unmodelled, unmatched = [], 0.0, 0.0, 0, 0
    for i, order in enumerate(orders):
        answer = kite_rows[i] if isinstance(kite_rows, list) and i < len(kite_rows) else None
        head = {k: order[k] for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity",
                                      "average_price")}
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
        ours = {"stt": model.get("stt"), "exchange": round((model.get("exchange") or 0) + (model.get("ipft") or 0), 2),
                "sebi": model.get("sebi"), "brokerage": model.get("brokerage"), "stamp_duty": model.get("stamp_duty"),
                "gst": model.get("gst"), "total": model.get("total")}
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


async def contract_note(kite, orders: list[dict]) -> list:
    """Kite's charges calculation for ``orders`` (Kite's body shape; private ``_`` keys are dropped). Raises
    ChargesError(code)."""
    body = [{k: v for k, v in o.items() if not k.startswith("_")} for o in orders]
    try:
        data = await calculate(kite, CHARGES_ORDERS, body)
    except KiteError as error:
        raise ChargesError(_CODES.get(error.status, UNAVAILABLE)) from None
    if not isinstance(data, list):
        raise ChargesError(UNAVAILABLE)
    return data


_cache: dict[str, dict] = {}


def clear_cache() -> None:
    _cache.clear()


async def today_report(kite, now=time.monotonic) -> dict:
    """The day's fills priced by Kite and by the model (cached CACHE_SECONDS, errors included). Raises ChargesError."""
    hit = _cache.get("today")
    if hit and now() - hit["at"] < CACHE_SECONDS:
        if "error" in hit:
            raise ChargesError(hit["error"])
        return dict(hit["value"])
    try:
        try:
            fills = await kite._get("/trades")
        except KiteError as error:
            raise ChargesError(_CODES.get(error.status, UNAVAILABLE)) from None
        orders = orders_from_fills(fills if isinstance(fills, list) else [])
        kite_rows = await contract_note(kite, orders) if orders else []
        value = {**compare(orders, kite_rows, option_charges.load_costs()), "source": SOURCE,
                 "fetched_at": datetime.now(IST).isoformat(),
                 "basis": "Kite's charges calculation of the account's own fills today vs the modelled charges"}
    except ChargesError as error:
        _cache["today"] = {"at": now(), "error": error.code}
        log.warning("kite_charges status=%s", error.code)
        raise
    _cache["today"] = {"at": now(), "value": value}
    log.info("kite_charges status=%s", OK)
    return dict(value)


def install(app: FastAPI, data) -> None:
    @app.get(ROUTE, dependencies=[Depends(require_service_token())])   # T-3511: the stack's services only
    async def kite_charges_today():
        """The day's fills: Kite's contract-note charges against the modelled ones; 503 with a fixed code when Kite
        cannot answer. No order is placed, modified or cancelled."""
        no_store = {"Cache-Control": "no-store"}
        if await kite_switches.off("charges"):   # T-3418: the owner switched this reader off; Kite is not called
            return kite_switches.switched_off_answer()
        try:
            return JSONResponse(await today_report(data.kite), headers=no_store)
        except ChargesError as error:
            login = kite_login_headers() if error.code in (SESSION_INVALID, UNCONFIGURED) else {}
            return JSONResponse({"detail": error.code}, status_code=503, headers={**no_store, **login})
