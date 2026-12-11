"""Replay the idea families over history and label every trade (T-190). Read-only use of the idea engines.

Layers (never mixed):
- REAL_OPTION: the option families (the 44 EMA rule and the paper trials, ``choose_contract`` /
  ``premium_levels``) on real Kite option candles of the live contracts in the cached NFO catalogue. Kite keeps no candles for expired contracts, so this layer covers only
  the sessions where a live contract already traded (typically the last 2-3 months).
- MODELLED: the same engines on the underlying's own candles (ONE bar basis per run, T-4124: 5-minute, the sessions
  only in the 1-minute archive resampled into it; one row per signal) with a modelled contract (configured expiry calendar, strike grid from the current catalogue) whose
  premium is Black-Scholes-priced from the underlying with a realised-volatility IV proxy. The premium levels
  are the engine's own (invalidation-mapped stop and R targets), so a modelled T1/stop touch is the underlying-equivalent level being reached.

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
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

import market_rates
import shared.session
from shared.contracts.strikes import atm_strike
from shared.contracts.kite_names import format_strike
from ideas.ideas.equity import daily_contexts
from shared.contracts.daily_context import DailyContext
from ideas.ideas.lifecycle import fills_next_open, time_limit_sessions
from shared.contracts.option_facts import bs_price
from ideas.ideas.options import OPTION_TICK_FALLBACK, choose_contract, premium_levels, round_premium, same_day_exit_due
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.indicators import ema
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import fo_close_at, simulate_equity
from ideas.ideas import cash_short, paper_trials
from ideas.ideas.simulate import contract_payload
from backtest.core import (FO_LIST_MONTHLY, MODELLED, REAL_OPTION, STORED_DAILY_SURVIVORS, data_root, ema44,
                          history_from, load_config, premium_basis)
from backtest.core import fo_eligibility
from backtest.core import stored_universe as stored_universe_build
from backtest.core.data import (INTERVAL_MINUTES, Cache, FoLots, by_session, exited_fo_stocks,
                                fo_list_span, fo_lots, fo_monthly_list, intraday_bars,
                                liquidity_universe, nse_symbol, resample, stored_universe, total_market_symbols)
from backtest.core.data import strike_step as catalogue_strike_step
from backtest.outcomes import (MANAGED_EXIT, MARKET, label_managed_exit, label_walked_exit,
                               label_option_trade)
from option_charges import backtest_costs, load_costs, tariff_round_trip
from backtest.splits import load_validation
from shared.contracts.numeric import nice_step

EQUITY_FAMILIES = ("BREAKOUT", "PULLBACK")
EQUITY = "EQUITY"
DIRECTION = {"CE": 1, "BUY": 1, "PE": -1, "SELL": -1}


# ── bars ──────────────────────────────────────────────────────────────────────────────────────────────────────
# by_session / resample / INTERVAL_MINUTES live in backtest.core.data (T-1741: one copy, used by intraday_bars).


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


MASTER_TICK, FALLBACK_TICK = "INSTRUMENT_MASTER_TICK", "NSE_OPTION_TICK_FALLBACK"


def option_tick(session: date, spot0: float,
                listed: "list[Contract] | Callable[[], list[Contract]] | None" = None) -> tuple[float, str]:
    """T-4125: (price tick, tick_basis) of a MODELLED contract on ``session``: the Kite instrument master's tick_size of
    the listed contract nearest the open's spot (nearest expiry) in the NFO catalogue snapshot in force at that open
    (``listed``, ``listed_at_open``), labelled INSTRUMENT_MASTER_TICK; without one (snapshots before 19 Nov 2026 did not
    keep the tick) Rs 0.05, a valid price under every NSE option tick regime (ideas.ideas.options.OPTION_TICK_FALLBACK,
    NSE FAOP70382 cited there), labelled NSE_OPTION_TICK_FALLBACK."""
    live = [c for c in (listed() if callable(listed) else listed) or [] if c.expiry >= session and c.tick_size]
    if live:
        near = min(live, key=lambda c: (c.expiry, abs(float(c.strike) - spot0)))
        return float(near.tick_size), MASTER_TICK
    return OPTION_TICK_FALLBACK, FALLBACK_TICK


def dated_lot(underlying: str, expiry: date, model: dict, current: int) -> tuple[int, str]:
    """(lot size, lot_size_basis) of a MODELLED contract expiring on ``expiry``. T-2496: the NSE lot of that contract
    from ``lot_sizes`` (NIFTY 75 / 50 / 25 / 75 / 65 over the years); today's catalogue lot ``current`` where no row
    applies (stocks), labelled CURRENT_CATALOGUE."""
    row = dated_row((model.get("lot_sizes") or {}).get(underlying), expiry, "from_expiry")
    if row is None:
        return int(current), CURRENT_LOT
    return int(row["lot"]), _basis(row, "DATED_LOT")


def session_lot(underlying: str, session: date, expiry: date, model: dict, current: int | None,
                lots: FoLots | None) -> tuple[int, str] | None:
    """(lot, basis) of ``underlying``'s contract expiring ``expiry`` as known at ``session``'s open. T-3607: every stock,
    current F&O member or exited, takes the lot NSE printed for that contract on or before the session
    (``FoLots.lot``: exact, or the nearest live expiry, labelled). Where no file printed one (before 8 Jul 2024, an
    index): a current member falls to ``dated_lot`` (an index's dated row, else today's lot labelled CURRENT_CATALOGUE);
    an exited stock (``current`` None) has no lot: None."""
    found = lots.lot(underlying, session, expiry) if lots is not None else None
    if found is not None or current is None:
        return found
    return dated_lot(underlying, expiry, model, current)


def model_lots(model: dict) -> FoLots | None:
    """The dated lots file the model configures (``fo_membership.lots``); None when none is configured or readable."""
    return fo_lots((model.get("fo_membership") or {}).get("lots"))


def lot_reader(underlying: str, session: date, model: dict, current: int | None
               ) -> Callable[[date], tuple[int, str] | None]:
    """expiry -> ``session_lot`` of ``underlying`` as known at ``session``'s open (T-3607): the one lot rule of the
    MODELLED layer and every study tool; ``current`` is today's catalogue lot, None for a stock that has left it."""
    lots = model_lots(model)
    return lambda expiry: session_lot(underlying, session, expiry, model, current, lots)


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


