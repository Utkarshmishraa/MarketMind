"""Staged option alerts: WATCHLIST → IDEA ("BUY … above ₹X") → ACTIVATED → targets / stop / expiry.

Mirrors the observed external workflow. Every stage is decided at a 1-minute bar close using only
bars up to that minute: the underlying breaks its previous-day high (CE) / low (PE) and holds;
a watchlist names the contract; after the option pulls back an idea quotes the entry just above
the recent premium high; the idea activates when the premium trades through it.
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, Mapping

import yaml

import market_rates
import shared.session
from shared.contracts.kite_names import INDEX_ROOT_ALIASES
from shared.contracts.option_facts import implied_vol
from ideas.ideas.equity import DailyContext
from ideas.ideas import loss_filters
from ideas.ideas.evidence import entry_evidence
from ideas.ideas.lifecycle import Idea, IdeaEvent, stable_id, step_option
from ideas.ideas.messages import DERIVATION_KEY
from ideas.ideas.params import staged_time
from shared.contracts.option_facts import bs_price
from ideas.ideas.options import (EXPIRY_WEEK_SESSIONS, Contract, expiry_week_notice,
                                        session_eligible, sessions_to_expiry)
from ideas.ideas.rvol import SlotProfile, relative_volume, slot_of
from ideas.ideas.series import IST, Bar
from ideas.ideas.simulate import contract_payload

# T-905 / SSOT-02: the fixed NSE fallback roots (T-415 scope; BSE indices come from instruments.yaml) in every alias
# form from the one index-name home (shared.contracts.kite_names), e.g. "NIFTY FIN SERVICE"
FALLBACK_INDEX_ROOTS = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
INDEX_ROOTS = frozenset(a for a, r in INDEX_ROOT_ALIASES.items() if r in FALLBACK_INDEX_ROOTS)
# T-415: the configured index list (segment INDEX rows, enabled or not), e.g. SENSEX (T-409). INDEX_ROOTS stays as the
# fallback when the file cannot be read.
INSTRUMENTS_PATH = Path(__file__).resolve().parents[2] / "config" / "instruments.yaml"
# T-364 (D-002): shown on index cards instead of a VWAP value; the VWAP condition is not applied to an index.
INDEX_VWAP_NOTE = "VWAP: not available for the index (an index has no traded volume); VWAP condition not applied"
STOCK_OPTION_CARRY_NOTICE = (
    "Stock options are physically settled. Avoid carrying through E-4: NSE Clearing circular 009/2020 charges "
    "delivery margin from four trading days before expiry."
)
# G7 (time-awareness audit #25): the staged rule's opening range and its session-high start were 09:45 / 09:20 literals;
# they are now minutes after the day's CM_CAS open from the session schedule (identical on every regular session).
OPENING_RANGE_MINUTES = 30      # the gap level's opening range: open .. open + 30 min (was "< 09:45")
SESSION_HIGH_SKIP_MINUTES = 5   # plan_idea's session premium high ignores the first 5 minutes (was ">= 09:20")
SPECIAL_SESSION_NOT_RUN = ("Special session: the staged rule does not run (its 09:45 / 14:30 / 15:00 times are "
                           "calibrated on regular sessions only)")


def opening_range_end(day: date) -> datetime | None:
    """End of the staged opening range on ``day``: the CM_CAS open + OPENING_RANGE_MINUTES (09:45 IST on a regular
    session). None when no schedule era covers the day (fail closed: no gap level). The one definition for the rule
    (find_watch) and the Desk's 'why no index idea' line (desk_watch.index_why_none)."""
    opened = shared.session.session_open_at(day, "CM_CAS")
    return opened + timedelta(minutes=OPENING_RANGE_MINUTES) if opened else None


def special_session_skip(day: date, schedule: shared.session.Schedule | None = None) -> str | None:
    """G7 #25: the reason the staged lane (watchlist, ideas, the NIFTY index plan) does not run on ``day``, or None.
    A special session (Muhurat Sun 8 Nov 2026: CM continuous 14:20-15:15) is outside the rule's fixed 09:45-15:00
    window; whether Kite's special-session candles anchor at 09:15 or at the session open is unverified (audit F5), so
    the lane says so instead of silently producing nothing (or raising on an empty opening range)."""
    return SPECIAL_SESSION_NOT_RUN if (schedule or shared.session.load()).special_session(day) is not None else None


def stock_card_notices(contract: Contract, session: date) -> list[str]:
    """The physical-settlement reasons a stock-option card carries: always the E-4 carry notice, and the expiry-week
    notice (options.expiry_week_notice, shared with the intraday option family) when the contract has
    EXPIRY_WEEK_SESSIONS or fewer NSE trading sessions left (T-1592)."""
    left = sessions_to_expiry(session, contract.expiry)
    return [STOCK_OPTION_CARRY_NOTICE] + ([expiry_week_notice(left)] if left <= EXPIRY_WEEK_SESSIONS else [])


def staged_defaults() -> dict:
    """Calibrated staged parameters from config/ideas.yaml (single source of truth)."""
    from ideas.ideas.params import load_params
    return dict(load_params()["staged"])


@functools.lru_cache(maxsize=8)
def configured_index_roots(path: str | None = None) -> frozenset[str]:
    """T-415: names of config/instruments.yaml rows with segment INDEX (underlying, option_root, instrument_id,
    upper-cased; enabled or not). Cached. Missing or unreadable file: empty
    set (callers fall back to INDEX_ROOTS), never raises."""
    try:
        raw = yaml.safe_load(Path(path or INSTRUMENTS_PATH).read_text(encoding="utf-8")) or {}
        names: set[str] = set()
        for row in (raw.get("instruments") or []) if isinstance(raw, dict) else []:
            if isinstance(row, dict) and str(row.get("segment") or "").upper() == "INDEX":
                names |= {str(row[k]).upper() for k in ("underlying", "option_root", "instrument_id") if row.get(k)}
        return frozenset(names)
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        return frozenset()


def is_index_symbol(symbol: str, path: str | None = None) -> bool:
    """NIFTY / BANKNIFTY / FINNIFTY / MIDCPNIFTY (and the 'NIFTY 50' spot name) plus every segment INDEX row of
    config/instruments.yaml (T-415, e.g. SENSEX): index instruments have no traded volume (Kite index candles and
    ticks carry none), so no volume-based quantity is ever computed for them (D-002)."""
    return (str(symbol).strip().upper() in INDEX_ROOTS or symbol.startswith("NIFTY")
            or str(symbol).upper() in configured_index_roots(None if path is None else str(path)))


