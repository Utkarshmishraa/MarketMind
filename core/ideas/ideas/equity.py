"""Daily equity setups (evaluated at a session close) and next-session triggers."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import date, time as dtime, timedelta
from functools import lru_cache

from shared.contracts.indicators import ema, macd, rsi
from ideas.ideas.series import IST, Bar, atr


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
    # T-876: the breakout level over the CONFIGURED lookback (ideas.yaml equity.breakout.lookback_sessions; was the
    # hard-coded 20-session hh20 / ll20 while the reason printed the configured number). None on a hand-built context.
    breakout_high: float | None = None
    breakout_low: float | None = None
    breakout_lookback: int | None = None
    # T-876: sessions behind ``hh252``. It is a 52-week (252-session) high only when 252 sessions were available;
    # otherwise it is the high of the sessions actually held and is named so (``long_high_label``).
    hh252_sessions: int | None = None
    # T-876: the instrument's own price tick from the Kite instrument master (None = unknown: NSE band fallback).
    tick_size: float | None = None

    @property
    def long_high_label(self) -> str:
        """'52-week high' only with 252 sessions of daily history; else 'N-session high' (T-876)."""
        sessions = self.hh252_sessions if self.hh252_sessions is not None else self.sessions
        return "52-week high" if sessions >= LONG_HIGH_SESSIONS else f"{sessions}-session high"


LONG_HIGH_SESSIONS = 252   # NSE trading sessions in a year (the conventional 52-week window)

# T-876 (industry-standard audit 16 Oct 2026): NSE equity tick sizes are set per instrument and published in the Kite
# instrument master's tick_size column, which the Orchestrator already loads through Insight (watch_market.catalogue).
# The price bands below are ONLY the FALLBACK for an instrument whose tick_size is not in the loaded catalogue (replay,
# hand-built contexts); levels on the fallback say so in their reasons.
# T-1548 (24 Oct 2026): the fallback was a flat 0.05, which is off-tick above Rs 1,000. NSE/CMTR/67133, 13 Mar 2025,
# "Revision in tick size of securities in CM segment - Update" (https://nsearchives.nseindia.com/content/circulars/CMTR67133.pdf,
# retrieved 2026-10-24), effective 15 Apr 2025: below Rs 250 -> 0.01; 250-1,000 -> 0.05; >1,000-5,000 -> 0.10;
# >5,000-10,000 -> 0.50; >10,000-20,000 -> 1.00; >20,000 -> 5.00 (EQ-type series, ETFs excluded). NSE re-sets each
# security's tick monthly from the previous month's last close, so near a band edge the fallback (from the context's
# close) can still differ from the real tick: the catalogue tick always wins.
NSE_EQUITY_TICK_BANDS: tuple[tuple[float, float], ...] = (
    (250.0, 0.01), (1000.0, 0.05), (5000.0, 0.10), (10000.0, 0.50), (20000.0, 1.00))
NSE_EQUITY_TICK_ABOVE = 5.00


def nse_equity_tick(price: float) -> float:
    """NSE/CMTR/67133 price-band tick for an NSE equity at ``price`` ("below 250" is strict, the others inclusive)."""
    if price < NSE_EQUITY_TICK_BANDS[0][0]:
        return NSE_EQUITY_TICK_BANDS[0][1]
    for upper, tick in NSE_EQUITY_TICK_BANDS[1:]:
        if price <= upper:
            return tick
    return NSE_EQUITY_TICK_ABOVE


_INSTRUMENT_TICKS: dict[str, float] = {}


def set_instrument_ticks(ticks: dict[str, float]) -> None:
    """T-876: {NSE tradingsymbol: tick_size} from the catalogue the service already loaded (no network call here)."""
    clean = {str(k): float(v) for k, v in ticks.items() if isinstance(v, (int, float)) and v > 0}
    _INSTRUMENT_TICKS.clear()
    _INSTRUMENT_TICKS.update(clean)


def instrument_tick(symbol: str) -> float | None:
    return _INSTRUMENT_TICKS.get(symbol)


_CONFIG_CACHE: dict = {}


def _configured_lookback() -> int:
    """equity.breakout.lookback_sessions from config/ideas.yaml, re-read when the file changes (mtime)."""
    from ideas.ideas.params import DEFAULT_PATH, load_params
    stamp = DEFAULT_PATH.stat().st_mtime_ns
    if _CONFIG_CACHE.get("stamp") != stamp:
        _CONFIG_CACHE.update(stamp=stamp, lookback=int(load_params()["equity"]["breakout"]["lookback_sessions"]))
    return _CONFIG_CACHE["lookback"]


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


def daily_contexts(symbol: str, bars: list[Bar], lookback: int | None = None,
                   tick_size: float | None = None) -> list[DailyContext]:
    """One context per completed daily bar, each using only that bar and earlier ones.

    T-876: ``lookback`` is the breakout lookback (default: ideas.yaml equity.breakout.lookback_sessions); ``tick_size``
    the instrument tick (default: the loaded Kite catalogue's value for ``symbol``, else None = fallback)."""
    lookback = int(lookback if lookback is not None else _configured_lookback())
    tick_size = tick_size if tick_size is not None else instrument_tick(symbol)
    return list(_contexts(symbol, tuple(bars), lookback, tick_size))


# T-1753: live passes rebuilt every symbol's contexts several times a pass for daily bars that had not changed (~11k
# builds, 8 s of the T-568 run). The bars are frozen values, so the same bars give the same contexts: one build is
# kept per (symbol, exact bars, lookback, tick), bounded; a new or corrected bar is a new key.
CONTEXTS_CACHE_SIZE = 512


@lru_cache(maxsize=CONTEXTS_CACHE_SIZE)
def _contexts(symbol: str, bars: tuple[Bar, ...], lookback: int, tick_size: float | None) -> tuple[DailyContext, ...]:
    closes = [b.close for b in bars]
    highs, lows = [b.high for b in bars], [b.low for b in bars]
    e9, e20, e50, e200 = (ema(closes, n) for n in (9, 20, 50, 200))
    rsis, atrs, hist = rsi(closes), atr(bars), macd(closes)[2]
    hh20, hh50, hh252, high3 = (rolling_extreme(highs, n, True) for n in (20, 50, LONG_HIGH_SESSIONS, 3))
    ll20, ll50, low3 = (rolling_extreme(lows, n, False) for n in (20, 50, 3))
    hhn = hh20 if lookback == 20 else rolling_extreme(highs, lookback, True)
    lln = ll20 if lookback == 20 else rolling_extreme(lows, lookback, False)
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
            ret20=bar.close / bars[i - 20].close - 1 if i >= 20 and bars[i - 20].close else None, sessions=i + 1,   # a zero close in the history (bad bar) is unknown, not a crash (6 Oct backtest_run ZeroDivisionError)
            breakout_high=hhn[i], breakout_low=lln[i], breakout_lookback=lookback,
            hh252_sessions=min(i + 1, LONG_HIGH_SESSIONS), tick_size=tick_size))
        volume_sum += bar.volume
        turnover_sum += bar.close * bar.volume
        if i >= 20:
            volume_sum -= bars[i - 20].volume
            turnover_sum -= bars[i - 20].close * bars[i - 20].volume
    return tuple(out)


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
    # T-1061 (owner 19 Oct, from the friend's confluence radar): how the score is made, part by part (points, max)
    score_parts: dict = field(default_factory=dict, compare=False, repr=False)


