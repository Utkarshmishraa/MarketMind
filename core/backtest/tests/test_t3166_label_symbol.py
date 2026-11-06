"""T-3166: since T-3132 a cost needs the symbol (the measured spread table is per name): the selection dataset and the DTE
floor study labelled with none, so every net came back None. Both now pass it. SIMULATED rows, no market data."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from backtest import outcomes
from backtest.selection import dataset
from backtest.tools import dte_floor_study

from ideas.clock import IST
from ideas.ideas.series import Bar


def _catch(monkeypatch) -> list:
    seen: list = []

    def fake(entry, stop, targets, lot_size, bars, entry_at, costs, rules, lots=1):
        seen.append(rules)
        return {"outcome": "T1", "r_multiple": 1.0}
    monkeypatch.setattr(outcomes, "label_option_trade", fake)
    return seen


def test_the_selection_dataset_labels_with_the_symbol(monkeypatch):
    seen = _catch(monkeypatch)
    label = dataset.default_labeller()
    label(100.0, 90.0, [110.0], 50, [], datetime(2026, 11, 6, 10, 0, tzinfo=IST), symbol="NIFTY")
    assert seen[0]["symbol"] == "NIFTY"


def test_the_dte_floor_study_labels_with_the_symbol(monkeypatch):
    seen = _catch(monkeypatch)
    session = date(2026, 11, 6)
    at = datetime(2026, 11, 6, 10, 0, tzinfo=IST)
    bar = Bar(ts=at - timedelta(minutes=5), open=100.0, high=101.0, low=99.0, close=100.0, volume=0)
    trade = {"session": session.isoformat(), "entry_at": at.isoformat(), "side": "CE", "symbol": "BANKNIFTY", "horizon": "OPTION"}

    class Ctx:
        costs: dict = {}
        labelling: dict = {}
        horizon = 1

    class Bt:
        @staticmethod
        def horizon_sessions(sessions, day, horizon):
            return [day]

    out = dte_floor_study._underlying_label(trade, {session: [bar]}, 5, [session], {date(2026, 11, 5): 10.0},
                                            [date(2026, 11, 5)], {"stop_atr": 1.0, "target_atr": [2.0]}, Ctx, Bt)
    assert out["outcome"] == "T1" and seen[0]["symbol"] == "BANKNIFTY"
