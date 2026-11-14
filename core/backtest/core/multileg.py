"""T-3529 (owner 14 Nov 2026: the multi-leg strategy platform): MULTI-LEG STRATEGY RESEARCH in the backtest. RESEARCH
ONLY: every row is NOT CERTIFIED, paper, not advice; nothing here alerts, approves, sizes or orders, and MarketMind
never places, modifies or cancels an order.

One multi-leg UNIT:

* **Entry signal** from an existing research library row (backtest/studies/research_rules.yaml, its primary reading):
  the signal's entry session and side. No signal is invented here; the runner (backtest.multileg_research) runs the
  row's own detector on development bars only.
* **Legs** from a template of config/multileg_research.yaml (bull call / bear put debit spreads, bull put / bear call
  credit spreads with wings, long straddle, iron condor), strikes by a stated rule (ATM + n listed strikes, a modelled
  |delta| target through strategy_math.bsm_greeks, n listed strikes from another leg), chosen ONLY from the instrument
  catalogue of the entry session (``World.catalogue(underlying, entry_day)``: the NFO snapshot in force at that open,
  else the backtest's MODELLED contract grid of that day). Expiry: the nearest listed one at least
  ``unit.min_days_to_expiry`` calendar days away.
* **Prices** per leg: the contract's real option candles where the store holds a bar on every session of the hold
  (label REAL), else the backtest's existing modelled premium path (``engine.premium_bars``: Black-Scholes on the
  underlying's bars with the session's modelled IV; label MODELLED). A unit with any MODELLED leg is MODELLED; MODELLED
  evidence is screen-only and never certifiable (backtest.yaml, T-497: ``gate_rules.screen_only``).
* **Fills**: the entry pays the ask on a bought leg and receives the bid on a sold leg, the exit the opposite; bid / ask
  = mid x (1 -/+ h) -/+ the model's slippage ticks, h the measured half-spread (option_charges.friction_for through
  backtest.research.execution's friction model). No measured spread = DATA_UNAVAILABLE, never a guess.
* **Costs** per leg: option_charges.round_trip (the one charges formula) on the dated fee schedule
  (option_charges.schedule_for_trade; the STT at the sale's date: a sold leg's sale is its entry).
* **Payoff and max loss** from shared.contracts.strategy_math.payoff on the legs at their entry fills (the one formula).
* **Exits** at each session close at the liquidation price: target (% of max profit, or of the debit), stop (% of the
  max loss), time stop (sessions), and expiry (the payoff at the exchange's final settlement price: T-3550, the index's
  closing value of the expiry session, read from the stored day close; a labelled stand-in where that rule or that
  close is not available, ``settlement_spot``). An early exit
  whose liquidation loss would be beyond the payoff's max loss is not taken (index options are European and cash
  settled: the unit is held, flagged ``held_past_bound``), so a unit never loses more than its max loss plus charges.

Research rows: each template x signal row is pre-registered (backtest/studies/t3529_multileg_preregistration.json),
NOT CERTIFIED, one try per version in backtest.trial_ledger. Splits as the library: development (the research split's
selection window) and confirmation (its out-of-sample window), both inside research development; holdout and embargo
sessions are never read. Each row has a matched CONTROL row: the same template, underlying, side, split, exits and
costs entered on random sessions (``control.draws_per_unit`` per signal unit, fixed seed), so the row reports its
incremental value over the control, not its raw mean. Controls are no tries (T-3256: a control is never a try).
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import shared.session
from backtest.core import MODELLED, REAL_OPTION
from backtest.core.gate_rules import screen_only
from shared.contracts import fo_settlement
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index, option_exchange
from shared.contracts.strikes import atm_from_strikes

CONFIG = Path(__file__).resolve().parents[2] / "config" / "multileg_research.yaml"
PREREGISTRATION = Path(__file__).resolve().parents[1] / "studies" / "t3529_multileg_preregistration.json"
TICKET = "T-3529"
STATUS = "NOT CERTIFIED"
SCREEN_ONLY = "MODELLED_SCREEN_ONLY"
REAL, MODEL = "REAL", "MODELLED"
DATED, GRID = "DATED_CATALOGUE", "MODELLED_GRID"
MODEL_TAG = "~MODEL"
TRIAL_SOURCE, TRIAL_LAYER = "MULTILEG_RESEARCH", "MULTILEG_DEVELOPMENT"
CONTROL_PREFIX = "CONTROL_"
TARGET, STOP, TIME, EXPIRY, OPEN, UNAVAILABLE, NOT_EVALUATED = (
    "TARGET", "STOP", "TIME", "EXPIRY", "OPEN", "DATA_UNAVAILABLE", "NOT_EVALUATED")
CLOSED = (TARGET, STOP, TIME, EXPIRY)
SPLITS = {"development": "selection", "confirmation": "oos"}   # report name -> research window (index_study_common)
DIRECTIONS = {"bull": ("long",), "bear": ("short",), "any": ("long", "short")}
RULES = ("ATM", "DELTA", "FROM_LEG")
TARGET_OF = ("MAX_PROFIT", "DEBIT")
LABEL = ("RESEARCH · NOT CERTIFIED · paper, not advice. Multi-leg units on development sessions only (holdout and embargo "
         "never read); REAL legs on stored option candles, MODELLED legs on the backtest's Black-Scholes premium path "
         "(screen only, never certifiable); bid/ask from the measured friction table, slippage ticks UNCALIBRATED.")
# T-3550: the expiry settlement. NSE settles an expiring index option at the final settlement price, dated in
# config/derivatives_settlement.yaml index_final_settlement (settings registry rules.fo_index_final_settlement, primary
# sources): the underlying index's closing value on the last trading day (INDEX_CLOSE) until 6 Dec 2026.
CLOSE, STAND_IN = "INDEX_CLOSE", "STAND_IN"
SETTLED_AT_CLOSE = ("settled at the final settlement price: the underlying index's closing value of the expiry session "
                    "(NSE Clearing, settings registry rules.fo_index_final_settlement), read from the stored day close")
SETTLED_STAND_IN = ("settled at the expiry session's last stored 5-minute close, a stand-in for the final settlement price "
                    "(UNVALIDATED): {why}")
STAND_IN_WHY = {
    "UNKNOWN": "no final settlement rule was read for this date",
    "NO_DAY_CLOSE": "the index's day close of the expiry session is not stored",
    "OTHER_BASIS": "from 7 Dec 2026 the settlement is the index computed from its constituents' VWAP over the last 30 "
                   "minutes of continuous trading, which the stored data does not hold"}
EXERCISE_NOTE = ("; the settlement is charged as a sale at intrinsic value, an UNVALIDATED approximation of exercise "
                 "charges (STT on exercise is costs.yaml stt.exercised_pct_of_intrinsic; equal to the sale rate only from "
                 "1 Apr 2026, NSE/FATAX/73524)")


class ConfigError(ValueError):
    """config/multileg_research.yaml breaks a rule of its own header."""


# ── config ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def load_config(path: Path | None = None) -> dict:
    """config/multileg_research.yaml, validated (``check_config``)."""
    from config_cache import parse_yaml
    source = Path(path or CONFIG)
    cfg = parse_yaml(source.read_bytes(), str(source)) or {}
    check_config(cfg)
    return cfg


def check_config(cfg: dict) -> None:
    """Every template has 1-4 legs with a known side, type and strike rule (FROM_LEG only to an earlier leg), a known
    direction and exits; the unit, signal and control blocks are present. ConfigError naming the template otherwise."""
    for block in ("unit", "signals", "control", "proposal", "templates"):
        if not isinstance(cfg.get(block), dict):
            raise ConfigError(f"{block} block missing")
    if cfg["unit"].get("friction_model") is None or not cfg["signals"].get("rows"):
        raise ConfigError("unit.friction_model and signals.rows are required")
    for name, t in cfg["templates"].items():
        if name != str(name).upper() or t.get("direction") not in DIRECTIONS:
            raise ConfigError(f"{name}: UPPER_SNAKE name, direction one of {tuple(DIRECTIONS)}")
        legs = t.get("legs") or []
        if not 1 <= len(legs) <= 4:
            raise ConfigError(f"{name}: 1 to 4 legs")
        for i, leg in enumerate(legs):
            rule = (leg.get("strike") or {}).get("rule")
            if leg.get("side") not in sm.SIDES or leg.get("type") not in sm.OPTION_KINDS or rule not in RULES:
                raise ConfigError(f"{name} leg {i}: side BUY/SELL, type CE/PE, rule one of {RULES}")
            if rule == "FROM_LEG" and not 0 <= int(leg["strike"]["leg"]) < i:
                raise ConfigError(f"{name} leg {i}: FROM_LEG names an earlier leg")
            if rule == "DELTA" and not 0 < float(leg["strike"]["target"]) < 1:
                raise ConfigError(f"{name} leg {i}: a delta target is between 0 and 1")
        ex = t.get("exits") or {}
        if ex.get("target_of") not in TARGET_OF or "target_pct" not in ex or "stop_pct" not in ex or "time_stop_sessions" not in ex:
            raise ConfigError(f"{name}: exits need target_pct, target_of {TARGET_OF}, stop_pct and time_stop_sessions")


def registered_rows(cfg: dict) -> list[dict]:
    """The pre-registered research rows: one per template x signal row, each with its matched CONTROL row."""
    out = []
    for signal in cfg["signals"]["rows"]:
        for template in cfg["templates"]:
            name = f"ML_{template}_{signal}"
            out.append({"name": name, "control": CONTROL_PREFIX + name, "template": template, "signal": signal,
                        "ticket": TICKET, "status": STATUS})
    return out


def version(cfg_bytes: bytes, signal_versions: dict[str, str], prereg: bytes | None = None, source: bytes | None = None) -> str:
    """The research version: this module, the config, the pre-registration and each signal row's own rule version
    (research_rules.rule_version: its detector's source included). Any change is a new version and new tries."""
    digest = hashlib.sha256()
    for part in (source if source is not None else Path(__file__).read_bytes(), cfg_bytes,
                 prereg if prereg is not None else PREREGISTRATION.read_bytes(),
                 json.dumps(signal_versions, sort_keys=True).encode()):
        digest.update(part.replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


# ── one unit ───────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Mark:
    """One session of the underlying: its first bar (the entry reads its open) and last bar (exits read its close);
    ``settle``: the index's stored closing value of the session (its day candle close), None when not stored."""
    session: date
    first: Any
    last: Any
    settle: float | None = None


def side_word(side: int) -> str:
    return "long" if side > 0 else "short"


def settlement_exchange(contract: Any) -> str:
    """T-3555: the exchange whose dated final-settlement rule a contract follows: BSE for a BFO contract (SENSEX,
    BANKEX; the contract's own exchange column, else kite_names.option_exchange of its underlying), NSE otherwise."""
    venue = getattr(contract, "exchange", None) or option_exchange(getattr(contract, "underlying", None))
    return "BSE" if str(venue).upper() in ("BFO", "BSE") else "NSE"


def settlement_spot(mark: Mark, exchange: str = "NSE", facts: dict | None = None) -> tuple[float, str, str]:
    """(underlying value an expiring index option settles at, CLOSE | STAND_IN, note) on ``mark``'s session: the
    index's closing value where the dated rule in force is INDEX_CLOSE and the day close is stored; else the session's
    last stored 5-minute close, labelled a stand-in with the reason (no rule known, no day close, or a basis the stored
    data cannot compute)."""
    basis = fo_settlement.index_final_settlement(mark.session, exchange, facts)
    if basis == fo_settlement.INDEX_CLOSE and mark.settle is not None:
        return float(mark.settle), CLOSE, SETTLED_AT_CLOSE
    why = ("UNKNOWN" if basis == fo_settlement.UNKNOWN else
           "NO_DAY_CLOSE" if basis == fo_settlement.INDEX_CLOSE else "OTHER_BASIS")
    return float(mark.last.close), STAND_IN, SETTLED_STAND_IN.format(why=STAND_IN_WHY[why])


def _years(at: datetime, expiry: date, underlying: str) -> float:
    """Calendar years from ``at`` to the expiry instant (shared.session.option_expiry_at: the index or the stock
    option one of ``underlying``, T-3597), as engine.premium_bars."""
    return max((shared.session.option_expiry_at(expiry, index=is_index(underlying)) - at).total_seconds()
               / (365 * 86400), 1e-6)


def choose_legs(template: dict, catalogue: list, underlying: str, session: date, at: datetime, spot: float, vol,
                rate: float, min_days: int) -> tuple[list | None, str | None]:
    """(the contracts of the template's legs, None) or (None, reason), chosen ONLY from ``catalogue`` (the entry
    session's list): the nearest expiry at least ``min_days`` calendar days after ``session``, then each leg's strike
    rule on that expiry's listed strikes of its type. ``vol``: the session's modelled IV (a number or engine.IvPath),
    used only by a DELTA rule (strategy_math.bsm_greeks at ``spot`` and ``at``)."""
    live = [c for c in catalogue if c.underlying == underlying and c.option_type in sm.OPTION_KINDS and c.expiry >= session]
    expiries = sorted({c.expiry for c in live if (c.expiry - session).days >= min_days})
    if not expiries:
        return None, "NO_EXPIRY_LISTED"
    expiry = expiries[0]
    by_key = {(c.option_type, float(c.strike)): c for c in live if c.expiry == expiry}
    chain = {t: sorted(k for kind, k in by_key if kind == t) for t in sm.OPTION_KINDS}
    strikes: list[float] = []
    out = []
    for leg in template["legs"]:
        rule, listed = leg["strike"], chain[leg["type"]]
        if not listed:
            return None, "NO_STRIKES_LISTED"
        if rule["rule"] == "ATM":
            index = listed.index(atm_from_strikes(spot, listed)) + int(rule.get("n", 0))
        elif rule["rule"] == "FROM_LEG":
            base = strikes[int(rule["leg"])]
            if base not in listed:
                return None, "STRIKE_NOT_LISTED"
            index = listed.index(base) + int(rule["n"])
        else:
            if vol is None:
                return None, "NO_MODELLED_IV"
            sigma = vol(spot) if callable(vol) else float(vol)
            years = _years(at, expiry, underlying)
            otm = [k for k in listed if (k > spot if leg["type"] == "CE" else k < spot)]
            if not otm:
                return None, "STRIKE_NOT_LISTED"
            target = float(rule["target"])
            pick = min(otm, key=lambda k: (abs(abs(sm.bsm_greeks(spot, k, years, sigma, rate, 0.0, leg["type"])["delta"]) - target), k))
            index = listed.index(pick)
        if not 0 <= index < len(listed):
            return None, "STRIKE_NOT_LISTED"
        strikes.append(listed[index])
        out.append(by_key[(leg["type"], listed[index])])
    return out, None


def price_leg(contract, path: list[Mark], real_bars: Callable | None, vol, rate: float, minutes: int) -> dict | None:
    """{"marks": [(open mid, close mid) per session of ``path``], "label": REAL / MODELLED}. REAL when the contract's
    stored candles hold a bar on every session of the path (its first bar's open, its last bar's close), else the
    backtest's modelled premium path (engine.premium_bars on the underlying's first and last bar of each session).
    None: no real candles and no modelled IV."""
    if real_bars is not None and not str(contract.tradingsymbol).endswith(MODEL_TAG):
        sessions: dict[date, list] = {}
        for b in real_bars(contract) or ():
            sessions.setdefault(b.session, []).append(b)
        if all(m.session in sessions for m in path):
            return {"label": REAL, "marks": [(min(sessions[m.session], key=lambda b: b.ts).open,
                                              max(sessions[m.session], key=lambda b: b.ts).close) for m in path]}
    if vol is None:
        return None
    from backtest.core.engine import premium_bars
    marks = []
    for m in path:
        pb = premium_bars([m.first, m.last], contract, vol, rate, minutes)
        marks.append((pb[0].open, pb[1].close))
    return {"label": MODEL, "marks": marks}


def measured_friction(model_name: str) -> tuple[Callable, int]:
    """(h(contract, premium, at, spot) -> half-spread fraction or None, slippage ticks) of one friction model of
    backtest.research.execution (the measured friction table through option_charges.friction_for)."""
    from backtest.research.execution import MODELS, half_spread
    from option_charges import friction_for, moneyness_band
    model = MODELS[model_name]

    def h(contract, premium: float, at, spot: float) -> float | None:
        cell = friction_for(contract.underlying, premium, at, moneyness_band(contract.option_type, contract.strike, spot))
        return half_spread(cell, model)
    return h, model.slip_ticks


def _fill(mid: float, side: str, h: float | None, ticks: float, tick: float) -> float | None:
    """The price a marketable order on ``side`` gets: BUY at the ask mid x (1 + h) + slippage, SELL at the bid
    mid x (1 - h) - slippage (never below 0). A zero premium: the bid is 0, the ask one tick."""
    if mid is None or not math.isfinite(mid):
        return None
    if mid <= 0:
        return tick if side == "BUY" else 0.0
    if h is None:
        return None
    return round(mid * (1 + h) + ticks * tick, 4) if side == "BUY" else round(max(mid * (1 - h) - ticks * tick, 0.0), 4)


def _flip(side: str) -> str:
    return "SELL" if side == "BUY" else "BUY"


def simulate_unit(template: dict, contracts: list, path: list[Mark], prices: list[dict], *, friction: Callable,
                  slip_ticks: int, costs: dict | None, lots: int) -> dict:
    """One unit from its entry (``path[0]``'s first bar) to its exit. Returns the trade with ``outcome`` (TARGET, STOP,
    TIME, EXPIRY, OPEN while the path ends first, DATA_UNAVAILABLE with ``reason``), legs at their fills, the payoff's
    max profit / max loss (strategy_math.payoff on the entry fills), ``charges`` per leg summed, ``net`` and
    ``return_on_max_risk`` = net / (max loss + charges)."""
    from option_charges import round_trip, schedule_for_trade
    specs, exits = template["legs"], template["exits"]
    entry = path[0]
    expiry = contracts[0].expiry
    base = {"entry_day": entry.session.isoformat(), "expiry": expiry.isoformat(),
            "price_label": MODEL if any(p["label"] == MODEL for p in prices) else REAL}
    ticks = [float(c.tick_size or 0.05) for c in contracts]   # Contract: None = the 0.05 fallback (T-876)
    fills = []
    for spec, c, p, tick in zip(specs, contracts, prices, ticks):
        mid = p["marks"][0][0]
        fill = _fill(mid, spec["side"], friction(c, mid, entry.first.ts, entry.first.open) if mid and mid > 0 else None,
                     slip_ticks, tick)
        if fill is None:
            return {**base, "outcome": UNAVAILABLE, "reason": "NO_MEASURED_SPREAD_AT_ENTRY"}
        fills.append(fill)
    legs = [sm.Leg(c.option_type, spec["side"], fill, int(c.lot_size), float(spec.get("lots", 1)) * lots, float(c.strike), c.expiry)
            for spec, c, fill in zip(specs, contracts, fills)]
    pay = sm.payoff(legs)
    max_profit, max_loss = pay.get("max_profit"), pay.get("max_loss")
    if not isinstance(max_loss, (int, float)):
        return {**base, "outcome": UNAVAILABLE, "reason": "UNBOUNDED_MAX_LOSS"}
    debit = max(pay["net_premium"], 0.0)
    target_base = max_profit if exits["target_of"] == "MAX_PROFIT" else debit
    target = None if not isinstance(target_base, (int, float)) or target_base <= 0 else float(exits["target_pct"]) / 100 * target_base
    stop = float(exits["stop_pct"]) / 100 * max_loss
    time_stop = exits.get("time_stop_sessions")
    held_past_bound = 0
    outcome, exit_at, exit_prices, gross, note, settled = OPEN, None, None, None, None, None
    for i, m in enumerate(path):
        if m.session == expiry:
            spot, source, note = settlement_spot(m, settlement_exchange(contracts[0]))
            gross = sm.value_at_expiry(legs, spot)
            exit_prices = [max(spot - c.strike, 0.0) if c.option_type == "CE" else max(c.strike - spot, 0.0) for c in contracts]
            outcome, exit_at, settled = EXPIRY, m, {"price": round(spot, 2), "source": source}
            break
        out = []
        for spec, c, p, tick in zip(specs, contracts, prices, ticks):
            mid = p["marks"][i][1]
            out.append(_fill(mid, _flip(spec["side"]), friction(c, mid, m.last.ts, m.last.close) if mid and mid > 0 else None,
                             slip_ticks, tick))
        if any(x is None for x in out):
            return {**base, "outcome": UNAVAILABLE, "reason": "NO_MEASURED_SPREAD_AT_EXIT", "session": m.session.isoformat()}
        value = sum(leg.signed_quantity * (x - leg.price) for leg, x in zip(legs, out))
        reason = (TARGET if target is not None and value >= target else STOP if value <= -stop
                  else TIME if time_stop is not None and i + 1 >= int(time_stop) else None)
        if reason is None:
            continue
        if value < -max_loss:   # liquidating would lose more than the payoff can: held to expiry instead (European, cash settled)
            held_past_bound += 1
            continue
        outcome, exit_at, exit_prices, gross = reason, m, out, value
        break
    result = {**base, "outcome": outcome, "net_premium": round(pay["net_premium"], 2),
              "max_profit": max_profit if isinstance(max_profit, str) else round(max_profit, 2), "max_loss": round(max_loss, 2),
              "breakevens": pay.get("breakevens"), "held_past_bound": held_past_bound,
              "legs": [{"tradingsymbol": c.tradingsymbol, "side": spec["side"], "type": c.option_type, "strike": float(c.strike),
                        "lot": int(c.lot_size), "lots": leg.lots, "entry": fill, "price_label": p["label"],
                        "catalogue": GRID if str(c.tradingsymbol).endswith(MODEL_TAG) else DATED}
                       for spec, c, leg, fill, p in zip(specs, contracts, legs, fills, prices)]}
    if outcome == OPEN:
        return result
    charges = 0.0
    for leg, c, x in zip(legs, contracts, exit_prices):
        buy, sell = (leg.price, x) if leg.side == "BUY" else (x, leg.price)
        sale_day = exit_at.session if leg.side == "BUY" else entry.session   # the STT is dated at the sale
        sched, _ = schedule_for_trade(costs, entry.session, sale_day)
        part = round_trip(buy, sell, leg.quantity, sched, getattr(c, "exchange", None), c.underlying)
        if part is None:
            return {**base, "outcome": UNAVAILABLE, "reason": "CHARGES_UNAVAILABLE"}
        charges += part
    for row, x in zip(result["legs"], exit_prices):
        row["exit"] = round(x, 4)
    net = gross - charges
    bound = max_loss + charges
    result.update({"exit_day": exit_at.session.isoformat(), "sessions_held": path.index(exit_at) + 1, "gross": round(gross, 2),
                   "charges": round(charges, 2), "net": round(net, 2), "max_loss_after_costs": round(bound, 2),
                   "return_on_max_risk": round(net / bound, 6) if bound > 0 else None})
    if note:
        result.update({"settlement": note + EXERCISE_NOTE, "settlement_price": settled["price"],
                       "settlement_source": settled["source"]})
    return result


def run_unit(template: dict, world, underlying: str, side: int, entry_day: date, unit_cfg: dict, friction: Callable,
             slip_ticks: int) -> dict:
    """One unit of ``template`` entered at ``entry_day``'s first bar: legs from that day's catalogue only, priced,
    simulated. ``world`` supplies the data (catalogue, path, vol, real_bars, rate, minutes, costs)."""
    path = world.path(underlying, entry_day)
    head = {"underlying": underlying, "side": side_word(side), "entry_day": entry_day.isoformat()}
    if not path or path[0].session != entry_day:
        return {**head, "outcome": NOT_EVALUATED, "reason": "NO_UNDERLYING_BARS"}
    vol = world.vol(underlying, entry_day)
    at, spot = path[0].first.ts, float(path[0].first.open)
    contracts, why = choose_legs(template, world.catalogue(underlying, entry_day), underlying, entry_day, at, spot, vol,
                                 world.rate, int(unit_cfg["min_days_to_expiry"]))
    if contracts is None:
        return {**head, "outcome": NOT_EVALUATED, "reason": why}
    expiry = contracts[0].expiry
    path = [m for m in path if m.session <= expiry]
    prices = [price_leg(c, path, world.real_bars, vol, world.rate, world.minutes) for c in contracts]
    if any(p is None for p in prices):
        return {**head, "outcome": UNAVAILABLE, "reason": "NO_PRICES"}
    unit = simulate_unit(template, contracts, path, prices, friction=friction, slip_ticks=slip_ticks, costs=world.costs,
                         lots=int(unit_cfg.get("lots", 1)))
    return {**head, **unit}


# ── statistics ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _var(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def summarise(units: list[dict]) -> dict:
    """Per template row: n, max loss (after costs), return on max risk, win rate, expectancy (rupees) with a 95 %
    session-bootstrap interval of the return on max risk, max drawdown of one unit at a time, the share of units REAL
    vs MODELLED and the coverage of the contracts used (distinct, from the dated catalogue vs the modelled grid)."""
    from strategy_lab.stats import bootstrap_ci
    closed = sorted((u for u in units if u.get("outcome") in CLOSED), key=lambda u: u["entry_day"])
    counts: dict[str, int] = {}
    for u in units:
        key = u.get("outcome") if u.get("outcome") in CLOSED + (OPEN,) else f"{u.get('outcome')}:{u.get('reason')}"
        counts[key] = counts.get(key, 0) + 1
    out: dict[str, Any] = {"n": len(closed), "outcomes": dict(sorted(counts.items()))}
    if not closed:
        return out
    nets = [u["net"] for u in closed]
    romr = [u["return_on_max_risk"] for u in closed if u.get("return_on_max_risk") is not None]
    lo, hi = bootstrap_ci([SimpleNamespace(session=u["entry_day"], r=u["return_on_max_risk"]) for u in closed
                           if u.get("return_on_max_risk") is not None])
    peak = cum = dd = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    legs = [leg for u in closed for leg in u["legs"]]
    real = sum(1 for u in closed if u["price_label"] == REAL)
    out.update({"max_loss_after_costs": round(max(u["max_loss_after_costs"] for u in closed), 2),
                "mean_max_loss_after_costs": round(_mean([u["max_loss_after_costs"] for u in closed]), 2),
                "return_on_max_risk": round(_mean(romr), 6) if romr else None, "return_on_max_risk_ci95": [lo, hi],
                "win_rate": round(sum(1 for x in nets if x > 0) / len(nets), 4),
                "expectancy_rupees": round(_mean(nets), 2), "total_rupees": round(sum(nets), 2),
                "max_drawdown_rupees": round(dd, 2), "held_past_bound": sum(u.get("held_past_bound", 0) for u in closed),
                "real_share": round(real / len(closed), 4), "modelled_share": round(1 - real / len(closed), 4),
                "settled": {s: sum(1 for u in closed if u.get("settlement_source") == s) for s in (CLOSE, STAND_IN)},
                "coverage": {"contracts_used": len({leg["tradingsymbol"] for leg in legs}),
                             "legs_real": sum(1 for leg in legs if leg["price_label"] == REAL), "legs": len(legs),
                             "from_dated_catalogue": sum(1 for leg in legs if leg["catalogue"] == DATED),
                             "from_modelled_grid": sum(1 for leg in legs if leg["catalogue"] == GRID)}})
    return out


def incremental(signal: list[dict], control: list[dict]) -> dict | None:
    """The signal's mean return on max risk minus its matched control's, with a Welch 95 % interval (normal
    approximation). None when either side has fewer than 2 closed units."""
    a = [u["return_on_max_risk"] for u in signal if u.get("outcome") in CLOSED and u.get("return_on_max_risk") is not None]
    b = [u["return_on_max_risk"] for u in control if u.get("outcome") in CLOSED and u.get("return_on_max_risk") is not None]
    if len(a) < 2 or len(b) < 2:
        return None
    diff = _mean(a) - _mean(b)
    se = math.sqrt(_var(a) / len(a) + _var(b) / len(b))
    return {"mean": round(diff, 6), "ci95": [round(diff - 1.96 * se, 6), round(diff + 1.96 * se, 6)], "n_signal": len(a),
            "n_control": len(b), "basis": "signal minus matched control, mean return on max risk; Welch, normal approximation"}


def layer_of(units: list[dict]) -> str:
    """REAL_OPTION only when every closed unit is REAL on every leg; anything MODELLED is the MODELLED layer."""
    closed = [u for u in units if u.get("outcome") in CLOSED]
    return REAL_OPTION if closed and all(u["price_label"] == REAL for u in closed) else MODELLED


def certification(layer: str) -> dict:
    """A research row is NOT CERTIFIED; MODELLED evidence is screen-only (gate_rules.screen_only, T-497) and never
    certifiable. A REAL_OPTION row may at most be proposed to the owner (``proposals``); certification and approval stay
    the owner's."""
    if screen_only(layer):
        return {"status": SCREEN_ONLY, "certifiable": False, "reason": "MODELLED premiums are never certified (T-497)"}
    return {"status": STATUS, "certifiable": False, "reason": "research row: certification needs the owner's approval"}


def proposals(results: list[dict], min_units: int) -> list[str]:
    """Rows that may be proposed to the owner: REAL_OPTION layer (never MODELLED), at least ``min_units`` closed units
    in each split and a confirmation incremental interval above 0. A proposal is never a certification."""
    out = []
    for r in results:
        if screen_only(r["layer"]):
            continue
        splits = r["splits"]
        if all(splits[s]["signal"]["n"] >= min_units for s in SPLITS) and \
                (splits["confirmation"].get("incremental") or {}).get("ci95", [0])[0] > 0:
            out.append(r["name"])
    return out


# ── the research rows ──────────────────────────────────────────────────────────────────────────────────────────────
def split_of(day: str, windows: dict) -> str | None:
    for name, window in SPLITS.items():
        if day in windows[window]:
            return name
    return None


def control_days(row: str, underlying: str, entry_day: str, pool: list[str], draws: int, seed) -> list[str]:
    """``draws`` sessions of ``pool`` (the same split's sessions without any of the row's signal days), seeded per
    row, underlying and entry day so a control is reproducible."""
    if not pool:
        return []
    rng = random.Random(f"{seed}|{row}|{underlying}|{entry_day}")
    return sorted(rng.sample(pool, min(draws, len(pool))))


def research(cfg: dict, signals: dict[str, list[dict]], world, windows: dict) -> dict:
    """Every registered row and its control. ``signals``: {signal row: [{"underlying", "side", "entry_day"}]} (the
    library row's primary-reading events on development bars); ``windows``: the research windows (``selection`` /
    ``oos`` sets of ISO days, inside development). An entry outside both windows is not run (counted)."""
    friction, slip = (world.friction if getattr(world, "friction", None) else measured_friction(cfg["unit"]["friction_model"]))
    draws, seed = int(cfg["control"]["draws_per_unit"]), cfg["control"]["seed"]
    memo: dict = {}

    def unit(template: str, underlying: str, side: int, day: str) -> dict:
        key = (template, underlying, side, day)
        if key not in memo:
            memo[key] = run_unit(cfg["templates"][template], world, underlying, side, date.fromisoformat(day), cfg["unit"],
                                 friction, slip)
        return memo[key]

    results = []
    for row in registered_rows(cfg):
        template = cfg["templates"][row["template"]]
        wanted = DIRECTIONS[template["direction"]]
        events = [e for e in signals.get(row["signal"]) or () if side_word(e["side"]) in wanted
                  and e["underlying"] in cfg["unit"]["underlyings"]]
        taken = {(e["underlying"], e["entry_day"]) for e in signals.get(row["signal"]) or ()}
        splits: dict[str, dict] = {}
        all_units: list[dict] = []
        for split, window in SPLITS.items():
            sig, ctl = [], []
            for e in events:
                if split_of(e["entry_day"], windows) != split:
                    continue
                sig.append({**unit(row["template"], e["underlying"], e["side"], e["entry_day"]), "split": split})
                pool = [d for d in sorted(world.sessions(e["underlying"])) if d in windows[window] and (e["underlying"], d) not in taken]
                for d in control_days(row["name"], e["underlying"], e["entry_day"], pool, draws, seed):
                    ctl.append({**unit(row["template"], e["underlying"], e["side"], d), "split": split, "control_for": e["entry_day"]})
            splits[split] = {"signal": summarise(sig), "control": summarise(ctl), "incremental": incremental(sig, ctl)}
            all_units += sig
        outside = sum(1 for e in events if split_of(e["entry_day"], windows) is None)
        layer = layer_of(all_units)
        results.append({**row, "direction": template["direction"], "legs": template["legs"], "exits": template["exits"],
                        "layer": layer, **certification(layer), "screen_only": screen_only(layer), "splits": splits,
                        "signals": len(events), "signals_outside_windows": outside,
                        "control_units": sum(splits[s]["control"]["n"] for s in SPLITS),
                        "real_only": summarise([u for u in all_units if u.get("price_label") == REAL])})
    return {"label": LABEL, "ticket": TICKET, "rows": results, "controls": [r["control"] for r in results],
            "proposals": proposals(results, int(cfg["proposal"]["min_units"]))}


def trial_rows(cfg: dict, research_version: str, evaluated_at: str) -> list[dict]:
    """One try per research row per version (backtest.trial_ledger, study key ticket / study / layer / variant /
    version: a re-run of the same version adds none). Controls are no tries (T-3256)."""
    from backtest import trial_ledger
    rows = []
    for row in registered_rows(cfg):
        rows += trial_ledger.study_rows_for(TICKET, f"backtest.core.multileg:{row['name']}", [TRIAL_LAYER], evaluated_at,
                                            research_version, row["name"], [row["template"]])
    return [{**r, "source": TRIAL_SOURCE} for r in rows]
