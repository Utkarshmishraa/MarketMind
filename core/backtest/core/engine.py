"""Replay the idea families over history and label every trade (T-190). Read-only use of the idea engines.

Layers (never mixed):
- REAL_OPTION: the staged engine (``ideas.ideas.staged.simulate_staged``) and the intraday option rules
  (``find_intraday_signal`` / ``choose_contract`` / ``premium_levels``) on real Kite option candles of the live
  contracts in the cached NFO catalogue. Kite keeps no candles for expired contracts, so this layer covers only
  the sessions where a live contract already traded (typically the last 2-3 months).
- MODELLED: the same engines on the underlying's own candles (5-minute over the long period, 1-minute over the
  short one) with a modelled contract (configured expiry calendar, strike grid from the current catalogue) whose
  premium is Black-Scholes-priced from the underlying with a realised-volatility IV proxy. The premium levels
  are the engine's own (ATR-priced targets/stop for staged ideas, invalidation-mapped stop and R targets for
  intraday ideas), so a modelled T1/stop touch is the underlying-equivalent level being reached.

- EQUITY (T-225): the live equity engine (``ideas.ideas.simulate.simulate_equity``) on the stock's own
  5-minute bars resampled to the live 15-minute interval; cash P&L (no option model) with the costs.yaml equity
  blocks. This is real data end to end.

Every trade is labelled by ``backtest.outcomes.label_option_trade`` (T1 or stop first, ambiguous bars as stops,
horizon from validation.yaml for the option layers; the EQUITY layer uses each idea's own holding period, T-1581) with costs from config/costs.yaml, for ``engine.lots`` lots. Every trade also
carries its regime cell (T-225): NIFTY daily trend and India VIX state as of the previous close plus the idea's
alignment with the symbol's own daily trend (``backtest.selection.regime``, the same functions the live gate
uses), and ``horizon_end`` / ``horizon_complete`` / ``horizon_sessions`` so statistics can be computed strictly as of a decision date.
"""
from __future__ import annotations

import calendar
import hashlib
import json
import math
from bisect import bisect_left
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

import market_rates
import shared.session
from shared.contracts.strikes import atm_strike
from shared.contracts.kite_names import format_strike
from ideas.ideas.equity import DailyContext, daily_contexts
from ideas.ideas.lifecycle import time_limit_sessions
from shared.contracts.option_facts import bs_price
from ideas.ideas.options import (Contract, choose_contract, find_intraday_signal, premium_levels,
                                        same_day_exit_due)
from ideas.ideas.params import load_params
from shared.contracts.indicators import ema
from ideas.ideas.series import IST, Bar
from ideas.ideas.simulate import fo_close_at, simulate_equity
from ideas.ideas.rvol import SessionProfiles
from ideas.ideas import cash_short, loss_filters, paper_trials
from ideas.ideas.simulate import contract_payload
from ideas.ideas.staged import simulate_staged
from backtest.core import (FO_LIST_MONTHLY, MODELLED, REAL_OPTION, STORED_DAILY_SURVIVORS, data_root, ema44,
                          load_config)
from backtest.core import stored_universe as stored_universe_build
from backtest.core.data import (INTERVAL_MINUTES, Cache, Sessions, by_session, fo_monthly_list, intraday_bars,
                                liquidity_universe, nse_symbol, resample, stored_universe, total_market_symbols)
from backtest.core.data import strike_step as catalogue_strike_step
from backtest.outcomes import (MANAGED_EXIT, MARKET, STOP, STOP_NEXT_OPEN, label_managed_exit, label_walked_exit,
                               label_option_trade)
from option_charges import backtest_costs, load_costs
from backtest.splits import load_validation

STAGED = {"CE": "STAGED_BREAKOUT", "PE": "STAGED_BREAKDOWN"}
INTRADAY = {"CE": "INTRADAY_BREAKOUT", "PE": "INTRADAY_BREAKDOWN"}
EQUITY_FAMILIES = ("BREAKOUT", "PULLBACK")
EQUITY = "EQUITY"
DIRECTION = {"CE": 1, "BUY": 1, "PE": -1, "SELL": -1}


# ── bars ──────────────────────────────────────────────────────────────────────────────────────────────────────
# by_session / resample / INTERVAL_MINUTES live in backtest.core.data (T-1741: one copy, used by intraday_bars).


def as_last_minute(bars: list[Bar], minutes: int) -> list[Bar]:
    """Present coarse bars to the 1-minute staged engine as the bucket's last minute (ts + minutes - 1), so every
    "bar close" time the engine derives (ts + 1 minute) is the true close of the coarse bar."""
    if minutes <= 1:
        return bars
    shift = timedelta(minutes=minutes - 1)
    return [replace(b, ts=b.ts + shift) for b in bars]


def as_bar_open(bars: list[Bar], minutes: int) -> list[Bar]:
    if minutes <= 1:
        return bars
    shift = timedelta(minutes=minutes - 1)
    return [replace(b, ts=b.ts - shift) for b in bars]


# ── modelled contracts and premiums ───────────────────────────────────────────────────────────────────────────

def modelled_settings(config: dict) -> dict:
    """backtest.yaml ``engine.modelled`` with ``engine.contract_history`` (T-2496: the dated NSE expiry weekdays,
    strike intervals and lot sizes, each row cited inline) merged in: the ``model`` every MODELLED function reads."""
    engine = config.get("engine") or {}
    return {**(engine.get("modelled") or {}), **(engine.get("contract_history") or {})}


def dated_row(rows: list[dict] | None, day: date, key: str = "from") -> dict | None:
    """The row of a dated list (``key`` = ISO start date, in force until the next row's) that applies on ``day``;
    None before the first row or for no rows. One reader for the expiry weekday, strike interval and lot history."""
    found = None
    for row in sorted(rows or [], key=lambda r: str(r[key])):
        if day >= date.fromisoformat(str(row[key])):
            found = row
    return found


def expiry_weekday(day: date, model: dict, underlying: str | None = None, kind: str = "weekly") -> int:
    """The scheduled expiry weekday (0 = Monday) of a ``kind`` ("weekly" | "monthly") contract of ``underlying`` whose
    expiry date (weekly) or expiry month's first day (monthly) is ``day``. T-2496: an index with its own
    ``expiry_calendar`` row uses its own NSE history (BANKNIFTY Wednesday weeklies from Sep 2023, MIDCPNIFTY Monday
    from Aug 2023, ...); every other underlying the default ``expiry_weekday`` rule."""
    own = ((model.get("expiry_calendar") or {}).get(underlying) or {}).get(kind) if underlying else None
    rules = own or model.get("expiry_weekday") or [{"from": "2000-01-01", "weekday": 1}]
    row = dated_row(rules, day) or min(rules, key=lambda r: str(r["from"]))
    return int(row["weekday"])


def last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def weekly_active(underlying: str, day: date, model: dict) -> bool:
    """Whether ``underlying`` had weekly expiries on ``day``: inside a ``weekly_expiries`` dated range (T-225), or
    listed in the legacy undated ``weekly_expiry_underlyings`` (applies to all of history)."""
    dated = model.get("weekly_expiries")
    if dated is not None:
        for rng in (dated or {}).get(underlying) or []:
            start = date.fromisoformat(str(rng["from"]))
            stop = date.fromisoformat(str(rng["to"])) if rng.get("to") else None
            if day >= start and (stop is None or day <= stop):
                return True
        return False
    return underlying in set(model.get("weekly_expiry_underlyings") or [])


def previous_trading_day(day: date, holidays: dict | None = None) -> date:
    """``day`` itself when it is a trading day, else the previous one. NSE/SEBI rule (T-377): an expiry that falls on an
    exchange holiday moves to the previous trading day (NSE equity derivatives contract specifications, 'Expiry Day' row,
    and NSE/FAOP/68747 of 25 Jun 2025; verified 7 Oct 2026. SEBI CIR/2025/76 only limits expiries to Tue/Thu). ``holidays`` maps year -> ISO dates for VERIFIED years only (default: config/market_calendar.json via
    shared.session); a day in a year without a verified list is only moved off weekends (documented approximation).
    A special session (Muhurat Sun 8 Nov 2026) is never an expiry day (T-1652, shared.session.expiry_day, NSE evidence there)."""
    import shared.session
    return shared.session.expiry_day(day, holidays)   # T-1652: the one expiry-day walk


def modelled_expiries(underlying: str, session: date, model: dict, months: int = 3,
                      holidays: dict | None = None) -> list[date]:
    out = set()
    year, month = session.year, session.month
    for _ in range(months + 1):
        anchor = date(year, month, 1)
        out.add(last_weekday(year, month, expiry_weekday(anchor, model, underlying, "monthly")))
        month, year = (1, year + 1) if month == 12 else (month + 1, year)
    monthly_weeks = {d.isocalendar()[:2] for d in out}   # the weekly window (6 weeks) lies inside these months
    day = session
    for _ in range(7 * 6):
        # T-2496: no weekly in the week of the monthly expiry (the monthly is that week's contract, NSE/FAOP/57540)
        if (day.weekday() == expiry_weekday(day, model, underlying, "weekly") and weekly_active(underlying, day, model)
                and day.isocalendar()[:2] not in monthly_weeks):
            out.add(day)
        day += timedelta(days=1)
    shifted = {previous_trading_day(d, holidays) for d in out}           # T-377: holiday -> previous trading day
    return sorted(e for e in shifted if e >= session)


def nice_step(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = 10 ** math.floor(math.log10(value))
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * exponent * 1.25:
            return m * exponent
    return 10 * exponent


FALLBACK_STRIKE = "CONFIGURED_FALLBACK_PERCENT_OF_SPOT"
CATALOGUE_STRIKE = "NFO_CATALOGUE_STRIKE_INTERVAL"   # T-2903: the strikes NSE listed, from the snapshot at that open
CURRENT_LOT = "CURRENT_CATALOGUE"


def _basis(row: dict, name: str) -> str:
    return name if row.get("status") == "VALIDATED" else f"{name}_UNVALIDATED"


def strike_step(underlying: str, session: date, ref_spot: float, spot0: float, model: dict,
                listed: "list[Contract] | Callable[[], list[Contract]] | None" = None) -> tuple[float, str]:
    """(strike interval, strike_basis) of the MODELLED grid on ``session``. T-2496: an index with ``strike_steps`` rows
    uses NSE's interval in force that day (NIFTY 50, BANKNIFTY 100, ...; the old 1 %-of-spot proxy put NIFTY strikes
    about 200 points apart). T-2903: any other underlying (every stock) takes the interval of the strikes NSE listed
    around the session open's spot (``listed``: the underlying's contracts in the NFO catalogue snapshot in force at
    that open, the exchange's own instrument list; nearest expiry, ``data.strike_step``), labelled
    NFO_CATALOGUE_STRIKE_INTERVAL; without such a snapshot (sessions before the first one) the percent-of-spot proxy,
    scaled to the session open, labelled CONFIGURED_FALLBACK_PERCENT_OF_SPOT."""
    row = dated_row((model.get("strike_steps") or {}).get(underlying), session)
    if row is not None:
        return float(row["step"]), _basis(row, "NSE_STRIKE_INTERVAL")
    live = [c for c in (listed() if callable(listed) else listed) or [] if c.expiry >= session]   # read only here
    step = catalogue_strike_step(live, near=spot0) if live else None
    if step:
        return step, CATALOGUE_STRIKE
    base = ref_spot * float(model.get("fallback_strike_step_pct", 1.0)) / 100
    return nice_step(base * spot0 / ref_spot), FALLBACK_STRIKE


def dated_lot(underlying: str, expiry: date, model: dict, current: int) -> tuple[int, str]:
    """(lot size, lot_size_basis) of a MODELLED contract expiring on ``expiry``. T-2496: the NSE lot of that contract
    from ``lot_sizes`` (NIFTY 75 / 50 / 25 / 75 / 65 over the years); today's catalogue lot ``current`` where no row
    applies (stocks), labelled CURRENT_CATALOGUE."""
    row = dated_row((model.get("lot_sizes") or {}).get(underlying), expiry, "from_expiry")
    if row is None:
        return int(current), CURRENT_LOT
    return int(row["lot"]), _basis(row, "DATED_LOT")


def modelled_token(name: str, session: date) -> int:
    """T-971: a stable synthetic instrument token for a modelled contract. It was ``hash((name, session))``, which
    Python salts per process, so the rejected-candidate file differed between runs and between worker processes."""
    digest = hashlib.sha256(f"{name}|{session.isoformat()}".encode("utf-8")).hexdigest()
    return int(digest[:15], 16) % (10 ** 9) or 1


def modelled_name(underlying: str, expiry: date, strike: float | str, side: str) -> str:
    """The one name of a MODELLED contract (without the ``~MODEL`` tag): ``ICICILIFE 23NOV26 400 PE``. T-2846: it was
    ``{underlying}{yy}{MON}{dd}{strike}{side}`` with nothing between the expiry day and the strike, so ICICILIFE's
    400 PE expiring 23 Nov 2026 read as ``ICICILIFE26NOV23400PE`` (a NIFTY-level 23400 on a Rs 429 stock); the
    strike was always 400. The expiry day stays in the name (weekly contracts of one month must not collapse)."""
    shown = strike if isinstance(strike, str) else format_strike(strike)
    return f"{underlying} {expiry:%d%b%y} {shown} {side}".upper()


def modelled_contracts(underlying: str, session: date, spot: float, step: float, lot: int, model: dict) -> list[Contract]:
    centre = atm_strike(spot, step)   # T-967: the one ATM rule (an exact midpoint goes to the higher strike)
    k = int(model.get("strikes_each_side", 15))
    out = []
    for expiry in modelled_expiries(underlying, session, model):
        size = dated_lot(underlying, expiry, model, lot)[0]   # T-2496: the lot of that contract, not today's
        for i in range(-k, k + 1):
            strike = round(centre + i * step, 2)
            if strike <= 0:
                continue
            for side in ("CE", "PE"):
                name = modelled_name(underlying, expiry, strike, side)
                out.append(Contract(f"{name}~MODEL", modelled_token(name, session), underlying,
                                    expiry, strike, side, size))
    return out


def realised_vol(daily_before: list[Bar], model: dict) -> float | None:
    n = int(model.get("realised_vol_lookback_sessions", 20))
    closes = [b.close for b in daily_before[-(n + 1):]]
    if len(closes) < max(5, n // 2):
        return None
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    vol = math.sqrt(var * float(model.get("sessions_per_year", 252))) * float(model.get("realised_vol_multiplier", 1.0))
    return min(max(vol, float(model.get("iv_floor", 0.1))), float(model.get("iv_cap", 1.2)))


class IvPath:
    """T-2735 (diagnosis stage 4: a constant IV over the holding cannot show the IV fall after an up-move or the rise in
    a sell-off): the MODELLED implied volatility as a function of the underlying price, sigma(S) = sigma0 x
    (S / ref)^(-elasticity), clipped to [floor, cap]. ``sigma0`` is the session's level (``modelled_iv``), ``ref`` the
    previous close it was set at. Deterministic and point in time: the level uses only closes before the session, the
    path only the bar's own price."""
    __slots__ = ("sigma0", "ref", "elasticity", "floor", "cap")

    def __init__(self, sigma0: float, ref: float, elasticity: float, floor: float, cap: float) -> None:
        self.sigma0, self.ref, self.elasticity, self.floor, self.cap = sigma0, ref, elasticity, floor, cap

    def __call__(self, spot: float) -> float:
        raw = self.sigma0 * (spot / self.ref) ** (-self.elasticity) if spot > 0 and self.ref > 0 else self.sigma0
        return min(max(raw, self.floor), self.cap)


def _annual_vol(closes: list[float], per_year: float) -> float | None:
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1) * per_year)


