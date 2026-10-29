"""T-514: a stock SELL idea (a cash-segment short) is INTRADAY only and is squared off the same session.

Primary source (D-004), read 10 Oct 2026: SEBI circular SEBI/HO/MRD/MRD-PoD-3/P/CIR/2024/1, 5 Jan 2024, "Framework
for Short Selling", Annexure 3 clause 3: "Naked short selling shall not be permitted in the Indian securities market
and accordingly, all investors would be required to mandatorily honor their obligation of delivering the securities
at the time of settlement." Enclosed verbatim in NSE Clearing circular NCL/CMPL/60221, 11 Jan 2024:
https://nsearchives.nseindia.com/content/circulars/CMPL60221.pdf (SEBI page:
https://www.sebi.gov.in/legal/circulars/jan-2024/framework-for-short-selling_80448.html).

The circular does NOT say "retail shorts must square off intraday" (its clause 4 bars day trading for INSTITUTIONAL
investors only). The intraday rule here follows from clause 3: a cash short that is still open at the close becomes a
delivery obligation at settlement, and MarketMind does not model a securities borrow (SLB). So a cash short idea is
planned to close before the session ends; holding a bearish view overnight needs another route (futures / a bought
put), never a carried cash short. Decision support only: nothing here places, modifies or squares off an order.

The square-off time is never a literal: it is the earliest of the session schedule's CM_CAS continuous close for that
day (config/session_schedule.yaml via market_schedule), the broker's equity MIS auto square-off for closing-auction
stocks (config/broker_rules.yaml zerodha.mis_square_off_ist.cas_stocks, a dated broker fact) and an optional policy
override ideas.yaml equity.cash_short_square_off (a fixed 'HH:MM' or a schedule anchor such as 'CM_CAS.close-15m').
"""
from __future__ import annotations

from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path

import yaml

import market_schedule
from market_contracts import broker_mis
from orchestrator.ideas.series import IST

SELL_NOT_OFFERED = "SELL_NOT_OFFERED"


def sell_offered(params: dict | None = None) -> bool:
    """T-871: whether a cash-equity SELL may be offered as an idea (ideas.yaml equity.allow_sell, default False).
    The owner's Equity section is BUY only; the backtest passes True to keep measuring bearish setups as research."""
    if params is None:
        from orchestrator.ideas.params import load_params
        params = load_params()
    return bool((params.get("equity") or {}).get("allow_sell", False))

HORIZON = "INTRADAY"
SQUARE_OFF_REASON = "INTRADAY_SQUARE_OFF"
CARRIED_FLAG = "CARRIED_CASH_SHORT"
SOURCE = {"circular": "SEBI/HO/MRD/MRD-PoD-3/P/CIR/2024/1", "dated": "2024-01-05",
          "url": "https://nsearchives.nseindia.com/content/circulars/CMPL60221.pdf",
          "clause": "Annexure 3 clause 3: naked short selling not permitted; delivery due at settlement",
          "read_on": "2026-10-10"}
BROKER_RULES = Path(__file__).resolve().parents[2] / "config" / "broker_rules.yaml"


def is_cash_short(kind: str | None, side: str | None) -> bool:
    """A cash-equity SELL. Option ideas are always bought premium (a PE is shown as SELL direction only)."""
    return str(kind or "").upper() == "EQUITY" and str(side or "").upper() == "SELL"


@lru_cache(maxsize=4)
def _broker_zerodha(path: str) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data.get("zerodha") or {}


def square_off_time(session: date, params: dict | None = None, schedule=None,
                    broker_rules: Path | None = None) -> time:
    """Latest planned exit of a cash short opened on ``session`` (IST wall time). Raises ValueError when the session
    schedule has no CM_CAS close for the day (fail closed, same as simulate.session_close_at)."""
    sched = schedule or market_schedule.load()
    close = sched.close_time(session, "CM_CAS", any_day=True)   # F1: the session the short was opened in
    if close is None:
        raise ValueError(f"no session schedule row covers {session.isoformat()} (cash short square-off unknown)")
    # T-1642: the broker MIS time of the day (market_contracts/broker_mis.py); a special session without its own cited
    # Zerodha row has none, and then no cash short is planned that day (fail closed)
    broker = broker_mis.mis_square_off(_broker_zerodha(str(broker_rules or BROKER_RULES)), session, "cas_stocks", sched)
    if broker is None and sched.special_session(session) is not None:
        raise ValueError(f"no cited Zerodha MIS square-off for the special session on {session.isoformat()}")
    candidates = [close] + ([broker] if broker is not None else [])
    value = ((params or {}).get("equity") or {}).get("cash_short_square_off")
    if value:
        try:
            resolved = market_schedule.resolve_time(value, session, sched)
        except ValueError:
            resolved = None
        if resolved is not None:
            candidates.append(resolved)
    return min(candidates)


def square_off_at(session: date, params: dict | None = None, schedule=None) -> datetime:
    return datetime.combine(session, square_off_time(session, params, schedule), IST)


def carried(idea: dict, today: date) -> bool:
    """A cash short still ACTIVE on a later session than it opened: it was carried overnight (flag it, T-514)."""
    if not is_cash_short(idea.get("kind"), idea.get("side")) or idea.get("status") != "ACTIVE":
        return False
    opened = idea.get("opened_session")
    try:
        opened_day = opened if isinstance(opened, date) else date.fromisoformat(str(opened)[:10])
    except ValueError:
        return True   # unknown open date on an active short: flag rather than hide it
    return opened_day < today
