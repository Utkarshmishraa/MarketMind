"""Read-only client helpers for MIA consumers of the shared Insight market-data API."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

# T-2643: the ONE rule for where market-data answers (every service's copy of this env read is deleted; guard
# tests/ops/architecture/test_t2643_market_data_url_one_rule.py). Read on every call, so a test's setenv counts.
BASE_URL_ENV = "INSIGHT_DATA_BASE_URL"
DEFAULT_URL = "http://127.0.0.1:8004"


def base_url() -> str:
    """market-data's base URL: ``INSIGHT_DATA_BASE_URL`` (blanks and a trailing slash removed), else :8004.

    An env value set to blanks gives "" (a caller that validates the host, e.g. ideas' loopback guard, then uses its
    default), exactly as each copy did."""
    return os.getenv(BASE_URL_ENV, DEFAULT_URL).strip().rstrip("/")


def instruments_url(exchange: str) -> str:
    """T-2643: the one URL of market-data's Kite instrument list for ``exchange`` (broker, ideas and research read it)."""
    return f"{base_url()}/api/market/instruments/{exchange.upper()}"


def instrument_rows(payload: Any, exchange: str) -> list[dict]:
    """T-2643: the one check of an instrument-list body: market-data's Kite list of exactly ``exchange``, rows a list.
    Raises ValueError otherwise (each caller maps it to its own error)."""
    if (not isinstance(payload, dict) or payload.get("provider") != "KITE"
            or payload.get("exchange") != exchange.upper() or not isinstance(payload.get("instruments"), list)):
        raise ValueError("Insight data returned an invalid instrument catalogue")
    return payload["instruments"]


async def instruments(client: Any, exchange: str) -> list[dict]:
    response = await client.get(instruments_url(exchange))
    response.raise_for_status()
    return instrument_rows(response.json(), exchange)


def atm_iv_history_url(root: str | None = None) -> str:
    """T-2982: the one URL of market-data's recorded ATM IV per session (the option guide's IV percentile); ``root`` is
    a caller's already-checked market-data base (ideas' loopback guard), else base_url()."""
    return f"{(root or base_url()).rstrip('/')}/api/snapshots/atm-iv-history"


async def atm_iv_history(client: Any, symbol: str, before_day: str, *, root: str | None = None) -> list[float]:
    """T-2982: the recorded ATM IV (percent) of each session before ``before_day``, oldest first. Raises on an HTTP
    error or a body that is not market-data's answer for ``symbol`` (each caller maps it to its own empty history)."""
    response = await client.get(atm_iv_history_url(root), params={"symbol": symbol, "before": before_day})
    response.raise_for_status()
    payload = response.json()
    if (not isinstance(payload, dict) or payload.get("symbol") != symbol.upper()
            or not isinstance(payload.get("days"), list)):
        raise ValueError("market-data returned an invalid ATM IV history")
    return [row["atm_iv"] for row in payload["days"] if isinstance(row, dict) and "atm_iv" in row]


def historical_url(instrument_token: int, interval: str) -> str:
    """T-2643: the one URL of market-data's Kite history read (the one Kite history gateway, owners.yaml candles)."""
    return f"{base_url()}/api/market/historical/{int(instrument_token)}/{interval}"


def recorded_url() -> str:
    """T-3109: market-data's read of what it has already recorded for one stock or index (no Kite call)."""
    return f"{base_url()}/api/market/recorded"


async def historical(client: Any, instrument_token: int, interval: str, start: datetime, end: datetime,
                     *, oi: bool = False, close_reread: bool = False) -> list[list]:
    response = await client.get(
        historical_url(instrument_token, interval),
        params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"),
                "oi": oi, **({"close_reread": "true"} if close_reread else {})},
        headers={"X-MarketMind-Caller": "replay-lab"},   # T-1313: market-data records who used the Kite budget
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("provider") != "KITE" or not isinstance(payload.get("candles"), list):
        raise ValueError("Insight data returned an invalid historical response")
    return payload["candles"]


# T-3527: the one leg format and URL of market-data's basket margin CALCULATION (GET /api/kite/basket-margin,
# market_data/basket_margin.py: Kite basket margin calculation, https://kite.trade/docs/connect/v3/margins/, retrieved
# 2026-11-14). The trades hedge pairs and the strategy engine (shared.contracts.strategy_math) both build their legs here.
BASKET_MARGIN_PATH = "/api/kite/basket-margin"
# T-3551: how many legs one basket-margin (and strategy charges) read takes: 1 (a single leg, Kite's basket answer is the
# one order's margin) to 50 (an account's whole open book for the portfolio risk read). Kite's "Margin calculation" page
# (https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-14) states no limit on the orders of one basket; 50 is
# an ARCHITECT bound on one request's size (query length, one calculation call), not a Kite rule.
BASKET_MARGIN_LEGS = (1, 50)
# T-3551: market-data's charges CALCULATION of hypothetical legs (GET /api/kite/charges/legs, market_data/kite_charges.py:
# Kite's virtual contract note calculation, whose order_id "can be any random string to calculate charges for an
# imaginary order", https://kite.trade/docs/connect/v3/margins/, retrieved 2026-11-14), same leg format with a PRICE.
CHARGES_LEGS_PATH = "/api/kite/charges/legs"


def basket_margin_url() -> str:
    return f"{base_url()}{BASKET_MARGIN_PATH}"


def charges_legs_url() -> str:
    return f"{base_url()}{CHARGES_LEGS_PATH}"


def basket_leg_spec(exchange: str, tradingsymbol: str, side: str, quantity: int, product: str,
                    price: float | None = None) -> str:
    """One basket-margin leg ``EXCHANGE:SYMBOL:SIDE:QUANTITY:PRODUCT[:PRICE]`` (the route checks each value). ValueError
    when a part is empty, the quantity is not a positive whole number or the symbol holds ':'."""
    parts = [str(exchange or "").upper(), str(tradingsymbol or ""), str(side or "").upper(), quantity,
             str(product or "").upper()]
    if (not all(parts[i] for i in (0, 1, 2, 4)) or ":" in parts[1] or isinstance(quantity, bool)
            or not isinstance(quantity, int) or quantity <= 0):
        raise ValueError("a leg needs an exchange, a symbol without ':', a side, a positive whole quantity and a product")
    return ":".join(str(p) for p in parts) + (f":{price:g}" if price is not None else "")
