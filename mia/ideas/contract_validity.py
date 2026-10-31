"""T-229 (R-074): is a stored F&O contract still a real, tradable listing?

``contract_state`` answers VALID / EXPIRED / INVALID_CONTRACT / UNVERIFIED for an idea, link or position contract.
It reads only the Kite instrument catalogue rows the Orchestrator already holds (``WatchMarket.snapshot``); it never
calls Kite itself. Fail closed: without a catalogue the answer is UNVERIFIED, which callers must show as "contract
not verified" and never as an active, valid contract. Decision support only; nothing here touches an order.
"""
from __future__ import annotations

import contextvars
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


# 8 Oct 2026: the last SUCCESSFUL (VALID) check of a contract today, kept with its time, so an empty in-memory catalogue
# after a restart reads "verified 11:23" instead of degrading to UNVERIFIED. Only VALID is kept (a kept result never
# lapses anything); same IST session only; UNVERIFIED when no check succeeded today. The memory is registered by the
# LIVE IdeaStore (SQLite through its own connect()); None = exactly the old behaviour.
_memory = None
# T-442: True while an HTTP GET / HEAD is answered (api.ReadOnlyRequests sets it): the kept check is still READ, but a
# read never writes it; the background lapse sweep and the write paths (approvals) keep it current.
_read_only: contextvars.ContextVar[bool] = contextvars.ContextVar("contract_memory_read_only", default=False)


def read_only_requests():
    """The ContextVar a read-only request sets (api.ReadOnlyRequests); also usable as ``token = ...set(True)``."""
    return _read_only


def set_memory(memory):
    """Register (or clear with None) the store that keeps the last VALID check; returns the previous one."""
    global _memory
    previous, _memory = _memory, memory
    return previous


# T-262: the Kite catalogue is tens of thousands of rows (NSE + NFO) and one GET /monitor checks every pending item,
# waiting link and position (twice for pending items). A linear scan per contract held the GIL for seconds, which also
# starved the event loop (/health 1-2 s while /monitor ran in worker threads). The (token, symbol) set of the last
# catalogue list is built once and reused while the caller passes that same list object (WatchMarket keeps one list
# per load; a reload is a new list; a length change also rebuilds). Same answers as the scan: a row counts when token
# and symbol (or tradingsymbol) match. Any other iterable is indexed per call.
_index: tuple[object, int, frozenset] | None = None


def _listed(catalogue_rows: Iterable[dict] | None) -> frozenset:
    global _index
    if catalogue_rows is None:
        return frozenset()
    cached = _index
    if cached is not None and cached[0] is catalogue_rows and cached[1] == len(catalogue_rows):
        return cached[2]
    keys = frozenset((_token(r.get("instrument_token")), r.get("symbol", r.get("tradingsymbol")))
                     for r in catalogue_rows)
    if isinstance(catalogue_rows, list):   # a list can be identified again; a generator is spent
        _index = (catalogue_rows, len(catalogue_rows), keys)
    return keys


def contract_check(contract: dict | None, catalogue_rows: Iterable[dict] | None, today: date) -> dict | None:
    """{state, reason} for a contract dict (tradingsymbol, instrument_token, expiry); None when there is no
    contract (cash-equity idea), so callers do not invent a state for it."""
    result = _contract_check(contract, catalogue_rows, today)
    memory = _memory
    if memory is None or not result or not contract:
        return result
    symbol, token = contract.get("tradingsymbol"), _token(contract.get("instrument_token"))
    if not symbol or token is None:
        return result
    try:
        if result["state"] == VALID:
            if not _read_only.get():
                memory.remember_valid_contract(symbol, token, today, result["reason"])
        elif result["state"] == UNVERIFIED:
            kept = memory.last_valid_contract(symbol, token, today)
            if kept:
                return {"state": VALID, "reason": f"verified {kept['at_hhmm']} IST: {kept['reason']} (the instrument "
                                                  "list is not loaded right now)", "verified_at": kept["at"], "kept": True}
    except Exception:  # noqa: BLE001 - the memory is a display aid; the plain check stands
        return result
    return result


def prime_kept(contracts: Iterable[dict | None], today: date) -> None:
    """T-1680: read the kept VALID checks of these contracts for ``today`` in ONE store read, so the contract_check calls
    that follow (a list of hundreds of ideas) answer from the store's memo instead of one SQLite read each. Read only;
    the answers are exactly the per-contract ones."""
    memory = _memory
    if memory is None or not hasattr(memory, "last_valid_contracts"):
        return
    pairs = set()
    for contract in contracts:
        if isinstance(contract, dict):
            symbol, token = contract.get("tradingsymbol"), _token(contract.get("instrument_token"))
            if symbol and token is not None:
                pairs.add((symbol, token))
    if not pairs:
        return
    try:
        memory.last_valid_contracts(sorted(pairs), today)
    except Exception as exc:  # noqa: BLE001 - a display aid; each check then reads its own row as before
        import logging
        logging.getLogger(__name__).warning("contract_memory_prime_failed error=%s", type(exc).__name__)


def _contract_check(contract: dict | None, catalogue_rows: Iterable[dict] | None, today: date) -> dict | None:
    if not contract:
        return None
    expiry = _expiry(contract)
    if expiry is not None and expiry < today:
        return {"state": EXPIRED, "reason": f"contract expired on {expiry.isoformat()}"}
    listed = _listed(catalogue_rows)
    if not listed:
        return {"state": UNVERIFIED, "reason": "Kite instrument list unavailable; contract not verified"}
    symbol, token = contract.get("tradingsymbol"), _token(contract.get("instrument_token"))
    if not symbol or token is None:
        return {"state": INVALID_CONTRACT, "reason": "contract has no tradingsymbol or instrument token"}
    if (token, symbol) not in listed:
        return {"state": INVALID_CONTRACT,
                "reason": f"{symbol} (token {token}) is not in today's Kite instrument list"}
    if expiry is None:
        return {"state": VALID, "reason": "listed in today's Kite instrument list (expiry not stored)"}
    return {"state": VALID, "reason": "listed in today's Kite instrument list"}


def contract_state(contract: dict | None, catalogue_rows: Iterable[dict] | None, today: date) -> str | None:
    check = contract_check(contract, catalogue_rows, today)
    return check["state"] if check else None
