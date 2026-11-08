"""T-333 / T-953: the observed engine signals' service (ideas/observed_signals.py ObservedSignals) and its 1-minute bar
source, for the lifespan's outcome and sample workers. The stored bar outcomes feed the strategy register's shadow
column (strategy_register.observed_counts). T-3266: GET /api/ideas/observed-signals (the board only the old Desk read)
is deleted with the old Desk; this module was observed_signals_router.py. No write route, no approval: an observed
signal can never be approved, rejected or acted on."""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from ideas.observed_signals import DEFAULT_EXIT, Bar, ObservedSignals


def kite_bars_fetch(ideas_service):
    """T-560: (token, start, end) -> closed 1-minute bars of the underlying, from the idea passes' own bar cache when it
    already covers the walk, else one Kite history read through the ideas service's rate limiter (no cache write)."""
    async def fetch(token: int, start: datetime, end: datetime) -> list[Bar]:
        cached = [b for b in ideas_service.cache.bars(token, "1m", start) if b.ts < end]
        if not cached or cached[-1].ts + timedelta(minutes=1) < end:
            cached = [b for b in await ideas_service._history(token, "1m", start, end, urgent=False) if b.ts < end]
        return [Bar(b.ts, b.open, b.high, b.low, b.close) for b in cached]
    return fetch


def build_service(live, *, settings_path: Path | None = None, engine_url: str | None = None, clock=None,
                  ltp_fetch=None, bars_fetch=None) -> ObservedSignals:
    def window_end() -> dtime:
        from ideas.signal_router import engine_settings        # same yaml reader the gateway uses
        try:
            return engine_settings(settings_path)["window"][1]
        except Exception:  # noqa: BLE001 - an unreadable engine window falls back to the default time exit
            return DEFAULT_EXIT

    return ObservedSignals(live, window_end=window_end, clock=clock, ltp_fetch=ltp_fetch, engine_url=engine_url,
                           bars_fetch=bars_fetch)
