"""The backtest gate's threshold rules: which risk.yaml backtest_gate minimums a cell's statistics miss, and which
evidence layers may only hold (T-225, T-497, T-878). Pure; no I/O.

T-1358: moved here from orchestrator/ideas/backtest_gate.py so the gate config version (gate_store
``IMPLEMENTATION_FILES``) fingerprints the rules that change a certification verdict and not the live routing around
them. The certification (replay_lab/backtest/certify.py) and the live verdict (orchestrator/ideas/backtest_gate.py
``evaluate``) both use these functions; nothing here sizes, approves, routes or places an order.
"""
from __future__ import annotations

import math


def finite(value) -> float | None:
    """A finite int / float as float; None for anything else (bool, None, text, NaN, infinity)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(float(value)) else None


THRESHOLDS = (("expectancy", "min_expectancy_rupees", "NEGATIVE_EXPECTANCY", True),
              ("ci_low", "min_expectancy_ci_low_rupees", "CI_BELOW_MIN", True),
              ("stressed_expectancy", "min_stressed_expectancy_rupees", "COST_STRESS_FAIL", True),
              # T-878: drawdown in R (each trade's own initial risk per lot), never rupees tied to a personal
              # daily budget or capital; a cell without max_dd_r (old cache rows) is MISSING_STAT -> HOLD.
              ("max_dd_r", "max_drawdown_r", "DRAWDOWN_EXCEEDED", False),
              ("wf_positive_share", "min_walk_forward_positive_share", "WALK_FORWARD_FAIL", True))


# T-497 (review 05 section 10, recommendation 6a): MODELLED evidence (option premiums priced by Black-Scholes from the
# underlying at a realised-volatility proxy, no skew / event premium / spread widening) is a SCREEN. It may add HOLD
# reasons; it never makes an idea ELIGIBLE and is never certified (replay_lab/backtest/certify.py). Only real
# evidence (REAL_OPTION option candles, EQUITY bars) can promote.
SCREEN_ONLY_LAYER_TYPES = ("MODELLED",)

# T-1584 (quant review 24 Oct 2026 #4): a certification covers one family x side x deciding layer across every
# market type the family is eligible in; the market type is a sign-consistency check inside it, not a separate
# 200-trade cell. Certifications carry this value in their market_regime column (the gate and approve read it).
ALL_MARKETS = "ALL"


def layer_type(layer: str | None) -> str | None:
    """Data type of a ``"TYPE|interval"`` layer key ("MODELLED|5minute" -> "MODELLED"); None when unknown."""
    return str(layer).split("|", 1)[0] if layer else None


def screen_only(layer: str | None) -> bool:
    """True when the layer's evidence may only hold (MODELLED), never promote or certify."""
    return layer_type(layer) in SCREEN_ONLY_LAYER_TYPES


def threshold_reasons(stats: dict, gate: dict, min_trades: int,
                      checks: tuple[str, ...] = ("expectancy", "ci_low", "stressed_expectancy", "max_dd_r",
                                                 "wf_positive_share")) -> list[tuple[str, str]]:
    """Every risk.yaml backtest_gate minimum a cell's statistics miss (the live verdict and the certification)."""
    out: list[tuple[str, str]] = []
    n = int(stats.get("n") or 0)
    if n < min_trades:
        out.append(("INSUFFICIENT_TRADES", f"n {n} < {min_trades}"))
    min_sessions = finite(gate.get("min_sessions"))
    sessions = finite(stats.get("sessions"))
    if min_sessions is None:
        out.append(("THRESHOLD_MISSING", "risk.yaml backtest_gate.min_sessions missing"))
    elif sessions is None:
        out.append(("MISSING_STAT", "sessions missing"))
    elif sessions < min_sessions:
        out.append(("INSUFFICIENT_SESSIONS", f"sessions {sessions:g} < {min_sessions:g}"))
    min_t = finite(gate.get("min_t_stat"))
    t_stat = finite(stats.get("t_stat"))
    if min_t is None:
        out.append(("THRESHOLD_MISSING", "risk.yaml backtest_gate.min_t_stat missing"))
    elif t_stat is None:
        out.append(("MISSING_STAT", "session-level t statistic missing"))
    elif t_stat < min_t:
        out.append(("T_STAT_BELOW_MIN", f"session-level t {t_stat:.2f} < {min_t:.2f}"))
    t1_min, t1 = gate.get("min_t1_rate"), finite(stats.get("t1_rate"))
    t1_limit = finite(stats.get("break_even_t1_rate")) if t1_min == "break_even" else finite(t1_min)
    if t1 is None or t1_limit is None:
        out.append(("MISSING_STAT", "T1 rate or its break-even limit missing"))
    elif t1 < t1_limit:
        out.append(("T1_RATE_BELOW_MIN", f"T1 {t1:.2%} < {t1_limit:.2%}"))
    for key, limit_key, code, below in THRESHOLDS:
        if key not in checks:
            continue
        value, limit = finite(stats.get(key)), finite(gate.get(limit_key))
        if value is None or limit is None:
            out.append(("MISSING_STAT" if limit is not None else "THRESHOLD_MISSING",
                        f"{key} missing" if limit is not None else f"risk.yaml backtest_gate.{limit_key} missing"))
        elif (value < limit) if below else (value > limit):
            out.append((code, f"{key} {value:,.2f} {'<' if below else '>'} {limit:,.2f}"))
    return out
