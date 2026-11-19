"""T-3756 slice: the Trades view carries the co-pilot block on each open row (trades/trades_view.py) and a block that fails leaves
the row. Same SIMULATED tracker and fixed clock as test_trades_view. Fails on the old code: the row had no ``copilot``."""
from __future__ import annotations

from trades import copilot
from trades.tests.test_trades_view import make


def test_the_trades_view_carries_the_block_on_each_open_row():
    _, view = make()
    view.build()
    [row] = view.body()["parts"]["open"]["rows"]
    assert row["copilot"]["state"] == "ok" and row["copilot"]["information_only"] is True
    assert row["copilot"]["distance"]["to_stop"]["premium"] == 18.0           # price 110.00 over the stop 92.00 in force


def test_a_failing_block_leaves_the_row_and_the_other_parts(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("model broke")
    monkeypatch.setattr(copilot, "block", boom)
    _, view = make()
    view.build()
    parts = view.body()["parts"]
    [row] = parts["open"]["rows"]
    assert row["copilot"] is None and row["stop"] == 92.0 and row["word"] == "hold"
    assert parts["totals"]["today"]["net"] == 3400.0