def modelled_iv(daily_before: list[Bar], market_before: list[Bar], vix_before: list[Bar],
                model: dict) -> tuple[float | IvPath, str] | None:
    """T-2735: the MODELLED IV of a session and its basis label. ``iv_model.kind`` VIX_PATH (backtest.yaml
    engine.modelled.iv_model): level = the underlying's realised vol x the market's implied / realised ratio as of the
    previous close (INDIA VIX close / NIFTY 50 realised vol, clipped to [ratio_floor, ratio_cap]; for NIFTY itself the
    level is the VIX), path = ``IvPath`` with ``spot_elasticity``. Basis VIX_PATH. Without a VIX or market close
    before the session (or kind REALISED_PROXY) the old constant realised_vol x multiplier, basis REALISED_PROXY.
    None = no IV (too little history)."""
    flat = realised_vol(daily_before, model)
    if flat is None:
        return None
    spec = model.get("iv_model") or {}
    if spec.get("kind") != "VIX_PATH" or not vix_before or not market_before:
        return flat, "REALISED_PROXY"
    n = int(model.get("realised_vol_lookback_sessions", 20))
    per_year = float(model.get("sessions_per_year", 252))
    own = _annual_vol([b.close for b in daily_before[-(n + 1):]], per_year)
    market = _annual_vol([b.close for b in market_before[-(n + 1):]], per_year)
    vix = vix_before[-1].close / 100.0
    if not own or not market or vix <= 0:
        return flat, "REALISED_PROXY"
    ratio = min(max(vix / market, float(spec.get("ratio_floor", 0.8))), float(spec.get("ratio_cap", 2.5)))
    floor, cap = float(model.get("iv_floor", 0.1)), float(model.get("iv_cap", 1.2))
    sigma0 = min(max(own * ratio, floor), cap)
    return IvPath(sigma0, daily_before[-1].close, float(spec.get("spot_elasticity", 0.0)), floor, cap), "VIX_PATH"


def iv_level(vol: float | IvPath) -> float:
    return vol.sigma0 if isinstance(vol, IvPath) else vol


def premium_bars(underlying: list[Bar], contract: Contract, vol: float | IvPath, rate: float, minutes: int) -> list[Bar]:
    """Black-Scholes premium bars from underlying bars (CE high from the underlying high, PE high from its low).
    Time to expiry is measured at each bar's close; volume is the underlying's (activity proxy). ``vol``: a constant
    IV, or (T-2735) an ``IvPath`` priced at each price's own IV."""
    expiry = shared.session.option_expiry_at(contract.expiry).astimezone(IST)   # T-492: schedule (15:30, XD-007)
    ce = contract.option_type == "CE"
    sigma = vol if callable(vol) else (lambda s: vol)
    out = []
    for b in underlying:
        years = max((expiry - (b.ts + timedelta(minutes=minutes))).total_seconds() / (365 * 86400), 1e-6)
        price = lambda s: bs_price(s, contract.strike, years, sigma(s), rate, contract.option_type)
        hi, lo = (price(b.high), price(b.low)) if ce else (price(b.low), price(b.high))
        out.append(Bar(b.ts, round(price(b.open), 2), round(hi, 2), round(lo, 2), round(price(b.close), 2), b.volume))
    return out


# ── labelling ─────────────────────────────────────────────────────────────────────────────────────────────────

def _horizon_fields(window: list[date], horizon: int) -> dict:
    """``horizon_sessions`` (T-1581): the trade's own labelling horizon, entry session = 1; the stats and certification
    split keep at least this many sessions between development and holdout (``backtest.splits.widen_embargo``)."""
    return {"horizon_end": window[-1].isoformat() if window else None,
            "horizon_complete": len(window) >= max(1, horizon), "horizon_sessions": max(1, int(horizon))}


def bar_fill(filled: dict[date, str], window: list[date]) -> dict:
    """T-1741: the label of a trade whose labelling window uses a session filled from Kite data on disk (the night
    fetch had failed; ``data.intraday_bars``): ``bar_fill`` = {sessions, sources}. Nothing for a trade on cached sessions
    only, so those trades stay byte-identical."""
    used = sorted(s for s in window if s in filled)
    if not used:
        return {}
    return {"bar_fill": {"sessions": [s.isoformat() for s in used], "sources": sorted({filled[s] for s in used}),
                         "basis": "Kite bars already on disk for a session the backtest cache lacked; replaced by the "
                                  "next Kite fetch"}}


EXIT_REASONS = {"TARGET_1_HIT": "TARGET", "STOP_HIT": "STOP", "TRAILING_STOP_HIT": "TRAILING_STOP",
                "TIME_EXIT": "PLAN_EXIT"}   # anything else a trial's walk ends on (the opposite flip): SIGNAL_EXIT
TRIAL_HISTORY_DAYS = 7   # ideas/ideas/service.py FIVE_MINUTE_WINDOW_DAYS: the 5-minute warm-up the live trial reads


def _walked_trade(layer: str, interval: str, symbol: str, session: date, idea, contract: Contract, costs: dict,
                  labelling: dict, lots: int, extra: dict) -> dict | None:
    """T-3021: the row of one closed paper-trial idea (paper_trials.idea_of: its own walk on the index, its own slot
    prices of the option). The same row shape as ``_trade``; ``managed_exit`` is the trial's own exit, so the gate and
    the study judge what the trial does. None when the idea has not closed (no exit price held)."""
    final = idea.events[-1]
    first = idea.events[0]
    if idea.status != "CLOSED" or final.price is None:
        return None
    stop, targets = first.detail["stop"], list(first.detail["targets"])
    reason = EXIT_REASONS.get(final.type, "SIGNAL_EXIT")
    label = label_walked_exit(idea.entry, stop, targets[0], float(final.price), reason, final.at, contract.lot_size,
                              idea.entry_at, costs, {"symbol": contract.tradingsymbol}, lots=lots)
    qty = int(contract.lot_size) * int(lots)
    side = str(idea.contract["option_type"])
    return {"quantity": qty, "lot_size_basis": "CONTRACT" if layer == REAL_OPTION else CURRENT_LOT,
            "slippage_rupees": (label["costs"] or {}).get("slippage"),
            "risk_rupees": round((idea.entry - stop) * qty, 2),
            "reward_rupees": round((targets[0] - idea.entry) * qty, 2),
            "layer": layer, "interval": interval, "symbol": symbol, "family": idea.family, "side": side,
            "session": session.isoformat(), "entry_at": idea.entry_at.isoformat(), "entry": idea.entry,
            "planned_entry": idea.entry, "fill_basis": label["fill_basis"], "stop": stop, "t1": targets[0],
            "lot_size": contract.lot_size, "contract": contract.tradingsymbol, "expiry": contract.expiry.isoformat(),
            "strike": contract.strike, "outcome": label["outcome"], "net_rupees": label["net_rupees"],
            "gross_rupees": label["gross_rupees"], "cost_rupees": label["cost_rupees"],
            "time_to_t1_minutes": label["time_to_t1_minutes"], "ambiguous": False, "exit_reason": reason,
            "first_touch_at": label["first_touch_at"], "label_horizon": label_horizon(idea.family, labelling), **extra,
            MANAGED_EXIT: {k: label[k] for k in ("outcome", "exit_reason", "net_rupees", "gross_rupees", "cost_rupees",
                                                 "net_r_multiple")}}


def trial_day_ideas(ctx, underlying: str, session: date, bars: list[Bar], sessions_bars: dict, sessions: list[date],
                    prev, interval: str, contracts: list[Contract], option_bars: Callable[[Contract], list[Bar]],
                    not_ready: Callable[[str, str], None]) -> list[tuple[Any, Contract]]:
    """T-3021: the closed trial ideas of one session on this underlying, from the trials' own rule code
    (paper_trials.plan + idea_of, the functions the live pass calls), with every bar of the session known. Pure given
    its inputs; a trial whose rule gives no trade gives nothing, one that cannot be priced says why (``not_ready``)."""
    trials = [t for t in paper_trials.TRIALS if t.family in ctx.families and t.root == underlying]
    if not trials:
        return []
    end = datetime.combine(session + timedelta(days=1), datetime.min.time(), IST)
    day = paper_trials.five_minute(bars, end)
    out = []
    for trial in trials:
        p = paper_trials.params_of(trial)
        nifty = bars if trial.root == "NIFTY" else _nifty_session(ctx, interval, session)
        history = None
        if trial.kind == "supertrend":
            since = session - timedelta(days=TRIAL_HISTORY_DAYS)
            history = [paper_trials.five_minute(sessions_bars[s], end) for s in sessions if since <= s < session]

        def first_open(start, rows=bars):
            inside = [b for b in rows if start <= b.ts < start + paper_trials.STEP]
            return float(min(inside, key=lambda b: b.ts).open) if inside else None
        plan, _why = paper_trials.plan(trial, p, ctx.params, day, first_open, contracts, end,
                                       nifty=paper_trials.five_minute(nifty or [], end),
                                       prev_low=getattr(prev, "low", None), history=history)
        if plan is None:
            continue
        idea, why = paper_trials.idea_of(plan, p, ctx.params, day, option_bars(plan.contract), contract_payload)
        if idea is None or idea.status != "CLOSED":
            not_ready(trial.family, why or "the option has no price at the trial's exit")
            continue
        out.append((idea, plan.contract))
    return out


def _nifty_session(ctx, interval: str, session: date) -> list[Bar] | None:
    """NIFTY 50's own bars of ``session`` at ``interval``, memoised on ``ctx`` (the T-2952 with-the-day rule reads them)."""
    memo = ctx.__dict__.setdefault("trial_nifty_memo", {})
    if interval not in memo:
        raw = intraday_bars(ctx.cache, interval, "NIFTY 50")[0] if interval != "minute" else ctx.cache.bars("minute", "NIFTY 50")
        memo[interval] = by_session(raw or [])
    return memo[interval].get(session)


def _trade(layer: str, interval: str, symbol: str, family: str, side: str, session: date, entry_at: datetime,
           entry: float, stop: float, targets: list[float], contract: Contract, bars: list[Bar], minutes: int,
           costs: dict, labelling: dict, lots: int, extra: dict, *, entry_order: str = MARKET,
           lot_basis: str | None = None) -> dict:
    """One labelled trade. ``entry`` is the planned price; T-2496 the fill is the first price available at or after
    the order (``entry_order``: STOP = a buy-stop trigger, filled at the activation bar's open when that bar gapped
    through it; MARKET = an order placed at the signal bar's close, filled at the next bar's open). The row's ``entry``
    is that fill (``planned_entry`` the plan's price, ``fill_basis`` how it was filled); risk and R use the fill.
    T-2735: a STOP becomes STOP_NEXT_OPEN under engine.fills.stop_entry next_bar_open (``fill_order``); every row names
    its ``label_horizon``."""
    entry_order = fill_order(entry_order, labelling)
    rules = {"ambiguous_bar_rule": labelling.get("ambiguous_bar_rule", "stop_first"), "bar_interval_minutes": minutes,
             "symbol": contract.tradingsymbol, "entry_order": entry_order}   # T-955: SENSEX/BANKEX -> BSE fee
    label = label_option_trade(entry, stop, targets, contract.lot_size, bars, entry_at, costs, rules, lots=lots)
    fill = label.get("entry") if label.get("entry") is not None else entry
    qty = int(contract.lot_size) * int(lots)
    t1 = targets[0] if targets else None
    basis = "CONTRACT" if layer == REAL_OPTION else (lot_basis or CURRENT_LOT)
    sizing = {"quantity": qty, "lot_size_basis": basis,
              "slippage_rupees": (label.get("costs") or {}).get("slippage"),
              "risk_rupees": round((fill - stop) * qty, 2) if fill is not None and stop is not None else None,
              "reward_rupees": round((t1 - fill) * qty, 2) if t1 is not None and fill is not None else None}
    return {**sizing, "layer": layer, "interval": interval, "symbol": symbol, "family": family, "side": side,
            "session": session.isoformat(), "entry_at": entry_at.isoformat(), "entry": fill, "planned_entry": entry,
            "fill_basis": label.get("fill_basis"), "stop": stop,
            "t1": targets[0] if targets else None, "lot_size": contract.lot_size,
            "contract": contract.tradingsymbol, "expiry": contract.expiry.isoformat(), "strike": contract.strike,
            "outcome": label["outcome"], "net_rupees": label["net_rupees"], "gross_rupees": label["gross_rupees"],
            "cost_rupees": label["cost_rupees"], "time_to_t1_minutes": label["time_to_t1_minutes"],
            "ambiguous": label["ambiguous"], "exit_reason": label.get("exit_reason"),
            "first_touch_at": label.get("first_touch_at"), "label_horizon": label_horizon(family, labelling), **extra,
            **managed_fields(entry, stop, targets, contract, bars, entry_at, session, minutes, costs, labelling,
                             entry_order)}


