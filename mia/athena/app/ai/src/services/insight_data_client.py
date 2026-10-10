"""Small read-only client for the shared Insight market-data service (T-287)."""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import httpx


def base_url() -> str:
    return os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004").rstrip("/")


def instruments(exchange: str, client: Any = None) -> list[dict]:
    """Return the shared cached instrument dump, or raise when its contract is invalid."""
    response = (client or httpx).get(f"{base_url()}/api/market/instruments/{exchange.upper()}", timeout=15)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Insight data returned an invalid instrument catalogue")
    rows = payload.get("instruments")
    if payload.get("provider") != "KITE" or payload.get("exchange") != exchange.upper() or not isinstance(rows, list):
        raise ValueError("Insight data returned an invalid instrument catalogue")
    return rows


def historical(instrument_token: int, interval: str, start: datetime, end: datetime,
               client: Any = None, *, oi: bool = False) -> list[list]:
    """Fetch raw Kite-shaped candles through the shared client; never reads local credentials."""
    response = (client or httpx).get(
        f"{base_url()}/api/market/historical/{int(instrument_token)}/{interval}",
        params={"from": start.strftime("%Y-%m-%d %H:%M:%S"), "to": end.strftime("%Y-%m-%d %H:%M:%S"), "oi": oi},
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
