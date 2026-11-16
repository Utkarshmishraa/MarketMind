"""T-2144: the decisions service's ONE client of the market-data service (core's Kite-built Insight data service on
loopback, :8004). Index levels (/api/market/indices), quotes (/api/market/quotes), the option chain, the provider
status, contract facts, charts and the NIFTY context all read through it; it never calls Kite itself. Also the Kite
session state (kite_token_state: market-data judges the token) and the market-data base URL (insight_data_base /
INSIGHT_DATA_DEFAULT)."""
from __future__ import annotations

import asyncio
import math
import os
import re
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote as _url_quote

import httpx

from ideas.clock import IST
from ideas.config import Settings, current_kite_credentials
from ideas.contracts import DataStatus, Source
from ideas.kite_messages import KITE_LOGIN_MESSAGE
from ideas.storage import utc_iso

# T-409: the option chain and Kite contract facts come only from core's Kite-built Insight data service on loopback.
INSIGHT_DATA_DEFAULT = "http://127.0.0.1:8004"


def insight_data_base(settings: Settings) -> str:
    """Base URL of core's Kite-built Insight data service (INSIGHT_DATA_BASE_URL, a local service; else :8004): option
    evidence, contract facts and index levels. Owner 20 Oct: the one Insight setting (the remote reference feed and
    its INSIGHT_API_BASE_URL are retired)."""
    from ideas.loopback_url import market_data_url
    return market_data_url(getattr(settings, "insight_data_url", None))


class ProviderError(RuntimeError):
    def __init__(
        self, message: str, status: DataStatus = DataStatus.DISCONNECTED
    ) -> None:
        super().__init__(message)
        self.status = status


# T-212: the message of a 401/403 from market-data (a rejected Kite token); the quotes route turns it into the login text.
AUTH_FAILED = "Provider authentication failed"
# T-3262 / T-3258 (served_kite_indices): technical windows, no trading value. Keep = market-data's own index-list TTL
# (3 s, market_data chain ttl); serve stale in session = the 10 s a dashboard strip poll already shows between reads.
# Each read re-labels the rows from their own Kite timestamps, so the freshness verdict is never older than the read.
INDICES_KEEP_S = 3.0
INDICES_SERVE_STALE_S = 10.0


def kite_token_state(witness: Mapping[str, Any] | None, *, has_credentials: bool, now: datetime) -> dict[str, Any]:
    """T-212 / T-2144: the Kite session state as the market-data service (the only Kite market-data client, which
    reads the same session file) judged it on its /health (``witness``: {"state", "detail"}); this service makes no Kite
    call of its own since the old NIFTY engine was retired.

    connected    - market-data says the token is VALID
    expired      - market-data says Kite rejected it (EXPIRED): log in again
    unverified   - market-data did not answer, or has not judged the token yet
    unconfigured - no API key / access token stored
    """
    if not has_credentials:
        return {"state": "unconfigured", "checked_at": None,
                "detail": "No Kite API key / access token stored: log in from Settings"}
    state = (witness or {}).get("state")
    detail = (witness or {}).get("detail")
    if state == "VALID":
        return {"state": "connected", "checked_at": utc_iso(now),
                "detail": f"{detail or 'Kite accepted the access token'} (checked by the market-data service)"}
    if state == "EXPIRED":
        return {"state": "expired", "checked_at": utc_iso(now),
                "detail": f"{detail or 'Kite rejected the access token'} (checked by the market-data service): "
                          "log in again from Settings"}
    return {"state": "unverified", "checked_at": None,
            "detail": f"Token stored; the market-data service has not confirmed it ({state or 'no answer'})"}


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
        parsed = parsed.replace(tzinfo=IST)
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


