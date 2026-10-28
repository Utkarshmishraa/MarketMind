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

import math
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from config_cache import load_yaml

import market_rates
import market_schedule
import option_charges

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
IST = ZoneInfo("Asia/Kolkata")
DAYS_PER_YEAR = 365.0
DISCLAIMER = "Information only, not a recommendation. Modelled figures are not quotes; closed-market data is not a live quote."
MODEL_NOTE = ("Black-Scholes, European exercise (index options and all NSE stock options are European; no dividends), "
              "priced from the chain implied volatility; MODELLED, not exchange Greeks.")


# ── configuration ────────────────────────────────────────────────────────────
def _yaml(name: str) -> dict:
    try:
        data = load_yaml(CONFIG_DIR / name) or {}   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


DEFAULTS: dict[str, Any] = {
    "model": {"risk_free_rate": market_rates.risk_free_rate(), "iv_min_pct": 5.0, "iv_max_pct": 80.0},
    "plan": {"default_exit_minutes": 60, "spread_width_steps": 2, "profit_steps_rupees_per_lot": [1000, 2500]},
    "flags": {"delta_low": 0.2, "delta_high": 0.7, "iv_percentile_high": 80},
    "iv_history": {"min_days": 20, "db": ""},
}


def load_config() -> dict:
    """config/option_guide.yaml over the documented defaults, plus costs, calendars and the broker rules. T-400: there
    is no rupee ceiling; the budget is 1R available from the daily budget (`budget(day)`), passed in by the caller."""
    loaded = _yaml("option_guide.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    cfg["option_quality"] = (_yaml("risk.yaml").get("option_quality") or {})
    cfg["costs"] = _yaml("costs.yaml")
    cfg["events"] = load_events()
    cfg["holidays"] = holidays()
    cfg["broker_rules"] = _yaml("broker_rules.yaml")
    cfg["time_stop"] = (_yaml("early_exit.yaml").get("time_stop") or {})
    return cfg


def holidays() -> set[str]:
    """Days known not to be sessions (T-956: market_schedule.closed_days: verified holidays + pending special sessions)."""
    return market_schedule.load().closed_days()


def load_events(path: Path | None = None) -> list[dict]:
    """config/event_calendar.yaml entries that are well formed; anything malformed is skipped, never invented."""
    try:
        data = load_yaml(path or CONFIG_DIR / "event_calendar.yaml") or {}   # T-1515: parsed once per file content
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
    """May ``day`` be a session, for session counts (T-956: market_schedule's counting rule on ``holiday_set``)."""
    return market_schedule.may_be_session(day, holiday_set)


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


def years_between(now: datetime, expiry: date, schedule=None) -> float:
    close = market_schedule.option_expiry_at(expiry, schedule)      # T-360: schedule-driven (15:30, XD-007)
    return max(0.0, (close - now.astimezone(IST)).total_seconds() / 86400.0 / DAYS_PER_YEAR)


def round_trip_costs(buy: float, sell: float, qty: float, costs: dict, exchange: str | None = None,
                     symbol: str | None = None) -> float | None:
    """Zerodha option charges for buying at ``buy`` and selling at ``sell`` (premium per unit), in rupees: the one
    formula ``option_charges.round_trip`` (T-955). A leg that is sold first uses the same arithmetic. An unreadable or
    incomplete costs table gives None, never 0 (T-400 M3); SENSEX/BANKEX take the BSE (BFO) rate."""
    return option_charges.round_trip(buy, sell, qty, costs, exchange, symbol)


def premium_for_net(buy: float, qty: float, net: float, costs: dict, symbol: str | None = None,
                    exchange: str | None = None) -> float | None:
    """T-2101: the sale premium at which a bought leg of ``qty`` units nets ``net`` rupees after the round-trip charges
    (option_charges.round_trip): (sell - buy) x qty - charges(buy, sell) = net. Exact arithmetic, solved by bisection
    (charges grow with the sale premium). None when an input or the costs table is unusable."""
    if not _real(buy) or not _real(qty) or not _real(net) or buy <= 0 or qty <= 0:
        return None

    def reached(sell: float) -> bool | None:
        charge = round_trip_costs(buy, sell, qty, costs, exchange, symbol)
        return None if charge is None else (sell - buy) * qty - charge >= net

    low, high = buy, buy + max(1.0, net / qty if net > 0 else 0.0)
    for _ in range(24):
        ok = reached(high)
        if ok is None:
            return None
        if ok:
            break
        high = buy + (high - buy) * 2
    else:
        return None
    for _ in range(40):
        mid = (low + high) / 2
        ok = reached(mid)
        if ok is None:
            return None
        if ok:
            high = mid
        else:
            low = mid
    return high


def _break_even_premium(buy: float, qty: float, costs: dict, symbol: str | None = None) -> float | None:
    """Solve for the sale premium whose modeled proceeds after charges equal the buy premium."""
    return premium_for_net(buy, qty, 0.0, costs, symbol=symbol)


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


# ── trading-time clock (review M4) ───────────────────────────────────────────
def trading_minutes(start: datetime, end: datetime, holiday_set: set[str], schedule=None) -> float | None:
    """Minutes of the option variance clock between two instants: on each trading day, the F&O continuous open to the
    index-option expiry instant (config/session_schedule.yaml; 09:15-15:30 in the CAS era). None when a day in the span
    has no schedule row (callers fall back to the calendar clock and say so)."""
    sched = schedule or market_schedule.load()
    s, e = start.astimezone(IST), end.astimezone(IST)
    if e <= s:
        return 0.0
    total, day = 0.0, s.date()
    while day <= e.date():
        if is_trading_day(day, holiday_set):
            opens, ends = sched.open_time(day, "FO", any_day=True), sched.index_option_expiry_instant(day)
            if opens is None or ends is None:
                return None
            lo = max(s, datetime.combine(day, opens, IST))
            hi = min(e, datetime.combine(day, ends, IST))
            if hi > lo:
                total += (hi - lo).total_seconds() / 60.0
        day += timedelta(days=1)
    return total


def trading_clock_years_at(now: datetime, later: datetime, expiry: date, holiday_set: set[str],
                           schedule=None) -> float | None:
    """Remaining calendar-convention years at ``later`` if variance is consumed only in trading minutes: the total
    variance time of the chain IV convention (R-17, calendar, UNVERIFIED) is kept and the passage of time from ``now``
    uses up the trading-minute share of it. None when the schedule cannot measure the span. MODELLED estimate."""
    years_now = years_between(now, expiry, schedule)
    try:
        end = market_schedule.option_expiry_at(expiry, schedule)
        left_now = trading_minutes(now, end, holiday_set, schedule)
        left_later = trading_minutes(later, end, holiday_set, schedule)
    except Exception:  # noqa: BLE001 - no schedule row: the trading clock is unknown, never guessed
        return None
    if left_now is None or left_later is None or left_now <= 0:
        return None
    return years_now * left_later / left_now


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


# Each session's last snapshot ATM IV. T-1415: the correlated MAX is served by the snapshot store's
# chain_snapshots_symbol_day index (symbol, substr(captured_at, 1, 10), captured_at); keep the substr expression
# exactly as written there, or SQLite stops using the index.
ATM_IV_SQL = ("SELECT substr(s.captured_at,1,10) AS day, AVG(r.iv) FROM chain_snapshots s "
              "JOIN chain_rows r ON r.snapshot_id = s.id AND r.strike = s.atm "
              "WHERE s.symbol = ? AND substr(s.captured_at,1,10) < ? AND r.iv IS NOT NULL AND r.iv > 0 "
              "AND s.captured_at = (SELECT MAX(x.captured_at) FROM chain_snapshots x "
              "WHERE x.symbol = s.symbol AND substr(x.captured_at,1,10) = substr(s.captured_at,1,10)) "
              "GROUP BY day ORDER BY day")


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
            rows = conn.execute(ATM_IV_SQL, (symbol, before_day)).fetchall()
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
              expiry: date, exit_at: datetime, lot: float, cfg: dict, symbol: str | None = None) -> dict:
    """Greeks and the rupee figures for ONE long contract at the technical stop. None when IV/quote is unusable."""
    empty = {"delta": None, "theta_day": None, "risk_per_lot_at_stop": None, "risk_delta_only": None,
             "risk_reprice": None, "exit_slippage_lot": None, "costs_lot": None, "theta_to_exit_rupees": None,
             "theta_to_exit_pct_of_premium": None, "modelled_exit_premium": None,
             "round_trip_cost_points_at_stop": None, "break_even_premium": None}
    years, years_exit = years_between(now, expiry), years_between(exit_at, expiry)
    if not leg["iv_ok"] or not leg["two_sided"] or years <= 0 or lot <= 0:
        return empty
    rate, vol = cfg["model"]["risk_free_rate"], leg["iv_pct"] / 100.0
    delta = bs_delta(spot, strike, years, vol, rate, side)
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    move = abs(entry - stop)
    ask, mid = leg["ask"], leg["mid"]
    risk_delta = abs(delta) * move * lot                       # underlying move x delta (the linear estimate)

    def intrinsic(x: float) -> float:
        return max(0.0, x - strike) if side == "CE" else max(0.0, strike - x)

    def value(x: float, y: float) -> float:
        return bs_price(x, strike, y, vol, rate, side) if y > 0 else intrinsic(x)

    # Reprice at the stop level AT the planned exit time: includes gamma and the time already lost. The larger of the
    # two estimates is used so a fit is never claimed on the optimistic one. Review M4: the exit time is measured on
    # BOTH clocks (calendar and trading-time); the reprice that loses more is used (conservative). IV held at entry.
    years_trading = trading_clock_years_at(now, exit_at, expiry, cfg.get("holidays") or set())
    at_stop = min(value(stop, y) for y in (years_exit, years_trading) if y is not None)
    now_price = bs_price(spot, strike, years, vol, rate, side)
    theta_cal = (now_price - value(spot, years_exit)) * lot
    theta_trd = None if years_trading is None else (now_price - value(spot, years_trading)) * lot
    theta_cost = theta_trd if theta_trd is not None else theta_cal
    risk_reprice = max(0.0, ask - at_stop) * lot
    # T-1614: the one slippage helper (half the quoted spread, at least one tick; a chain leg carries no tick_size)
    per_unit = option_charges.slippage_per_unit(ask, leg["ask"] - leg["bid"], cfg["costs"])
    slippage = None if per_unit is None else per_unit * lot
    costs = round_trip_costs(ask, max(at_stop, 0.0), lot, cfg["costs"], symbol=symbol)   # SENSEX/BANKEX: BSE rate
    break_even = _break_even_premium(ask, lot, cfg["costs"], symbol=symbol)
    base = max(risk_delta, risk_reprice)
    # T-400 (review M3): unknown costs or slippage leave the risk per lot unknown (no row can claim FITS)
    total = None if costs is None or slippage is None else base + costs + slippage
    return {"delta": delta, "theta_day": theta, "risk_delta_only": risk_delta, "risk_reprice": risk_reprice,
            "exit_slippage_lot": slippage, "costs_lot": costs, "risk_per_lot_at_stop": total,
            "theta_to_exit_rupees": theta_cost, "theta_to_exit_rupees_calendar": theta_cal,
            "theta_to_exit_rupees_trading": theta_trd, "modelled_exit_premium": at_stop,
            "round_trip_cost_points_at_stop": (costs / lot) if costs is not None else None,
            "break_even_premium": break_even,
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
    if (direction == "BUY" and stop >= entry_level) or (direction == "SELL" and stop <= entry_level):
        out["reason"] = "STOP_ON_WRONG_SIDE_OF_ENTRY"
        return out

    holiday_set = cfg["holidays"]
    today = now.astimezone(IST).date()
    atm = _num(chain.get("atm_strike"))
    if atm is None:   # T-967: the one ATM rule (an exact midpoint goes to the higher strike; Python round is half-even)
        from market_contracts.strikes import atm_strike
        atm = atm_strike(spot, step)
    by_strike = {float(r["strikePrice"]): r for r in rows if isinstance(r, dict) and _real(r.get("strikePrice"))}
    minutes = int(exit_minutes if exit_minutes is not None else cfg["plan"]["default_exit_minutes"])
    exit_at = now + timedelta(minutes=minutes)
    dte_trading = trading_days_between(today, expiry, holiday_set)
    window_end = min(add_trading_days(today, max(0, hold_trading_days), holiday_set), expiry)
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
        m = _modelled(strike, side, n, spot, entry_level, stop, now, expiry, exit_at, lot, cfg, symbol=symbol)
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
    if bud["effective"] is None:
        out["notes"].append(f"Lots that fit: UNAVAILABLE ({bud['reason']}).")
    if all(r["fit_status"] == "DOES_NOT_FIT" for r in out_rows):
        out["notes"].append("No candidate fits one lot inside the budget at this stop: DOES_NOT_FIT. "
                            "The stop was not tightened; skipping is a valid outcome.")
    if hold_trading_days > 0:
        out["alternatives"] = _debit_spread(by_strike, side, atm, step, lot, spot, entry_level, stop, now, expiry, exit_at, bud, cfg,
                                          dte_trading=dte_trading, symbol=symbol)
    return out


def _debit_spread(by_strike: dict, side: str, atm: float, step: float, lot: float, spot: float, entry: float, stop: float,
                  now: datetime, expiry: date, exit_at: datetime, bud: dict, cfg: dict, dte_trading: int | None = None,
                  symbol: str | None = None) -> list[dict]:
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
    c_long = round_trip_costs(long_leg["ask"], bs_price(stop, atm, years_exit, lv, rate, side), lot, cfg["costs"],
                              symbol=symbol)
    c_short = round_trip_costs(bs_price(stop, short_strike, years_exit, sv, rate, side), short_leg["bid"], lot,
                               cfg["costs"], symbol=symbol)
    if c_long is None or c_short is None:   # T-400 (review M3): unknown costs, unknown risk
        return [{**base, "available": False, "reason": "COSTS_UNAVAILABLE"}]
    costs = c_long + c_short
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


# ── T-400.7 option time facts (design 5.8 / 6, review M4 and should-fixes 5, 9, 10) ────────────────────────────
# T-2100 (owner 28 Oct 2026: "even if I buy monthly expiry the system tells me to exit the trade at 3:15"): THE rule of
# which plans the plan exit time (early_exit.yaml time_stop.last_exit_ist) applies to. Intraday plans only: product MIS
# (Zerodha squares it off the same day), a contract expiring today, or an idea whose horizon is intraday. A carried
# position (NRML / CNC, expiry after today) gets no plan-exit instruction; its card shows days to expiry, the time-decay
# holding cost and the overnight gap note instead. Unknown product or expiry: the reminder stays on (fail closed).
INTRADAY_HORIZONS = frozenset({"INTRADAY", "SAME_DAY"})   # ideas lifecycle INTRADAY; levels SAME_DAY (expiry floor)
CARRY_PRODUCTS = frozenset({"NRML", "CNC"})
GAP_NOTE = "Overnight gap risk: the stop does not protect against a gap"
HOLDING_COST_LABEL = ("approximate: Black-Scholes calendar-day time decay (theta) x lot size at the entry implied "
                      "volatility; changes with IV, price and days left (MODELLED)")


def plan_exit_rule(*, product: str | None, expiry: date | None, today: date, horizon: str | None = None) -> dict:
    """{applies, reason}: does the plan exit time apply to this plan today (T-2100, the one rule)?"""
    prod = str(product or "").strip().upper() or None
    hz = str(horizon or "").strip().upper() or None
    if hz in INTRADAY_HORIZONS:
        return {"applies": True, "reason": f"intraday idea ({hz.replace('_', ' ').lower()})"}
    if prod == "MIS":
        return {"applies": True, "reason": "MIS: an intraday product"}
    if isinstance(expiry, date) and expiry <= today:
        return {"applies": True, "reason": "the contract expires today"}
    if prod in CARRY_PRODUCTS and (isinstance(expiry, date) or prod == "CNC"):
        return {"applies": False, "reason": f"{prod}: a carried position"
                + (f" (expiry {expiry.isoformat()})" if isinstance(expiry, date) else "")
                + "; the plan exit time applies to intraday plans only"}
    return {"applies": True, "reason": "product or expiry unknown: the plan exit reminder stays on"}


def expiry_kind(tradingsymbol: str | None, underlying: str | None = None) -> str | None:
    """WEEKLY or MONTHLY from the contract's own exchange tradingsymbol (Kite convention, market_contracts.kite_names:
    a monthly contract carries the month name, a weekly one the day); None when it does not parse."""
    from market_contracts.kite_names import parse_tradingsymbol
    parsed = parse_tradingsymbol(tradingsymbol or "", underlying) if tradingsymbol else None
    style = (parsed or {}).get("style")
    return style if style in ("WEEKLY", "MONTHLY") else None


def _minutes_until(now: datetime, day: date, at: time | None) -> int | None:
    if at is None:
        return None
    return int(round((datetime.combine(day, at, IST) - now.astimezone(IST)).total_seconds() / 60.0))


def time_facts(*, expiry: date | None, now: datetime, cfg: dict, product: str | None = None,
               strike: float | None = None, side: str | None = None, spot: float | None = None,
               iv_pct: float | None = None, premium: float | None = None, lot: float | None = None,
               one_r: float | None = None, plan_exit: datetime | None = None, schedule=None,
               horizon: str | None = None, tradingsymbol: str | None = None, underlying: str | None = None) -> dict:
    """Facts for one option contract: days to expiry, expiry today, minutes to the plan exit / Zerodha MIS square-off /
    F&O close, and theta to the plan exit (MODELLED, trading-time clock; the calendar-clock figure beside it). Every
    time comes from config (early_exit.yaml time_stop, broker_rules.yaml, session_schedule.yaml). A missing IV or
    leg gives UNAVAILABLE for the Greeks; the times still show. T-927: ``schedule`` (market_schedule.load(), read once
    by a list annotation) replaces the up to eight schedule file reads of one call. T-2100: ``plan_exit_applies`` (the one
    rule, ``plan_exit_rule``); a carried plan has no plan exit and gets ``carry`` (expiry kind, sessions left, holding
    cost per lot per day from theta x lot, the gap note) instead."""
    local = now.astimezone(IST)
    today = local.date()
    holiday_set = cfg.get("holidays") or set()
    out: dict[str, Any] = {"information_only": True, "label": "FACT", "unavailable": {},
                           "dte_calendar": None, "dte_trading": None, "expires_today": None,
                           "plan_exit_at": None, "minutes_to_plan_exit": None, "minutes_to_mis_square_off": None,
                           "mis_square_off_at": None, "mis_applies": None, "mis_note": None,
                           "auto_square_off_charge": None, "minutes_to_fo_close": None, "fo_close_at": None,
                           "theta_per_day_points": None,
                           "theta_per_day_label": "calendar-day Black-Scholes theta (MODELLED)",
                           "theta_to_plan_exit_rupees_per_lot": None, "theta_to_plan_exit_rupees_per_lot_calendar": None,
                           "theta_to_plan_exit_r": None, "theta_to_plan_exit_pct_of_premium": None,
                           "theta_label": "MODELLED estimate: trading-time clock (variance used only in trading minutes); "
                                          "the calendar clock understates intraday decay on multi-day options. IV held "
                                          "at the current value; R-17 (IV clock) UNVERIFIED",
                           "expiry_note": None}
    if isinstance(expiry, date):
        out["dte_calendar"] = (expiry - today).days
        out["dte_trading"] = trading_days_between(today, expiry, holiday_set)
        out["expires_today"] = expiry == today
        if out["expires_today"]:
            out["expiry_note"] = ("EXPIRES TODAY: time value is zero at expiry; holding a bought option to expiry in "
                                  "the money attracts STT on the intrinsic value (costs.yaml stt.exercised_pct_of_intrinsic)")
    else:
        out["unavailable"]["expiry"] = "contract expiry unknown"
    rule = plan_exit_rule(product=product, expiry=expiry if isinstance(expiry, date) else None, today=today,
                          horizon=horizon)
    out["plan_exit_applies"], out["plan_exit_rule"] = rule["applies"], rule["reason"]
    if not rule["applies"] and isinstance(expiry, date):
        kind = expiry_kind(tradingsymbol, underlying)
        out["carry"] = {"expiry": expiry.isoformat(), "expiry_kind": kind, "sessions_left": out["dte_trading"],
                        "holding_cost_rupees_per_lot_day": None, "theta_per_day_points": None,
                        "holding_cost_label": HOLDING_COST_LABEL, "gap_note": GAP_NOTE, "unavailable": {}}
        if kind is None:
            out["carry"]["unavailable"]["expiry_kind"] = "weekly or monthly unknown (the tradingsymbol did not parse)"
    # plan exit (policy, early_exit.yaml time_stop.last_exit_ist) unless the caller gives one; none for a carried plan
    if plan_exit is None and rule["applies"]:
        try:
            last = market_schedule.resolve_time((cfg.get("time_stop") or {}).get("last_exit_ist"), today, schedule)
        except Exception:  # noqa: BLE001
            last = None
        plan_exit = datetime.combine(today, last, IST) if last else None
    if plan_exit is not None:
        out["plan_exit_at"] = plan_exit.astimezone(IST).isoformat(timespec="minutes")
        out["minutes_to_plan_exit"] = int(round((plan_exit - now).total_seconds() / 60.0))
    elif rule["applies"]:
        out["unavailable"]["plan_exit"] = "early_exit.yaml time_stop.last_exit_ist not readable"
    rules = (cfg.get("broker_rules") or {}).get("zerodha") or {}
    special = (schedule or market_schedule.load()).special_session(today)
    try:
        # T-1642: the regular-day times are Zerodha's for regular sessions only; no cited Zerodha notice gives them for
        # a special session (Muhurat Sun 8 Nov 2026), so there the square-off is UNAVAILABLE (fail closed), never guessed
        mis = None if special is not None else market_schedule.resolve_time(
            ((rules.get("mis_square_off_ist") or {}).get("fo")), today, schedule)
    except Exception:  # noqa: BLE001
        mis = None
    prod = str(product or "").upper() or None
    out["mis_applies"] = None if prod is None else prod == "MIS"
    charge = rules.get("auto_square_off_charge") or {}
    if _num(charge.get("rupees_per_order")) is not None:
        out["auto_square_off_charge"] = {"rupees_per_order": charge["rupees_per_order"], "gst_pct": charge.get("gst_pct")}
    if mis is not None:
        out["mis_square_off_at"] = mis.strftime("%H:%M")
        out["minutes_to_mis_square_off"] = _minutes_until(now, today, mis)
        if prod not in (None, "MIS"):
            out["mis_note"] = f"{prod}: not auto squared off by Zerodha; an open position carries overnight (D-001)"
    elif special is not None:
        out["unavailable"]["mis_square_off"] = (f"Zerodha has not published MIS square-off times for {special.name} "
                                                f"({today.isoformat()}); check the broker's notice")
    else:
        out["unavailable"]["mis_square_off"] = "broker_rules.yaml zerodha.mis_square_off_ist.fo not readable"
    try:
        fo_close = (schedule or market_schedule.load()).close_time(today, "FO")
    except Exception:  # noqa: BLE001
        fo_close = None
    if fo_close is not None:
        out["fo_close_at"] = fo_close.strftime("%H:%M")
        out["minutes_to_fo_close"] = _minutes_until(now, today, fo_close)
    else:
        out["unavailable"]["fo_close"] = "session schedule has no F&O close for today"
    # Greeks (MODELLED)
    vol_ok = _num(iv_pct) is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    carry = out.get("carry")
    if not (isinstance(expiry, date) and vol_ok and _num(spot) and _num(strike) and side in ("CE", "PE")
            and _num(lot) and lot > 0):
        out["unavailable"]["theta"] = "IV, spot, strike or lot unavailable: Greeks not computed"
        if carry is not None:
            carry["unavailable"]["holding_cost"] = out["unavailable"]["theta"]
        return out
    years = years_between(now, expiry, schedule)
    if years <= 0:
        out["unavailable"]["theta"] = "contract already past its expiry instant"
        if carry is not None:
            carry["unavailable"]["holding_cost"] = out["unavailable"]["theta"]
        return out
    rate, vol = cfg["model"]["risk_free_rate"], iv_pct / 100.0
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    out["theta_per_day_points"] = round(theta, 2)
    if carry is not None:   # T-2100: what holding one lot one more day costs in time decay (a bought leg loses theta)
        carry["holding_cost_rupees_per_lot_day"] = round(max(0.0, -theta) * lot, 0)
        carry["theta_per_day_points"] = round(theta, 2)
    if plan_exit is None:
        return out
    now_price = bs_price(spot, strike, years, vol, rate, side)

    def value(y: float | None) -> float | None:
        if y is None:
            return None
        if y > 0:
            return bs_price(spot, strike, y, vol, rate, side)
        return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)

    cal = value(years_between(plan_exit, expiry, schedule))
    trd = value(trading_clock_years_at(now, plan_exit, expiry, holiday_set, schedule))
    out["theta_to_plan_exit_rupees_per_lot_calendar"] = round((now_price - cal) * lot, 2)
    shown = trd if trd is not None else cal
    if trd is None:
        out["theta_label"] += "; trading clock unavailable (schedule): calendar clock shown"
    rupees = round((now_price - shown) * lot, 2)
    out["theta_to_plan_exit_rupees_per_lot"] = rupees
    out["theta_to_plan_exit_r"] = round(rupees / one_r, 2) if _num(one_r) and one_r > 0 else None
    base = _num(premium) if _num(premium) else now_price
    out["theta_to_plan_exit_pct_of_premium"] = round(100.0 * rupees / (base * lot), 1) if base else None
    out["model_premium_now"] = round(now_price, 2)
    return out