def managed_fields(entry: float, stop: float, targets: list[float], contract: Contract, bars: list[Bar],
                   entry_at: datetime, session: date, minutes: int, costs: dict, labelling: dict,
                   entry_order: str = MARKET) -> dict:
    """T-2346: ``{"managed_exit": label}`` (outcomes.label_managed_exit, the exit the trader is shown, flat by the entry
    session's plan exit) when validation.yaml labelling.managed_exit is on; {} otherwise, or when the day has no plan
    exit anchor / the trade cannot be labelled (the row then has no managed cell, never a guessed one)."""
    policy = labelling.get(MANAGED_EXIT) or {}
    spec = labelling.get("plan_exit_spec")
    if not policy.get("enabled") or not spec or not targets:
        return {}
    cut = shared.session.resolve_time(spec, session)
    if cut is None:
        return {}
    label = label_managed_exit(entry, stop, targets, contract.lot_size, bars, entry_at, costs,
                               {"ambiguous_bar_rule": labelling.get("ambiguous_bar_rule", "stop_first"),
                                "bar_interval_minutes": minutes, "symbol": contract.tradingsymbol,
                                "entry_order": entry_order},
                               datetime.combine(session, cut, IST), policy)
    return {MANAGED_EXIT: label} if label is not None else {}


def expiry_week_cut(bars: list[Bar], contract: Contract, session: date, minutes: int) -> tuple[list[Bar], dict]:
    """T-1610: the live intraday option lane's expiry rule (simulate_options, options.same_day_exit_due) in the backtest.
    In the expiry week (E-4 on) an intraday option idea is not carried: its labelled bars stop at the entry session's
    F&O close and its horizon is that one session. Otherwise the bars and horizon are unchanged ({} = keep the caller's horizon)."""
    if not same_day_exit_due(session, contract.expiry):
        return bars, {}
    close = fo_close_at(session, contract.expiry, contract.underlying)
    step = timedelta(minutes=minutes)
    return [b for b in bars if b.session == session and b.ts + step <= close], _horizon_fields([session], 1)


def horizon_sessions(sessions: list[date], session: date, count: int) -> list[date]:
    i = bisect_left(sessions, session)   # sessions are sorted and unique (T-971: was list.index, O(n) per session)
    if i == len(sessions) or sessions[i] != session:
        raise ValueError(f"{session} is not a replay session")
    return sessions[i:i + max(1, count)]


SAME_DAY = "same_day"


def family_window(ctx, family: str, sessions: list[date], session: date) -> tuple[list[date], int, datetime | None]:
    """T-2735 point 4: (labelling sessions, horizon count, cut) of one family's trade entered on ``session``. A family
    whose validation.yaml ``labelling.family_horizon`` is ``same_day`` is labelled on its entry session only, every
    bar ending by the plan exit ``cut`` (early_exit.yaml through shared.session, the time its cards are flat by);
    any other family over ``labelling.horizon_sessions`` sessions, cut None. A day without a plan exit anchor keeps
    the session's close (cut None, one session)."""
    if ((getattr(ctx, "labelling", None) or {}).get("family_horizon") or {}).get(family) == SAME_DAY:
        spec = ctx.labelling.get("plan_exit_spec")
        at = shared.session.resolve_time(spec, session) if spec else None
        return [session], 1, (datetime.combine(session, at, IST) if at is not None else None)
    return horizon_sessions(sessions, session, ctx.horizon), ctx.horizon, None


def cut_bars(bars: list[Bar], cut: datetime | None, minutes: int) -> list[Bar]:
    """The bars ending by ``cut`` (all when None)."""
    if cut is None:
        return bars
    step = timedelta(minutes=minutes)
    return [b for b in bars if b.ts + step <= cut]


def label_horizon(family: str, labelling: dict) -> str:
    """The label horizon a trade row and the stats name: SAME_DAY_PLAN_EXIT or '<n>_SESSIONS'."""
    if ((labelling or {}).get("family_horizon") or {}).get(family) == SAME_DAY:
        return "SAME_DAY_PLAN_EXIT"
    return f"{int((labelling or {}).get('horizon_sessions', 2))}_SESSIONS"


def family_horizon(family: str, side: str | None, labelling: dict, params: dict) -> dict:
    """T-2874: the horizon one family's (and side's) trades are labelled over, from config, for the report rows. A stock
    family (EQUITY layer) uses the idea's own holding period (T-1581: a BUY is a Flash idea, ideas.yaml
    equity.flash.max_sessions; a SELL an intraday cash short, one session), never the option horizon; an option family
    its validation.yaml labelling horizon (``label_horizon``). A BUY row also names its positional follow-up's period
    (a Short Term idea after a Flash stop or time limit, labelled over its own ideas.yaml equity.short_term
    max_sessions)."""
    if family in EQUITY_FAMILIES:
        if side == "SELL":
            n = time_limit_sessions(cash_short.HORIZON, params)
            return {"label": f"{n}_SESSIONS", "sessions": n, "idea_horizon": cash_short.HORIZON,
                    "basis": "intraday cash short: flat by the square-off the same session"}
        n = time_limit_sessions("FLASH", params)
        return {"label": f"{n}_SESSIONS", "sessions": n, "idea_horizon": "FLASH",
                "basis": "ideas.yaml equity.flash.max_sessions (the idea's own holding period)",
                "follow_up": {"idea_horizon": "SHORT_TERM", "sessions": time_limit_sessions("SHORT_TERM", params)}}
    label = label_horizon(family, labelling)
    same_day = label == "SAME_DAY_PLAN_EXIT"
    return {"label": label, "sessions": 1 if same_day else int((labelling or {}).get("horizon_sessions", 2)),
            "idea_horizon": "OPTION",
            "basis": ("validation.yaml labelling.family_horizon same_day (flat by the plan exit)" if same_day
                      else "validation.yaml labelling.horizon_sessions")}


def fill_order(order: str, labelling: dict) -> str:
    """T-2735: a staged buy-stop enters at the next bar's open after its activation bar (``STOP_NEXT_OPEN``) when
    backtest.yaml engine.fills.stop_entry is next_bar_open (carried in the labelling as ``stop_entry``)."""
    return STOP_NEXT_OPEN if order == STOP and (labelling or {}).get("stop_entry") == "next_bar_open" else order


# ── one underlying ────────────────────────────────────────────────────────────────────────────────────────────

class Context:
    """Shared inputs for one run."""

    def __init__(self, config: dict, cache: Cache, params: dict | None = None) -> None:
        self.config, self.cache = config, cache
        self.params = params or load_params()
        self.staged = dict(self.params["staged"])
        # T-2735: trades are labelled with the paper ledger's slippage (option_charges.backtest_costs, one value);
        # the staged engine's own loss filter keeps the live costs (replay == live card logic)
        self.engine_costs = load_costs()
        self.costs = backtest_costs(self.engine_costs)
        validation = load_validation()
        # T-2346: the managed exit is flat by the one plan exit (params.load_params injects early_exit.yaml's spec)
        engine = config.get("engine") or {}
        # T-2735: the staged buy-stop fill rule (backtest.yaml engine.fills.stop_entry) travels with the labelling
        self.labelling = {**(validation.get("labelling") or {}),
                          "plan_exit_spec": (self.params.get("plan_exit") or {}).get("spec"),
                          "stop_entry": (engine.get("fills") or {}).get("stop_entry", "at_trigger")}
        self.horizon = int(self.labelling.get("horizon_sessions", 2))
        self.lots = int(engine.get("lots", 1))
        self.model = modelled_settings(config)
        self.equity = engine.get("equity") or {}
        self.families = set(engine.get("families") or list(STAGED.values()) + list(INTRADAY.values()))
        self.rate = float(self.model.get("risk_free_rate", market_rates.risk_free_rate()))   # T-377: dated config value
        self.members_memo: dict = {}   # T-971: point-in-time universe per session cutoff (shared by every stock)


def iv_inputs(ctx, session: date) -> tuple[list[Bar], list[Bar]]:
    """T-2735: (NIFTY 50 daily bars, INDIA VIX daily bars) before ``session``, for ``modelled_iv`` (memoised on ctx)."""
    memo = ctx.__dict__.setdefault("iv_memo", {})
    if "series" not in memo:
        cache, fetch = getattr(ctx, "cache", None), (getattr(ctx, "config", None) or {}).get("fetch") or {}
        market = cache.daily(nse_symbol("NIFTY", ctx.config)) if cache is not None else []
        vix = cache.daily(fetch["vix_symbol"]) if cache is not None and fetch.get("vix_symbol") else []
        memo["series"] = (market, [b.session for b in market], vix, [b.session for b in vix])
    market, m_days, vix, v_days = memo["series"]
    return market[:bisect_left(m_days, session)], vix[:bisect_left(v_days, session)]


NO_POINT_IN_TIME_FO_LIST = "NO_POINT_IN_TIME_FO_LIST"
FO_SNAPSHOT, FO_INDEX, FO_CURRENT = "NFO_CATALOGUE_SNAPSHOT", "INDEX_FO_SINCE", "CURRENT_LIST_SURVIVORSHIP"
FO_MONTHLY = FO_LIST_MONTHLY


def fo_member(ctx, underlying: str, session: date) -> tuple[bool | None, str | None]:
    """T-2735 point 5 (diagnosis stage 1: the MODELLED layer used TODAY's F&O list for every year back to 2016):
    (was ``underlying`` derivatives-eligible at ``session``'s open, basis), point in time, from backtest.yaml
    engine.modelled.fo_membership:
    - an index with an ``index_since`` row: a member from that date (INDEX_FO_SINCE);
    - otherwise the NFO catalogue snapshot in force at the open (``Cache.contracts(as_of)``; NFO_CATALOGUE_SNAPSHOT);
    - T-2756: no snapshot, and the session is in ``monthly_list``'s range: the latest monthly NSE list at or before the
      session (FO_LIST_MONTHLY: a join or an exit can be up to about a month off);
    - no snapshot that early and no list: ``missing_history`` exclude -> (None, None), the session is NOT_EVALUATED
      (NO_POINT_IN_TIME_FO_LIST); current_list -> today's list, labelled CURRENT_LIST_SURVIVORSHIP (a sensitivity
      run only, never the default). No membership block = the old behaviour (today's list, labelled)."""
    spec = (getattr(ctx, "model", None) or {}).get("fo_membership")
    if not spec:
        return True, FO_CURRENT
    since = (spec.get("index_since") or {}).get(underlying)
    if since is not None:
        return session >= date.fromisoformat(str(since["from"])), FO_INDEX
    memo = ctx.__dict__.setdefault("fo_memo", {})
    if session not in memo:
        cutoff = datetime.combine(session, shared.session.grid_open(session), IST)
        memo[session] = ctx.cache.contracts(as_of=cutoff)
    snapshot = memo[session]
    if snapshot:
        return underlying in snapshot, FO_SNAPSHOT
    monthly = spec.get("monthly_list") or {}
    if monthly and session <= date.fromisoformat(str(monthly["until"])):
        fo_list = fo_monthly_list(monthly)
        members = fo_list.in_force(session) if fo_list is not None else None
        if members is not None:
            return underlying in members, FO_MONTHLY
    if spec.get("missing_history", "exclude") == "current_list":
        return True, FO_CURRENT
    return None, None


def listed_at_open(ctx, underlying: str, session: date) -> list[Contract]:
    """T-2903: ``underlying``'s contracts in the NFO catalogue snapshot in force at ``session``'s open (never a later
    one; [] before the first snapshot), memoised per session on ``ctx`` (the same snapshot ``fo_member`` reads)."""
    memo = ctx.__dict__.setdefault("fo_memo", {})
    if session not in memo:
        cutoff = datetime.combine(session, shared.session.grid_open(session), IST)
        memo[session] = ctx.cache.contracts(as_of=cutoff)
    return list((memo[session] or {}).get(underlying) or [])


def market_bars(ctx, interval: str, session: date) -> list[Bar] | None:
    """T-1006: the market index's bars (staged.loss_filters.market_agrees.index_underlying, NIFTY) of ``session`` at
    ``interval`` ("5minute" | "minute"), presented like the underlying's (``as_last_minute``), memoised on ``ctx``.
    None when the market filter is off or the cache has no such session (the filter then fails closed)."""
    cfg = loss_filters.settings(getattr(ctx, "staged", None) or {}).get("market_agrees")
    cache = getattr(ctx, "cache", None)
    if not cfg or cache is None:
        return None
    memo = ctx.__dict__.setdefault("market_memo", {})
    if interval not in memo:
        name = nse_symbol(str(cfg.get("index_underlying", "NIFTY")), getattr(ctx, "config", None) or {})
        raw = intraday_bars(cache, interval, name)[0] if interval != "minute" else cache.bars("minute", name)
        memo[interval] = by_session(raw or [])
    bars = memo[interval].get(session)
    return as_last_minute(bars, INTERVAL_MINUTES[interval]) if bars else None


def staged_params_for_bars(staged: dict, minutes: int) -> dict:
    """T-1007: the staged parameters for bars of ``minutes`` minutes. ``entry_rule: last_5m_high`` builds its reference
    from five consecutive 1-minute bars (``staged._five_minute_highs``); coarse bars presented as one "last minute"
    each (``as_last_minute``) never form such a bucket, so the watch-then-pullback entry (every index idea, and every
    stock idea that is not an immediate volume-surge entry) could never fire in a coarse-bar backtest. On 5-minute bars
    each bar IS a completed 5-minute bucket, so the reference is the last bar's high (``recent_minutes_high`` over one
    bar): the same price the live rule takes. For other bar sizes the same rule is the nearest available (the last
    completed bar's high), labelled by the caller's data_basis."""
    if minutes <= 1 or staged.get("entry_rule") != "last_5m_high":
        return staged
    return {**staged, "entry_rule": "recent_minutes_high", "recent_minutes": 1}


def _staged_ideas(ctx: Context, underlying: str, prev: DailyContext, bars: list[Bar], contracts: list[Contract],
                  option_bars: Callable[[Contract], list[Bar]], profile=None, minutes: int = 1,
                  market_bars: list[Bar] | None = None) -> list:
    symbol = "NIFTY 50" if underlying == "NIFTY" else underlying
    return simulate_staged(symbol, prev, bars, contracts, option_bars, staged_params_for_bars(ctx.staged, minutes),
                           volume_profile=profile, market_bars=market_bars,
                           costs=getattr(ctx, "engine_costs", None) or ctx.costs)


def _loss_filtered(idea):
    """T-1006: (would-be activation time, IDEA event, cancel event) of an idea the loss filters cancelled, else None."""
    plan = next((e for e in idea.events if e.type == "IDEA"), None)
    last = idea.events[-1] if idea.events else None
    if plan is None or last is None or last.type != "IDEA_CANCELLED" or last.detail.get("reason") != loss_filters.REASON:
        return None
    return last.at, plan, last


