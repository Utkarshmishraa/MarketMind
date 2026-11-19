"""T-3393: the margin a hedge or spread basket needs, from Kite's basket-margin CALCULATION (``POST /margins/basket``,
market_data/kite_calculations.py), with the hedge benefit that the one-order calculation cannot show.

Kite Connect v3 "Margin calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-12): the body is
a JSON list of order-shaped objects; ``consider_positions`` takes the account's open positions into account and
``mode=compact`` returns totals only; the answer's ``initial`` is the margin of the orders taken alone, ``final`` the
margin with the spread benefit, ``orders`` one row per order. Kept: initial and final totals, the benefit
(initial - final) and each leg's total. A calculation: nothing is ordered and nothing on the account changes.

GET /api/kite/basket-margin?leg=EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT[:PRICE]&leg=...&consider_positions=true
(kite_api_catalogue.CALCULATION_LEGS legs, each checked like the one-order read, ``order_margin.order_of``; T-3551: one
leg for a single-leg strategy up to an account's open book for the portfolio risk read, no longer only a 2-to-4-leg hedge;
Kite's page states no limit on a basket). Fixed outcome
codes, no Kite body or exception text in the answer or the log; the order-margin read's short cache window.

T-3853 (17 Nov 2026, both Kite accounts: Account A's margin was refused because only the main book's key could be
asked): ``&account=<registered Kite account id>`` calculates on THAT account's own key only (never another logged-in key
in its place: that account not logged in is SESSION_INVALID / KITE_NOT_CONFIGURED) and the answer names the ``account``.
Without it: the main book's key, as before (``account`` null in the answer)."""
from __future__ import annotations

import logging
import time
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from market_data import kite_switches
from market_data.kite import IST, KiteError
from market_data.kite_calculations import MARGIN_BASKET, calculate
from market_data.order_margin import (_CODES, CACHE_MAX, CACHE_SECONDS, OK, SESSION_INVALID, UNCONFIGURED, _finite,
                                      order_of)
from shared.contracts.kite_session import account_of, kite_login_headers
from shared.contracts.kite_api_catalogue import CALCULATION_LEGS
from shared.observability.service_token import require_service_token

log = logging.getLogger(__name__)

ROUTE = "/api/kite/basket-margin"
SOURCE = "KITE_BASKET_MARGINS"
UNAVAILABLE = "KITE_BASKET_MARGIN_UNAVAILABLE"


class BasketMarginError(Exception):
    """Carries one fixed outcome code (never upstream text)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def legs_of(specs: list[str]) -> list[dict]:
    """``EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT[:PRICE]`` per leg -> Kite's order-shaped objects. ValueError otherwise."""
    low, high = CALCULATION_LEGS
    if not low <= len(specs) <= high:
        raise ValueError(f"a basket has {low} to {high} legs")
    out = []
    for spec in specs:
        parts = str(spec).split(":")
        if len(parts) not in (5, 6) or not parts[3].isdigit():
            raise ValueError("a leg is EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT[:PRICE]")
        try:
            price = float(parts[5]) if len(parts) == 6 else None
        except ValueError as error:
            raise ValueError("price must be a number") from error
        out.append(order_of(parts[0], parts[1], parts[2], int(parts[3]), parts[4], price))
    return out


def normalise(data, consider_positions: bool) -> dict:
    """Kite's answer -> initial, final, benefit and each leg's total. ``initial`` and ``final`` totals must be finite."""
    initial = _finite((data.get("initial") or {}).get("total")) if isinstance(data, dict) else None
    final = _finite((data.get("final") or {}).get("total")) if isinstance(data, dict) else None
    if initial is None or final is None:
        raise BasketMarginError(UNAVAILABLE)
    orders = data.get("orders") if isinstance(data.get("orders"), list) else []
    return {"initial": initial, "final": final, "benefit": round(initial - final, 2),
            "legs": [{"tradingsymbol": str(o.get("tradingsymbol") or ""), "total": _finite(o.get("total"))}
                     for o in orders if isinstance(o, dict)],
            "consider_positions": consider_positions, "fetched_at": datetime.now(IST).isoformat(), "source": SOURCE,
            "basis": ("Kite basket margin calculation: initial = the legs alone, final = with the hedge / spread benefit"
                      + (", considering the account's open positions" if consider_positions else ""))}


