"""The old NIFTY decision engine's provider snapshot cycle (refresh: one Kite quote + the Insight index check, recorded
as provider_health rows and observations). Retired with the engine (T-2144); every other market-data read of the
decisions service is orchestrator.market_client."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

import httpx

from orchestrator.adapters import ZerodhaAdapter
from orchestrator.config import Settings
from orchestrator.contracts import CanonicalMarketSnapshot, DataMode, DataStatus, Source
from orchestrator.market_client import MarketClient, ProviderError, _aware_provider_time, _first, insight_data_base
from orchestrator.storage import Repository


class ProviderManager:
    def __init__(
        self,
        settings: Settings,
        repository: Repository,
        client: httpx.AsyncClient | None = None,
        *,
        market: MarketClient | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.market = market or MarketClient(settings, client)
        self.market.quote_observers.append(self._record_quote)
        self._zerodha = ZerodhaAdapter()
        self._configured = {
            Source.INSIGHT: True,   # the Insight data service always has an address (INSIGHT_DATA_BASE_URL or :8004)
            Source.ZERODHA: bool(
                settings.zerodha_api_key and settings.zerodha_access_token
            ),
        }

    def initialize_health(self) -> None:
        for source, configured in self._configured.items():
            self.repository.initialize_provider_health(
                source,
                configured=configured,
                status=DataStatus.MISSING if configured else DataStatus.UNCONFIGURED,
            )

    def _zerodha_credentials(self) -> tuple[str | None, str | None]:
        api_key, access_token = self.market.zerodha_credentials()
        self._configured[Source.ZERODHA] = bool(api_key and access_token)
        return api_key, access_token

    async def _record_quote(self, row: dict[str, Any]) -> None:
        """Every valid quote the market client reads is recorded as an engine observation (as before the move)."""
        snapshot = self._zerodha.normalize_market(
            {
                "tradingsymbol": row["symbol"],
                "timestamp": row["timestamp"],
                "last_price": row["last_price"],
                "bid": row["bid"],
                "ask": row["ask"],
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "previous_close": row["close"],
                "volume": row["volume"],
                "mode": DataMode.LIVE.value,
                "status": row["status"],
                "source": "KITE_API",
                "event_id": f"{row['instrument']}|{row['timestamp']}|{row['last_price']}",
            }
        )
        # T-530: a sync SQLite write on the event loop froze every route for the 30 s busy_timeout (9 Oct).
        await asyncio.to_thread(self.repository.record_observation, snapshot)

    async def _fetch_zerodha(self) -> CanonicalMarketSnapshot:
        self._zerodha_credentials()  # preserve provider configuration state for health reporting
        response = await self.market._get_json(
            f"{insight_data_base(self.settings)}/api/market/quotes",
            params=[("symbols", self.settings.zerodha_instrument)],
        )
        data = response.get("quotes")
        instrument = self.settings.zerodha_instrument
        if not isinstance(data, Mapping) or not isinstance(
            data.get(instrument), Mapping
        ):
            raise ProviderError(
                "Zerodha response has no configured instrument", DataStatus.MISSING
            )
        quote_data = data[instrument]
        ohlc = quote_data.get("ohlc")
        if not isinstance(ohlc, Mapping):
            ohlc = {}
        timestamp = _first(
            quote_data,
            "exchange_timestamp",
            "last_trade_time",
            "timestamp",
        )
        normalized = {
            "tradingsymbol": instrument.split(":")[-1],
            "timestamp": _aware_provider_time(timestamp, local_exchange_time=True),
            "last_price": quote_data.get("last_price"),
            "open": ohlc.get("open"),
            "high": ohlc.get("high"),
            "low": ohlc.get("low"),
            "previous_close": ohlc.get("close"),
            "volume": quote_data.get("volume"),
            "mode": DataMode.LIVE.value,
            "status": DataStatus.VALID.value,
            "source": "KITE_API",
            "event_id": str(timestamp) if timestamp is not None else None,
        }
        return self._zerodha.normalize_market(normalized)

    async def _fetch_insight(self) -> CanonicalMarketSnapshot:
        _payload, snapshot = await self.market._insight_market()   # the one *_LIVE check (_insight_market)
        metadata = replace(
            snapshot.metadata,
            source=Source.INSIGHT,
            upstream_source=f"INSIGHT / {snapshot.metadata.upstream_source or ''}",
        )
        return replace(snapshot, metadata=metadata)

    async def _fetch_one(
        self,
        source: Source,
        fetcher: Callable[[], Awaitable[CanonicalMarketSnapshot]],
    ) -> dict[str, Any]:
        started = time.perf_counter()
        snapshot = None
        error: str | None = None
        status = DataStatus.DISCONNECTED
        try:
            snapshot = await fetcher()
            status = snapshot.metadata.status
            if snapshot.metadata.mode is not DataMode.LIVE:
                status = DataStatus.DELAYED
                snapshot = None
                error = "Source did not return a verified live quote"
            elif (
                datetime.now(timezone.utc)
                - snapshot.metadata.observed_at.astimezone(timezone.utc)
            ).total_seconds() > self.settings.freshness_seconds:
                status = DataStatus.STALE
                snapshot = None
                error = "Source quote is older than the configured freshness limit"
            elif (
                snapshot.metadata.observed_at.astimezone(timezone.utc)
                - datetime.now(timezone.utc)
            ).total_seconds() > 5:
                status = DataStatus.INVALID
                snapshot = None
                error = "Source quote timestamp is unexpectedly in the future"
        except ProviderError as exc:
            status = exc.status
            error = str(exc)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            status = DataStatus.INVALID
            error = f"Source payload rejected: {exc}"

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        attempted_at = datetime.now(timezone.utc)
        if snapshot:
            snapshot = replace(
                snapshot,
                metadata=replace(snapshot.metadata, latency_ms=latency_ms),
            )
        # T-530 (9 Oct stalls): these writes ran on the event-loop thread; while another writer held the lock each one
        # waited the 30 s busy_timeout and froze every route, /health included. They run in a worker thread now.
        await asyncio.to_thread(
            self.repository.set_provider_health,
            source,
            configured=self._configured[source],
            status=status,
            attempted_at=attempted_at,
            succeeded_at=attempted_at if snapshot else None,
            latency_ms=latency_ms,
            error_count=0 if snapshot or status is DataStatus.UNCONFIGURED else 1,
            last_error=error,
            upstream_source=(snapshot.metadata.upstream_source if snapshot else None),
        )
        if snapshot:
            await asyncio.to_thread(self.repository.record_observation, snapshot)
        return {
            "source": source.value,
            "status": status.value,
            "latency_ms": latency_ms,
            "error": error,
            "snapshot": snapshot,
        }

    async def refresh(self) -> list[dict[str, Any]]:
        fetchers = {
            Source.ZERODHA: self._fetch_zerodha,
            Source.INSIGHT: self._fetch_insight,
        }
        results = await asyncio.gather(
            *(self._fetch_one(source, fetcher) for source, fetcher in fetchers.items())
        )
        return [
            {key: value for key, value in result.items() if key != "attempted_at"}
            for result in results
        ]
