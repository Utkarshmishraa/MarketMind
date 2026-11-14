"""Equity-derivative expiry and settlement facts of one option position (T-3526, multi-leg platform Phase 1).

INFORMATION ONLY: nothing here gates, sizes, approves or places anything. Pure functions over the dated facts of
config/derivatives_settlement.yaml (exchange / SEBI / broker rules, primary sources on the settings registry rows
rules.fo_*), STT on exercise from costs.yaml (option_charges.schedule_for, dated) and the one session calendar
(shared.session: trading sessions to expiry, the E-n count; holiday-shifted scheduled expiry days).

Segment rule: an index option (shared.contracts.kite_names.is_index) is cash settled and never gets the stock-option
treatment (no delivery value, no delivery-margin window, no fresh-OTM block). A stock option settles by delivery.
A rule is applied only on days on or after its effective_from; before it the answer is UNKNOWN, never today's rule.

The long / short side comes from the position's fills (shared.contracts.option_side), never from CE / PE. CE / PE is
used here only for moneyness and for which way delivery goes.
"""
from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path
from typing import Any

import yaml

import option_charges
import shared.session
from config_cache import load_yaml
from shared.contracts.kite_names import is_index

FACTS_PATH = Path(__file__).resolve().parents[2] / "config" / "derivatives_settlement.yaml"
WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
UNKNOWN = "UNKNOWN"


