"""Option contract choice, expiry helpers and premium levels (the options alert lane, the signal gateway, personal
levels and the paper trials)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

import shared.session
from shared.contracts.option_facts import bs_delta, bs_price, implied_vol   # T-2788: the one Black-Scholes copy
from shared.contracts.option_contract import Contract


# T-875: premiums are rounded to the exchange tick, never to a "published premium" ladder. NSE options trade in Rs 0.05
# ticks (index options; stock options on underlyings at Rs 250 or above) or Rs 0.01 (stock options below Rs 250 since 3 Nov
# 2025): NSE circular FAOP70382 (https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf) and the contract
# specifications (https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications), read
# 16 Oct 2026. Every multiple of 0.05 is a valid price under both; the per-contract tick from the instrument master wins.
OPTION_TICK_FALLBACK = 0.05   # used only when a contract carries no tick_size


def round_premium(value: float, *, round_down: bool = False, tick: float | None = None) -> float:
    """T-875: a premium on the exchange tick (Rs 0.05, OPTION_TICK_FALLBACK); a stop rounds down so it
    is never tightened (was a 0.05 / 0.5 / 1 'published premium' ladder). T-876: ``tick`` = the contract's own Kite
    tick_size when known; 0.05 is the fallback."""
    step = tick if tick and tick > 0 else OPTION_TICK_FALLBACK
    return round(math.floor(value / step + (1e-9 if round_down else 0.5)) * step, 2)


# T-1592 / T-1610: the E-4 window of a physically settled stock option. NSE Clearing circular 009/2020
# (NCL/CMPT/43262, 17 Jan 2020, https://nsearchives.nseindia.com/content/circulars/CMPT43262.pdf, retrieved
# 29 Oct 2026) levies delivery margins from Expiry-4 EOD (10 %, rising to 70 % at E-1) on potential ITM long options;
# Zerodha physical-settlement policy (retrieved 29 Oct 2026,
# https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement)
# charges it at the start of each day from E-4 on an ITM long (25 % of contract value on E-1) and blocks fresh OTM buys on
# E-1 and expiry day.
EXPIRY_WEEK_SESSIONS = 4


def expiry_week_notice(sessions_left: int) -> str:
    return (f"Expiry week: {sessions_left} trading sessions to expiry (E-{sessions_left}). Exit the same day: an "
            "in-the-money position carried overnight needs physical-delivery margin from the next morning (25 % of "
            "the contract value from E-1 at Zerodha), and fresh out-of-the-money buys are blocked on E-1 and expiry "
            "day. Premium moves and time decay are faster this close to expiry.")


def sessions_to_expiry(session: date, expiry: date) -> int:
    """NSE trading sessions from ``session`` to ``expiry`` (entry day not counted, expiry day counted, exchange holidays
    excluded): shared.session.trading_sessions_to_expiry on the configured calendar."""
    return shared.session.trading_sessions_to_expiry(session, expiry, holidays=shared.session.load().holidays)


def session_eligible(contracts: list[Contract], side: str, session: date, minimum: int) -> list[Contract]:
    """The ONE expiry floor of every option chooser (T-1610): staged stock and index cards (staged.expiry_eligible) and
    the intraday option family (choose_contract, which also serves the watchlist scan, the signal router and the
    backtest / replay through simulate_options). Contracts of ``side`` with at least ``minimum`` NSE trading sessions
    to expiry (``sessions_to_expiry``)."""
    left = {expiry: sessions_to_expiry(session, expiry)
            for expiry in {c.expiry for c in contracts if c.option_type == side and c.expiry >= session}}
    return [c for c in contracts if c.option_type == side and left.get(c.expiry, -1) >= minimum]


def same_day_exit_due(session: date, expiry: date) -> bool:
    """T-1610: an intraday-family idea open on ``session`` exits at that session's F&O close instead of being carried:
    True inside the expiry week, the E-4 window (``EXPIRY_WEEK_SESSIONS``, the same window as the staged cards'
    expiry-week line), where a carried ITM position pays delivery margin and the margin climbs to 25 % of the contract
    value on E-1. An E-5 idea may still be carried one night and exits at the E-4 close (the E-4 charge is 10 % of
    VaR+ELM: small, T-1592 section 5). Replaces options.exit_days_before_expiry (7 calendar days), which closed a
    current-month idea opened inside the window at the latest bar, i.e. at once in a live pass. The 19 Oct 2026 replay
    (E-5 exit tried first) lowered 10 E-5 ideas' paper net from Rs +2,631 to Rs -5,885 (docs/reviews/2026-10/
    t1592-expiry-week-contract.md section 9), so the window stays E-4."""
    return sessions_to_expiry(session, expiry) <= EXPIRY_WEEK_SESSIONS


def choose_contract(contracts: list[Contract], spot: float, side: str, session: date, params: dict) -> Contract | None:
    """Nearest expiry with at least ``options.min_sessions_to_expiry`` NSE trading sessions left (T-1610: was
    ``min_days_to_expiry`` 7 calendar days, which skipped the current month for the whole roll week); first
    out-of-the-money strike on the idea's side. A missing key fails (no code default). = choose_contract_detailed with
    the baseline rule (one chooser)."""
    return choose_contract_detailed(contracts, spot, side, session, params)[0]


BASELINE_CONTRACT_RULE = {"expiry": "nearest", "strike": "first_otm"}   # the lane's live rule (MM-MVP-016 baseline)
EXPIRY_RULES = ("nearest", "next")
STRIKE_RULES = ("first_otm", "atm", "otm", "itm", "delta")
ALTERNATIVES_SHOWN = 3   # rejected strikes recorded on each side of the chosen one (a record size, not a trading value)


def _strike_order(chain: list[Contract], spot: float, side: str) -> tuple[list[Contract], list[Contract]]:
    """(out-of-the-money strikes nearest first, in-the-money strikes nearest first) of one expiry's ``side``."""
    if side == "PE":
        otm = sorted((c for c in chain if c.strike < spot), key=lambda c: -c.strike)
        itm = sorted((c for c in chain if c.strike >= spot), key=lambda c: c.strike)
    else:
        otm = sorted((c for c in chain if c.strike > spot), key=lambda c: c.strike)
        itm = sorted((c for c in chain if c.strike <= spot), key=lambda c: -c.strike)
    return otm, itm