def _rsi_quality(value: float | None, centre: float, width: float) -> float:
    return 0.0 if value is None else max(0.0, 1 - abs(value - centre) / width)


def score_parts(ctx: DailyContext, side: str, distance: float, params: dict) -> dict:
    """T-1061: the setup score and its parts in points (each with its maximum), summed in the same order as before so
    the total is unchanged: volume pace, EMA stack, RSI quality, nearness to the trigger, nearness to the long extreme."""
    approach = params["equity"]["approach_atr"]
    w = params["equity"]["setup_score"]
    volume = min((ctx.volume_ratio or 0) / w["volume_ratio_full"], 1) * w["volume_points"]
    have_ema = None not in (ctx.ema20, ctx.ema50, ctx.ema200)   # no EMA200 yet (short history): no stacked bonus
    floor, span = w["extreme_floor"], w["extreme_span"]
    if side == "BUY":
        stacked = have_ema and ctx.close > ctx.ema20 > ctx.ema50 > ctx.ema200
        extreme = min(max((ctx.close / ctx.hh252 - floor) / span, 0), 1)
        quality = _rsi_quality(ctx.rsi, w["rsi_centre_buy"], w["rsi_width"])
    else:
        stacked = have_ema and ctx.close < ctx.ema20 < ctx.ema50 < ctx.ema200
        extreme = min(max((ctx.ll50 / ctx.close - floor) / span, 0), 1)
        quality = _rsi_quality(ctx.rsi, w["rsi_centre_sell"], w["rsi_width"])
    proximity = max(0.0, 1 - distance / approach)
    stack = w["stacked_points"] if stacked else w["unstacked_points"]
    total = round(volume + stack + w["rsi_points"] * quality + w["proximity_points"] * proximity + w["extreme_points"] * extreme, 1)
    parts = [("volume", "Volume pace", volume, w["volume_points"]), ("trend", "EMA20 > 50 > 200 in the trade's direction" if stacked else "EMAs not stacked", stack, w["stacked_points"]),
             ("rsi", "RSI near its centre", w["rsi_points"] * quality, w["rsi_points"]), ("proximity", "Close to the trigger", w["proximity_points"] * proximity, w["proximity_points"]),
             ("extreme", "Near the long high" if side == "BUY" else "Near the 50-session low", w["extreme_points"] * extreme, w["extreme_points"])]
    return {"total": total, "parts": [{"id": i, "label": label, "points": round(p, 1), "max": m} for i, label, p, m in parts],
            "basis": "ideas.yaml equity.setup_score (UNCALIBRATED weights)"}