def find_breakout_at(prev: DailyContext, bars: list[Bar], side: str, params: dict,
                     now: datetime | None = None, profile: SlotProfile | None = None) -> tuple[datetime, float] | None:
    """Immediate entry: a 5-minute close at a new session extreme beyond the previous-day level, on the VWAP
    side, with bucket volume ≥ at_volume_ratio × that 5-minute slot's average over earlier sessions (T-876: time-of-day
    relative volume, ideas.ideas.rvol; was × the session's earlier bucket average). No daily-trend filter.
    No ``profile`` (or no history for the slot) = relative volume unknown: no immediate entry (fails closed).

    T-361 (F-002/H-001): only COMPLETE 5-minute buckets are evaluated. A bucket is complete once its last minute
    (start + 4 min) has closed; when that minute has no bar, once the first later bar has closed. The returned time is
    that moment (never later than the bars it was decided on), so a pass at 10:17 can never emit an event stamped 10:20
    and the same closed bars always give the same answer (live == replay). ``now`` (the live pass clock) additionally
    ignores any bar that has not closed by then. No volume (VWAP undefined) fails the VWAP condition closed."""
    if now is not None:
        bars = [b for b in bars if b.ts + timedelta(minutes=1) <= now]
    level = prev.high if side == "CE" else prev.low
    earliest = staged_time(params, "earliest", bars[0].session) if bars else None   # T-2500: schedule-relative
    buckets: dict[datetime, list[Bar]] = {}
    for bar in bars:
        buckets.setdefault(bar.ts.replace(minute=bar.ts.minute // 5 * 5, second=0, microsecond=0), []).append(bar)
    ordered = sorted(buckets.items())
    pv = vol = 0.0
    extreme = None
    for position, (start, group) in enumerate(ordered):
        end = start + timedelta(minutes=5)
        if group[-1].ts + timedelta(minutes=1) >= end:
            known_at = end
        elif position + 1 < len(ordered):
            known_at = ordered[position + 1][1][0].ts + timedelta(minutes=1)
        else:
            break   # the forming bucket: not decided until it is complete
        for bar in group:
            pv += (bar.high + bar.low + bar.close) / 3 * bar.volume
            vol += bar.volume
        close, volume = group[-1].close, sum(b.volume for b in group)
        high, low = max(b.high for b in group), min(b.low for b in group)
        vwap = pv / vol if vol else None   # T-364: never substitute the close for a missing VWAP
        ratio, _unavailable = relative_volume(volume, slot_of(start, 5), profile)
        if extreme is not None and end.astimezone(IST).time() >= earliest and ratio is not None:
            fresh = close > extreme if side == "CE" else close < extreme
            beyond = close > level if side == "CE" else close < level
            vwap_ok = vwap is not None and (close >= vwap if side == "CE" else close <= vwap)
            if fresh and beyond and vwap_ok and ratio >= params["at_volume_ratio"]:
                return known_at, close
        extreme = (high if extreme is None else max(extreme, high)) if side == "CE" else             (low if extreme is None else min(extreme, low))
    return None


# T-875 (industry-standard audit 16 Oct 2026): premiums are rounded to the exchange tick, never to a "published
# premium" ladder (0.5 / 1 / 5 steps moved stops and targets by up to Rs 5). NSE options trade in Rs 0.05 ticks (index
# options; stock options on underlyings at Rs 250 or above) or Rs 0.01 (stock options below Rs 250 since 3 Nov 2025):
# NSE circular FAOP70382 (https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf) and the contract
# specifications (https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications), read
# 16 Oct 2026. Every multiple of 0.05 is a valid price under both, so 0.05 is used; the per-contract tick from the
# instrument master is a refinement (T-876).
OPTION_TICK = 0.05


def nice_premium(value: float, *, round_down: bool = False, tick: float | None = None) -> float:
    """A premium on the exchange tick: nearest tick, or (a stop) the tick at or below so the stop is never tightened.
    T-876: ``tick`` = the contract's own Kite tick_size when known; OPTION_TICK is the fallback."""
    step = tick if tick and tick > 0 else OPTION_TICK
    units = math.floor(value / step + (1e-9 if round_down else 0.5))
    return round(units * step, 2)


def entry_round(value: float, tick: float) -> float:
    """The buy-above trigger on the exchange tick at or above ``value`` (T-875: was a 0.1 / 1.0 ladder)."""
    step = tick if tick and tick > 0 else OPTION_TICK
    return round(math.ceil(value / step - 1e-9) * step, 2)


@dataclass
class StagedSetup:
    symbol: str
    side: str                 # CE | PE
    session: date
    level: float              # PDH for CE, PDL for PE
    breakout_at: datetime | None = None
    watch_at: datetime | None = None
    contract: Contract | None = None
    spot_at_watch: float | None = None
    reasons: list[str] = field(default_factory=list)


def index_levels(symbol: str, prev: DailyContext, opening: list[Bar], params: dict,
                 contracts: list[Contract] | None = None, session: date | None = None) -> dict:
    """Pre-market plan for an index: bullish above the previous-day high, bearish below the opening-range low.

    With the Kite option catalogue, the plan names the CE to watch at the bullish level and the PE at the
    bearish one (same chooser as the index entry alerts). A watch, not an entry: the entry alert follows only
    if the break sustains.
    """
    multiples = params.get("index_target_atr", [0.26, 0.48, 0.9])
    up = prev.high
    down = min(b.low for b in opening) if opening else prev.low
    plan = {"symbol": symbol, "bullish_above": round(up, 2), "bearish_below": round(down, 2),
            "upside": [round(up + m * prev.atr) for m in multiples],
            "downside": [round(down - m * prev.atr) for m in multiples],
            "atr": round(prev.atr, 2), "previous_close": round(prev.close, 2)}
    watch, reasons = {}, {}
    for side, level in (("CE", up), ("PE", down)):
        if not contracts or not session:
            reasons[side] = ("no option catalogue was available when the plan was built" if not contracts
                             else "no session date to choose an expiry from")
            continue
        pick = choose_staged_contract(contracts, level, side, session, prev.atr, params, True)
        if pick:
            watch[side] = contract_payload(pick)
            continue
        eligible, minimum = expiry_eligible(contracts, side, session, params, True)
        reasons[side] = (f"no {side} contract with at least {minimum} trading sessions to expiry in the catalogue"
                         if not eligible else
                         f"no 100-point {side} strike {'at or below' if side == 'CE' else 'at or above'} "
                         f"{level:,.0f} on the {min(c.expiry for c in eligible):%d %b} expiry")
    if contracts and session:   # an unnamed side is not an error here: contract_reasons says why
        plan["contracts"] = watch
    if reasons:   # FT-06: a side without a named contract always says why (the card shows this, never "rerun replay")
        plan["contract_reasons"] = reasons
    crossed = band_crossed(plan)
    if crossed:
        plan["band"], plan["band_reason"] = "CROSSED", crossed
    return plan


def band_crossed(plan: dict) -> str | None:
    """T-2664 (2 Nov 2026: "bullish above 23,118; bearish below 23,213"): the plan's band is bullish above the
    previous-day high and bearish below the opening-range low, so an open above the previous-day high puts the
    bearish trigger ABOVE the bullish one and the downside targets above the bullish trigger. Such a plan is not
    clear: the reason in words, else None. Reads a built plan or a stored one (numbers or numeric strings)."""
    try:
        up, down = float(plan.get("bullish_above")), float(plan.get("bearish_below"))
    except (TypeError, ValueError):
        return None
    if down <= up:
        return None
    return (f"not clear today: NIFTY opened above the previous-day high {up:,.0f}, so the opening-range low "
            f"{down:,.0f} is above it and the bullish and bearish levels cross; no bias from this plan")


def index_min_sessions(params: dict) -> int:
    """T-597 (decision D-22, user 9 Oct 2026): the index-option expiry floor in NSE TRADING SESSIONS, from
    ``staged.index_min_sessions_to_expiry`` (config/ideas.yaml, default 3). A run overrides it by passing its own
    params dict (replay / backtest: ``backtest.tools.dte_floor_study --floors 2 3 5``). Applies to every index
    target (NIFTY weekly, BANKNIFTY monthly)."""
    return int(params["index_min_sessions_to_expiry"])


def expiry_floor(params: dict, index: bool) -> int:
    """The staged expiry floor in NSE trading sessions: index ``index_min_sessions`` or stock
    ``staged.stock_min_sessions_to_expiry``. A contract with fewer sessions left is outside the staged levels' horizon
    (T-2003: personal levels switch to same-day premium levels there)."""
    return index_min_sessions(params) if index else int(params["stock_min_sessions_to_expiry"])


def expiry_eligible(contracts: list[Contract], side: str, session: date, params: dict,
                    index: bool) -> tuple[list[Contract], int]:
    """Contracts of ``side`` far enough from expiry, and the minimum applied.

    Index (T-597, D-22): at least ``index_min_sessions(params)`` trading sessions to expiry, counted by
    ``shared.session.trading_sessions_to_expiry`` (entry day not counted, expiry day counted, weekends and NSE
    holidays excluded): with 3, a Friday entry on a Tuesday weekly (Mon + Tue = 2) moves to the next weekly.
    Stock options (T-1592, was T-598's five): at least ``staged.stock_min_sessions_to_expiry`` trading sessions (3):
    the current month on E-4 and E-3, the next month from E-2. In the 21-23 Oct 2026 roll week the next-month
    contracts were thin while the current month traded about 23x the volume (docs/reviews/2026-10/
    t1592-expiry-week-contract.md). NSE Clearing circular 009/2020 (NCL/CMPT/43262, 17 Jan 2020,
    https://nsearchives.nseindia.com/content/circulars/CMPT43262.pdf, retrieved 29 Oct 2026) levies delivery margins
    from Expiry-4 EOD (10 %, rising to 70 % at E-1) on contracts settled by delivery, i.e. potential ITM long options,
    so a card inside that window says so (``stock_card_notices``). A missing key fails (no code default).
    """
    minimum = expiry_floor(params, index)
    return session_eligible(contracts, side, session, minimum), minimum   # T-1610: the one floor helper (options.py)


NO_LIQUID_STRIKE = "NO_LIQUID_STRIKE"
# T-2396 (live 30 Oct 09:55: 36 of 55 refused sides were 'no live quote (no quote read)', i.e. a quote still on its way,
# not an illiquid strike): a judge answers QUOTE_PENDING_TEXT for a strike whose quote has not arrived yet. The chooser
# then stops (a later strike is never taken in its place) and the side is recorded QUOTE_PENDING: no idea this pass
# (fail closed), judged again on a later pass once the quote has landed.
QUOTE_PENDING = "QUOTE_PENDING"
QUOTE_PENDING_TEXT = "quote still coming"


@dataclass
class StrikeLiquidity:
    """T-2013 (expert review 26 Oct 2026 #3: SONACOMS 780CE OI 86 lots, IREDA spread 2.48 %, IDEA 11PE premium 0.46
    whose costs were about its whole loss): liquidity INSIDE the strike choice, before an idea exists. ``judge``
    returns None when a contract passes (OI, spread, premium floor: ``liquidity.strike_liquidity_reason``) or the
    reason it fails. The chooser tries the rule's strike, then the next strikes nearest the spot (toward ATM), at most
    ``max_strikes``; none passes = no contract, recorded in ``refused`` as {"<underlying> <side>": {reason, tried}}.
    T-2396: a strike whose judge answers QUOTE_PENDING_TEXT ends the walk with no contract, recorded QUOTE_PENDING; a
    side chosen later drops its QUOTE_PENDING record."""
    judge: Callable[[Contract], str | None]
    max_strikes: int = 3
    refused: dict = field(default_factory=dict)
    # T-3132 (finding 1): the contract's live quoted spread, % of mid, for the cost filter at an activation at this time;
    # None = no usable live quote (the filter then reads the measured table). ``spreads_read`` keeps each answer for its
    # activation, so a later pass re-deriving the same idea reads the same figure (a stored idea only grows).
    live_spread: Callable[[Contract, datetime], float | None] | None = None
    spreads_read: dict = field(default_factory=dict)

    def spread_at(self, contract: Contract, at: datetime) -> float | None:
        if self.live_spread is None:
            return None
        key = spread_key(contract.tradingsymbol, at)
        if key not in self.spreads_read:
            self.spreads_read[key] = self.live_spread(contract, at)
        return self.spreads_read[key]


def spread_key(tradingsymbol: str, at: datetime) -> str:
    return f"{tradingsymbol}|{at.timestamp():.0f}"


def choose_staged_contract(contracts: list[Contract], spot: float, side: str, session: date, atr: float,
                           params: dict, index: bool, liquidity: StrikeLiquidity | None = None) -> Contract | None:
    """The staged contract: nearest expiry with at least the expiry floor's sessions left (a nearer expiry with 2 or
    fewer sessions moves to the next one, ``expiry_eligible``), the strike rule's strike. With ``liquidity`` (T-2013,
    the live pass) only a strike that passes its judge; None when no strike of the nearest ones does."""
    eligible, _ = expiry_eligible(contracts, side, session, params, index)
    if not eligible:
        return None
    expiry = min(c.expiry for c in eligible)
    chain = sorted((c for c in eligible if c.expiry == expiry), key=lambda c: c.strike)
    pick = _rule_strike(chain, spot, side, atr, params, index)
    if pick is None or liquidity is None:
        return pick
    pool = [c for c in chain if c.strike % 100 == 0] if index else chain
    nearest = sorted((c for c in pool if c is not pick), key=lambda c: (abs(c.strike - spot), c.strike))
    tried, key, outcome = [], f"{pick.underlying} {side}", NO_LIQUID_STRIKE
    for candidate in [pick, *nearest][:max(1, int(liquidity.max_strikes))]:
        reason = liquidity.judge(candidate)
        if reason is None:
            if (liquidity.refused.get(key) or {}).get("reason") == QUOTE_PENDING:
                del liquidity.refused[key]
            return candidate
        tried.append({"tradingsymbol": candidate.tradingsymbol, "reason": reason})
        if reason == QUOTE_PENDING_TEXT:
            outcome = QUOTE_PENDING
            break
    liquidity.refused[key] = {"reason": outcome, "session": session.isoformat(), "spot": round(spot, 2),
                              "tried": tried}
    return None


def _rule_strike(chain: list[Contract], spot: float, side: str, atr: float, params: dict,
                 index: bool) -> Contract | None:
    """The strike rule's contract on one expiry's chain (sorted by strike)."""
    if index:
        # T-876: config/ideas.yaml staged.index_strike_rule decides (was an ITM code literal while the only strike key,
        # strike_rule, said first_otm). first_itm: CE at or below spot, PE at or above; first_otm: CE above, PE below.
        rule = params.get("index_strike_rule", "first_itm")
        if rule not in ("first_itm", "first_otm"):
            raise ValueError(f"unknown staged.index_strike_rule {rule!r} (first_itm | first_otm)")
        strikes = [c for c in chain if c.strike % 100 == 0]
        itm = rule == "first_itm"
        if side == "CE":
            lower = [c for c in strikes if c.strike <= spot] if itm else []
            higher = [] if itm else [c for c in strikes if c.strike > spot]
        else:
            higher = [c for c in strikes if c.strike >= spot] if itm else []
            lower = [] if itm else [c for c in strikes if c.strike < spot]
        if lower:
            return max(lower, key=lambda c: c.strike)
        return min(higher, key=lambda c: c.strike, default=None)
    otm = [c for c in chain if c.strike > spot] if side == "CE" else [c for c in reversed(chain) if c.strike < spot]
    if not otm:
        return None
    if params["strike_rule"] == "atr_target":
        goal = spot + (1 if side == "CE" else -1) * params["strike_atr"] * atr
        return min(otm, key=lambda c: abs(c.strike - goal))
    return otm[0]


def find_watch(symbol: str, prev: DailyContext, bars: list[Bar], side: str, params: dict) -> StagedSetup | None:
    """First minute after the hold period where the break of the previous-day extreme is intact.

    On a gap beyond that extreme the level becomes the opening-range extreme (gap_level='opening_range').
    """
    return _watch_scan(symbol, prev, bars, side, params)[0]


# T-2040: the watch rule's conditions, in the rule's order; a near miss names the first one a side did not meet
NEAR_MISS_CONDITIONS = ("previous_day_level", "hold", "start_time", "latest_time", "vwap")


def watch_near_miss(symbol: str, prev: DailyContext, bars: list[Bar], side: str, params: dict) -> dict:
    """T-2040: the watch rule of ``find_watch`` on the bars so far, condition by condition: {side, level, formed,
    blocked_by (None when the setup formed; else previous_day_level: never closed beyond it, hold: beyond it but never
    for the hold minutes, start_time / latest_time: held only before the start / after the latest time, vwap: held in
    the window on the wrong side of VWAP), the longest run beyond the level and the hold it needs, the first close beyond
    the level and, when never beyond, how close the best close came (points and daily ATRs)}. The same loop as
    find_watch (one rule, never a copy). Recording only: no decision reads it."""
    return _watch_scan(symbol, prev, bars, side, params)[1]


def _watch_scan(symbol: str, prev: DailyContext, bars: list[Bar], side: str,
                params: dict) -> tuple[StagedSetup | None, dict]:
    trace = {"side": side, "level": None, "formed": False, "blocked_by": "previous_day_level", "best_hold_minutes": 0,
             "hold_minutes": params.get("watch_hold_minutes"), "first_beyond_at": None, "closest_points": None,
             "closest_atr": None}
    flags = {"before": False, "after": False, "vwap": False}
    if not bars:
        return None, trace
    level = prev.high if side == "CE" else prev.low
    gapped = bars[0].open > level if side == "CE" else bars[0].open < level
    if gapped and params.get("gap_level") == "opening_range":
        end = opening_range_end(bars[0].session)
        opening = [b for b in bars if end is not None and b.ts < end]
        if not opening:   # no schedule row or no bar in the opening range: no level (was max() of [] -> ValueError)
            return None, trace
        level = max(b.high for b in opening) if side == "CE" else min(b.low for b in opening)
    trace["level"] = round(level, 2)
    setup = StagedSetup(symbol, side, bars[0].session, round(level, 2))
    earliest = staged_time(params, "earliest", bars[0].session)   # T-2500: schedule-relative, per session
    latest = staged_time(params, "latest_watch", bars[0].session)
    index = is_index_symbol(symbol)
    pv = vol = 0.0
    hold_start = None
    for bar in bars:
        pv += (bar.high + bar.low + bar.close) / 3 * bar.volume
        vol += bar.volume
        # T-364 (D-002): an index has no traded volume, so its VWAP is UNAVAILABLE (never the close). For an index the
        # VWAP condition is simply not applied (and the card says so); for a stock a missing VWAP fails closed.
        vwap = None if index or not vol else pv / vol
        beyond = bar.close > level if side == "CE" else bar.close < level
        if not beyond:
            gap = (level - bar.close) if side == "CE" else (bar.close - level)
            if trace["first_beyond_at"] is None and (trace["closest_points"] is None or gap < trace["closest_points"]):
                trace["closest_points"] = round(gap, 2)
            hold_start = None
            continue
        hold_start = hold_start or bar.ts
        if setup.breakout_at is None:
            setup.breakout_at = bar.ts
            trace["first_beyond_at"] = bar.ts.isoformat()
        local = (bar.ts + timedelta(minutes=1)).astimezone(IST).time()
        run = (bar.ts - hold_start).total_seconds() / 60 + 1
        trace["best_hold_minutes"] = max(trace["best_hold_minutes"], int(run))
        held = run >= params["watch_hold_minutes"]
        if index or not params["require_vwap_side"]:
            vwap_ok = True
        else:
            vwap_ok = vwap is not None and (bar.close >= vwap if side == "CE" else bar.close <= vwap)
        if held:   # T-2040: what kept a held break from forming the setup
            flags["before"] |= local < earliest
            flags["after"] |= local > latest
            flags["vwap"] |= earliest <= local <= latest and not vwap_ok
        if held and vwap_ok and earliest <= local <= latest:
            setup.watch_at = bar.ts + timedelta(minutes=1)
            setup.spot_at_watch = bar.close
            setup.reasons = [f"{'above previous-day high' if side == 'CE' else 'below previous-day low'} {level:,.2f}"
                             f" since {hold_start.astimezone(IST):%H:%M} IST",
                             INDEX_VWAP_NOTE if index else
                             f"{'above' if side == 'CE' else 'below'} session VWAP {vwap:,.2f}" if vwap is not None
                             else "VWAP condition not applied"]
            trace.update(formed=True, blocked_by=None)
            return setup, trace
    if trace["closest_points"] is not None and prev.atr:
        trace["closest_atr"] = round(trace["closest_points"] / prev.atr, 3)
    trace["blocked_by"] = ("previous_day_level" if trace["first_beyond_at"] is None else "vwap" if flags["vwap"]
                           else "latest_time" if flags["after"] else "start_time" if flags["before"] else "hold")
    return None, trace


def first_stage(symbol: str, prev: DailyContext, bars: list[Bar], side: str, params: dict,
                now: datetime | None = None,
                profile: SlotProfile | None = None) -> tuple[StagedSetup | None, tuple[datetime, float] | None]:
    """The first stage of one side, decided causally (T-361 / F-013): (watch setup, None), (None, immediate entry) or
    (None, None). The immediate "at" path is taken when its complete 5-minute bucket closed BEFORE any watchlist had
    formed; a watchlist that forms later the same day does not erase it (replay used to look at the whole day). Both
    finders return the first qualifying time from bars closed by then, so the answer for time t depends only on bars
    closed by t: the live pass and the full-day replay agree. Index underlyings have no immediate path (no volume)."""
    if now is not None:
        bars = [b for b in bars if b.ts + timedelta(minutes=1) <= now]
    setup = find_watch(symbol, prev, bars, side, params)
    if is_index_symbol(symbol):
        return setup, None
    at_signal = find_breakout_at(prev, bars, side, params, now, profile)   # T-876: None profile = no "at" path
    if at_signal is not None and (setup is None or at_signal[0] < setup.watch_at):
        return None, at_signal
    return setup, None


def _five_minute_highs(bars: list[Bar]) -> list[tuple[datetime, float, float]]:
    """(bucket end, high, low) for completed 5-minute buckets of 1-minute bars."""
    buckets: dict[datetime, list[Bar]] = {}
    # One authoritative row per minute; duplicate arrivals cannot supply a gap.
    unique = {bar.ts.astimezone(IST): bar for bar in bars}
    for ts, bar in sorted(unique.items()):
        start = ts.replace(minute=ts.minute // 5 * 5, second=0, microsecond=0)
        buckets.setdefault(start, []).append(bar)
    return [(start + timedelta(minutes=5), max(b.high for b in group), min(b.low for b in group))
            for start, group in sorted(buckets.items())
            if len(group) == 5 and all(b.ts.astimezone(IST) == start + timedelta(minutes=i)
                                      for i, b in enumerate(group))]


def plan_idea(setup: StagedSetup, option: list[Bar], params: dict,
              start: datetime | None = None) -> tuple[datetime, float, str] | None:
    """After the watchlist, wait for a premium pullback, then quote entry just above the recent premium high."""
    tick = (setup.contract.tick_size if setup.contract is not None and setup.contract.tick_size
            else params["tick"])   # T-876: the contract's own tick; staged.tick (0.05) is the fallback
    begin = start or setup.watch_at
    today = [b for b in option if b.session == setup.session]
    after = [b for b in today if b.ts + timedelta(minutes=1) >= begin]
    opened = shared.session.session_open_at(setup.session, "CM_CAS")
    high_from = opened + timedelta(minutes=SESSION_HIGH_SKIP_MINUTES) if opened else None
    session_high = max((b.high for b in today if b.ts + timedelta(minutes=1) <= begin
                        and high_from is not None and b.ts >= high_from), default=None)
    expiry = staged_time(params, "idea_expiry", setup.session)
    running = session_high or 0.0
    for bar in after:
        at = bar.ts + timedelta(minutes=1)
        if at.astimezone(IST).time() >= expiry:
            return None
        running = max(running, bar.high)
        pulled_back = running > 0 and (running - bar.close) / running * 100 >= params["pullback_pct"]
        if not pulled_back:
            continue
        seen = [b for b in today if b.ts + timedelta(minutes=1) <= at]
        if params["entry_rule"] == "session_high":
            reference, basis = running, "session premium high"
        elif params["entry_rule"] == "recent_minutes_high":
            reference, basis = max(b.high for b in seen[-params.get("recent_minutes", 3):]), "recent premium high"
        else:
            buckets = [h for end, h, _ in _five_minute_highs(seen) if end <= at]
            if not buckets:
                continue
            reference, basis = buckets[-1], "last completed 5-minute premium high"
        return at, entry_round(reference + tick, tick), basis
    return None


def find_retest(setup: StagedSetup, bars: list[Bar], premium: list[Bar], atr: float, rule: dict, params: dict,
                start: datetime) -> tuple[datetime, float, str] | None:
    """Retest entry (T-185 variant): after the break extends beyond `within_atr` × ATR, the underlying comes back
    within that band of the broken level, then closes beyond the level for `hold_minutes` minutes. Enter at the
    premium of that minute. A close back through the level resets the search."""
    ce = setup.side == "CE"
    level, band = setup.level, rule["within_atr"] * atr
    cutoff = staged_time(params, "idea_expiry", setup.session)
    extended, touched, held = False, False, 0
    for bar in bars:
        end = bar.ts + timedelta(minutes=1)
        if end <= start:
            continue
        if end.astimezone(IST).time() >= cutoff:
            return None
        if not (bar.close > level if ce else bar.close < level):
            extended, touched, held = False, False, 0
            continue
        if not touched:
            near = bar.low <= level + band if ce else bar.high >= level - band
            if extended and near:
                touched, held = True, 0
            elif (bar.close > level + band) if ce else (bar.close < level - band):
                extended = True
            continue
        held += 1
        if held >= rule["hold_minutes"]:
            price = spot_at(premium, end)
            if not price:
                return None
            return end, price, f"retest of the broken level {level:,.2f} held for {held} min"
    return None


def find_approaching(prev: DailyContext, bars: list[Bar], side: str, rule: dict,
                     params: dict, symbol: str = "", stored_at: datetime | None = None,
                     ) -> tuple[datetime, float, float, float | None] | None:
    """APPROACHING notice (T-185 variant): at a volume-window close, the underlying is still short of the
    previous-day level but within `within_atr` × ATR of it, and that window's volume is at least `volume_ratio` ×
    the session's earlier windows. Returns (time, spot, distance in ATR, volume ratio). The daily scan's
    APPROACHING rows (scan.py) use the same ATR-distance idea on daily closes; this is its intraday form.

    T-1430 (live 23 Oct NIFTY: high 22,787.25 at 09:16 against the 22,785 previous-day high, rejected, then
    "approaching" at 09:30 on a falling price): a NEW notice also needs (a) the session has not yet traded through the
    level (high >= level for CE, low <= level for PE) and been pushed back: none for that side for the rest of the
    session; (b) price is not moving away: the window close is not lower (CE) / higher (PE) than the close one window
    earlier (later windows can still qualify).

    ``stored_at``: the time of a notice ALREADY STORED for this idea. A live pass re-derives stored ideas, so a stored
    notice is re-derived exactly as stored (the card the trader saw; T-1491 keys event ids by stage + bar time, so a
    re-derivation without it no longer renames later events either): the window that closed at
    ``stored_at`` under the conditions it was stored with (distance + volume, no T-1430 checks); when the bars no
    longer give that window, the first window by those conditions (the rule before T-1430)."""
    if stored_at is not None:
        hit = _approach_scan(prev, bars, side, rule, params, symbol, strict=False, at=stored_at)
        return hit or _approach_scan(prev, bars, side, rule, params, symbol, strict=False)
    return _approach_scan(prev, bars, side, rule, params, symbol, strict=True)


def _approach_scan(prev: DailyContext, bars: list[Bar], side: str, rule: dict, params: dict, symbol: str,
                   strict: bool, at: datetime | None = None) -> tuple[datetime, float, float, float | None] | None:
    if prev.atr is None or prev.atr <= 0:   # T-369: ATR None = fewer than 14 daily sessions
        return None
    ce = side == "CE"
    index = is_index_symbol(symbol) if symbol else False
    level = prev.high if ce else prev.low
    latest = staged_time(params, "latest_watch", bars[0].session) if bars else None   # T-2500
    window = rule["volume_window_minutes"]
    for i, bar in enumerate(bars):
        end = bar.ts + timedelta(minutes=1)
        if end.astimezone(IST).time() > latest or (bar.close > level if ce else bar.close < level):
            return None
        # T-1430: a level already traded through and pushed back from is a failed break, not an approach
        if strict and (bar.high >= level if ce else bar.low <= level):
            return None
        if (i + 1) % window or i + 1 < 2 * window or (at is not None and end != at):
            continue
        distance = ((level - bar.close) if ce else (bar.close - level)) / prev.atr
        recent = sum(b.volume for b in bars[i + 1 - window:i + 1])
        earlier = bars[:i + 1 - window]
        average = sum(b.volume for b in earlier) / (len(earlier) / window)
        volume_ok = index or (average and recent >= rule["volume_ratio"] * average)
        before = bars[i - window].close   # T-1430: the close one window earlier (an approach is not moving away)
        toward = not strict or (bar.close >= before if ce else bar.close <= before)
        if distance <= rule["within_atr"] and volume_ok and toward:
            ratio = round(recent / average, 2) if average else None
            return end, bar.close, round(distance, 2), ratio
    return None


LEVEL_INPUTS_VERSION = 2   # T-2736: 2 = targets may be R multiples of the premium risk (staged.targets_r)


def staged_level_inputs(entry: float, spot: float, contract: Contract, at: datetime, atr: float,
                        params: dict) -> dict | None:
    """T-498 (audit K5): every input ``staged_levels`` prices with, resolved at ``at`` (entry, spot, ATR, strike,
    the schedule's expiry instant and year fraction, the dated rate, the ATR multiples and the min-risk floor).
    Stored on the IDEA / ACTIVATED events so the card's levels are reproducible from the database alone
    (``levels_from_inputs``) after config, rates or the schedule change. None when the expiry has no schedule row."""
    try:
        expiry_at = shared.session.option_expiry_at(contract.expiry)
    except shared.session.ScheduleError:
        return None
    rate = params.get("risk_free_rate")
    rate = float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else market_rates.risk_free_rate()
    return {"version": LEVEL_INPUTS_VERSION, "entry": float(entry), "spot": float(spot), "atr": float(atr),
            "strike": float(contract.strike), "option_type": contract.option_type,
            "expiry": contract.expiry.isoformat(), "expiry_at": expiry_at.isoformat(), "at": at.isoformat(),
            "years": (expiry_at - at).total_seconds() / (365 * 86400), "risk_free_rate": rate,
            "stop_atr": float(params["stop_atr"]), "target_atr": [float(m) for m in params["target_atr"]],
            "min_risk_pct": float(params["min_risk_pct"]),
            # T-2736 (owner 2 Nov 2026: "target 1 at 1.5-2 times the risk"): when set, the targets are these multiples
            # of the premium risk (entry - stop) above the entry; target_atr then only prices nothing
            **({"targets_r": [float(m) for m in params["targets_r"]]} if params.get("targets_r") else {}),
            # T-876: the premium tick the levels are rounded to (contract tick_size, else the 0.05 fallback)
            "tick_size": float(contract.tick_size) if contract.tick_size else OPTION_TICK,
            "tick_source": "instrument" if contract.tick_size else "fallback"}


def levels_from_inputs(inputs: dict) -> tuple[float, tuple[float, float, float], float, float] | None:
    """Pure pricing of the staged levels from ``staged_level_inputs`` (no schedule, rates file, config or clock):
    the stop = an ATR-multiple underlying move priced with the entry's implied volatility (never closer than
    ``min_risk_pct``); the targets = ATR-multiple underlying moves priced the same way, or (T-2736, inputs with
    ``targets_r``) entry + m x (entry - stop) for each R multiple m, on the tick. Inputs stored before T-2736 have no
    ``targets_r`` and reprice exactly as they were built."""
    entry, spot, atr, strike = inputs["entry"], inputs["spot"], inputs["atr"], inputs["strike"]
    years, rate, option_type = inputs["years"], inputs["risk_free_rate"], inputs["option_type"]
    vol = implied_vol(entry, spot, strike, years, rate, option_type)
    if vol is None:
        return None
    sign = 1 if option_type == "CE" else -1
    tick = inputs.get("tick_size")   # T-876; inputs stored before it have none: the 0.05 fallback they were priced with
    stop_raw = bs_price(spot - sign * inputs["stop_atr"] * atr, strike, years, vol, rate, option_type)
    stop = nice_premium(min(stop_raw, entry * (1 - inputs["min_risk_pct"] / 100)), round_down=True, tick=tick)
    if inputs.get("targets_r"):
        targets = tuple(nice_premium(entry + m * (entry - stop), tick=tick) for m in inputs["targets_r"])
    else:
        targets = tuple(nice_premium(bs_price(spot + sign * m * atr, strike, years, vol, rate, option_type), tick=tick)
                        for m in inputs["target_atr"])
    if not (stop < entry < targets[0] < targets[1] < targets[2]):
        return None
    return stop, targets, round(vol, 4), round(spot - sign * inputs["stop_atr"] * atr, 2)


def staged_levels(entry: float, spot: float, contract: Contract, at: datetime, atr: float,
                  params: dict) -> tuple[float, tuple[float, float, float], float, float] | None:
    """Targets/stop = ATR-multiple underlying moves priced with the entry's implied volatility.

    T-409 (design section 3, B3): one pricing convention with premium_levels. The rate is the dated
    config/market_rates.yaml value (``params["risk_free_rate"]`` overrides, e.g. a replay pinned to its own rate) and
    the expiry instant comes from the session schedule (shared.session.option_expiry_at, 15:30 today, XD-007), not the
    old hard-coded 0.065 and a 15:30 literal. No schedule row for the expiry -> no levels (fail closed).
    T-498: resolves the inputs (``staged_level_inputs``) and prices them (``levels_from_inputs``)."""
    inputs = staged_level_inputs(entry, spot, contract, at, atr, params)
    return None if inputs is None else levels_from_inputs(inputs)


ACTIVATION_FILTER_KEYS = ("close_beyond_range_bars", "compression_atr_ratio", "compression_range_atr",
                          "underlying_confirm", "min_trigger_volume_lots")


def activation_filters(params: dict) -> dict:
    """T-1342: the staged activation candidates in force (config/ideas.yaml staged.activation_filters). Every key off
    (0 / false / absent) = the current rule: the first premium bar whose high reaches the entry activates."""
    raw = params.get("activation_filters") or {}
    return {k: raw[k] for k in ACTIVATION_FILTER_KEYS if raw.get(k)}


def _five_minute_ohlc(bars: list[Bar], at: datetime) -> list[tuple[datetime, float, float, float]]:
    """(bucket end, high, low, close) of the COMPLETE 5-minute buckets (all five minutes present) closed by ``at``."""
    buckets: dict[datetime, list[Bar]] = {}
    for bar in bars:
        if bar.ts + timedelta(minutes=1) <= at:
            local = bar.ts.astimezone(IST)
            buckets.setdefault(local.replace(minute=local.minute // 5 * 5, second=0, microsecond=0), []).append(bar)
    return [(start + timedelta(minutes=5), max(b.high for b in g), min(b.low for b in g), g[-1].close)
            for start, g in sorted(buckets.items()) if len(g) == 5 and start + timedelta(minutes=5) <= at]


def activation_allowed(filters: dict, bars: list[Bar], at: datetime, side: str, level: float, daily_atr: float,
                       trigger: Bar, lot_size: int | None) -> bool:
    """T-1342 candidates (each UNCALIBRATED, off unless configured), decided on bars CLOSED by ``at`` (the premium
    trigger bar's close), so replay == live:
    (a) close_beyond_range_bars N: the last completed 5-minute underlying close is beyond the low (PE) / high (CE) of
        the N completed 5-minute bars before it (a close out of the range, not a wick);
    (b) compression_atr_ratio r: not while the mean true range of the last 14 completed 5-minute bars / daily ATR < r;
        compression_range_atr w: not while the high-low width of the last 6 completed 5-minute bars / daily ATR < w;
    (d) underlying_confirm: the last completed 5-minute bar set a new session low (PE) / high (CE), or closed through
        the setup level from the other side;
    (e) min_trigger_volume_lots k: the premium trigger bar traded at least k lots.
    Too few completed bars to decide = not allowed (fails closed: the idea waits, it is never activated on a guess)."""
    ce = side == "CE"
    if filters.get("min_trigger_volume_lots"):
        if not lot_size or trigger.volume < float(filters["min_trigger_volume_lots"]) * lot_size:
            return False
    five = _five_minute_ohlc(bars, at)
    if not five:
        return False
    if filters.get("close_beyond_range_bars"):
        n = int(filters["close_beyond_range_bars"])
        if len(five) < n + 1:
            return False
        before, close = five[-n - 1:-1], five[-1][3]
        if not (close > max(h for _, h, _, _ in before) if ce else close < min(lo for _, _, lo, _ in before)):
            return False
    if filters.get("compression_atr_ratio") or filters.get("compression_range_atr"):
        if not daily_atr or daily_atr <= 0:
            return False
        if filters.get("compression_atr_ratio"):
            if len(five) < 15:
                return False
            ranges = [max(h, five[i - 1][3]) - min(lo, five[i - 1][3]) for i, (_, h, lo, _) in enumerate(five) if i]
            if sum(ranges[-14:]) / 14 / daily_atr < float(filters["compression_atr_ratio"]):
                return False
        if filters.get("compression_range_atr"):
            if len(five) < 6:
                return False
            recent = five[-6:]
            width = max(h for _, h, _, _ in recent) - min(lo for _, _, lo, _ in recent)
            if width / daily_atr < float(filters["compression_range_atr"]):
                return False
    if filters.get("underlying_confirm"):
        _, high, low, close = five[-1]
        earlier = [b for b in bars if b.ts + timedelta(minutes=6) <= five[-1][0]]
        new_extreme = bool(earlier) and (high > max(b.high for b in earlier) if ce else low < min(b.low for b in earlier))
        crossed = len(five) >= 2 and ((five[-2][3] <= level < close) if ce else (five[-2][3] >= level > close))
        if not (new_extreme or crossed):
            return False
    return True


def first_activation(premium: list[Bar], bars: list[Bar], posted_at: datetime, expiry: datetime, entry: float,
                     side: str, level: float, daily_atr: float, lot_size: int | None, params: dict) -> Bar | None:
    """The premium bar that activates a pending "above" idea. Current rule: the first bar after posting whose high
    reaches the entry. With T-1342 activation filters on, the first such bar that also passes them AND on which the
    entry was tradeable (low <= entry), so a deferred activation never books a fill the market had moved away from."""
    filters = activation_filters(params)
    for b in premium:
        if b.ts + timedelta(minutes=1) <= posted_at or b.ts >= expiry or b.high < entry:
            continue
        if not filters:
            return b
        if b.low <= entry and activation_allowed(filters, bars, b.ts + timedelta(minutes=1), side, level, daily_atr,
                                                 b, lot_size):
            return b
    return None


def spot_at(bars: list[Bar], at: datetime) -> float | None:
    known = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
    return known[-1].close if known else None


def simulate_staged(symbol: str, prev: DailyContext, bars: list[Bar], contracts: list[Contract],
                    option_bars: Callable[[Contract], list[Bar]], params: dict,
                    future_option_bars: Callable[[Contract], list[Bar]] | None = None,
                    now: datetime | None = None, volume_profile: SlotProfile | None = None,
                    stored_approaching: Mapping[str, datetime | None] | None = None,
                    strike_liquidity: StrikeLiquidity | None = None, market_bars: list[Bar] | None = None,
                    costs: dict | None = None) -> list[Idea]:
    """One session for one underlying. Returns ideas (pending, active or closed) with staged events.

    T-1006: ``market_bars`` = the market index's (NIFTY 50) bars of the session and ``costs`` = config/costs.yaml for
    the loss filters (``loss_filters``, staged.loss_filters), decided at the activation instant on bars closed by it.
    None market bars with the market filter on = direction unknown, None costs with the cost filter on = cost unknown:
    either way the idea is not taken (fails closed); every caller passes both.

    T-2013: ``strike_liquidity`` (live pass): the contract chooser takes only a strike that passes it (None: replay,
    backtest, no quotes: the strike rule alone, as before).

    T-1430: ``stored_approaching`` (live pass): {idea_id: time of its stored APPROACHING event, or None} for every
    staged idea already stored this session. A stored idea is re-derived with exactly the notice it was stored with
    (or none); the stricter APPROACHING rule applies only to ids not in it. None (replay, backtest): every notice is new.

    T-229 (RC5): an untriggered idea expires only once the session clock has passed ``staged.idea_expiry``: the
    bars reach the cut-off (replay / full sessions) or the live pass's ``now`` is at or after it. Before that the
    idea stays PENDING; an IDEA_EXPIRED stamped at a cut-off that has not arrived is never emitted."""
    index = is_index_symbol(symbol)
    root = "NIFTY" if symbol == "NIFTY 50" else symbol
    ideas: list[Idea] = []
    if now is not None:   # T-361: a live pass decides on bars closed by its clock only (never a forming minute)
        bars = [b for b in bars if b.ts + timedelta(minutes=1) <= now]
        raw_option_bars = option_bars
        option_bars = lambda c: [b for b in raw_option_bars(c) if b.ts + timedelta(minutes=1) <= now]  # noqa: E731
        market_bars = None if market_bars is None else [b for b in market_bars if b.ts + timedelta(minutes=1) <= now]
    if not bars:
        return ideas
    guard = loss_filters.settings(params)
    if not loss_filters.applies(guard, index):
        guard = {}
    timing = params.get("entry_timing") or {}
    retest = timing.get("retest") or {}
    approaching = timing.get("approaching") or {}
    spot_by_minute = {b.ts: b for b in bars}
    for side in ("CE", "PE"):
        setup, at_signal = first_stage(symbol, prev, bars, side, params, profile=volume_profile)
        approach = None
        first_id = stable_id("STAGED", root, side, bars[0].session, 1)   # the notice is always on cycle 1
        if approaching.get("enabled") and not (stored_approaching is not None and first_id in stored_approaching
                                               and stored_approaching[first_id] is None):
            # T-1430: a stored idea without a notice never gains one (a late notice); a stored notice is
            # re-derived as stored; only a notice not yet stored meets the stricter rule
            stored_at = stored_approaching.get(first_id) if stored_approaching is not None else None
            approach = find_approaching(prev, bars, side, approaching, params, symbol, stored_at)
        first_at = setup.watch_at if setup else at_signal[0] if at_signal else None
        if approach is not None and first_at is not None and approach[0] >= first_at:
            approach = None
        if setup is None and at_signal is None:
            if approach is not None:
                ideas += _approaching_only(root, side, prev, bars[0].session, approach, contracts, params, index,
                                           clock_at=now or bars[-1].ts + timedelta(minutes=1), bars=bars,
                                           strike_liquidity=strike_liquidity)
            continue
        watched = setup is not None
        if setup is None:
            setup = StagedSetup(symbol, side, bars[0].session, round(prev.high if side == "CE" else prev.low, 2))
            setup.reasons = [f"{'above previous-day high' if side == 'CE' else 'below previous-day low'} {setup.level:,.2f}"]
        if not watched:
            setup.watch_at, setup.spot_at_watch = at_signal
        contract = choose_staged_contract(contracts, setup.spot_at_watch, side, setup.session, prev.atr, params, index,
                                          strike_liquidity)
        if contract is None:
            continue
        if not index:
            setup.reasons += [n for n in stock_card_notices(contract, setup.session) if n not in setup.reasons]
        setup.contract = contract
        premium = option_bars(contract)
        watch_premium = spot_at(premium, setup.watch_at)
        expiry = datetime.combine(setup.session, staged_time(params, "idea_expiry", setup.session), IST)
        start, cycle = setup.watch_at, 0
        while cycle < params.get("max_ideas_per_side", 2):
            cycle += 1
            idea = Idea(idea_id=stable_id("STAGED", root, side, setup.session, cycle), kind="OPTION", symbol=root,
                        side="BUY", family="STAGED_BREAKOUT" if side == "CE" else "STAGED_BREAKDOWN",
                        horizon="OPTION", entry=0.0, entry_at=setup.watch_at, stop=0.0, targets=[],
                        reasons=list(setup.reasons), opened_session=setup.session,
                        contract=contract_payload(contract), underlying_invalidation=None, status="WATCH")
            if cycle == 1 and approach is not None:
                _emit_approaching(idea, prev, side, approach)
            if cycle == 1 and watched:
                idea.emit("WATCHLIST", setup.watch_at, watch_premium, level=setup.level,
                          spot=setup.spot_at_watch, reasons=list(setup.reasons))
            ideas.append(idea)
            on_retest = bool(retest.get("enabled")) and (watched or cycle > 1)
            if on_retest:
                plan = find_retest(setup, bars, premium, prev.atr, retest, params, start)
            else:
                plan = plan_idea(setup, premium, params, start) if watched or cycle > 1 else None
            immediate = (not on_retest and cycle == 1 and at_signal is not None and at_signal[0] >= setup.watch_at
                         and (plan is None or at_signal[0] < plan[0]))
            if immediate:
                price = spot_at(premium, at_signal[0])
                plan = (at_signal[0], price, "5-minute breakout close with a volume surge") if price else None
            levels = None
            if plan is not None:
                posted_at, entry, basis = plan
                bar_spot = spot_at(bars, posted_at)
                spot = bar_spot or setup.spot_at_watch
                inputs = staged_level_inputs(entry, spot, contract, posted_at, prev.atr, params)
                levels = levels_from_inputs(inputs) if inputs is not None else None
            if levels is None:
                idea.status = "WATCH_ONLY"
                if (cycle > 1 or not watched) and not idea.events:
                    ideas.remove(idea)
                break
            at_market = immediate or on_retest
            stop, targets, iv, invalidation = levels
            # T-498 (K5): the staged inputs behind these levels, stored on the events (replay: levels_from_inputs)
            level_inputs = {**inputs, "iv": iv, "entry_basis": basis, "entry_rule": params.get("entry_rule"),
                            "tick": params.get("tick"),
                            "spot_source": "underlying close at posting" if bar_spot else "spot at watch (fallback)"}
            idea.entry, idea.stop, idea.targets, idea.underlying_invalidation = entry, stop, list(targets), invalidation
            idea.status = "PENDING"
            idea.reasons.append(f"entry {'at' if at_market else 'above'} the {basis} (IV {iv * 100:.0f}%)")
            idea.emit("IDEA", posted_at, entry, horizon="OPTION", stop=stop, targets=list(targets),
                      reasons=list(idea.reasons), underlying_invalidation=invalidation, score=None,
                      condition="at" if at_market else "above", cycle=cycle, level_inputs=level_inputs,
                      evidence=entry_evidence(entry=entry, stop=stop, targets=list(targets),
                                              lot_size=contract.lot_size, underlying_price=spot))
            if at_market:
                activated_at = posted_at
            else:
                activated = first_activation(premium, bars, posted_at, expiry, entry, side, setup.level, prev.atr,
                                             contract.lot_size, params)
                activated_at = activated.ts + timedelta(minutes=1) if activated else None
                # T-361 (H-004): before activation the underlying must not close beyond the idea's own invalidation.
                broken = next((b for b in bars if b.ts + timedelta(minutes=1) > posted_at and b.ts < expiry
                               and (b.close < invalidation if side == "CE" else b.close > invalidation)), None)
                broken_at = broken.ts + timedelta(minutes=1) if broken else None
                # T-1350 (candidate, staged.cancel_premium_below_stop, default OFF; owner decides): before activation a
                # CLOSED premium bar at or below the idea's own stop voids it. Bar-based, so replay reproduces it;
                # risk_gate._quote_vs_levels stays the approval-time quote guard. A bar that both trades the entry and
                # closes at/below the stop counts as activated (the entry did trade). Replay 16-22 Oct: mixed (some
                # cancelled ideas later reached T1), so it is not on by default.
                sunk = next((b for b in premium if b.ts + timedelta(minutes=1) > posted_at and b.ts < expiry
                             and b.close <= stop), None) if params.get("cancel_premium_below_stop") else None
                sunk_at = sunk.ts + timedelta(minutes=1) if sunk else None
                if sunk_at is not None and (activated_at is None or sunk_at < activated_at) and (
                        broken_at is None or sunk_at < broken_at):
                    idea.status = "CANCELLED"
                    idea.emit("IDEA_CANCELLED", sunk_at, entry, reason="PREMIUM_BELOW_STOP", stop=stop,
                              premium=sunk.close)
                    break
                if broken_at is not None and (activated_at is None or broken_at < activated_at):
                    idea.status = "CANCELLED"
                    idea.emit("IDEA_CANCELLED", broken_at, entry, reason="UNDERLYING_INVALIDATION",
                              invalidation=invalidation, underlying=broken.close)
                    break
            if activated_at is None:
                clock_past = (now is not None and now >= expiry) or bars[-1].ts + timedelta(minutes=1) >= expiry
                if not clock_past:
                    break   # still PENDING: the entry may trade before the cut-off
                idea.status = "EXPIRED"
                idea.emit("IDEA_EXPIRED", expiry, entry, reason="entry level did not trade before the cut-off")
                break
            activation_at = activated_at
            filtered = {}
            if guard:   # T-1006: the loss filters at the activation instant (bars closed by it), live == backtest
                checks = loss_filters.verdicts(guard, at=activation_at, direction=loss_filters.exposure(side, "BUY"),
                                               entry=entry, t1=targets[0], lot_size=contract.lot_size,
                                               market_bars=market_bars, costs=costs, exchange=contract.kite_exchange,
                                               symbol=contract.tradingsymbol, tick=contract.tick_size,
                                               spread_pct=(strike_liquidity.spread_at(contract, activation_at)
                                                           if strike_liquidity is not None else None))
                filtered = {loss_filters.DETAIL_KEY: {"mode": guard["mode"], "failed": loss_filters.failed(checks),
                                                      "checks": checks}}
                if guard["mode"] == "enforce" and filtered[loss_filters.DETAIL_KEY]["failed"]:
                    why = loss_filters.plain(checks)
                    idea.status = "CANCELLED"
                    idea.reasons.append(f"not taken: {why}")
                    idea.emit("IDEA_CANCELLED", activation_at, entry, reason=loss_filters.REASON, stop=stop,
                              targets=list(targets), why=why, **filtered)
                    break
            idea.status, idea.entry_at, idea.leg_entry = "ACTIVE", activation_at, entry
            idea.emit("ACTIVATED", activation_at, entry, stop=stop, targets=list(targets), level_inputs=level_inputs,
                      **filtered,
                      evidence=entry_evidence(entry=entry, stop=stop, targets=list(targets),
                                              lot_size=contract.lot_size,
                                              underlying_price=spot_at(bars, activation_at)))
            for bar in premium + (future_option_bars(contract) if future_option_bars else []):
                if bar.ts + timedelta(minutes=1) <= activation_at:
                    continue
                step_option(idea, bar, 1, params, spot_by_minute.get(bar.ts))
                if idea.status != "ACTIVE":
                    break
            closing = idea.events[-1]
            if closing.type != "STOP_HIT" or closing.at >= expiry:
                break
            fresh = next_extreme(bars, closing.at, side)
            if fresh is None or fresh >= expiry:
                break
            start = fresh
    # T-1339: what this derivation was decided on. Without the time-of-day volume profile the immediate "at" path is
    # unknown (find_breakout_at fails closed), so a disagreement with a stored derivation that had the profile proves
    # nothing (IdeaStore.save_ideas). An index has no immediate path: its derivation never depends on the profile.
    mark = "not_applicable" if index else "present" if volume_profile is not None else "absent"
    for idea in ideas:
        for event in idea.events:
            event.detail.setdefault(DERIVATION_KEY, {"rvol_profile": mark})
    return ideas


def approach_spot(symbol: str, prev: DailyContext, bars: list[Bar], side: str, params: dict, now: datetime,
                  stored_approaching: Mapping[str, datetime | None] | None) -> float | None:
    """T-2402 (live 2-4 Nov: 25 of 33 APPROACHING notices 30-260 min late, each first saved with the idea's later
    WATCHLIST / entry): the spot an APPROACHING-only side's contract is chosen at (``_approaching_only``), so the live
    pass can probe that strike's quote like a watch side's. Before, only sides with a watch / signal were probed, the
    APPROACHING-only side's strike had no quote, the chooser refused it (fail closed) and no idea was saved until the
    setup itself came. None when the side has no new notice by ``now`` (rule off, the idea already stored, or no
    approach): the same conditions ``simulate_staged`` applies to a side without a setup."""
    rule = (params.get("entry_timing") or {}).get("approaching") or {}
    closed = [b for b in bars if b.ts + timedelta(minutes=1) <= now]
    if not rule.get("enabled") or not closed:
        return None
    root = "NIFTY" if symbol == "NIFTY 50" else symbol
    if stored_approaching is not None and stable_id("STAGED", root, side, closed[0].session, 1) in stored_approaching:
        return None   # a stored idea: its side keeps the strike rule alone (no probe needed)
    approach = find_approaching(prev, closed, side, rule, params, symbol)
    return approach[1] if approach is not None else None


def _emit_approaching(idea: Idea, prev: DailyContext, side: str, approach: tuple) -> None:
    at, spot, distance, ratio = approach
    idea.emit("APPROACHING", at, spot, level=round(prev.high if side == "CE" else prev.low, 2), spot=spot,
              distance_atr=distance, volume_ratio=ratio)


APPROACHING_EXPIRED_REASON = "Expired: the entry was never reached"
APPROACHING_AWAY_REASON = "Expired: price moved away from the level"


def reversed_at(prev: DailyContext, bars: list[Bar], side: str, after: datetime) -> datetime | None:
    """T-1428: the end of the first closed minute after the notice that closed beyond the OPPOSITE previous-day level
    (a high-side notice and a close below the previous-day low, or the reverse): the move the notice watched for has
    reversed through the other side. None when that never happened."""
    for bar in bars:
        end = bar.ts + timedelta(minutes=1)
        if end > after and (bar.close < prev.low if side == "CE" else bar.close > prev.high):
            return end
    return None


def reversed_reason(prev: DailyContext, side: str) -> str:
    where = f"below the previous-day low {prev.low:,.2f}" if side == "CE" else f"above the previous-day high {prev.high:,.2f}"
    return f"Reversed: price closed {where}, so this notice no longer applies"


def moved_away_at(prev: DailyContext, bars: list[Bar], side: str, after: datetime, rule: dict) -> datetime | None:
    """T-1428 (live 23 Oct NIFTY 22700 CE: APPROACHING at 09:30, price long gone, card on the Desk until 15:00): the
    end of the first run of ``away_minutes`` consecutive closed minutes after the notice whose close is more than
    ``away_atr`` x ATR short of the level. None when the rule is off (no away_atr) or price never moved that far."""
    away_atr, minutes = rule.get("away_atr"), int(rule.get("away_minutes") or 0)
    if not away_atr or minutes <= 0 or prev.atr is None or prev.atr <= 0:
        return None
    level = prev.high if side == "CE" else prev.low
    run = 0
    for bar in bars:
        end = bar.ts + timedelta(minutes=1)
        if end <= after:
            continue
        distance = ((level - bar.close) if side == "CE" else (bar.close - level)) / prev.atr
        run = run + 1 if distance > away_atr else 0
        if run >= minutes:
            return end
    return None


def _approaching_only(root: str, side: str, prev: DailyContext, session: date, approach: tuple,
                      contracts: list[Contract], params: dict, index: bool, clock_at: datetime,
                      bars: list[Bar] | None = None, strike_liquidity: StrikeLiquidity | None = None) -> list[Idea]:
    """An APPROACHING notice whose break has not (yet) come: same idea id as cycle 1, so a later live pass
    that sees the break appends WATCHLIST / IDEA to it.

    T-1424 (live 22 Oct DRREDDY 1250 CE: APPROACHING at 11:25, still APPROACHING at the close): the notice ends at the
    lane's entry cut-off (``staged.idea_expiry``, the same cut-off an untriggered PENDING idea expires at) once the
    clock (``clock_at``: the live pass's ``now`` or the last closed bar) has passed it: status EXPIRED with an
    IDEA_EXPIRED that has no entry price. A terminal idea no longer holds its contract (T-1352) and is no longer live
    for the direction arbiter (T-1353). Before the cut-off it stays APPROACHING."""
    contract = choose_staged_contract(contracts, approach[1], side, session, prev.atr, params, index, strike_liquidity)
    if contract is None:
        return []
    idea = Idea(idea_id=stable_id("STAGED", root, side, session, 1), kind="OPTION", symbol=root, side="BUY",
                family="STAGED_BREAKOUT" if side == "CE" else "STAGED_BREAKDOWN", horizon="OPTION", entry=0.0,
                entry_at=approach[0], stop=0.0, targets=[],
                reasons=[] if index else stock_card_notices(contract, session), opened_session=session,
                contract=contract_payload(contract), underlying_invalidation=None, status="APPROACHING")
    _emit_approaching(idea, prev, side, approach)
    expiry = datetime.combine(session, staged_time(params, "idea_expiry", session), IST)
    rule = (params.get("entry_timing") or {}).get("approaching") or {}
    turned = reversed_at(prev, bars or [], side, approach[0])
    away = moved_away_at(prev, bars or [], side, approach[0], rule)
    ends = [(t, why) for t, why in ((turned, reversed_reason(prev, side)), (away, APPROACHING_AWAY_REASON))
            if t is not None and t < expiry and clock_at >= t]
    if ends:
        at_, why = min(ends, key=lambda e: e[0])
        idea.status = "EXPIRED"
        idea.emit("IDEA_EXPIRED", at_, None, reason=why)
    elif clock_at >= expiry:
        idea.status = "EXPIRED"
        idea.emit("IDEA_EXPIRED", expiry, None, reason=APPROACHING_EXPIRED_REASON)
    return [idea]


def next_extreme(bars: list[Bar], after: datetime, side: str) -> datetime | None:
    """First minute after `after` that sets a new session high (CE) / low (PE): re-entry needs a fresh push."""
    seen = [b for b in bars if b.ts + timedelta(minutes=1) <= after]
    if not seen:
        return None
    extreme = max(b.high for b in seen) if side == "CE" else min(b.low for b in seen)
    for bar in bars:
        if bar.ts + timedelta(minutes=1) <= after:
            continue
        if (bar.high > extreme) if side == "CE" else (bar.low < extreme):
            return bar.ts + timedelta(minutes=1)
    return None
