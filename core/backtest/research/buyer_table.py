"""The trade table of the option-buying study: stored trades with their R multiples and pre-entry features. RESEARCH ONLY.

``build`` walks the trades symbol by symbol (one bar series in memory at a time), computes ``pre_entry_features.pre_entry`` for each and returns
rows ready for ``oos_r2.study``. Bars come from the backtest ``Cache`` (the one reader); the index names map through the config exactly as the
engine does (``nse_symbol``). A symbol whose bars cannot be read keeps its rows with NaN features and is listed in ``missing``: never dropped
silently.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from backtest.core.data import nse_symbol
from backtest.research import pre_entry_features as pf
from shared.session import IST

KEEP = ("family", "layer", "side", "symbol", "session", "entry_at", "entry", "stop", "t1", "outcome", "exit_reason", "net_r", "gross_r",
        "cost_r", "slip_r", "risk_rupees", "quantity", "mae_r", "mfe_r", "expiry", "strike", "label_horizon", "iv", "regime")


def build(rows: Iterable[dict], cache, config: dict, events: tuple = (set(), None)) -> tuple[list[dict], dict]:
    """(table rows, {"missing": {symbol: reason}, "no_features": int})."""
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_symbol[r["symbol"]].append(r)
    fetch = config.get("fetch") or {}
    vix_symbol = fetch.get("vix_symbol")
    vix = pf.Daily(cache.daily(vix_symbol)) if vix_symbol else None
    table: list[dict] = []
    missing: dict[str, str] = {}
    no_features = 0
    for symbol, trades in sorted(by_symbol.items()):
        underlying = nse_symbol(symbol, config)
        try:
            bars = cache.bars("5minute", underlying)
            daily_bars = cache.daily(underlying)
        except Exception as exc:  # noqa: BLE001 - named in the result
            bars, daily_bars = [], []
            missing[symbol] = f"{type(exc).__name__}: {exc}"
        if not bars:
            missing.setdefault(symbol, "no 5-minute bars")
        series = pf.Series(bars, IST) if bars else None
        daily = pf.Daily(daily_bars) if daily_bars else None
        for r in trades:
            feats = pf.pre_entry(r, series, daily, vix, events) if series is not None else {}
            if not feats or all(v != v for k, v in feats.items() if pf.FEATURES[k] == "num"):
                no_features += 1
            table.append({**{k: r.get(k) for k in KEEP}, **feats})
    return table, {"missing": missing, "no_features": no_features}


def columns(table: list[dict], names: Iterable[str]) -> dict:
    """{name: [values]} for ``oos_r2.study``, plus ``net_r`` and ``session``."""
    cols = {"net_r": [r["net_r"] for r in table], "session": [r["session"] for r in table]}
    for name in names:
        cols[name] = [r.get(name, float("nan")) for r in table]
    return cols