def modelled_contracts(underlying: str, session: date, spot: float, step: float, model: dict,
                       lot_of: Callable[[date], tuple[int, str] | None], tick: float | None = None) -> list[Contract]:
    """The synthetic chain of ``session``. ``lot_of`` (T-3127 / T-3607, ``lot_reader``): the lot of the contract
    expiring on a date as known that session; an expiry it has no lot for gets no contracts. ``tick`` (T-4125,
    ``option_tick``): every contract's price tick, so its premiums are exchange prices."""
    centre = atm_strike(spot, step)   # T-967: the one ATM rule (an exact midpoint goes to the higher strike)
    k = int(model.get("strikes_each_side", 15))
    out = []
    for expiry in modelled_expiries(underlying, session, model):
        found = lot_of(expiry)
        if found is None:
            continue
        size = found[0]
        for i in range(-k, k + 1):
            strike = round(centre + i * step, 2)
            if strike <= 0:
                continue
            for side in ("CE", "PE"):
                name = modelled_name(underlying, expiry, strike, side)
                out.append(Contract(f"{name}~MODEL", modelled_token(name, session), underlying,
                                    expiry, strike, side, size, tick_size=tick))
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
    IV, or (T-2735) an ``IvPath`` priced at each price's own IV. T-4125: a contract that carries its ``tick_size`` (every
    MODELLED contract, ``option_tick``) is priced on that tick (an exchange price; a premium under half a tick is 0),
    never a sub-tick price such as 0.16 that made -11 R stop fills; one without a tick keeps 2 decimals."""
    expiry = contract.expiry_at().astimezone(IST)   # T-492 / T-3595: the schedule's index or stock option instant
    ce = contract.option_type == "CE"
    sigma = vol if callable(vol) else (lambda s: vol)
    tick = contract.tick_size
    on_tick = (lambda v: round_premium(v, tick=tick)) if tick else (lambda v: round(v, 2))
    out = []
    for b in underlying:
        years = max((expiry - (b.ts + timedelta(minutes=minutes))).total_seconds() / (365 * 86400), 1e-6)
        price = lambda s: bs_price(s, contract.strike, years, sigma(s), rate, contract.option_type)
        hi, lo = (price(b.high), price(b.low)) if ce else (price(b.low), price(b.high))
        out.append(Bar(b.ts, on_tick(price(b.open)), on_tick(hi), on_tick(lo), on_tick(price(b.close)), b.volume))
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


def session_day(at: datetime) -> date:
    """T-4126: the trading session an instant belongs to (shared.session.session_of: an instant after the close, on a
    weekend or a holiday belongs to the session before it); its IST date where the schedule cannot say (an unverified
    year of the history: a bar only exists inside a session, so its IST date is that session)."""
    return shared.session.session_of(at) or at.astimezone(IST).date()


def daily_pnl(bars: list[Bar], fill: float | None, exit_price: float | None, exit_at: datetime | str | None,
              quantity: int, direction: int, net: float | None) -> tuple[str | None, list[dict]]:
    """T-4126 (the quant study of 20 Nov 2026: a 10-session trade booked all its P&L on its entry day, so the daily P&L,
    the worst day and the drawdown of a multi-session family were wrong): (exit_session, the trade's P&L by the day it
    is marked or exited). Each session the trade is held over closes at the close of that session's last bar on the
    labelled path (``bars``, real prices, ``direction`` +1 long / -1 short); the exit session takes the rest, so costs
    land on the exit day and the days always sum to ``net``. A gap is therefore booked on the session it opens.
    (None, []) for a trade without a net figure."""
    if net is None or fill is None or exit_price is None or exit_at is None:
        return None, []
    exit_at = datetime.fromisoformat(exit_at) if isinstance(exit_at, str) else exit_at
    exit_day = session_day(exit_at)
    last: dict[date, Bar] = {}
    for b in bars:
        if b.ts <= exit_at:
            day = b.session   # a bar's own session (bars exist only inside a session)
            if day not in last or b.ts > last[day].ts:
                last[day] = b
    out, prev, booked = [], float(fill), 0.0
    for day in sorted(d for d in last if d < exit_day):
        mark = float(last[day].close)
        rupees = round(direction * (mark - prev) * quantity, 2)
        out.append({"session": day.isoformat(), "rupees": rupees})
        prev, booked = mark, booked + rupees
    out.append({"session": exit_day.isoformat(), "rupees": round(float(net) - booked, 2)})
    return exit_day.isoformat(), out


def pnl_fields(bars: list[Bar], fill, exit_price, exit_at, quantity: int, direction: int, net) -> dict:
    """The row columns of ``daily_pnl``: ``exit_session`` and ``daily_pnl`` [{session, rupees}]."""
    exit_session, days = daily_pnl(bars, fill, exit_price, exit_at, quantity, direction, net)
    return {"exit_session": exit_session, "daily_pnl": days}


# T-4125: a trade is booked only with a positive risk to its stop and, on an option layer, an entry premium of at least
# backtest.yaml engine.booking.min_entry_premium_ticks ticks of its contract (settings registry backtest.booking).
NON_POSITIVE_RISK, PREMIUM_BELOW_MINIMUM = "NON_POSITIVE_RISK", "PREMIUM_BELOW_MINIMUM"


def booking_refusal(row: dict, booking: dict, tick: float | None = None) -> tuple[str, str] | None:
    """T-4125 (quant study 20 Nov 2026: 14 trades with risk_rupees <= 0, a market fill at or under the stop, and sub-tick
    premiums whose stop fills reached -11 R): (reason_code, reason) why a labelled trade row must not be booked, or None.
    A trade with no risk to its stop has no R and is never booked; an option entry under ``min_entry_premium_ticks``
    ticks (``tick``: the contract's own, else Rs 0.05) is a premium the tick grid cannot hold a stop under."""
    risk = row.get("risk_rupees")
    if (risk is not None and float(risk) <= 0) or (risk is None and row.get("net_rupees") is not None):
        return NON_POSITIVE_RISK, (f"the fill {row.get('entry')} is not above the stop {row.get('stop')} (risk "
                                   f"{risk}): no risk to the stop means no R, so the trade is never booked")
    ticks = (booking or {}).get("min_entry_premium_ticks")
    step = float(tick) if tick else OPTION_TICK_FALLBACK
    entry = row.get("entry")
    if (ticks is not None and row.get("layer") in (MODELLED, REAL_OPTION) and entry is not None
            and float(entry) < float(ticks) * step - 1e-9):
        return PREMIUM_BELOW_MINIMUM, (f"entry premium {entry} is under {ticks} ticks of {step} (backtest.yaml "
                                       "engine.booking.min_entry_premium_ticks): the stop cannot be placed on the tick "
                                       "grid without a fill far beyond it, so the trade is never booked")
    return None


def book(trades: list[dict], row: dict | None, booking: dict, tick: float | None, rejected: list[dict] | None,
         layer: str, interval: str, symbol: str, candidate: dict) -> bool:
    """T-4125: append ``row`` to ``trades`` unless ``booking_refusal`` refuses it; a refused row is a rejected candidate
    with its reason and the row as its counterfactual (study data, never in stats or the gate). -> booked."""
    if row is None:
        return False
    refused = booking_refusal(row, booking, tick)
    if refused is None:
        trades.append(row)
        return True
    at = datetime.fromisoformat(row["entry_at"]) if row.get("entry_at") else None
    _record_rejection(rejected, layer, interval, symbol, candidate, refused[0], refused[1], at, counterfactual=row)
    return False


def trial_signal_id(family: str, symbol: str, side: str, entry_at: datetime) -> str:
    """T-4124: the stable id of one paper-trial signal (family, underlying, side, entry instant), so every MODELLED row
    carries an ``engine_signal_id`` (the 44 EMA rows carry the live rule's own)."""
    return hashlib.sha256(f"{family}|{symbol}|{side}|{entry_at.isoformat()}".encode("utf-8")).hexdigest()[:16]


EXIT_REASONS = {"TARGET_1_HIT": "TARGET", "STOP_HIT": "STOP", "TRAILING_STOP_HIT": "TRAILING_STOP",
                "TIME_EXIT": "PLAN_EXIT"}   # anything else a trial's walk ends on (the opposite flip): SIGNAL_EXIT
TRIAL_HISTORY_DAYS = 7   # ideas/ideas/service.py FIVE_MINUTE_WINDOW_DAYS: the 5-minute warm-up the live trial reads


def _walked_trade(layer: str, interval: str, symbol: str, session: date, idea, contract: Contract, costs: dict,
                  labelling: dict, lots: int, extra: dict, *, lot_basis: str | None = None) -> dict | None:
    """T-3021: the row of one closed paper-trial idea (paper_trials.idea_of: its own walk on the index, its own slot
    prices of the option). The same row shape as ``_trade``; ``managed_exit`` is the trial's own exit, so the gate and
    the study judge what the trial does. None when the idea has not closed (no exit price held). ``lot_basis``: the
    basis of the contract's lot (``lot_reader``; DATED_LOT for an index's dated row), as ``_trade`` labels it."""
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
    return {"quantity": qty, "lot_size_basis": "CONTRACT" if layer == REAL_OPTION else (lot_basis or CURRENT_LOT),
            "slippage_rupees": (label["costs"] or {}).get("slippage"),
            "risk_rupees": round((idea.entry - stop) * qty, 2),
            "reward_rupees": round((targets[0] - idea.entry) * qty, 2),
            "layer": layer, "premium_basis": premium_basis(layer), "interval": interval, "symbol": symbol,
            "family": idea.family, "side": side,
            "session": session.isoformat(), "entry_at": idea.entry_at.isoformat(), "entry": idea.entry,
            "planned_entry": idea.entry, "fill_basis": label["fill_basis"], "stop": stop, "t1": targets[0],
            "lot_size": contract.lot_size, "contract": contract.tradingsymbol, "expiry": contract.expiry.isoformat(),
            "strike": contract.strike, "outcome": label["outcome"], "net_rupees": label["net_rupees"],
            "gross_rupees": label["gross_rupees"], "cost_rupees": label["cost_rupees"],
            "time_to_t1_minutes": label["time_to_t1_minutes"], "ambiguous": False, "exit_reason": reason,
            "first_touch_at": label["first_touch_at"], "label_horizon": label_horizon(idea.family, labelling),
            "engine_signal_id": trial_signal_id(idea.family, symbol, side, idea.entry_at),   # T-4124
            **pnl_fields([], idea.entry, float(final.price), final.at, qty, 1, label["net_rupees"]), **extra,   # T-4126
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
    Every row names its ``label_horizon``."""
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
    return {**sizing, "layer": layer, "premium_basis": premium_basis(layer), "interval": interval, "symbol": symbol,
            "family": family, "side": side,
            "session": session.isoformat(), "entry_at": entry_at.isoformat(), "entry": fill, "planned_entry": entry,
            "fill_basis": label.get("fill_basis"), "stop": stop,
            "t1": targets[0] if targets else None, "lot_size": contract.lot_size,
            "contract": contract.tradingsymbol, "expiry": contract.expiry.isoformat(), "strike": contract.strike,
            "outcome": label["outcome"], "net_rupees": label["net_rupees"], "gross_rupees": label["gross_rupees"],
            "cost_rupees": label["cost_rupees"], "time_to_t1_minutes": label["time_to_t1_minutes"],
            "ambiguous": label["ambiguous"], "exit_reason": label.get("exit_reason"),
            "first_touch_at": label.get("first_touch_at"), "label_horizon": label_horizon(family, labelling), **extra,
            # T-3715: the path figures of the stop/target label (report only: the metrics pack's MAE / MFE, time held)
            "mae_r": label.get("mae_r"), "mfe_r": label.get("mfe_r"), "exit_at": path_exit_at(label, bars),
            # T-4126: the P&L by the day it is marked or exited (a long premium: direction +1)
            **pnl_fields(bars, fill, label.get("exit_price"), path_exit_at(label, bars), qty, 1, label["net_rupees"]),
            **managed_fields(entry, stop, targets, contract, bars, entry_at, session, minutes, costs, labelling,
                             entry_order)}


def path_exit_at(label: dict, bars: list[Bar]) -> str | None:
    """T-3715 (report only): when the stop/target label ended: its touch bar (``first_touch_at``), else the end of the
    last bar it walked (NEITHER walks every bar it was given); None for a trade without a label."""
    if label.get("first_touch_at") or label.get("net_rupees") is None or not bars:
        return label.get("first_touch_at")
    last = max(b.ts for b in bars)
    return (last + timedelta(minutes=float(label.get("bar_interval_minutes") or 0))).isoformat()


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
    """T-1610: the option expiry rule (options.same_day_exit_due) in the backtest.
    In the expiry week (E-4 on) an option idea is not carried: its labelled bars stop at the entry session's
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


def equity_horizon_sessions(params: dict) -> dict[str, int]:
    """T-1581 / T-3023: the sessions the stock layer labels each idea horizon over (the live time limit,
    ideas.ideas.lifecycle.time_limit_sessions), for the run's metadata; the CLI reads them here, not from ideas."""
    return {h: time_limit_sessions(h, params) for h in ("FLASH", "SHORT_TERM", "INTRADAY")}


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


# ── one underlying ────────────────────────────────────────────────────────────────────────────────────────────

class Context:
    """Shared inputs for one run."""

    def __init__(self, config: dict, cache: Cache, params: dict | None = None) -> None:
        self.config, self.cache = config, cache
        self.params = params or load_params()
        # T-2735 / T-3132: one cost basis: trades are labelled with it (option_charges.backtest_costs)
        self.costs = backtest_costs(load_costs())
        validation = load_validation()
        # T-2346: the managed exit is flat by the one plan exit (params.load_params injects early_exit.yaml's spec)
        engine = config.get("engine") or {}
        self.labelling = {**(validation.get("labelling") or {}),
                          "plan_exit_spec": (self.params.get("plan_exit") or {}).get("spec")}
        self.horizon = int(self.labelling.get("horizon_sessions", 2))
        self.lots = int(engine.get("lots", 1))
        self.booking = engine.get("booking") or {}   # T-4125: the booking floor (settings registry backtest.booking)
        self.model = modelled_settings(config)
        self.equity = engine.get("equity") or {}
        self.families = set(engine.get("families") or ())
        self.rate = float(self.model.get("risk_free_rate", market_rates.risk_free_rate()))   # T-377: dated config value
        self.members_memo: dict = {}   # T-971: point-in-time universe per session cutoff (shared by every stock)
        # owner 13 Nov 2026: the first session tested (backtest.yaml history_from); earlier bars are warm-up only
        self.history_from = history_from(config)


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
FO_HISTORY = "FO_HISTORY_DAILY"   # T-3455: the dated F&O history of fo_list_monthly.json (backtest.core.fo_history), file-day exact


def fo_member(ctx, underlying: str, session: date) -> tuple[bool | None, str | None]:
    """T-2735 point 5 (diagnosis stage 1: the MODELLED layer used TODAY's F&O list for every year back to 2016):
    (was ``underlying`` derivatives-eligible at ``session``'s open, basis), point in time, from backtest.yaml
    engine.modelled.fo_membership:
    - an index with an ``index_since`` row: a member from that date (INDEX_FO_SINCE);
    - otherwise the NFO catalogue snapshot in force at the open (``Cache.contracts(as_of)``; NFO_CATALOGUE_SNAPSHOT);
    - T-2756: no snapshot, and the session is in ``monthly_list``'s range: the latest monthly NSE list at or before the
      session (FO_LIST_MONTHLY: a join or an exit can be up to about a month off); T-3455: when the file carries the dated
      history, that history instead (FO_HISTORY_DAILY: dated to the file day; an uncertain day or a month without a file
      -> (None, None));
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
        if fo_list is not None and fo_list.history is not None:
            # T-3455: the dated history (the research library's one point-in-time list): an uncertain day or an uncovered month
            # is NOT_EVALUATED, never the latest earlier list in its place
            got = fo_list.history_on(session)
            if got is None or underlying in got[1]:
                return None, None
            return underlying in got[0], FO_HISTORY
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
FO_MEMBER_NO_BARS = "FO_MEMBER_NO_BARS"
LOT_NOT_KNOWN = "LOT_NOT_KNOWN"
NO_VOLUME_HISTORY = "NO_VOLUME_HISTORY"
PREVIOUS_SESSION_MISSING = "PREVIOUS_SESSION_MISSING"
BEFORE_LAYER_DATA = "BEFORE_LAYER_DATA"   # T-3806: outside the layer's data span; reported apart, not an unknown
BEFORE_HISTORY_FROM = "BEFORE_HISTORY_FROM"   # T-3806: before backtest.yaml history_from; never tested, counted apart
NO_OPTION_BARS_CAPTURED = "NO_OPTION_BARS_CAPTURED"   # T-3806 review S3: an unknown, never hidden as "before the data"
# T-3806 review S4: the reasons counted apart from the not-evaluated total (each its own block in not_evaluated_summary),
# so old total = new total + these blocks can be checked
APART = {BEFORE_LAYER_DATA: "before_layer_data", BEFORE_HISTORY_FROM: "before_history_from"}
# T-3806 review S3: an underlying whose first real option bar comes more than this many days after the layer's earliest
# is listed (late_start): a capture that started late, or failed for a while. Report-only, UNCALIBRATED.
LATE_START_DAYS = 30
NOT_EVALUATED_REASONS = {
    BEFORE_HISTORY_FROM: "before the first session any backtest tests (backtest.yaml history_from, owner 13 Nov 2026)",
    NO_OPTION_BARS_CAPTURED: "no real 1-minute option bar was ever captured for this underlying, so the REAL_OPTION "
                             "layer has nothing to replay; a capture to check, not the start of the layer's data",
    BEFORE_LAYER_DATA: "before this layer's data starts: the REAL_OPTION layer replays real 1-minute option bars, which "
                       "exist only from the first captured contract of the underlying (Kite keeps no bars of expired "
                       "contracts); the MODELLED layer tests these sessions",
    PREVIOUS_SESSION_MISSING: "the daily bars lack the exchange's previous session (a hole in the history), so the "
                              "previous close, ATR and levels are unknown; an older session is never used instead",
    NO_VOLUME_HISTORY: "the 44 EMA family is not testable: no volume history. The underlying's historical bars carry "
                       "no volume (NSE index candles), so its volume condition does not exist; volume is never faked",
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
    NO_POINT_IN_TIME_FO_LIST: "no point-in-time F&O list covers the session: no NFO catalogue snapshot by its open, and "
                              "the dated NSE F&O history (fo_list_monthly.json history.coverage) has no file for that "
                              "day or marks the stock uncertain on it, so whether the stock was derivatives-eligible is "
                              "unknown; today's list is never used, so the session is not evaluated",
    FO_MEMBER_NO_BARS: "on the NSE F&O list that session and no longer in today's NFO catalogue, but no replay bars "
                       "(5-minute and daily) are held for it that session (delisted or never fetched); bars are never "
                       "made up, so it is counted and the sample's survivors show",
    LOT_NOT_KNOWN: "on the NSE F&O list that session and no longer in today's NFO catalogue, but no NSE file gave a "
                   "lot for its contracts by then (UDiFF F&O bhavcopies print lots from 8 Jul 2024; before that a lot is "
                   "derived from a legacy file only where its figures allow exactly one), so its rupee results cannot be "
                   "scaled; today's lot is never used",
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


PREMIUM_UNAVAILABLE = "PREMIUM_UNAVAILABLE_OR_STALE"


def trial_premium_coverage(trades: list[dict], no_premium: dict[tuple[str, str], int]) -> dict:
    """T-3166 (7 Nov: 19-47 % of the paper trials' planned trades had no premium bars, and the result never said so):
    per layer and paper-trial family, the trades its rule planned (``planned``), those its contract's premium bars could
    price (``priced``: the trade rows) and those they could not (``no_premium``: its PREMIUM_UNAVAILABLE_OR_STALE
    rejections, counted by (layer, family)), with the priced share. A result stands only on the priced share."""
    priced: dict[tuple[str, str], int] = {}
    for row in trades:
        if row.get("family") in paper_trials.FAMILIES:
            key = (row["layer"], row["family"])
            priced[key] = priced.get(key, 0) + 1
    out: dict[str, dict] = {}
    for layer, family in sorted(set(priced) | {k for k in no_premium if k[1] in paper_trials.FAMILIES}):
        got, missing = priced.get((layer, family), 0), no_premium.get((layer, family), 0)
        out.setdefault(layer, {})[family] = {"planned": got + missing, "priced": got, "no_premium": missing,
                                             "priced_share": round(got / (got + missing), 3)}
    return out


def not_evaluated_summary(rows: list[dict]) -> dict:
    """Run-summary block: totals by reason and layer plus the per-symbol rows (stats.json ``not_evaluated``).
    T-3806: the APART reasons are not unknowns: left out of the totals and rows, each reported per layer under its own
    key (``before_layer_data``, ``before_history_from``: count, symbols, the last such session in ``until``, the rows as
    the debug detail). ``before_layer_data`` also lists ``late_start``: underlyings whose data starts more than
    LATE_START_DAYS after the layer's earliest (review S3: a late or broken capture must show)."""
    blocks: dict[str, dict[str, dict]] = {key: {} for key in APART.values()}
    for r in sorted((r for r in rows if r["reason_code"] in APART), key=lambda r: (r["layer"], r["symbol"])):
        block = blocks[APART[r["reason_code"]]].setdefault(
            r["layer"], {"symbol_sessions": 0, "symbols": 0, "until": r["to"],
                         "reason": NOT_EVALUATED_REASONS[r["reason_code"]], "rows": []})
        block["symbol_sessions"] += r["sessions"]
        block["symbols"] += 1
        block["until"] = max(block["until"], r["to"])
        block["rows"].append(r)
    for block in blocks["before_layer_data"].values():
        earliest = date.fromisoformat(min(r["to"] for r in block["rows"]))
        block["late_start"] = [{"symbol": r["symbol"], "data_from_after": r["to"]} for r in block["rows"]
                               if (date.fromisoformat(r["to"]) - earliest).days > LATE_START_DAYS]
    rows = [r for r in rows if r["reason_code"] not in APART]
    by_reason: dict[str, int] = {}
    by_layer: dict[str, int] = {}
    for r in rows:
        by_reason[r["reason_code"]] = by_reason.get(r["reason_code"], 0) + r["sessions"]
        by_layer[r["layer"]] = by_layer.get(r["layer"], 0) + r["sessions"]
    return {"status": "NOT_EVALUATED", "symbol_sessions": sum(r["sessions"] for r in rows),
            "symbols": len({(r["layer"], r["symbol"]) for r in rows}), "by_reason": by_reason, "by_layer": by_layer,
            "reasons": {code: NOT_EVALUATED_REASONS[code] for code in sorted(by_reason)},
            "rows": sorted(rows, key=lambda r: (r["layer"], r["symbol"], r["reason_code"])), **blocks}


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


def modelled_trades(ctx: Context, underlying: str, interval: str, regime: Callable[[date], str | None],
                    rejected_candidates: list[dict] | None = None, *, resume: Resume | None = None,
                    marks: list | None = None, not_evaluated: dict | list | None = None) -> list[dict]:
    """MODELLED layer for one underlying at one interval (5minute or minute).

    T-971 incremental use: ``resume(inputs)`` is called once the inputs are loaded and returns the first session to
    compute (None = all); earlier sessions are skipped entirely (the caller keeps their stored outputs; it only
    resumes where no earlier trade's horizon or busy window reaches, see ``backtest.core.incremental``)."""
    cache, model = ctx.cache, ctx.model
    booking = getattr(ctx, "booking", None) or {}   # T-4125
    symbol = nse_symbol(underlying, ctx.config)
    minutes = 5 if interval == "5minute" else 1
    # sessions only in the 1-minute archive join the long series as resampled 5-minute bars (T-1741: after the newest
    # cached session only with a full bar count, returned as filled)
    raw, filled = intraday_bars(cache, interval, symbol)
    daily = cache.daily(symbol)
    if not raw or len(daily) < 30:
        if not cache.contracts().get(underlying) and not_evaluated is not None:   # T-3127: counted, never dropped
            record_fo_member_sessions(ctx, underlying, set(), not_evaluated, None)
        return []
    contexts = daily_contexts(symbol, daily)
    ctx_by_session = {c.session: c for c in contexts}
    sessions_bars = by_session(raw)
    sessions = sorted(sessions_bars)
    daily_sessions = [c.session for c in contexts]
    daily_days = [b.session for b in daily]
    ordered = _non_decreasing(daily_sessions) and _non_decreasing(daily_days)
    since = resume({"series": raw, "daily": daily, "sessions": sessions}) if resume is not None else None
    if not cache.contracts().get(underlying) and not_evaluated is not None:   # T-3127: an exited stock's bar holes
        record_fo_member_sessions(ctx, underlying, set(sessions_bars), not_evaluated, since)
    trades: list[dict] = []
    ema_busy: datetime | None = None   # T-3021: the 44 EMA family's own busy time
    ema_signals: dict | None = None    # computed once, when the first session is computed (the whole series warms it up)
    for session in sessions:
        # owner 13 Nov 2026: no session before history_from is tested; its bars still warm up the daily contexts,
        # the IV inputs and the 44 EMA series (computed on the whole stored series below)
        if session < ctx.history_from or (since is not None and session < since):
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
        # not require a point-in-time NFO catalogue. Today's lot is only the labelled rupee scale
        # where no dated lot exists (T-3607); the synthetic strike grid comes from the configured proxy.
        catalogue = cache.contracts().get(underlying, [])
        # T-3127 / T-3607: every stock is replayed on the lots NSE printed for its contracts then (an exited stock only so)
        if not catalogue and model_lots(model) is None:
            raise ValueError(f"No current NFO catalogue entry for {underlying} and no dated lots file; cannot scale "
                             "modelled rupee results")
        # T-2735 point 5: only sessions on which the underlying was derivatives-eligible, point in time
        member, fo_basis = fo_member(ctx, underlying, session)
        if not member:
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, MODELLED, underlying, session,
                                      NOT_LISTED_AT_SESSION if member is False else NO_POINT_IN_TIME_FO_LIST)
            continue
        lot = catalogue[0].lot_size if catalogue else None
        lot_of = lot_reader(underlying, session, model, lot)   # T-3607
        if lot is None and lot_of(session) is None:   # exited: no NSE file printed a lot of its contracts by then
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, MODELLED, underlying, session, LOT_NOT_KNOWN)
            continue
        ref_spot = daily_before[-1].close
        found = modelled_iv(daily_before, *iv_inputs(ctx, session), model)   # T-2735: VIX level + spot path
        if found is None or prev.atr is None or prev.atr <= 0:   # T-369: ATR None = fewer than 14 sessions
            continue
        vol, iv_source = found
        bars = sessions_bars[session]
        spot0 = bars[0].open
        step, strike_basis = strike_step(underlying, session, ref_spot, spot0, model,   # T-2496: NSE interval
                                         lambda: listed_at_open(ctx, underlying, session))   # T-2903
        tick, tick_basis = option_tick(session, spot0, lambda: listed_at_open(ctx, underlying, session))   # T-4125
        contracts = modelled_contracts(underlying, session, spot0, step, model, lot_of, tick)
        lot_basis = (lambda c, of=lot_of: of(c.expiry)[1])   # T-2496 / T-3127 / T-3607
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
                 "strike_basis": strike_basis, "strike_step": step, "fo_membership_basis": fo_basis,
                 "tick_size": tick, "tick_basis": tick_basis}
        def enter_on(signal, family: str, candidate: dict, busy: datetime | None, more: dict) -> datetime | None:
            """The one option entry of a same-day signal (the 44 EMA family): -> the busy time."""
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
            if not book(trades, trade, booking, tick, rejected_candidates, MODELLED, interval, underlying,
                        {**candidate, "contract": _contract_inputs(contract)}):   # T-4125: never booked
                return busy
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
                              PREMIUM_UNAVAILABLE, why)
        for idea, contract in trial_day_ideas(ctx, underlying, session, bars, sessions_bars, sessions, prev, interval,
                                              contracts, session_premium, trial_rejected):
            row = _walked_trade(MODELLED, interval, underlying, session, idea, contract, ctx.costs, ctx.labelling,
                                ctx.lots, {**extra, **_horizon_fields([session], 1), **bar_fill(filled, [session])},
                                lot_basis=lot_basis(contract))   # the label of the lot the contract was sized on
            book(trades, row, booking, tick, rejected_candidates, MODELLED, interval, underlying,
                 {"family": idea.family, "entry_at": idea.entry_at, "contract": _contract_inputs(contract)})   # T-4125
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
    booking = getattr(ctx, "booking", None) or {}   # T-4125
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

    history_start = getattr(ctx, "history_from", None)
    missing: dict[date, str] = {}   # T-3806: decided once the underlying's first real option bar is known
    for session in sessions:
        if history_start is not None and session < history_start:   # owner 13 Nov 2026: never tested, counted apart
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, BEFORE_HISTORY_FROM)
            continue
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
            missing[session] = NOT_LISTED_AT_SESSION if snapshot else NO_POINT_IN_TIME_CATALOGUE
            continue
        contracts_by_session[session] = catalogue
        for contract in catalogue:  # only contracts listed at that session's open can enter the replay
            if contract.tradingsymbol.endswith(UNCAPTURED):
                continue
            bars = option_bars(contract) if contract.tradingsymbol in loaded or has_file(contract.tradingsymbol) else []
            if bars:
                first_option = min(first_option or bars[0].session, bars[0].session)
    for session, reason in missing.items():
        # T-3806 (lead 17 Nov 2026): before the underlying's first real option bar the layer has no data at all (Kite keeps
        # no bars of expired contracts), so no catalogue could make the session testable: BEFORE_LAYER_DATA, reported
        # apart (not_evaluated_summary), never a pass and never counted as unknown
        if first_option is None:   # review S3: no option bar at all is a capture to check, never "before the data"
            _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, NO_OPTION_BARS_CAPTURED)
        elif session < first_option:
            if not_evaluated is not None:
                _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, BEFORE_LAYER_DATA)
        else:
            _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, reason)
    if first_option is None:
        return []
    trades: list[dict] = []
    ema_busy: datetime | None = None   # T-3021: the 44 EMA family's own busy time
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
        def enter_on(signal, family: str, candidate: dict, busy: datetime | None, more: dict) -> datetime | None:
            """The one recorded-premium entry of a same-day signal (the 44 EMA family): -> the busy time."""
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
            if not book(trades, trade, booking, contract.tick_size, rejected_candidates, REAL_OPTION, "minute",
                        underlying, {**candidate, "contract": _contract_inputs(contract)}):   # T-4125: never booked
                return busy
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
                              PREMIUM_UNAVAILABLE, why)
        for idea, contract in trial_day_ideas(ctx, underlying, session, bars, sessions_bars, sessions, prev, "minute",
                                              contracts, option_bars, trial_rejected):
            row = _walked_trade(REAL_OPTION, "minute", underlying, session, idea, contract, ctx.costs, ctx.labelling,
                                ctx.lots, {**base, **_horizon_fields([session], 1),
                                           "months_to_expiry": round((contract.expiry - session).days / 30, 1)})
            book(trades, row, booking, contract.tick_size, rejected_candidates, REAL_OPTION, "minute", underlying,
                 {"family": idea.family, "entry_at": idea.entry_at, "contract": _contract_inputs(contract)})   # T-4125
    current["session"] = None
    for session in sorted(uncaptured):
        _record_not_evaluated(not_evaluated, REAL_OPTION, underlying, session, CONTRACT_NOT_CAPTURED)
    return trades


