"""
Portfolio Optimiser — Phase 3.

Mean-variance (Markowitz) optimisation using scipy.  Maximises Sharpe ratio
for a given portfolio, suggesting weight rebalancing.

Uses yfinance historical returns consistent with the rest of the codebase.
Runs entirely on CPU; no AI calls.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

try:
    import numpy as np
    import pandas as pd
    from scipy.optimize import minimize
    _available = True
except ImportError:
    _available = False


def _fetch_returns(symbols: list[str], period: str = "60d") -> "pd.DataFrame | None":
    if not _available:
        return None
    try:
        from src.services.market_data import suppress_yf_output
        import yfinance as yf

        prices = pd.DataFrame()
        for sym in symbols:
            for suffix in (".NS", ".BO", ""):
                ts = sym + suffix if suffix else sym
                with suppress_yf_output():
                    df = yf.Ticker(ts).history(period=period, auto_adjust=True)
                if df is not None and not df.empty:
                    prices[sym] = df["Close"]
                    break
        if prices.empty:
            return None
        returns = prices.pct_change().dropna()
        return returns if len(returns) >= 10 else None
    except Exception:
        return None


def _neg_sharpe(weights: "np.ndarray", mean_ret: "np.ndarray",
                cov: "np.ndarray", rf: float = 0.05 / 252) -> float:
    port_ret = float(np.dot(weights, mean_ret))
    port_vol = float(np.sqrt(weights @ cov @ weights))
    if port_vol < 1e-12:
        return 0.0
    return -((port_ret - rf) / port_vol)


def suggest_rebalancing(
    current_holdings: dict[str, float],   # {symbol: current_weight}
    account_value: float = 100_000.0,
    period: str = "60d",
    max_weight: float = 0.25,
    min_change_threshold: float = 0.02,
) -> dict:
    """
    Compute optimal weights that maximise Sharpe and diff against current_holdings.

    Returns a dict with 'suggestions', 'currentWeights', 'optimalWeights',
    'sharpe_before', 'sharpe_after', and 'error' if something failed.
    """
    ensure_wealth_schema()
    if not _available:
        return {"error": "scipy/numpy not available"}

    symbols = [s.upper() for s in current_holdings.keys() if s.strip()]
    if len(symbols) < 2:
        return {"error": "Need at least 2 symbols for optimisation"}

    returns = _fetch_returns(symbols, period)
    if returns is None:
        return {"error": "Could not fetch historical returns"}

    # Only keep symbols we got data for
    available = [s for s in symbols if s in returns.columns]
    if len(available) < 2:
        return {"error": "Insufficient price data for the portfolio symbols"}

    mean_ret = returns[available].mean().values
    cov      = returns[available].cov().values
    n        = len(available)

    cur_weights = np.array([current_holdings.get(s, 1.0 / n) for s in available], dtype=float)
    total = cur_weights.sum()
    cur_weights = cur_weights / total if total > 0 else np.full(n, 1.0 / n)

    sharpe_before = float(-_neg_sharpe(cur_weights, mean_ret, cov))

    bounds      = tuple((0.0, max_weight) for _ in range(n))
    constraints = [{"type": "eq", "fun": lambda w: float(np.sum(w)) - 1.0}]
    x0          = np.full(n, 1.0 / n)

    result = minimize(
        _neg_sharpe,
        x0,
        args=(mean_ret, cov),
        method="SLSQP",
        bounds=bounds,
        constraints=constraints,
        options={"ftol": 1e-9, "maxiter": 500},
    )

    if not result.success:
        opt_weights = x0
    else:
        opt_weights = np.clip(result.x, 0, max_weight)
        opt_weights /= opt_weights.sum()

    sharpe_after = float(-_neg_sharpe(opt_weights, mean_ret, cov))

    suggestions = []
    for sym, new_w, cur_w in zip(available, opt_weights, cur_weights):
        diff = float(new_w) - float(cur_w)
        if abs(diff) >= min_change_threshold:
            action        = "BUY" if diff > 0 else "SELL"
            trade_value   = round(abs(diff) * account_value, 2)
            suggestions.append({
                "symbol":       sym,
                "action":       action,
                "currentWeight": round(float(cur_w), 4),
                "optimalWeight": round(float(new_w), 4),
                "weightChange":  round(diff, 4),
                "tradeValue":   trade_value,
            })

    # Persist
    run_id = _save_opt_run(
        symbols       = available,
        current       = {s: float(w) for s, w in zip(available, cur_weights)},
        optimal       = {s: float(w) for s, w in zip(available, opt_weights)},
        suggestions   = suggestions,
        sharpe_before = sharpe_before,
        sharpe_after  = sharpe_after,
    )

    return {
        "runId":          run_id,
        "symbols":        available,
        "currentWeights": {s: round(float(w), 4) for s, w in zip(available, cur_weights)},
        "optimalWeights": {s: round(float(w), 4) for s, w in zip(available, opt_weights)},
        "sharpeBefore":   round(sharpe_before, 4),
        "sharpeAfter":    round(sharpe_after, 4),
        "suggestions":    suggestions,
        "generatedAt":    datetime.now(timezone.utc).isoformat(),
    }


def _save_opt_run(symbols: list[str], current: dict, optimal: dict,
                  suggestions: list[dict], sharpe_before: float,
                  sharpe_after: float) -> int:
    ensure_wealth_schema()
    with connect_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO portfolio_optimisation_runs
            (symbols_json, current_json, optimal_json, suggestions_json, sharpe_before, sharpe_after)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (json.dumps(symbols), json.dumps(current), json.dumps(optimal),
             json.dumps(suggestions), sharpe_before, sharpe_after),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_latest_optimisation() -> dict | None:
    ensure_wealth_schema()
    with connect_db() as conn:
        row = conn.execute(
            """
            SELECT id, run_time, symbols_json, current_json, optimal_json,
                   suggestions_json, sharpe_before, sharpe_after
            FROM portfolio_optimisation_runs
            ORDER BY run_time DESC LIMIT 1
            """
        ).fetchone()
    if not row:
        return None
    return {
        "runId":          row[0],
        "runTime":        row[1],
        "symbols":        json.loads(row[2]),
        "currentWeights": json.loads(row[3]),
        "optimalWeights": json.loads(row[4]),
        "suggestions":    json.loads(row[5]),
        "sharpeBefore":   row[6],
        "sharpeAfter":    row[7],
    }
