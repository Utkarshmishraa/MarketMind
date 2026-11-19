"""T-4256 (owner 20 Nov 2026, Ask panel): 'NIFTY Jan 25000 Put protection entry 483.60 now 261.80 stop 24,810.00 next target
630.50': an index level in a premium row and a premium target above an entry the premium had fallen under. A protection leg is
judged by the pair's stop (a level of the protected future, T-3356); its own premium targets are no facts a trader needs. The
open row now serves no next target for it, and no first stop of its own. Old code: ``target`` was the premium ladder's last rung.
SIMULATED legs; no clock."""
from __future__ import annotations

from trades import hedges, view_parts
from trades.tests.test_t3356_hedges import _book


def test_a_protection_leg_serves_no_premium_target_and_no_premium_first_stop():
    items = _book()
    hedges.annotate(items)
    put = next(i for i in items if i["id"] == "bpe")
    put["levels"] = {"status": "AVAILABLE", "stop": 500.0, "targets": [1900.0, 2300.0, 2700.0]}
    row = view_parts.open_row(put)
    assert row["word"] == "protection" and row["stop_of"] == "pair" and row["stop"] == 56000.0   # the pair's stop, a level of the future
    assert row["target"] is None and row["stop_first"] is None


def test_a_trailed_ordinary_leg_says_where_its_stop_started():
    items = _book()
    hedges.annotate(items)
    base = next(i for i in items if i["id"] == "bf")
    base["levels"] = {"status": "AVAILABLE", "stop": 100.0, "targets": [900.0]}
    base["risk_now"] = {"stop": 140.0}
    row = view_parts.open_row(base)
    assert row["stop"] == 140.0 and row["stop_first"] == 100.0
    base["risk_now"] = {"stop": 100.0}
    assert view_parts.open_row(base)["stop_first"] is None   # never moved: one stop