def _has_file(cache: Cache, tradingsymbol: str) -> bool:
    return any(p.is_file() for p in cache._paths("options_minute", tradingsymbol))


# ── EQUITY layer (T-225) ──────────────────────────────────────────────────────────────────────────────────────


def mirror_bars(bars: list[Bar], pivot: float) -> list[Bar]:
    """Reflect prices around ``pivot`` (p -> 2*pivot - p) so a short trade can use the long-only labeller."""
    f = lambda p: 2 * pivot - p
    return [Bar(b.ts, f(b.open), f(b.low), f(b.high), f(b.close), b.volume) for b in bars]


def label_equity(side: str, entry: float, stop: float, target: float, quantity: int, bars: list[Bar],
                 entry_at: datetime, costs: dict, labelling: dict, minutes: int, next_open: bool = False) -> dict:
    """``label_option_trade`` (same T1/stop/ambiguous-bar rules) for a cash trade, with equity costs. A SELL is
    labelled on mirrored prices; costs use the real prices and the intraday or delivery block by holding period.

    T-2645: ``entry`` is the card's price (the trigger bar's close, known when that bar has closed at ``entry_at``);
    the trade fills as a market order at the next bar's open on the same IST day (MARKET, as the option layers since
    T-2496 / T-2735), never at the close the card was computed from. ``entry`` in the result is that fill,
    ``planned_entry`` the card's price. T-2802 ``next_open`` (a multi-day idea, lifecycle.fills_next_open): a card on
    the session's last bar fills at the next session's open, fill_basis OVERNIGHT_GAP_OPEN (an intraday idea: no fill)."""
    short = side == "SELL"
    f = (lambda p: 2 * entry - p) if short else (lambda p: p)
    view = mirror_bars(bars, entry) if short else bars
    rules = {"ambiguous_bar_rule": labelling.get("ambiguous_bar_rule", "stop_first"), "bar_interval_minutes": minutes,
             "entry_order": MARKET, "next_open": next_open}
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
    cost = tariff_round_trip(fill, exit_price, quantity, side, costs.get(basis), basis)   # T-3385: the one formula
    gross = float(label["gross_rupees"])
    if cost is None:   # a missing rate: charges UNAVAILABLE, never 0
        return {**label, "entry": fill, "planned_entry": entry, "exit_price": round(exit_price, 2), "stop": stop,
                "t1": target, "cost_rupees": None, "costs": None, "net_rupees": None, "cost_basis": basis,
                "slippage_rupees": None}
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
    if ctx.equity.get("universe") == fo_eligibility.UNIVERSE:   # T-4128: stocks with stock futures on a tested day
        return [s for s in fo_universe_names(ctx) if _has_daily(ctx.cache, s)]
    if ctx.equity.get("universe", "total_market") == "total_market":
        names = total_market_symbols(ctx.cache.root, ctx.config, all_snapshots=True)
        for extra in (liquidity_universe(ctx.cache.root, ctx.config), stored_universe(ctx.cache.root, ctx.config)):
            if extra is not None:   # T-2756: the stored universe's members hold daily bars by construction
                have = set(names)
                names = names + sorted(s for s in extra.runs if s not in have and _has_daily(ctx.cache, s))
        if names:
            return names
    return [u for u in ctx.cache.underlyings() if nse_symbol(u, ctx.config) == u]  # stocks only


