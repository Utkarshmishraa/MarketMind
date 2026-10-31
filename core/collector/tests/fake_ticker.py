"""Deterministic stand-in for Kite's WebSocket used by every collector/bar test (no network, no Kite).

``FakeTicker`` implements ``collector.TickerPort`` and is driven by the test (``push``, ``drop``,
``reconnect``, ``give_up``) from the calling thread, which plays the role of the Twisted ticker thread.
``kite_tick`` / ``minute_ticks`` / ``random_walk`` build Kite-shaped tick dicts reproducibly.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Sequence

IST = timezone(timedelta(hours=5, minutes=30))


def ist(y, mo, d, h, mi, s=0, us=0) -> datetime:
    return datetime(y, mo, d, h, mi, s, us, tzinfo=IST)


class FakeTicker:
    """Scripted port. ``autoconnect`` makes ``start`` report ``connected`` immediately."""

    def __init__(self, autoconnect: bool = True):
        self.autoconnect = autoconnect
        self.started = 0
        self.stopped = 0
        self.running = False
        self.max_concurrent = 0
        self.tokens: Optional[List[int]] = None
        self._on_tick: Optional[Callable[[List[dict]], None]] = None
        self._on_state: Optional[Callable[[str, str], None]] = None

    # --- TickerPort -----------------------------------------------------------------------
    def start(self, tokens, on_tick, on_state) -> None:
        assert not self.running, "a second connection was opened while one is active"
        self.running = True
        self.started += 1
        self.max_concurrent = max(self.max_concurrent, 1)
        self.tokens = list(tokens)
        self._on_tick, self._on_state = on_tick, on_state
        if self.autoconnect:
            on_state("connected", "")

    def stop(self) -> None:
        self.running = False
        self.stopped += 1

    # --- test drivers ---------------------------------------------------------------------
    def push(self, ticks: Sequence[dict]) -> None:
        assert self._on_tick is not None
        self._on_tick(list(ticks))

    def drop(self, detail: str = "1006 connection lost") -> None:
        assert self._on_state is not None
        self._on_state("disconnected", detail)

    def reconnect(self) -> None:
        assert self._on_state is not None
        self._on_state("connected", "")

    def give_up(self) -> None:
        assert self._on_state is not None
        self._on_state("noreconnect", "reconnect attempts exhausted")

    def invalid_session(self) -> None:
        assert self._on_state is not None
        self._on_state("session_invalid", "403 Forbidden")


def kite_tick(token: int, ts: Optional[datetime], ltp: float, volume: Optional[int] = None,
              prev_close: Optional[float] = None, ltq: Optional[int] = None) -> dict:
    d: dict = {"tradable": True, "mode": "full", "instrument_token": token, "last_price": ltp,
               "ohlc": {"open": ltp, "high": ltp, "low": ltp, "close": prev_close if prev_close is not None else 0}}
    if volume is not None:
        d["volume_traded"] = volume
    if ltq is not None:
        d["last_traded_quantity"] = ltq
    if ts is not None:
        d["exchange_timestamp"] = ts
    return d


def minute_ticks(token: int, minute_start: datetime, prices: Sequence[float], cum_start: int,
                 vol_per_tick: int, prev_close: Optional[float] = None) -> List[dict]:
    """len(prices) ticks spread evenly across one minute, cumulative volume rising by ``vol_per_tick``."""
    n = len(prices)
    out = []
    cum = cum_start
    for i, p in enumerate(prices):
        cum += vol_per_tick
        out.append(kite_tick(token, minute_start + timedelta(seconds=int(i * 58 / max(1, n - 1))), p, cum, prev_close))
    return out


def random_walk(token: int, start: datetime, minutes: int, per_min: int = 6, seed: int = 7,
                base: float = 1000.0, skip: Sequence[int] = ()) -> List[dict]:
    """Seeded price walk with a monotonic cumulative volume; minutes in ``skip`` get no ticks."""
    rnd = random.Random(seed)
    price, cum, out = base, 0, []
    for m in range(minutes):
        t0 = start + timedelta(minutes=m)
        for i in range(per_min):
            price = round(max(1.0, price + rnd.uniform(-1.5, 1.5)), 2)
            cum += rnd.randint(1, 40)
            if m not in skip:
                out.append(kite_tick(token, t0 + timedelta(seconds=i * (58 // per_min)), price, cum, base))
    return out