def _loss_filter_fields(event) -> dict:
    """T-1006: the loss-filter verdict a trade row carries (failed filter names, comma-joined; empty = all passed)."""
    lf = (event.detail or {}).get(loss_filters.DETAIL_KEY)
    return {} if not lf else {"loss_filters_mode": lf["mode"], "loss_filters_failed": ",".join(lf["failed"])}


def _volume_profile(sessions_bars: dict, sessions: list[date], session: date, params: dict,
                    profiles: SessionProfiles | None = None):
    """T-876: the time-of-day volume profile from the last ``relative_volume.sessions`` sessions before ``session`` of
    the same underlying series (None = unknown: no intraday option signal / no immediate staged entry). T-1753: the
    caller passes one ``SessionProfiles`` per series, so each session's slot totals are summed once, not per session."""
    if profiles is None:
        profiles = SessionProfiles(sessions_bars, params, sessions)
    return profiles.profile(session)


def _activated(idea) -> tuple[datetime, Any] | None:
    plan = next((e for e in idea.events if e.type == "IDEA"), None)
    act = next((e for e in idea.events if e.type == "ACTIVATED"), None)
    if plan is None or act is None:
        return None
    return act.at, plan


def _record_rejection(rows: list[dict] | None, layer: str, interval: str, symbol: str, candidate: Any,
                      reason_code: str, reason: str, at: datetime | None = None,
                      counterfactual: dict | None = None) -> None:
    """Append one deterministic row for a concrete simulator candidate rejected by a backtest filter.

    This deliberately does not turn a missing signal into a candidate: only an object emitted by an idea/signal
    simulator can be recorded. The optional sink keeps existing engine return types and callers unchanged.
    """
    if rows is None:
        return
    value = candidate.get if isinstance(candidate, dict) else lambda key, default=None: getattr(candidate, key, default)
    when = at or value("entry_at") or value("confirmed_at")
    family = str(value("family", "") or "")
    side = str(value("side", "") or "")
    inputs = {}
    for key in ("idea_id", "kind", "horizon", "opened_session", "entry_at", "entry", "stop", "targets",
                "status", "underlying_invalidation", "score", "contract", "reasons", "setup", "spot",
                "invalidation", "opening_high", "opening_low", "prev_high", "prev_low", "vwap", "volume_ratio"):
        item = value(key)
        if item is not None:
            inputs[key] = item
    events = value("events")
    if events:
        inputs["events"] = [{"event_id": getattr(event, "event_id", None),
                             "type": getattr(event, "type", None),
                             "at": getattr(event, "at", None),
                             "price": getattr(event, "price", None),
                             "detail": getattr(event, "detail", None)} for event in events]
    identity = "|".join((layer, interval, symbol, str(value("idea_id", "") or ""), family, side,
                         when.isoformat() if when else "", reason_code))
    rows.append({"candidate_id": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16],
                 "layer": layer, "interval": interval, "symbol": symbol, "family": family, "side": side,
                 "session": (when.astimezone(IST).date().isoformat() if when else None),
                 "at": when.isoformat() if when else None, "record_type": "CANDIDATE_REJECTED", "status": "REJECTED",
                 "reason_code": reason_code, "reason": reason, "inputs": inputs,
                 # T-1006: the labelled trade the rule would have made (study data only; never in stats or the gate)
                 **({"counterfactual": counterfactual} if counterfactual is not None else {})})


NO_POINT_IN_TIME_CATALOGUE = "NO_POINT_IN_TIME_CATALOGUE"
NOT_LISTED_AT_SESSION = "NOT_LISTED_AT_SESSION"
NO_POINT_IN_TIME_UNIVERSE = "NO_POINT_IN_TIME_UNIVERSE"
CONTRACT_NOT_CAPTURED = "CONTRACT_NOT_CAPTURED"
NO_REPLAY_BARS = "NO_REPLAY_BARS"
FO_MEMBER_NOT_REPLAYED = "FO_MEMBER_NOT_REPLAYED"
NO_VOLUME_HISTORY = "NO_VOLUME_HISTORY"
UNVERIFIED_CALENDAR = "UNVERIFIED_CALENDAR"
PREVIOUS_SESSION_MISSING = "PREVIOUS_SESSION_MISSING"
NOT_EVALUATED_REASONS = {
    PREVIOUS_SESSION_MISSING: "the daily bars lack the exchange's previous session (a hole in the history), so the "
                              "previous close, ATR and levels are unknown; an older session is never used instead",
    NO_VOLUME_HISTORY: "INTRADAY families not testable: no volume history. The underlying's historical bars carry no "
                       "volume (NSE index candles), so session VWAP and relative volume do not exist, while the live "
                       "scanner uses the near-month future's volume. Needs near-month futures 1-/5-minute history "
                       "(lead decision A2, deferred); volume is never faked",
    UNVERIFIED_CALENDAR: "INTRADAY families not testable: no verified NSE holiday list covers the session (config/"
                         "market_calendar.json), so the session open is unknown and the signal fails closed",
    NO_POINT_IN_TIME_CATALOGUE: "no NFO catalogue snapshot existed by the session open (snapshots start later); "
                                "a later catalogue is never used, so the session is not evaluated",
    NOT_LISTED_AT_SESSION: "the underlying is not in the NFO catalogue snapshot or monthly NSE F&O list in force at the "
                           "session open",
    NO_POINT_IN_TIME_UNIVERSE: "no NIFTY Total Market snapshot, CM bhavcopy liquidity universe or stored daily bar universe "
                               "(from 1 Oct 2025) existed for the session open; a later universe is never used, so the "
                               "session is not evaluated",
    CONTRACT_NOT_CAPTURED: "the family's strike rule picked a contract (strike or expiry) whose bars were never "
                           "captured; another strike is never substituted, so the session is not evaluated",
    NO_REPLAY_BARS: "in the point-in-time liquidity universe that session, but no replay bars are cached for the stock "
                    "(delisted or never fetched); counted so the universe is not survivors only",
    NO_POINT_IN_TIME_FO_LIST: "no point-in-time F&O list covers the session (NFO catalogue snapshots start 14 Oct 2026, "
                              "monthly NSE F&O lists 1 Oct 2025), so whether the stock was derivatives-eligible is "
                              "unknown; today's list is never used, so the session is not evaluated",
    FO_MEMBER_NOT_REPLAYED: "on the monthly NSE F&O list that session, but no longer in today's NFO catalogue, so the "
                            "modelled layer does not replay it (no current lot); counted so the sample's survivors show",
}


def _record_not_evaluated(sink: dict | None, layer: str, symbol: str, session: date, reason_code: str) -> None:
    """Coverage gap: a (layer, symbol, session) the replay could not evaluate without look-ahead (17 Oct 2026: one
    such session aborted the whole nightly run). Aggregated per (layer, symbol, reason); never counted as a pass.
    A caller without a sink cannot record the gap, so it is refused (raised) rather than skipped silently."""
    if sink is None:
        raise ValueError(f"{layer} {symbol} {session.isoformat()}: {NOT_EVALUATED_REASONS[reason_code]}; "
                         "refusing a backtest that would use a later catalogue (pass a not_evaluated sink to record "
                         "and skip it)")
    if isinstance(sink, list):   # T-971: per-session events (a worker / the incremental store), aggregated later
        sink.append((layer, symbol, session.isoformat(), reason_code))
        return
    key = (layer, symbol, reason_code)
    row = sink.get(key)
    day = session.isoformat()
    if row is None:
        sink[key] = {"layer": layer, "symbol": symbol, "status": "NOT_EVALUATED", "reason_code": reason_code,
                     "reason": NOT_EVALUATED_REASONS[reason_code], "sessions": 1, "from": day, "to": day}
        return
    row["sessions"] += 1
    row["from"], row["to"] = min(row["from"], day), max(row["to"], day)


def aggregate_not_evaluated(events: Iterable[tuple[str, str, str, str]], sink: dict) -> dict:
    """Fold per-session events (layer, symbol, session ISO, reason) into the per-(layer, symbol, reason) rows, in
    order: the same dict a serial run builds with ``_record_not_evaluated``."""
    for layer, symbol, day, reason in events:
        _record_not_evaluated(sink, layer, symbol, date.fromisoformat(day), reason)
    return sink


def not_evaluated_summary(rows: list[dict]) -> dict:
    """Run-summary block: totals by reason and layer plus the per-symbol rows (stats.json ``not_evaluated``)."""
    by_reason: dict[str, int] = {}
    by_layer: dict[str, int] = {}
    for r in rows:
        by_reason[r["reason_code"]] = by_reason.get(r["reason_code"], 0) + r["sessions"]
        by_layer[r["layer"]] = by_layer.get(r["layer"], 0) + r["sessions"]
    return {"status": "NOT_EVALUATED", "symbol_sessions": sum(r["sessions"] for r in rows),
            "symbols": len({(r["layer"], r["symbol"]) for r in rows}), "by_reason": by_reason, "by_layer": by_layer,
            "reasons": {code: NOT_EVALUATED_REASONS[code] for code in sorted(by_reason)},
            "rows": sorted(rows, key=lambda r: (r["layer"], r["symbol"], r["reason_code"]))}


def _contract_inputs(contract: Contract) -> dict:
    return {"tradingsymbol": contract.tradingsymbol, "instrument_token": contract.instrument_token,
            "underlying": contract.underlying, "expiry": contract.expiry.isoformat(), "strike": contract.strike,
            "option_type": contract.option_type, "lot_size": contract.lot_size}


Resume = Callable[[dict], "date | None"]


def _non_decreasing(values: list) -> bool:
    return all(a <= b for a, b in zip(values, values[1:]))


_PREVIOUS: dict[date, date] = {}


def previous_held(held: date, session: date) -> bool:
    """T-2797: the newest daily bar held before ``session`` (``held``) is the exchange's previous session
    (shared.session.previous_session); False when a session in between is missing from the daily series (a hole:
    2025-07-22 was missing in 680 of 750 daily series), so the day after it never takes an older session's close,
    ATR or levels as "the previous session". A bar on a day the calendar calls closed (a special session) is fine."""
    if session not in _PREVIOUS:
        _PREVIOUS[session] = shared.session.previous_session(session)
    return held >= _PREVIOUS[session]


def _mark(marks: list | None, day: date, trades: list, rejected: list | None) -> None:
    """T-971: output offsets per producing day, so the incremental store can keep exactly the outputs of the days
    before its resume point (the row fields themselves are never relied on for that)."""
    if marks is not None:
        marks.append((day.isoformat(), len(trades), len(rejected) if rejected is not None else 0))


def staged_order(plan) -> str:
    """T-2496: the entry order of a staged idea's IDEA event: "at" the market = MARKET, "above" a level = STOP."""
    return MARKET if (getattr(plan, "detail", None) or {}).get("condition") == "at" else STOP


def intraday_untestable(bars: list[Bar], session: date) -> str | None:
    """T-2496: why the INTRADAY families cannot be replayed on ``session`` (a NOT_EVALUATED reason code), or None.
    NO_VOLUME_HISTORY: the underlying bars carry no volume (every NSE index: Kite index candles have volume 0), so
    session VWAP and time-of-day relative volume do not exist; live uses the near-month future's volume instead.
    UNVERIFIED_CALENDAR: no verified NSE holiday list covers the day, so the session open is unknown and
    ``find_intraday_signal`` fails closed (the reason INTRADAY history started on 1 Jan 2026, the first verified year)."""
    if not any((b.volume or 0) > 0 for b in bars):
        return NO_VOLUME_HISTORY
    if shared.session.load().is_trading_day(session) is None:
        return UNVERIFIED_CALENDAR
    return None


