"""Staged option alerts: WATCHLIST → IDEA ("BUY … above ₹X") → ACTIVATED → targets / stop / expiry.

Mirrors the observed external workflow. Every stage is decided at a 1-minute bar close using only
bars up to that minute: the underlying breaks its previous-day high (CE) / low (PE) and holds;
a watchlist names the contract; after the option pulls back an idea quotes the entry just above
the recent premium high; the idea activates when the premium trades through it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Callable

from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.evidence import entry_evidence
from orchestrator.ideas.lifecycle import Idea, IdeaEvent, stable_id, step_option
from orchestrator.ideas.options import Contract, bs_price, implied_vol
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.simulate import contract_payload

INDEX_ROOTS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"}


def staged_defaults() -> dict:
    """Calibrated staged parameters from config/ideas.yaml (single source of truth)."""
    from orchestrator.ideas.params import load_params
    return dict(load_params()["staged"])


def find_breakout_at(prev: DailyContext, bars: list[Bar], side: str, params: dict) -> tuple[datetime, float] | None:
    """Immediate entry: a 5-minute close at a new session extreme beyond the previous-day level, on the VWAP
    side, with bar volume ≥ at_volume_ratio × the session's earlier bar average. No daily-trend filter."""
    level = prev.high if side == "CE" else prev.low
    earliest = time.fromisoformat(params["earliest"])
    buckets: dict[datetime, list[Bar]] = {}
    for bar in bars:
        buckets.setdefault(bar.ts.replace(minute=bar.ts.minute // 5 * 5, second=0, microsecond=0), []).append(bar)
    ordered = sorted(buckets.items())
    pv = vol = 0.0
    extreme = None
    volumes: list[float] = []
    for start, group in ordered:
        for bar in group:
            pv += (bar.high + bar.low + bar.close) / 3 * bar.volume
            vol += bar.volume
        close, volume = group[-1].close, sum(b.volume for b in group)
        high, low = max(b.high for b in group), min(b.low for b in group)
        end = start + timedelta(minutes=5)
        vwap = pv / vol if vol else close
        average = sum(volumes[1:]) / len(volumes[1:]) if len(volumes) > 1 else None
        if extreme is not None and end.astimezone(IST).time() >= earliest and average:
            fresh = close > extreme if side == "CE" else close < extreme
            beyond = close > level if side == "CE" else close < level
            vwap_ok = close >= vwap if side == "CE" else close <= vwap
            if fresh and beyond and vwap_ok and volume >= params["at_volume_ratio"] * average:
                return end, close
        extreme = (high if extreme is None else max(extreme, high)) if side == "CE" else \
            (low if extreme is None else min(extreme, low))
        volumes.append(volume)
    return None


def nice_premium(value: float) -> float:
    """Round like published premiums: 0.05 below 10, 0.5 to 50, 1 to 200, 5 above."""
    step = 0.05 if value < 10 else 0.5 if value < 50 else 1.0 if value < 200 else 5.0
    return round(math.floor(value / step + 0.5) * step, 2)


def entry_round(value: float, tick: float) -> float:
    step = 0.1 if value < 100 else 1.0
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
        minimum = params["index_min_days_to_expiry"]
        eligible = [c for c in contracts if c.option_type == side and (c.expiry - session).days >= minimum]
        reasons[side] = (f"no {side} contract with at least {minimum} days to expiry in the catalogue"
                         if not eligible else
                         f"no 100-point {side} strike {'at or below' if side == 'CE' else 'at or above'} "
                         f"{level:,.0f} on the {min(c.expiry for c in eligible):%d %b} expiry")
    if contracts and session:   # an unnamed side is not an error here: contract_reasons says why
        plan["contracts"] = watch
    if reasons:   # FT-06: a side without a named contract always says why (the card shows this, never "rerun replay")
        plan["contract_reasons"] = reasons
    return plan


def choose_staged_contract(contracts: list[Contract], spot: float, side: str, session: date, atr: float,
                           params: dict, index: bool) -> Contract | None:
    minimum = params["index_min_days_to_expiry"] if index else params["min_days_to_expiry"]
    eligible = [c for c in contracts if c.option_type == side and (c.expiry - session).days >= minimum]
    if not eligible:
        return None
    expiry = min(c.expiry for c in eligible)
    chain = sorted((c for c in eligible if c.expiry == expiry), key=lambda c: c.strike)
    if index:
        strikes = [c for c in chain if c.strike % 100 == 0]
        pick = (max((c for c in strikes if c.strike <= spot), key=lambda c: c.strike, default=None) if side == "CE"
                else min((c for c in strikes if c.strike >= spot), key=lambda c: c.strike, default=None))
        return pick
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
    if not bars:
        return None
    level = prev.high if side == "CE" else prev.low
    gapped = bars[0].open > level if side == "CE" else bars[0].open < level
    if gapped and params.get("gap_level") == "opening_range":
        opening = [b for b in bars if b.ts.astimezone(IST).time() < time(9, 45)]
        level = max(b.high for b in opening) if side == "CE" else min(b.low for b in opening)
    setup = StagedSetup(symbol, side, bars[0].session, round(level, 2))
    earliest, latest = time.fromisoformat(params["earliest"]), time.fromisoformat(params["latest_watch"])
    pv = vol = 0.0
    hold_start = None
    for bar in bars:
        pv += (bar.high + bar.low + bar.close) / 3 * bar.volume
        vol += bar.volume
        vwap = pv / vol if vol else bar.close
        beyond = bar.close > level if side == "CE" else bar.close < level
        if not beyond:
            hold_start = None
            continue
        hold_start = hold_start or bar.ts
        if setup.breakout_at is None:
            setup.breakout_at = bar.ts
        local = (bar.ts + timedelta(minutes=1)).astimezone(IST).time()
        held = (bar.ts - hold_start).total_seconds() / 60 + 1 >= params["watch_hold_minutes"]
        vwap_ok = not params["require_vwap_side"] or (bar.close >= vwap if side == "CE" else bar.close <= vwap)
        if held and vwap_ok and earliest <= local <= latest:
            setup.watch_at = bar.ts + timedelta(minutes=1)
            setup.spot_at_watch = bar.close
            setup.reasons = [f"{'above previous-day high' if side == 'CE' else 'below previous-day low'} {level:,.2f}"
                             f" since {hold_start.astimezone(IST):%H:%M} IST",
                             f"{'above' if side == 'CE' else 'below'} session VWAP {vwap:,.2f}"]
            return setup
    return None


def _five_minute_highs(bars: list[Bar]) -> list[tuple[datetime, float, float]]:
    """(bucket end, high, low) for completed 5-minute buckets of 1-minute bars."""
    buckets: dict[datetime, list[Bar]] = {}
    for bar in bars:
        start = bar.ts.replace(minute=bar.ts.minute // 5 * 5, second=0, microsecond=0)
        buckets.setdefault(start, []).append(bar)
    return [(start + timedelta(minutes=5), max(b.high for b in group), min(b.low for b in group))
            for start, group in sorted(buckets.items())]


def plan_idea(setup: StagedSetup, option: list[Bar], params: dict,
              start: datetime | None = None) -> tuple[datetime, float, str] | None:
    """After the watchlist, wait for a premium pullback, then quote entry just above the recent premium high."""
    begin = start or setup.watch_at
    today = [b for b in option if b.session == setup.session]
    after = [b for b in today if b.ts + timedelta(minutes=1) >= begin]
    session_high = max((b.high for b in today if b.ts + timedelta(minutes=1) <= begin
                        and b.ts.astimezone(IST).time() >= time(9, 20)), default=None)
    expiry = time.fromisoformat(params["idea_expiry"])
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
        return at, entry_round(reference + params["tick"], params["tick"]), basis
    return None


def find_retest(setup: StagedSetup, bars: list[Bar], premium: list[Bar], atr: float, rule: dict, params: dict,
                start: datetime) -> tuple[datetime, float, str] | None:
    """Retest entry (T-185 variant): after the break extends beyond `within_atr` × ATR, the underlying comes back
    within that band of the broken level, then closes beyond the level for `hold_minutes` minutes. Enter at the
    premium of that minute. A close back through the level resets the search."""
    ce = setup.side == "CE"
    level, band = setup.level, rule["within_atr"] * atr
    cutoff = time.fromisoformat(params["idea_expiry"])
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
                     params: dict) -> tuple[datetime, float, float, float] | None:
    """APPROACHING notice (T-185 variant): at a volume-window close, the underlying is still short of the
    previous-day level but within `within_atr` × ATR of it, and that window's volume is at least `volume_ratio` ×
    the session's earlier windows. Returns (time, spot, distance in ATR, volume ratio). The daily scan's
    APPROACHING rows (scan.py) use the same ATR-distance idea on daily closes; this is its intraday form."""
    if prev.atr <= 0:
        return None
    ce = side == "CE"
    level = prev.high if ce else prev.low
    latest = time.fromisoformat(params["latest_watch"])
    window = rule["volume_window_minutes"]
    for i, bar in enumerate(bars):
        end = bar.ts + timedelta(minutes=1)
        if end.astimezone(IST).time() > latest or (bar.close > level if ce else bar.close < level):
            return None
        if (i + 1) % window or i + 1 < 2 * window:
            continue
        distance = ((level - bar.close) if ce else (bar.close - level)) / prev.atr
        recent = sum(b.volume for b in bars[i + 1 - window:i + 1])
        earlier = bars[:i + 1 - window]
        average = sum(b.volume for b in earlier) / (len(earlier) / window)
        if distance <= rule["within_atr"] and average and recent >= rule["volume_ratio"] * average:
            return end, bar.close, round(distance, 2), round(recent / average, 2)
    return None


def staged_levels(entry: float, spot: float, contract: Contract, at: datetime, atr: float,
                  params: dict) -> tuple[float, tuple[float, float, float], float, float] | None:
    """Targets/stop = ATR-multiple underlying moves priced with the entry's implied volatility."""
    years = (datetime.combine(contract.expiry, time(15, 30), IST) - at).total_seconds() / (365 * 86400)
    vol = implied_vol(entry, spot, contract.strike, years, 0.065, contract.option_type)
    if vol is None:
        return None
    sign = 1 if contract.option_type == "CE" else -1
    targets = tuple(nice_premium(bs_price(spot + sign * m * atr, contract.strike, years, vol, 0.065,
                                          contract.option_type)) for m in params["target_atr"])
    stop_raw = bs_price(spot - sign * params["stop_atr"] * atr, contract.strike, years, vol, 0.065, contract.option_type)
    stop = nice_premium(min(stop_raw, entry * (1 - params["min_risk_pct"] / 100)))
    if not (stop < entry < targets[0] < targets[1] < targets[2]):
        return None
    return stop, targets, round(vol, 4), round(spot - sign * params["stop_atr"] * atr, 2)


def spot_at(bars: list[Bar], at: datetime) -> float | None:
    known = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
    return known[-1].close if known else None


def simulate_staged(symbol: str, prev: DailyContext, bars: list[Bar], contracts: list[Contract],
                    option_bars: Callable[[Contract], list[Bar]], params: dict,
                    future_option_bars: Callable[[Contract], list[Bar]] | None = None,
                    now: datetime | None = None) -> list[Idea]:
    """One session for one underlying. Returns ideas (pending, active or closed) with staged events.

    T-229 (RC5): an untriggered idea expires only once the session clock has passed ``staged.idea_expiry``: the
    bars reach the cut-off (replay / full sessions) or the live pass's ``now`` is at or after it. Before that the
    idea stays PENDING; an IDEA_EXPIRED stamped at a cut-off that has not arrived is never emitted."""
    index = symbol in INDEX_ROOTS or symbol.startswith("NIFTY")
    root = "NIFTY" if symbol == "NIFTY 50" else symbol
    ideas: list[Idea] = []
    if not bars:
        return ideas
    timing = params.get("entry_timing") or {}
    retest = timing.get("retest") or {}
    approaching = timing.get("approaching") or {}
    spot_by_minute = {b.ts: b for b in bars}
    for side in ("CE", "PE"):
        setup = find_watch(symbol, prev, bars, side, params)
        at_signal = None if index or setup is not None else find_breakout_at(prev, bars, side, params)
        approach = find_approaching(prev, bars, side, approaching, params) if approaching.get("enabled") else None
        first_stage = setup.watch_at if setup else at_signal[0] if at_signal else None
        if approach is not None and first_stage is not None and approach[0] >= first_stage:
            approach = None
        if setup is None and at_signal is None:
            if approach is not None:
                ideas += _approaching_only(root, side, prev, bars[0].session, approach, contracts, params, index)
            continue
        watched = setup is not None
        if setup is None:
            setup = StagedSetup(symbol, side, bars[0].session, round(prev.high if side == "CE" else prev.low, 2))
            setup.reasons = [f"{'above previous-day high' if side == 'CE' else 'below previous-day low'} {setup.level:,.2f}"]
        if not watched:
            setup.watch_at, setup.spot_at_watch = at_signal
        contract = choose_staged_contract(contracts, setup.spot_at_watch, side, setup.session, prev.atr, params, index)
        if contract is None:
            continue
        setup.contract = contract
        premium = option_bars(contract)
        watch_premium = spot_at(premium, setup.watch_at)
        expiry = datetime.combine(setup.session, time.fromisoformat(params["idea_expiry"]), IST)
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
                idea.emit("WATCHLIST", setup.watch_at, watch_premium or 0.0, level=setup.level,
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
                spot = spot_at(bars, posted_at) or setup.spot_at_watch
                levels = staged_levels(entry, spot, contract, posted_at, prev.atr, params)
            if levels is None:
                idea.status = "WATCH_ONLY"
                if (cycle > 1 or not watched) and not idea.events:
                    ideas.remove(idea)
                break
            at_market = immediate or on_retest
            stop, targets, iv, invalidation = levels
            idea.entry, idea.stop, idea.targets, idea.underlying_invalidation = entry, stop, list(targets), invalidation
            idea.status = "PENDING"
            idea.reasons.append(f"entry {'at' if at_market else 'above'} the {basis} (IV {iv * 100:.0f}%)")
            idea.emit("IDEA", posted_at, entry, horizon="OPTION", stop=stop, targets=list(targets),
                      reasons=list(idea.reasons), underlying_invalidation=invalidation, score=None,
                      condition="at" if at_market else "above", cycle=cycle,
                      evidence=entry_evidence(entry=entry, stop=stop, targets=list(targets),
                                              lot_size=contract.lot_size, underlying_price=spot))
            if at_market:
                activated_at = posted_at
            else:
                activated = next((b for b in premium if b.ts + timedelta(minutes=1) > posted_at and b.ts < expiry
                                  and b.high >= entry), None)
                activated_at = activated.ts + timedelta(minutes=1) if activated else None
            if activated_at is None:
                clock_past = (now is not None and now >= expiry) or bars[-1].ts + timedelta(minutes=1) >= expiry
                if not clock_past:
                    break   # still PENDING: the entry may trade before the cut-off
                idea.status = "EXPIRED"
                idea.emit("IDEA_EXPIRED", expiry, entry, reason="entry level did not trade before the cut-off")
                break
            activation_at = activated_at
            idea.status, idea.entry_at, idea.leg_entry = "ACTIVE", activation_at, entry
            idea.emit("ACTIVATED", activation_at, entry, stop=stop, targets=list(targets),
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
    return ideas


def _emit_approaching(idea: Idea, prev: DailyContext, side: str, approach: tuple) -> None:
    at, spot, distance, ratio = approach
    idea.emit("APPROACHING", at, spot, level=round(prev.high if side == "CE" else prev.low, 2), spot=spot,
              distance_atr=distance, volume_ratio=ratio)


def _approaching_only(root: str, side: str, prev: DailyContext, session: date, approach: tuple,
                      contracts: list[Contract], params: dict, index: bool) -> list[Idea]:
    """An APPROACHING notice whose break has not (yet) come: same idea id as cycle 1, so a later live pass
    that sees the break appends WATCHLIST / IDEA to it."""
    contract = choose_staged_contract(contracts, approach[1], side, session, prev.atr, params, index)
    if contract is None:
        return []
    idea = Idea(idea_id=stable_id("STAGED", root, side, session, 1), kind="OPTION", symbol=root, side="BUY",
                family="STAGED_BREAKOUT" if side == "CE" else "STAGED_BREAKDOWN", horizon="OPTION", entry=0.0,
                entry_at=approach[0], stop=0.0, targets=[], reasons=[], opened_session=session,
                contract=contract_payload(contract), underlying_invalidation=None, status="APPROACHING")
    _emit_approaching(idea, prev, side, approach)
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
