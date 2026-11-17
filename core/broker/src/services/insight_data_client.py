"""Small read-only client for the shared Insight market-data service (T-287)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from shared.contracts.market_data_client import base_url, historical_url   # T-2643: the one market-data URL rule
from shared.observability.service_token import service_headers   # T-3497: the account reads need the service token


# T-963: the instrument dump has one reader and one cache policy, instrument_catalogue.instrument_catalogue
# (per IST day, explicit refresh, as_of shown). Do not add an instrument fetch here.


def historical(instrument_token: int, interval: str, start: datetime, end: datetime,
               client: Any = None, *, oi: bool = False) -> list[list]:
    """Fetch raw Kite-shaped candles through the shared client; never reads local credentials."""
    response = (client or httpx).get(
        historical_url(instrument_token, interval),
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


class GatewayReadError(RuntimeError):
    """An account read market-data could not answer; ``status`` is its Kite state (TOKEN_EXPIRED, UNCONFIGURED, ...)."""

    def __init__(self, message: str, status: str = "ERROR"):
        super().__init__(message)
        self.status = status


def _gateway_get(path: str, client: Any = None, timeout: float = 15) -> dict:
    try:
        response = (client or httpx).get(f"{base_url()}{path}", headers={**service_headers(), "X-MarketMind-Caller": "server"},
                                         timeout=timeout)
    except httpx.HTTPError as exc:
        raise GatewayReadError(f"market-data unreachable ({type(exc).__name__})", "DISCONNECTED") from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    if response.status_code != 200 or payload.get("provider") != "KITE":
        raise GatewayReadError(str(payload.get("detail") or f"market-data answered HTTP {response.status_code}"),
                               str(payload.get("status") or "ERROR"))
    return payload


def account(name: str, client: Any = None, account: str | None = None) -> Any:
    """T-1554 / T-1555: one account read (holdings, trades, orders, profile, margins) through the market-data gateway,
    used while MIA_KITE_GATEWAY_READS is on; the Kite ``data`` as Kite returned it. T-3396: ``account`` reads that Kite
    account's own book on its own key and budget (never another account's key)."""
    query = f"?account={account}" if account else ""
    return _gateway_get(f"/api/account/{name}{query}", client).get("data")


def kite_diagnostics(client: Any = None) -> list[dict]:
    """T-1554: the Kite permission probe's rows, run by market-data through its queues."""
    checks = _gateway_get("/api/diagnostics/kite", client, timeout=60).get("checks")
    return checks if isinstance(checks, list) else []