def modelled_trades(ctx: Context, underlying: str, interval: str, regime: Callable[[date], str | None],
                    rejected_candidates: list[dict] | None = None, *, resume: Resume | None = None,
                    marks: list | None = None, not_evaluated: dict | list | None = None) -> list[dict]:
    """MODELLED layer for one underlying at one interval (5minute or minute).

    T-971 incremental use: ``resume(inputs)`` is called once the inputs are loaded and returns the first session to
    compute (None = all); earlier sessions are skipped entirely (the caller keeps their stored outputs; it only
    resumes where no earlier trade's horizon or busy window reaches, see ``backtest.core.incremental``)."""
    cache, model = ctx.cache, ctx.model
    symbol = nse_symbol(underlying, ctx.config)
    minutes = 5 if interval == "5minute" else 1
    # sessions only in the 1-minute archive join the long series as resampled 5-minute bars (T-1741: after the newest
    # cached session only with a full bar count, returned as filled)
    raw, filled = intraday_bars(cache, interval, symbol)
    daily = cache.daily(symbol)
    if not raw or len(daily) < 30:
        return []
    contexts = daily_contexts(symbol, daily)
    ctx_by_session = {c.session: c for c in contexts}
    sessions_bars = by_session(raw)
    sessions = sorted(sessions_bars)
    profiles = SessionProfiles(sessions_bars, ctx.params, sessions)   # T-1753
    daily_sessions = [c.session for c in contexts]
    daily_days = [b.session for b in daily]
    ordered = _non_decreasing(daily_sessions) and _non_decreasing(daily_days)
    since = resume({"series": raw, "daily": daily, "sessions": sessions}) if resume is not None else None
    trades: list[dict] = []
    busy_until: datetime | None = None
    ema_busy: datetime | None = None   # T-3021: the 44 EMA family's own, so adding it changes no other family's trades
    ema_signals: dict | None = None    # computed once, when the first session is computed (the whole series warms it up)
    for session in sessions:
        if since is not None and session < since:
            continue
        _mark(marks, session, trades, rejected_candidates)
        if ordered:   # T-971: bisect == the list filters below on sorted inputs (was O(n) per session)
            k = bisect_left(daily_sessions, session)
            if k == 0:
                continue
            prev = ctx_by_session[daily_sessions[k - 1]]
            daily_before = daily[:bisect_left(daily_days, session)]
        else:
            prior = [s for s in daily_sessions if s < session]
            if not prior:
                continue
            prev = ctx_by_session[prior[-1]]
            daily_before = [b for b in daily if b.session < session]
        if not previous_held(prev.session, session):   # T-2797: a hole before this session
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, MODELLED, underlying, session, PREVIOUS_SESSION_MISSING)
            continue
        # MODELLED is a synthetic premium estimate from the underlying bars. It does not
        # claim that these exact contracts were listed at the historical date, so it must
        # not require a point-in-time NFO catalogue. Use today's lot only for the explicitly
        # labelled rupee scale; the synthetic strike grid comes from the configured proxy.
        catalogue = cache.contracts().get(underlying, [])
        if not catalogue:
            raise ValueError(f"No current NFO catalogue entry for {underlying}; cannot scale modelled rupee results")
        # T-2735 point 5: only sessions on which the underlying was derivatives-eligible, point in time
        member, fo_basis = fo_member(ctx, underlying, session)
        if not member:
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, MODELLED, underlying, session,
                                      NOT_LISTED_AT_SESSION if member is False else NO_POINT_IN_TIME_FO_LIST)
            continue
        lot = catalogue[0].lot_size
        ref_spot = daily_before[-1].close
        found = modelled_iv(daily_before, *iv_inputs(ctx, session), model)   # T-2735: VIX level + spot path
        if found is None or prev.atr is None or prev.atr <= 0:   # T-369: ATR None = fewer than 14 sessions
            continue
        vol, iv_source = found
        bars = sessions_bars[session]
        spot0 = bars[0].open
        step, strike_basis = strike_step(underlying, session, ref_spot, spot0, model,   # T-2496: NSE interval
                                         lambda: listed_at_open(ctx, underlying, session))   # T-2903
        contracts = modelled_contracts(underlying, session, spot0, step, lot, model)
        lot_basis = lambda c: dated_lot(underlying, c.expiry, model, lot)[1]   # T-2496
        memo: dict[str, list[Bar]] = {}

        def session_premium(contract: Contract) -> list[Bar]:
            if contract.tradingsymbol not in memo:
                memo[contract.tradingsymbol] = premium_bars(bars, contract, vol, ctx.rate, minutes)
            return memo[contract.tradingsymbol]

        def family_bars(family: str) -> tuple[list[Bar], dict, list[date]]:
            """T-2735 point 4: the underlying bars a ``family`` trade is labelled on and its horizon fields."""
            win, count, plan_cut = family_window(ctx, family, sessions, session)
            return (cut_bars([b for s in win for b in sessions_bars[s]], plan_cut, minutes),
                    {**_horizon_fields(win, count), **bar_fill(filled, win)}, win)

        extra = {"iv": round(iv_level(vol), 4), "iv_source": iv_source, "regime": regime(session),
                 "data_basis": f"underlying {interval} bars, Black-Scholes premium; synthetic strike grid"
                              + ("" if minutes <= 1 else f"; pullback entry above the last completed {minutes}-minute bar high"),
                 "strike_basis": strike_basis, "strike_step": step, "fo_membership_basis": fo_basis}
        profile = _volume_profile(sessions_bars, sessions, session, ctx.params, profiles)   # T-876
        if ctx.families & set(STAGED.values()):
            engine_bars = as_last_minute(bars, minutes)
            shifted = lambda c: as_last_minute(session_premium(c), minutes)
            market = market_bars(ctx, interval, session)
            for idea in _staged_ideas(ctx, underlying, prev, engine_bars, contracts, shifted, profile, minutes, market):
                hit = _activated(idea)
                cut = _loss_filtered(idea) if hit is None else None
                if cut is not None and idea.family in ctx.families:
                    at, plan, ev = cut
                    contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                    horizon_bars, fields, _ = family_bars(idea.family)
                    labelled = premium_bars(horizon_bars, contract, vol, ctx.rate, minutes)
                    _record_rejection(rejected_candidates, MODELLED, interval, underlying, idea, loss_filters.REASON,
                                      ev.detail.get("why") or "loss filter", at, counterfactual=_trade(
                                          MODELLED, interval, underlying, idea.family, contract.option_type, session,
                                          at, plan.price, plan.detail["stop"], list(plan.detail["targets"]), contract,
                                          labelled, minutes, ctx.costs, ctx.labelling, ctx.lots,
                                          {**extra, **fields, **_loss_filter_fields(ev)},
                                          entry_order=staged_order(plan), lot_basis=lot_basis(contract)))
                    continue
                if hit is None:
                    _record_rejection(rejected_candidates, MODELLED, interval, underlying, idea,
                                      "NOT_ACTIVATED", "staged simulator emitted an idea without an ACTIVATED event")
                    continue
                if idea.family not in ctx.families:
                    _record_rejection(rejected_candidates, MODELLED, interval, underlying, idea,
                                      "FAMILY_NOT_SELECTED", "idea family is excluded by backtest.engine.families")
                    continue
                at, plan = hit
                contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                horizon_bars, fields, _ = family_bars(idea.family)
                labelled = premium_bars(horizon_bars, contract, vol, ctx.rate, minutes)
                act = next(e for e in idea.events if e.type == "ACTIVATED")
                trades.append(_trade(MODELLED, interval, underlying, idea.family, contract.option_type, session, at,
                                     plan.price, plan.detail["stop"], list(plan.detail["targets"]), contract,
                                     labelled, minutes, ctx.costs, ctx.labelling, ctx.lots,
                                     {**extra, **fields, **_loss_filter_fields(act)}, entry_order=staged_order(plan),
                                     lot_basis=lot_basis(contract)))
        def enter_on(signal, family: str, candidate: dict, busy: datetime | None, more: dict) -> datetime | None:
            """The one option entry of a same-day signal (the INTRADAY families, the 44 EMA family): -> the busy time."""
            at = signal.confirmed_at
            if busy is not None and at < busy:
                _record_rejection(rejected_candidates, MODELLED, interval, underlying, candidate,
                                  "BUSY_UNTIL", "a previous trade remains active through this signal time", at)
                return busy
            contract = choose_contract(contracts, signal.spot, signal.side, session, ctx.params)
            if contract is None:
                _record_rejection(rejected_candidates, MODELLED, interval, underlying, candidate,
                                  "NO_CONTRACT", "contract selection returned no contract", at)
                return busy
            entry_premium = premium_bars([signal.bar], contract, vol, ctx.rate, 5)[0].close
            levels = premium_levels(entry_premium, signal.spot, signal.invalidation, contract, at, ctx.params)
            if levels is None:
                _record_rejection(rejected_candidates, MODELLED, interval, underlying,
                                  {**candidate, "entry": entry_premium, "contract": _contract_inputs(contract)},
                                  "NO_LEVELS", "premium level builder returned no levels", at)
                return busy
            horizon_bars, fields, window = family_bars(family)
            labelled, cut = expiry_week_cut(premium_bars(horizon_bars, contract, vol, ctx.rate, minutes), contract,
                                            session, minutes)   # T-1610: same-day exit from E-4, as live
            trade = _trade(MODELLED, interval, underlying, family, signal.side, session, at,
                           levels.entry, levels.stop, list(levels.targets), contract, labelled, minutes, ctx.costs,
                           ctx.labelling, ctx.lots, {**extra, **fields, **cut, **more}, entry_order=MARKET,
                           lot_basis=lot_basis(contract))
            trades.append(trade)
            return (datetime.fromisoformat(trade["first_touch_at"]) if trade.get("first_touch_at")
                    else shared.session.fetch_end(session if cut else window[-1]).astimezone(IST))   # T-492

        if ema44.FAMILY in ctx.families:   # T-3021: the live rule's own signals; its own busy time, no other family's
            if not any((b.volume or 0) > 0 for b in bars):
                if not_evaluated is not None:
                    _record_not_evaluated(not_evaluated, MODELLED, underlying, session, NO_VOLUME_HISTORY)
            else:
                if ema_signals is None:
                    ema_signals = ema44.signals_by_session(symbol, raw, minutes)
                for sig in ema_signals.get(session, ()):
                    ema_busy = enter_on(sig, ema44.FAMILY, ema44.candidate(sig), ema_busy, ema44.fields(sig))

        def trial_rejected(family: str, why: str) -> None:
            _record_rejection(rejected_candidates, MODELLED, interval, underlying,
                              {"family": family, "entry_at": datetime.combine(session, datetime.min.time(), IST)},
                              "PREMIUM_UNAVAILABLE_OR_STALE", why)
        for idea, contract in trial_day_ideas(ctx, underlying, session, bars, sessions_bars, sessions, prev, interval,
                                              contracts, session_premium, trial_rejected):
            row = _walked_trade(MODELLED, interval, underlying, session, idea, contract, ctx.costs, ctx.labelling,
                                ctx.lots, {**extra, **_horizon_fields([session], 1), **bar_fill(filled, [session])})
            if row is not None:
                trades.append(row)
        if ctx.families & set(INTRADAY.values()):
            untestable = intraday_untestable(bars, session)   # T-2496: recorded, never silently 0 rows
            if untestable:
                if not_evaluated is not None:
                    _record_not_evaluated(not_evaluated, MODELLED, underlying, session, untestable)
                continue
            five = bars if minutes == 5 else resample(bars, 5)
            signal = find_intraday_signal(prev, five, ctx.params, profile=profile)
            if signal is None:
                continue
            family = INTRADAY[signal.side]
            candidate = {"family": family, "side": signal.side, "confirmed_at": signal.confirmed_at,
                         "spot": signal.spot, "entry": signal.spot, "invalidation": signal.invalidation,
                         "opening_high": signal.opening_high, "opening_low": signal.opening_low,
                         "prev_high": signal.prev_high, "prev_low": signal.prev_low, "vwap": signal.vwap,
                         "volume_ratio": signal.volume_ratio, "reasons": list(signal.reasons)}
            if family not in ctx.families:
                _record_rejection(rejected_candidates, MODELLED, interval, underlying, candidate,
                                  "FAMILY_NOT_SELECTED", "signal family is excluded by backtest.engine.families")
                continue
            busy_until = enter_on(signal, family, candidate, busy_until, {})
    return trades


# ── T-1583: point-in-time option catalogue from the captured contracts ───────────────────────────────────────────

UNCAPTURED = "~UNCAPTURED"
CATALOGUE_SNAPSHOT, CATALOGUE_TRADED = "NFO_CATALOGUE_SNAPSHOT", "TRADED_CONTRACTS"
CHAIN_SPAN = 0.25   # placeholder strikes cover +-25 % of the previous close: wider than any strike rule reaches


def traded_catalogue(captured: list[Contract], first_bar: Callable[[Contract], "Bar | None"],
                     session: date) -> list[Contract]:
    """The captured contracts evidenced as listed at ``session``'s open: a contract that traded was listed, and stays
    listed until its expiry. The evidence must be known at the open: a bar on an earlier session, or a bar in the
    opening minute itself (a strike first seen later that day may have been added intraday, so it waits a session)."""
    open_at = shared.session.fetch_start(session).astimezone(IST)
    out = []
    for contract in captured:
        if contract.expiry < session:
            continue
        first = first_bar(contract)
        if first is not None and (first.session < session or (first.session == session and first.ts <= open_at)):
            out.append(contract)
    return out


def captured_step(captured: list[Contract]) -> float | None:
    """The strike interval the captured strikes show (the smallest gap between strikes of one expiry and side)."""
    chains: dict[tuple, set[float]] = {}
    for c in captured:
        chains.setdefault((c.expiry, c.option_type), set()).add(float(c.strike))
    gaps = []
    for strikes in chains.values():
        ordered = sorted(strikes)
        gaps += [round(b - a, 4) for a, b in zip(ordered, ordered[1:])]
    return min((g for g in gaps if g > 0), default=None)


def complete_chain(listed: list[Contract], step: float | None, underlying: str, session: date, spot: float,
                   model: dict) -> list[Contract]:
    """``listed`` plus an UNCAPTURED placeholder for every strike and expiry the exchange would also have listed (the
    strike grid at ``step``, the expiry calendar up to the farthest listed expiry), so the family's own strike rule
    chooses on the full chain. A pick that lands on a placeholder is NOT_EVALUATED: the nearest captured strike or a
    later captured expiry is never used in its place."""
    if not listed:
        return []
    farthest = max(c.expiry for c in listed)
    expiries = {c.expiry for c in listed} | {e for e in modelled_expiries(underlying, session, model) if e <= farthest}
    have = {(c.expiry, float(c.strike), c.option_type) for c in listed}
    strikes = {float(c.strike) for c in listed}
    if step:
        anchor = float(listed[0].strike)
        lo, hi = min(min(strikes), spot * (1 - CHAIN_SPAN)), max(max(strikes), spot * (1 + CHAIN_SPAN))
        first, last = math.ceil((lo - anchor) / step - 1e-9), math.floor((hi - anchor) / step + 1e-9)
        strikes |= {round(anchor + i * step, 2) for i in range(first, last + 1) if anchor + i * step > 0}
    lot = listed[0].lot_size
    out = list(listed)
    for expiry in sorted(expiries):
        for strike in sorted(strikes):
            for side in ("CE", "PE"):
                if (expiry, strike, side) not in have:
                    name = f"{underlying}{expiry:%y%b%d}{strike:g}{side}".upper()
                    out.append(Contract(f"{name}{UNCAPTURED}", 0, underlying, expiry, strike, side, lot))
    return out


