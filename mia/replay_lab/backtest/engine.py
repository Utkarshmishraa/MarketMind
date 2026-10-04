"""Replay the idea families over history and label every trade (T-190). Read-only use of the idea engines.

Layers (never mixed):
- REAL_OPTION: the staged engine (``orchestrator.ideas.staged.simulate_staged``) and the intraday option rules
  (``find_intraday_signal`` / ``choose_contract`` / ``premium_levels``) on real Kite option candles of the live
  contracts in the cached NFO catalogue. Kite keeps no candles for expired contracts, so this layer covers only
  the sessions where a live contract already traded (typically the last 2-3 months).
- MODELLED: the same engines on the underlying's own candles (5-minute over the long period, 1-minute over the
  short one) with a modelled contract (configured expiry calendar, strike grid from the current catalogue) whose
  premium is Black-Scholes-priced from the underlying with a realised-volatility IV proxy. The premium levels
  are the engine's own (ATR-priced targets/stop for staged ideas, invalidation-mapped stop and R targets for
  intraday ideas), so a modelled T1/stop touch is the underlying-equivalent level being reached.

Every trade is labelled by ``replay_lab.outcomes.label_option_trade`` (T1 or stop first, ambiguous bars as stops,
horizon from validation.yaml) with costs from config/costs.yaml, for ``engine.lots`` lots.
"""
from __future__ import annotations

import calendar
import json
import math
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from orchestrator.ideas.equity import DailyContext, daily_contexts
from orchestrator.ideas.options import (Contract, bs_price, choose_contract, find_intraday_signal, premium_levels)
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import simulate_staged
from replay_lab.backtest import MODELLED, REAL_OPTION, data_root, load_config
from replay_lab.backtest.data import Cache, nse_symbol, strike_step
from replay_lab.outcomes import label_option_trade, load_costs
from replay_lab.splits import load_validation

STAGED = {"CE": "STAGED_BREAKOUT", "PE": "STAGED_BREAKDOWN"}
INTRADAY = {"CE": "INTRADAY_BREAKOUT", "PE": "INTRADAY_BREAKDOWN"}
SESSION_CLOSE = time(15, 30)


# ── bars ──────────────────────────────────────────────────────────────────────────────────────────────────────

def by_session(bars: Iterable[Bar]) -> dict[date, list[Bar]]:
    grouped: dict[date, list[Bar]] = {}
    for bar in bars:
        grouped.setdefault(bar.session, []).append(bar)
    return grouped


