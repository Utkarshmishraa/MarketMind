"""What the watcher reads from the rest of the stack: GET only, a fixed allowlist of read routes, private addresses only,
no credentials sent, bounded answers, every failure turned into a short plain reason (never a guess, never an invented price).

market-data (AIAD_MARKET_DATA_URL): Kite's instrument lists (NFO, BFO), one option quote, the held 1-minute candles of a
contract and the recorded bars of an underlying. ideas (AIAD_MIA_URL): the day's ideas (which of OUR rule families fired)
and the families' measured record (the backtest families view). No route here writes, subscribes or places anything.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

import httpx

from aiad.channel_watch.contracts import IST
from aiad.intelligence.connectors.core import ConnectorError, validate_base_url
from aiad.news import universe

MAX_BYTES = 12 * 1024 * 1024    # the NFO list is about 5 MB
_SYMBOL = re.compile(r"^[A-Z0-9&\-]{1,40}$")
_ALLOWED = (
    re.compile(r"^/api/market/option-quote/[A-Z0-9&\-]{1,40}$"),
    re.compile(r"^/api/market/recorded$"),
    re.compile(r"^/api/ideas/list$"),
    re.compile(r"^/api/ideas/backtest/view/families$"),
)


def _ai_reader_path(path: str) -> bool:
    """The instrument-list and history routes, as ai's one market-data reader (aiad.news.universe) names them."""
    lists = {universe.instruments_path("NFO"), universe.instruments_path("BFO")}
    prefix = universe.HISTORY_ROUTE + "/"
    return path in lists or bool(path.startswith(prefix) and re.fullmatch(r"\d{1,12}/(minute|5minute|15minute)", path[len(prefix):]))


class ReadFailed(Exception):
    """A read did not answer; the message is a short plain reason that is safe to show."""


class Readers:
    """The reads, over httpx. ``transport`` lets a test answer without a network."""

    def __init__(self, market_data_url: str | None = None, ideas_url: str | None = None, *, timeout: float = 8.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self._md = market_data_url if market_data_url is not None else os.environ.get("AIAD_MARKET_DATA_URL", "")
        self._ideas = ideas_url if ideas_url is not None else os.environ.get("AIAD_MIA_URL", "")
        self._timeout, self._transport = timeout, transport

    def _get(self, base: str, name: str, path: str, params: dict[str, Any] | None = None) -> Any:
        if not base:
            raise ReadFailed(f"{name} is not configured")
        if not (_ai_reader_path(path) or any(p.match(path) for p in _ALLOWED)):
            raise ReadFailed("that read is not allowed")
        try:
            url = validate_base_url(base)
            with httpx.Client(base_url=url, timeout=self._timeout, transport=self._transport,
                              follow_redirects=False) as client, client.stream("GET", path, params=params) as resp:
                if resp.status_code != 200:
                    raise ReadFailed(f"{name} answered HTTP {resp.status_code}")
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise ReadFailed(f"{name} answered more than the allowed size")
        except ConnectorError as exc:
            raise ReadFailed(str(exc)) from exc
        except httpx.TimeoutException as exc:
            raise ReadFailed(f"{name} did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise ReadFailed(f"{name} is not reachable") from exc
        try:
            return json.loads(bytes(body))
        except ValueError as exc:
            raise ReadFailed(f"{name} answered something that is not JSON") from exc

    # ---- market-data ----
    def instruments(self) -> list[dict[str, Any]]:
        """Kite's option and future instruments of NFO and BFO, as market-data holds today's list."""
        rows: list[dict[str, Any]] = []
        for exchange in ("NFO", "BFO"):
            try:
                body = self._get(self._md, "market data", universe.instruments_path(exchange))
            except ReadFailed:
                if exchange == "NFO":
                    raise
                continue
            rows += [r for r in (body.get("instruments") or []) if str(r.get("instrument_type") or "") in ("CE", "PE", "FUT")]
        return rows

    def option_quote(self, tradingsymbol: str) -> dict[str, Any]:
        """One contract's quote body (leg, timestamp, source, lot size)."""
        if not _SYMBOL.match(tradingsymbol):
            raise ReadFailed("the contract name is not valid")
        body = self._get(self._md, "market data", f"/api/market/option-quote/{quote(tradingsymbol)}")
        if not isinstance(body, dict):
            raise ReadFailed("market data answered an unexpected quote")
        return body

    def option_minutes(self, token: int, start: datetime, end: datetime) -> list[Any]:
        """The held 1-minute candles of a contract between two IST instants (market-data's own history read)."""
        body = self._get(self._md, "market data", universe.historical_path(token, "minute"),
                         {"from": start.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                          "to": end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"), "oi": "false"})
        return list((body or {}).get("candles") or [])

    def underlying_bars(self, symbol: str, start: datetime, end: datetime) -> list[Any]:
        """The recorded 5-minute bars of an underlying (no Kite call: what market-data already holds)."""
        if not _SYMBOL.match(symbol):
            raise ReadFailed("the underlying name is not valid")
        body = self._get(self._md, "market data", "/api/market/recorded",
                         {"symbol": symbol, "interval": "5minute", "from": start.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S"),
                          "to": end.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")})
        return list(((body or {}).get("bars") or {}).get("5minute") or [])

    # ---- ideas ----
    def ideas_of(self, day: date) -> list[dict[str, Any]]:
        """The day's ideas of OUR rules (live store), without their event lists."""
        body = self._get(self._ideas, "ideas", "/api/ideas/list", {"mode": "live", "session": day.isoformat(), "limit": 500, "events": "none"})
        return [i for i in (body or {}).get("items") or [] if isinstance(i, dict)]

    def family_record(self) -> dict[str, Any]:
        """Our families' measured record: the backtest families view's rows."""
        return self._get(self._ideas, "ideas", "/api/ideas/backtest/view/families")


def parse_time(value: Any) -> datetime | None:
    """A Kite or ideas timestamp (ISO, ``2026-11-19 14:05:00+05:30`` or ``+0530``) as an IST datetime; naive means IST."""
    if isinstance(value, datetime):
        at = value
    elif isinstance(value, str) and value.strip():
        try:
            at = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    return at.replace(tzinfo=IST) if at.tzinfo is None else at.astimezone(IST)
