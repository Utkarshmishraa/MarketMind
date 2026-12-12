"""Computed Insight analytics from recorded Kite snapshots (and the live chain when Kite is open).

Pure calculations plus one loader (`compute`). Nothing here calls Kite or writes anything. A value that cannot be
computed honestly from the data is None with a reason; callers never see a placeholder number. Every definition is
documented below and in docs/OPERATIONS.md; every weight/threshold is a config key (config/insight_signals.yaml) and
UNCALIBRATED. Decision support only: no component recommends or places an order.

Definitions
- PCR (OI)      = sum(PE OI) / sum(CE OI) over ATM +- N strikes.   PCR (volume) = same with traded volume.
- OI change     = OI(now) - OI(window start) per contract. Window start = first recorded snapshot of the session (config).
- Build-up      = per contract over that window: price up & OI up = LONG_BUILDUP; price down & OI up = SHORT_BUILDUP;
                  price down & OI down = LONG_UNWINDING; price up & OI down = SHORT_COVERING (options.buildup).
                  Materiality: a change under the threshold on EITHER axis gives no class (materiality_for: median absolute
                  session change of prior sessions, data-driven; no published threshold exists).
- Directional reading for the UNDERLYING (T-372): only FRESH positions (OI rising) are directional: CE long build-up and
                  PE short build-up (consistent with put writing) bullish; CE short build-up and PE long build-up bearish.
                  Closing positions (short covering / long unwinding) are non-directional. Quadrant labels, NOT observed
                  facts about writers or institutions. The build-up flow is displayed but carries no directional weight.
- Flow (Rs)     = |OI change| x LTP (units x premium), summed per class; PE/CE "writing flow" = the SHORT_BUILDUP class.
- PCR windows   = PE/CE per named window: ATM+-2, +-5, +-10 strikes and all recorded strikes (pcr_windows).
- Writer pressure = (dPE - dCE) / (|dPE| + |dCE|) over ATM +- N: put OI added vs call OI added (assumes additions are writing).
- OI walls      = strike of max PE OI (support label) / max CE OI (resistance label) within the recorded ATM +- 20 window,
                  with the margin to the runner-up and WEAK under walls.weak_margin_pct (config).
- Max pain      = strike minimising the summed intrinsic value of all options at expiry (descriptive; no evidence it
                  attracts price).
- AlphaTrend    = Kivanc Ozbilgic's published TradingView indicator: ATR (SMA of true range) x multiplier trailing line that
                  ratchets under price when RSI >= 50 (MFI when volume exists; indices and these option series use the
                  published "no volume data" RSI mode) and over price otherwise. State = line above/below its value two bars
                  earlier (the indicator's own colour switch). Deviation: the first value is seeded with the band, not with
                  Pine's nz()=0, which would pin a bearish start to zero.
- TrendDir      = tanh((close - EMA) / ATR), -1..+1 (logistic squash of the ATR-normalised distance from the EMA).
- OTT           = Anil Ozeksi's published Optimized Trend Tracker (TradingView): VIDYA moving average (length 2, CMO over 9 bars)
                  with a percent (1.4) trailing stop; state = moving average above/below the OTT line two bars back.
                  Deviation: the VIDYA is seeded with the first price instead of Pine's nz()=0 (a short series would never converge).
- ADX          = Wilder's ADX(14) on the 5-minute bars; velocity = WEAK / MODERATE / STRONG from ADX bands 20 and 25.
- Confluence    = weighted mean of group scores; a group score = 50 + 50 x mean over INDEPENDENT SOURCES of the weighted mean
                  of that source's component votes (+1/0/-1): each source (price trend, OI level, OI change, build-up) counts
                  once. The score is an agreement index, not a probability. The spot's place between the largest-OI strikes
                  and max pain are shown, never voted (T-898: no evidence either moves price, so they carry no direction).
- Change window = since the first recorded snapshot of the same session day (`change_window` label in every payload),
                  never "vs the previous session" (T-898); only the live chain's OI change is vs the previous close.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import yaml

import shared.session
from shared.contracts import engine_bars
from shared.contracts import indicators as MI
from shared.contracts.money import rupee_crore   # T-2976: the one money formatter
from shared.contracts.option_facts import bs_delta, bs_price, norm_cdf   # T-2788: the one Black-Scholes copy
from market_data.options import (DEFAULT_WALL_WEAK_MARGIN_PCT, IST, MAX_PAIN_CAVEAT, MAX_PAIN_DEFINITION, RISK_FREE_RATE,
                                  buildup, wall_summary, years_to_expiry)
from market_data.domain.chain_view import NO_TRADES, NOT_LIVE, near_price_trades, no_direction, traded_pair
# T-898 (audit M4, 17 Oct 2026): the ONE PCR band of Market Insight (service votes and the page's PCR words), with this
# config's path and the inclusive vote, lives in shared.contracts.pcr_band since T-3004 (the ideas Desk reads the same
# band without importing this package). UNCALIBRATED; tests/test_t898_insight_truth.py pins it to lib/labels.js PCR_BAND.
from shared.contracts.pcr_band import CONFIG_PATH, PCR_BAND, vote_band

# T-898: every unsourced cut-off the page prints, named once so the payloads can carry them with the UNCALIBRATED flag.
UNCALIBRATED = "UNCALIBRATED"

# Fallbacks only if the YAML is missing or a key is deleted; the YAML is the documented source. Every cut-off below is
# UNCALIBRATED (no primary source; nothing fitted to outcomes): bias 65/55/45/35, direction 60/40, rule scores 65/55.
DEFAULTS: dict = {
    "analysis_steps": 5, "change_window": "session", "warmup_days": 2, "bar_minutes": 5, "min_snapshots": 2,
    "stale_after_seconds": 120,
    "alphatrend": {"period": 14, "multiplier": 1.0},
    "trend": {"ema_period": 21, "atr_period": 14, "strength_vote": 0.2},
    "confluence_weights": {"positioning": 35, "price_action": 30, "wall_proximity": 15, "straddle_decay": 20},
    "component_weights": {"pcr_oi": 1, "pcr_volume": 1, "writer_pressure": 1, "buildup_flow": 1, "underlying_alphatrend": 1,
                          "underlying_trenddir": 1, "option_trend": 1, "wall_position": 1, "max_pain_gravity": 0.5},
    "votes": {"pcr_bullish_above": PCR_BAND["bullish_above"], "pcr_bearish_below": PCR_BAND["bearish_below"], "balance_threshold": 0.2, "wall_near": 0.25,
              "max_pain_min_steps": 1},
    "strike_component_weights": {"ce_buildup": 1, "pe_buildup": 1, "oi_change_balance": 1, "underlying_alphatrend": 1,
                                 "underlying_trenddir": 1, "option_trend": 1},
    "bias_bands": {"strong_bull": 65, "bull": 55, "bear": 45, "strong_bear": 35},
    "direction_bands": {"bullish_at_least": 60, "bearish_at_most": 40},
    "straddle": {"fast_decay_pct": 5},
    "ott": {"period": 2, "percent": 1.4, "min_bars": 12},
    "adx": {"period": 14, "moderate_at": 20, "strong_at": 25},
    "atm_signals": {"steps": 2, "buy_score_min": 65, "sell_score_min": 55, "writer_ratio": 1.15},
    "history": {"timeline_minutes": 5, "default_range": 5, "intervals": [1, 3, 5, 15]},
    "regime": {"buyer_min_certainty_pct": 50, "buyer_max_decay_pct": 2},   # key name kept for the config file; it is an agreement index, not a certainty
    "buildup_materiality": {"mode": "median_abs_change", "lookback_sessions": 5, "min_price_change_pct": 0.0, "min_oi_change_pct": 0.0},
    "walls": {"weak_margin_pct": DEFAULT_WALL_WEAK_MARGIN_PCT},
    "seller": {"wing_steps": 2, "short_min_otm_steps": 2, "target_decay_pct": 70, "stop_credit_multiple": 1.0},
    "buyer": {"target1_pct": 50, "target2_pct": 120, "stop_pct": 30},
}
GROUPS = {"positioning": ("pcr_oi", "pcr_volume", "writer_pressure", "buildup_flow"),
          "price_action": ("underlying_alphatrend", "underlying_trenddir", "option_trend"),
          "wall_proximity": ("wall_position", "max_pain_gravity")}
# (side, build-up) -> direction for the underlying, and the plain-language reading.
# T-372: wording says "consistent with": the quadrant (price vs OI change) does not observe who bought or wrote.
# T-372 (D-001): under the standard quadrant the direction is always the sign of the PREMIUM change, so a vote equal to it
# only restates price. Only FRESH positions (OI rising) keep a directional reading; closing positions (OI falling: short
# covering / long unwinding) are non-directional (0): positions were closed, no new conviction arrived.
READING = {
    ("CE", "LONG_BUILDUP"): (1, "Consistent with call buying"), ("CE", "SHORT_BUILDUP"): (-1, "Consistent with call writing"),
    ("CE", "SHORT_COVERING"): (0, "Consistent with call short covering (closing positions; non-directional)"),
    ("CE", "LONG_UNWINDING"): (0, "Consistent with call long unwinding (closing positions; non-directional)"),
    ("PE", "LONG_BUILDUP"): (-1, "Consistent with put buying"), ("PE", "SHORT_BUILDUP"): (1, "Consistent with put writing"),
    ("PE", "SHORT_COVERING"): (0, "Consistent with put short covering (closing positions; non-directional)"),
    ("PE", "LONG_UNWINDING"): (0, "Consistent with put long unwinding (closing positions; non-directional)"),
}
# T-372 (D-001/D-007): each INDEPENDENT information source counts once inside a group. Components reading the same series
# (three price-trend indicators) are ONE source; OI levels, OI changes, build-up classes are others.
SOURCE_OF = {"pcr_oi": "oi_level", "pcr_volume": "oi_level", "wall_position": "oi_level", "max_pain_gravity": "oi_level",
             "writer_pressure": "oi_change", "buildup_flow": "oi_change", "oi_change_balance": "oi_change",
             "ce_buildup": "buildup", "pe_buildup": "buildup",
             "underlying_alphatrend": "price", "underlying_trenddir": "price", "option_trend": "price"}
PCR_WINDOWS = ((2, "ATM+-2"), (5, "ATM+-5"), (10, "ATM+-10"))


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_config(path: Path | None = None) -> dict:
    try:
        loaded = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        loaded = {}
    return _merge(DEFAULTS, loaded)


# ── indicators ───────────────────────────────────────────────────────────────────────────────────────────────
@lru_cache(maxsize=8192)
def _bucket(at: datetime, minutes: int) -> datetime:
    """T-4178 (live 9 Dec 2026: signals/decision/BANKEX 0.7 s in the morning, 1.7 s by the afternoon): one model builds
    its underlying and ten option series from the SAME snapshot minutes, so each minute's bucket was worked out eleven
    times on every build. The grid owner's answer for one instant never changes, so it is asked once."""
    return engine_bars.bucket_open(at, minutes, engine_bars.CLOCK)