def resample(bars: list[Bar], minutes: int) -> list[Bar]:
    """Aggregate finer bars into ``minutes`` buckets aligned to the session clock (09:15 + k*minutes)."""
    out: dict[datetime, list[Bar]] = {}
    for bar in bars:
        local = bar.ts.astimezone(IST)
        open_at = datetime.combine(local.date(), time(9, 15), IST)
        k = int((local - open_at).total_seconds() // (minutes * 60))
        out.setdefault(open_at + timedelta(minutes=k * minutes), []).append(bar)
    return [Bar(start, g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close, sum(b.volume for b in g))
            for start, g in sorted(out.items())]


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

def expiry_weekday(day: date, model: dict) -> int:
    rules = sorted(model.get("expiry_weekday") or [{"from": "2000-01-01", "weekday": 1}], key=lambda r: r["from"])
    weekday = rules[0]["weekday"]
    for rule in rules:
        if day >= date.fromisoformat(rule["from"]):
            weekday = rule["weekday"]
    return int(weekday)


def last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def modelled_expiries(underlying: str, session: date, model: dict, months: int = 3) -> list[date]:
    out = set()
    year, month = session.year, session.month
    for _ in range(months + 1):
        anchor = date(year, month, 1)
        out.add(last_weekday(year, month, expiry_weekday(anchor, model)))
        month, year = (1, year + 1) if month == 12 else (month + 1, year)
    if underlying in set(model.get("weekly_expiry_underlyings") or []):
        day = session
        for _ in range(7 * 6):
            if day.weekday() == expiry_weekday(day, model):
                out.add(day)
            day += timedelta(days=1)
    return sorted(d for d in out if d >= session)


def nice_step(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = 10 ** math.floor(math.log10(value))
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * exponent * 1.25:
            return m * exponent
    return 10 * exponent


def modelled_contracts(underlying: str, session: date, spot: float, step: float, lot: int, model: dict) -> list[Contract]:
    centre = round(spot / step) * step
    k = int(model.get("strikes_each_side", 15))
    out = []
    for expiry in modelled_expiries(underlying, session, model):
        for i in range(-k, k + 1):
            strike = round(centre + i * step, 2)
            if strike <= 0:
                continue
            for side in ("CE", "PE"):
                name = f"{underlying}{expiry:%y%b}{strike:g}{side}".upper()
                out.append(Contract(f"{name}~MODEL", -abs(hash((name, session))) % (10 ** 9) or 1, underlying,
                                    expiry, strike, side, lot))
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


def premium_bars(underlying: list[Bar], contract: Contract, vol: float, rate: float, minutes: int) -> list[Bar]:
    """Black-Scholes premium bars from underlying bars (CE high from the underlying high, PE high from its low).
    Time to expiry is measured at each bar's close; volume is the underlying's (activity proxy)."""
    expiry = datetime.combine(contract.expiry, SESSION_CLOSE, IST)
    ce = contract.option_type == "CE"
    out = []
    for b in underlying:
        years = max((expiry - (b.ts + timedelta(minutes=minutes))).total_seconds() / (365 * 86400), 1e-6)
        price = lambda s: bs_price(s, contract.strike, years, vol, rate, contract.option_type)
        hi, lo = (price(b.high), price(b.low)) if ce else (price(b.low), price(b.high))
        out.append(Bar(b.ts, round(price(b.open), 2), round(hi, 2), round(lo, 2), round(price(b.close), 2), b.volume))
    return out


# ── labelling ─────────────────────────────────────────────────────────────────────────────────────────────────

def _trade(layer: str, interval: str, symbol: str, family: str, side: str, session: date, entry_at: datetime,
           entry: float, stop: float, targets: list[float], contract: Contract, bars: list[Bar], minutes: int,
           costs: dict, labelling: dict, lots: int, extra: dict) -> dict:
    label = label_option_trade(entry, stop, targets, contract.lot_size, bars, entry_at, costs,
                               {"ambiguous_bar_rule": labelling.get("ambiguous_bar_rule", "stop_first"),
                                "bar_interval_minutes": minutes}, lots=lots)
    return {"layer": layer, "interval": interval, "symbol": symbol, "family": family, "side": side,
            "session": session.isoformat(), "entry_at": entry_at.isoformat(), "entry": entry, "stop": stop,
            "t1": targets[0] if targets else None, "lot_size": contract.lot_size,
            "contract": contract.tradingsymbol, "expiry": contract.expiry.isoformat(), "strike": contract.strike,
            "outcome": label["outcome"], "net_rupees": label["net_rupees"], "gross_rupees": label["gross_rupees"],
            "cost_rupees": label["cost_rupees"], "time_to_t1_minutes": label["time_to_t1_minutes"],
            "ambiguous": label["ambiguous"], "exit_reason": label.get("exit_reason"),
            "first_touch_at": label.get("first_touch_at"), **extra}


def horizon_sessions(sessions: list[date], session: date, count: int) -> list[date]:
    i = sessions.index(session)
    return sessions[i:i + max(1, count)]


# ── one underlying ────────────────────────────────────────────────────────────────────────────────────────────

class Context:
    """Shared inputs for one run."""

    def __init__(self, config: dict, cache: Cache, params: dict | None = None) -> None:
        self.config, self.cache = config, cache
        self.params = params or load_params()
        self.staged = dict(self.params["staged"])
        self.costs = load_costs()
        validation = load_validation()
        self.labelling = validation.get("labelling") or {}
        self.horizon = int(self.labelling.get("horizon_sessions", 2))
        engine = config.get("engine") or {}
        self.lots = int(engine.get("lots", 1))
        self.model = engine.get("modelled") or {}
        self.families = set(engine.get("families") or list(STAGED.values()) + list(INTRADAY.values()))
        self.rate = float(self.model.get("risk_free_rate", 0.065))


def _staged_ideas(ctx: Context, underlying: str, prev: DailyContext, bars: list[Bar], contracts: list[Contract],
                  option_bars: Callable[[Contract], list[Bar]]) -> list:
    symbol = "NIFTY 50" if underlying == "NIFTY" else underlying
    return simulate_staged(symbol, prev, bars, contracts, option_bars, ctx.staged)


def _activated(idea) -> tuple[datetime, Any] | None:
    plan = next((e for e in idea.events if e.type == "IDEA"), None)
    act = next((e for e in idea.events if e.type == "ACTIVATED"), None)
    if plan is None or act is None:
        return None
    return act.at, plan


def modelled_trades(ctx: Context, underlying: str, interval: str, regime: Callable[[date], str | None]) -> list[dict]:
    """MODELLED layer for one underlying at one interval (5minute or minute)."""
    cache, model = ctx.cache, ctx.model
    symbol = nse_symbol(underlying, ctx.config)
    minutes = 5 if interval == "5minute" else 1
    raw = cache.bars(interval, symbol)
    if minutes == 5:  # sessions only in the 1-minute archive join the long series as resampled 5-minute bars
        have = {b.session for b in raw}
        extra_bars = [b for b in resample(cache.bars("minute", symbol), 5) if b.session not in have]
        raw = sorted(raw + extra_bars, key=lambda b: b.ts)
    daily = cache.daily(symbol)
    catalogue = cache.contracts().get(underlying, [])
    if not raw or len(daily) < 30 or not catalogue:
        return []
    lot = catalogue[0].lot_size
    ref_spot = daily[-1].close
    base_step = strike_step(catalogue, ref_spot) or ref_spot * float(model.get("fallback_strike_step_pct", 1.0)) / 100
    contexts = daily_contexts(symbol, daily)
    ctx_by_session = {c.session: c for c in contexts}
    sessions_bars = by_session(raw)
    sessions = sorted(sessions_bars)
    daily_sessions = [c.session for c in contexts]
    trades: list[dict] = []
    busy_until: datetime | None = None
    for session in sessions:
        prior = [s for s in daily_sessions if s < session]
        if not prior:
            continue
        prev = ctx_by_session[prior[-1]]
        daily_before = [b for b in daily if b.session < session]
        vol = realised_vol(daily_before, model)
        if vol is None or prev.atr <= 0:
            continue
        bars = sessions_bars[session]
        spot0 = bars[0].open
        step = nice_step(base_step * spot0 / ref_spot)
        contracts = modelled_contracts(underlying, session, spot0, step, lot, model)
        window = horizon_sessions(sessions, session, ctx.horizon)
        horizon_bars = [b for s in window for b in sessions_bars[s]]
        memo: dict[str, list[Bar]] = {}

        def session_premium(contract: Contract) -> list[Bar]:
            if contract.tradingsymbol not in memo:
                memo[contract.tradingsymbol] = premium_bars(bars, contract, vol, ctx.rate, minutes)
            return memo[contract.tradingsymbol]

        extra = {"iv": round(vol, 4), "iv_source": "REALISED_PROXY", "regime": regime(session),
                 "data_basis": f"underlying {interval} bars, Black-Scholes premium"}
        if ctx.families & set(STAGED.values()):
            engine_bars = as_last_minute(bars, minutes)
            shifted = lambda c: as_last_minute(session_premium(c), minutes)
            for idea in _staged_ideas(ctx, underlying, prev, engine_bars, contracts, shifted):
                hit = _activated(idea)
                if hit is None or idea.family not in ctx.families:
                    continue
                at, plan = hit
                contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                labelled = premium_bars(horizon_bars, contract, vol, ctx.rate, minutes)
                trades.append(_trade(MODELLED, interval, underlying, idea.family, contract.option_type, session, at,
                                     plan.price, plan.detail["stop"], list(plan.detail["targets"]), contract,
                                     labelled, minutes, ctx.costs, ctx.labelling, ctx.lots, extra))
        if ctx.families & set(INTRADAY.values()):
            five = bars if minutes == 5 else resample(bars, 5)
            signal = find_intraday_signal(prev, five, ctx.params)
            if signal is None or INTRADAY[signal.side] not in ctx.families:
                continue
            at = signal.confirmed_at
            if busy_until is not None and at < busy_until:
                continue
            contract = choose_contract(contracts, signal.spot, signal.side, session, ctx.params)
            if contract is None:
                continue
            entry_premium = premium_bars([signal.bar], contract, vol, ctx.rate, 5)[0].close
            levels = premium_levels(entry_premium, signal.spot, signal.invalidation, contract, at, ctx.params)
            if levels is None:
                continue
            labelled = premium_bars(horizon_bars, contract, vol, ctx.rate, minutes)
            trade = _trade(MODELLED, interval, underlying, INTRADAY[signal.side], signal.side, session, at,
                           levels.entry, levels.stop, list(levels.targets), contract, labelled, minutes, ctx.costs,
                           ctx.labelling, ctx.lots, extra)
            trades.append(trade)
            busy_until = (datetime.fromisoformat(trade["first_touch_at"]) if trade.get("first_touch_at")
                          else datetime.combine(window[-1], SESSION_CLOSE, IST))
    return trades


def real_option_trades(ctx: Context, underlying: str, regime: Callable[[date], str | None]) -> list[dict]:
    """REAL_OPTION layer: the engines on real 1-minute premiums of live (catalogued) contracts."""
    cache = ctx.cache
    symbol = nse_symbol(underlying, ctx.config)
    minutes_bars = cache.bars("minute", symbol)
    daily = cache.daily(symbol)
    contracts = cache.contracts().get(underlying, [])
    if not minutes_bars or not daily or not contracts:
        return []
    contexts = daily_contexts(symbol, daily)
    daily_sessions = [c.session for c in contexts]
    ctx_by_session = {c.session: c for c in contexts}
    sessions_bars = by_session(minutes_bars)
    sessions = sorted(sessions_bars)
    loaded: dict[str, list[Bar]] = {}

    def option_bars(contract: Contract) -> list[Bar]:
        if contract.tradingsymbol not in loaded:
            loaded[contract.tradingsymbol] = cache.option_minutes(contract.tradingsymbol)
        return loaded[contract.tradingsymbol]

    first_option = None
    for c in contracts:  # skip sessions before any cached premium of this underlying exists (cheap pre-check)
        bars = option_bars(c) if c.tradingsymbol in loaded or _has_file(cache, c.tradingsymbol) else []
        if bars:
            first_option = min(first_option or bars[0].session, bars[0].session)
    if first_option is None:
        return []
    trades: list[dict] = []
    busy_until: datetime | None = None
    for session in sessions:
        if session < first_option:
            continue
        prior = [s for s in daily_sessions if s < session]
        if not prior:
            continue
        prev = ctx_by_session[prior[-1]]
        bars = sessions_bars[session]
        window = horizon_sessions(sessions, session, ctx.horizon)
        last_day = window[-1]
        base = {"iv_source": "MARKET", "regime": regime(session), "data_basis": "real Kite option 1-minute bars"}
        if ctx.families & set(STAGED.values()):
            for idea in _staged_ideas(ctx, underlying, prev, bars, contracts, option_bars):
                hit = _activated(idea)
                if hit is None or idea.family not in ctx.families:
                    continue
                at, plan = hit
                contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
                premium = [b for b in option_bars(contract) if session <= b.session <= last_day]
                trades.append(_trade(REAL_OPTION, "minute", underlying, idea.family, contract.option_type, session,
                                     at, plan.price, plan.detail["stop"], list(plan.detail["targets"]), contract,
                                     premium, 1, ctx.costs, ctx.labelling, ctx.lots,
                                     {**base, "months_to_expiry": round((contract.expiry - session).days / 30, 1)}))
        if ctx.families & set(INTRADAY.values()):
            signal = find_intraday_signal(prev, resample(bars, 5), ctx.params)
            if signal is None or INTRADAY[signal.side] not in ctx.families:
                continue
            at = signal.confirmed_at
            if busy_until is not None and at < busy_until:
                continue
            contract = choose_contract(contracts, signal.spot, signal.side, session, ctx.params)
            if contract is None:
                continue
            series = [b for b in option_bars(contract) if session <= b.session <= last_day]
            known = [b for b in series if b.ts + timedelta(minutes=1) <= at]
            if not known or at - (known[-1].ts + timedelta(minutes=1)) > timedelta(minutes=15):
                continue
            levels = premium_levels(known[-1].close, signal.spot, signal.invalidation, contract, at, ctx.params)
            if levels is None:
                continue
            trade = _trade(REAL_OPTION, "minute", underlying, INTRADAY[signal.side], signal.side, session, at,
                           levels.entry, levels.stop, list(levels.targets), contract, series, 1, ctx.costs,
                           ctx.labelling, ctx.lots, {**base, "months_to_expiry": round((contract.expiry - session).days / 30, 1)})
            trades.append(trade)
            busy_until = (datetime.fromisoformat(trade["first_touch_at"]) if trade.get("first_touch_at")
                          else datetime.combine(last_day, SESSION_CLOSE, IST))
    return trades


def _has_file(cache: Cache, tradingsymbol: str) -> bool:
    return any(p.is_file() for p in cache._paths("options_minute", tradingsymbol))


# ── regime ────────────────────────────────────────────────────────────────────────────────────────────────────

def regime_labeller(ctx: Context) -> Callable[[date], str | None]:
    """NIFTY daily trend as of the previous close (replay_lab.selection.regime); None when unavailable."""
    stats = ctx.config.get("stats") or {}
    if not stats.get("regime", True):
        return lambda session: None
    try:
        from replay_lab.selection import load_config as selection_config
        from replay_lab.selection.regime import before, trend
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
        progress: Callable[[str], None] | None = None) -> list[dict]:
    config = config or load_config()
    root = Path(root or data_root(config) or "")
    cache = Cache(root, config)
    ctx = Context(config, cache)
    regime = regime_labeller(ctx)
    engine = config.get("engine") or {}
    intervals = intervals or list(engine.get("underlying_intervals") or ["5minute", "minute"])
    layers = layers or ([REAL_OPTION] if engine.get("real_option", True) else []) + [MODELLED]
    universe = symbols or cache.underlyings()
    trades: list[dict] = []
    for i, underlying in enumerate(universe, 1):
        found: list[dict] = []
        if MODELLED in layers:
            for interval in intervals:
                found += modelled_trades(ctx, underlying, interval, regime)
        if REAL_OPTION in layers:
            found += real_option_trades(ctx, underlying, regime)
        trades += found
        if progress:
            progress(f"{i}/{len(universe)} {underlying}: {len(found)} trades")
    return trades


def write_trades(trades: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        for trade in trades:
            handle.write(json.dumps(trade, separators=(",", ":"), default=str) + "\n")
    tmp.replace(path)


def read_trades(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