def real_option_trades(ctx: Context, underlying: str, regime: Callable[[date], str | None],
                       rejected_candidates: list[dict] | None = None,
                       not_evaluated: dict | None = None) -> list[dict]:
    """REAL_OPTION layer: the engines on real 1-minute premiums of live (catalogued) contracts.

    Point in time: a session is replayed only on the catalogue snapshot in force at its open. Before the first
    snapshot (T-1583) the catalogue is the captured contracts evidenced as listed at that open (``traded_catalogue``)
    completed with UNCAPTURED placeholders (``complete_chain``); a session whose rule picks a placeholder is
    NOT_EVALUATED (CONTRACT_NOT_CAPTURED). A session with neither is NOT_EVALUATED (recorded in ``not_evaluated`` with
    its reason) and skipped; a later catalogue is never used."""
    cache = ctx.cache
    symbol = nse_symbol(underlying, ctx.config)
    minutes_bars = cache.bars("minute", symbol)
    daily = cache.daily(symbol)
    if not minutes_bars or not daily:
        return []
    contexts = daily_contexts(symbol, daily)
    daily_sessions = [c.session for c in contexts]
    ctx_by_session = {c.session: c for c in contexts}
    sessions_bars = by_session(minutes_bars)
    sessions = sorted(sessions_bars)
    profiles = SessionProfiles(sessions_bars, ctx.params, sessions)   # T-1753
    loaded: dict[str, list[Bar]] = {}
    current: dict = {"session": None}
    uncaptured: set[date] = set()

    def option_bars(contract: Contract) -> list[Bar]:
        if contract.tradingsymbol.endswith(UNCAPTURED):   # the rule picked a contract that was never captured
            if current["session"] is not None:
                uncaptured.add(current["session"])
            return []
        if contract.tradingsymbol not in loaded:
            loaded[contract.tradingsymbol] = cache.option_minutes(contract.tradingsymbol)
        return loaded[contract.tradingsymbol]

    contracts_by_session: dict[date, list[Contract]] = {}
    first_option = None
    files: dict[str, bool] = {}   # T-971: one existence check per contract, not one per contract per session

    def has_file(tradingsymbol: str) -> bool:
        if tradingsymbol not in files:
            files[tradingsymbol] = _has_file(cache, tradingsymbol)
        return files[tradingsymbol]

    captured_of = getattr(cache, "captured_contracts", None)
    captured = [c for c in (captured_of() if captured_of else {}).get(underlying, []) if has_file(c.tradingsymbol)]
    step = captured_step(captured)
    basis: dict[date, str] = {}

    def first_bar(contract: Contract) -> Bar | None:
        bars = option_bars(contract)
        return bars[0] if bars else None

    for session in sessions:
        cutoff = datetime.combine(session, shared.session.grid_open(session), IST)
        snapshot = cache.contracts(as_of=cutoff)
        catalogue = snapshot.get(underlying, [])
        basis[session] = CATALOGUE_SNAPSHOT
        if not snapshot and captured:   # T-1583: no snapshot yet: the contracts evidenced as listed at this open
            listed = traded_catalogue(captured, first_bar, session)
            k = bisect_left(daily_sessions, session)
            spot = daily[k - 1].close if k else (sum(c.strike for c in listed) / len(listed) if listed else 0.0)
            catalogue = complete_chain(listed, step, underlying, session, spot, getattr(ctx, "model", None) or {})
            basis[session] = CATALOGUE_TRADED
        if not catalogue:
            _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session,
                                  NOT_LISTED_AT_SESSION if snapshot else NO_POINT_IN_TIME_CATALOGUE)
            continue
        contracts_by_session[session] = catalogue
        for contract in catalogue:  # only contracts listed at that session's open can enter the replay
            if contract.tradingsymbol.endswith(UNCAPTURED):
                continue
            bars = option_bars(contract) if contract.tradingsymbol in loaded or has_file(contract.tradingsymbol) else []
            if bars:
                first_option = min(first_option or bars[0].session, bars[0].session)
    if first_option is None:
        return []
    trades: list[dict] = []
    busy_until: datetime | None = None
    ema_busy: datetime | None = None   # T-3021: the 44 EMA family's own, so adding it changes no other family's trades
    ema_signals: dict | None = None
    for session in sessions:
        contracts = contracts_by_session.get(session)
        if session < first_option or contracts is None:   # None: NOT_EVALUATED above (no point-in-time catalogue)
            continue
        prior = [s for s in daily_sessions if s < session]
        if not prior:
            continue
        prev = ctx_by_session[prior[-1]]
        if not previous_held(prev.session, session):   # T-2797: a hole before this session
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, PREVIOUS_SESSION_MISSING)
            continue
        bars = sessions_bars[session]
        current["session"] = session   # a placeholder asked for from here on makes this session CONTRACT_NOT_CAPTURED
        base = {"iv_source": "MARKET", "regime": regime(session), "data_basis": "real Kite option 1-minute bars",
                "catalogue_basis": basis[session]}

        def family_premium(contract: Contract, family: str, day: date = session) -> tuple[list[Bar], dict, date]:
            """T-2735 point 4: the recorded premium bars a ``family`` trade is labelled on, its horizon fields and
            its last labelling session."""
            win, count, plan_cut = family_window(ctx, family, sessions, day)
            series = cut_bars([b for b in option_bars(contract) if day <= b.session <= win[-1]], plan_cut, 1)
            return series, _horizon_fields(win, count), win[-1]
        profile = _volume_profile(sessions_bars, sessions, session, ctx.params, profiles)   # T-876
        if ctx.families & set(STAGED.values()):
            for idea in _staged_ideas(ctx, underlying, prev, bars, contracts, option_bars, profile,
                                      market_bars=market_bars(ctx, "minute", session)):
                hit = _activated(idea)
                cut = _loss_filtered(idea) if hit is None else None
                if cut is not None and idea.family in ctx.families:
                    at, plan, ev = cut
                    contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                    premium, fields, _ = family_premium(contract, idea.family)
                    _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, idea, loss_filters.REASON,
                                      ev.detail.get("why") or "loss filter", at, counterfactual=_trade(
                                          REAL_OPTION, "minute", underlying, idea.family, contract.option_type,
                                          session, at, plan.price, plan.detail["stop"], list(plan.detail["targets"]),
                                          contract, premium, 1, ctx.costs, ctx.labelling, ctx.lots,
                                          {**base, **fields, **_loss_filter_fields(ev)}, entry_order=staged_order(plan)))
                    continue
                if hit is None:
                    _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, idea,
                                      "NOT_ACTIVATED", "staged simulator emitted an idea without an ACTIVATED event")
                    continue
                if idea.family not in ctx.families:
                    _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, idea,
                                      "FAMILY_NOT_SELECTED", "idea family is excluded by backtest.engine.families")
                    continue
                at, plan = hit
                contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                if contract.tradingsymbol.endswith(UNCAPTURED):
                    uncaptured.add(session)
                    _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, idea,
                                      CONTRACT_NOT_CAPTURED, NOT_EVALUATED_REASONS[CONTRACT_NOT_CAPTURED], at)
                    continue
                premium, fields, _ = family_premium(contract, idea.family)
                act = next(e for e in idea.events if e.type == "ACTIVATED")
                trades.append(_trade(REAL_OPTION, "minute", underlying, idea.family, contract.option_type, session,
                                     at, plan.price, plan.detail["stop"], list(plan.detail["targets"]), contract,
                                     premium, 1, ctx.costs, ctx.labelling, ctx.lots,
                                     {**base, **fields,
                                      "months_to_expiry": round((contract.expiry - session).days / 30, 1),
                                      **_loss_filter_fields(act)}, entry_order=staged_order(plan)))
        def enter_on(signal, family: str, candidate: dict, busy: datetime | None, more: dict) -> datetime | None:
            """The one recorded-premium entry of a same-day signal (INTRADAY, the 44 EMA family): -> the busy time."""
            at = signal.confirmed_at
            if busy is not None and at < busy:
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, candidate,
                                  "BUSY_UNTIL", "a previous trade remains active through this signal time", at)
                return busy
            contract = choose_contract(contracts, signal.spot, signal.side, session, ctx.params)
            if contract is None:
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, candidate,
                                  "NO_CONTRACT", "contract selection returned no contract", at)
                return busy
            if contract.tradingsymbol.endswith(UNCAPTURED):   # T-1583: never another strike in its place
                uncaptured.add(session)
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying,
                                  {**candidate, "contract": _contract_inputs(contract)}, CONTRACT_NOT_CAPTURED,
                                  NOT_EVALUATED_REASONS[CONTRACT_NOT_CAPTURED], at)
                return busy
            series, fields, last_day = family_premium(contract, family)
            known = [b for b in series if b.ts + timedelta(minutes=1) <= at]
            if not known or at - (known[-1].ts + timedelta(minutes=1)) > timedelta(minutes=15):
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying,
                                  {**candidate, "contract": _contract_inputs(contract),
                                   "known_premium_bars": len(known),
                                   "latest_known_premium_at": known[-1].ts.isoformat() if known else None},
                                  "PREMIUM_UNAVAILABLE_OR_STALE",
                                  "no closed premium bar is available at the signal time or it is over 15 minutes old", at)
                return busy
            levels = premium_levels(known[-1].close, signal.spot, signal.invalidation, contract, at, ctx.params)
            if levels is None:
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying,
                                  {**candidate, "entry": known[-1].close, "contract": _contract_inputs(contract)},
                                  "NO_LEVELS", "premium level builder returned no levels", at)
                return busy
            series, cut = expiry_week_cut(series, contract, session, 1)   # T-1610: same-day exit from E-4, as live
            trade = _trade(REAL_OPTION, "minute", underlying, family, signal.side, session, at,
                           levels.entry, levels.stop, list(levels.targets), contract, series, 1, ctx.costs,
                           ctx.labelling, ctx.lots,
                           {**base, **fields, "months_to_expiry": round((contract.expiry - session).days / 30, 1),
                            **cut, **more},
                           entry_order=MARKET)
            trades.append(trade)
            return (datetime.fromisoformat(trade["first_touch_at"]) if trade.get("first_touch_at")
                    else shared.session.fetch_end(session if cut else last_day).astimezone(IST))   # T-492

        if ema44.FAMILY in ctx.families:   # T-3021: the live rule on recorded premiums; its own busy time
            if not any((b.volume or 0) > 0 for b in bars):
                if not_evaluated is not None:
                    _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, NO_VOLUME_HISTORY)
            else:
                if ema_signals is None:
                    ema_signals = ema44.signals_by_session(symbol, minutes_bars, 1)
                for sig in ema_signals.get(session, ()):
                    ema_busy = enter_on(sig, ema44.FAMILY, ema44.candidate(sig), ema_busy, ema44.fields(sig))

        def trial_rejected(family: str, why: str) -> None:
            _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying,
                              {"family": family, "entry_at": datetime.combine(session, datetime.min.time(), IST)},
                              "PREMIUM_UNAVAILABLE_OR_STALE", why)
        for idea, contract in trial_day_ideas(ctx, underlying, session, bars, sessions_bars, sessions, prev, "minute",
                                              contracts, option_bars, trial_rejected):
            row = _walked_trade(REAL_OPTION, "minute", underlying, session, idea, contract, ctx.costs, ctx.labelling,
                                ctx.lots, {**base, **_horizon_fields([session], 1),
                                           "months_to_expiry": round((contract.expiry - session).days / 30, 1)})
            if row is not None:
                trades.append(row)
        if ctx.families & set(INTRADAY.values()):
            untestable = intraday_untestable(bars, session)   # T-2496: recorded, never silently 0 rows
            if untestable:
                if not_evaluated is not None:
                    _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, untestable)
                continue
            signal = find_intraday_signal(prev, resample(bars, 5), ctx.params, profile=profile)
            if signal is None:
                continue
            family = INTRADAY[signal.side]
            candidate = {"family": family, "side": signal.side, "confirmed_at": signal.confirmed_at,
                         "spot": signal.spot, "entry": signal.spot, "invalidation": signal.invalidation,
                         "opening_high": signal.opening_high, "opening_low": signal.opening_low,
                         "prev_high": signal.prev_high, "prev_low": signal.prev_low, "vwap": signal.vwap,
                         "volume_ratio": signal.volume_ratio, "reasons": list(signal.reasons)}
            if family not in ctx.families:
                _record_rejection(rejected_candidates, REAL_OPTION, "minute", underlying, candidate,
                                  "FAMILY_NOT_SELECTED", "signal family is excluded by backtest.engine.families")
                continue
            busy_until = enter_on(signal, family, candidate, busy_until, {})
    current["session"] = None
    for session in sorted(uncaptured):
        _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, CONTRACT_NOT_CAPTURED)
    return trades


def _has_file(cache: Cache, tradingsymbol: str) -> bool:
    return any(p.is_file() for p in cache._paths("options_minute", tradingsymbol))


# ── EQUITY layer (T-225) ──────────────────────────────────────────────────────────────────────────────────────



def equity_costs(entry: float, exit: float, quantity: int, side: str, block: dict) -> dict:
    """Round-trip cash-equity costs (rupees) from one costs.yaml equity block (equity_intraday / equity_delivery).
    ``side`` BUY buys at ``entry`` and sells at ``exit``; SELL sells first at ``entry`` and buys back at ``exit``."""
    if side == "BUY":
        buy_value, sell_value = entry * quantity, exit * quantity
    else:
        buy_value, sell_value = exit * quantity, entry * quantity
    turnover = buy_value + sell_value
    brk = block.get("brokerage") or {}
    pct, cap = float(brk.get("pct_per_order", 0.0)), float(brk.get("cap_rupees_per_order", 0.0))

    def per_order(value: float) -> float:
        fee = value * pct / 100.0
        return min(fee, cap) if cap > 0 else fee
    brokerage = per_order(buy_value) + per_order(sell_value)
    stt = (sell_value * float(block.get("stt_sell_pct", 0.0)) + buy_value * float(block.get("stt_buy_pct", 0.0))) / 100
    exchange = turnover * float(block.get("nse_txn_pct", 0.0)) / 100.0
    sebi = turnover * float(block.get("sebi_rupees_per_crore", 0.0)) / 1e7
    stamp = buy_value * float(block.get("stamp_buy_pct", 0.0)) / 100.0
    dp = float(block.get("dp_rupees_per_sell", 0.0))
    gst = (brokerage + exchange + sebi) * float(block.get("gst_pct", 0.0)) / 100.0
    slippage = turnover * float(block.get("slippage_pct_per_side", 0.0)) / 100.0
    statutory = brokerage + stt + exchange + sebi + stamp + dp + gst
    out = {"quantity": quantity, "buy_value": buy_value, "sell_value": sell_value, "brokerage": brokerage,
           "stt": stt, "exchange": exchange, "sebi": sebi, "stamp_duty": stamp, "dp": dp, "gst": gst,
           "slippage": slippage, "statutory_and_broker": statutory, "total": statutory + slippage}
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in out.items()}


def mirror_bars(bars: list[Bar], pivot: float) -> list[Bar]:
    """Reflect prices around ``pivot`` (p -> 2*pivot - p) so a short trade can use the long-only labeller."""
    f = lambda p: 2 * pivot - p
    return [Bar(b.ts, f(b.open), f(b.low), f(b.high), f(b.close), b.volume) for b in bars]