def make_bars(points, minutes: int) -> list[list[float]]:
    """[(datetime, value)] -> [[open, high, low, close]] per `minutes` bucket (per day). Values are the per-minute
    snapshot samples, so a bar's high/low are the extremes of those samples, not of every tick. T-3248: the bucket is the
    one grid owner's (engine_bars.bucket_open on the IST clock, CLOCK: the stamps are IST); the samples fold by run-length
    in the order given (a sample that goes back to an earlier bucket starts a new bar), as before."""
    bars, key = [], None
    for at, v in points:
        if v is None:
            continue
        k = _bucket(at, minutes)
        if k != key:
            bars.append([v, v, v, v])
            key = k
        else:
            b = bars[-1]
            b[1], b[2], b[3] = max(b[1], v), min(b[2], v), v
    return bars


def atr_series(bars, n: int) -> list:
    """Average true range as the simple moving average of true range (the AlphaTrend source's ta.sma(ta.tr)): the shared
    SMA of the shared true range (T-4122: its own copy of both deleted; bit for bit the same values)."""
    return MI.sma(MI.true_range([b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars]), n)


def alphatrend_line(bars, period: int = 14, mult: float = 1.0) -> list:
    # T-2494 / T-2495: Wilder RSI from the one shared module (the local rsi_series / ema_series copies are deleted);
    # the ATR stays the SMA of true range above, which is AlphaTrend's own definition
    atr, rsi = atr_series(bars, period), MI.rsi([b[3] for b in bars], period)
    line, prev = [None] * len(bars), None
    for i, (_, h, l, _c) in enumerate(bars):
        if atr[i] is None or rsi[i] is None:
            continue
        up, down = l - atr[i] * mult, h + atr[i] * mult
        if rsi[i] >= 50:
            v = prev if prev is not None and up < prev else up
        else:
            v = prev if prev is not None and down > prev else down
        line[i], prev = v, v
    return line


def alphatrend(bars, period: int = 14, mult: float = 1.0) -> dict:
    """{state, value, close, position, bars} for the last bar; state None when fewer than period + 3 bars exist."""
    need = period + 3
    if len(bars) < need:
        return {"state": None, "bars": len(bars), "needed": need}
    line = alphatrend_line(bars, period, mult)
    state = None
    for i in range(2, len(line)):
        if line[i] is not None and line[i - 2] is not None:
            if line[i] > line[i - 2]:
                state = "BULLISH"
            elif line[i] < line[i - 2]:
                state = "BEARISH"
    close = bars[-1][3]
    return {"state": state or "NEUTRAL", "value": line[-1], "close": close,
            "position": "ABOVE" if close > line[-1] else "BELOW" if close < line[-1] else "AT", "bars": len(bars)}


def ott_series(values, period: int = 2, percent: float = 1.4) -> dict:
    """Optimized Trend Tracker. Returns {"mavg": [...], "ott": [...]} (same length as values)."""
    n = len(values)
    mavg, ott, long_prev, short_prev, direction = [], [], None, None, 1
    alpha = 2.0 / (period + 1)
    ups = [0.0] + [max(values[i] - values[i - 1], 0.0) for i in range(1, n)]
    dns = [0.0] + [max(values[i - 1] - values[i], 0.0) for i in range(1, n)]
    for i in range(n):
        ud, dd = sum(ups[max(0, i - 8):i + 1]), sum(dns[max(0, i - 8):i + 1])
        cmo = abs((ud - dd) / (ud + dd)) if ud + dd else 0.0
        prev = mavg[-1] if mavg else values[0]
        mavg.append(alpha * cmo * values[i] + (1 - alpha * cmo) * prev)
        m = mavg[-1]
        fark = m * percent * 0.01
        long_stop, short_stop = m - fark, m + fark
        lp = long_stop if long_prev is None else long_prev
        sp = short_stop if short_prev is None else short_prev
        if m > lp:
            long_stop = max(long_stop, lp)
        if m < sp:
            short_stop = min(short_stop, sp)
        if direction == -1 and m > sp:
            direction = 1
        elif direction == 1 and m < lp:
            direction = -1
        mt = long_stop if direction == 1 else short_stop
        ott.append(mt * (200 + percent) / 200 if m > mt else mt * (200 - percent) / 200)
        long_prev, short_prev = long_stop, short_stop
    return {"mavg": mavg, "ott": ott}


