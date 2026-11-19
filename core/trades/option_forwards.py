"""T-3785: the forward an open option position is priced off in Trades (the co-pilot's IV, delta and decay).

Until now Trades priced every option off the spot carried at the interest rate (labelled nowhere); the parity forward of the
option's own expiry (put-call parity of the call and put prices, as market-data's chain already does, option_facts.OptionForward)
cuts the put-call parity error from Rs 16-141 to Rs 0.9-3.5 and moves the ATM IV by 0.7-1.7 vol points (measured 17 Nov 2026,
option_facts text). This module reads the expiry's forward from market-data's option chain (``iv_spot``, the chain's own parity
value) and hands it to the co-pilot. Information only: read-only GET of market-data, no Kite call of its own, never an order.

Fail-soft and cheap: an answer (or a failure) is reused for ``REUSE_S`` seconds per underlying and expiry, a read waits at most
``READ_TIMEOUT_S``, and anything that cannot be read leaves the position on the spot at the rate, said so in plain words
(``OptionForward.label``: "approximate"). Market-data builds a chain only for the indexes it lists, so a stock option stays
approximate until it has one. Time is a parameter (``now``, ``monotonic``); nothing here reads a wall clock."""
from __future__ import annotations

import threading
import time
from datetime import date
from urllib.parse import quote
from typing import Any, Callable

from shared.contracts import market_data_client, option_facts

REUSE_S = 60.0         # UNCALIBRATED: a chain read serves the positions of the same underlying and expiry for this long
READ_TIMEOUT_S = 3.0   # UNCALIBRATED: the build is a sync thread; a slow market-data leaves the spot-at-rate basis


def read_chain(symbol: str, expiry: str) -> dict | None:
    """market-data's option chain of ``symbol`` for ``expiry`` (one read-only GET); None on any failure."""
    import httpx
    try:
        response = httpx.get(f"{market_data_client.base_url()}/api/market/option-chain/{quote(symbol, safe='')}",
                             params={"expiry": expiry}, timeout=READ_TIMEOUT_S)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return body if isinstance(body, dict) else None


class ChainForwards:
    def __init__(self, reader: Callable[[str, str], dict | None] = read_chain,
                 monotonic: Callable[[], float] = time.monotonic):
        self._reader, self._monotonic = reader, monotonic
        self._held: dict[tuple[str, str], tuple[float, dict | None]] = {}
        self._lock = threading.Lock()

    def _chain(self, symbol: str, expiry: str) -> dict | None:
        key, at = (symbol, expiry), self._monotonic()
        with self._lock:
            held = self._held.get(key)
        if held is not None and at - held[0] < REUSE_S:
            return held[1]
        chain = self._reader(symbol, expiry)
        with self._lock:   # a failure is kept for the same time so a down market-data is not asked on every build
            self._held = {k: v for k, v in self._held.items() if at - v[0] < REUSE_S}
            self._held[key] = (at, chain)
        return chain

    def forward(self, item: dict[str, Any], *, spot: float, years: float, rate: float) -> option_facts.OptionForward | None:
        """The forward of the option ``item`` (tracker item: underlying, expiry); None when there is no spot or time."""
        symbol = str(item.get("underlying") or "").strip().upper()
        try:
            expiry = date.fromisoformat(str(item.get("expiry"))[:10])
        except ValueError:
            return None
        chain = self._chain(symbol, expiry.isoformat()) if symbol else None
        return option_facts.chain_forward(chain, expiry=expiry, spot=spot, years=years, rate=rate)
