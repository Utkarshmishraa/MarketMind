"""Daily equity setups (evaluated at a session close) and next-session triggers."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import date, time as dtime, timedelta

from orchestrator.ideas.series import IST, Bar, atr, ema, macd_histogram, rsi


@dataclass(frozen=True)
class DailyContext:
    symbol: str
    session: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    # T-369 (C-004): indicator fields are None until the SMA-seeded series has its first value (ema9 after 9 bars,
    # ema20 20, ema50 50, ema200 200, atr 14, macd_hist 34, rsi 15): "not enough history", never a partial number.
    ema9: float | None
    ema20: float | None
    ema50: float | None
    ema200: float | None
    rsi: float | None
    atr: float | None
    macd_hist: float | None
    volume_ratio: float | None
    avg_volume20: float | None
    turnover_cr: float | None
    hh20: float
    hh50: float
    hh252: float
    ll20: float
    ll50: float
    low3: float
    high3: float
    ret20: float | None
    sessions: int


def rolling_extreme(values: list[float], window: int, highest: bool) -> list[float]:
    """Max (or min) of each trailing window including the current value, in O(n)."""
    out, queue = [], deque()
    for i, value in enumerate(values):
        while queue and (values[queue[-1]] <= value if highest else values[queue[-1]] >= value):
            queue.pop()
        queue.append(i)
        if queue[0] <= i - window:
            queue.popleft()
        out.append(values[queue[0]])
    return out


def daily_contexts(symbol: str, bars: list[Bar]) -> list[DailyContext]:
    """One context per completed daily bar, each using only that bar and earlier ones."""
    closes = [b.close for b in bars]
    highs, lows = [b.high for b in bars], [b.low for b in bars]
    e9, e20, e50, e200 = (ema(closes, n) for n in (9, 20, 50, 200))
    rsis, atrs, hist = rsi(closes), atr(bars), macd_histogram(closes)
    hh20, hh50, hh252, high3 = (rolling_extreme(highs, n, True) for n in (20, 50, 252, 3))
    ll20, ll50, low3 = (rolling_extreme(lows, n, False) for n in (20, 50, 3))
    volume_sum = turnover_sum = 0.0
    out = []
    for i, bar in enumerate(bars):
        avg_vol = volume_sum / 20 if i >= 20 else None
        turnover = turnover_sum / 20 / 1e7 if i >= 20 else None
        out.append(DailyContext(
            symbol=symbol, session=bar.session, open=bar.open, high=bar.high, low=bar.low,
            close=bar.close, volume=bar.volume, ema9=e9[i], ema20=e20[i], ema50=e50[i], ema200=e200[i],
            rsi=rsis[i], atr=atrs[i], macd_hist=hist[i],
            volume_ratio=bar.volume / avg_vol if avg_vol else None, avg_volume20=avg_vol, turnover_cr=turnover,
            hh20=hh20[i], hh50=hh50[i], hh252=hh252[i], ll20=ll20[i], ll50=ll50[i], low3=low3[i], high3=high3[i],
            ret20=bar.close / bars[i - 20].close - 1 if i >= 20 and bars[i - 20].close else None, sessions=i + 1))   # a zero close in the history (bad bar) is unknown, not a crash (6 Oct backtest_run ZeroDivisionError)
        volume_sum += bar.volume
        turnover_sum += bar.close * bar.volume
        if i >= 20:
            volume_sum -= bars[i - 20].volume
            turnover_sum -= bars[i - 20].close * bars[i - 20].volume
    return out


@dataclass(frozen=True)
class EquitySetup:
    symbol: str
    side: str          # BUY | SELL
    family: str        # BREAKOUT | PULLBACK
    as_of: date        # session whose close defined the setup; triggers apply to the next session
    trigger: float
    distance_atr: float
    score: float
    reasons: tuple[str, ...]
    context: DailyContext = field(repr=False)


def _rsi_quality(value: float | None, centre: float) -> float:
    return 0.0 if value is None else max(0.0, 1 - abs(value - centre) / 15)


def _score(ctx: DailyContext, side: str, distance: float, params: dict) -> float:
    approach = params["equity"]["approach_atr"]
    volume = min((ctx.volume_ratio or 0) / 3, 1) * 30
    have_ema = None not in (ctx.ema20, ctx.ema50, ctx.ema200)   # no EMA200 yet (short history): no stacked bonus
    if side == "BUY":
        stacked = have_ema and ctx.close > ctx.ema20 > ctx.ema50 > ctx.ema200
        extreme = min(max((ctx.close / ctx.hh252 - 0.85) / 0.15, 0), 1)
        quality = _rsi_quality(ctx.rsi, 63)
    else:
        stacked = have_ema and ctx.close < ctx.ema20 < ctx.ema50 < ctx.ema200
        extreme = min(max((ctx.ll50 / ctx.close - 0.85) / 0.15, 0), 1)
        quality = _rsi_quality(ctx.rsi, 37)
    proximity = max(0.0, 1 - distance / approach)
    return round(volume + (25 if stacked else 12) + 15 * quality + 20 * proximity + 10 * extreme, 1)


def find_setups(ctx: DailyContext, params: dict) -> list[EquitySetup]:
    eq, universe = params["equity"], params["universe"]
    if ctx.sessions < universe["min_history_sessions"] or ctx.close < universe["min_price"]:
        return []
    # T-369: the warm-up gate. ATR/EMA20/EMA50/RSI are needed by every rule; a None is "not enough data", not a guess.
    if ctx.atr is None or ctx.atr <= 0 or None in (ctx.ema20, ctx.ema50, ctx.rsi):
        return []
    if ctx.turnover_cr is not None and ctx.turnover_cr < universe["min_avg_turnover_cr"]:
        return []
    rsi_value = ctx.rsi
    ema200 = ctx.ema200    # None below 200 sessions: the pullback rules (they need EMA200) are skipped, breakouts are not
    vr = f"{ctx.volume_ratio:.1f}x" if ctx.volume_ratio else "n/a"
    setups: list[EquitySetup] = []

    def add(side: str, family: str, trigger: float, reasons: list[str]) -> None:
        distance = (trigger - ctx.close) / ctx.atr if side == "BUY" else (ctx.close - trigger) / ctx.atr
        if 0 <= distance <= eq["approach_atr"]:
            setups.append(EquitySetup(ctx.symbol, side, family, ctx.session, round(trigger, 2), round(distance, 2),
                                      _score(ctx, side, distance, params), tuple(reasons), ctx))

    b, p = eq["breakout"], eq["pullback"]
    touch = p["ema_touch_pct"] / 100
    if ctx.close > ctx.ema20 > ctx.ema50 and b["rsi_min"] <= rsi_value <= b["rsi_max"]:
        add("BUY", "BREAKOUT", ctx.hh20, [
            f"{b['lookback_sessions']}-session high {ctx.hh20:,.2f} breakout", f"volume {vr} of 20-session average",
            f"RSI {rsi_value:.0f}", f"above EMA20 {ctx.ema20:,.2f} / EMA50 {ctx.ema50:,.2f}"])
    if (not any(s.side == "BUY" for s in setups) and ema200 is not None and ctx.close > ctx.ema50
            and ctx.ema20 > ctx.ema50 > ema200 and ctx.low3 <= ctx.ema20 * (1 + touch) and ctx.close >= ctx.ema20 * (1 - touch)
            and p["rsi_min"] <= rsi_value <= p["rsi_max"]):
        add("BUY", "PULLBACK", ctx.high, [
            f"uptrend pullback held EMA20 {ctx.ema20:,.2f} (low {ctx.low3:,.2f})",
            f"break of session high {ctx.high:,.2f} confirms the bounce", f"RSI {rsi_value:.0f}", f"volume {vr}"])
    if ctx.close < ctx.ema20 < ctx.ema50 and 100 - b["rsi_max"] <= rsi_value <= 100 - b["rsi_min"]:
        add("SELL", "BREAKOUT", ctx.ll20, [
            f"{b['lookback_sessions']}-session low {ctx.ll20:,.2f} breakdown", f"volume {vr} of 20-session average",
            f"RSI {rsi_value:.0f}", f"below EMA20 {ctx.ema20:,.2f} / EMA50 {ctx.ema50:,.2f}"])
    if (not any(s.side == "SELL" for s in setups) and ema200 is not None and ctx.close < ctx.ema50
            and ctx.ema20 < ctx.ema50 < ema200 and ctx.high3 >= ctx.ema20 * (1 - touch) and ctx.close <= ctx.ema20 * (1 + touch)
            and 100 - p["rsi_max"] <= rsi_value <= 100 - p["rsi_min"]):
        add("SELL", "PULLBACK", ctx.low, [
            f"downtrend rally rejected at EMA20 {ctx.ema20:,.2f} (high {ctx.high3:,.2f})",
            f"break of session low {ctx.low:,.2f} confirms the rejection", f"RSI {rsi_value:.0f}", f"volume {vr}"])
    return setups


@dataclass(frozen=True)
class EquityTrigger:
    setup: EquitySetup
    bar: Bar
    entry: float
    gap_entry: bool
    volume_pace: float | None
    level: float | None = None        # T-361 (H-003): the trigger level (incl. buffer) the bar crossed


SESSION_MINUTES = 375


def expected_volume_share(elapsed_minutes: float) -> float:
    """Front-loaded intraday volume curve: roughly 10% after 15 minutes, 28% after an hour."""
    return min(max(elapsed_minutes / SESSION_MINUTES, 0.0), 1.0) ** 0.7


def find_trigger(setup: EquitySetup, session_bars: list[Bar], params: dict,
                 bar_minutes: int) -> EquityTrigger | str | None:
    """Evaluated at each bar close using only bars so far.

    T-361 (H-003): the entry is the close of the bar on which the trigger first becomes visible (the live pass sees a
    15-minute bar only after it closes, so a price inside that bar is not obtainable from the alert), also when the bar
    itself crossed the level; the trigger level is reported next to it. A close back through the level waits for a
    later bar. Returns 'GAP_SKIPPED' / 'EXTENDED_SKIPPED' (close beyond max_gap_atr x ATR from the trigger, either
    branch) instead of chasing.
    """
    eq = params["equity"]
    buy = setup.side == "BUY"
    buffer = setup.trigger * eq["entry_buffer_pct"] / 100
    level = setup.trigger + buffer if buy else setup.trigger - buffer
    max_gap = eq["max_gap_atr"] * setup.context.atr
    needed = 1.0
    if setup.family == "BREAKOUT" and (setup.context.volume_ratio or 0) < eq["breakout"]["min_volume_ratio"]:
        needed = eq["breakout"]["min_volume_ratio"]
    # FT-53 (lead fix, accepted by the owner 9 Oct 2026): no new stock trigger after the bar that closes at
    # `last_trigger_ist`, so a late break waits for the next session instead of appearing when it cannot be acted on.
    # T-873: a session-schedule anchor ('CM_CAS.close-15m': continuous trading in F&O stocks ends 15:15 since 3 Aug 2026,
    # NSE/CMTR/74466; the 15-minute margin is a labelled house convention), resolved for the bars' own session.
    cutoff = eq.get("last_trigger_ist")
    cutoff_t = None
    if cutoff and session_bars:
        import market_schedule
        cutoff_t = market_schedule.resolve_time(cutoff, session_bars[0].session)
    cumulative, seen_beyond = 0.0, False
    for index, bar in enumerate(session_bars):
        if cutoff_t is not None and (bar.ts + timedelta(minutes=bar_minutes)).astimezone(IST).time() >= cutoff_t:
            break
        cumulative += bar.volume
        touched = bar.high >= level if buy else bar.low <= level
        if not (touched or seen_beyond):
            continue
        seen_beyond = True
        pace = None
        if setup.context.avg_volume20:
            pace = round(cumulative / (setup.context.avg_volume20 * expected_volume_share((index + 1) * bar_minutes)), 2)
            if pace < needed:
                continue
        crossed_inside = touched and (bar.open < level if buy else bar.open > level)
        if not crossed_inside and index == 0 and abs(bar.open - setup.trigger) > max_gap:
            return "GAP_SKIPPED"
        entry = bar.close
        still_beyond = entry >= level if buy else entry <= level
        if not still_beyond:
            continue
        if abs(entry - setup.trigger) > max_gap:
            return "EXTENDED_SKIPPED"
        return EquityTrigger(setup, bar, round(entry, 2), index == 0 and not crossed_inside, pace, round(level, 2))
    return None


def flash_levels(side: str, entry: float, ctx: DailyContext, params: dict) -> tuple[float, float]:
    flash = params["equity"]["flash"]
    reward = max(flash["target_atr"] * ctx.atr, entry * flash["min_target_pct"] / 100)
    risk = flash["stop_atr"] * ctx.atr
    sign = 1 if side == "BUY" else -1
    return round_tick(entry + sign * reward), round_tick(entry - sign * risk)


def short_term_levels(side: str, price: float, ctx: DailyContext, params: dict) -> tuple[float, float] | None:
    """Next structural level plus buffer; stop at the 20-session swing extreme. None if the trend is broken."""
    st = params["equity"]["short_term"]
    if None in (ctx.ema20, ctx.ema50, ctx.ema200, ctx.atr):
        return None    # T-369: trend cannot be confirmed without the full EMA stack and ATR (short history)
    if side == "BUY":
        if not (price > ctx.ema50 and ctx.ema20 > ctx.ema50 > ctx.ema200 and price > ctx.ll20):
            return None
        resistance = ctx.hh50 if ctx.hh50 > price + ctx.atr else ctx.hh252
        target = (resistance + st["resistance_buffer_atr"] * ctx.atr if resistance > price + ctx.atr
                  else price + st["fallback_target_atr"] * ctx.atr)
        return round_tick(target), round_tick(ctx.ll20)
    if not (price < ctx.ema50 and ctx.ema20 < ctx.ema50 < ctx.ema200 and price < ctx.hh20):
        return None
    support = ctx.ll50 if ctx.ll50 < price - ctx.atr else None
    target = (support - st["resistance_buffer_atr"] * ctx.atr if support is not None
              else price - st["fallback_target_atr"] * ctx.atr)
    return round_tick(target), round_tick(ctx.hh20)


def round_tick(value: float, tick: float = 0.05) -> float:
    return round(round(value / tick) * tick, 2)