def _breakout_levels(ctx: DailyContext, lookback: int) -> tuple[float, float]:
    """T-876: the configured-lookback high / low. A context computed for another lookback is an error (never a silently
    different level); a hand-built context without the fields only works for the 20-session hh20 / ll20."""
    if ctx.breakout_lookback == lookback and ctx.breakout_high is not None and ctx.breakout_low is not None:
        return ctx.breakout_high, ctx.breakout_low
    if ctx.breakout_lookback is None and lookback == 20:
        return ctx.hh20, ctx.ll20
    raise ValueError(f"{ctx.symbol}: daily context built for a {ctx.breakout_lookback}-session breakout lookback, "
                     f"params ask for {lookback}; rebuild it with daily_contexts(..., lookback={lookback})")


def round_level(value: float, ctx: DailyContext) -> float:
    """A stock price on the instrument's own tick (T-876), NSE's price-band tick of its close when unknown (T-1548)."""
    return round_tick(value, equity_tick(ctx))


def equity_tick(ctx: DailyContext) -> float:
    return ctx.tick_size or nse_equity_tick(ctx.close)


def find_setups(ctx: DailyContext, params: dict) -> list[EquitySetup]:
    eq, universe = params["equity"], params["universe"]
    # universe min_price / min_avg_turnover_cr / min_history_sessions: UNCALIBRATED (T-876, see ideas.yaml)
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

    min_score = (params.get("notifications") or {}).get("min_equity_score")

    def add(side: str, family: str, trigger: float, reasons: list[str]) -> None:
        distance = (trigger - ctx.close) / ctx.atr if side == "BUY" else (ctx.close - trigger) / ctx.atr
        if 0 <= distance <= eq["approach_atr"]:
            breakdown = score_parts(ctx, side, distance, params)
            score = breakdown["total"]
            # T-876: the score, its weights and the inbox minimum have no primary source; the card says so, and names
            # the long high by the sessions actually used (a 52-week high only with 252 sessions)
            notes = [f"setup score {score:.1f} (UNCALIBRATED weights"
                     + (f"; inbox minimum {min_score} (UNCALIBRATED)" if min_score is not None else "") + ")"
                     + (f"; extreme vs the {ctx.long_high_label} {ctx.hh252:,.2f}" if side == "BUY" else "")]
            if not ctx.tick_size:
                notes.append(f"price tick {equity_tick(ctx)} assumed from NSE's price bands (instrument tick_size not "
                             f"in the loaded catalogue: fallback)")
            setups.append(EquitySetup(ctx.symbol, side, family, ctx.session, round(trigger, 2), round(distance, 2),
                                      score, tuple(reasons + notes), ctx, breakdown))

    b, p = eq["breakout"], eq["pullback"]
    lookback = int(b["lookback_sessions"])
    high_n, low_n = _breakout_levels(ctx, lookback)
    touch = p["ema_touch_pct"] / 100
    if ctx.close > ctx.ema20 > ctx.ema50 and b["rsi_min"] <= rsi_value <= b["rsi_max"]:
        add("BUY", "BREAKOUT", high_n, [
            f"{lookback}-session high {high_n:,.2f} breakout", f"volume {vr} of 20-session average",
            f"RSI {rsi_value:.0f}", f"above EMA20 {ctx.ema20:,.2f} / EMA50 {ctx.ema50:,.2f}"])
    if (not any(s.side == "BUY" for s in setups) and ema200 is not None and ctx.close > ctx.ema50
            and ctx.ema20 > ctx.ema50 > ema200 and ctx.low3 <= ctx.ema20 * (1 + touch) and ctx.close >= ctx.ema20 * (1 - touch)
            and p["rsi_min"] <= rsi_value <= p["rsi_max"]):
        add("BUY", "PULLBACK", ctx.high, [
            f"uptrend pullback held EMA20 {ctx.ema20:,.2f} (low {ctx.low3:,.2f})",
            f"break of session high {ctx.high:,.2f} confirms the bounce", f"RSI {rsi_value:.0f}", f"volume {vr}"])
    if ctx.close < ctx.ema20 < ctx.ema50 and 100 - b["rsi_max"] <= rsi_value <= 100 - b["rsi_min"]:
        add("SELL", "BREAKOUT", low_n, [
            f"{lookback}-session low {low_n:,.2f} breakdown", f"volume {vr} of 20-session average",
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


VOLUME_PACE_EXPONENT_DEFAULT = 0.87   # = ideas.yaml equity.volume_pace_exponent (VALIDATED_BY_FIT, T-3010); callers pass it


def session_minutes(day: date) -> int | None:
    """T-906 (SSOT-08): length of the continuous session of an F&O stock (CM_CAS) on ``day`` from
    config/session_schedule.yaml: 360 minutes (09:15-15:15) since the closing auction (3 Aug 2026, NSE/CMTR/74466),
    375 before. None when the schedule has no era for the day (the caller then has no volume pace)."""
    import shared.session
    return shared.session.load().session_minutes(day, "CM_CAS", any_day=True)   # F1: the bars' session


def expected_volume_share(elapsed_minutes: float, exponent: float = VOLUME_PACE_EXPONENT_DEFAULT,
                          minutes_in_session: int | None = None) -> float | None:
    """Front-loaded intraday volume curve (share of the day's volume expected by ``elapsed_minutes`` of a session of
    ``minutes_in_session`` continuous minutes, from the schedule); with the configured exponent 0.87 roughly 6% after
    15 minutes, 21% after an hour of a 360-minute session. T-3010: the exponent is VALIDATED_BY_FIT (the T-1023 step 2
    pre-registered fit, holdout read once; no primary source) and read from ideas.yaml equity.volume_pace_exponent by
    ``find_trigger``. None when the session length is unknown."""
    if not minutes_in_session:
        return None
    return min(max(elapsed_minutes / minutes_in_session, 0.0), 1.0) ** exponent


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
        import shared.session
        cutoff_t = shared.session.resolve_time(cutoff, session_bars[0].session)
    cumulative, seen_beyond = 0.0, False
    day_minutes = session_minutes(session_bars[0].session) if session_bars and setup.context.avg_volume20 else None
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
            share = expected_volume_share((index + 1) * bar_minutes, float(eq["volume_pace_exponent"]), day_minutes)
            if share is None:
                return None     # T-906: no schedule era for the day = no volume pace = no trigger (fails closed)
            pace = round(cumulative / (setup.context.avg_volume20 * share), 2)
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
    return round_level(entry + sign * reward, ctx), round_level(entry - sign * risk, ctx)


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
        return round_level(target, ctx), round_level(ctx.ll20, ctx)
    if not (price < ctx.ema50 and ctx.ema20 < ctx.ema50 < ctx.ema200 and price < ctx.hh20):
        return None
    support = ctx.ll50 if ctx.ll50 < price - ctx.atr else None
    target = (support - st["resistance_buffer_atr"] * ctx.atr if support is not None
              else price - st["fallback_target_atr"] * ctx.atr)
    return round_level(target, ctx), round_level(ctx.hh20, ctx)


def round_tick(value: float, tick: float) -> float:
    return round(round(value / tick) * tick, 2)
