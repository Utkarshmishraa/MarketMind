from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

import shared.session
from shared.contracts.kite_session import response_session_expired
from shared.contracts import market_data_client
from ideas.kite_messages import KITE_LOGIN_MESSAGE
from ideas import clock as clk
from ideas.loopback_url import caller_headers

# T-1620: the client is handed in (each reader's own), so every market-data request of this module names its caller
# itself; a per-request header wins over a client's default one.
CALLER_HEADERS = caller_headers("orchestrator-candles")

_log = logging.getLogger(__name__)


def _insight_data_base() -> str:
    return market_data_client.base_url()   # T-2643: the one market-data URL rule

from ideas.clock import IST
UTC = ZoneInfo("UTC")

# Zerodha API interval strings
_INTERVAL_MAP: dict[str, str] = {
    "1m": "minute",
    "3m": "3minute",
    "5m": "5minute",
    "15m": "15minute",
    "60m": "60minute",
    "day": "day",
}

# Minutes in each interval — used to derive close_time and detect live candle
_INTERVAL_MINUTES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "60m": 60,
    # Intentionally fixed placeholder (T-360): a "day" candle's close_time is NOT open+375 min; parse_zerodha_candles
    # sets it from the session schedule (official close known at 15:30 pre-CAS / 15:35 CAS era).
    "day": 375,
}

NO_TRADED_VOLUME = "NO_TRADED_VOLUME"


@dataclass(frozen=True)
class Candle:
    open_time: datetime   # UTC aware
    close_time: datetime  # UTC aware
    open: float
    high: float
    low: float
    close: float
    volume: int
    is_closed: bool       # False for the current (incomplete) candle
    interval: str         # "1m" | "5m" | "15m" | "day"
    source: str = ""      # T-1130: "KITE_HISTORY_REFILL" for a bar refilled into a gap; "" = the normal bar path
    volume_source: str = ""   # T-3141: NO_TRADED_VOLUME on an index's bar (bar_source.without_index_volume); "" = as read


class CandleBuffer:
    """Rolling FIFO candle store, keyed by open_time.

    T-369 (audit C-001 / K-010): the buffer is the indicator history. The old cap of 300 made the live EMA200 an
    EMA re-seeded (SMA of the oldest 200 bars) on a sliding 300-bar window every bar, up to 25.9 NIFTY points off the
    continuous EMA200 and different from the replay prefix. 1500 bars = 20 sessions of 5m (60 of 15m) bars: the
    SMA seed sits >= 1300 bars behind the newest bar once the cap is reached, so its residual weight is
    (1 - 2/201)^1300 ~ 2e-6 and the value is continuous to far below 0.05 points.
    """

    MAX_SIZE = 1500

    def __init__(self) -> None:
        self._data: dict[datetime, Candle] = {}

    def add(self, candle: Candle) -> None:
        self._data[candle.open_time] = candle
        if len(self._data) > self.MAX_SIZE:
            del self._data[min(self._data)]

    def _sorted(self) -> list[Candle]:
        return sorted(self._data.values(), key=lambda c: c.open_time)

    def latest(self, n: int = 50) -> list[Candle]:
        """Most recent n candles, including any live (open) candle."""
        return self._sorted()[-n:]

    def closed(self, n: int = 50) -> list[Candle]:
        """Only confirmed closed candles, most recent n."""
        confirmed = [c for c in self._sorted() if c.is_closed]
        return confirmed[-n:]


    def count(self) -> int:
        return len(self._data)


