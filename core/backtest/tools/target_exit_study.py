"""T-557 target / exit study for staged option ideas (REPLAY ONLY: nothing here changes a live rule, idea or database).

Question (post-session review 9 Oct 2026, A-signals-and-ideas.md F4-F7, proposal 2): would re-pricing the premium
targets at activation, scaling them to the session time left, a reward:risk floor, a different T1 handling or an
activation cut-off have paid more, NET of costs, than today's rules?

Two phases, both read-only:

    # 1. candidates: the live staged engine (config/ideas.yaml as committed) over the backtest cache, one row per
    #    ACTIVATED idea with its IDEA-time levels and the premium path from activation to the session exit
    python -m backtest.tools.target_exit_study extract --layer real --out cand_real.jsonl.gz
    python -m backtest.tools.target_exit_study extract --layer modelled --out cand_model.jsonl.gz --workers 4
    # 2. every pre-registered variant on the same candidates; development / held-out split fixed by
    #    config/validation.yaml (backtest/splits.chronological_split) before any result is computed
    python -m backtest.tools.target_exit_study evaluate cand_real.jsonl.gz cand_model.jsonl.gz --json results.json

Layers are never mixed (docs/BACKTEST.md): REAL_OPTION = real Kite 1-minute premiums of catalogued (live) contracts;
MODELLED = the underlying's 1-minute bars with Black-Scholes premiums at a realised-volatility IV proxy (constant IV:
it cannot show IV changes, so variant A is judged on the REAL_OPTION layer first).

Exit simulation reuses ideas.ideas.lifecycle.step_option (stop_first ambiguous bars, gap-through-stop fills
at the open) on 1-minute premium bars after the activation bar. Every trade still open is closed at the close of
the last bar ending by SESSION_EXIT (config/early_exit.yaml last_exit_ist 15:15). Costs: option_charges.costs_for
(config/costs.yaml, 1 lot; slippage = its fallback % of premium per side). Every multiple and time below that is not
from a cited source is marked "to calibrate".

T-596 (user decision D-19, 9 Oct 2026; docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md): every candidate
also stores the underlying 1-minute path over the same window, and every variant is also scored on the UNDERLYING
(entry = spot at activation, stop = the IDEA's underlying invalidation, targets = the underlying levels the premium
targets were priced from; same management rules; R of the underlying risk; cost proxy = costs.yaml futures for an
index, equity_intraday for a stock). Its T1-before-stop rate is compared with the driftless-walk no-skill rate of each
trade's own distances (b / (a + b); 0.28 vs 0.44 ATR gives the 61 %). The evaluate report shows, per family (stock CE,
stock PE, each index from 20 Nov 2024) and variant: underlying, MODELLED premium and REAL_OPTION premium.
"""
from __future__ import annotations

import argparse
import functools
import gzip
import json
import math
import random
from array import array
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ideas.ideas.lifecycle import Idea, step_option
from ideas.ideas.options import Contract
from shared.contracts.option_facts import bs_price, implied_vol
from ideas.ideas.series import IST, Bar

SESSION_EXIT = time(15, 15)          # config/early_exit.yaml last_exit_ist (repo value)