def fo_universe_names(ctx: "Context") -> list[str]:
    """T-4128: every stock eligible (stock futures listed) on a tested session, from the fo_eod universe; [] unbuilt."""
    elig = _fo_universe(ctx)
    return fo_eligibility.tested_names(elig, ctx.history_from) if elig is not None else []


def _fo_universe(ctx: "Context"):
    """T-4128: the built fo_eod eligibility universe (fo_eligibility.FoEligibility); None when not built."""
    root = getattr(ctx.cache, "root", None)
    return fo_eligibility.universe(root, ctx.config) if root else None


def _record_fo_no_bars(elig, symbol: str, held: set, since: date, sink) -> None:
    """T-4128: every session from ``since`` ``symbol`` was F&O-eligible that ``held`` (its bar sessions) lacks is
    NOT_EVALUATED (NO_REPLAY_BARS): counted, never dropped, never given made-up bars."""
    for a, b in (elig.runs.get(symbol, ()) if elig is not None else ()):
        for k in range(a, b + 1):
            if elig.days[k] >= since and elig.days[k] not in held:
                _record_not_evaluated(sink, EQUITY, symbol, elig.days[k], NO_REPLAY_BARS)


def record_fo_universe_excluded(ctx: "Context", stocks: list[str], sink: dict) -> dict:
    """T-4128: a stock eligible on a tested session that the run cannot replay (no daily bars held) is NOT_EVALUATED
    (NO_REPLAY_BARS) on each eligible session, never dropped; returns the counts the run summary reports."""
    elig = _fo_universe(ctx)
    if elig is None:
        return {"basis": fo_eligibility.FO_EOD_FUTURES, "state": "NOT_BUILT", "eligible": 0, "replayed": 0,
                "excluded_no_bars": 0, "excluded": []}
    names = fo_eligibility.tested_names(elig, ctx.history_from)
    replayed = set(stocks)
    excluded = [s for s in names if s not in replayed]
    for symbol in excluded:
        _record_fo_no_bars(elig, symbol, set(), ctx.history_from, sink)
    return {"basis": fo_eligibility.FO_EOD_FUTURES, "state": "BUILT",
            "from": elig.days[0].isoformat() if elig.days else None,
            "until": elig.days[-1].isoformat() if elig.days else None, "eligible": len(names),
            "replayed": len(names) - len(excluded), "excluded_no_bars": len(excluded), "excluded": excluded}


