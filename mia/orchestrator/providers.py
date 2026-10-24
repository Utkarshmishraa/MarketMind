from __future__ import annotations

import asyncio
import math
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote as _url_quote
from zoneinfo import ZoneInfo

import httpx

from orchestrator.adapters import (
    InsightAdapter,
    ZerodhaAdapter,
)
from orchestrator.config import Settings, current_kite_credentials
from orchestrator.contracts import (
    CanonicalMarketSnapshot,
    DataMode,
    DataStatus,
    Source,
)
from orchestrator.kite_messages import KITE_LOGIN_MESSAGE
from orchestrator.storage import Repository, utc_iso

# T-409: the option chain and Kite contract facts come only from MIA's Kite-built Insight data service on loopback.
INSIGHT_DATA_DEFAULT = "http://127.0.0.1:8004"


def insight_data_base(settings: Settings) -> str:
    """Base URL of MIA's Kite-built Insight data service (INSIGHT_DATA_BASE_URL, a local service; else :8004): option
    evidence, contract facts and index levels. Owner 20 Oct: the one Insight setting (the remote reference feed and
    its INSIGHT_API_BASE_URL are retired)."""
    from orchestrator.loopback_url import require_loopback
    return require_loopback(getattr(settings, "insight_data_url", None), INSIGHT_DATA_DEFAULT, "INSIGHT_DATA_BASE_URL")


class ProviderError(RuntimeError):
    def __init__(
        self, message: str, status: DataStatus = DataStatus.DISCONNECTED
    ) -> None:
        super().__init__(message)
        self.status = status


# T-212: the message a 401/403 leaves in provider_health.last_error; health and the provider interpretation read it.
AUTH_FAILED = "Provider authentication failed"
# Failures that happen before the provider has judged the credentials: they say nothing about the token.
_NOT_JUDGED = ("Provider request timed out", "Provider request failed", "Provider returned an unexpected redirect",
               "Provider rate limit reached", "Provider returned HTTP ")
_IST = ZoneInfo("Asia/Kolkata")
_ONE_DAY = timedelta(days=1)


def kite_reset_at(now: datetime) -> datetime:
    """The latest 06:00 IST at or before `now`: Kite resets access tokens daily at that time."""
    local = now.astimezone(_IST)
    reset = local.replace(hour=6, minute=0, second=0, microsecond=0)
    return reset if local >= reset else reset - _ONE_DAY


def kite_token_state(
    row: Mapping[str, Any] | None,
    *,
    has_credentials: bool,
    now: datetime,
    credentials_saved_at: datetime | None = None,
) -> dict[str, Any]:
    """T-212: Kite session state from the Orchestrator's last Kite call (the ZERODHA provider_health row).

    connected  — Kite accepted the token on a call made since today's 06:00 IST reset (even if the quote was stale)
    expired    — Kite answered 401/403 (TokenException) to the last call: log in again
    unverified — no call since the reset or since the last login, or the call failed before Kite judged the token
    unconfigured — no API key / access token stored
    """
    if not has_credentials:
        return {"state": "unconfigured", "checked_at": None,
                "detail": "No Kite API key / access token stored: log in from MIA Settings"}
    attempted = (row or {}).get("last_attempt_at")
    if not attempted:
        return {"state": "unverified", "checked_at": None,
                "detail": "Token stored but no Kite call has checked it yet"}
    attempted_at = datetime.fromisoformat(str(attempted)).astimezone(timezone.utc)
    error = str((row or {}).get("last_error") or "")
    result = {"checked_at": utc_iso(attempted_at)}
    if credentials_saved_at and credentials_saved_at > attempted_at:
        return {**result, "state": "unverified",
                "detail": "A new Kite login was saved after the last Kite call; not checked yet"}
    if error == AUTH_FAILED:
        return {**result, "state": "expired",
                "detail": "Kite rejected the access token (HTTP 401/403 TokenException) on the last call: "
                          "log in again from MIA Settings"}
    if error.startswith(_NOT_JUDGED):
        return {**result, "state": "unverified",
                "detail": f"Last Kite call failed before Kite checked the token: {error}"}
    if error.startswith("Zerodha credentials"):
        return {**result, "state": "unconfigured", "detail": error}
    if attempted_at < kite_reset_at(now):
        return {**result, "state": "unverified",
                "detail": "Last Kite call was before today's 06:00 IST token reset"}
    return {**result, "state": "connected", "detail": "Kite accepted the access token on the last call"}