def choose_contract_detailed(contracts: list[Contract], spot: float, side: str, session: date, params: dict,
                             rule: dict | None = None, implied_vol: float | None = None,
                             at: datetime | None = None) -> tuple[Contract | None, dict]:
    """MM-MVP-016 (owner 11 Nov 2026): the contract a rule picks and the record of the choice (the chosen contract and
    the rejected alternatives, each with why). ``rule`` (None = BASELINE_CONTRACT_RULE, the live lane's: nearest
    eligible expiry, first out-of-the-money strike):

    * ``expiry``: ``nearest`` or ``next`` eligible expiry (at least ``min_sessions_to_expiry`` NSE sessions left; the
      rule's own value, else ``options.min_sessions_to_expiry``);
    * ``strike``: ``first_otm`` (baseline), ``atm`` (the strike nearest the spot), ``otm`` / ``itm`` (``steps`` strikes
      away from the money, 1 = the first), or ``delta`` (RESEARCH option: the strike whose Black-Scholes delta at
      ``implied_vol`` is nearest ``target_delta``; without an implied volatility and a time no contract is chosen and
      the record says why).
    Pure: nothing read but the arguments."""
    rule = dict(BASELINE_CONTRACT_RULE if rule is None else rule)
    minimum = int(rule.get("min_sessions_to_expiry", params["options"]["min_sessions_to_expiry"]))
    record: dict = {"rule": rule, "spot": spot, "side": side, "min_sessions_to_expiry": minimum, "chosen": None,
                    "rejected": [], "why": None}
    eligible = session_eligible(contracts, side, session, minimum)
    gone = sorted({c.expiry for c in contracts if c.option_type == side and c.expiry < session})
    record["rejected"] += [{"expiry": e.isoformat(), "why": "expired"} for e in gone[-ALTERNATIVES_SHOWN:]]
    near = sorted({c.expiry for c in contracts if c.option_type == side and c.expiry >= session} - {c.expiry for c in eligible})
    record["rejected"] += [{"expiry": e.isoformat(), "why": f"fewer than {minimum} NSE sessions to expiry"} for e in near]
    expiries = sorted({c.expiry for c in eligible})
    pick = 1 if rule.get("expiry") == "next" else 0
    if len(expiries) <= pick:
        record["why"] = "no listed expiry with enough sessions left" if not expiries else "no next expiry listed"
        return None, record
    expiry = expiries[pick]
    record["rejected"] += [{"expiry": e.isoformat(), "why": f"rule picks the {rule.get('expiry', 'nearest')} expiry"}
                           for e in expiries if e != expiry][:ALTERNATIVES_SHOWN]
    chain = [c for c in eligible if c.expiry == expiry]
    otm, itm = _strike_order(chain, spot, side)
    mode = rule.get("strike", "first_otm")
    steps = max(1, int(rule.get("steps", 1)))
    chosen: Contract | None = None
    if mode == "first_otm":
        chosen = otm[0] if otm else None
    elif mode == "otm":
        chosen = otm[steps - 1] if len(otm) >= steps else None
    elif mode == "itm":
        chosen = itm[steps - 1] if len(itm) >= steps else None
    elif mode == "atm":
        chosen = min(chain, key=lambda c: (abs(c.strike - spot), c.strike)) if chain else None
    elif mode == "delta":
        if implied_vol is None or implied_vol <= 0 or at is None:
            record["why"] = "delta strike choice is a research option: it needs an implied volatility and a time"
            return None, record
        years = (chain[0].expiry_at() - at).total_seconds() / (365 * 86400)
        if years <= 0:
            record["why"] = "the expiry has passed"
            return None, record
        rate = params["options"]["risk_free_rate"]
        target = abs(float(rule["target_delta"]))
        chosen = min(chain, key=lambda c: (abs(abs(bs_delta(spot, c.strike, years, implied_vol, rate, side)) - target),
                                           c.strike)) if chain else None
    if chosen is None:
        record["why"] = f"no {mode.replace('_', ' ')} strike listed for {expiry.isoformat()}"
        return None, record
    record["chosen"] = {"tradingsymbol": chosen.tradingsymbol, "expiry": chosen.expiry.isoformat(),
                        "strike": chosen.strike, "option_type": chosen.option_type}
    ladder = sorted(chain, key=lambda c: c.strike)
    at_index = ladder.index(chosen)
    for c in ladder[max(0, at_index - ALTERNATIVES_SHOWN):at_index + ALTERNATIVES_SHOWN + 1]:
        if c is chosen:
            continue
        money = "out of the money" if c in otm else "in the money"
        record["rejected"].append({"tradingsymbol": c.tradingsymbol, "strike": c.strike,
                                   "why": f"{money}; the rule picks {mode.replace('_', ' ')}"
                                          + (f" {steps}" if mode in ("otm", "itm") else "")})
    return chosen, record