def load_facts(path: Path | None = None) -> dict:
    """config/derivatives_settlement.yaml as a mapping; {} when missing or unreadable (every answer is then UNKNOWN)."""
    try:
        data = load_yaml(path or FACTS_PATH)
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _day(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def row_on(rows: Any, day: date) -> dict | None:
    """The dated row in force on ``day``: the latest ``effective_from`` on or before it; None before the first row."""
    best, best_from = None, None
    for row in rows if isinstance(rows, list) else ():
        start = _day((row or {}).get("effective_from"))
        if start is not None and start <= day and (best_from is None or start > best_from):
            best, best_from = row, start
    return best


def option_kind(underlying: str | None) -> str:
    """INDEX_OPTION or STOCK_OPTION by the underlying's name (the one index list, kite_names)."""
    return "INDEX_OPTION" if is_index(underlying) else "STOCK_OPTION"


def settlement(underlying: str | None, day: date, facts: dict | None = None) -> str:
    """PHYSICAL, CASH or UNKNOWN (no rule in force on ``day``)."""
    row = row_on((facts if facts is not None else load_facts()).get("physical_settlement"), day)
    if row is None:
        return UNKNOWN
    key = "index_derivatives" if is_index(underlying) else "stock_derivatives"
    return str(row.get(key) or UNKNOWN)


INDEX_CLOSE = "INDEX_CLOSE"


def index_final_settlement(day: date, exchange: str = "NSE", facts: dict | None = None) -> str:
    """T-3550: the basis of the final settlement price of an index derivative expiring on ``day``: INDEX_CLOSE (the
    underlying index's closing value of that day), INDEX_FROM_CONSTITUENT_VWAP_LAST_30_MIN_CTS (from 7 Dec 2026) or
    UNKNOWN (no dated rule of ``exchange`` in force on ``day``)."""
    rows = ((facts if facts is not None else load_facts()).get("index_final_settlement") or {}).get(str(exchange).upper())
    row = row_on(rows, day)
    return str((row or {}).get("basis") or UNKNOWN)


def moneyness(option_type: str | None, strike: float | None, spot: float | None,
              strike_step: float | None = None) -> dict | None:
    """{state ITM | ATM | OTM, in_the_money, intrinsic per unit}. ATM = the strike nearest the spot (within half a
    strike step), and only when ``strike_step`` is known; ``in_the_money`` is the exact exercise test (intrinsic > 0),
    which is what delivery and exercise STT follow. None when a figure is missing."""
    kind = str(option_type or "").upper()
    if kind not in ("CE", "PE") or not isinstance(strike, (int, float)) or not isinstance(spot, (int, float)) or spot <= 0:
        return None
    intrinsic = max(0.0, spot - strike) if kind == "CE" else max(0.0, strike - spot)
    if strike_step and abs(spot - strike) <= strike_step / 2:
        state = "ATM"
    else:
        state = "ITM" if intrinsic > 0 else "OTM"
    return {"state": state, "in_the_money": intrinsic > 0, "intrinsic": round(intrinsic, 4)}


def scheduled_monthly_expiry(exchange: str, product: str, year: int, month: int, facts: dict | None = None,
                             closed=None, schedule=None) -> date | None:
    """The exchange's scheduled monthly expiry (``product`` index_monthly | stock_monthly) of ``year``-``month``: the
    last <weekday> of the month by the rule in force on that day, moved to the previous regular session on a holiday
    (shared.session.expiry_day). None when no rule is known. A held contract's expiry stays its Kite contract fact."""
    rows = ((facts if facts is not None else load_facts()).get("expiry_days") or {}).get(str(exchange).upper())
    last_day = date(year, month, calendar.monthrange(year, month)[1])
    for _ in range(2):   # the rule in force on the candidate day decides its weekday
        row = row_on(rows, last_day)
        rule = str((row or {}).get(product) or "")
        if not rule.startswith("LAST_") or rule[5:] not in WEEKDAYS:
            return None
        weekday = WEEKDAYS.index(rule[5:])
        candidate = last_day.replace(day=last_day.day - (last_day.weekday() - weekday) % 7)
        if row_on(rows, candidate) is row:
            return shared.session.expiry_day(candidate, closed, schedule)
        last_day = candidate
    return None


def _delivery_direction(option_type: str, side: str) -> str:
    """TAKE (receive shares, pay the strike) or GIVE (deliver shares, receive the strike) if exercised / assigned."""
    long_call_or_short_put = (option_type == "CE") == (side == "LONG")
    return "TAKE" if long_call_or_short_put else "GIVE"


def _pct_for(rows: Any, sessions_left: int) -> dict | None:
    for row in rows if isinstance(rows, list) else ():
        if (row or {}).get("sessions_left") == sessions_left:
            return dict(row)
    return None


def delivery_window(*, day: date, expiry: date, underlying: str | None, option_type: str | None, side: str | None,
                    in_the_money: bool | None, facts: dict | None = None, closed=None, schedule=None) -> dict:
    """Whether a stock option position is inside the delivery-margin window on ``day`` and what applies there.
    {applies, inside, sessions_left, exchange_pct, broker, fresh_otm_long_blocked, reason}. An index option, an
    expired contract or a day with no rule in force: applies False / None with the reason (never stock treatment)."""
    facts = facts if facts is not None else load_facts()
    if is_index(underlying):
        return {"applies": False, "inside": False, "reason": "index option: cash settled, no delivery"}
    if expiry < day:
        return {"applies": False, "inside": False, "reason": "contract expired"}
    row = row_on(facts.get("physical_settlement"), day)
    if row is None or row.get("stock_derivatives") != "PHYSICAL":
        return {"applies": None, "inside": None, "reason": "no physical-settlement rule known on this day"}
    sessions_left = shared.session.trading_sessions_to_expiry(day, expiry, schedule, closed)
    window = int(row.get("window_sessions") or 0)
    inside = sessions_left <= window
    out: dict[str, Any] = {"applies": True, "inside": inside, "sessions_left": sessions_left,
                           "window_sessions": window, "basis": shared.session.SESSIONS_TO_EXPIRY_BASIS,
                           "exchange_pct": None, "broker": None, "fresh_otm_long_blocked": False,
                           "reason": (f"E-{sessions_left}: inside the {window}-session delivery-margin window" if inside
                                      else f"{sessions_left} sessions to expiry: before the delivery-margin window")}
    if not inside:
        return out
    hit = _pct_for(row.get("exchange_pct_of_delivery_margin"), sessions_left)
    out["exchange_pct"] = None if hit is None else hit.get("pct")
    broker = row_on(facts.get("broker_delivery_margin"), day)
    kind = str(option_type or "").upper()
    if broker is not None and side in ("LONG", "SHORT"):
        if side == "LONG" and in_the_money:
            out["broker"] = _pct_for(broker.get("long_itm"), sessions_left)
        elif side == "LONG" and in_the_money is False and sessions_left == 0:
            out["broker"] = dict(broker.get("long_otm_expiry_day") or {}) or None
        elif side == "SHORT" and sessions_left == 0:
            out["broker"] = dict(broker.get("futures_and_short_expiry_day") or {}) or None
        out["fresh_otm_long_blocked"] = bool(kind in ("CE", "PE") and in_the_money is False and sessions_left in
                                             (broker.get("fresh_otm_long_blocked_sessions_left") or ()))
    return out


def exercise_stt(intrinsic: float | None, quantity: int | None, day: date, costs: dict | None = None) -> dict | None:
    """STT a LONG option pays if it is exercised in the money at expiry: costs.yaml stt.exercised_pct_of_intrinsic of
    the schedule in force on ``day`` (option_charges.schedule_for) on intrinsic x quantity. None when not computable."""
    if not isinstance(intrinsic, (int, float)) or intrinsic <= 0 or not quantity:
        return None
    costs = costs if costs is not None else option_charges.load_costs()
    rates, basis = option_charges.schedule_for(costs, day)
    pct = ((rates or {}).get("stt") or {}).get("exercised_pct_of_intrinsic")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return None
    return {"pct_of_intrinsic": float(pct), "rupees": round(intrinsic * abs(int(quantity)) * pct / 100.0, 2),
            "schedule": basis.get("id"), "basis": basis.get("basis")}


def expiry_facts(*, day: date, expiry: date, underlying: str | None, option_type: str | None, strike: float | None,
                 spot: float | None, lot_size: int | None, side: str | None, strike_step: float | None = None,
                 facts: dict | None = None, costs: dict | None = None, closed=None, schedule=None) -> dict:
    """Everything about one option position's road to expiry on ``day``: kind, settlement, trading sessions to expiry,
    moneyness, the delivery value per lot (stock options: strike x lot, the cash paid or received on delivery, and the
    contract value spot x lot), the delivery-margin window and the STT a long pays on exercise in the money.
    ``side`` LONG | SHORT from the fills (option_side), never from CE / PE."""
    facts = facts if facts is not None else load_facts()
    kind = option_kind(underlying)
    money = moneyness(option_type, strike, spot, strike_step)
    itm = None if money is None else money["in_the_money"]
    out: dict[str, Any] = {
        "kind": kind, "settlement": settlement(underlying, day, facts),
        "sessions_to_expiry": shared.session.trading_sessions_to_expiry(day, expiry, schedule, closed),
        "sessions_basis": shared.session.SESSIONS_TO_EXPIRY_BASIS, "moneyness": money, "side": side,
        "delivery": None,
        "delivery_window": delivery_window(day=day, expiry=expiry, underlying=underlying, option_type=option_type,
                                           side=side, in_the_money=itm, facts=facts, closed=closed,
                                           schedule=schedule),
        "exercise_stt_per_lot": None,
    }
    if kind == "STOCK_OPTION" and isinstance(strike, (int, float)) and lot_size and side in ("LONG", "SHORT") \
            and str(option_type or "").upper() in ("CE", "PE"):
        out["delivery"] = {"value_per_lot": round(strike * lot_size, 2),
                           "contract_value_per_lot": None if not isinstance(spot, (int, float))
                           else round(spot * lot_size, 2),
                           "direction": _delivery_direction(str(option_type).upper(), side),
                           "if": "exercised / assigned in the money at expiry"}
    if side == "LONG" and money is not None and itm:
        out["exercise_stt_per_lot"] = exercise_stt(money["intrinsic"], lot_size, expiry, costs)
    return out


def calendar_spread_benefit(*, day: date, leg_expiries: list[date], underlying: str | None,
                            facts: dict | None = None) -> dict:
    """Does a calendar spread of these legs keep the margin offset on ``day``? SEBI: not on the expiry day for a spread
    that has a leg expiring that day (index derivatives from 1 Feb 2025; single stocks from 4 May 2026); a spread of two non-expiring
    legs keeps it. {benefit True | False | None (no rule known on the day), reason}."""
    if len({d for d in leg_expiries if isinstance(d, date)}) < 2:
        return {"benefit": None, "reason": "not a calendar spread (fewer than two expiries)"}
    if day not in leg_expiries:
        return {"benefit": True, "reason": "no leg expires today"}
    rules = (facts if facts is not None else load_facts()).get("calendar_spread_no_benefit_on_expiry_day") or {}
    start = _day((rules.get("index" if is_index(underlying) else "stock") or {}).get("effective_from"))
    if start is None or day < start:
        return {"benefit": None, "reason": "a leg expires today; no dated rule known for this day"}
    return {"benefit": False, "reason": "a leg expires today: no calendar-spread offset for it on its expiry day "
                                        "(SEBI; margin as separate positions)"}
