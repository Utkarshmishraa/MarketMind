"""T-3166: since T-3132 a cost needs the symbol (the measured spread table is per name): the selection dataset labelled
with none, so every net came back None. It now passes it. SIMULATED rows, no market data."""
from __future__ import annotations

from datetime import datetime

from backtest import outcomes
from backtest.selection import dataset

from ideas.clock import IST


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

