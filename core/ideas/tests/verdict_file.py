"""T-3591 test helper: publish the nightly backtest verdict file into a test data root (MIA_BACKTEST_DATA_DIR).

The live path reads the verdict the jobs step wrote (``backtest.core.live_verdict``); a test that saves ideas with a
verdict first runs that writer on its own gate cache and bars, exactly as the night does. SIMULATED data only; no
Kite, no network, no orders.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import shared.session

ALIASES = {"NIFTY 50": "NIFTY_50", "INDIA VIX": "INDIA_VIX"}   # backtest cache name -> idea store daily key


class Bars:
    """The writer's daily-bar cache (``.daily(symbol)``) over an idea store's daily bars and / or a dict."""

    def __init__(self, store=None, extra: dict | None = None) -> None:
        self.store, self.extra = store, dict(extra or {})

    def daily(self, symbol: str) -> list:
        if symbol in self.extra:
            return list(self.extra[symbol])
        return list(self.store.daily_bars(ALIASES.get(symbol, symbol)) or []) if self.store is not None else []


def publish(session: date, store=None, bars: dict | None = None, gate: dict | None = None,
            now: datetime | None = None, symbols: tuple[str, ...] = ("X", "Y", "Z")) -> dict:
    """Write the verdicts FOR ``session`` (the writer runs on the session before it). ``gate`` defaults to the
    risk.yaml backtest_gate block as the ideas service reads it (risk_rules.load_config, which tests may patch);
    ``symbols``: the test universe (the night adds the sector catalogue's and the cells' symbols)."""
    from backtest.core import live_verdict
    from shared.contracts import risk_rules
    if gate is None:
        gate = dict(risk_rules.load_config()[0]["backtest_gate"])
    before = shared.session.previous_session(session)
    return live_verdict.write(before, now or datetime(before.year, before.month, before.day, 14, 0, tzinfo=timezone.utc),
                              gate=gate, cache=Bars(store, bars), symbols=symbols)