@functools.lru_cache(maxsize=None)
def fo_session(day: date) -> tuple[time, time, int]:
    """(open, close, minutes) of the F&O session on ``day`` from config/session_schedule.yaml (T-360: no hard-coded close)."""
    import shared.session
    sched = shared.session.load()
    o, c = sched.open_time(day, "FO", any_day=True), sched.close_time(day, "FO", any_day=True)   # F1: recorded days
    if o is None or c is None:
        raise shared.session.ScheduleError(f"no F&O session window for {day}")
    return o, c, int((datetime.combine(day, c) - datetime.combine(day, o)).total_seconds() // 60)
VARSITY_RRR = 1.3                    # https://zerodha.com/varsity/chapter/dow-theory-part-2/ (RRR >= 1.3, checklist)
DECAY_SHARE = 0.5                    # to calibrate: targets priced at activation + this share of the time left to exit
# T-2496 (time-aware rule): the pre-registered E1 cut-off was a stale "14:45" copy of risk.yaml's then value, i.e.
# 30 minutes before the 15:15 cash close of the session it was designed on (9 Oct 2026). It is now that anchor,
# resolved per session by shared.session, so it moves with the close (15:30 from 7 Dec 2026). risk.yaml itself now
# says INDEX.close; the variant keeps its pre-registered meaning and label.
CUTOFF_RISK = "CM_CAS.close-30m"
CUTOFF_LATE = "12:30"                # a policy literal, to calibrate (9 Oct review: none of 11 ideas after 12:30 reached T2)


def cutoff_at(value: str, day: date) -> time | None:
    """The activation cut-off of a variant on ``day`` ('HH:MM' or a schedule anchor) through
    shared.session.resolve_time (None: no era covers the day, no cut-off known)."""
    import shared.session
    return shared.session.resolve_time(value, day)


def after_cutoff(value: str, activated_at: datetime) -> bool:
    """Whether an activation is after the variant's cut-off on its IST day (an unknown cut-off: after, fails closed)."""
    local = activated_at.astimezone(IST)
    cut = cutoff_at(value, local.date())
    return cut is None or local.time() > cut
BOOTSTRAP, SEED = 2000, 557
# Sessions the variants were designed from (the 9 Oct post-session review measured F4-F7 on it): never held out.
LOOKED_AT = ("2026-10-09",)

# Pre-registered variants (fixed 9 Oct 2026 before any result was computed). Keys:
#   pricing  idea (engine's IDEA-time levels) | activation (staged_levels formula at the activation minute, spot and
#            the entry's IV) | activation_decay (same, targets priced DECAY_SHARE of the time left later: theta)
#   sqrt     target ATR multiples x sqrt(minutes left to 15:30 / 375) (Varsity volatility chapter: range ~ sqrt(time))
#   rr       ("skip", x): no trade when T1 < x R  |  ("raise", x): stretch T1-T3 (same R ratios) so T1 = x R
#   cutoff   no trade when activation is after HH:MM
#   manage   live (config exits: T1 stop->cost, T2 stop->T1, T3 closes, trailing as configured) | cost_at_t1 (live
#            without trailing) | hold (one target = T3, static stop) | all_t1 (one target = T1, static stop) |
#            half_t1 (per 2 lots: 1 lot exits at T1, the other follows live; reported per lot)
VARIANTS: dict[str, dict] = {
    "B0 baseline (live rules)": {},
    "D1 stop to cost at T1, no trailing": {"manage": "cost_at_t1"},
    "D2 hold for T3, static stop": {"manage": "hold"},
    "D3 exit all at T1, static stop": {"manage": "all_t1"},
    "D4 book half at T1, rest live": {"manage": "half_t1"},
    "A1 re-price at activation": {"pricing": "activation"},
    "A2 re-price at activation + theta": {"pricing": "activation_decay"},
    "B1 A1 + sqrt(time left)": {"pricing": "activation", "sqrt": True},
    "B2 A2 + sqrt(time left)": {"pricing": "activation_decay", "sqrt": True},
    "C1 skip if T1 < 1.3R": {"rr": ("skip", VARSITY_RRR)},
    "C2 raise T1 to 1.3R": {"rr": ("raise", VARSITY_RRR)},
    "E1 no activation after 14:45": {"cutoff": CUTOFF_RISK},
    "E2 no activation after 12:30": {"cutoff": CUTOFF_LATE},
    "X1 A2 + C2": {"pricing": "activation_decay", "rr": ("raise", VARSITY_RRR)},
    "X2 A2 + C2 + D4": {"pricing": "activation_decay", "rr": ("raise", VARSITY_RRR), "manage": "half_t1"},
    "X3 A2 + C2 + D3": {"pricing": "activation_decay", "rr": ("raise", VARSITY_RRR), "manage": "all_t1"},
    "X4 A2 + C2 + D4 + E1": {"pricing": "activation_decay", "rr": ("raise", VARSITY_RRR), "manage": "half_t1",
                             "cutoff": CUTOFF_RISK},
    "X5 A2 + D4": {"pricing": "activation_decay", "manage": "half_t1"},
    "X6 A2 + C2 + D3 + E1": {"pricing": "activation_decay", "rr": ("raise", VARSITY_RRR), "manage": "all_t1",
                             "cutoff": CUTOFF_RISK},
    # T-858 (16 Oct live: T1 at a median 0.74 R, 15 of 21 T1 ideas ended at 0 R), pre-registered on the board row before
    # any run: T1 raised to at least 1 R (reward = risk; "to calibrate", no cited multiple), and that with half booked
    # at T1. Appended after the 9 Oct set so its order and every earlier comparison are unchanged.
    "V2 raise T1 to 1.0R": {"rr": ("raise", 1.0)},
    "V4 V2 + D4": {"rr": ("raise", 1.0), "manage": "half_t1"},
}


# ── candidates ───────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Candidate:
    layer: str
    symbol: str
    session: date
    contract: Contract
    entry: float
    idea_at: datetime
    activated_at: datetime
    stop: float                      # IDEA-time levels from the engine
    targets: list[float]
    spot_activation: float
    atr: float
    premium: list[Bar]               # 1-minute premium bars after the activation bar, ending by SESSION_EXIT
    # T-596 (D-19): the IDEA's underlying invalidation and the underlying 1-minute path over the same window
    u_invalidation: float | None = None
    underlying: list[Bar] = field(default_factory=list)
    # T-1228: the broken underlying level (WATCHLIST event; None when the idea's cycle had none) and the session's
    # hourly underlying closes [(hour end, close)], hours anchored at the F&O open (09:15-10:15, ...)
    level: float | None = None
    hours: list[tuple[datetime, float]] = field(default_factory=list)

    def to_json(self) -> dict:
        c = self.contract
        return {"layer": self.layer, "symbol": self.symbol, "session": self.session.isoformat(),
                "contract": [c.tradingsymbol, c.instrument_token, c.underlying, c.expiry.isoformat(), c.strike,
                             c.option_type, c.lot_size],
                "entry": self.entry, "idea_at": self.idea_at.isoformat(), "activated_at": self.activated_at.isoformat(),
                "stop": self.stop, "targets": self.targets, "spot_activation": self.spot_activation, "atr": self.atr,
                "premium": [[b.ts.isoformat(), b.open, b.high, b.low, b.close] for b in self.premium],
                "u_invalidation": self.u_invalidation,
                "underlying": [[b.ts.isoformat(), b.open, b.high, b.low, b.close] for b in self.underlying],
                "level": self.level, "hours": [[ts.isoformat(), close] for ts, close in self.hours]}

    @classmethod
    def from_json(cls, row: dict) -> "Candidate":
        t, token, und, exp, strike, side, lot = row["contract"]

        def bars(key: str) -> list[Bar]:
            return [Bar(datetime.fromisoformat(p[0]), p[1], p[2], p[3], p[4], 0) for p in row.get(key) or []]
        return cls(row["layer"], row["symbol"], date.fromisoformat(row["session"]),
                   Contract(t, token, und, date.fromisoformat(exp), float(strike), side, int(lot)), row["entry"],
                   datetime.fromisoformat(row["idea_at"]), datetime.fromisoformat(row["activated_at"]), row["stop"],
                   list(row["targets"]), row["spot_activation"], row["atr"], bars("premium"),
                   row.get("u_invalidation"), bars("underlying"), row.get("level"),
                   [(datetime.fromisoformat(ts), close) for ts, close in row.get("hours") or []])


def exit_window(premium: list[Bar], activated_at: datetime, session: date) -> list[Bar]:
    """1-minute premium bars after the activation bar (as simulate_staged steps them) that end by SESSION_EXIT."""
    end = datetime.combine(session, SESSION_EXIT, IST)
    return [b for b in premium if b.session == session and b.ts + timedelta(minutes=1) > activated_at
            and b.ts + timedelta(minutes=1) <= end]


def _spot_at(bars: list[Bar], at: datetime) -> float | None:
    known = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
    return known[-1].close if known else None


def hour_closes(bars: list[Bar], session: date) -> list[tuple[datetime, float]]:
    """(hour end, close of its last 1-minute bar) of each hourly candle of the session, anchored at the F&O open;
    an hour is closed once a bar ending at or after its end is known (the last, shorter candle ends at the close)."""
    open_t, close_t, _ = fo_session(session)
    start, end = datetime.combine(session, open_t, IST), datetime.combine(session, close_t, IST)
    out, edge, last = [], start + timedelta(hours=1), None
    for b in sorted((b for b in bars if b.session == session), key=lambda b: b.ts):
        while b.ts >= edge and last is not None:
            out.append((min(edge, end), last.close))
            edge += timedelta(hours=1)
        last = b
    if last is not None and last.ts + timedelta(minutes=1) >= end:
        out.append((end, last.close))
    return out


def candidates_from_ideas(layer: str, symbol: str, session: date, ideas, contracts: list[Contract],
                          bars: list[Bar], atr: float, premium_for) -> list[Candidate]:
    out = []
    for idea in ideas:
        plan = next((e for e in idea.events if e.type == "IDEA"), None)
        act = next((e for e in idea.events if e.type == "ACTIVATED"), None)
        if plan is None or act is None:
            continue
        contract = next(c for c in contracts if c.tradingsymbol == idea.contract["tradingsymbol"])
        spot = _spot_at(bars, act.at)
        if spot is None:
            continue
        watch = next((e for e in idea.events if e.type == "WATCHLIST"), None)
        out.append(Candidate(layer, symbol, session, contract, plan.price, plan.at, act.at, plan.detail["stop"],
                             list(plan.detail["targets"]), spot, atr,
                             exit_window(premium_for(contract), act.at, session),
                             plan.detail.get("underlying_invalidation"), exit_window(bars, act.at, session),
                             (watch.detail or {}).get("level") if watch else None, hour_closes(bars, session)))
    return out


def extract_symbol(args: tuple) -> list[dict]:
    """All candidates of one underlying in one layer (worker entry point; reads the backtest cache only)."""
    layer, underlying, since = args
    from ideas.ideas.equity import daily_contexts
    from backtest.core import data_root, load_config
    from backtest.core import engine as bt
    from backtest.core.data import Cache, nse_symbol, strike_step
    config = load_config()
    cache = Cache(Path(data_root(config)), config)
    ctx = bt.Context(config, cache)
    symbol = nse_symbol(underlying, config)
    minutes_bars = cache.bars("minute", symbol)
    daily = cache.daily(symbol)
    catalogue = cache.contracts().get(underlying, [])
    if not minutes_bars or len(daily) < 30 or not catalogue:
        return []
    contexts = daily_contexts(symbol, daily)
    by_ctx = {c.session: c for c in contexts}
    daily_sessions = [c.session for c in contexts]
    sessions_bars = bt.by_session(minutes_bars)
    rows: list[dict] = []
    loaded: dict[str, list[Bar]] = {}

    def real_bars(contract: Contract) -> list[Bar]:
        if contract.tradingsymbol not in loaded:
            loaded[contract.tradingsymbol] = cache.option_minutes(contract.tradingsymbol)
        return loaded[contract.tradingsymbol]

    lot = catalogue[0].lot_size
    ref_spot = daily[-1].close
    base_step = strike_step(catalogue, ref_spot) or ref_spot * float(ctx.model.get("fallback_strike_step_pct", 1.0)) / 100
    for session in sorted(sessions_bars):
        if since and session < since:
            continue
        prior = [s for s in daily_sessions if s < session]
        if not prior:
            continue
        prev = by_ctx[prior[-1]]
        if prev.atr is None or prev.atr <= 0:
            continue
        bars = sessions_bars[session]
        if layer == "REAL_OPTION":
            contracts, premium_for = catalogue, real_bars
        else:
            vol = bt.realised_vol([b for b in daily if b.session < session], ctx.model)
            if vol is None:
                continue
            step = bt.nice_step(base_step * bars[0].open / ref_spot)
            contracts = bt.modelled_contracts(underlying, session, bars[0].open, step, lot, ctx.model)
            memo: dict[str, list[Bar]] = {}

            def premium_for(contract: Contract, memo=memo, bars=bars, vol=vol) -> list[Bar]:
                if contract.tradingsymbol not in memo:
                    memo[contract.tradingsymbol] = bt.premium_bars(bars, contract, vol, ctx.rate, 1)
                return memo[contract.tradingsymbol]
        ideas = bt._staged_ideas(ctx, underlying, prev, bars, contracts, premium_for)
        rows += [c.to_json() for c in candidates_from_ideas(layer, underlying, session, ideas, contracts, bars,
                                                            prev.atr, premium_for)]
    return rows


# ── variant levels ───────────────────────────────────────────────────────────────────────────────────────────

def minutes_left(at: datetime, until: time) -> float:
    return max((datetime.combine(at.astimezone(IST).date(), until, IST) - at).total_seconds() / 60, 0.0)


@functools.lru_cache(maxsize=None)
def _expiry_at(expiry: date) -> datetime | None:
    """shared.session.option_expiry_at, cached: the live helper re-reads the schedule file on every call (fine live,
    far too slow for 1 million replay pricings)."""
    import shared.session
    try:
        return shared.session.option_expiry_at(expiry)
    except shared.session.ScheduleError:
        return None


@functools.lru_cache(maxsize=1)
def _risk_free_rate() -> float:
    import market_rates
    return market_rates.risk_free_rate()


def levels_at(entry: float, spot: float, contract: Contract, at: datetime, atr: float, params: dict,
              target_scale: float = 1.0, decay_minutes: float = 0.0) -> tuple[float, list[float]] | None:
    """staged.staged_levels' formula (same IV, rate, rounding, min-risk floor) at ``at``; targets optionally priced
    ``decay_minutes`` later (theta) and with ATR multiples scaled by ``target_scale`` (R-multiple targets, T-2736:
    the multiples scaled, no theta). None = no valid ladder."""
    from ideas.ideas.staged import nice_premium
    expiry_at = _expiry_at(contract.expiry)
    if expiry_at is None:
        return None
    rate = params.get("risk_free_rate")
    rate = float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else _risk_free_rate()
    years = (expiry_at - at).total_seconds() / (365 * 86400)
    vol = implied_vol(entry, spot, contract.strike, years, rate, contract.option_type)
    if vol is None:
        return None
    later = max(years - decay_minutes / (365 * 1440), 1e-6)
    sign = 1 if contract.option_type == "CE" else -1
    stop_raw = bs_price(spot - sign * params["stop_atr"] * atr, contract.strike, years, vol, rate, contract.option_type)
    stop = nice_premium(min(stop_raw, entry * (1 - params["min_risk_pct"] / 100)), round_down=True)   # as staged.py (T-875)
    if params.get("targets_r"):
        # T-2736 (owner 2 Nov): the live ladder is R multiples of the premium risk (staged.levels_from_inputs); theta
        # does not move a premium-risk multiple, so decay_minutes has no effect and target_scale scales the multiples
        targets = [nice_premium(entry + m * target_scale * (entry - stop)) for m in params["targets_r"]]
    else:
        targets = [nice_premium(bs_price(spot + sign * m * target_scale * atr, contract.strike, later, vol, rate,
                                         contract.option_type)) for m in params["target_atr"]]
    if not (stop < entry < targets[0] < targets[1] < targets[2]):
        return None
    return stop, targets


def raise_to_rr(entry: float, stop: float, targets: list[float], rr: float, tick: float = 0.05) -> list[float]:
    """Stretch the target ladder (same R ratios) so T1 sits at least ``rr`` R from entry; targets already there stay."""
    risk, first = entry - stop, targets[0] - entry
    if risk <= 0 or first <= 0 or first >= rr * risk - 1e-9:
        return list(targets)
    k = rr * risk / first
    return [math.ceil(round((entry + k * (t - entry)) / tick, 6)) * tick for t in targets]


def variant_levels(c: Candidate, spec: dict, params: dict) -> tuple[float, list[float]] | str:
    """(stop, targets) for one candidate under one variant, or the reason it is not traded."""
    if spec.get("cutoff") and after_cutoff(spec["cutoff"], c.activated_at):
        return "after cut-off"
    pricing = spec.get("pricing", "idea")
    if pricing == "idea":            # the engine's IDEA-time ladder (sqrt scaling is defined at activation only)
        stop, targets = c.stop, list(c.targets)
    else:
        _o, _close, _mins = fo_session(c.activated_at.date())
        scale = math.sqrt(minutes_left(c.activated_at, _close) / _mins) if spec.get("sqrt") else 1.0
        decay = DECAY_SHARE * minutes_left(c.activated_at, SESSION_EXIT) if pricing == "activation_decay" else 0.0
        got = levels_at(c.entry, c.spot_activation, c.contract, c.activated_at, c.atr, params, min(scale, 1.0), decay)
        if got is None:
            return "no valid ladder"
        stop, targets = got
    rr = spec.get("rr")
    if rr:
        mode, floor = rr
        if mode == "skip" and (targets[0] - c.entry) < floor * (c.entry - stop) - 1e-9:
            return "reward:risk below floor"
        if mode == "raise":
            targets = raise_to_rr(c.entry, stop, targets, floor, params.get("tick", 0.05))
    return stop, targets


# ── exits ────────────────────────────────────────────────────────────────────────────────────────────────────

def _idea(c: Candidate, stop: float, targets: list[float]) -> Idea:
    return Idea(idea_id=f"T557:{c.contract.tradingsymbol}:{c.activated_at.isoformat()}", kind="OPTION",
                symbol=c.symbol, side="BUY", family="STAGED", horizon="OPTION", entry=c.entry, entry_at=c.activated_at,
                stop=stop, targets=list(targets), reasons=[], opened_session=c.session,
                contract={"option_type": c.contract.option_type, "tradingsymbol": c.contract.tradingsymbol},
                status="ACTIVE", leg_entry=c.entry)


def run_lifecycle(c: Candidate, stop: float, targets: list[float], params: dict) -> tuple[float, str, list]:
    """(exit price, reason, events) of step_option over the window; open at SESSION_EXIT -> last close."""
    idea = _idea(c, stop, targets)
    for bar in c.premium:
        step_option(idea, bar, 1, params)
        if idea.status != "ACTIVE":
            closing = idea.events[-1]
            return closing.price, closing.type, idea.events
    last = c.premium[-1].close if c.premium else c.entry
    return last, "SESSION_EXIT", idea.events


def first_touch(c: Candidate, stop: float, level: float) -> str | None:
    """'TARGET' if ``level`` trades before the static ``stop`` (stop_first on a bar touching both), 'STOP', or None."""
    for bar in c.premium:
        if bar.low <= stop:
            return "STOP"
        if bar.high >= level:
            return "TARGET"
    return None


def simulate(c: Candidate, stop: float, targets: list[float], manage: str, params: dict) -> dict:
    """Exit legs [(fraction, price)] and labels for one trade under one management rule."""
    live = params
    static = {**params, "exits": {**(params.get("exits") or {}), "trailing": {"mode": "off"}}}
    if manage == "cost_at_t1":
        price, reason, events = run_lifecycle(c, stop, targets, static)
        legs = [(1.0, price)]
    elif manage == "hold":
        price, reason, events = run_lifecycle(c, stop, targets[-1:], static)
        legs = [(1.0, price)]
    elif manage == "all_t1":
        price, reason, events = run_lifecycle(c, stop, targets[:1], static)
        legs = [(1.0, price)]
    elif manage == "half_t1":
        price, reason, events = run_lifecycle(c, stop, targets, live)
        t1 = next((e for e in events if e.type == "TARGET_1_HIT"), None)
        legs = [(0.5, t1.price), (0.5, price)] if t1 is not None else [(1.0, price)]
    else:
        price, reason, events = run_lifecycle(c, stop, targets, live)
        legs = [(1.0, price)]
    return {"legs": legs, "reason": reason, "t1_first": first_touch(c, stop, targets[0]) == "TARGET",
            "stop_first": first_touch(c, stop, targets[0]) == "STOP",
            "final_target": first_touch(c, stop, targets[-1]) == "TARGET"}


def net_per_lot(entry: float, legs: list[tuple[float, float]], lot: int, costs_cfg: dict, symbol: str | None = None) -> tuple[float, float, float]:
    """(gross, costs, net) rupees per lot. A split exit is costed as 2 lots (one buy order, two sell orders) / 2."""
    from option_charges import costs_for
    if len(legs) == 1:
        cost = costs_for(entry, legs[0][1], lot, 1, costs_cfg, symbol=symbol)["total"]
    else:
        import option_charges
        one_buy_order = option_charges.charges(0.0, 0.0, costs_cfg, 1)["total"]   # brokerage + its GST (T-955)
        cost = (sum(costs_for(entry, p, lot, 1, costs_cfg, symbol=symbol)["total"] for _, p in legs) - one_buy_order) / 2
    gross = sum(f * (p - entry) for f, p in legs) * lot
    return round(gross, 2), round(cost, 2), round(gross - cost, 2)


# ── underlying label (T-596, D-19: judge the signal on the underlying first) ────────────────────────────────

from shared.contracts.kite_names import INDEX_ALIASES as INDEX_UNDERLYINGS  # noqa: E402  T-905: the one index-name home
INDEX_FROM = "2024-11-20"            # SEBI/HO/MRD/TPD-1/P/CIR/2024/132 (1 Oct 2024): one weekly index expiry per exchange


def _mirror(bars: list[Bar], pivot: float) -> list[Bar]:
    """Reflect bars around ``pivot`` (2*pivot - price; high and low swap) so a short reads as a long."""
    return [Bar(b.ts, 2 * pivot - b.open, 2 * pivot - b.low, 2 * pivot - b.high, 2 * pivot - b.close, b.volume)
            for b in bars]


def underlying_levels(c: Candidate, spec: dict, params: dict) -> tuple[float, float, list[float]] | str:
    """(entry, stop, targets) on the underlying in LONG space (a PE idea is mirrored around the activation spot), for
    the same variant: IDEA-time levels = IDEA spot -/+ stop_atr / target_atr x ATR (the levels staged_levels prices;
    the IDEA spot is recovered from the stored invalidation); activation pricing = the same multiples from the
    activation spot (theta does not exist on the underlying, so A1 = A2 here); sqrt / rr / cutoff as for the premium.
    Entry = the spot at activation."""
    if spec.get("cutoff") and after_cutoff(spec["cutoff"], c.activated_at):
        return "after cut-off"
    sign = 1 if c.contract.option_type == "CE" else -1
    atr, entry = c.atr, c.spot_activation
    pricing = spec.get("pricing", "idea")
    if pricing == "idea":
        if c.u_invalidation is None:
            return "no underlying invalidation"
        base, scale, stop = c.u_invalidation + sign * params["stop_atr"] * atr, 1.0, c.u_invalidation
    else:
        base = entry
        _o, _close, _mins = fo_session(c.activated_at.date())
        scale = min(math.sqrt(minutes_left(c.activated_at, _close) / _mins), 1.0) if spec.get("sqrt") else 1.0
        stop = entry - sign * params["stop_atr"] * atr
    targets = [base + sign * m * scale * atr for m in params["target_atr"]]
    if sign < 0:                     # mirror: x' = 2E - x
        stop, targets = 2 * entry - stop, [2 * entry - t for t in targets]
    if not stop < entry:
        return "no valid ladder"
    rr = spec.get("rr")
    if rr:
        mode, floor = rr
        if mode == "skip" and (targets[0] - entry) < floor * (entry - stop) - 1e-9:
            return "reward:risk below floor"
        if mode == "raise":
            targets = raise_to_rr(entry, stop, targets, floor, 0.01)
    return entry, stop, targets


def no_skill_rate(entry: float, stop: float, t1: float) -> float:
    """Driftless walk: P(+a before -b) = b / (a + b) (backtest/baseline.no_skill_baseline); 1.0 when T1 is already
    at or behind the entry. a = 0.28, b = 0.44 ATR gives 0.611, the '61 %' of expert-D19-D22.md section 1.1."""
    a, b = t1 - entry, entry - stop
    return 1.0 if a <= 0 else b / (a + b)


def no_skill_rate_timed(entry: float, stop: float, t1: float, var_per_minute: float, minutes: float,
                        terms: int = 200) -> float:
    """Driftless Brownian motion with the trade's own per-minute variance: P(+a before -b AND before the session
    exit). Two-barrier first-passage series (heat equation on [0, L], start at x = b, L = a + b):
    P = x/L - sum_n 2 (-1)^(n+1) / (n pi) * sin(n pi x / L) * exp(-var * n^2 pi^2 * t / (2 L^2)); t -> infinity gives
    b / (a + b). It is the fair no-skill rate when unresolved trades count as misses (they do here: 15:15 exit)."""
    a, b = t1 - entry, entry - stop
    if a <= 0:
        return 1.0
    if b <= 0 or var_per_minute <= 0 or minutes <= 0:
        return 0.0
    length = a + b
    total = b / length
    for n in range(1, terms + 1):
        decay = math.exp(-var_per_minute * (n * math.pi) ** 2 * minutes / (2 * length * length))
        if decay < 1e-12:
            break
        total -= 2 * (-1) ** (n + 1) / (n * math.pi) * math.sin(n * math.pi * b / length) * decay
    return min(max(total, 0.0), 1.0)


def minute_variance(bars: list[Bar]) -> float:
    """Mean squared 1-minute close-to-close change of the path (direction-free; no drift removed, as a no-skill walk
    has none)."""
    closes = [b.close for b in bars]
    steps = [y - x for x, y in zip(closes, closes[1:])]
    return sum(s * s for s in steps) / len(steps) if steps else 0.0


def underlying_row(c: Candidate, entry: float, stop: float, targets: list[float], spec: dict, params: dict,
                   costs_cfg: dict) -> dict:
    """Underlying-only outcome in R of the underlying risk; net R uses a cost proxy (costs.yaml futures for an index,
    equity_intraday for a stock; one lot of quantity; futures carry no slippage line in costs.yaml)."""
    from backtest.core.engine import equity_costs
    sign = 1 if c.contract.option_type == "CE" else -1
    long_bars = c.underlying if sign > 0 else _mirror(c.underlying, entry)
    view = replace(c, entry=entry, premium=long_bars)
    sim = simulate(view, stop, targets, spec.get("manage", "live"), params)
    risk = entry - stop
    gross_r = sum(f * (p - entry) for f, p in sim["legs"]) / risk
    index = c.contract.underlying in INDEX_UNDERLYINGS
    block = costs_cfg["futures" if index else "equity_intraday"]
    qty = int(c.contract.lot_size)
    cost = 0.0
    for f, p in sim["legs"]:
        real_exit = p if sign > 0 else 2 * entry - p
        cost += equity_costs(entry, real_exit, max(1, round(qty * f)), "BUY" if sign > 0 else "SELL", block)["total"]
    net_r = gross_r - cost / (risk * qty)
    return {"session": c.session.isoformat(), "activated_at": c.activated_at.isoformat(),
            "t1_r": round((targets[0] - entry) / risk, 3), "reason": sim["reason"], "t1_first": sim["t1_first"],
            "stop_first": sim["stop_first"], "final_target": sim["final_target"], "gross": round(gross_r, 4),
            "cost": round(cost / (risk * qty), 4), "net": round(net_r, 4), "net_r": round(net_r, 4),
            "base": no_skill_rate(entry, stop, targets[0]),
            "base_t": no_skill_rate_timed(entry, stop, targets[0], minute_variance(long_bars), len(long_bars)), "index": index}


# ── statistics ───────────────────────────────────────────────────────────────────────────────────────────────

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)