def parse_zerodha_candles(
    raw: list[list],
    interval: str,
    interval_minutes: int,
    now: datetime | None = None,
) -> list[Candle]:
    """Parse Zerodha candle rows into Candle objects sorted ascending by open_time."""
    if now is None:
        now = clk.now(UTC)

    candles: list[Candle] = []
    for row in raw:
        ts_str, o, h, l, c, vol = row[0], row[1], row[2], row[3], row[4], row[5]
        # Python 3.10 fromisoformat doesn't accept +0530 (no colon); normalise to +05:30
        ts_norm = ts_str
        import re as _re
        ts_norm = _re.sub(r'([+-])(\d{2})(\d{2})$', r'\1\2:\3', ts_str)
        open_time_ist = datetime.fromisoformat(ts_norm)
        if open_time_ist.tzinfo is None:
            open_time_ist = open_time_ist.replace(tzinfo=IST)
        open_time_utc = open_time_ist.astimezone(UTC)
        close_time_utc = open_time_utc + timedelta(minutes=interval_minutes)
        if interval == "day":
            # T-360: a day candle is final once the official close is known (schedule: 15:30 before 3 Aug 2026,
            # 15:35 after the closing auction since); no schedule row -> end of day (never 'closed' early).
            day_ist = open_time_ist.astimezone(IST)
            known = shared.session.load().official_close_known_at(day_ist.date(), "CM_CAS", any_day=True) or time(23, 59)
            close_time_utc = day_ist.replace(hour=known.hour, minute=known.minute, second=0).astimezone(UTC)
        candles.append(
            Candle(
                open_time=open_time_utc,
                close_time=close_time_utc,
                open=float(o),
                high=float(h),
                low=float(l),
                close=float(c),
                volume=int(vol),
                is_closed=close_time_utc <= now,
                interval=interval,
            )
        )

    candles.sort(key=lambda c: c.open_time)

    # The trailing candle is still forming if the wall-clock hasn't passed its close time.
    if candles:
        last = candles[-1]
        if now < last.close_time:
            candles[-1] = Candle(
                open_time=last.open_time,
                close_time=last.close_time,
                open=last.open,
                high=last.high,
                low=last.low,
                close=last.close,
                volume=last.volume,
                is_closed=False,
                interval=last.interval,
            )

    return candles


class CandleManager:
    """One CandleBuffer per timeframe; delegates all mutation to CandleBuffer."""

    _TIMEFRAMES = ("1m", "5m", "15m", "day")

    def __init__(self) -> None:
        self._buffers: dict[str, CandleBuffer] = {tf: CandleBuffer() for tf in self._TIMEFRAMES}

    def update(self, candles: list[Candle], interval: str) -> None:
        buf = self._buffers.setdefault(interval, CandleBuffer())
        for candle in candles:
            buf.add(candle)

    def buffer(self, interval: str) -> CandleBuffer:
        return self._buffers.setdefault(interval, CandleBuffer())

    def closed_history(self, interval: str) -> list[Candle]:
        """Every closed candle the buffer holds (up to CandleBuffer.MAX_SIZE), oldest first: the indicator input.

        T-369: indicators must see the whole retained history so that the EMA seed is fixed at the oldest bar and
        each new bar only updates the recursion (continuous EMA), never a re-seed on a trailing window.
        """
        return self.buffer(interval).closed(CandleBuffer.MAX_SIZE)


async def fetch_zerodha_batch_quotes(
    client: httpx.AsyncClient,
    api_base: str,
    api_key: str,
    access_token: str,
    symbols: list[str],
) -> list[dict]:
    """Fetch batch LTP quotes for NSE:SYMBOL strings through the shared Insight service.

    Returns a list of normalized dicts compatible with compute_breadth().
    Each dict has: symbol, last_price, close (prev), open, high, low, volume, average_price, net_change, status.
    """
    if not symbols:
        return []

    result = []
    for offset in range(0, len(symbols), 50):
        params = [("symbols", sym) for sym in symbols[offset:offset + 50]]
        try:
            response = await client.get(f"{_insight_data_base()}/api/market/quotes", params=params,
                                        headers=CALLER_HEADERS)
            response.raise_for_status()
            payload = response.json()
            if payload.get("provider") != "KITE" or not isinstance(payload.get("quotes"), dict):
                continue
            data = payload["quotes"]
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            continue
        for key, raw in data.items():
            last_price = raw.get("last_price") or 0
            ohlc = raw.get("ohlc") or {}
            symbol = key.split(":", 1)[-1]
            # T-2686: the scanner shortlist ranks on the same read (day volume, day high / low, Kite's average_price =
            # the day's VWAP when the REST body carries it; a stream-answered quote has no average_price: None)
            result.append({"symbol": symbol, "last_price": float(last_price) if last_price else None,
                           "close": ohlc.get("close"), "open": ohlc.get("open"),
                           "high": ohlc.get("high"), "low": ohlc.get("low"), "volume": raw.get("volume"),
                           "average_price": raw.get("average_price"),
                           "net_change": raw.get("net_change"),
                           "status": "VALID" if last_price and float(last_price) > 0 else "INVALID"})
    return result