def _stored_universe_stocks(ctx: "Context") -> list[str]:
    """Every stock whose daily bars the backtest holds: the Total Market snapshots and today's F&O underlyings."""
    names = set(total_market_symbols(ctx.cache.root, ctx.config, all_snapshots=True))
    names |= {u for u in ctx.cache.underlyings() if nse_symbol(u, ctx.config) == u}
    return sorted(s for s in names if _has_daily(ctx.cache, s))


def _fo_list_span(ctx: "Context"):
    """(monthly F&O list, its tested sessions) or (None, []): owner 13 Nov, from history_from to ``until``."""
    return fo_list_span((ctx.model.get("fo_membership") or {}).get("monthly_list") or {}, ctx.history_from)


def exited_fo_members(ctx: "Context") -> list[str]:
    """T-3127: the stocks on an NSE F&O list in force on a tested session that are no longer in today's NFO catalogue
    (data.exited_fo_stocks, the rule the night fetch shares)."""
    return exited_fo_stocks(ctx.cache, (ctx.model.get("fo_membership") or {}).get("monthly_list") or {}, ctx.history_from)


def replayable_exited(ctx: "Context", intervals: Iterable[str]) -> list[str]:
    """T-3127: the exited F&O members the MODELLED layer replays: a dated lots file is configured and the stock has
    daily and ``intervals`` bars cached (sessions without bars are counted FO_MEMBER_NO_BARS by the replay)."""
    if model_lots(ctx.model) is None:
        return []
    cache = ctx.cache
    return [s for s in exited_fo_members(ctx) if _has_daily(cache, s)
            and any(p.is_file() for i in intervals for p in cache._paths(i, s))]


