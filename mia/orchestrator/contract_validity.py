"""T-229 (R-074): is a stored F&O contract still a real, tradable listing?

``contract_state`` answers VALID / EXPIRED / INVALID_CONTRACT / UNVERIFIED for an idea, link or position contract.
It reads only the Kite instrument catalogue rows the Orchestrator already holds (``WatchMarket.snapshot``); it never
calls Kite itself. Fail closed: without a catalogue the answer is UNVERIFIED, which callers must show as "contract
not verified" and never as an active, valid contract. Decision support only; nothing here touches an order.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable

VALID, EXPIRED, INVALID_CONTRACT, UNVERIFIED = "VALID", "EXPIRED", "INVALID_CONTRACT", "UNVERIFIED"
STATES = (VALID, EXPIRED, INVALID_CONTRACT, UNVERIFIED)
NOT_LIVE = {EXPIRED, INVALID_CONTRACT}   # a pending item or waiting link on such a contract lapses


def _expiry(contract: dict) -> date | None:
    value = contract.get("expiry")
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _token(value) -> int | None:
    try:
        return int(value) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def contract_check(contract: dict | None, catalogue_rows: Iterable[dict] | None, today: date) -> dict | None:
    """{state, reason} for a contract dict (tradingsymbol, instrument_token, expiry); None when there is no
    contract (cash-equity idea), so callers do not invent a state for it."""
    if not contract:
        return None
    expiry = _expiry(contract)
    if expiry is not None and expiry < today:
        return {"state": EXPIRED, "reason": f"contract expired on {expiry.isoformat()}"}
    rows = list(catalogue_rows) if catalogue_rows is not None else []
    if not rows:
        return {"state": UNVERIFIED, "reason": "Kite instrument list unavailable; contract not verified"}
    symbol, token = contract.get("tradingsymbol"), _token(contract.get("instrument_token"))
    if not symbol or token is None:
        return {"state": INVALID_CONTRACT, "reason": "contract has no tradingsymbol or instrument token"}
    if not any(_token(r.get("instrument_token")) == token and r.get("symbol", r.get("tradingsymbol")) == symbol
               for r in rows):
        return {"state": INVALID_CONTRACT,
                "reason": f"{symbol} (token {token}) is not in today's Kite instrument list"}
    if expiry is None:
        return {"state": VALID, "reason": "listed in today's Kite instrument list (expiry not stored)"}
    return {"state": VALID, "reason": "listed in today's Kite instrument list"}


def contract_state(contract: dict | None, catalogue_rows: Iterable[dict] | None, today: date) -> str | None:
    check = contract_check(contract, catalogue_rows, today)
    return check["state"] if check else None