class KiteHistoryError(RuntimeError):
    """Kite historical-data request failed (HTTP error such as 429 / 5xx, transport error or malformed body).

    Audit E-008: raised only on the ``strict=True`` path so a caller that caches bars can tell a failure from a
    genuine "no new bars" (an empty candle list) and keep what it has instead of merging the failure as success."""


async def fetch_zerodha_candles(
    client: httpx.AsyncClient,
    instrument_token: int,
    interval: str,
    from_dt: datetime,   # UTC aware
    to_dt: datetime,     # UTC aware
    *,
    strict: bool = False,
    recheck: Callable[[bool], None] | None = None,
    close_reread: bool = False,
    caller: str | None = None,
) -> list[Candle]:
    """Fetch and parse historical candles through the shared Insight data service (the one Kite history gateway).

    T-1176: called only by ``ideas.bar_source.insight_history`` (the Orchestrator's one Insight history client;
    guard tests/ops/test_t1176_one_history_gateway.py, which also keeps Kite historical calls inside market_data).

    market_data holds the Kite session, so no Kite base URL or credentials are passed in (orphan sweep 22 Oct).
    A rejected token always raises PermissionError. Any other failure logs a warning and returns [] by default (chart
    and pipeline callers treat that as "no data"); with ``strict=True`` it raises KiteHistoryError instead (E-008).
    T-2638 ``recheck``: the read is market_data's re-adjust check (``recheck=true``: the range read fresh from Kite once
    per token, interval and trading session there, T-2636); the callable receives the body's ``readjusted`` (market_data
    saw a held close move and dropped the token's held days) once the read succeeded. T-3051 ``caller``: the read's caller
    tag when it is not this module's bulk one (market-data's Kite lane follows the tag, kite_limits.yaml ``lanes``).
    T-3186 ``close_reread``: market_data's settled read of the newest day candles (``recheck`` gets its ``readjusted``)."""
    zerodha_interval = _INTERVAL_MAP.get(interval, interval)
    interval_minutes = _INTERVAL_MINUTES.get(interval, 1)

    # Kite Connect requires timestamps in exchange-local time (IST)
    from_str = from_dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
    to_str = to_dt.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")

    params: dict[str, str] = {"from": from_str, "to": to_str}
    if close_reread:
        params["close_reread"] = "true"
    elif recheck is not None:
        params["recheck"] = "true"

    try:
        response = await client.get(market_data_client.historical_url(instrument_token, zerodha_interval),
                                    params=params, headers=caller_headers(caller) if caller else CALLER_HEADERS)
        if response_session_expired(response):          # Kite 401/403 or the gateway's TOKEN_EXPIRED (T-763)
            raise PermissionError(
                f"{KITE_LOGIN_MESSAGE} (Kite rejected the token, HTTP {response.status_code})"
            )
        response.raise_for_status()
        payload = response.json()
        if payload.get("provider") != "KITE":
            raise ValueError("Invalid shared historical response")
        raw: list[list] = payload["candles"]
        readjusted = bool(payload.get("readjusted"))
    except PermissionError:
        raise
    except httpx.HTTPStatusError as exc:
        # T-4065: a strict read's caller logs the one line of the failure, with the instrument's name
        # (bar_reads._prefetch); here only a read that answers "no data" says it
        if strict:
            raise KiteHistoryError(f"HTTP {exc.response.status_code} for token {instrument_token} {interval}") from exc
        _log.warning("Kite candle fetch failed HTTP %s for token %s interval %s",
                     exc.response.status_code, instrument_token, interval)
        return []
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        if strict:
            raise KiteHistoryError(f"{type(exc).__name__} for token {instrument_token} {interval}") from exc
        # T-3589: an httpx timeout's text is empty; the error's name always says what failed
        _log.warning("Kite candle fetch error for token %s interval %s: %s",
                     instrument_token, interval, f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__)
        return []

    if recheck is not None:
        recheck(readjusted)
    if not raw:
        return []

    return parse_zerodha_candles(raw, interval, interval_minutes)
