"""T-3607 follow-up: the multi-leg research and the backtest study tools price a MODELLED contract on the lot NSE printed
for it on or before the session (engine.lot_reader / session_lot, labelled), never today's lot or a later file day.
Synthetic lots, fixed dates; no market data, no Kite, no orders.

Old code: they called engine.dated_lot (today's catalogue lot for every stock session; 1 for the multi-leg grid of an
underlying with no catalogue entry)."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest import multileg_research as mr
from backtest.core import data, engine
from backtest.tools import strategy_matrix_study as sm

JUL = date(2024, 7, 25)
# STAYS: its Jul contract printed lot 400 from 8 Jul, revised to 450 on 10 Jul. NIFTY: 25 printed from 8 Jul.
LOTS = data.FoLots({"first": "2024-07-08", "lots": {
    "STAYS": [["2024-07-25", "2024-07-08", 400], ["2024-07-25", "2024-07-10", 450]],
    "NIFTY": [["2024-07-25", "2024-07-08", 25]]}})


@pytest.fixture
def lots(monkeypatch):
    monkeypatch.setattr(engine, "model_lots", lambda model: LOTS)
    monkeypatch.setattr(engine, "modelled_expiries", lambda u, s, m: [JUL])
    monkeypatch.setattr(engine, "strike_step", lambda *a, **k: (5.0, "TEST"))


def _pricer(session: date, current: int | None):
    pr = object.__new__(sm.Pricer)
    pr.e, pr.ctx, pr.u, pr.current_lot = engine, SimpleNamespace(model={}), "STAYS", current
    pr.vols = {session: ((0.2, "TEST"), 1000.0)}
    return pr


@pytest.mark.parametrize("session, current, lot, basis", [
    (date(2024, 7, 9), 999, 400, data.LOT_EXACT),            # old code: 999 (today's lot)
    (date(2024, 7, 10), 999, 450, data.LOT_EXACT),           # the revision counts only from its own file day
    (date(2024, 7, 5), 999, 999, engine.CURRENT_LOT),        # before any file: today's lot, labelled
    (date(2024, 7, 9), None, 400, data.LOT_EXACT)])          # left the catalogue: its printed lot (old code: no trade)
def test_the_matrix_study_prices_the_lot_known_that_session(lots, session, current, lot, basis):
    contract, _, got = _pricer(session, current).contract(session, 1000.0, "CE", "ATM", 2)
    assert (contract.lot_size, got) == (lot, basis)


def test_the_matrix_study_skips_a_stock_with_no_lot_known_that_session(lots):
    assert _pricer(date(2024, 7, 5), None).contract(date(2024, 7, 5), 1000.0, "CE", "ATM", 2) is None


def test_the_multileg_modelled_grid_takes_the_lot_known_that_session(lots, monkeypatch):
    monkeypatch.setattr(engine, "listed_at_open", lambda *a: [])
    world = object.__new__(mr.World)
    world.ctx = SimpleNamespace(model={"strikes_each_side": 1})
    world.cache = SimpleNamespace(daily=lambda symbol: [SimpleNamespace(session=date(2024, 7, 8), close=24000.0)],
                                  contracts=lambda: {})
    chain = world.catalogue("NIFTY", date(2024, 7, 9))
    assert chain and {c.lot_size for c in chain} == {25}   # old code: 1 (no catalogue entry)


def test_no_study_tool_reads_a_lot_outside_the_session_rule():
    root = Path(__file__).resolve().parents[1]
    callers = [p.name for p in [root / "multileg_research.py", *sorted((root / "tools").glob("*.py"))]
               if "dated_lot(" in p.read_text(encoding="utf-8")]
    assert callers == []
