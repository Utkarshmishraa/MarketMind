"""Small read-only client for the shared Insight market-data service (T-287)."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import httpx


def base_url() -> str:
    return os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").rstrip("/")


# T-963: the instrument dump has one reader and one cache policy, broker_positions.instrument_catalogue
# (per IST day, explicit refresh, as_of shown). Do not add an instrument fetch here.


def historical(instrument_token: int, interval: str, start: datetime, end: datetime,
               client: Any = None, *, oi: bool = False) -> list[list]:
    """Fetch raw Kite-shaped candles through the shared client; never reads local credentials."""
    response = (client or httpx).get(
        f"{base_url()}/api/market/historical/{int(instrument_token)}/{interval}",
        params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"), "oi": oi},
        headers={"X-MarketMind-Caller": "server"},   # T-1313: market-data records who used the Kite budget
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Insight data returned an invalid historical response")
    candles = payload.get("candles")
    if payload.get("provider") != "KITE" or not isinstance(candles, list):
        raise ValueError("Insight data returned an invalid historical response")
    return candles