_cache: dict[tuple, dict] = {}
_logged: dict = {"code": None}   # T-3641: the last outcome logged at warning level


def clear_cache() -> None:
    _cache.clear()
    _logged["code"] = None


async def basket_margin(kite, legs: list[dict], consider_positions: bool = True, now=time.monotonic,
                        account: str | None = None) -> dict:
    """The kept numbers for one basket; raises BasketMarginError(code). One Kite call per basket and account per
    CACHE_SECONDS. T-3853: ``account`` calculates on that account's own key only (None: the main book's)."""
    key = (account, consider_positions, *(tuple(sorted(leg.items())) for leg in legs))
    hit = _cache.get(key)
    if hit and now() - hit["at"] < CACHE_SECONDS:
        if "error" in hit:
            raise BasketMarginError(hit["error"])
        return dict(hit["value"])
    try:
        try:
            data = await calculate(kite, MARGIN_BASKET, legs,
                                   {"consider_positions": str(consider_positions).lower(), "mode": "compact"},
                                   **({} if account is None else {"account": account}))
        except KiteError as error:
            raise BasketMarginError(_CODES.get(error.status, UNAVAILABLE)) from None
        value = {**normalise(data, consider_positions), "account": account}
    except BasketMarginError as error:
        _cache[key] = {"at": now(), "error": error.code}
        # T-3641 (live 15 Nov: this warning every 30-90 s off-market while Kite was logged out): a "Kite login needed"
        # answer is ONE state, logged when it starts; every repeat until an answer comes back is debug only. A rejected
        # token reaches Kite at most once per REJECTED_TOKEN_RECHECK_S (market_data/kite.py), so a repeat is no Kite call.
        if error.code == SESSION_INVALID and _logged["code"] == SESSION_INVALID:
            log.debug("kite_basket_margin status=%s", error.code)
        else:
            log.warning("kite_basket_margin status=%s", error.code)
        _logged["code"] = error.code
        raise
    if len(_cache) >= CACHE_MAX:   # bounded: a handful of hedges are asked at a time
        _cache.clear()
    _cache[key] = {"at": now(), "value": value}
    _logged["code"] = OK
    log.info("kite_basket_margin status=%s", OK)
    return dict(value)


def install(app: FastAPI, data) -> None:
    @app.get(ROUTE, dependencies=[Depends(require_service_token())])   # T-3511: the stack's services only
    async def kite_basket_margin(leg: list[str] = Query(min_length=CALCULATION_LEGS[0],
                                                                  max_length=CALCULATION_LEGS[1]),
                                 consider_positions: bool = True,
                                 account: str | None = Query(default=None, max_length=16)):
        """The margin of a basket of legs (initial, final, benefit, per leg); 503 with a fixed code when Kite
        cannot answer. T-3853: ``account`` = calculated on that registered account's own key. No order is placed,
        modified or cancelled."""
        no_store = {"Cache-Control": "no-store"}
        if account is not None and account_of(account) is None:
            raise HTTPException(status_code=404, detail="unknown Kite account")
        try:
            legs = legs_of(leg)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if await kite_switches.off("basket_margin"):   # T-3418: the owner switched this reader off; Kite is not called
            return kite_switches.switched_off_answer()
        try:
            return JSONResponse(await basket_margin(data.kite, legs, consider_positions, account=account),
                                headers=no_store)
        except BasketMarginError as error:
            login = kite_login_headers() if error.code in (SESSION_INVALID, UNCONFIGURED) else {}
            return JSONResponse({"detail": error.code}, status_code=503, headers={**no_store, **login})