class MarketClient:
    """The market-data HTTP reads of the decisions service (one shared loopback client, caller-tagged)."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        from ideas.loopback_url import service_client   # T-1381: shared TLS context, built once per process
        self.client = client or service_client(
            settings.request_timeout_seconds,
            follow_redirects=False,
            headers={"X-MarketMind-Caller": "orchestrator"},   # T-1313: market-data records who used the Kite budget
        )
        self._owns_client = client is None
        from shared.contracts.kite_session import LoginBackoff
        # the index strip's pause while market-data says the Kite session must be renewed (its Retry-After)
        self._indices_login = LoginBackoff()
        self._indices_login_status = DataStatus.DISCONNECTED
        self.last_indices: dict[str, Any] | None = None   # T-3266: the last good index answer (fetch_kite_indices)

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    def zerodha_credentials(self) -> tuple[str | None, str | None]:
        try:
            return current_kite_credentials(self.settings)
        except (ValueError, OSError) as exc:
            raise ProviderError(
                "Zerodha credentials are incomplete", DataStatus.INVALID
            ) from exc

    async def _get_json(
        self,
        url: str,
        *,
        params: list[tuple[str, str]] | dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Mapping[str, Any]:
        from ideas.loopback_url import within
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

    async def fetch_kite_indices(self) -> dict[str, Any]:
        """T-213: index levels, India VIX and breadth from core's Kite-built Insight data service
        (INSIGHT_DATA_BASE_URL, :8004) for the dashboard strip.

        A closed-market payload is returned, but labelled:
        `orchestrator.status` is VALID only for a *_LIVE source with a source timestamp inside the freshness
        limit; `observed_at` is the newest source timestamp or null, never the receipt time."""
        payload = await self.fetch_kite_indices_payload()
        return self.label_kite_indices(payload, datetime.now(timezone.utc))

    async def fetch_kite_indices_payload(self) -> Mapping[str, Any]:
        """market-data's index body as it answered (validated), unlabelled (label_kite_indices labels it)."""
        base = insight_data_base(self.settings)
        path = self.settings.insight_market_path
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Insight API paths must be local absolute paths")
        if self._indices_login.waiting():   # Kite logged out: the same answer until market-data's Retry-After passed
            raise ProviderError(KITE_LOGIN_MESSAGE, self._indices_login_status)
        from ideas.loopback_url import within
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
        return payload

    async def served_kite_indices(self) -> dict[str, Any]:
        """T-3262 / T-3258 (perf probe 10 Nov 20:31, 23:03 and 03:35 IST: /api/ideas/market/indices 4.8-5.2 s, the
        Backtest, System and Chart pages with it, while it answered in 15-145 ms otherwise): every read of the strip
        asked market-data again and waited for it, so a market-data answer that queued behind the night's Kite history
        work held the reader up to this service's 5 s deadline. The strip route (GET /api/ideas/market/indices)
        now takes the last answer market-data gave (kept INDICES_KEEP_S) and, inside the serve window, is answered at
        once while ONE background read replaces it; each read labels the rows again from their own Kite timestamps
        (label_kite_indices), so a kept answer is never shown as live past its freshness. The serve window follows the
        one quiet-market rule (shared.session.quiet_since): an answer fetched after the close that began the current
        quiet spell holds the values the exchange shows until the next pre-open (no age limit); otherwise
        INDICES_SERVE_STALE_S. The engines (the NIFTY context) keep calling fetch_kite_indices directly."""
        from ideas.read_flights import KeptAnswers

        kept = getattr(self, "_kept_indices", None)
        if kept is None:
            self._indices_fetched_wall = None

            def window() -> float:
                import shared.session
                built = self._indices_fetched_wall
                try:
                    since = shared.session.quiet_since(datetime.now(IST))
                except Exception:  # noqa: BLE001 - the calendar cannot say: the in-session window (fail closed)
                    since = None
                return math.inf if built is not None and since is not None and built >= since else INDICES_SERVE_STALE_S
            kept = self._kept_indices = KeptAnswers(time.monotonic, INDICES_KEEP_S, window, 1)

        async def build() -> tuple[Mapping[str, Any], datetime]:
            fetched = datetime.now(IST)
            payload = await self.fetch_kite_indices_payload()
            self._indices_fetched_wall = fetched
            return payload, datetime.now(timezone.utc)
        _how, (payload, received) = await kept.read("indices", None, None, build)
        return self.label_kite_indices(payload, datetime.now(timezone.utc), received)

    def label_kite_indices(self, payload: Mapping[str, Any], now: datetime,
                           received: datetime | None = None) -> dict[str, Any]:
        """The strip answer of one market-data index body, judged at ``now`` from the rows' own Kite timestamps;
        ``received`` = when market-data gave it (default ``now``)."""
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
        # T-3266: the last good answer, kept for the Desk view's index line (read by whoever already reads it: no second request)
        self.last_indices = answer = {
            # T-2764: gift_nifty = market-data's one GIFT NIFTY estimate (RESEARCH until proven), passed through as is
            # T-3660: other_indices = every other recorded index (no chain served), labelled row by row, never the verdict
            **{key: payload[key] for key in ("source", "provider", "indices", "other_indices", "vix", "breadth",
                                             "gift_nifty") if key in payload},
            "orchestrator": {
                "feed": "INSIGHT_DATA",
                "label": f"Kite via Insight data ({upstream or 'unlabelled'})"
                         if provider == "KITE" else f"{provider} via Insight data ({upstream or 'unlabelled'})",
                "status": status.value,
                "note": note,
                "observed_at": utc_iso(observed) if observed else None,
                "age_seconds": round(age, 1) if age is not None else None,
                "received_at": utc_iso(received or now),
                "upstream": f"INSIGHT_DATA / {provider} / {upstream or 'UNLABELLED'}",
            },
        }
        return answer

    async def fetch_insight_options(self, atm_strike: int | None = None, *, symbol: str = "NIFTY") -> dict[str, Any]:
        """Fetch one underlying's option chain from Insight (Kite-backed data service). Returns the raw payload;
        ideas.insight_options.option_metrics validates it. `atm_strike` is unused (kept for callers).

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

    async def fetch_zerodha_quotes(
        self,
        instruments: list[str],
    ) -> list[dict[str, Any]]:
        """T-374 (M-005): one Kite /quote result is shared for KITE_QUOTE_CACHE_SECONDS (default 2) and concurrent
        identical requests are coalesced, so Tracker polling, browser quotes and the decision cycle cannot multiply
        calls on the 1 req/s quote budget. Failures are never cached."""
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
        return quotes
