"""Kite reads of the Insight data service, each payload labelled with its provider (T-150, T-1166).

Kite through this service is the one market-data provider (owner 20 Oct: the remote, Fyers-backed Insight server is
decommissioned). T-1166 removed the per-data-type source selector (/api/sources, its saved choice and router): with one
provider it had one choice. Every payload still carries `provider` and keeps its feed `source` (KITE_LIVE, KITE_CLOSED,
KITE_STALE, KITE_LAST_SESSION, ...), so the honest-data labels are unchanged. OI analytics and active strikes are
computed from the same option chain. Read-only market-data GETs only; no order endpoint exists.
"""
from __future__ import annotations

from insight_data.chain import InsightData
from insight_data.domain.chain_view import active_strikes_from_chain, oi_analytics_from_chain

KITE = "KITE"


def _labelled(payload: dict) -> dict:
    payload["provider"] = KITE
    return payload


class KiteSource:
    """Kite via the InsightData builders (T-143); every answer names its provider."""

    def __init__(self, data: InsightData):
        self.data = data

    async def indices(self) -> dict:
        return _labelled(dict(await self.data.indices_served()))   # T-1267: never waits behind a Kite rebuild

    async def option_chain(self, symbol: str, expiry: str | None = None) -> dict:
        # T-951: never waits behind a Kite rebuild
        return _labelled(dict(await self.data.option_chain_served(symbol, expiry)))

    async def chain_and_analytics(self, symbol: str) -> tuple[dict, dict]:
        """The served chain and the OI analytics derived from that same chain (one read, T-1955)."""
        chain = await self.option_chain(symbol)
        return chain, _labelled(oi_analytics_from_chain(chain))

    async def oi_analytics(self, symbol: str) -> dict:
        return (await self.chain_and_analytics(symbol))[1]

    async def active_strikes(self, symbol: str) -> dict:
        return _labelled(active_strikes_from_chain(await self.option_chain(symbol)))

    async def option_candles(self, symbol, strike, option_type, interval) -> dict:
        body = dict(await self.data.option_candles(symbol, strike, option_type, interval))
        if isinstance(body.get("data"), dict):
            body["data"] = {**body["data"], "provider": KITE}
        return _labelled(body)

    async def instrument_facts(self, symbol: str) -> dict:
        return _labelled(dict(await self.data.instrument_facts(symbol)))