def ott_state(values, period: int = 2, percent: float = 1.4, min_bars: int = 12) -> dict:
    """{state, above, distance, mavg, ott, bars}: moving average vs the OTT line two bars back (the indicator's signal rule)."""
    if len(values) < max(min_bars, 4):
        return {"state": None, "above": None, "distance": None, "bars": len(values), "needed": max(min_bars, 4)}
    r = ott_series(values, period, percent)
    m, line = r["mavg"][-1], r["ott"][-3]
    return {"state": "BULLISH" if m > line else "BEARISH" if m < line else "NEUTRAL", "above": m > line,
            "distance": round(m - line, 2), "mavg": m, "ott": line, "bars": len(values)}


def trend_strength(bars, ema_n: int = 21, atr_n: int = 14) -> dict:
    """tanh of the close's distance from its EMA in ATRs. T-880 (audit 16 Oct): the ATR is Wilder's (the one shared
    implementation, shared/contracts/indicators.py atr), the industry definition; the SMA-of-true-range ATR above is
    AlphaTrend's own and stays with AlphaTrend only."""
    need = max(ema_n, atr_n)
    if len(bars) < need:
        return {"strength": None, "bars": len(bars), "needed": need}
    ema = MI.ema([b[3] for b in bars], ema_n)[-1]
    atr = MI.atr([b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars], atr_n)[-1]
    dist = bars[-1][3] - ema
    if not atr:
        return {"strength": 0.0 if dist == 0 else None, "bars": len(bars), "needed": need}
    return {"strength": round(math.tanh(dist / atr), 3), "bars": len(bars), "needed": need}


# ── option-chain measures ────────────────────────────────────────────────────────────────────────────────────
def max_pain_strike(rows: dict):
    """rows: {strike: {"CE": {...oi}, "PE": {...oi}}}. Strike minimising writers' total intrinsic payout; needs OI both sides."""
    use = [(k, v["CE"]["oi"], v["PE"]["oi"]) for k, v in rows.items()
           if v.get("CE", {}).get("oi") is not None and v.get("PE", {}).get("oi") is not None]
    if not use:
        return None
    return min((k for k, _, _ in use), key=lambda x: (sum(ce * max(0.0, x - s) + pe * max(0.0, s - x) for s, ce, pe in use), x))


def walls(rows: dict, weak_margin_pct: float = DEFAULT_WALL_WEAK_MARGIN_PCT) -> dict:
    """OI walls with the margin to the runner-up (T-372 D-006); WEAK when the margin is under `weak_margin_pct`."""
    ce = [(v["CE"]["oi"], k) for k, v in rows.items() if v.get("CE", {}).get("oi")]
    pe = [(v["PE"]["oi"], k) for k, v in rows.items() if v.get("PE", {}).get("oi")]
    return wall_summary(pe, ce, float(weak_margin_pct))


def pcr_windows(rows: dict, atm, step) -> dict:
    """PCR per NAMED window (T-372 D-005): ATM+-2, +-5, +-10 strikes and every recorded strike. {name: {oi, volume, strikes, window}}."""
    out = {}
    for n, name in PCR_WINDOWS + ((None, "ALL_RECORDED"),):
        keep = [v for k, v in rows.items() if n is None or (atm is not None and step and abs(k - atm) <= n * step + 1e-9)]
        ce, pe = _sum(v.get("CE", {}).get("oi") for v in keep), _sum(v.get("PE", {}).get("oi") for v in keep)
        cv, pv = _sum(v.get("CE", {}).get("volume") for v in keep), _sum(v.get("PE", {}).get("volume") for v in keep)
        out[name] = {"oi": _ratio(pe, ce), "volume": _ratio(pv, cv), "strikes": len(keep),
                     "window": "all recorded strikes (the stored ATM+-20 window)" if n is None else f"{name} strikes"}
    return out


def _median(values):
    s = sorted(values)
    if not s:
        return None
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def materiality_for(store, symbol: str, cfg: dict, exclude_day: str | None = None) -> dict:
    """Build-up materiality thresholds (T-372 D-002), in percent, for BOTH axes (price and OI).

    No published source gives a materiality threshold for the build-up quadrant (Zerodha Varsity and NSE only publish the
    four-way table), so the default is DATA-DRIVEN: the median absolute session change (first to last snapshot) of the
    contracts in ATM +- analysis_steps over the last `lookback_sessions` recorded sessions, then the median across sessions.
    A configured floor (min_*_change_pct) is a minimum under it. No prior session recorded: the fixed floors, labelled."""
    m = cfg.get("buildup_materiality") or {}
    floor_p, floor_o = float(m.get("min_price_change_pct") or 0.0), float(m.get("min_oi_change_pct") or 0.0)
    fixed = {"mode": "fixed", "min_price_change_pct": floor_p, "min_oi_change_pct": floor_o, "sessions": 0,
             "source": "fixed floors from config buildup_materiality (no published threshold; 0 = sign-only quadrant)"}
    if m.get("mode") != "median_abs_change":
        return fixed
    look = max(1, int(m.get("lookback_sessions") or 5))
    n = int(cfg["analysis_steps"])
    price_meds, oi_meds = [], []
    for day in [d for d in store.recorded_days(symbol, look + 2) if d != exclude_day][:look]:
        heads = [h for h in store.chain_headers(symbol, [day]) if h["spot"] and h["expiry"]]
        front = front_expiry(heads)                     # T-3980: the front series, not the newest row's
        heads = [h for h in heads if h["expiry"] == front]
        if len(heads) < 2:
            continue
        rows = store.chain_rows(symbol, ids=[heads[0]["id"], heads[-1]["id"]])
        first, last = rows.get(heads[0]["id"], {}), rows.get(heads[-1]["id"], {})
        step, atm = _step(last), heads[-1]["atm"]
        if not step or atm is None:
            continue
        dp, do = [], []
        for k, v in last.items():
            if abs(k - atm) > n * step + 1e-9:
                continue
            for side in ("CE", "PE"):
                a, b = (first.get(k) or {}).get(side) or {}, v.get(side) or {}
                if a.get("ltp") and b.get("ltp") is not None:
                    dp.append(abs(b["ltp"] - a["ltp"]) / a["ltp"] * 100)
                if a.get("oi") and b.get("oi") is not None:
                    do.append(abs(b["oi"] - a["oi"]) / a["oi"] * 100)
        if dp and do:
            price_meds.append(_median(dp))
            oi_meds.append(_median(do))
    if not price_meds:
        return {**fixed, "source": "no prior recorded session to measure from: " + fixed["source"]}
    return {"mode": "median_abs_change", "sessions": len(price_meds),
            "min_price_change_pct": round(max(_median(price_meds), floor_p), 2),
            "min_oi_change_pct": round(max(_median(oi_meds), floor_o), 2),
            "source": f"data-driven: median absolute session change over {len(price_meds)} prior recorded session(s) "
                      "(no published materiality threshold exists; the Varsity/NSE table is sign-only)"}


