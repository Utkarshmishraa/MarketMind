"""Read-only client helpers for MIA consumers of the shared Insight market-data API."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

def base_url() -> str:
    return os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").rstrip("/")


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
