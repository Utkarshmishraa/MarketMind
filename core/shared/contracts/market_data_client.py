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


async def instruments(client: Any, exchange: str) -> list[dict]:
    response = await client.get(f"{base_url()}/api/market/instruments/{exchange.upper()}")
    response.raise_for_status()
    payload = response.json()
    if (not isinstance(payload, dict) or payload.get("provider") != "KITE"
            or payload.get("exchange") != exchange.upper() or not isinstance(payload.get("instruments"), list)):
        raise ValueError("Insight data returned an invalid instrument catalogue")
    return payload["instruments"]


async def historical(client: Any, instrument_token: int, interval: str, start: datetime, end: datetime,
                     *, oi: bool = False) -> list[list]:
    response = await client.get(
        f"{base_url()}/api/market/historical/{int(instrument_token)}/{interval}",
        params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"),
                "oi": oi},
        headers={"X-MarketMind-Caller": "replay-lab"},   # T-1313: market-data records who used the Kite budget
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("provider") != "KITE" or not isinstance(payload.get("candles"), list):
        raise ValueError("Insight data returned an invalid historical response")
    return payload["candles"]