@dataclass(frozen=True)
class OptionLevels:
    entry: float
    stop: float
    targets: tuple[float, ...]
    implied_vol: float
    delta: float
    potential_return_pct: float
    # Committee review 17 Nov 2026 P0 (12 Nov replay: PAGEIND NOV PE entry 999.85, structural stop 280.05, 72 % of the
    # premium at risk): when the underlying invalidation maps to a stop further below entry than ``options.max_risk_pct``,
    # ``stop`` is the capped plan stop and the structural stop is kept here; None when the structural stop is the plan.
    structural_stop: float | None = None

    @property
    def stop_note(self) -> str | None:
        """The card's plain line when the plan stop is the capped one, else None."""
        if self.structural_stop is None:
            return None
        share = (self.entry - self.structural_stop) / self.entry * 100
        plan = (self.entry - self.stop) / self.entry * 100
        return (f"The chart stop ({self.structural_stop:g}) would risk {share:.0f}% of the premium: the plan stop is "
                f"{self.stop:g}, capped at {plan:.0f}% of the premium; risk and targets use the plan stop")


def max_risk_stop(entry: float, tick: float | None, opts: dict) -> float | None:
    """The furthest stop below entry that risks at most ``options.max_risk_pct`` of the premium, rounded UP to the tick
    so the plan's risk is never more than the cap. None when the block names no cap (a hand-built params dict)."""
    cap = opts.get("max_risk_pct")
    if cap is None:
        return None
    step = tick if tick and tick > 0 else OPTION_TICK_FALLBACK
    return round(math.ceil(entry * (1 - float(cap) / 100) / step - 1e-9) * step, 2)


def r_targets(entry: float, stop: float, tick: float | None, opts: dict) -> tuple[float, ...]:
    """Targets of the intraday option rule: ``options.targets_r`` multiples of the premium risk (entry - stop)."""
    return tuple(round_premium(entry + k * (entry - stop), tick=tick) for k in opts["targets_r"])


