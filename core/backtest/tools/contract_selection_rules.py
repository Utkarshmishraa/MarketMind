"""Contract selection beyond the first OTM strike, as research rules (T-3526, multi-leg platform Phase 1).

Five filters over one option chain: delta band, trading sessions to expiry (DTE), premium band, liquidity (open
interest in lots and quoted spread) and IV against the at-the-money IV. Each is a row of the research library
(backtest/studies/research_rules.yaml, NOT CERTIFIED, every bound UNCALIBRATED). The rows are UNAVAILABLE: the library
replays stored underlying bars, and these rules need a per-strike option history (premium, quote, OI, IV per strike
and session) the library does not hold, so they are listed and never run. ``select`` is the pure filter the rows
define, for a later replay over recorded chains; no live pick changes (the live contract choice stays
ideas.ideas.options.choose_contract).

Delta is the one Black-Scholes delta (shared.contracts.option_facts.bs_delta), sessions to expiry the one session
count (shared.session.trading_sessions_to_expiry).
"""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from shared.contracts import option_facts
from shared.contracts.kite_names import is_index

FILTERS = ("delta", "dte", "premium", "liquidity", "iv")
UNAVAILABLE = ("needs a per-strike option history (premium, quote, open interest and IV per strike and session); the "
               "library stores underlying bars only")


def check_row(row: dict) -> None:
    """The row's params name exactly one known filter with its bounds (research_rules.check_row calls this)."""
    params = row.get("params") or {}
    name = params.get("filter")
    if name not in FILTERS:
        raise ValueError(f"params.filter must be one of {FILTERS}")
    if not isinstance(params.get(name), dict) or not params[name]:
        raise ValueError(f"params.{name} holds the filter's bounds")


def research_rule(inp) -> list[dict]:
    """Never run: every row of this detector is UNAVAILABLE (``UNAVAILABLE``)."""
    raise RuntimeError(f"contract selection rules are not evaluated on stored bars: {UNAVAILABLE}")


research_rule.tries = (("contract_filter", "primary"),)


def _years(now: datetime, expiry: date, index: bool) -> float | None:
    try:
        return option_facts.years_between(now, expiry, index=index)
    except ValueError:   # shared.session.ScheduleError: no schedule row covers the expiry
        return None


def _reason(row: dict, spot: float, now: datetime, day: date, params: dict, atm_iv: float | None,
            rate: float, index: bool) -> str | None:
    """Why ``row`` fails the filters in ``params`` (None: it passes every one given)."""
    ltp, iv, expiry = row.get("ltp"), row.get("iv"), row.get("expiry")
    if "dte" in params:
        if not isinstance(expiry, date):
            return "dte: expiry unknown"
        left = shared.session.trading_sessions_to_expiry(day, expiry)
        bounds = params["dte"]
        if left < bounds.get("min_sessions", 0) or ("max_sessions" in bounds and left > bounds["max_sessions"]):
            return f"dte: {left} sessions outside {bounds}"
    if "premium" in params:
        bounds = params["premium"]
        if not isinstance(ltp, (int, float)) or ltp < bounds.get("min", 0) or ("max" in bounds and ltp > bounds["max"]):
            return f"premium: {ltp} outside {bounds}"
    if "liquidity" in params:
        bounds, lot = params["liquidity"], row.get("lot_size")
        oi, bid, ask = row.get("oi"), row.get("bid"), row.get("ask")
        if "min_oi_lots" in bounds and (not isinstance(oi, (int, float)) or not lot or oi / lot < bounds["min_oi_lots"]):
            return f"liquidity: open interest {oi} below {bounds['min_oi_lots']} lots"
        if "max_spread_pct" in bounds:
            if not all(isinstance(v, (int, float)) and v > 0 for v in (bid, ask)) or ask < bid:
                return "liquidity: no two-sided quote"
            mid = (bid + ask) / 2
            if (ask - bid) / mid * 100 > bounds["max_spread_pct"]:
                return f"liquidity: spread {(ask - bid) / mid * 100:.2f}% above {bounds['max_spread_pct']}%"
    if "iv" in params:
        if not isinstance(iv, (int, float)) or iv <= 0 or not atm_iv:
            return "iv: IV or the ATM IV unknown"
        if iv / atm_iv > params["iv"]["max_vs_atm"]:
            return f"iv: {iv / atm_iv:.2f} x the ATM IV above {params['iv']['max_vs_atm']}"
    if "delta" in params:
        years = _years(now, expiry, index) if isinstance(expiry, date) else None
        if not years or not isinstance(iv, (int, float)) or iv <= 0:
            return "delta: expiry, time or IV unknown"
        delta = abs(option_facts.bs_delta(spot, float(row["strike"]), years, float(iv), rate, row["option_type"]))
        bounds = params["delta"]
        if delta < bounds.get("min", 0.0) or delta > bounds.get("max", 1.0):
            return f"delta: {delta:.2f} outside {bounds}"
    return None


def select(chain: list[dict], *, underlying: str, spot: float, option_type: str, now: datetime, params: dict,
           rate: float | None = None) -> dict:
    """Filter one chain side (``option_type`` CE | PE) of ``underlying`` (T-3597: its index or stock option expiry
    instant) by every filter named in ``params`` (keys from ``FILTERS``).
    Chain rows: {strike, option_type, expiry (date), ltp, bid, ask, oi, lot_size, iv (a fraction)}. Returns
    {kept (nearest the spot first), dropped [{strike, expiry, reason}], atm_iv}. RESEARCH: no live pick reads it."""
    side = [r for r in chain if str(r.get("option_type") or "").upper() == option_type.upper()]
    day = now.astimezone(shared.session.IST).date()
    atm = min(side, key=lambda r: abs(float(r["strike"]) - spot), default=None)
    atm_iv = atm.get("iv") if atm and isinstance(atm.get("iv"), (int, float)) and atm["iv"] > 0 else None
    rate = option_facts.load_config()["model"]["risk_free_rate"] if rate is None else rate
    kept, dropped = [], []
    for row in side:
        reason = _reason(row, spot, now, day, params, atm_iv, rate, is_index(underlying))
        if reason is None:
            kept.append(row)
        else:
            dropped.append({"strike": row.get("strike"), "expiry": row.get("expiry"), "reason": reason})
    kept.sort(key=lambda r: abs(float(r["strike"]) - spot))
    return {"kept": kept, "dropped": dropped, "atm_iv": atm_iv}