def label_equity(side: str, entry: float, stop: float, target: float, quantity: int, bars: list[Bar],
                 entry_at: datetime, costs: dict, labelling: dict, minutes: int) -> dict:
    """``label_option_trade`` (same T1/stop/ambiguous-bar rules) for a cash trade, with equity costs. A SELL is
    labelled on mirrored prices; costs use the real prices and the intraday or delivery block by holding period.

    T-2645: ``entry`` is the card's price (the trigger bar's close, known when that bar has closed at ``entry_at``);
    the trade fills as a market order at the next bar's open on the same IST day (MARKET, as the option layers since
    T-2496 / T-2735), never at the close the card was computed from. ``entry`` in the result is that fill,
    ``planned_entry`` the card's price."""
    short = side == "SELL"
    f = (lambda p: 2 * entry - p) if short else (lambda p: p)
    view = mirror_bars(bars, entry) if short else bars
    rules = {"ambiguous_bar_rule": labelling.get("ambiguous_bar_rule", "stop_first"), "bar_interval_minutes": minutes,
             "entry_order": MARKET}
    label = label_option_trade(entry, f(stop), [f(target)], quantity, view, entry_at, {}, rules, lots=1)
    if label["outcome"] == "NO_DATA":
        return {**label, "entry": entry, "planned_entry": entry, "cost_basis": None, "slippage_rupees": None}
    fill = round(f(label["entry"]), 2)
    exit_price = f(label["exit_price"])
    if label.get("first_touch_at"):
        exit_at = datetime.fromisoformat(label["first_touch_at"])
    else:
        exit_at = max(b.ts for b in bars) if bars else entry_at
    overnight = exit_at.astimezone(IST).date() > entry_at.astimezone(IST).date()
    basis = "equity_delivery" if overnight else "equity_intraday"
    cost = equity_costs(fill, exit_price, quantity, side, costs.get(basis) or {})
    gross = float(label["gross_rupees"])
    return {**label, "entry": fill, "planned_entry": entry, "exit_price": round(exit_price, 2), "stop": stop,
            "t1": target, "cost_rupees": cost["total"],
            "costs": cost, "net_rupees": round(gross - cost["total"], 2), "cost_basis": basis,
            "slippage_rupees": cost["slippage"]}


def _has_daily(cache: Cache, symbol: str) -> bool:
    return any(p.is_file() for p in cache._paths("day", symbol))


def equity_universe(ctx: "Context", symbols: list[str] | None = None) -> list[str]:
    """Stocks the EQUITY layer replays: every NIFTY Total Market snapshot's members plus (T-1582) every member of the
    point-in-time liquidity universe that has cached daily bars."""
    if symbols:
        return list(symbols)
    if ctx.equity.get("universe", "total_market") == "total_market":
        names = total_market_symbols(ctx.cache.root, ctx.config, all_snapshots=True)
        for extra in (liquidity_universe(ctx.cache.root, ctx.config), stored_universe(ctx.cache.root, ctx.config)):
            if extra is not None:   # T-2756: the stored universe's members hold daily bars by construction
                have = set(names)
                names = names + sorted(s for s in extra.runs if s not in have and _has_daily(ctx.cache, s))
        if names:
            return names
    return [u for u in ctx.cache.underlyings() if nse_symbol(u, ctx.config) == u]  # stocks only


def _stored_universe_stocks(ctx: "Context") -> list[str]:
    """Every stock whose daily bars the backtest holds: the Total Market snapshots and today's F&O underlyings."""
    names = set(total_market_symbols(ctx.cache.root, ctx.config, all_snapshots=True))
    names |= {u for u in ctx.cache.underlyings() if nse_symbol(u, ctx.config) == u}
    return sorted(s for s in names if _has_daily(ctx.cache, s))


def record_unreplayed_fo_members(ctx: "Context", replayed: list[str], sink: dict) -> None:
    """T-2756 survivorship: a stock on a monthly F&O list that has since left the NFO catalogue is not replayed by the
    MODELLED layer; each such session is NOT_EVALUATED (FO_MEMBER_NOT_REPLAYED), never dropped."""
    monthly = (ctx.model.get("fo_membership") or {}).get("monthly_list") or {}
    fo_list = fo_monthly_list(monthly)
    if fo_list is None or not fo_list.days:
        return
    have = set(replayed)
    until = date.fromisoformat(str(monthly["until"]))
    for session in Sessions().between(fo_list.days[0], until):
        for symbol in sorted(fo_list.in_force(session) - have):
            _record_not_evaluated(sink, MODELLED, symbol, session, FO_MEMBER_NOT_REPLAYED)


def record_unreplayed_members(ctx: "Context", stocks: list[str], sink: dict) -> None:
    """T-1582 survivorship: a liquidity-universe member on a session that used that universe (no Total Market
    snapshot by its open) but that the replay has no stock for is NOT_EVALUATED (NO_REPLAY_BARS), never dropped."""
    liquid = liquidity_universe(ctx.cache.root, ctx.config)
    if liquid is None:
        return
    replayed = set(stocks)
    used = [k for k, day in enumerate(liquid.days)
            if liquid.defined(day) and not _universe_members(ctx, datetime.combine(day, shared.session.grid_open(day), IST))]
    used_set = set(used)
    for symbol, spans in liquid.runs.items():
        if symbol in replayed:
            continue
        for a, b in spans:
            for k in range(a, b + 1):
                if k in used_set:
                    _record_not_evaluated(sink, EQUITY, symbol, liquid.days[k], NO_REPLAY_BARS)


def idea_span(idea) -> tuple[str, str | None]:
    """(entry day, close day or None while still open) of a simulated idea, IST dates (T-971 resume points)."""
    entry_day = idea.entry_at.astimezone(IST).date().isoformat()
    if getattr(idea, "status", "ACTIVE") == "ACTIVE":
        return entry_day, None
    events = list(getattr(idea, "events", None) or [])
    closed_at = max((e.at for e in events), default=idea.entry_at)
    return entry_day, closed_at.astimezone(IST).date().isoformat()


def _universe_members(ctx, cutoff: datetime) -> list[str]:
    """Point-in-time universe at ``cutoff``; memoised per cutoff on a real Context (T-971: it was re-read for every
    session of every stock, ~2,500 lookups per stock)."""
    memo = getattr(ctx, "members_memo", None)
    if memo is None:
        return total_market_symbols(ctx.cache.root, ctx.config, as_of=cutoff)
    if cutoff not in memo:
        memo[cutoff] = frozenset(total_market_symbols(ctx.cache.root, ctx.config, as_of=cutoff))
    return memo[cutoff]


def _record_no_replay_bars(ctx, survivors, symbol: str, held: set, since: date | None, sink) -> None:
    """T-2756: the sessions ``symbol`` is in the stored universe (and the CM universe does not decide) without bars."""
    if survivors is None or sink is None:
        return
    liquid = liquidity_universe(ctx.cache.root, ctx.config)
    for a, b in survivors.runs.get(symbol, ()):
        for day in survivors.days[a:b + 1]:
            if (survivors.defined(day) and day not in held and (since is None or day >= since)
                    and not (liquid is not None and liquid.defined(day))):
                _record_not_evaluated(sink, EQUITY, symbol, day, NO_REPLAY_BARS)


