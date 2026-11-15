"""T-3641 (live 15 Nov 2026: market-data logged 'kite_basket_margin status=SESSION_INVALID' every 30-90 s while Kite was
logged out): a "Kite login needed" answer is one state, logged at warning level once when it starts; the repeats are
debug only, and an answer that comes back ends the state. SIMULATED Kite calculation, fixed monotonic clock."""
from __future__ import annotations

import asyncio
import logging

import pytest

from market_data import basket_margin as bm
from market_data.kite import KiteError

LEGS = [{"exchange": "NFO", "tradingsymbol": "NIFTY26NOVFUT", "transaction_type": "BUY", "quantity": 75}]
ANSWER = {"initial": {"total": 190000.0}, "final": {"total": 61000.25}, "orders": []}


@pytest.fixture(autouse=True)
def fresh():
    bm.clear_cache()
    yield
    bm.clear_cache()


def warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == bm.__name__ and r.levelno >= logging.WARNING]


def ask(clock):
    try:
        return asyncio.run(bm.basket_margin(None, LEGS, now=lambda: clock[0]))
    except bm.BasketMarginError as error:
        return error.code


def test_a_logged_out_kite_is_one_warning_not_one_per_read(monkeypatch, caplog):
    """Old: one warning per read past the 30 s cache (every trades view rebuild)."""
    caplog.set_level(logging.DEBUG)
    state = {"answer": None}

    async def calculate(kite, path, orders, query=None):
        if state["answer"] is None:
            raise KiteError("Kite session expired", "TOKEN_EXPIRED")
        return state["answer"]
    monkeypatch.setattr(bm, "calculate", calculate)
    clock = [0.0]
    for _ in range(6):
        assert ask(clock) == bm.SESSION_INVALID
        clock[0] += bm.CACHE_SECONDS + 15
    assert warnings(caplog) == ["kite_basket_margin status=SESSION_INVALID"]
    state["answer"] = ANSWER                                   # the owner logs in
    assert ask(clock)["final"] == 61000.25
    state["answer"] = None                                     # a later expiry is a new state: said again
    clock[0] += bm.CACHE_SECONDS + 1
    assert ask(clock) == bm.SESSION_INVALID
    assert len(warnings(caplog)) == 2
