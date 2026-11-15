"""The one multi-leg strike chooser (T-3529 research, T-3612 live Strategy ideas): a template's legs (side, type, lots,
strike rule) picked from ONE listed catalogue. The backtest research (backtest.core.multileg) and the Desk's Strategy
ideas (ideas.ideas.strategy_ideas) both call ``choose_legs``, so a researched template and a proposed one choose their
strikes the same way. Templates: config/multileg_research.yaml ``templates`` (UNCALIBRATED house choices).

Strike rules: {rule: ATM, n: k} the listed strike closest to the spot, then k listed strikes higher (k < 0: lower);
{rule: DELTA, target: d} the out-of-the-money listed strike whose modelled |delta| (strategy_math.bsm_greeks) is closest
to d; {rule: FROM_LEG, leg: i, n: k} k listed strikes from leg i's strike. Pure: no I/O, no clock but ``at``.
Decision support only: nothing here orders anything.
"""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from shared.contracts.strikes import atm_from_strikes


def years_to_expiry(at: datetime, expiry: date, underlying: str) -> float:
    """Calendar years from ``at`` to the expiry instant (shared.session.option_expiry_at: the index or the stock
    option one of ``underlying``, T-3597)."""
    return max((shared.session.option_expiry_at(expiry, index=is_index(underlying)) - at).total_seconds()
               / (365 * 86400), 1e-6)


def choose_legs(template: dict, catalogue: list, underlying: str, session: date, at: datetime, spot: float, vol,
                rate: float, min_days: int) -> tuple[list | None, str | None]:
    """(the contracts of the template's legs, None) or (None, reason), chosen ONLY from ``catalogue`` (the entry
    session's list): the nearest expiry at least ``min_days`` calendar days after ``session``, then each leg's strike
    rule on that expiry's listed strikes of its type. ``vol``: the session's IV (a number or a callable of the spot),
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
            years = years_to_expiry(at, expiry, underlying)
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