def record_fo_member_sessions(ctx: "Context", symbol: str, have: set, sink, since: date | None,
                              reason: str = FO_MEMBER_NO_BARS) -> None:
    """T-3127: every tested session ``symbol`` was on the F&O list in force but ``have`` (its bar sessions) lacks, from
    ``since`` (an incremental resume point) on, NOT_EVALUATED under ``reason``; never dropped, never given made-up bars."""
    fo_list, span = _fo_list_span(ctx)
    for session in span:
        if (since is None or session >= since) and session not in have and symbol in (fo_list.in_force(session) or ()):
            _record_not_evaluated(sink, MODELLED, symbol, session, reason)


def record_unreplayed_fo_members(ctx: "Context", replayed: list[str], sink: dict) -> None:
    """T-2756 survivorship, T-3127 real reasons: a stock on an F&O list that has since left the NFO catalogue and that
    the run did not replay is NOT_EVALUATED on each of its sessions, never dropped: FO_MEMBER_NO_BARS (no bars held), or
    LOT_NOT_KNOWN when it has bars but no dated lots file is configured."""
    have = set(replayed)
    no_lots = model_lots(ctx.model) is None
    for symbol in exited_fo_members(ctx):
        if symbol in have:
            continue
        reason = LOT_NOT_KNOWN if no_lots and _has_daily(ctx.cache, symbol) else FO_MEMBER_NO_BARS
        record_fo_member_sessions(ctx, symbol, set(), sink, None, reason)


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
                if k in used_set and liquid.days[k] >= ctx.history_from:   # owner 13 Nov: tested span only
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
            _record_no_replay_bars(ctx, survivors, symbol, set(), ctx.history_from, not_evaluated)
        if eq.get("universe") == fo_eligibility.UNIVERSE:   # T-4128: the same for an F&O-eligible stock
            _record_fo_no_bars(_fo_universe(ctx), symbol, set(), ctx.history_from, not_evaluated)
        return []
    bars = resample(raw, minutes)
    grouped = by_session(bars)
    sessions = sorted(grouped)
    since = resume({"series": bars, "daily": daily, "sessions": sessions}) if resume is not None else None
    # owner 13 Nov 2026: ideas open only on sessions from history_from; the daily contexts read every stored bar (warm-up)
    first = ctx.history_from if since is None else max(since, ctx.history_from)
    run_sessions = [s for s in sessions if s >= first]
    _record_no_replay_bars(ctx, survivors, symbol, set(sessions), first, not_evaluated)
    eligible_sessions = None
    universe_basis: dict[date, str] = {}
    if eq.get("universe") == fo_eligibility.UNIVERSE:   # T-4128: that day's stock-futures set, never today's list
        eligible_sessions = set()
        elig = _fo_universe(ctx)
        for session in run_sessions:
            if elig is None or not elig.defined(session):
                _record_not_evaluated(not_evaluated, EQUITY, symbol, session, NO_POINT_IN_TIME_UNIVERSE)
                continue
            universe_basis[session] = fo_eligibility.FO_EOD_FUTURES
            if elig.member(symbol, session):
                eligible_sessions.add(session)
        _record_fo_no_bars(elig, symbol, set(sessions), first, not_evaluated)   # eligible, no bars: counted
    elif eq.get("universe", "total_market") == "total_market":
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
                             idea.entry_at, ctx.costs, ctx.labelling, minutes,
                             next_open=fills_next_open("EQUITY", idea.horizon))   # T-2802: the equity layer
        fill = label["entry"]   # T-2645: the next bar's open after the card (planned_entry: the card's price)
        exit_at = label.get("first_touch_at") or (max(b.ts for b in horizon_bars)
                                                  if horizon_bars and label.get("exit_price") is not None else None)
        row = {"quantity": quantity, "lot_size_basis": "NOTIONAL", "slippage_rupees": label["slippage_rupees"],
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
                       **bar_fill(filled, window),
                       # T-4126: the P&L by the day it is marked or exited (a 10-session Flash buy over its sessions)
                       **pnl_fields(horizon_bars, fill, label.get("exit_price"), exit_at, quantity,
                                    DIRECTION[idea.side], label["net_rupees"])}
        book(trades, row, getattr(ctx, "booking", None) or {}, None, rejected_candidates, EQUITY, f"{minutes}minute",
             symbol, idea)   # T-4125: a fill at the stop (no risk) is never booked
    return trades


