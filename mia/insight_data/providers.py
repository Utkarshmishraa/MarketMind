"""Data-source selector for the Insight data service (T-150 phase 1).

One provider interface; derived data (option chain analytics, OI analytics, active strikes, option history) is
built from the provider chosen per data type. Kite is the implemented provider; the remote Insight server
(Fyers-backed; the old compare.py was removed by T-901) is a second provider for what its HTTP API offers.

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
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx

from insight_data.chain import CONFIG_DIR, InsightData, active_strikes_from_chain, oi_analytics_from_chain
from insight_data.kite import credentials
from insight_data.options import IST, analytics, buildup

log = logging.getLogger(__name__)

KITE = "KITE"
INSIGHT_REMOTE = "INSIGHT_REMOTE"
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


def remote_base_url() -> str | None:
    """Remote Insight base URL from the environment (the same setting Orchestrator uses); None when unset."""
    url = (os.getenv("INSIGHT_REMOTE_BASE_URL") or os.getenv("INSIGHT_API_BASE_URL") or "").strip().rstrip("/")
    return url or None


# ── providers ─────────────────────────────────────────────────────────────────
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
        return await self.data.indices()

    async def option_chain(self, symbol: str, expiry: str | None = None) -> dict:
        return await self.data.option_chain_served(symbol, expiry)   # T-951: never waits behind a Kite rebuild

    async def option_candles(self, symbol, strike, option_type, interval) -> dict:
        return await self.data.option_candles(symbol, strike, option_type, interval)

    async def instrument_facts(self, symbol: str) -> dict:
        return await self.data.instrument_facts(symbol)


def _config_lot_sizes() -> dict[str, int]:
    import yaml
    try:
        data = yaml.safe_load((CONFIG_DIR / "instruments.yaml").read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    return {str(i["instrument_id"]).upper(): int(i["lot_size"]) for i in data.get("instruments", [])
            if i.get("instrument_id") and isinstance(i.get("lot_size"), int)}


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class RemoteInsightProvider:
    """The remote Insight server's HTTP API (same paths as this service). Its option OI is reported in lots; it is
    converted to contracts with the lot size in config/instruments.yaml (Kite-verified, T-146) and labelled. Chain
    analytics are recomputed here with MIA's formulas; the remote's own figures are kept under `upstream_reported`."""
    name, label = INSIGHT_REMOTE, "Remote Insight server (Fyers-backed)"
    supports = frozenset({"indices", "option_chain", "history"})

    def __init__(self, base_url: str | None = None, client: httpx.AsyncClient | None = None, ttl: float = 3.0):
        self.base_url = base_url if base_url is not None else remote_base_url()
        self.client = client or httpx.AsyncClient(timeout=15.0)
        self.ttl = ttl
        self.lot_sizes = _config_lot_sizes()
        self.last_error: str | None = None
        self._cache: dict[str, tuple[float, object]] = {}
        self._status: tuple[float, dict] | None = None

    def configured(self) -> bool:
        return bool(self.base_url)

    async def _get(self, path: str, params: dict | None = None):
        if not self.base_url:
            raise ProviderError("Remote Insight is not configured (set INSIGHT_REMOTE_BASE_URL)", "UNCONFIGURED", self.name)
        key = path + json.dumps(params or {}, sort_keys=True)
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        try:
            r = await self.client.get(f"{self.base_url}{path}", params=params)
        except httpx.HTTPError as exc:
            self.last_error = f"Remote Insight request failed: {type(exc).__name__}"
            raise ProviderError(self.last_error, "DISCONNECTED", self.name) from exc
        if r.status_code != 200:
            self.last_error = f"Remote Insight returned HTTP {r.status_code} for {path}"
            raise ProviderError(self.last_error, "MISSING" if r.status_code == 404 else "ERROR", self.name)
        try:
            body = r.json()
        except ValueError as exc:
            self.last_error = f"Remote Insight returned non-JSON for {path}"
            raise ProviderError(self.last_error, "ERROR", self.name) from exc
        self.last_error = None
        self._cache[key] = (time.monotonic(), body)
        return body

    async def feed_status(self) -> dict:
        """The remote's own feed status (/api/fyers/status), cached 30 s; only non-secret flags are kept."""
        if self._status and time.monotonic() - self._status[0] < 30:
            return self._status[1]
        try:
            raw = await self._get("/api/fyers/status")
            status = {k: raw.get(k) for k in ("is_configured", "has_token", "token_valid") if k in raw}
            status["reachable"] = True
            if raw.get("last_error"):
                status["last_error"] = str(raw["last_error"])[:200]
        except ProviderError as exc:
            status = {"reachable": False, "last_error": str(exc)}
        self._status = (time.monotonic(), status)
        return status

    async def health(self) -> dict:
        if not self.base_url:
            return {"configured": False, "healthy": False, "last_error": "INSIGHT_REMOTE_BASE_URL is not set"}
        feed = await self.feed_status()
        authenticated = feed.get("token_valid") is True or (feed.get("has_token") is True and feed.get("is_configured") is True)
        return {"configured": True, "reachable": feed.get("reachable", False), "feed": feed,
                "healthy": bool(feed.get("reachable")) and authenticated,
                "last_error": self.last_error or feed.get("last_error")}

    def _label(self, payload: dict) -> dict:
        payload["upstream_source"] = payload.get("source")
        payload["provider"] = self.name
        payload["fetched_at"] = datetime.now(IST).isoformat()
        return payload

    def _lot(self, symbol: str) -> int | None:
        return self.lot_sizes.get(symbol.upper())

    async def indices(self) -> dict:
        return self._label(dict(await self._get("/api/market/indices")))

    async def option_chain(self, symbol: str, expiry: str | None = None) -> dict:
        symbol = symbol.upper()
        raw = await self._get(f"/api/market/option-chain/{symbol}", {"expiry": expiry} if expiry else None)
        lot = self._lot(symbol)
        factor = lot or 1

        def oi(value):
            value = _num(value)
            return int(value * factor) if value is not None else None

        rows = []
        for r in raw.get("strikes") or []:
            strike = _num(r.get("strikePrice"))
            if strike is None:
                continue
            row = {"strikePrice": float(strike), "expiryDate": r.get("expiryDate")}
            for side in ("CE", "PE"):
                s = r.get(side) or {}
                change, oi_chg = _num(s.get("change")), oi(s.get("changeinOpenInterest"))
                row[side] = {"strikePrice": float(strike), "expiryDate": s.get("expiryDate", r.get("expiryDate")),
                             "lastPrice": _num(s.get("lastPrice")), "change": change, "pChange": _num(s.get("pChange")),
                             "openInterest": oi(s.get("openInterest")), "changeinOpenInterest": oi_chg,
                             "totalTradedVolume": _num(s.get("totalTradedVolume")),
                             "impliedVolatility": _num(s.get("impliedVolatility")),
                             "bidprice": _num(s.get("bidprice")), "askPrice": _num(s.get("askPrice")),
                             "open": _num(s.get("open")), "buildup": buildup(change, oi_chg),
                             "tradingsymbol": s.get("tradingsymbol"), "timestamp": s.get("timestamp")}
            rows.append(row)
        rows.sort(key=lambda r: r["strikePrice"])
        strikes = [r["strikePrice"] for r in rows]
        gaps = [round(b - a, 2) for a, b in zip(strikes, strikes[1:]) if b > a]
        step = float(Counter(gaps).most_common(1)[0][0]) if gaps else None
        spot, atm = _num(raw.get("spot_price")), _num(raw.get("atm_strike"))
        if spot is None or atm is None or step is None or not rows:
            raise ProviderError(f"Remote Insight option chain for {symbol} has no usable spot/ATM/strikes",
                                "MISSING", self.name)
        stats = analytics(rows, spot, float(atm), step)
        return {"symbol": symbol, "spot_price": spot, "atm_strike": float(atm), "strike_step": step,
                "lot_size": lot, "expiry": raw.get("expiry"), "expiry_list": raw.get("expiry_list") or [],
                "pcr": stats["pcr"], "pcr_atm_5": stats["pcr_atm_5"], "max_pain": stats["max_pain"],
                "total_ce_oi": stats["total_ce_oi"], "total_pe_oi": stats["total_pe_oi"], "strikes": rows,
                "source": raw.get("source"), "upstream_source": raw.get("source"), "provider": self.name,
                # Never invented: the remote chain carries no exchange timestamp unless it sends one.
                "timestamp": raw.get("timestamp"), "fetched_at": datetime.now(IST).isoformat(),
                "oi_unit": "contracts" if lot else "lots",
                "oi_conversion": {"from": "lots", "lot_size": lot, "lot_size_source": "config/instruments.yaml"}
                if lot else {"from": "lots", "lot_size": None, "note": "no configured lot size: OI left in lots"},
                "oi_change_status": "AS_REPORTED_BY_REMOTE",
                "upstream_reported": {k: raw.get(k) for k in ("pcr", "pcr_atm_5", "max_pain", "total_ce_oi", "total_pe_oi")},
                "upstream_feed": await self.feed_status(),
                "_analytics": stats}

    async def option_candles(self, symbol, strike, option_type, interval) -> dict:
        params = {"option_type": option_type.upper(), "interval": interval}
        if strike:
            params["strike"] = strike
        body = dict(await self._get(f"/api/option-chart/candles/{symbol.upper()}", params))
        data = dict(body.get("data") or {})
        lot = self._lot(symbol)
        if lot and isinstance(data.get("candles"), list):
            data["candles"] = [{**c, "oi": int(c["oi"] * lot) if _num(c.get("oi")) is not None else c.get("oi")}
                               if isinstance(c, dict) else c for c in data["candles"]]
        data.update({"provider": self.name, "upstream_source": data.get("source"), "oi_unit": "contracts" if lot else "lots"})
        body["data"] = data
        return self._label(body)

    async def instrument_facts(self, symbol: str) -> dict:
        raise ProviderError("Remote Insight has no contract-facts API", "UNSUPPORTED", self.name)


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
        return self.store.load()["selection"]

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
                log.info("insight data source changed", extra={"athena_event": "insight_source_changed",
                         "athena_fields": {"data_type": data_type, "from": previous, "to": provider}})
        health = await target.health()
        return {"data_type": data_type, "previous": previous, "selected": provider, "changed": previous != provider,
                "provider_health": health, "selection": state["selection"],
                "warning": None if health.get("healthy") else f"{provider} is selected but not healthy: "
                                                              f"{health.get('last_error') or 'feed not authenticated'}"}
