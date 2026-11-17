"""Option selection guide (R-092 / T-316, T-319 code part, T-320). INFORMATION ONLY, NOT A RECOMMENDATION.

For one underlying and a planned direction it lays the ATM strike and one strike either side (same option side, the
chosen expiry) next to the user's budget so the user decides. It never selects, ranks as "best", approves, alerts or
touches an order, and it never tightens a stop to make a contract fit (R-083): when no lot fits the answer is
DOES_NOT_FIT. Spec: docs/reviews/2026-10/12-option-selection-research.md section 5.3.

Every Greek and every rupee-at-the-stop figure is MODELLED: Black-Scholes (European approximation, no dividends,
risk-free rate from config/option_guide.yaml) priced from the chain's own implied volatility. A missing or implausible
IV gives "n/a" for the Greeks and the risk figures, never a guess. Chain data comes from the Kite-built Insight data
service over loopback; nothing here calls Kite. Pure functions, no I/O: the router reads the chain and the stored IV
history from market-data over HTTP (T-2982).
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

import shared.session
import option_charges

from ideas.clock import IST
from shared.contracts import option_facts as of
from shared.contracts import strategy_math
from shared.contracts.option_facts import _num, _real, _round
from shared.contracts.kite_names import option_is_index

DISCLAIMER = "Information only, not a recommendation. Modelled figures are not quotes; closed-market data is not a live quote."
MODEL_NOTE = ("Black-Scholes, European exercise (index options and all NSE stock options are European), on the expiry's "
              "forward (from its call and put prices when the chain has them, else the spot at the rate, said as "
              "approximate), priced from the chain implied volatility; MODELLED, not exchange Greeks.")


def budget(day: dict | None) -> dict:
    """T-400: the per-trade budget is 1R AVAILABLE = min(1R, daily remaining) from the daily budget block
    (orchestrator/daily_budget.compute, design 5.6 / review M1). There is no ceiling and no fallback: without the
    block the budget is UNAVAILABLE and no row can claim FITS."""
    given = isinstance(day, dict)
    day = day if given else {}
    effective = _num(day.get("one_r_available"))
    if effective is not None and effective < 0:
        effective = None
    reasons = list((day.get("unavailable") or {}).values()) if given else ["daily budget not computed"]
    return {"one_r": _num(day.get("one_r")), "daily_budget": _num(day.get("daily_budget")),
            "realised_net": _num(day.get("realised_net")), "open_risk": _num(day.get("open_risk")),
            "remaining": _num(day.get("remaining")), "effective": effective,
            "reason": None if effective is not None else ("; ".join(str(r) for r in reasons) or "1R available unknown"),
            "note": "1R available = min(1R, daily budget remaining); realised net and open risk from your tracked "
                    "trades (review M1). Information only (D-006)."}


# ── IV percentile (T-320) ────────────────────────────────────────────────────
def iv_percentile(history: list[float], current: float | None, min_days: int) -> dict:
    """Share of stored session ATM IVs (percent) at or below the current one; null until enough sessions exist."""
    days = len(history)
    if current is None:
        return {"value": None, "history_days": days, "reason": "NO_CURRENT_IV"}
    if days < min_days:
        return {"value": None, "history_days": days, "reason": f"NEEDS_{min_days}_SESSIONS_HAVE_{days}"}
    below = sum(1 for v in history if v <= current)
    return {"value": round(100.0 * below / days, 1), "history_days": days, "reason": None}


def plausible_iv_history(values: list, cfg: dict) -> list[float]:
    """The stored session ATM IVs (market-data GET /api/snapshots/atm-iv-history, T-2982) inside the model's plausible
    IV range; anything else is left out, never guessed. Near-expiry ATM IV, not a constant-maturity series (design doc)."""
    lo, hi = cfg["model"]["iv_min_pct"], cfg["model"]["iv_max_pct"]
    return [float(v) for v in values if _real(v) and lo <= v <= hi]


# ── event-in-window (T-320) ──────────────────────────────────────────────────
def events_in_window(events: list[dict], symbol: str, start: date, end: date) -> list[dict]:
    out = []
    for event in events:
        if not start <= event["date"] <= end:
            continue
        if event["symbols"] and symbol.upper() not in event["symbols"]:
            continue
        out.append({"date": event["date"].isoformat(), "kind": event["kind"], "label": event["label"],
                    "source": event["source"]})
    return out


# ── the guide ────────────────────────────────────────────────────────────────
def _leg_numbers(leg: dict, cfg: dict) -> dict:
    bid, ask, last = _num(leg.get("bidprice")), _num(leg.get("askPrice")), _num(leg.get("lastPrice"))
    two_sided = bid is not None and ask is not None and bid > 0 and ask >= bid
    mid = (bid + ask) / 2.0 if two_sided else None
    iv_pct = _num(leg.get("impliedVolatility"))
    iv_ok = iv_pct is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    return {"bid": bid, "ask": ask, "last": last, "mid": mid, "two_sided": two_sided,
            "iv_pct": iv_pct, "iv_ok": iv_ok, "oi": _num(leg.get("openInterest")), "volume": _num(leg.get("totalTradedVolume"))}


def _modelled(strike: float, side: str, leg: dict, spot: float, entry: float, stop: float, now: datetime,
              expiry: date, exit_at: datetime, lot: float, cfg: dict, symbol: str | None = None,
              iv_spot: float | None = None) -> dict:
    """Greeks and the rupee figures for ONE long contract at the technical stop. None when IV/quote is unusable.
    T-3785: priced off the expiry's forward (the chain's parity value ``iv_spot``, the same basis its IV was solved
    on), else the spot at the rate, labelled approximate."""
    empty = {"delta": None, "theta_day": None, "risk_per_lot_at_stop": None, "risk_delta_only": None,
             "risk_reprice": None, "exit_slippage_lot": None, "costs_lot": None, "theta_to_exit_rupees": None,
             "theta_to_exit_pct_of_premium": None, "modelled_exit_premium": None,
             "round_trip_cost_points_at_stop": None, "break_even_premium": None}
    index = option_is_index(symbol)   # T-3597: the index or the stock option expiry instant
    if index is None:
        return empty
    years, years_exit = of.years_between(now, expiry, index=index), of.years_between(exit_at, expiry, index=index)
    if not leg["iv_ok"] or not leg["two_sided"] or years <= 0 or lot <= 0:
        return empty
    rate, vol = cfg["model"]["risk_free_rate"], leg["iv_pct"] / 100.0
    fwd = of.option_forward(spot=spot, years=years, rate=rate, parity_spot=iv_spot)
    delta = fwd.delta(spot, strike, years, vol, side)
    theta = fwd.theta_per_day(spot, strike, years, vol, side)
    move = abs(entry - stop)
    ask, mid = leg["ask"], leg["mid"]
    risk_delta = abs(delta) * move * lot                       # underlying move x delta (the linear estimate)

    def intrinsic(x: float) -> float:
        return max(0.0, x - strike) if side == "CE" else max(0.0, strike - x)

    def value(x: float, y: float) -> float:
        return of.bs_price(fwd.underlying(x, y), strike, y, vol, rate, side) if y > 0 else intrinsic(x)

    # Reprice at the stop level AT the planned exit time: includes gamma and the time already lost. The larger of the
    # two estimates is used so a fit is never claimed on the optimistic one. Review M4: the exit time is measured on
    # BOTH clocks (calendar and trading-time); the reprice that loses more is used (conservative). IV held at entry.
    years_trading = of.trading_clock_years_at(now, exit_at, expiry, cfg.get("holidays") or set(), index=index)
    at_stop = min(value(stop, y) for y in (years_exit, years_trading) if y is not None)
    now_price = value(spot, years)
    theta_cal = (now_price - value(spot, years_exit)) * lot
    theta_trd = None if years_trading is None else (now_price - value(spot, years_trading)) * lot
    theta_cost = theta_trd if theta_trd is not None else theta_cal
    risk_reprice = max(0.0, ask - at_stop) * lot
    # T-1614: the one slippage helper (half the quoted spread, at least one tick; a chain leg carries no tick_size)
    per_unit = option_charges.slippage_per_unit(ask, leg["ask"] - leg["bid"], cfg["costs"])
    slippage = None if per_unit is None else per_unit * lot
    costs = of.round_trip_costs(ask, max(at_stop, 0.0), lot, cfg["costs"], symbol=symbol)   # SENSEX/BANKEX: BSE rate
    break_even = of._break_even_premium(ask, lot, cfg["costs"], symbol=symbol)
    base = max(risk_delta, risk_reprice)
    # T-400 (review M3): unknown costs or slippage leave the risk per lot unknown (no row can claim FITS)
    total = None if costs is None or slippage is None else base + costs + slippage
    return {"delta": delta, "theta_day": theta, "risk_delta_only": risk_delta, "risk_reprice": risk_reprice,
            "exit_slippage_lot": slippage, "costs_lot": costs, "risk_per_lot_at_stop": total,
            "theta_to_exit_rupees": theta_cost, "theta_to_exit_rupees_calendar": theta_cal,
            "theta_to_exit_rupees_trading": theta_trd, "modelled_exit_premium": at_stop,
            "round_trip_cost_points_at_stop": (costs / lot) if costs is not None else None,
            "break_even_premium": break_even, "price_basis": fwd.label,
            "theta_to_exit_pct_of_premium": (100.0 * theta_cost / (mid * lot)) if mid else None}


def _lots_fit(risk_per_lot: float | None, effective: float | None) -> int | None:
    # T375-F8: a negative (or non-finite) budget is not a budget: no lot count, so no row can claim FITS
    if (risk_per_lot is None or effective is None or risk_per_lot <= 0 or effective < 0
            or not math.isfinite(risk_per_lot) or not math.isfinite(effective)):
        return None
    return int(math.floor(effective / risk_per_lot))


def _flags(strike: float, dte: int, delta: float | None, numbers: dict, event_hits: list, iv_pct_rank: dict, cfg: dict) -> list[str]:
    flags = []
    if dte == 0:
        flags.append("EXPIRY_DAY")
    elif dte == 1:
        flags.append("EXPIRY_EVE")
    if event_hits:
        flags.append("EVENT_IN_WINDOW")
    rank = iv_pct_rank.get("value")
    if rank is not None and rank >= cfg["flags"]["iv_percentile_high"]:
        flags.append("IV_PERCENTILE_HIGH")
    if delta is None:
        flags.append("IV_OR_QUOTE_UNUSABLE")
    else:
        if abs(delta) < cfg["flags"]["delta_low"]:
            flags.append("DELTA_TOO_LOW")
        elif abs(delta) > cfg["flags"]["delta_high"]:
            flags.append("DELTA_HIGH")
    quality = cfg["option_quality"]
    spread = numbers.get("spread_pct")
    if spread is not None and _real(quality.get("max_bid_ask_spread_percent")) and spread > quality["max_bid_ask_spread_percent"]:
        flags.append("SPREAD_WIDE")
    return flags


def build_guide(chain: dict, *, symbol: str, direction: str, entry: float | None, stop: float, now: datetime,
                cfg: dict, expiry_requested: str | None = None, exit_minutes: int | None = None,
                hold_trading_days: int = 0,
                iv_history: list[float] | None = None, day: dict | None = None) -> dict:
    """The guide for ``direction`` BUY (long CE) or SELL (long PE). Never raises on a thin chain: it says what is missing."""
    side = "CE" if direction == "BUY" else "PE"
    out: dict[str, Any] = {"information_only": True, "disclaimer": DISCLAIMER, "model": MODEL_NOTE, "underlying": symbol,
                           "direction": direction, "option_side": side, "available": False, "rows": [], "alternatives": [],
                           "notes": ["The stop is the technical stop and is never tightened to fit the budget (R-083).",
                                     "Nothing is selected, ranked or approved here; the contract choice is yours."]}
    spot, step, lot = _num(chain.get("spot_price")), _num(chain.get("strike_step")), _num(chain.get("lot_size"))
    expiry_text = chain.get("expiry")
    try:
        expiry = date.fromisoformat(str(expiry_text))
    except ValueError:
        out["reason"] = "CHAIN_HAS_NO_EXPIRY"
        return out
    if expiry_requested and str(expiry_requested) != expiry.isoformat():
        out["reason"] = "CHAIN_EXPIRY_DIFFERS_FROM_REQUEST"
        return out
    rows = chain.get("strikes") or chain.get("chain")
    if spot is None or step is None or step <= 0 or lot is None or lot <= 0 or not isinstance(rows, list):
        out["reason"] = "CHAIN_INCOMPLETE"
        return out
    entry_level = entry if entry is not None else spot
    iv_spot = _num(chain.get("iv_spot"))   # T-3785: the chain's parity value of this expiry (its IV basis)
    if (direction == "BUY" and stop >= entry_level) or (direction == "SELL" and stop <= entry_level):
        out["reason"] = "STOP_ON_WRONG_SIDE_OF_ENTRY"
        return out

    holiday_set = cfg["holidays"]
    today = now.astimezone(IST).date()
    atm = _num(chain.get("atm_strike"))
    if atm is None:   # T-967: the one ATM rule (an exact midpoint goes to the higher strike; Python round is half-even)
        from shared.contracts.strikes import atm_strike
        atm = atm_strike(spot, step)
    by_strike = {float(r["strikePrice"]): r for r in rows if isinstance(r, dict) and _real(r.get("strikePrice"))}
    minutes = int(exit_minutes if exit_minutes is not None else cfg["plan"]["default_exit_minutes"])
    exit_at = now + timedelta(minutes=minutes)
    dte_trading = shared.session.sessions_between(today, expiry, holiday_set)   # T-2107: the one counter
    window_end = min(of.add_trading_days(today, max(0, hold_trading_days), holiday_set), expiry)
    event_hits = events_in_window(cfg["events"], symbol, today, window_end)
    bud = budget(day)

    atm_ivs = [_num((by_strike.get(atm) or {}).get(s, {}).get("impliedVolatility")) for s in ("CE", "PE")]
    atm_ivs = [v for v in atm_ivs if v is not None and cfg["model"]["iv_min_pct"] <= v <= cfg["model"]["iv_max_pct"]]
    current_iv = sum(atm_ivs) / len(atm_ivs) if atm_ivs else None
    rank = iv_percentile(iv_history or [], current_iv, int(cfg["iv_history"]["min_days"]))

    def row_for(strike: float, label: str) -> dict:
        leg = ((by_strike.get(strike) or {}).get(side)) or {}
        n = _leg_numbers(leg, cfg)
        spread_pct = (100.0 * (n["ask"] - n["bid"]) / n["mid"]) if n["two_sided"] and n["mid"] else None
        m = _modelled(strike, side, n, spot, entry_level, stop, now, expiry, exit_at, lot, cfg, symbol=symbol, iv_spot=iv_spot)
        lots = _lots_fit(m["risk_per_lot_at_stop"], bud["effective"])
        flags = _flags(strike, dte_trading, m["delta"], {"spread_pct": spread_pct}, event_hits, rank, cfg)
        if lots == 0:
            status = "DOES_NOT_FIT"
        elif lots is None:
            status = "UNAVAILABLE"
        else:
            status = "FITS"
        return {"position": label, "strike": strike, "expiry": expiry.isoformat(), "dte_trading": dte_trading,
                "dte_calendar": (expiry - today).days, "lot_size": int(lot), "present_in_chain": bool(leg),
                "bid": n["bid"], "ask": n["ask"], "premium_mid": _round(n["mid"]), "spread_pct": _round(spread_pct),
                "spread_rupees_per_lot": _round((n["ask"] - n["bid"]) * lot) if n["two_sided"] else None,
                "iv_pct": n["iv_pct"] if n["iv_ok"] else None,
                "delta": _round(m["delta"], 3), "theta_day": _round(m["theta_day"], 2),
                "oi_lots": _round(n["oi"] / lot, 1) if n["oi"] is not None else None,
                "volume_lots": _round(n["volume"] / lot, 1) if n["volume"] is not None else None,
                "risk_per_lot_at_stop": _round(m["risk_per_lot_at_stop"], 0), "risk_label": "MODELLED",
                "risk_parts": {"delta_times_move": _round(m["risk_delta_only"], 0), "bs_reprice_at_exit_time": _round(m["risk_reprice"], 0),
                               "costs": _round(m["costs_lot"], 0), "exit_slippage": _round(m["exit_slippage_lot"], 0),
                               "rule": "larger of the first two, plus costs and exit slippage"},
                "lots_fit": lots, "fit_status": status,
                "theta_to_exit_rupees": _round(m["theta_to_exit_rupees"], 0),
                "theta_to_exit_rupees_calendar": _round(m.get("theta_to_exit_rupees_calendar"), 0),
                "theta_to_exit_label": "MODELLED estimate on the trading-time clock (variance used only in trading "
                                       "minutes); the calendar clock understates intraday decay on multi-day options",
                "theta_to_exit_pct_of_premium": _round(m["theta_to_exit_pct_of_premium"], 1),
                "round_trip_cost_points_at_stop": _round(m["round_trip_cost_points_at_stop"], 2),
                "break_even_premium": _round(m["break_even_premium"], 2),
                "price_basis": m.get("price_basis"),
                "flags": flags}

    out_rows = [row_for(atm + k * step, lab) for k, lab in ((-1, "ATM-1"), (0, "ATM"), (1, "ATM+1"))]
    # A strike absent from the chain stays visible as a row with present_in_chain false, never filled in.
    out.update({
        "available": True, "as_of": chain.get("timestamp"), "source": chain.get("source"), "provider": chain.get("provider"),
        "live": chain.get("source") in {"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE"},
        "spot": spot, "atm_strike": atm, "strike_step": step, "expiry": expiry.isoformat(),
        "entry_underlying": entry_level, "stop_underlying": stop, "stop_distance": round(abs(entry_level - stop), 2),
        "planned_exit_at": exit_at.astimezone(IST).isoformat(), "planned_exit_minutes": minutes,
        "hold_trading_days": hold_trading_days, "risk_free_rate": cfg["model"]["risk_free_rate"],
        "price_basis": of.FORWARD_WORDS[of.FORWARD_PARITY if iv_spot else of.FORWARD_SPOT],
        "budget": bud, "iv_percentile": {**rank, "current_atm_iv_pct": _round(current_iv, 2),
                                         "basis": "stored near-expiry ATM IV, last snapshot per session"},
        "events_in_window": event_hits, "event_window": {"from": today.isoformat(), "to": window_end.isoformat()},
        "rows": out_rows})
    if not out["live"]:
        out["notes"].append("Chain source is not live: treat every number as a closed-market or replay figure.")
    if bud["effective"] is None:
        out["notes"].append(f"Lots that fit: UNAVAILABLE ({bud['reason']}).")
    if all(r["fit_status"] == "DOES_NOT_FIT" for r in out_rows):
        out["notes"].append("No candidate fits one lot inside the budget at this stop: DOES_NOT_FIT. "
                            "The stop was not tightened; skipping is a valid outcome.")
    if hold_trading_days > 0:
        out["alternatives"] = _debit_spread(by_strike, side, atm, step, lot, spot, entry_level, stop, now, expiry, exit_at, bud, cfg,
                                          dte_trading=dte_trading, symbol=symbol, iv_spot=iv_spot)
    return out


def _debit_spread(by_strike: dict, side: str, atm: float, step: float, lot: float, spot: float, entry: float, stop: float,
                  now: datetime, expiry: date, exit_at: datetime, bud: dict, cfg: dict, dte_trading: int | None = None,
                  symbol: str | None = None, iv_spot: float | None = None) -> list[dict]:
    """Vertical debit spread: long the ATM strike, short ``spread_width_steps`` steps further out. Multi-day only."""
    width_steps = int(cfg["plan"]["spread_width_steps"])
    short_strike = atm + width_steps * step if side == "CE" else atm - width_steps * step
    long_leg = _leg_numbers(((by_strike.get(atm) or {}).get(side)) or {}, cfg)
    short_leg = _leg_numbers(((by_strike.get(short_strike) or {}).get(side)) or {}, cfg)
    base = {"type": "DEBIT_SPREAD", "legs": [f"+{atm:g} {side}", f"-{short_strike:g} {side}"], "information_only": True,
            "note": "Multi-day structure; the intraday response is small."}
    if dte_trading is not None and dte_trading <= 1:   # committee: a two-leg structure with <=1 trading day left is not a real alternative
        return [{**base, "available": False, "reason": "DTE_TOO_LOW"}]
    if not (long_leg["two_sided"] and short_leg["two_sided"] and long_leg["iv_ok"] and short_leg["iv_ok"]):
        return [{**base, "available": False, "reason": "LEG_QUOTE_OR_IV_UNUSABLE"}]
    index = option_is_index(symbol)   # T-3597
    if index is None:
        return [{**base, "available": False, "reason": "UNDERLYING_UNKNOWN"}]
    years, years_exit = of.years_between(now, expiry, index=index), of.years_between(exit_at, expiry, index=index)
    if years <= 0 or years_exit <= 0:
        return [{**base, "available": False, "reason": "EXPIRED_OR_EXPIRES_BEFORE_EXIT"}]
    rate = cfg["model"]["risk_free_rate"]
    lv, sv = long_leg["iv_pct"] / 100.0, short_leg["iv_pct"] / 100.0
    debit = long_leg["ask"] - short_leg["bid"]
    width = abs(short_strike - atm)
    fwd = of.option_forward(spot=spot, years=years, rate=rate, parity_spot=iv_spot)   # T-3785
    at_stop = fwd.underlying(stop, years_exit)
    net_delta = fwd.delta(spot, atm, years, lv, side) - fwd.delta(spot, short_strike, years, sv, side)
    value_at_stop = of.bs_price(at_stop, atm, years_exit, lv, rate, side) - of.bs_price(at_stop, short_strike, years_exit, sv, rate, side)
    risk_delta = abs(net_delta) * abs(entry - stop) * lot
    risk_reprice = max(0.0, debit - value_at_stop) * lot
    c_long = of.round_trip_costs(long_leg["ask"], of.bs_price(at_stop, atm, years_exit, lv, rate, side), lot, cfg["costs"],
                              symbol=symbol)
    c_short = of.round_trip_costs(of.bs_price(at_stop, short_strike, years_exit, sv, rate, side), short_leg["bid"], lot,
                               cfg["costs"], symbol=symbol)
    if c_long is None or c_short is None:   # T-400 (review M3): unknown costs, unknown risk
        return [{**base, "available": False, "reason": "COSTS_UNAVAILABLE"}]
    costs = c_long + c_short
    slippage = ((long_leg["ask"] - long_leg["bid"]) + (short_leg["ask"] - short_leg["bid"])) / 2.0 * lot
    risk = max(risk_delta, risk_reprice) + costs + slippage
    lots = _lots_fit(risk, bud["effective"])
    # T-3527: the one payoff (shared.contracts.strategy_math): max loss / profit per lot and the breakeven at expiry
    spread = strategy_math.payoff([
        strategy_math.Leg(side, "BUY", long_leg["ask"], lot_size=int(lot), strike=atm, expiry=expiry),
        strategy_math.Leg(side, "SELL", short_leg["bid"], lot_size=int(lot), strike=short_strike, expiry=expiry)])
    breakevens = spread.get("breakevens") or []
    return [{**base, "available": True, "debit": _round(debit), "width_points": width, "lot_size": int(lot),
             "max_loss_per_lot": _round(spread["max_loss"], 0), "max_profit_per_lot": _round(spread["max_profit"], 0),
             "breakeven_underlying": _round(breakevens[0]) if len(breakevens) == 1 else None,
             "net_delta": _round(net_delta, 3), "risk_per_lot_at_stop": _round(risk, 0), "risk_label": "MODELLED",
             "costs_per_lot_four_legs": _round(costs, 0), "lots_fit": lots,
             "fit_status": "DOES_NOT_FIT" if lots == 0 else ("UNAVAILABLE" if lots is None else "FITS"),
             "small_intraday_response": abs(net_delta) < 0.15}]
