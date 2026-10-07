"""Option selection guide (R-092 / T-316, T-319 code part, T-320). INFORMATION ONLY, NOT A RECOMMENDATION.

For one underlying and a planned direction it lays the ATM strike and one strike either side (same option side, the
chosen expiry) next to the user's budget so the user decides. It never selects, ranks as "best", approves, alerts or
touches an order, and it never tightens a stop to make a contract fit (R-083): when no lot fits the answer is
DOES_NOT_FIT. Spec: docs/reviews/2026-10/12-option-selection-research.md section 5.3.

Every Greek and every rupee-at-the-stop figure is MODELLED: Black-Scholes (European approximation, no dividends,
risk-free rate from config/option_guide.yaml) priced from the chain's own implied volatility. A missing or implausible
IV gives "n/a" for the Greeks and the risk figures, never a guess. Chain data comes from the Kite-built Insight data
service over loopback; nothing here calls Kite. Pure functions: no I/O except the optional IV-history read.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

import market_rates
import market_schedule

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
IST = ZoneInfo("Asia/Kolkata")
DAYS_PER_YEAR = 365.0
DISCLAIMER = "Information only, not a recommendation. Modelled figures are not quotes; closed-market data is not a live quote."
MODEL_NOTE = ("Black-Scholes, European exercise (index options and all NSE stock options are European; no dividends), "
              "priced from the chain implied volatility; MODELLED, not exchange Greeks.")


# ── configuration ────────────────────────────────────────────────────────────
def _yaml(name: str) -> dict:
    try:
        data = yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


DEFAULTS: dict[str, Any] = {
    "model": {"risk_free_rate": market_rates.risk_free_rate(), "iv_min_pct": 5.0, "iv_max_pct": 80.0},
    "plan": {"default_exit_minutes": 60, "spread_width_steps": 2},
    "flags": {"delta_low": 0.2, "delta_high": 0.7, "iv_percentile_high": 80},
    "iv_history": {"min_days": 20, "db": ""},
}


def load_config() -> dict:
    """config/option_guide.yaml over the documented defaults, plus the risk ceilings, costs and calendars."""
    loaded = _yaml("option_guide.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    # T-362 / D-006: the rupee budget is the user's OPTIONAL ADVISORY guardrails (config/guardrails.yaml), shown only
    # while enabled; risk.yaml has no personal limits any more. Information only, never a gate.
    from orchestrator import guardrails
    guard = guardrails.load()
    cfg["risk"] = ({"max_risk_per_trade_rupees": guard.get("per_trade_loss_rupees"),
                    "max_daily_loss_rupees": guard.get("daily_loss_rupees")} if guard.get("enabled") is True else {})
    cfg["option_quality"] = (_yaml("risk.yaml").get("option_quality") or {})
    cfg["costs"] = _yaml("costs.yaml")
    cfg["events"] = load_events()
    cfg["holidays"] = holidays()
    return cfg


def holidays() -> set[str]:
    try:
        return set(json.loads((CONFIG_DIR / "market_calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        return set()


def load_events(path: Path | None = None) -> list[dict]:
    """config/event_calendar.yaml entries that are well formed; anything malformed is skipped, never invented."""
    try:
        data = yaml.safe_load((path or CONFIG_DIR / "event_calendar.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for item in (data.get("events") or []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        try:
            day = date.fromisoformat(str(item["date"]))
        except (KeyError, ValueError):
            continue
        symbols = item.get("symbols") or []
        out.append({"date": day, "kind": str(item.get("kind") or "OTHER"), "label": str(item.get("label") or ""),
                    "symbols": [str(s).upper() for s in symbols] if isinstance(symbols, list) else [],
                    "source": str(item.get("source") or "")})
    return out


# ── trading calendar (T-319 code part) ───────────────────────────────────────
def is_trading_day(day: date, holiday_set: set[str]) -> bool:
    return day.weekday() < 5 and day.isoformat() not in holiday_set


def trading_days_between(start: date, end: date, holiday_set: set[str]) -> int:
    """Sessions after ``start`` up to and including ``end``: a Friday pick on the Tuesday series has 2 (Mon, Tue)."""
    count, day = 0, start
    while day < end:
        day += timedelta(days=1)
        if is_trading_day(day, holiday_set):
            count += 1
    return count


def add_trading_days(start: date, n: int, holiday_set: set[str]) -> date:
    day = start
    while n > 0:
        day += timedelta(days=1)
        if is_trading_day(day, holiday_set):
            n -= 1
    return day


# ── Black-Scholes (European approximation) ───────────────────────────────────
def _cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _d1_d2(spot: float, strike: float, years: float, vol: float, rate: float) -> tuple[float, float]:
    root = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * vol * vol) * years) / root
    return d1, d1 - root


def bs_price(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    if years <= 0 or vol <= 0:
        return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)
    d1, d2 = _d1_d2(spot, strike, years, vol, rate)
    disc = strike * math.exp(-rate * years)
    if side == "CE":
        return spot * _cdf(d1) - disc * _cdf(d2)
    return disc * _cdf(-d2) - spot * _cdf(-d1)


def bs_delta(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    d1, _ = _d1_d2(spot, strike, years, vol, rate)
    return _cdf(d1) if side == "CE" else _cdf(d1) - 1.0


def bs_theta_per_day(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    """Calendar-day theta in premium points (negative = value lost per day to time decay)."""
    d1, d2 = _d1_d2(spot, strike, years, vol, rate)
    decay = -spot * _pdf(d1) * vol / (2.0 * math.sqrt(years))
    carry = rate * strike * math.exp(-rate * years)
    annual = decay - carry * _cdf(d2) if side == "CE" else decay + carry * _cdf(-d2)
    return annual / DAYS_PER_YEAR


# ── helpers ──────────────────────────────────────────────────────────────────
def _real(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _num(value: Any) -> float | None:
    return float(value) if _real(value) else None


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def years_between(now: datetime, expiry: date) -> float:
    close = market_schedule.option_expiry_at(expiry)      # T-360: schedule-driven (15:30, XD-007)
    return max(0.0, (close - now.astimezone(IST)).total_seconds() / 86400.0 / DAYS_PER_YEAR)


def round_trip_costs(buy: float, sell: float, qty: float, costs: dict) -> float:
    """Zerodha index/stock option charges for buying at ``buy`` and selling at ``sell`` (premium per unit), in rupees.

    Rates come from config/costs.yaml (brokerage per order, STT on the sell side, exchange, SEBI, IPFT, stamp on the
    buy side, GST on brokerage + exchange + SEBI + IPFT). A leg that is sold first uses the same arithmetic."""
    if not costs:
        return 0.0
    buy_t, sell_t = max(buy, 0.0) * qty, max(sell, 0.0) * qty
    total_t = buy_t + sell_t
    brokerage = float((costs.get("brokerage") or {}).get("per_executed_order_rupees", 0)) * \
        float((costs.get("brokerage") or {}).get("orders_per_round_trip", 2))
    stt = float((costs.get("stt") or {}).get("sell_side_pct_of_premium", 0)) / 100.0 * sell_t
    exchange = float((costs.get("exchange") or {}).get("nse_txn_pct_of_premium", 0)) / 100.0 * total_t
    ipft = float((costs.get("exchange") or {}).get("ipft_rupees_per_crore", 0)) / 1e7 * total_t
    sebi = float((costs.get("sebi") or {}).get("turnover_fee_rupees_per_crore", 0)) / 1e7 * total_t
    stamp = float((costs.get("stamp_duty") or {}).get("buy_side_pct", 0)) / 100.0 * buy_t
    gst = float((costs.get("gst") or {}).get("pct", 0)) / 100.0 * (brokerage + exchange + sebi + ipft)
    return brokerage + stt + exchange + ipft + sebi + stamp + gst


def budget(cfg: dict, realised_loss: float = 0.0, open_risk: float = 0.0) -> dict:
    """Effective per-trade budget from the risk.yaml ceilings. Realised loss and open risk default to 0, so the daily
    figure is the CEILING unless the caller supplies them (this module does not read the Tracker)."""
    per_trade = _num(cfg["risk"].get("max_risk_per_trade_rupees"))
    daily = _num(cfg["risk"].get("max_daily_loss_rupees"))
    remaining = None if daily is None else max(0.0, daily - max(0.0, realised_loss) - max(0.0, open_risk))
    parts = [v for v in (per_trade, remaining) if v is not None]
    return {"per_trade": per_trade, "daily_ceiling": daily, "daily_remaining": remaining,
            "realised_loss_given": realised_loss, "open_risk_given": open_risk,
            "effective": min(parts) if parts else None,
            "note": "Ceilings from risk.yaml; the daily figure subtracts only the realised loss and open risk passed in."}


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


def stored_atm_iv(symbol: str, before_day: str, cfg: dict) -> list[float]:
    """One ATM IV (percent, CE and PE averaged) per stored session, the last snapshot of each day, read-only.

    Source: Insight's chain_snapshots / chain_rows (T-164). It records the nearest expiry only, so this is the
    near-expiry ATM IV history, not a constant-maturity series; labelled in the design doc."""
    configured = str(cfg["iv_history"].get("db") or "").strip()
    cache = os.getenv("INSIGHT_DATA_CACHE", "").strip()
    path = Path(configured) if configured else (Path(cache) / "snapshots.db" if cache else None)
    if path is None or not path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            rows = conn.execute(
                "SELECT substr(s.captured_at,1,10) AS day, AVG(r.iv) FROM chain_snapshots s "
                "JOIN chain_rows r ON r.snapshot_id = s.id AND r.strike = s.atm "
                "WHERE s.symbol = ? AND substr(s.captured_at,1,10) < ? AND r.iv IS NOT NULL AND r.iv > 0 "
                "AND s.captured_at = (SELECT MAX(x.captured_at) FROM chain_snapshots x "
                "WHERE x.symbol = s.symbol AND substr(x.captured_at,1,10) = substr(s.captured_at,1,10)) "
                "GROUP BY day ORDER BY day", (symbol, before_day)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    lo, hi = cfg["model"]["iv_min_pct"], cfg["model"]["iv_max_pct"]
    return [float(v) for _, v in rows if _real(v) and lo <= v <= hi]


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
              expiry: date, exit_at: datetime, lot: float, cfg: dict) -> dict:
    """Greeks and the rupee figures for ONE long contract at the technical stop. None when IV/quote is unusable."""
    empty = {"delta": None, "theta_day": None, "risk_per_lot_at_stop": None, "risk_delta_only": None,
             "risk_reprice": None, "exit_slippage_lot": None, "costs_lot": None, "theta_to_exit_rupees": None,
             "theta_to_exit_pct_of_premium": None, "modelled_exit_premium": None}
    years, years_exit = years_between(now, expiry), years_between(exit_at, expiry)
    if not leg["iv_ok"] or not leg["two_sided"] or years <= 0 or lot <= 0:
        return empty
    rate, vol = cfg["model"]["risk_free_rate"], leg["iv_pct"] / 100.0
    delta = bs_delta(spot, strike, years, vol, rate, side)
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    move = abs(entry - stop)
    ask, mid = leg["ask"], leg["mid"]
    risk_delta = abs(delta) * move * lot                       # underlying move x delta (the linear estimate)
    # Reprice at the stop level AT the planned exit time: includes gamma and the time already lost. The larger of the
    # two estimates is used so a fit is never claimed on the optimistic one.
    if years_exit > 0:
        at_stop = bs_price(stop, strike, years_exit, vol, rate, side)
        theta_cost = (bs_price(spot, strike, years, vol, rate, side) - bs_price(spot, strike, years_exit, vol, rate, side)) * lot
    else:                                                      # exit planned at or after expiry close: intrinsic value
        def intrinsic(x: float) -> float:
            return max(0.0, x - strike) if side == "CE" else max(0.0, strike - x)
        at_stop = intrinsic(stop)
        theta_cost = (bs_price(spot, strike, years, vol, rate, side) - intrinsic(spot)) * lot
    risk_reprice = max(0.0, ask - at_stop) * lot
    slippage = max((leg["ask"] - leg["bid"]) / 2.0, float((cfg["costs"].get("slippage") or {}).get("min_rupees_per_unit_per_side", 0.0))) * lot
    costs = round_trip_costs(ask, max(at_stop, 0.0), lot, cfg["costs"])
    base = max(risk_delta, risk_reprice)
    return {"delta": delta, "theta_day": theta, "risk_delta_only": risk_delta, "risk_reprice": risk_reprice,
            "exit_slippage_lot": slippage, "costs_lot": costs, "risk_per_lot_at_stop": base + costs + slippage,
            "theta_to_exit_rupees": theta_cost, "modelled_exit_premium": at_stop,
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
                hold_trading_days: int = 0, realised_loss: float = 0.0, open_risk: float = 0.0,
                iv_history: list[float] | None = None) -> dict:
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
    if (direction == "BUY" and stop >= entry_level) or (direction == "SELL" and stop <= entry_level):
        out["reason"] = "STOP_ON_WRONG_SIDE_OF_ENTRY"
        return out

    holiday_set = cfg["holidays"]
    today = now.astimezone(IST).date()
    atm = _num(chain.get("atm_strike"))
    atm = atm if atm is not None else round(spot / step) * step
    by_strike = {float(r["strikePrice"]): r for r in rows if isinstance(r, dict) and _real(r.get("strikePrice"))}
    minutes = int(exit_minutes if exit_minutes is not None else cfg["plan"]["default_exit_minutes"])
    exit_at = now + timedelta(minutes=minutes)
    dte_trading = trading_days_between(today, expiry, holiday_set)
    window_end = min(add_trading_days(today, max(0, hold_trading_days), holiday_set), expiry)
    event_hits = events_in_window(cfg["events"], symbol, today, window_end)
    bud = budget(cfg, realised_loss, open_risk)

    atm_ivs = [_num((by_strike.get(atm) or {}).get(s, {}).get("impliedVolatility")) for s in ("CE", "PE")]
    atm_ivs = [v for v in atm_ivs if v is not None and cfg["model"]["iv_min_pct"] <= v <= cfg["model"]["iv_max_pct"]]
    current_iv = sum(atm_ivs) / len(atm_ivs) if atm_ivs else None
    rank = iv_percentile(iv_history or [], current_iv, int(cfg["iv_history"]["min_days"]))

    def row_for(strike: float, label: str) -> dict:
        leg = ((by_strike.get(strike) or {}).get(side)) or {}
        n = _leg_numbers(leg, cfg)
        spread_pct = (100.0 * (n["ask"] - n["bid"]) / n["mid"]) if n["two_sided"] and n["mid"] else None
        m = _modelled(strike, side, n, spot, entry_level, stop, now, expiry, exit_at, lot, cfg)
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
                "theta_to_exit_pct_of_premium": _round(m["theta_to_exit_pct_of_premium"], 1),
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
        "budget": bud, "iv_percentile": {**rank, "current_atm_iv_pct": _round(current_iv, 2),
                                         "basis": "stored near-expiry ATM IV, last snapshot per session"},
        "events_in_window": event_hits, "event_window": {"from": today.isoformat(), "to": window_end.isoformat()},
        "rows": out_rows})
    if not out["live"]:
        out["notes"].append("Chain source is not live: treat every number as a closed-market or replay figure.")
    if all(r["fit_status"] == "DOES_NOT_FIT" for r in out_rows):
        out["notes"].append("No candidate fits one lot inside the budget at this stop: DOES_NOT_FIT. "
                            "The stop was not tightened; skipping is a valid outcome.")
    if hold_trading_days > 0:
        out["alternatives"] = _debit_spread(by_strike, side, atm, step, lot, spot, entry_level, stop, now, expiry, exit_at, bud, cfg,
                                          dte_trading=dte_trading)
    return out


def _debit_spread(by_strike: dict, side: str, atm: float, step: float, lot: float, spot: float, entry: float, stop: float,
                  now: datetime, expiry: date, exit_at: datetime, bud: dict, cfg: dict, dte_trading: int | None = None) -> list[dict]:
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
    years, years_exit = years_between(now, expiry), years_between(exit_at, expiry)
    if years <= 0 or years_exit <= 0:
        return [{**base, "available": False, "reason": "EXPIRED_OR_EXPIRES_BEFORE_EXIT"}]
    rate = cfg["model"]["risk_free_rate"]
    lv, sv = long_leg["iv_pct"] / 100.0, short_leg["iv_pct"] / 100.0
    debit = long_leg["ask"] - short_leg["bid"]
    width = abs(short_strike - atm)
    net_delta = bs_delta(spot, atm, years, lv, rate, side) - bs_delta(spot, short_strike, years, sv, rate, side)
    value_at_stop = bs_price(stop, atm, years_exit, lv, rate, side) - bs_price(stop, short_strike, years_exit, sv, rate, side)
    risk_delta = abs(net_delta) * abs(entry - stop) * lot
    risk_reprice = max(0.0, debit - value_at_stop) * lot
    costs = (round_trip_costs(long_leg["ask"], bs_price(stop, atm, years_exit, lv, rate, side), lot, cfg["costs"])
             + round_trip_costs(bs_price(stop, short_strike, years_exit, sv, rate, side), short_leg["bid"], lot, cfg["costs"]))
    slippage = ((long_leg["ask"] - long_leg["bid"]) + (short_leg["ask"] - short_leg["bid"])) / 2.0 * lot
    risk = max(risk_delta, risk_reprice) + costs + slippage
    lots = _lots_fit(risk, bud["effective"])
    return [{**base, "available": True, "debit": _round(debit), "width_points": width, "lot_size": int(lot),
             "max_loss_per_lot": _round(debit * lot, 0), "max_profit_per_lot": _round((width - debit) * lot, 0),
             "breakeven_underlying": _round(atm + debit if side == "CE" else atm - debit),
             "net_delta": _round(net_delta, 3), "risk_per_lot_at_stop": _round(risk, 0), "risk_label": "MODELLED",
             "costs_per_lot_four_legs": _round(costs, 0), "lots_fit": lots,
             "fit_status": "DOES_NOT_FIT" if lots == 0 else ("UNAVAILABLE" if lots is None else "FITS"),
             "small_intraday_response": abs(net_delta) < 0.15}]