def _sum(values):
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


def _ratio(num, den):
    return round(num / den, 3) if num is not None and den else None


def side_change(first: dict | None, last: dict | None, materiality: dict | None = None) -> dict:
    """Window change for one contract. All None when either end is missing; build-up None when a change is exactly 0
    or below the optional materiality thresholds (config buildup_materiality; default sign-only)."""
    last = last or {}
    ltp, oi = last.get("ltp"), last.get("oi")
    out = {"ltp": ltp, "oi": oi, "volume": last.get("volume"), "iv": last.get("iv"), "bid": last.get("bid"),
           "ask": last.get("ask"), "price_chg": None, "price_pct": None, "oi_chg": None, "buildup": None}
    f_ltp, f_oi = (first or {}).get("ltp"), (first or {}).get("oi")
    if ltp is not None and f_ltp:
        out["price_chg"], out["price_pct"] = round(ltp - f_ltp, 2), round((ltp - f_ltp) / f_ltp * 100, 2)
    if oi is not None and f_oi is not None:
        out["oi_chg"] = int(oi - f_oi)
    oi_pct = None if out["oi_chg"] is None or not f_oi else out["oi_chg"] / f_oi * 100
    m = materiality or {}
    out["buildup"] = buildup(out["price_chg"], out["oi_chg"], out["price_pct"], oi_pct,
                             float(m.get("min_price_change_pct") or 0.0), float(m.get("min_oi_change_pct") or 0.0))
    return out


def balance(a, b):
    """(a - b) / (|a| + |b|) in -1..1, None when either is missing or both are 0."""
    if a is None or b is None or (abs(a) + abs(b)) == 0:
        return None
    return (a - b) / (abs(a) + abs(b))


def _comp(cid, group, label, value, vote, detail, status="OK", reason=None, directional=True):
    """`directional=False`: shown with its value but carries NO weight in the directional score (T-372 D-001)."""
    return {"id": cid, "group": group, "label": label, "value": value, "vote": vote, "detail": detail,
            "status": status if vote is not None else "INSUFFICIENT_DATA", "reason": reason, "weight_pct": None,
            "contribution_pct": None, "source": SOURCE_OF.get(cid, cid), "directional": directional}


def by_source(comps: list[dict], weights: dict) -> dict:
    """{source: (components, weight sum, weighted mean vote)}: each independent source is ONE vote (T-372 D-001/D-007)."""
    groups: dict = {}
    for c in comps:
        if c["vote"] is not None and c.get("directional", True):
            groups.setdefault(c.get("source") or c["id"], []).append(c)
    out = {}
    for s, cs in groups.items():
        wsum = sum(weights.get(c["id"], 1) for c in cs)
        if wsum:
            out[s] = (cs, wsum, sum(weights.get(c["id"], 1) * c["vote"] for c in cs) / wsum)
    return out


def combine(components: list[dict], cfg: dict) -> dict:
    """Group scores, directional score and effective weights. Missing components drop out and the rest re-weight.
    Inside a group every independent SOURCE counts once (its components are averaged first), so three price-trend
    indicators are one vote, not three. Non-directional components carry no weight."""
    gw, cw = cfg["confluence_weights"], cfg["component_weights"]
    groups, avail = {}, {}
    for c in components:
        if not c.get("directional", True):
            c["weight_pct"] = c["contribution_pct"] = None
    for g in GROUPS:
        srcs = by_source([c for c in components if c["group"] == g], cw)
        groups[g] = round(50 + 50 * sum(v[2] for v in srcs.values()) / len(srcs), 1) if srcs else None
        if groups[g] is not None:
            avail[g] = srcs
    total_w = sum(gw.get(g, 0) for g in avail)
    score = None
    if total_w:
        score = round(sum(gw.get(g, 0) * groups[g] for g in avail) / total_w, 1)
        for g, srcs in avail.items():
            for cs, wsum, _mean in srcs.values():
                for c in cs:
                    c["weight_pct"] = round(gw.get(g, 0) / total_w / len(srcs) * cw.get(c["id"], 1) / wsum * 100, 1)
                    c["contribution_pct"] = round(c["weight_pct"] * c["vote"], 1)
    return {"groups": groups, "score": score}


def coverage(components: list[dict]) -> dict:
    """T-3980 (live 17 Nov 2026: BANKEX 'STRONG BULLISH 100/100' from price trend alone, 5 of 9 parts unread): how much of
    the read was there. `missing_groups`: directional groups with no vote at all, so the combined score is one group's
    reading, not an agreement of several; `directional_missing`: directional components without a vote."""
    directional = [c for c in components if c.get("directional", True)]
    missing_groups = sorted({c["group"] for c in directional} - {c["group"] for c in directional if c["vote"] is not None})
    return {"read": sum(1 for c in components if c["vote"] is not None), "total": len(components),
            "directional_missing": sum(1 for c in directional if c["vote"] is None), "missing_groups": missing_groups}


def no_word(model: dict, k: float | None = None) -> dict | None:
    """T-3980 / T-3981: {"word", "reason"} when this read (``k`` None) or this strike's row may not say a direction,
    else None (fail closed). The read: a chain that is not live in session, or that did not trade near the price
    (the model's ``no_direction``). A strike's row: every row of a chain that is not live; else only a strike whose
    own call or put has no trades today or no open positions (the other strikes of a traded chain keep their words)."""
    silent = model.get("no_direction")
    if k is None or (silent and silent["word"] == NOT_LIVE):
        return silent
    row = model["_last"].rows.get(k) or {}
    ce, pe = row.get("CE") or {}, row.get("PE") or {}
    if traded_pair(ce.get("oi"), ce.get("volume"), pe.get("oi"), pe.get("volume")):
        return None
    return {"word": NO_TRADES, "reason": f"No trades at {k:g}: its call or put has no trades today or no open positions"}


def front_expiry(heads: list[dict]) -> str | None:
    """T-3980: the nearest unexpired expiry of the latest recorded day. The recorder stores the two nearest expiries every
    minute (snapshots.record_once), the next one saved after the front one, so the newest header is the NEXT expiry's:
    a read that took heads[-1] served BANKEX's 31 Dec series under 'nearest expiry' (26 Nov) whenever the live chain
    was stale. Same rule as SnapshotStore.timeline's default (the day's earliest recorded expiry)."""
    if not heads:
        return None
    day = heads[-1]["at"][:10]
    todays = sorted({h["expiry"] for h in heads if h["at"][:10] == day and h["expiry"]})
    live = [e for e in todays if str(e)[:10] >= day]
    return (live or todays or [None])[0]


def bias_label(score, bands: dict) -> tuple[str, str]:
    if score is None:
        return "INSUFFICIENT_DATA", "badge-neutral"
    if score >= bands["strong_bull"]:
        return "STRONG BULLISH", "badge-bull"
    if score >= bands["bull"]:
        return "BULLISH", "badge-bull"
    if score <= bands["strong_bear"]:
        return "STRONG BEARISH", "badge-bear"
    if score <= bands["bear"]:
        return "BEARISH", "badge-bear"
    return "NEUTRAL", "badge-neutral"