def premium_floor_levels(entry: float, contract: Contract, params: dict,
                         nearer: float | None = None) -> tuple[float, tuple[float, ...]] | None:
    """T-2003: same-day premium levels of the intraday option rule (``options`` block): the stop never further than the
    rule's premium floor ``options.min_risk_pct`` below entry (a ``nearer`` stop below entry, e.g. the staged one, is
    kept), targets ``options.targets_r`` x R. The levels ``premium_levels`` gives when the underlying invalidation is
    nearer than that floor; used for a contract inside the staged expiry floor, where the staged 2-session ATR move
    priced one session before expiry put the stop 42 % below entry. None when the stop is not below entry."""
    opts = params["options"]
    stop = round_premium(entry * (1 - opts["min_risk_pct"] / 100), round_down=True, tick=contract.tick_size)
    if nearer is not None and stop < nearer < entry:
        stop = nearer
    if stop <= 0 or stop >= entry:
        return None
    return stop, r_targets(entry, stop, contract.tick_size, opts)


def premium_at(level: float, contract: Contract, at: datetime, vol: float, params: dict) -> float | None:
    """T-3144: the premium when the underlying is at ``level``, at the entry's implied volatility: the same mapping as the stop
    in ``premium_levels``. Rounded to the contract's tick."""
    years = (contract.expiry_at() - at).total_seconds() / (365 * 86400)
    if years <= 0 or vol <= 0:
        return None
    return round_premium(bs_price(level, contract.strike, years, vol, params["options"]["risk_free_rate"], contract.option_type),
                         tick=contract.tick_size)


def premium_levels(entry: float, spot: float, invalidation: float, contract: Contract, at: datetime,
                   params: dict, far_backstop: bool = False) -> OptionLevels | None:
    """Map the underlying invalidation to a premium stop with the entry's implied volatility; targets are R multiples.
    A mapped stop further than ``options.max_risk_pct`` below entry is kept as ``structural_stop`` and the plan stop (the
    one risk, R:R and targets use) is the capped one; the card says so (``OptionLevels.stop_note``).
    T-3199 / T-3286: ``far_backstop``: a row tested with no stop (its 20 ATR is only a far backstop, set by its My strategies row; the caller
    passes it) gets the rule's premium floor as its stop (never a refusal, never the one-tick stop T-3199 gave, whose 1 R target doubled the entry)."""
    opts = params["options"]
    expiry_close = contract.expiry_at()     # T-360 / T-3595: the schedule's index or stock option instant
    years = (expiry_close - at).total_seconds() / (365 * 86400)
    rate = opts["risk_free_rate"]
    vol = implied_vol(entry, spot, contract.strike, years, rate, contract.option_type)
    if vol is None:
        return None
    tick = contract.tick_size   # T-876: the contract's own tick; round_premium falls back to 0.05 when unknown
    structural = None
    if far_backstop:
        # T-3286 (owner 9 Nov 2026: "TATAPOWER 360 CE · entry 9.6 · stop 0.05 · T1 19.15"): a 20 ATR backstop maps to a premium
        # that rounds to nothing, and T-3199 then put the stop one tick above zero, so T1 (1 R) sat at about twice the entry.
        # The card's premium stop is the rule's noise floor (min_risk_pct below entry, premium_floor_levels) and the targets are
        # R multiples of that; the row's hold (its plan exit) is unchanged.
        floor = premium_floor_levels(entry, contract, params)
        if floor is None:
            return None
        stop, targets = floor
    else:
        mapped = bs_price(invalidation, contract.strike, years, vol, rate, contract.option_type)
        stop = round_premium(min(mapped, entry * (1 - opts["min_risk_pct"] / 100)), round_down=True, tick=tick)
        if stop <= 0 or stop >= entry:
            return None
        cap = max_risk_stop(entry, tick, opts)
        if cap is not None and stop < cap < entry:   # the structural stop risks more than the cap: the plan stop is the capped one, said
            structural, stop = stop, cap
        targets = r_targets(entry, stop, tick, opts)
    return OptionLevels(round(entry, 2), stop, targets, round(vol, 4),
                        round(bs_delta(spot, contract.strike, years, vol, rate, contract.option_type), 3),
                        round((targets[-1] - entry) / entry * 100, 1), structural)