# ── T-2101 profit steps per lot (owner 28 Oct 2026) ──────────────────────────────────────────────────────────────
PROFIT_STEP_APPROX = "approx., changes with IV and time"


def profit_steps(*, avg: float | None, lot: float | None, ltp: float | None, targets: list | None, costs: dict,
                 cfg: dict, now: datetime, side: str | None = None, option_type: str | None = None,
                 strike: float | None = None, expiry: date | None = None, spot: float | None = None,
                 iv_pct: float | None = None, symbol: str | None = None, exchange: str | None = None,
                 tick: float | None = None, schedule=None) -> dict:
    """For one bought option leg, per lot: the premium at which each profit step is reached (the rule targets T1-T3
    and option_guide.yaml plan.profit_steps_rupees_per_lot, net of the round-trip charges) and the underlying spot that
    would roughly give it. The premium is exact arithmetic (average, lot size, option_charges.round_trip); the
    underlying is a delta approximation (spot + (premium - LTP) / delta, Black-Scholes delta at the entry IV),
    labelled PROFIT_STEP_APPROX. Information only; a sold leg or a missing input is UNAVAILABLE with a reason."""
    out: dict[str, Any] = {"steps": [], "basis": "premium per unit at which ONE lot nets the step after the round-trip "
                           "charges (option_charges.round_trip) from your average; underlying = delta approximation",
                           "underlying_label": PROFIT_STEP_APPROX, "delta": None, "unavailable": {}}
    if str(side or "BUY").upper() != "BUY" or option_type not in ("CE", "PE"):
        out["unavailable"]["steps"] = "profit steps are shown for a bought option leg only"
        return out
    if not (_num(avg) and avg > 0 and _num(lot) and lot > 0):
        out["unavailable"]["steps"] = "average price or lot size unknown"
        return out
    step = tick if _num(tick) and tick > 0 else 0.05   # NSE option tick (the fallback the rule levels use, T-876)
    delta = None
    vol_ok = _num(iv_pct) is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    if isinstance(expiry, date) and vol_ok and _num(spot) and _num(strike) and _num(ltp):
        years = years_between(now, expiry, schedule)
        if years > 0:
            delta = bs_delta(spot, strike, years, iv_pct / 100.0, cfg["model"]["risk_free_rate"], option_type)
    if delta is None or abs(delta) < 0.01:
        out["unavailable"]["underlying"] = "IV, spot, strike, LTP or expiry unavailable (or delta ~0): no underlying level"
        delta = None
    out["delta"] = _round(delta, 3)

    def underlying_at(premium: float) -> float | None:
        return None if delta is None else round(spot + (premium - ltp) / delta, 1)

    def net_at(premium: float) -> float | None:
        charge = round_trip_costs(avg, premium, lot, costs, exchange, symbol)
        return None if charge is None else round((premium - avg) * lot - charge, 2)

    for n, target in enumerate([t for t in (targets or []) if _num(t)][:3]):
        out["steps"].append({"label": f"T{n + 1}", "kind": "TARGET", "premium": round(target, 2),
                             "net_per_lot": net_at(target), "underlying_approx": underlying_at(target)})
    for rupees in (cfg.get("plan") or {}).get("profit_steps_rupees_per_lot") or []:
        if not _num(rupees) or rupees <= 0:
            continue
        exact = premium_for_net(avg, lot, float(rupees), costs, symbol=symbol, exchange=exchange)
        if exact is None:
            out["unavailable"]["costs"] = "costs table unreadable: rupee steps not computed"
            continue
        premium = round(math.ceil(round(exact / step, 6)) * step, 2)   # the first tradable premium at or above it
        out["steps"].append({"label": f"+₹{rupees:,.0f} / lot", "kind": "RUPEES", "rupees_per_lot": rupees,
                             "premium": premium, "net_per_lot": net_at(premium),
                             "underlying_approx": underlying_at(premium)})
    return out