def pop_between(spot, low, high, iv_pct, years, rate=None):
    """Risk-neutral (zero-edge) lognormal probability that the underlying finishes between two prices.
    T-898 (audit M33): the rate is the one dated rate IV is solved at (market_rates.risk_free_rate(), via options); it was
    a hard-coded 0.065 while IV used 0.052, so one card mixed two rates."""
    rate = RISK_FREE_RATE if rate is None else rate
    if not all(isinstance(v, (int, float)) and v > 0 for v in (spot, low, high, iv_pct, years)) or low >= high:
        return None
    sig = iv_pct / 100.0 * math.sqrt(years)

    def above(x):
        return norm_cdf((math.log(spot / x) + (rate - (iv_pct / 100.0) ** 2 / 2) * years) / sig)
    return max(0.0, min(1.0, above(low) - above(high)))


def delta_of(spot, strike, years, iv_pct, call: bool, rate=None):
    """Black-Scholes delta on spot, no dividend yield, at the same dated rate as IV (T-898, audit M33)."""
    rate = RISK_FREE_RATE if rate is None else rate
    if not all(isinstance(v, (int, float)) and v > 0 for v in (spot, strike, years, iv_pct)):
        return None
    return bs_delta(spot, strike, years, iv_pct / 100.0, rate, "CE" if call else "PE")


def theta_per_day(spot, strike, years, iv_pct, call: bool):
    """Model premium decay over one calendar day (Black-Scholes, per unit), >= 0 for a long option."""
    if not all(isinstance(v, (int, float)) and v > 0 for v in (spot, strike, years, iv_pct)):
        return None
    later = max(years - 1 / 365.0, 1 / (365.0 * 24 * 60))
    side, vol = ("CE" if call else "PE"), iv_pct / 100.0
    return bs_price(spot, strike, years, vol, RISK_FREE_RATE, side) - bs_price(spot, strike, later, vol, RISK_FREE_RATE, side)


# ── formatting helpers the UI components print verbatim ───────────────────────────────────────────────────────
def fmt_qty(n, signed=False) -> str:
    if n is None:
        return "n/a"
    sign = ("+" if n > 0 else "-" if n < 0 else "") if signed else ("-" if n < 0 else "")
    a = abs(n)
    for div, unit in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if a >= div:
            return f"{sign}{a / div:.2f}{unit}"
    return f"{sign}{a:.0f}"


# ── snapshots ────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Snap:
    at: datetime
    spot: float | None
    atm: float | None
    expiry: str | None
    source: str
    rows: dict            # {strike: {"CE": {ltp, oi, oi_chg, volume, iv, bid, ask}, "PE": {...}}}
    id: int | None = None


def snap_from_chain(chain: dict) -> Snap:
    """A live /option-chain payload (market_data.chain) as a Snap."""
    rows = {}
    for r in chain.get("strikes", []):
        rows[r["strikePrice"]] = {side: {"ltp": r[side]["lastPrice"], "oi": r[side]["openInterest"],
                                         "oi_chg": r[side]["changeinOpenInterest"], "volume": r[side]["totalTradedVolume"],
                                         "iv": r[side]["impliedVolatility"], "bid": r[side]["bidprice"],
                                         "ask": r[side]["askPrice"]} for side in ("CE", "PE")}
    return Snap(datetime.fromisoformat(chain["timestamp"]), chain.get("spot_price"), chain.get("atm_strike"),
                chain.get("expiry"), chain.get("source", "KITE_LIVE"), rows)


def _step(strikes) -> float | None:
    s = sorted(strikes)
    gaps = [round(b - a, 4) for a, b in zip(s, s[1:]) if b > a]
    return max(set(gaps), key=gaps.count) if gaps else None


CHANGE_BASIS = "OI and price change since the first recorded snapshot of the same session day (same expiry); not vs the previous session"


def change_window_label(first_at: datetime | None, window, now: datetime | None = None) -> str:
    """T-898 (audit M18): the words for what OI / price changes and build-up classes are measured against. The window is
    the first recorded snapshot of the SAME day (config change_window: session), or the last N minutes; never the previous
    session. "today" only when that day is the reader's IST date, else the date is named."""
    if first_at is None:
        return "no same-day baseline yet (needs >= 2 recorded snapshots of the session)"
    at = first_at.astimezone(IST)
    day = "today" if now is not None and at.date() == now.astimezone(IST).date() else f"on {at:%d %b}"
    since = f"since {at:%H:%M} {day}"
    return since if window == "session" else f"over the last {window} min ({since})"


def _insufficient(symbol, reason, **meta) -> dict:
    return {"symbol": symbol, "status": "INSUFFICIENT_DATA", "reason": reason, "snapshots_used": 0, **meta}