def equity_signals(symbol: str, daily: list[Bar], bars: list[Bar], minutes: int, params: dict | None = None) -> list[dict]:
    """T-3587: the EQUITY layer's own ideas on one stock (``simulate_equity`` with SELL kept, as ``equity_trades``) as plain
    signals for a research row that re-walks them on another instrument: family, side (+1 BUY / -1 SELL), ``entry_at``
    (the card's time: the next bar opens the trade), the card's stop and first target, and the idea's own time limit in
    sessions (``time_limit_sessions``: a FLASH buy 10, an intraday cash short 1). ``bars``: the stock's ``minutes`` bars
    (the layer's 15-minute interval); every session of them is tried, the universe is the caller's."""
    params = params or load_params()
    sessions = sorted({b.session for b in bars})
    ideas = simulate_equity(symbol, daily, bars, minutes, sessions, params, allow_sell=True)
    return [{"family": i.family, "side": 1 if i.side == "BUY" else -1, "session": i.opened_session, "entry_at": i.entry_at,
             "stop": float(i.stop), "target": float(i.targets[0]), "sessions": time_limit_sessions(i.horizon, params)}
            for i in ideas if i.targets]


# ── regime cells (T-225) ──────────────────────────────────────────────────────────────────────────────────────

class RegimeContext:
    """Regime inputs for every trade, as of the previous close, from ``backtest.selection.regime`` (the live
    gate uses the same functions). Missing NIFTY or VIX history yields UNAVAILABLE in the key, never a guess."""

    def __init__(self, ctx: "Context") -> None:
        from backtest.selection import load_config as selection_config
        from backtest.selection.regime import atr_percentile_by_bar, vix_state
        from shared.contracts.daily_trend import before, trend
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
        from shared.contracts.daily_trend import before, trend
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