def max_drawdown(values) -> float:
    peak = equity = worst = 0.0
    for v in values:
        equity += v
        peak = max(peak, equity)
        worst = min(worst, equity - peak)
    return round(worst, 2)


def _bootstrap(groups: list[tuple[float, int]], samples: int = BOOTSTRAP, seed: int = SEED):
    if len(groups) < 2:
        return None
    rng, means = random.Random(seed), []
    for _ in range(samples):
        total = count = 0
        for _ in groups:
            s, n = groups[rng.randrange(len(groups))]
            total += s
            count += n
        means.append(total / count)
    means.sort()
    return round(means[int(0.025 * samples)], 3), round(means[int(0.975 * samples) - 1], 3)


def session_bootstrap(rows: list[dict], key: str = "net", samples: int = BOOTSTRAP, seed: int = SEED):
    """95 % interval of the mean of ``key`` resampling whole sessions (trades of one session are correlated)."""
    by: dict[str, list] = {}
    for r in rows:
        slot = by.setdefault(r["session"], [0.0, 0])
        slot[0] += r[key]
        slot[1] += 1
    return _bootstrap([(s, n) for s, n in by.values()], samples, seed)


class Acc:
    """Streaming summary of trade rows (compact arrays, so the 2-year modelled layer fits in memory)."""

    def __init__(self) -> None:
        self.n = self.t1 = self.stop = self.final = self.wins = 0
        self.gross = self.net = self.net_r = self.base = self.base_t = 0.0
        self.t1_r, self.nets, self.order = array("d"), array("d"), array("d")
        self.sessions: dict[str, list] = {}

    def add(self, r: dict) -> None:
        self.n += 1
        self.t1 += r["t1_first"]
        self.stop += r["stop_first"]
        self.final += r["final_target"]
        self.wins += r["net"] > 0
        self.gross += r["gross"]
        self.net += r["net"]
        self.net_r += r["net_r"]
        self.base += r.get("base") or 0.0
        self.base_t += r.get("base_t") or 0.0
        self.t1_r.append(r["t1_r"])
        self.nets.append(r["net"])
        self.order.append(datetime.fromisoformat(r["activated_at"]).timestamp())
        slot = self.sessions.setdefault(r["session"], [0.0, 0])
        slot[0] += r["net"]
        slot[1] += 1

    def summary(self, skipped: dict[str, int] | None = None, with_base: bool = False) -> dict:
        n = self.n
        out = {"n": n, "sessions": len(self.sessions), "skipped": dict(skipped or {})}
        if not n:
            return out
        ordered = [v for _, v in sorted(zip(self.order, self.nets))]
        out.update(t1_rate=round(self.t1 / n, 3), t1_ci=wilson(self.t1, n), stop_first_rate=round(self.stop / n, 3),
                   final_rate=round(self.final / n, 3), median_t1_r=round(sorted(self.t1_r)[n // 2], 2),
                   exp_net=round(self.net / n, 3), exp_gross=round(self.gross / n, 3),
                   exp_net_r=round(self.net_r / n, 3), total_net=round(self.net, 1), max_dd=max_drawdown(ordered),
                   ci_net=_bootstrap([(s, c) for s, c in self.sessions.values()]),
                   win_rate=round(self.wins / n, 3))
        if with_base:
            base = self.base / n
            out.update(no_skill=round(base, 3), beats_point=out["t1_rate"] > base,
                       beats_ci=out["t1_ci"][0] > base)
            timed = self.base_t / n
            out.update(no_skill_timed=round(timed, 3), beats_timed_point=out["t1_rate"] > timed,
                       beats_timed_ci=out["t1_ci"][0] > timed)
        return out


TIME_BUCKETS = (("09:15-10:30", "09:15", "10:30"), ("10:30-12:30", "10:30", "12:30"), ("12:30-15:15", "12:30", "15:16"))


def summarise(rows: list[dict], skipped: dict[str, int], with_base: bool = False) -> dict:
    acc = Acc()
    for r in rows:
        acc.add(r)
    return acc.summary(skipped, with_base)


def trade_row(c: Candidate, stop: float, targets: list[float], spec: dict, params: dict, costs_cfg: dict) -> dict:
    sim = simulate(c, stop, targets, spec.get("manage", "live"), params)
    gross, cost, net = net_per_lot(c.entry, sim["legs"], c.contract.lot_size, costs_cfg, c.contract.tradingsymbol)
    risk = (c.entry - stop) * c.contract.lot_size
    return {"session": c.session.isoformat(), "activated_at": c.activated_at.isoformat(),
            "t1_r": round((targets[0] - c.entry) / (c.entry - stop), 3), "reason": sim["reason"],
            "t1_first": sim["t1_first"], "stop_first": sim["stop_first"], "final_target": sim["final_target"],
            "gross": gross, "cost": cost, "net": net, "net_r": round(net / risk, 3) if risk > 0 else 0.0,
            "index": c.contract.underlying in INDEX_UNDERLYINGS}


def family(c: Candidate) -> str:
    """STOCK_CE / STOCK_PE, or the index name (sessions from INDEX_FROM only; earlier index sessions are kept apart)."""
    if c.contract.underlying in INDEX_UNDERLYINGS:
        return c.contract.underlying if c.session.isoformat() >= INDEX_FROM else f"{c.contract.underlying}_PRE_{INDEX_FROM}"
    return f"STOCK_{c.contract.option_type}"


def evaluate(cands, params: dict, costs_cfg: dict, variants: dict[str, dict] | None = None, sink=None) -> dict:
    """Every variant on every candidate, premium AND underlying (kind "PREMIUM" / "UNDERLYING"). ``cands`` may be a
    generator. Without ``sink`` the rows are collected: {variant: {rows, u_rows, skipped, u_skipped, skip_rows}};
    with ``sink(kind, variant, candidate, row_or_reason)`` nothing is kept here."""
    variants = variants or VARIANTS
    out = {name: {"rows": [], "u_rows": [], "skipped": {}, "u_skipped": {}, "skip_rows": []} for name in variants}

    def collect(kind: str, name: str, c: Candidate, got) -> None:
        slot = out[name]
        if isinstance(got, str):
            key = "skipped" if kind == "PREMIUM" else "u_skipped"
            slot[key][got] = slot[key].get(got, 0) + 1
            if kind == "PREMIUM":
                slot["skip_rows"].append((c.session.isoformat(), got))
            return
        slot["rows" if kind == "PREMIUM" else "u_rows"].append(got)
    emit = sink or collect
    for c in cands:
        for name, spec in variants.items():
            got = variant_levels(c, spec, params)
            emit("PREMIUM", name, c, got if isinstance(got, str) else trade_row(c, got[0], got[1], spec, params, costs_cfg))
            if not c.underlying:
                emit("UNDERLYING", name, c, "no underlying path")
                continue
            u = underlying_levels(c, spec, params)
            emit("UNDERLYING", name, c, u if isinstance(u, str) else underlying_row(c, *u, spec, params, costs_cfg))
    return out


class Summaries:
    """sink for evaluate(): accumulators per (kind, variant, group, part)."""

    def __init__(self, dev: list[str], hold: list[str]) -> None:
        self.part = {**{s: "development" for s in dev}, **{s: "held_out" for s in hold}}
        self.acc: dict[tuple, Acc] = {}
        self.skips: dict[tuple, dict] = {}

    def __call__(self, kind: str, name: str, c: Candidate, got) -> None:
        part = self.part.get(c.session.isoformat())
        if part is None:
            return
        groups = ["ALL", family(c)]
        if isinstance(got, str):
            for g in groups:
                slot = self.skips.setdefault((kind, name, g, part), {})
                slot[got] = slot.get(got, 0) + 1
            return
        if kind == "PREMIUM" and part == "development":
            hm = got["activated_at"][11:16]
            groups += [f"TIME {label}" for label, lo, hi in TIME_BUCKETS if lo <= hm < hi]
        for g in groups:
            self.acc.setdefault((kind, name, g, part), Acc()).add(got)

    def results(self) -> dict:
        out: dict = {}
        keys = set(self.acc) | set(self.skips)
        for kind, name, g, part in sorted(keys):
            acc = self.acc.get((kind, name, g, part)) or Acc()
            out.setdefault(kind, {}).setdefault(name, {}).setdefault(g, {})[part] = acc.summary(
                self.skips.get((kind, name, g, part)), with_base=kind == "UNDERLYING")
        return out


def split_for(sessions) -> tuple[list[str], list[str]]:
    """Development / held-out sessions: validation.yaml holdout_fraction; its calibration sessions and LOOKED_AT are
    never held out (T-219 rule: a session that was looked at cannot be out-of-sample)."""
    from backtest.splits import calibration_sessions, chronological_split
    seen = set(calibration_sessions()) | set(LOOKED_AT)
    dev, hold = chronological_split(sorted({date.fromisoformat(str(s)[:10]) for s in sessions}), calibration=seen)
    return [d.isoformat() for d in dev], [h.isoformat() for h in hold]


def iter_candidates(path: Path):
    """One candidate per JSON line (gzip), streamed."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield Candidate.from_json(json.loads(line))


def scan(path: Path) -> dict:
    """Layer, sessions and symbols of a candidates file without keeping the price paths."""
    layer, sessions, symbols, n = None, set(), set(), 0
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            layer = row["layer"]
            sessions.add(row["session"])
            symbols.add(row["symbol"])
            n += 1
    return {"layer": layer, "sessions": sorted(sessions), "symbols": sorted(symbols), "n": n}


def _ci(ci, fmt: str) -> str:
    return f"{format(ci[0], fmt)} to {format(ci[1], fmt)}" if ci else "n/a"


def in_order(by_variant: dict) -> dict:
    """The variants in their pre-registered order (VARIANTS), any others after."""
    return {**{k: by_variant[k] for k in VARIANTS if k in by_variant}, **by_variant}


def fmt_table(results: dict, group: str, part: str) -> str:
    """Premium table (net Rs per lot) for one group and part, every variant."""
    head = ("| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | "
            "Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |")
    lines = [head, "|" + "---|" * 14]
    for name, groups in results.items():
        s = (groups.get(group) or {}).get(part) or {"n": 0, "skipped": {}}
        if not s["n"]:
            lines.append(f"| {name} | 0 | 0 | {sum(s['skipped'].values())} |" + " - |" * 10)
            continue
        lines.append(f"| {name} | {s['n']} | {s['sessions']} | {sum(s['skipped'].values())} | {s['median_t1_r']:.2f} | "
                     f"{s['t1_rate'] * 100:.1f} % [{s['t1_ci'][0] * 100:.0f}-{s['t1_ci'][1] * 100:.0f}] | "
                     f"{s['stop_first_rate'] * 100:.1f} % | {s['final_rate'] * 100:.1f} % | {s['win_rate'] * 100:.1f} % | "
                     f"{s['exp_gross']:,.0f} | {s['exp_net']:,.0f} [{_ci(s['ci_net'], ',.0f')}] | {s['exp_net_r']:+.3f} | "
                     f"{s['total_net']:,.0f} | {s['max_dd']:,.0f} |")
    return "\n".join(lines)


def d19_rows(per_layer: dict, group: str, part: str, names: list[str]) -> str:
    """T-596: per variant, the underlying-only row and the premium row of each layer (same group and part). Two no-skill
    rates for the underlying: the untimed closed form b / (a + b) (61 % at 0.28 / 0.44 ATR) and the timed one
    (no_skill_rate_timed: the walk must also resolve before the 15:15 exit, as the trades must)."""
    head = ("| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | "
            "No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |")
    lines = [head, "|" + "---|" * 11]
    yes = lambda flag: "yes" if flag else "no"  # noqa: E731
    for name in names:
        for layer, res in per_layer.items():
            for kind in ("UNDERLYING", "PREMIUM"):
                s = (((res.get(kind) or {}).get(name) or {}).get(group) or {}).get(part) or {"n": 0}
                label = (f"underlying ({layer} set)" if kind == "UNDERLYING" else f"{layer} premium")
                if not s["n"]:
                    lines.append(f"| {name} | {label} | 0 |" + " - |" * 8)
                    continue
                t1 = f"{s['t1_rate'] * 100:.1f} % [{s['t1_ci'][0] * 100:.0f}-{s['t1_ci'][1] * 100:.0f}]"
                stop = f"{s['stop_first_rate'] * 100:.1f} %"
                if kind == "UNDERLYING":
                    lines.append(f"| {name} | {label} | {s['n']} | {t1} | {stop} | {s['no_skill'] * 100:.1f} % | "
                                 f"{yes(s['beats_point'])} / {yes(s['beats_ci'])} | {s['no_skill_timed'] * 100:.1f} % | "
                                 f"{yes(s['beats_timed_point'])} / {yes(s['beats_timed_ci'])} | "
                                 f"{s['exp_net']:+.3f} [{_ci(s['ci_net'], '+.3f')}] | - |")
                else:
                    lines.append(f"| {name} | {label} | {s['n']} | {t1} | {stop} | - | - | - | - | {s['exp_net_r']:+.3f} | "
                                 f"{s['exp_net']:,.0f} [{_ci(s['ci_net'], ',.0f')}] |")
    return "\n".join(lines)


def study_config() -> tuple[dict, dict, str]:
    """(staged params, costs config, ideas config_version) as committed: the one loader of the staged-option studies
    (this tool, partial_booking_study, confirmed_break_study)."""
    from ideas.ideas.params import load_params
    from option_charges import load_costs
    loaded = load_params()
    return loaded["staged"], load_costs(), loaded["config_version"]


def extract_candidates(layer: str, out: Path, since: date | None = None, symbols: list[str] | None = None,
                       workers: int = 1) -> dict:
    """Stream every activated candidate of ``layer`` (REAL_OPTION / MODELLED) since ``since`` into ``out`` (gzip JSONL);
    returns ``scan(out)``. Used by ``extract`` and by the nightly forward paper trial (T-1922)."""
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache
    config = load_config()
    universe = symbols or Cache(Path(data_root(config)), config).underlyings()
    jobs = [(layer, u, since) for u in universe]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with gzip.open(out, "wt", encoding="utf-8") as handle:   # streamed: one candidate per line
        def write(got: list[dict]) -> None:
            nonlocal count
            for row in got:
                handle.write(json.dumps(row, separators=(",", ":")) + "\n")
            count += len(got)
        if workers > 1:
            from multiprocessing import Pool
            with Pool(workers, maxtasksperchild=10) as pool:
                for i, got in enumerate(pool.imap_unordered(extract_symbol, jobs), 1):
                    write(got)
                    if i % 20 == 0:
                        print(f"{i}/{len(jobs)} symbols, {count} candidates", flush=True)
        else:
            for job in jobs:
                write(extract_symbol(job))
    return scan(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("extract")
    ex.add_argument("--layer", choices=["real", "modelled"], required=True)
    ex.add_argument("--out", type=Path, required=True)
    ex.add_argument("--symbols", nargs="*")
    ex.add_argument("--since", type=date.fromisoformat)
    ex.add_argument("--workers", type=int, default=1)
    ev = sub.add_parser("evaluate")
    ev.add_argument("candidates", type=Path, nargs="+")
    ev.add_argument("--json", type=Path)
    ev.add_argument("--markdown", type=Path)
    args = parser.parse_args()
    if args.command == "extract":
        layer = "REAL_OPTION" if args.layer == "real" else "MODELLED"
        info = extract_candidates(layer, args.out, args.since, args.symbols, args.workers)
        print(f"{layer}: {info['n']} activated ideas, {len(info['sessions'])} sessions, "
              f"{len(info['symbols'])} underlyings -> {args.out}")
        return
    params, costs_cfg, config_version = study_config()
    report: dict = {"config_version": config_version, "costs_version": costs_cfg["config_version"],
                    "variants": {k: {kk: list(vv) if isinstance(vv, tuple) else vv for kk, vv in v.items()}
                                 for k, v in VARIANTS.items()}, "layers": {}}
    md, per_layer = [], {}
    for path in args.candidates:
        info = scan(path)
        if not info["n"]:
            continue
        layer = info["layer"]
        dev, hold = split_for(info["sessions"])
        print(f"{layer}: {info['n']} candidates; development {dev[0]}..{dev[-1]} ({len(dev)}), "
              f"held-out {hold[0] if hold else '-'}..{hold[-1] if hold else '-'} ({len(hold)})", flush=True)
        sink = Summaries(dev, hold)
        evaluate(iter_candidates(path), params, costs_cfg, sink=sink)
        results = sink.results()
        per_layer[layer] = results
        report["layers"][layer] = {"candidates": info["n"], "development": dev, "held_out": hold,
                                   "symbols": info["symbols"], "results": results}
        for part in ("development", "held_out"):
            md.append(f"### {layer} premium - all ideas - {part}\n\n{fmt_table(in_order(results.get('PREMIUM', {})), 'ALL', part)}\n")
    groups = sorted({g for res in per_layer.values() for kind in res.values() for v in kind.values() for g in v
                     if not g.startswith("TIME")})
    for group in groups:
        for part in ("development", "held_out"):
            md.append(f"### D-19 three measures - {group} - {part}\n\n{d19_rows(per_layer, group, part, list(VARIANTS))}\n")
    text = "\n".join(md)
    print(text)
    if args.markdown:
        args.markdown.write_text(text, encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