def equity_trades(ctx: "Context", symbol: str, regime: Callable[[date], str | None],
                  rejected_candidates: list[dict] | None = None, not_evaluated: dict | list | None = None, *,
                  resume: Resume | None = None, marks: list | None = None, spans: list | None = None) -> list[dict]:
    """EQUITY layer for one stock: the live equity engine on resampled bars, labelled with cash costs.

    T-971: ``resume`` as in ``modelled_trades`` (the simulator then starts at that session, which the caller only
    allows where no earlier idea is still open); ``spans`` receives every simulated idea's (entry day, close day)."""
    eq, cache = ctx.equity, ctx.cache
    source = str(eq.get("source_interval", "5minute"))
    source_minutes = INTERVAL_MINUTES[source]
    minutes = int(eq.get("bar_minutes", 15))
    # sessions only in the 1-minute archive join, resampled to the source interval; T-1741: after the newest cached
    # session only with a full bar count, else the evening Kite bars of the layer's own interval (labelled)
    raw, filled = intraday_bars(cache, source, symbol, coarse=f"{minutes}minute" if minutes > source_minutes else None)
    daily = cache.daily(symbol)
    root = getattr(cache, "root", None)
    survivors = stored_universe(root, ctx.config) if root and eq.get("universe", "total_market") == "total_market" else None
    if not raw or len(daily) < int(eq.get("min_daily_sessions", 60)):
        if not raw:   # T-2756: a stored-universe member without replay bars is counted, never dropped
            _record_no_replay_bars(ctx, survivors, symbol, set(), None, not_evaluated)
        return []
    bars = resample(raw, minutes)
    grouped = by_session(bars)
    sessions = sorted(grouped)
    since = resume({"series": bars, "daily": daily, "sessions": sessions}) if resume is not None else None
    run_sessions = sessions if since is None else [s for s in sessions if s >= since]
    _record_no_replay_bars(ctx, survivors, symbol, set(sessions), since, not_evaluated)
    eligible_sessions = None
    universe_basis: dict[date, str] = {}
    if eq.get("universe", "total_market") == "total_market":
        eligible_sessions = set()
        liquid = liquidity_universe(ctx.cache.root, ctx.config) if getattr(ctx.cache, "root", None) else None
        for session in run_sessions:
            cutoff = datetime.combine(session, shared.session.grid_open(session), IST)
            members = _universe_members(ctx, cutoff)
            if members:
                universe_basis[session] = "NIFTY_TOTAL_MARKET_SNAPSHOT"
                if symbol in members:
                    eligible_sessions.add(session)
                continue
            if liquid is not None and liquid.defined(session):   # T-1582: the house liquidity rule as of that open
                universe_basis[session] = "CM_BHAVCOPY_LIQUIDITY"
                if liquid.member(symbol, session):
                    eligible_sessions.add(session)
                continue
            if survivors is not None and survivors.defined(session):   # T-2756: labelled, counted apart, never certifies
                universe_basis[session] = STORED_DAILY_SURVIVORS
                if survivors.member(symbol, session):
                    eligible_sessions.add(session)
                continue
            # never a later universe: the session is NOT_EVALUATED, recorded, not eligible
            _record_not_evaluated(not_evaluated, EQUITY, symbol, session, NO_POINT_IN_TIME_UNIVERSE)
    # T-2797: no idea opens on the session after a hole in the daily bars (its "previous session" would be older)
    daily_days = sorted({b.session for b in daily})
    after_hole = set()
    for session in run_sessions:
        k = bisect_left(daily_days, session)
        if k and not previous_held(daily_days[k - 1], session):
            after_hole.add(session)
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, EQUITY, symbol, session, PREVIOUS_SESSION_MISSING)
    if after_hole:
        eligible_sessions = (set(run_sessions) if eligible_sessions is None else eligible_sessions) - after_hole
    notional = float(eq["notional_rupees"])
    trades: list[dict] = []
    # T-871: the backtest keeps measuring bearish (SELL) setups as RESEARCH; the live Equity section is BUY only
    ideas = simulate_equity(symbol, daily, bars, minutes, run_sessions, ctx.params,
                            eligible_sessions=eligible_sessions, allow_sell=True)
    for idea in ideas:
        if marks is not None or spans is not None:
            span = idea_span(idea)
            if spans is not None:
                spans.append(span)
            if marks is not None:
                marks.append((span[0], len(trades), len(rejected_candidates) if rejected_candidates is not None else 0))
        if idea.family not in ctx.families:
            _record_rejection(rejected_candidates, EQUITY, f"{minutes}minute", symbol, idea,
                              "FAMILY_NOT_SELECTED", "idea family is excluded by backtest.engine.families")
            continue
        if not idea.targets:
            _record_rejection(rejected_candidates, EQUITY, f"{minutes}minute", symbol, idea,
                              "NO_TARGETS", "equity idea has no target")
            continue
        if idea.opened_session not in grouped:
            _record_rejection(rejected_candidates, EQUITY, f"{minutes}minute", symbol, idea,
                              "NO_SESSION_BARS", "equity idea session has no replay bars")
            continue
        session = idea.opened_session
        # T-1581: the idea's own holding period (Flash 10, Short Term 63, an intraday cash short 1 session), the same
        # limit the live lifecycle closes it at; never the option labelling horizon
        span = time_limit_sessions(idea.horizon, ctx.params)
        window = horizon_sessions(sessions, session, span)
        horizon_bars = [b for s in window for b in grouped[s]]
        if idea.horizon == cash_short.HORIZON:   # T-2645: a cash short is flat by its square-off, as the live lane
            try:                                 # (simulate_equity: the last bar ending by the square-off time)
                horizon_bars = cut_bars(horizon_bars, cash_short.square_off_at(session, ctx.params), minutes)
            except ValueError:                   # square-off unknown: simulate_equity opened no short (T-1642)
                pass
        quantity = max(1, int(notional // idea.entry)) if idea.entry > 0 else 1
        label = label_equity(idea.side, idea.entry, idea.stop, idea.targets[0], quantity, horizon_bars,
                             idea.entry_at, ctx.costs, ctx.labelling, minutes)
        fill = label["entry"]   # T-2645: the next bar's open after the card (planned_entry: the card's price)
        trades.append({"quantity": quantity, "lot_size_basis": "NOTIONAL", "slippage_rupees": label["slippage_rupees"],
                       "risk_rupees": round(abs(fill - idea.stop) * quantity, 2),
                       "reward_rupees": round(abs(idea.targets[0] - fill) * quantity, 2),
                       "layer": EQUITY, "interval": f"{minutes}minute", "symbol": symbol, "family": idea.family,
                       "side": idea.side, "session": session.isoformat(), "entry_at": idea.entry_at.isoformat(),
                       "entry": fill, "planned_entry": idea.entry, "fill_basis": label.get("fill_basis"),
                       "stop": idea.stop, "t1": idea.targets[0], "lot_size": None,
                       "contract": None, "expiry": None, "strike": None, "outcome": label["outcome"],
                       "net_rupees": label["net_rupees"], "gross_rupees": label["gross_rupees"],
                       "cost_rupees": label["cost_rupees"], "time_to_t1_minutes": label["time_to_t1_minutes"],
                       "ambiguous": label["ambiguous"], "exit_reason": label.get("exit_reason"),
                       "first_touch_at": label.get("first_touch_at"), "cost_basis": label["cost_basis"],
                       "horizon": idea.horizon, "label_horizon": f"{span}_SESSIONS", "regime": regime(session),
                       "data_basis": f"stock {source} bars resampled to {minutes}-minute, cash P&L",
                       "universe_basis": universe_basis.get(session), **_horizon_fields(window, span),
                       **bar_fill(filled, window)})
    return trades


# ── regime cells (T-225) ──────────────────────────────────────────────────────────────────────────────────────

class RegimeContext:
    """Regime inputs for every trade, as of the previous close, from ``backtest.selection.regime`` (the live
    gate uses the same functions). Missing NIFTY or VIX history yields UNAVAILABLE in the key, never a guess."""

    def __init__(self, ctx: "Context") -> None:
        from backtest.selection import load_config as selection_config
        from backtest.selection.regime import atr_percentile_by_bar, before, trend, vix_state
        self._before, self._trend, self._vix_state, self._atr_pct = before, trend, vix_state, atr_percentile_by_bar
        self.ctx, self.cache = ctx, ctx.cache
        self.selection = selection_config()
        stats_cfg = ctx.config.get("stats") or {}
        fetch_cfg = ctx.config.get("fetch") or {}
        self.gate = ctx.config.get("gate_cache") or {}
        self.bench = self.cache.daily(stats_cfg.get("regime_benchmark", "NIFTY 50"))
        self.vix = self.cache.daily(fetch_cfg["vix_symbol"]) if fetch_cfg.get("vix_symbol") else []
        self._series: dict[str, tuple[list[date], list[int | None], list[float | None]]] = {}
        self.sectors = self._sectors()
        self.market = lru_cache(maxsize=None)(self._market)

    def _sectors(self) -> dict[str, str]:
        rel = (self.gate.get("peer") or {}).get("sector_catalogue")
        if not rel:
            return {}
        try:
            rows = json.loads((Path(self.cache.root) / rel).read_text(encoding="utf-8")).get("rows") or []
        except (OSError, ValueError):
            return {}
        return {str(r["symbol"]).strip(): str(r.get("industry") or "").strip() for r in rows if r.get("symbol")}

    def _market(self, session: date) -> dict:
        if self.bench:
            state = self._trend(self._before(self.bench, session), self.selection)
        else:
            state = {"trend": "UNAVAILABLE", "adx": None, "ema_slope_atr": None}
        vix = self._vix_state(self.vix, session, self.selection)
        return {"market_trend": state["trend"], "adx": state.get("adx"), "ema_slope_atr": state.get("ema_slope_atr"),
                "vix_level": vix["vix_level"], "vix_percentile": vix["vix_percentile"], "market_vol": vix["vix_status"]}

    def _symbol_series(self, symbol: str):
        if symbol not in self._series:
            daily = self.cache.daily(symbol)
            cfg = self.selection["regime"]
            closes = [b.close for b in daily]
            fast, slow = ema(closes, cfg["own_ema_fast"]), ema(closes, cfg["own_ema_slow"])
            signs: list[int | None] = []
            for i, close in enumerate(closes):  # == selection.regime.own_trend_sign(daily[:i + 1]) with enough bars
                if i + 1 < cfg["own_ema_slow"]:
                    signs.append(None)
                else:
                    signs.append(1 if close > fast[i] > slow[i] else -1 if close < fast[i] < slow[i] else 0)
            atr_cfg = self.gate.get("atr") or {}
            if atr_cfg:
                pct = self._atr_pct(daily, int(atr_cfg["percentile_lookback"]), int(atr_cfg["period"]))
            else:
                pct = [None] * len(daily)
            self._series[symbol] = ([b.session for b in daily], signs, pct)
        return self._series[symbol]

    def symbol_state(self, symbol: str, session: date) -> tuple[int | None, float | None]:
        """(own trend sign, ATR percentile) from the last daily bar strictly before the session."""
        sessions, signs, pct = self._symbol_series(symbol)
        i = bisect_left(sessions, session) - 1
        return (signs[i], pct[i]) if i >= 0 else (None, None)

    def vol_bucket(self, percentile: float | None) -> str | None:
        edges = (self.gate.get("atr") or {}).get("bucket_edges") or []
        if percentile is None or not edges:
            return None
        return f"VOL{1 + sum(percentile >= float(e) for e in edges)}"

    def annotate(self, trade: dict) -> dict:
        session = date.fromisoformat(trade["session"])
        market = self.market(session)
        symbol = nse_symbol(trade["symbol"], self.ctx.config)
        sign, pct = self.symbol_state(symbol, session)
        direction = DIRECTION.get(trade["side"], 0)
        if sign is None:
            alignment = "UNAVAILABLE"       # too few daily bars: never guessed (the gate fails closed on it)
        elif sign == 0 or direction == 0:
            alignment = "NEUTRAL"
        else:
            alignment = "ALIGNED" if sign == direction else "AGAINST"
        trade.update({"market_trend": market["market_trend"], "market_vol": market["market_vol"],
                      "alignment": alignment, "market_regime": f"{market['market_trend']}|{market['market_vol']}",
                      "regime_key": f"{market['market_trend']}|{market['market_vol']}|{alignment}",
                      "atr_percentile": round(pct, 4) if pct is not None else None,
                      "vol_bucket": self.vol_bucket(pct), "sector": self.sectors.get(symbol) or None})
        return trade

    def breadth(self, sessions: list[date], symbols: list[str]) -> dict[date, float | None]:
        """Share of ``symbols`` whose previous close is above its EMA(breadth_ema), one pass per symbol
        (equal to selection.regime.daily_breadth's daily_breadth_above_ema)."""
        period = self.selection["regime"]["breadth_ema"]
        above = {s: 0 for s in sessions}
        total = {s: 0 for s in sessions}
        for symbol in symbols:
            daily = self.cache.daily(symbol)
            if not daily:
                continue
            days = [b.session for b in daily]
            line = ema([b.close for b in daily], period)
            for s in sessions:
                i = bisect_left(days, s) - 1
                if i + 1 < period + 1:
                    continue
                total[s] += 1
                above[s] += daily[i].close > line[i]
        return {s: (above[s] / total[s] if total[s] else None) for s in sessions}

    def daily_rows(self, sessions: list[date]) -> list[dict]:
        symbols = [nse_symbol(u, self.ctx.config) for u in self.cache.underlyings()]
        breadth = self.breadth(sessions, symbols)
        rows = []
        for s in sessions:
            m = self.market(s)
            rows.append({"session": s.isoformat(), "nifty_trend": m["market_trend"], "adx": m["adx"],
                         "ema_slope_atr": m["ema_slope_atr"], "vix_level": m["vix_level"],
                         "vix_percentile": m["vix_percentile"], "vix_state": m["market_vol"], "breadth": breadth[s]})
        return rows


# ── regime ────────────────────────────────────────────────────────────────────────────────────────────────────

def regime_labeller(ctx: Context) -> Callable[[date], str | None]:
    """NIFTY daily trend as of the previous close (backtest.selection.regime); None when unavailable."""
    stats = ctx.config.get("stats") or {}
    if not stats.get("regime", True):
        return lambda session: None
    try:
        from backtest.selection import load_config as selection_config
        from backtest.selection.regime import before, trend
        config = selection_config()
        bench = ctx.cache.daily(stats.get("regime_benchmark", "NIFTY 50"))
    except Exception:
        return lambda session: None
    if not bench:
        return lambda session: None

    @lru_cache(maxsize=4096)
    def label(session: date) -> str | None:
        state = trend(before(bench, session), config)
        return None if state["trend"] == "UNAVAILABLE" else state["trend"]
    return label


# ── run ───────────────────────────────────────────────────────────────────────────────────────────────────────

def run(config: dict | None = None, root: Path | None = None, symbols: list[str] | None = None,
        intervals: list[str] | None = None, layers: list[str] | None = None,
        progress: Callable[[str], None] | None = None, regime_rows: list | None = None,
        rejected_candidates: list[dict] | None = None, not_evaluated: list[dict] | None = None, *,
        workers: int | None = None, incremental: bool | None = None, full: bool = False,
        summary: dict | None = None) -> list[dict]:
    """Replay every layer; each trade is annotated with its regime cell. When ``regime_rows`` is a list it receives
    one regime record per traded session (for the gate cache's regime_daily table). When ``not_evaluated`` is a list
    it receives one row per (layer, symbol, reason) the replay could not evaluate point in time.

    T-971: the per-symbol work runs in ``workers`` processes (default ``incremental.worker_count``) and is merged in
    the serial order, so the result is the serial result. With ``incremental`` (default backtest.yaml
    ``parallel.incremental``, true) MODELLED / EQUITY sub-units resume from the store under the data dir; ``full``
    ignores the store (and rewrites it). ``rejected_candidates`` may be a list (rows) or an object with
    ``extend_serialized(lines)`` (the CLI streams them to disk instead of holding them). ``summary`` receives the
    run's counts and wall time."""
    from backtest.core import incremental as inc
    started = clock_monotonic()
    config = config or load_config()
    root = Path(root or data_root(config) or "")
    cache = Cache(root, config)
    ctx = Context(config, cache)
    engine = config.get("engine") or {}
    par = config.get("parallel") or {}
    intervals = intervals or list(engine.get("underlying_intervals") or ["5minute", "minute"])
    layers = layers or (([REAL_OPTION] if engine.get("real_option", True) else []) + [MODELLED]
                        + ([EQUITY] if ctx.equity.get("enabled") else []))
    universe = symbols or cache.underlyings()
    tasks: list[tuple] = []
    if MODELLED in layers or REAL_OPTION in layers:
        tasks += [("FO", u, tuple(intervals), tuple(layers)) for u in universe]
    stocks: list[str] = []
    if EQUITY in layers and ctx.families & set(EQUITY_FAMILIES):
        if ctx.equity.get("universe", "total_market") == "total_market":   # T-2756: before the units and the checkpoint key
            stored_universe_build.ensure(ctx, _stored_universe_stocks(ctx), only_if_missing=bool(symbols), progress=progress)
        stocks = equity_universe(ctx, symbols)
        tasks += [("EQ", s) for s in stocks]
    use_store = par.get("incremental", True) if incremental is None else incremental
    store = {"dir": str(inc.store_dir(root, config)), "key": inc.store_key(config)} if use_store else None
    workers = workers or inc.worker_count(config)
    trades: list[dict] = []
    gaps: dict = {}
    counts = {"units": len(tasks), "workers": workers, "incremental": bool(store), "full_requested": bool(full),
              "subunits": {}, "sessions": 0, "computed_sessions": 0, "checkpoint_units": 0}
    # T-1549: a restarted run (same code, settings, tasks and input files) merges the units it already finished
    checkpoint = inc.RunCheckpoint.for_run(root, config, store["key"], tasks, full) if store else None
    n_fo = sum(1 for t in tasks if t[0] == "FO")

    interned: dict = {}   # T-1884: one copy of every key and repeated text across the run's trades (freed with the run)

    def merge(i: int, result: dict) -> None:
        found = [share_strings(t, interned) for t in result["trades"]]
        trades.extend(found)
        if rejected_candidates is not None:
            if hasattr(rejected_candidates, "extend_serialized"):
                rejected_candidates.extend_serialized(result["rejected"])
            else:
                rejected_candidates.extend(json.loads(line) for line in result["rejected"])
        aggregate_not_evaluated(result["gaps"], gaps)
        counts["checkpoint_units"] += bool(result.get("from_checkpoint"))
        for part in result["parts"]:
            key = f"{part['mode']}:{part['reason']}"
            counts["subunits"][key] = counts["subunits"].get(key, 0) + 1
            counts["sessions"] += part.get("sessions") or 0
            counts["computed_sessions"] += part.get("computed_sessions") or 0
        task = result["task"]
        if progress and task[0] == "FO":
            progress(f"{i + 1}/{n_fo} {task[1]}: {len(found)} trades")
        elif progress:
            j = i + 1 - n_fo
            if found or j % 50 == 0 or j == len(stocks):
                progress(f"equity {j}/{len(stocks)} {task[1]}: {len(found)} trades")

    inc.compute_units(config, root, tasks, workers, store, full, merge, checkpoint=checkpoint)
    if checkpoint is not None:
        checkpoint.clear()   # every unit is merged: the next run starts fresh (and resumes from the store as before)
    if stocks and not symbols:
        record_unreplayed_members(ctx, stocks, gaps)   # T-1582: liquidity members without replay bars are counted
    if MODELLED in layers and not symbols:
        record_unreplayed_fo_members(ctx, universe, gaps)   # T-2756: left the F&O list since, so never replayed
    import shared.session
    shared.session.pin()
    try:
        if trades:
            regimes = RegimeContext(ctx)
            for i, t in enumerate(trades):
                trades[i] = share_strings(regimes.annotate(t), interned)
            if regime_rows is not None:
                regime_rows.extend(regimes.daily_rows(sorted({date.fromisoformat(t["session"]) for t in trades})))
    finally:
        shared.session.unpin()
    # T-1741: sessions filled from Kite data on disk: trades on them carry bar_fill; the series read in this process
    # (the regime's INDIA VIX) are listed from cache.filled
    counts["filled"] = {"trades": sum(1 for t in trades if t.get("bar_fill")),
                        "series": {f"{kind} {symbol}": {d.isoformat(): src for d, src in sorted(days.items())}
                                   for (kind, symbol), days in sorted(cache.filled.items())}}
    if not_evaluated is not None:
        not_evaluated.extend(gaps.values())
    if summary is not None:
        summary.update(counts, seconds=round(clock_monotonic() - started, 1),
                       gate_config_version=(store or {}).get("key", {}).get("gate_config_version"))
    return trades


def share_strings(value: Any, memo: dict) -> Any:
    """``value`` with every dict key and string replaced by the one equal object in ``memo`` (equal values, so every
    written file and digest is unchanged). T-1884 (25 Oct: a one-worker rebuild held 4.3 GB): each trade came back from
    its own JSON round trip (incremental._normal) or unpickling with private copies of its ~45 keys and repeated texts
    (layer, symbol, contract, session, regime labels); 6,063 bytes per trade became 2,216 (2-symbol sample, -63 %)."""
    if isinstance(value, str):
        return memo.setdefault(value, value)
    if isinstance(value, dict):
        return {memo.setdefault(k, k) if isinstance(k, str) else k: share_strings(v, memo) for k, v in value.items()}
    if isinstance(value, list):
        return [share_strings(v, memo) for v in value]
    return value


def clock_monotonic() -> float:
    import time as _time
    return _time.monotonic()


def write_trades(trades: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        for trade in trades:
            handle.write(json.dumps(trade, separators=(",", ":"), default=str) + "\n")
    tmp.replace(path)


def write_rejected_candidates(candidates: list[dict], path: Path) -> None:
    """Atomically persist the per-candidate rejection artifact for a replay run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        for candidate in candidates:
            handle.write(json.dumps(candidate, separators=(",", ":"), default=str) + "\n")
    tmp.replace(path)


def read_trades(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