def _aware_provider_time(value: object, *, local_exchange_time: bool = False) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            parsed = datetime.fromtimestamp(int(text), timezone.utc)
        else:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except (TypeError, ValueError) as exc:
                raise ProviderError(
                    "Provider returned an invalid quote timestamp", DataStatus.INVALID
                ) from exc
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = datetime.fromtimestamp(value, timezone.utc)
    else:
        raise ProviderError("Provider quote timestamp is missing", DataStatus.MISSING)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        if not local_exchange_time:
            raise ProviderError(
                "Provider quote timestamp has no timezone", DataStatus.INVALID
            )
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    return parsed.isoformat()


def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return None


def _quote_number(
    value: object, field: str, *, allow_negative: bool = False
) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number) or (not allow_negative and number < 0):
        raise ValueError(f"{field} is outside the supported range")
    return number


class ProviderManager:
    def __init__(
        self,
        settings: Settings,
        repository: Repository,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        from orchestrator.loopback_url import service_client   # T-1381: shared TLS context, built once per process
        self.client = client or service_client(
            settings.request_timeout_seconds,
            follow_redirects=False,
            headers={"X-MarketMind-Caller": "orchestrator"},   # T-1313: market-data records who used the Kite budget
        )
        self._owns_client = client is None
        from market_contracts.kite_session import LoginBackoff
        # the index strip's pause while market-data says the Kite session must be renewed (its Retry-After)
        self._indices_login = LoginBackoff()
        self._indices_login_status = DataStatus.DISCONNECTED
        self.adapters = {
            Source.INSIGHT: InsightAdapter(),
            Source.ZERODHA: ZerodhaAdapter(),
        }
        self._configured = {
            Source.INSIGHT: True,   # the Insight data service always has an address (INSIGHT_DATA_BASE_URL or :8004)
            Source.ZERODHA: bool(
                settings.zerodha_api_key and settings.zerodha_access_token
            ),
        }

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    def initialize_health(self) -> None:
        for source, configured in self._configured.items():
            self.repository.initialize_provider_health(
                source,
                configured=configured,
                status=DataStatus.MISSING if configured else DataStatus.UNCONFIGURED,
            )

    def zerodha_credentials(self) -> tuple[str | None, str | None]:
        try:
            api_key, access_token = current_kite_credentials(self.settings)
        except (ValueError, OSError) as exc:
            raise ProviderError(
                "Zerodha credentials are incomplete", DataStatus.INVALID
            ) from exc
        self._configured[Source.ZERODHA] = bool(api_key and access_token)
        return api_key, access_token

    async def _get_json(
        self,
        url: str,
        *,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Mapping[str, Any]:
        from orchestrator.loopback_url import within
        try:   # T-1381: a total deadline (httpx's timeout is per phase); hitting it is the same 'timed out' answer
            response = await within(self.client.get(url, params=params, headers=headers),
                                    self.settings.request_timeout_seconds)
        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            raise ProviderError(
                "Provider request timed out", DataStatus.DISCONNECTED
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                "Provider request failed", DataStatus.DISCONNECTED
            ) from exc
        if response.is_redirect:
            raise ProviderError(
                "Provider returned an unexpected redirect", DataStatus.INVALID
            )
        if response.status_code in (401, 403):
            raise ProviderError(AUTH_FAILED, DataStatus.DISCONNECTED)
        if response.status_code == 429:
            raise ProviderError("Provider rate limit reached", DataStatus.DELAYED)
        if response.status_code < 200 or response.status_code >= 300:
            raise ProviderError(
                f"Provider returned HTTP {response.status_code}",
                DataStatus.DISCONNECTED,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "Provider returned invalid JSON", DataStatus.INVALID
            ) from exc
        if not isinstance(payload, Mapping):
            raise ProviderError(
                "Provider response must be a JSON object", DataStatus.INVALID
            )
        return payload

    def _insight_url(self, path: str) -> str:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Insight API paths must be local absolute paths")
        return f"{insight_data_base(self.settings)}{path}"

    async def _insight_market(self) -> tuple[Mapping[str, Any], CanonicalMarketSnapshot]:
        """The Insight data service's (Kite-built, :8004) index payload and its snapshot; any *_LIVE upstream label
        is accepted (the service reports KITE_LIVE), anything else is not a live feed. One check for both callers."""
        payload = await self._get_json(
            self._insight_url(self.settings.insight_market_path)
        )
        try:
            snapshot = self.adapters[Source.INSIGHT].normalize_market(payload)
        except (ValueError, TypeError, KeyError) as exc:
            raise ProviderError(
                f"Insight market payload rejected: {exc}", DataStatus.INVALID
            ) from exc
        upstream = snapshot.metadata.upstream_source or ""
        if not upstream.upper().endswith("_LIVE"):
            raise ProviderError(
                f"Insight market source '{upstream}' is not a live feed",
                DataStatus.INVALID,
            )
        return payload, snapshot

    async def fetch_insight_indices(self) -> Mapping[str, Any]:
        payload, snapshot = await self._insight_market()
        upstream = snapshot.metadata.upstream_source or ""
        age = (
            datetime.now(timezone.utc)
            - snapshot.metadata.observed_at.astimezone(timezone.utc)
        ).total_seconds()
        status = snapshot.metadata.status
        if snapshot.metadata.mode is not DataMode.LIVE:
            status = DataStatus.DELAYED
        elif age > self.settings.freshness_seconds:
            status = DataStatus.STALE
        elif age < -5:
            status = DataStatus.INVALID
        normalized_payload: dict[str, Any] = {}
        for key in (
            "source",
            "indices",
            "vix",
            "breadth",
            "timestamp",
            "updatedAt",
            "as_of",
        ):
            if key in payload:
                normalized_payload[key] = payload[key]
        return {
            **normalized_payload,
            "orchestrator": {
                "provider": Source.INSIGHT.value,
                "status": status.value,
                "mode": snapshot.metadata.mode.value,
                "observed_at": utc_iso(snapshot.metadata.observed_at),
                "upstream": "INSIGHT / " + upstream,
            },
        }

    async def fetch_kite_indices(self) -> dict[str, Any]:
        """T-213: index levels, India VIX and breadth from MIA's Kite-built Insight data service
        (INSIGHT_DATA_BASE_URL, :8004) for the dashboard strip.

        Unlike the Insight cross-check (fetch_insight_indices) a closed-market payload is returned, but labelled:
        `orchestrator.status` is VALID only for a *_LIVE source with a source timestamp inside the freshness
        limit; `observed_at` is the newest source timestamp or null, never the receipt time."""
        base = insight_data_base(self.settings)
        path = self.settings.insight_market_path
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Insight API paths must be local absolute paths")
        if self._indices_login.waiting():   # Kite logged out: the same answer until market-data's Retry-After passed
            raise ProviderError(KITE_LOGIN_MESSAGE, self._indices_login_status)
        from orchestrator.loopback_url import within
        try:   # T-1381: a total deadline (httpx's timeout is per phase)
            response = await within(self.client.get(f"{base}{path}"), self.settings.request_timeout_seconds)
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            raise ProviderError(
                "Insight data service (Kite) is unreachable", DataStatus.DISCONNECTED
            ) from exc
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if self._indices_login.note(response):
            unconfigured = isinstance(payload, Mapping) and payload.get("status") == "UNCONFIGURED"
            self._indices_login_status = DataStatus.UNCONFIGURED if unconfigured else DataStatus.DISCONNECTED
        if response.status_code != 200:
            upstream_status = payload.get("status") if isinstance(payload, Mapping) else None
            if upstream_status == "TOKEN_EXPIRED":
                raise ProviderError(KITE_LOGIN_MESSAGE, DataStatus.DISCONNECTED)
            if upstream_status == "UNCONFIGURED":
                raise ProviderError(KITE_LOGIN_MESSAGE, DataStatus.UNCONFIGURED)
            raise ProviderError(
                f"Insight data service (Kite) returned HTTP {response.status_code}", DataStatus.DISCONNECTED
            )
        if not isinstance(payload, Mapping) or not isinstance(payload.get("indices"), list):
            raise ProviderError("Insight data service returned no index rows", DataStatus.INVALID)

        now = datetime.now(timezone.utc)
        stamps: list[datetime] = []
        for row in payload["indices"]:
            raw = row.get("timestamp") if isinstance(row, Mapping) else None
            if not raw:
                continue
            try:
                stamps.append(datetime.fromisoformat(_aware_provider_time(raw)))
            except ProviderError:
                continue          # a row without a usable zone is not evidence of freshness
        observed = max(stamps) if stamps else None
        upstream = str(payload.get("source") or "").strip().upper()
        age = (now - observed.astimezone(timezone.utc)).total_seconds() if observed else None
        if observed is None:
            status, note = DataStatus.MISSING, "No source timestamp: not live"
        elif age < -5:
            status, note = DataStatus.INVALID, "Source timestamp is in the future"
        elif not upstream.endswith("_LIVE"):
            status, note = DataStatus.DELAYED, "Market closed: last session's values"
        elif age > self.settings.freshness_seconds:
            status, note = DataStatus.STALE, "Older than the freshness limit"
        else:
            status, note = DataStatus.VALID, "Live"
        provider = str(payload.get("provider") or "KITE")
        return {
            **{key: payload[key] for key in ("source", "provider", "indices", "vix", "breadth") if key in payload},
            "orchestrator": {
                "feed": "INSIGHT_DATA",
                "label": f"Kite via MIA Insight data ({upstream or 'unlabelled'})"
                         if provider == "KITE" else f"{provider} via MIA Insight data ({upstream or 'unlabelled'})",
                "status": status.value,
                "note": note,
                "observed_at": utc_iso(observed) if observed else None,
                "age_seconds": round(age, 1) if age is not None else None,
                "received_at": utc_iso(now),
                "upstream": f"INSIGHT_DATA / {provider} / {upstream or 'UNLABELLED'}",
            },
        }

    async def fetch_insight_options(self, atm_strike: int | None = None, *, symbol: str = "NIFTY") -> dict[str, Any]:
        """Fetch one underlying's option chain from Insight (Kite-backed data service). Returns the raw payload;
        orchestrator.insight_options.option_metrics validates it. `atm_strike` is unused (kept for callers).

        Raises ProviderError when Insight is not configured or returns invalid data.
        """
        if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9&_-]{0,29}", symbol):
            raise ValueError("Option symbol is invalid")
        base = insight_data_base(self.settings)   # T-409: never the remote reference feed
        path = self.settings.insight_option_path.replace("{symbol}", _url_quote(symbol, safe=""))
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Insight API paths must be local absolute paths")
        url = f"{base}{path}"
        try:
            payload = await self._get_json(url)
        except Exception as exc:
            raise ProviderError(f"Insight option chain failed: {exc}", DataStatus.DELAYED) from exc
        return payload

    async def fetch_insight_status(self) -> dict[str, Any]:
        payload = await self._get_json(self._insight_url("/api/provider/status"))
        token_valid = payload.get("token_valid")
        return {
            "provider": Source.INSIGHT.value,
            "configured": bool(
                payload.get("is_configured", payload.get("configured", False))
            ),
            "has_token": bool(
                payload.get("has_token", payload.get("token_present", False))
            ),
            "token_valid": token_valid if isinstance(token_valid, bool) else None,
            "upstream": "INSIGHT",
        }

    async def _fetch_zerodha(self) -> CanonicalMarketSnapshot:
        self.zerodha_credentials()  # preserve provider configuration state for health reporting
        response = await self._get_json(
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
        return self.adapters[Source.ZERODHA].normalize_market(normalized)

    async def fetch_zerodha_quotes(
        self,
        instruments: list[str],
    ) -> list[dict[str, Any]]:
        """T-374 (M-005): one Kite /quote result is shared for KITE_QUOTE_CACHE_SECONDS (default 2) and concurrent
        identical requests are coalesced, so Tracker polling, browser quotes and the decision cycle cannot multiply
        calls on the 1 req/s quote budget. Failures are never cached."""
        import os
        try:
            ttl = float(os.getenv("KITE_QUOTE_CACHE_SECONDS", "") or 2.0)
        except ValueError:
            ttl = 2.0
        if ttl <= 0:
            return await self._fetch_zerodha_quotes(instruments)
        cache = self.__dict__.setdefault("_quote_cache", {})
        key = (self.zerodha_credentials(), tuple(instruments))   # a rotated token must not see a stale answer
        hit = cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return [dict(row) for row in hit[1]]
        flights = self.__dict__.setdefault("_quote_flights", {})
        flight = flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(self._fetch_zerodha_quotes(instruments))
            flights[key] = flight
            flight.add_done_callback(lambda _f, k=key: flights.pop(k, None))
        rows = await asyncio.shield(flight)
        cache[key] = (time.monotonic(), rows)
        if len(cache) > 64:
            for old in sorted(cache, key=lambda k: cache[k][0])[:32]:
                cache.pop(old, None)
        return [dict(row) for row in rows]

    async def _fetch_zerodha_quotes(
        self,
        instruments: list[str],
    ) -> list[dict[str, Any]]:
        self.zerodha_credentials()  # preserve provider configuration state for health reporting
        response = await self._get_json(
            f"{insight_data_base(self.settings)}/api/market/quotes",
            params=[("symbols", instrument) for instrument in instruments],
        )
        rows = response.get("quotes")
        if not isinstance(rows, Mapping):
            raise ProviderError(
                "Zerodha response has no quote data object", DataStatus.INVALID
            )

        now = datetime.now(timezone.utc)
        quotes: list[dict[str, Any]] = []
        for instrument in instruments:
            quote = rows.get(instrument)
            symbol = instrument.split(":", 1)[-1]
            if not isinstance(quote, Mapping):
                quotes.append(
                    {
                        "source": Source.ZERODHA.value,
                        "instrument": instrument,
                        "symbol": symbol,
                        "status": DataStatus.MISSING.value,
                        "error": "Quote missing from Zerodha response",
                    }
                )
                continue

            last_price = quote.get("last_price")
            if (
                isinstance(last_price, bool)
                or not isinstance(last_price, (int, float))
                or not math.isfinite(float(last_price))
                or float(last_price) <= 0
            ):
                quotes.append(
                    {
                        "source": Source.ZERODHA.value,
                        "instrument": instrument,
                        "symbol": symbol,
                        "status": DataStatus.INVALID.value,
                        "error": "Zerodha returned an invalid last price",
                    }
                )
                continue

            timestamp = _first(
                quote,
                "exchange_timestamp",
                "last_trade_time",
                "timestamp",
            )
            try:
                observed_at = datetime.fromisoformat(
                    _aware_provider_time(timestamp, local_exchange_time=True)
                )
            except ProviderError as exc:
                quotes.append(
                    {
                        "source": Source.ZERODHA.value,
                        "instrument": instrument,
                        "symbol": symbol,
                        "status": exc.status.value,
                        "error": str(exc),
                    }
                )
                continue

            age = (now - observed_at.astimezone(timezone.utc)).total_seconds()
            status = DataStatus.VALID
            error = None
            # T-1148 (owner 24 Oct; the T-1327 rule): market-data answered from the Kite stream, which is connected,
            # holds the instrument and got no trade or book update since (stream_quote QUIET): the last price stands,
            # labelled "last trade HH:MM", never STALE. Its timestamp stays the last update's own exchange time.
            stream = quote.get("stream") if isinstance(quote.get("stream"), Mapping) else {}
            quiet = stream.get("state") == "QUIET"
            if age > self.settings.freshness_seconds and not quiet:
                status = DataStatus.STALE
                error = "Quote is older than the configured freshness limit"
            elif age < -5:
                status = DataStatus.INVALID
                error = "Quote timestamp is unexpectedly in the future"

            ohlc = quote.get("ohlc")
            if not isinstance(ohlc, Mapping):
                ohlc = {}
            depth = quote.get("depth")
            buy = depth.get("buy") if isinstance(depth, Mapping) else None
            sell = depth.get("sell") if isinstance(depth, Mapping) else None
            bid_raw = (
                buy[0].get("price")
                if isinstance(buy, list) and buy and isinstance(buy[0], Mapping)
                else None
            )
            ask_raw = (
                sell[0].get("price")
                if isinstance(sell, list) and sell and isinstance(sell[0], Mapping)
                else None
            )
            try:
                bid = _quote_number(bid_raw, "bid")
                ask = _quote_number(ask_raw, "ask")
                open_price = _quote_number(ohlc.get("open"), "open")
                high = _quote_number(ohlc.get("high"), "high")
                low = _quote_number(ohlc.get("low"), "low")
                close = _quote_number(ohlc.get("close"), "close")
                volume_raw = quote.get("volume")
                if volume_raw is not None and (
                    isinstance(volume_raw, bool)
                    or not isinstance(volume_raw, int)
                    or volume_raw < 0
                ):
                    raise ValueError("volume must be a nonnegative integer")
                net_change = _quote_number(
                    quote.get("net_change"),
                    "net_change",
                    allow_negative=True,
                )
                change = _quote_number(
                    quote.get("change"),
                    "change",
                    allow_negative=True,
                )
                if bid is not None and ask is not None and bid > ask:
                    raise ValueError("bid must not exceed ask")
            except (TypeError, ValueError) as exc:
                quotes.append(
                    {
                        "source": Source.ZERODHA.value,
                        "instrument": instrument,
                        "symbol": symbol,
                        "status": DataStatus.INVALID.value,
                        "error": str(exc),
                    }
                )
                continue
            quotes.append(
                {
                    "source": Source.ZERODHA.value,
                    "instrument": instrument,
                    "symbol": symbol,
                    "exchange": instrument.split(":", 1)[0],
                    "last_price": float(last_price),
                    "bid": bid,
                    "ask": ask,
                    "open": open_price,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": volume_raw,
                    "net_change": net_change,
                    "change": change,
                    "timestamp": observed_at.isoformat(),
                    "status": status.value,
                    "error": error,
                    # T-1148: which feed answered (KITE_WEBSOCKET / KITE_REST) and the stream's own label
                    "feed": quote.get("feed"),
                    "price_label": stream.get("label"),
                }
            )
            snapshot = self.adapters[Source.ZERODHA].normalize_market(
                {
                    "tradingsymbol": symbol,
                    "timestamp": observed_at.isoformat(),
                    "last_price": float(last_price),
                    "bid": bid,
                    "ask": ask,
                    "open": open_price,
                    "high": high,
                    "low": low,
                    "previous_close": close,
                    "volume": volume_raw,
                    "mode": DataMode.LIVE.value,
                    "status": status.value,
                    "source": "KITE_API",
                    "event_id": f"{instrument}|{observed_at.isoformat()}|{last_price}",
                }
            )
            # T-530: a sync SQLite write on the event loop froze every route for the 30 s busy_timeout (9 Oct).
            await asyncio.to_thread(self.repository.record_observation, snapshot)
        return quotes

    async def _fetch_insight(self) -> CanonicalMarketSnapshot:
        _payload, snapshot = await self._insight_market()   # the one *_LIVE check (_insight_market)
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