# T-4124 (quant study 20 Nov 2026: the MODELLED layer ran on 5-minute AND 1-minute bars over the same sessions, so every
# signal of the short 1-minute span was stored twice, 22,994 second rows, and any count or sum over trades.jsonl was up
# to 54 % too high). The 5-minute series already holds the sessions only in the 1-minute archive (data.intraday_bars),
# so a run replays the MODELLED layer on ONE bar basis (backtest.yaml engine.underlying_intervals, 5minute; the row's
# ``interval`` and ``data_basis`` state it) and stores one row per signal.
ONE_BAR_BASIS = ("the MODELLED layer replays one bar basis per run (T-4124: two intervals stored every signal twice); "
                 "give one interval (backtest.yaml engine.underlying_intervals / --intervals)")


def one_row_per_signal(trades: list[dict]) -> None:
    """T-4124: raise when two rows of one layer and symbol carry the same ``engine_signal_id`` (a signal stored twice)."""
    seen: set[tuple] = set()
    for row in trades:
        sid = row.get("engine_signal_id")
        if sid is None:
            continue
        key = (row.get("layer"), row.get("symbol"), sid)
        if key in seen:
            raise ValueError(f"signal {sid} of {row.get('symbol')} is stored twice in the {row.get('layer')} layer "
                             f"(second row on {row.get('interval')} bars): one row per signal (T-4124)")
        seen.add(key)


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
    from backtest.core.sizing import refuse_martingale
    refuse_martingale(config, "backtest.yaml")   # T-4129: a run never starts on martingale or doubling sizing
    root = Path(root or data_root(config) or "")
    cache = Cache(root, config)
    ctx = Context(config, cache)
    engine = config.get("engine") or {}
    par = config.get("parallel") or {}
    intervals = intervals or list(engine.get("underlying_intervals") or ["5minute"])
    layers = layers or (([REAL_OPTION] if engine.get("real_option", True) else []) + [MODELLED]
                        + ([EQUITY] if ctx.equity.get("enabled") else []))
    if MODELLED in layers and len(set(intervals)) != 1:
        raise ValueError(ONE_BAR_BASIS)
    universe = symbols or cache.underlyings()
    tasks: list[tuple] = []
    if MODELLED in layers or REAL_OPTION in layers:
        tasks += [("FO", u, tuple(intervals), tuple(layers)) for u in universe]
    exited: list[str] = []
    if MODELLED in layers and not symbols:   # T-3127: exited F&O stocks, MODELLED only (no live contracts to replay)
        exited = replayable_exited(ctx, intervals)
        tasks += [("FO", u, tuple(intervals), (MODELLED,)) for u in exited]
    stocks: list[str] = []
    if EQUITY in layers and ctx.families & set(EQUITY_FAMILIES):
        if ctx.equity.get("universe") == fo_eligibility.UNIVERSE:   # T-4128: before the units and the checkpoint key
            fo_eligibility.ensure(ctx, progress=progress)
        elif ctx.equity.get("universe", "total_market") == "total_market":   # T-2756: before the units and the checkpoint key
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
    # P0 (18 Nov 2026): the input files this run reads, after its own stored-universe build (cli run compares at the end)
    manifest = checkpoint.parts["manifest"] if checkpoint is not None else inc.input_manifest(root, config)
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

    inc.compute_units(config, root, tasks, workers, store, full, merge, checkpoint=checkpoint, progress=progress)
    one_row_per_signal(trades)   # T-4124: fails closed on a second row of one signal
    if checkpoint is not None and checkpoint.reset_reason:
        counts["checkpoint_reset"] = checkpoint.reset_reason
    if checkpoint is not None:
        checkpoint.clear()   # every unit is merged: the next run starts fresh (and resumes from the store as before)
    if EQUITY in layers and ctx.equity.get("universe") == fo_eligibility.UNIVERSE and not symbols:
        counts["equity_universe"] = record_fo_universe_excluded(ctx, stocks, gaps)   # T-4128: excluded, with a count
    elif stocks and not symbols:
        record_unreplayed_members(ctx, stocks, gaps)   # T-1582: liquidity members without replay bars are counted
    if MODELLED in layers and not symbols:
        record_unreplayed_fo_members(ctx, list(universe) + exited, gaps)   # T-2756 / T-3127: left, and not replayed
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
                       gate_config_version=(store or {}).get("key", {}).get("gate_config_version"),
                       input_manifest=manifest)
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