def compute(store, symbol: str, cfg: dict, *, live: Snap | None = None, now: datetime | None = None,
            lot_size: int | None = None, lot_source: str | None = None, show_steps: int = 2,
            fallback_step: float | None = None, chain_label: dict | None = None) -> dict:
    """The model all three endpoints format. `live` (Kite open) replaces the newest recorded snapshot when it is newer.
    ``chain_label`` (in session): the served chain's own {"source", "freshness"} (chain.label_chain), so the model's
    freshness answer is the chain's, never a second opinion (T-3999 / T-3980)."""
    from market_data.chain import market_session
    now = (now or datetime.now(IST)).astimezone(IST)
    symbol = symbol.upper()
    days = store.recorded_days(symbol, 1 + int(cfg["warmup_days"]))
    if not days and live is None:
        return _insufficient(symbol, f"no recorded snapshots for {symbol} (the recorder stores "
                                     "INSIGHT_SNAPSHOT_SYMBOLS only) and Kite is not open for a live chain", step=fallback_step)
    heads = store.chain_headers(symbol, days)
    heads = [h for h in heads if h["spot"] and h["expiry"]]
    front = front_expiry(heads)
    last_head = next((h for h in reversed(heads) if h["expiry"] == front), None)
    last_at = datetime.fromisoformat(last_head["at"]) if last_head else None
    if live is not None and (last_at is None or live.at > last_at):
        last = live
        used_live = True
    elif last_head:
        rows = store.chain_rows(symbol, ids=[last_head["id"]]).get(last_head["id"], {})
        last = Snap(last_at, last_head["spot"], last_head["atm"], last_head["expiry"], last_head["source"], rows, last_head["id"])
        used_live = False
    else:
        return _insufficient(symbol, "recorded snapshots carry no spot/expiry")
    if not last.expiry:
        return _insufficient(symbol, "latest snapshot carries no expiry: the option series cannot be identified",
                             snapshot_last=last.at.isoformat())
    if not last.spot:
        return _insufficient(symbol, "latest snapshot carries no spot price", snapshot_last=last.at.isoformat())

    session_day = last.at.date().isoformat()
    same_exp = [h for h in heads if h["expiry"] == last.expiry]
    today_heads = [h for h in same_exp if h["at"][:10] == session_day and datetime.fromisoformat(h["at"]) < last.at]
    window = cfg["change_window"]
    if window != "session" and today_heads:
        cutoff = last.at - timedelta(minutes=float(window))
        inside = [h for h in today_heads if datetime.fromisoformat(h["at"]) >= cutoff]
        today_heads = inside or today_heads[-1:]
    first = None
    if len(today_heads) + 1 >= int(cfg["min_snapshots"]) and today_heads:
        fh = today_heads[0]
        first = Snap(datetime.fromisoformat(fh["at"]), fh["spot"], fh["atm"], fh["expiry"], fh["source"],
                     store.chain_rows(symbol, ids=[fh["id"]]).get(fh["id"], {}), fh["id"])

    step = _step(last.rows) or None
    atm = last.atm if last.atm is not None else (min(last.rows, key=lambda k: abs(k - last.spot)) if last.rows else None)
    meta = {"symbol": symbol, "snapshot_last": last.at.isoformat(), "snapshot_first": first.at.isoformat() if first else None,
            "session_day": session_day, "expiry": last.expiry, "spot": last.spot, "atm": atm, "step": step,
            "used_live_chain": used_live, "change_basis": CHANGE_BASIS,
            "change_window": change_window_label(first.at if first else None, window, now)}
    if not last.rows or step is None or atm is None:
        return _insufficient(symbol, "latest snapshot has no option rows or only one strike",
                             **{k: v for k, v in meta.items() if k != "symbol"})

    # source label (G3 item 3, as label_chain): CLOSED only in a quiet spell (shared.session.quiet_since, the one
    # quiet-market rule); LIVE while the F&O session is open and the snapshot is fresh; otherwise STALE (before: an old
    # snapshot in session, or the pre-open, said "Kite is closed").
    age = (now - last.at).total_seconds()
    fresh = age <= float(cfg["stale_after_seconds"])
    if shared.session.quiet_since(now) is not None:
        source = "KITE_CLOSED"
        note = f"Kite is closed: computed from the last recorded session ({session_day}, last snapshot {last.at:%H:%M})"
    elif not market_session(now)["is_market_open"] or not fresh:
        source = "KITE_STALE"
        note = (f"Not live: the last recorded snapshot ({last.at:%H:%M}) is {age:.0f} s old "
                f"(limit {float(cfg['stale_after_seconds']):.0f} s)")
    # T-3980 / T-3999 (live 19 Nov 2026, BANKEX 09:23: this read said 'Live' beside a chain that said 'Not live'): the
    # label judged only how recently the snapshot was RECORDED. The recorder stores a stale chain every minute too, so
    # a fresh snapshot of a KITE_STALE chain read as live. Live now needs the chain itself to be live: the served
    # chain's own label when the caller passes it, and the label the snapshot was recorded with.
    elif chain_label is not None and chain_label.get("source") != "KITE_LIVE":
        source = "KITE_STALE"
        note = f"Not live: {(chain_label.get('freshness') or {}).get('reason') or 'the option chain is not live'}"
    elif not used_live and last.source != "KITE_LIVE":
        source = "KITE_STALE"
        note = (f"Not live: the last recorded snapshot ({last.at:%H:%M}) was taken from a chain that was not live "
                f"({last.source})")
    else:
        source, note = "KITE_LIVE", None
    n_used = len(today_heads) + 1 if first else 1
    # the one freshness block: the chain's own when it was read; else what this model can say of its snapshot
    freshness = (chain_label or {}).get("freshness") or {
        "band_steps": None, "band_rows": None, "band_age_seconds": None, "snapshot_age_seconds": round(age, 1),
        "max_age_seconds": float(cfg["stale_after_seconds"]), "judged_at": now.isoformat(),
        "reason": note if source == "KITE_STALE" else "market closed" if source == "KITE_CLOSED" else None}
    near_price = near_price_trades([(k, (v.get("CE") or {}).get("oi"), (v.get("CE") or {}).get("volume"),
                                     (v.get("PE") or {}).get("oi"), (v.get("PE") or {}).get("volume"))
                                    for k, v in last.rows.items()], atm, step,
                                   closed=not market_session(now)["is_market_open"])
    meta.update({"source": source, "note": note, "data_age_seconds": round((now - last.at).total_seconds()),
                 "freshness": freshness, "near_price": near_price,
                 "no_direction": no_direction(source, near_price, (note or "").removeprefix("Not live: ") or None)})

    n = int(cfg["analysis_steps"])
    near = {k: v for k, v in last.rows.items() if abs(k - atm) <= n * step + 1e-9}
    first_rows = (first.rows if first else {})
    mat = materiality_for(store, symbol, cfg, exclude_day=session_day)
    ch = {k: {s: side_change(first_rows.get(k, {}).get(s) if first else None, v.get(s), mat) for s in ("CE", "PE")}
          for k, v in last.rows.items()}
    has_hist = first is not None

    # bars (underlying + options on the same contract identity: same expiry)
    bar_min = int(cfg["bar_minutes"])
    spot_pts = [(datetime.fromisoformat(h["at"]), h["spot"]) for h in same_exp]
    if all(p[0] != last.at for p in spot_pts):
        spot_pts.append((last.at, last.spot))
    spot_bars = make_bars(spot_pts, bar_min)
    at_cfg, tr_cfg = cfg["alphatrend"], cfg["trend"]
    u_at = alphatrend(spot_bars, int(at_cfg["period"]), float(at_cfg["multiplier"]))
    u_tr = trend_strength(spot_bars, int(tr_cfg["ema_period"]), int(tr_cfg["atr_period"]))

    show = max(1, min(int(show_steps), 10))
    series_strikes = sorted({k for k in last.rows if abs(k - atm) <= max(show, 1) * step + 1e-9})
    opt_state: dict = {}
    opt_bars: dict = {}
    if series_strikes:
        lo, hi = min(series_strikes), max(series_strikes)
        by_id = store.chain_rows(symbol, days=days, expiry=last.expiry, strikes=(lo, hi), prices_only=True)
        id_at = {h["id"]: datetime.fromisoformat(h["at"]) for h in same_exp}
        order = sorted(by_id, key=lambda i: id_at.get(i, last.at))
        for k in series_strikes:
            for side in ("CE", "PE"):
                pts = [(id_at[i], by_id[i].get(k, {}).get(side, {}).get("ltp")) for i in order if i in id_at]
                if last.id is None:      # live chain: add its point
                    pts.append((last.at, last.rows[k][side]["ltp"]))
                bars = make_bars(pts, bar_min)
                opt_bars[(k, side)] = bars
                opt_state[(k, side)] = alphatrend(bars, int(at_cfg["period"]), float(at_cfg["multiplier"]))

    # ── corridor aggregates (ATM +- n) ───────────────────────────────────────────────────────────────────────
    ce_oi, pe_oi = _sum(v["CE"].get("oi") for v in near.values()), _sum(v["PE"].get("oi") for v in near.values())
    ce_vol, pe_vol = _sum(v["CE"].get("volume") for v in near.values()), _sum(v["PE"].get("volume") for v in near.values())
    pcr_oi, pcr_vol = _ratio(pe_oi, ce_oi), _ratio(pe_vol, ce_vol)
    d_ce, d_pe = _sum(ch[k]["CE"]["oi_chg"] for k in near), _sum(ch[k]["PE"]["oi_chg"] for k in near)
    if not has_hist:
        d_ce = d_pe = None
    pressure = balance(d_pe, d_ce)
    flows = {"bullish_inr": 0.0, "bearish_inr": 0.0, "pe_writing_inr": 0.0, "ce_writing_inr": 0.0, "by_class": {}, "classified": 0,
             "fresh_inr": 0.0, "closing_inr": 0.0, "contracts": 0, "below_materiality": 0}
    for k in near:
        for side in ("CE", "PE"):
            c = ch[k][side]
            flows["contracts"] += 1
            # T-538: a contract whose price AND OI both moved but got no class was filtered by the materiality thresholds
            if not c["buildup"] and c["price_chg"] and c["oi_chg"] and c["ltp"]:
                flows["below_materiality"] += 1
            if c["buildup"] and c["oi_chg"] is not None and c["ltp"]:
                direction = READING[(side, c["buildup"])][0]
                inr = abs(c["oi_chg"]) * c["ltp"]
                if direction == 0:                      # closing positions: counted, but not a direction (T-372 D-001)
                    flows["closing_inr"] += inr
                else:
                    flows["fresh_inr"] += inr
                    flows["bullish_inr" if direction > 0 else "bearish_inr"] += inr
                flows["by_class"][f"{side}_{c['buildup']}"] = flows["by_class"].get(f"{side}_{c['buildup']}", 0.0) + inr
                flows["classified"] += 1
                if c["buildup"] == "SHORT_BUILDUP":
                    flows["pe_writing_inr" if side == "PE" else "ce_writing_inr"] += inr
    flow_total = flows["bullish_inr"] + flows["bearish_inr"]
    flow_dom = (flows["bullish_inr"] - flows["bearish_inr"]) / flow_total if has_hist and flow_total else None
    # T-538: say WHY there is no fresh build-up. "no fresh build-up" was shown while put OI rose by crores, because every
    # contract that moved was under the materiality thresholds (both axes required).
    if flows["classified"] == 0 and flows["below_materiality"]:
        # kept short: the smart-money label is cut at 200 characters
        why_flow = (f"{flows['below_materiality']} of {flows['contracts']} ATM+-{n} contracts under build-up materiality "
                    f"(price >= {mat.get('min_price_change_pct')}% AND OI >= {mat.get('min_oi_change_pct')}% since "
                    f"{(first.at if first else last.at):%H:%M})")
    elif flows["classified"]:
        why_flow = f"no fresh build-up: all {flows['classified']} classified contracts are closing positions (unwinding / covering)"
    else:
        why_flow = "no contract with both a price and an OI change"

    wl = walls(last.rows, cfg["walls"]["weak_margin_pct"])
    mp = max_pain_strike(last.rows)
    pcr_by_window = pcr_windows(last.rows, atm, step)
    sup, res = wl["support_strike"], wl["resistance_strike"]
    wall_pos = (last.spot - sup) / (res - sup) if sup is not None and res is not None and res > sup else None

    # straddle on the current ATM contracts, premium now vs window start
    straddle = None
    row = last.rows.get(atm)
    if row and row["CE"].get("ltp") is not None and row["PE"].get("ltp") is not None:
        now_prem = round(row["CE"]["ltp"] + row["PE"]["ltp"], 2)
        f = first_rows.get(atm) if first else None
        start_prem = round(f["CE"]["ltp"] + f["PE"]["ltp"], 2) if f and f["CE"].get("ltp") and f["PE"].get("ltp") else None
        decay = round((start_prem - now_prem) / start_prem * 100, 2) if start_prem else None
        straddle = {"atm_strike": atm, "combined_premium": now_prem, "start_premium": start_prem, "decay_pct": decay,
                    "status": None if decay is None else "FAST_DECAY" if decay >= cfg["straddle"]["fast_decay_pct"]
                    else "EXPANDING" if decay <= -cfg["straddle"]["fast_decay_pct"] else "STABLE"}

    # ── components ───────────────────────────────────────────────────────────────────────────────────────────
    v = cfg["votes"]
    why_hist = f"needs >= {cfg['min_snapshots']} snapshots of the session with the same expiry (have {n_used})"
    comps = [
        _comp("pcr_oi", "positioning", f"PCR (OI) ATM+-{n}", pcr_oi, vote_band(pcr_oi, v["pcr_bullish_above"], v["pcr_bearish_below"]),
              f"PE OI {fmt_qty(pe_oi)} / CE OI {fmt_qty(ce_oi)}; >= {v['pcr_bullish_above']} bullish, <= {v['pcr_bearish_below']} bearish "
              f"({UNCALIBRATED} cut-offs: no primary source)",
              reason="no OI on the call side" if pcr_oi is None else None),
        _comp("pcr_volume", "positioning", f"PCR (volume) ATM+-{n}", pcr_vol,
              vote_band(pcr_vol, v["pcr_bullish_above"], v["pcr_bearish_below"]),
              f"PE volume {fmt_qty(pe_vol)} / CE volume {fmt_qty(ce_vol)}", reason="no traded volume on the call side" if pcr_vol is None else None),
        _comp("writer_pressure", "positioning", f"Writer pressure (dPE vs dCE) ATM+-{n}", None if pressure is None else round(pressure, 3),
              vote_band(pressure, v["balance_threshold"], -v["balance_threshold"]),
              f"put OI change {fmt_qty(d_pe, True)} vs call OI change {fmt_qty(d_ce, True)}",
              reason=None if pressure is not None else (why_hist if not has_hist else "no OI change on either side")),
        # T-372 D-001: shown, not voted. The quadrant direction is the premium's sign, i.e. the price trend again.
        _comp("buildup_flow", "positioning", f"Build-up flow (fresh positions; non-directional display) ATM+-{n}",
              None if flow_dom is None else round(flow_dom, 3), None if flow_dom is None else 0,
              f"fresh OI-increasing flow: bullish {rupee_crore(flows['bullish_inr'])} vs bearish {rupee_crore(flows['bearish_inr'])}; "
              f"closing positions {rupee_crore(flows['closing_inr'])}; {flows['classified']} contracts; not in the directional score "
              "(its direction is the premium's sign)",
              reason=None if flow_dom is not None else (why_hist if not has_hist else why_flow), directional=False),
        _comp("underlying_alphatrend", "price_action", "Underlying AlphaTrend", u_at.get("state"),
              {"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(u_at.get("state")),
              f"{u_at.get('position', 'n/a')} the line; {u_at['bars']} x {bar_min}m bars",
              reason=None if u_at.get("state") else f"needs {u_at.get('needed')} x {bar_min}m bars, have {u_at['bars']}"),
        _comp("underlying_trenddir", "price_action", "Underlying TrendDir", u_tr.get("strength"),
              vote_band(u_tr.get("strength"), tr_cfg["strength_vote"], -tr_cfg["strength_vote"]),
              "tanh((close - EMA) / ATR)", reason=None if u_tr.get("strength") is not None else
              f"needs {u_tr.get('needed')} x {bar_min}m bars, have {u_tr['bars']}"),
    ]
    atm_ce, atm_pe = opt_state.get((atm, "CE"), {}), opt_state.get((atm, "PE"), {})
    opt_votes = [x for x in ({"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(atm_ce.get("state")),
                             {"BULLISH": -1, "BEARISH": 1, "NEUTRAL": 0}.get(atm_pe.get("state"))) if x is not None]
    opt_mean = sum(opt_votes) / len(opt_votes) if opt_votes else None
    comps.append(_comp("option_trend", "price_action", "ATM option AlphaTrend (CE up / PE down = bullish)",
                       None if opt_mean is None else round(opt_mean, 2), None if opt_mean is None else
                       (1 if opt_mean >= 0.5 else -1 if opt_mean <= -0.5 else 0),
                       f"CE {atm_ce.get('state')}, PE {atm_pe.get('state')}", reason=None if opt_votes else "ATM option bars too few"))
    # T-898 (audit M11 / M16, lead decision 17 Oct): the spot's place between the largest PE OI and CE OI strikes and max pain
    # are DISPLAYED FACTS, never votes. Both carried a direction ("near the put wall = bullish", "max-pain pull") next to the
    # page's own caveats that there is no evidence for either effect. Vote 0 and directional=False: no weight, no score.
    comps.append(_comp("wall_position", "wall_proximity", "Spot between the largest PE OI and CE OI strikes (shown, not voted)",
                       None if wall_pos is None else round(wall_pos, 3), None if wall_pos is None else 0,
                       f"largest PE OI {sup} / largest CE OI {res}; position 0 = at the PE strike, 1 = at the CE strike. "
                       "Not in the score: largest OI by strike is not shown to act as support or resistance",
                       reason=None if wall_pos is not None else "largest PE OI and CE OI strikes not both defined", directional=False))
    mp_steps = None if mp is None else (mp - last.spot) / step
    comps.append(_comp("max_pain_gravity", "wall_proximity", "Max pain vs spot (shown, not voted)", None if mp is None else mp,
                       None if mp_steps is None else 0,
                       f"max pain {mp} vs spot {last.spot:g} ({'n/a' if mp_steps is None else f'{mp_steps:+.1f}'} strikes); not in the score. "
                       f"{MAX_PAIN_CAVEAT}",
                       reason=None if mp is not None else "no strike with OI on both sides", directional=False))
    combined = combine(comps, cfg)
    score = combined["score"]
    gband = cfg["direction_bands"]
    direction = None if score is None else "BULLISH" if score >= gband["bullish_at_least"] else "BEARISH" if score <= gband["bearish_at_most"] else "NEUTRAL"
    # T-372: |score - 50| x 2 is an AGREEMENT INDEX of the weighted votes (0 = split, 100 = unanimous), not a certainty
    # or a probability; it is uncalibrated and nothing has been fitted to outcomes.
    agreement = None if score is None else round(abs(score - 50) * 2, 1)
    dec = straddle["decay_pct"] if straddle else None
    reg = cfg["regime"]
    buyer = agreement is not None and agreement >= reg["buyer_min_certainty_pct"] and direction != "NEUTRAL" and \
        (dec is None or dec <= reg["buyer_max_decay_pct"])
    straddle_score = None if dec is None else round(max(0.0, min(100.0, 50 + 5 * dec)), 1)
    n_ok = sum(1 for c in comps if c["vote"] is not None)
    status = "INSUFFICIENT_DATA" if score is None else "OK" if n_ok == len(comps) else "PARTIAL"

    model = {**meta, "status": status, "reason": None if status == "OK" else
             (f"{len(comps) - n_ok} of {len(comps)} components unavailable: " + "; ".join(
                 f"{c['id']} ({c['reason']})" for c in comps if c["vote"] is None)),
             "snapshots_used": n_used, "lot_size": lot_size, "lot_size_source": lot_source,
             "components": comps, "groups": combined["groups"], "score": score, "direction": direction, "agreement_index": agreement,
             "regime": "BUYER_REGIME" if buyer else "SELLER_REGIME", "straddle": straddle, "straddle_score": straddle_score,
             "agreement_index_meaning": "Agreement of the weighted rule votes, 0 = split, 100 = one-sided; uncalibrated, not a probability",
             "buildup_materiality": mat, "pcr_window": f"ATM+-{n} strikes", "pcr_by_window": pcr_by_window,
             "max_pain_definition": MAX_PAIN_DEFINITION, "max_pain_caveat": MAX_PAIN_CAVEAT,
             "pcr_oi": pcr_oi, "pcr_volume": pcr_vol, "oi_change_ce": d_ce, "oi_change_pe": d_pe, "writer_pressure": pressure,
             "flows": flows, "walls": wl, "max_pain": mp, "wall_position": wall_pos, "underlying_alphatrend": u_at,
             "underlying_trend": u_tr, "has_history": has_hist, "window_start": first.at.isoformat() if first else None,
             "_spot_bars": spot_bars, "_opt_bars": opt_bars, "_last": last, "_first": first, "_ch": ch, "_opt": opt_state, "_near": near, "_cfg": cfg}
    return model


def strike_model(model: dict, k: float, cfg: dict) -> dict:
    """Per-strike confluence from the model: build-ups of both legs, OI-change balance and the underlying/option trends."""
    ch, opt = model["_ch"][k], model["_opt"]
    comps = []
    ce, pe = ch["CE"], ch["PE"]
    for side, c in (("CE", ce), ("PE", pe)):
        r = READING.get((side, c["buildup"]))
        comps.append({"id": f"{side.lower()}_buildup", "label": f"{side} build-up", "value": c["buildup"],
                      "vote": None if r is None else r[0], "detail": r[1] if r else "no price/OI change over the window"})
    bal = balance(pe["oi_chg"], ce["oi_chg"])
    comps.append({"id": "oi_change_balance", "label": "dPE vs dCE at the strike", "value": None if bal is None else round(bal, 3),
                  "vote": vote_band(bal, cfg["votes"]["balance_threshold"], -cfg["votes"]["balance_threshold"]),
                  "detail": f"put {fmt_qty(pe['oi_chg'], True)} / call {fmt_qty(ce['oi_chg'], True)}"})
    u = model["underlying_alphatrend"].get("state")
    comps.append({"id": "underlying_alphatrend", "label": "Underlying AlphaTrend", "value": u,
                  "vote": {"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(u), "detail": "underlying trend"})
    s = model["underlying_trend"].get("strength")
    comps.append({"id": "underlying_trenddir", "label": "Underlying TrendDir", "value": s,
                  "vote": vote_band(s, cfg["trend"]["strength_vote"], -cfg["trend"]["strength_vote"]), "detail": "momentum"})
    ov = [x for x in ({"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(opt.get((k, "CE"), {}).get("state")),
                      {"BULLISH": -1, "BEARISH": 1, "NEUTRAL": 0}.get(opt.get((k, "PE"), {}).get("state"))) if x is not None]
    om = sum(ov) / len(ov) if ov else None
    comps.append({"id": "option_trend", "label": "Strike options AlphaTrend", "value": None if om is None else round(om, 2),
                  "vote": None if om is None else (1 if om >= 0.5 else -1 if om <= -0.5 else 0),
                  "detail": f"CE {opt.get((k, 'CE'), {}).get('state')}, PE {opt.get((k, 'PE'), {}).get('state')}"})
    w = cfg["strike_component_weights"]
    for c in comps:
        c["source"], c["directional"] = SOURCE_OF.get(c["id"], c["id"]), True
        c["status"] = "OK" if c["vote"] is not None else "INSUFFICIENT_DATA"
        c["weight_pct"] = None
    # T-372: each independent source (build-up classes, OI change, price trend) is one vote; see by_source
    srcs = by_source(comps, w)
    score = round(50 + 50 * sum(v[2] for v in srcs.values()) / len(srcs), 1) if srcs else None
    for cs, wsum, _mean in srcs.values():
        for c in cs:
            c["weight_pct"] = round(1 / len(srcs) * w.get(c["id"], 1) / wsum * 100, 1)
    return {"score": score, "components": comps}
