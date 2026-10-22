"""Data-source selector for the Insight data service (T-150 phase 1).

One provider interface; derived data (option chain analytics, OI analytics, active strikes, option history) is
built from the provider chosen per data type. Kite is the one provider (owner 20 Oct: the remote, Fyers-backed
Insight server is decommissioned); the selector stays so a future provider plugs in the same way.

Rules:
- Every payload carries `provider` (and keeps its feed `source`), plus `source_selection` naming the data type
  and provider that produced it.
- A request is answered by exactly one provider. OI analytics and active strikes are computed from the same
  option chain; nothing is merged across providers.
- The choice is persisted server-side (`<INSIGHT_DATA_CACHE>/sources.json`), never in the browser.
- A selected provider that is unconfigured or failing answers with an error naming it. There is no silent
  fallback to another provider.
Read-only market-data GETs only; no order endpoint exists.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path

from insight_data.chain import InsightData, active_strikes_from_chain, oi_analytics_from_chain
from insight_data.kite import credentials
from insight_data.options import IST

log = logging.getLogger(__name__)

KITE = "KITE"
# Data types a user can point at a provider. OI analytics and active strikes follow `option_chain`.
DATA_TYPES = {
    "indices": "Index quotes, VIX and breadth",
    "option_chain": "Option chain and everything derived from it (OI analytics, active strikes, PCR, max pain)",
    "history": "Option candles (intraday history with OI)",
    "instruments": "Contract facts: lot size, strike step, expiries",
}
DEFAULT_SELECTION = {t: KITE for t in DATA_TYPES}
HISTORY_LIMIT = 20


class ProviderError(RuntimeError):
    def __init__(self, message: str, status: str = "ERROR", provider: str | None = None):
        super().__init__(message)
        self.status, self.provider = status, provider


class KiteProvider:
    """Kite via the existing InsightData builders (T-143)."""
    name, label = KITE, "Zerodha Kite (MIA's own data service)"
    supports = frozenset(DATA_TYPES)

    def __init__(self, data: InsightData):
        self.data = data

    def configured(self) -> bool:
        return bool(credentials()[0])

    async def health(self) -> dict:
        api_key, token = credentials()
        error = getattr(self.data.kite, "last_error", None)
        return {"configured": bool(api_key), "logged_in": bool(api_key and token),
                "healthy": bool(api_key and token) and not error, "last_error": error}

    async def indices(self) -> dict:
        return await self.data.indices_served()   # T-1267: never waits behind a Kite rebuild

    async def option_chain(self, symbol: str, expiry: str | None = None) -> dict:
        return await self.data.option_chain_served(symbol, expiry)   # T-951: never waits behind a Kite rebuild

    async def option_candles(self, symbol, strike, option_type, interval) -> dict:
        return await self.data.option_candles(symbol, strike, option_type, interval)

    async def instrument_facts(self, symbol: str) -> dict:
        return await self.data.instrument_facts(symbol)


# ── persisted selection ───────────────────────────────────────────────────────
class SelectionStore:
    """{data_type: provider} in one JSON file, written atomically. Server-side only."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        try:
            body = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = {}
        selection = {**DEFAULT_SELECTION, **{k: v for k, v in (body.get("selection") or {}).items() if k in DATA_TYPES}}
        return {"selection": selection, "updated_at": body.get("updated_at"), "history": body.get("history") or []}

    def save(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".sources-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1)
        os.replace(tmp, self.path)


# ── router ────────────────────────────────────────────────────────────────────
class SourceRouter:
    """Dispatches each request to the one provider selected for its data type and stamps the result."""

    def __init__(self, providers: list, store: SelectionStore):
        self.providers = {p.name: p for p in providers}
        self.store = store
        self._lock = asyncio.Lock()

    def selection(self) -> dict:
        # a saved choice of a provider this service no longer has (the decommissioned remote, owner 20 Oct) reads as Kite
        return {t: (p if p in self.providers else KITE) for t, p in self.store.load()["selection"].items()}

    def provider_for(self, data_type: str):
        name = self.selection()[data_type]
        provider = self.providers.get(name)
        if provider is None or data_type not in provider.supports:
            raise ProviderError(f"Selected source {name} cannot serve {data_type}; choose another in /api/sources",
                                "UNSUPPORTED", name)
        return provider

    @staticmethod
    def _stamp(payload: dict, data_type: str, provider) -> dict:
        payload["provider"] = provider.name
        payload["source_selection"] = {"data_type": data_type, "provider": provider.name}
        return payload

    async def indices(self) -> dict:
        p = self.provider_for("indices")
        return self._stamp(dict(await p.indices()), "indices", p)

    async def chain_with_provider(self, symbol: str, expiry: str | None = None) -> tuple[dict, object]:
        p = self.provider_for("option_chain")
        return dict(await p.option_chain(symbol, expiry)), p

    async def option_chain(self, symbol: str, expiry: str | None = None) -> dict:
        chain, p = await self.chain_with_provider(symbol, expiry)
        return self._stamp(chain, "option_chain", p)

    async def oi_analytics(self, symbol: str) -> dict:
        chain, p = await self.chain_with_provider(symbol)
        return self._stamp(oi_analytics_from_chain(chain), "option_chain", p)

    async def active_strikes(self, symbol: str) -> dict:
        chain, p = await self.chain_with_provider(symbol)
        return self._stamp(active_strikes_from_chain(chain), "option_chain", p)

    async def option_candles(self, symbol, strike, option_type, interval) -> dict:
        p = self.provider_for("history")
        body = dict(await p.option_candles(symbol, strike, option_type, interval))
        if isinstance(body.get("data"), dict):
            body["data"] = {**body["data"], "provider": p.name}
        return self._stamp(body, "history", p)

    async def instrument_facts(self, symbol: str) -> dict:
        p = self.provider_for("instruments")
        return self._stamp(dict(await p.instrument_facts(symbol)), "instruments", p)

    async def describe(self) -> dict:
        state = self.store.load()
        providers = []
        for p in self.providers.values():
            try:
                health = await p.health()
            except Exception as exc:  # noqa: BLE001 — a failing health probe is reported, not raised
                health = {"healthy": False, "last_error": f"health check failed: {type(exc).__name__}"}
            providers.append({"name": p.name, "label": p.label, "supports": sorted(p.supports), **health})
        return {"data_types": DATA_TYPES, "providers": providers, "selection": state["selection"],
                "default": DEFAULT_SELECTION, "updated_at": state["updated_at"], "history": state["history"][-HISTORY_LIMIT:],
                "rules": ["Each data type is served by exactly one provider; values carry `provider` and `source`.",
                          "OI analytics and active strikes follow option_chain.",
                          "No automatic fallback: a failing selected provider returns an error naming it."]}

    async def select(self, data_type: str, provider: str) -> dict:
        if data_type not in DATA_TYPES:
            raise ProviderError(f"Unknown data type {data_type}", "INVALID")
        target = self.providers.get(provider)
        if target is None:
            raise ProviderError(f"Unknown provider {provider}", "INVALID")
        if data_type not in target.supports:
            raise ProviderError(f"{provider} does not provide {data_type}", "INVALID", provider)
        if not target.configured():
            raise ProviderError(f"{provider} is not configured", "UNCONFIGURED", provider)
        async with self._lock:
            state = self.store.load()
            previous = state["selection"][data_type]
            now = datetime.now(IST).isoformat()
            if previous != provider:
                state["selection"][data_type] = provider
                state["history"] = (state["history"] + [{"at": now, "data_type": data_type, "from": previous,
                                                         "to": provider}])[-HISTORY_LIMIT:]
                state["updated_at"] = now
                await asyncio.to_thread(self.store.save, state)
                log.info("insight data source changed", extra={"log_event": "insight_source_changed",
                         "log_fields": {"data_type": data_type, "from": previous, "to": provider}})
        health = await target.health()
        return {"data_type": data_type, "previous": previous, "selected": provider, "changed": previous != provider,
                "provider_health": health, "selection": state["selection"],
                "warning": None if health.get("healthy") else f"{provider} is selected but not healthy: "
                                                              f"{health.get('last_error') or 'feed not authenticated'}"}
