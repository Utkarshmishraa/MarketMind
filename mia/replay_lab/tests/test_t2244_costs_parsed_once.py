"""T-2244: the trades hotfix check's slow part (trade_tracker/tests/test_t1556_account_reads.py, ~90 s in session, 5 min
from a Windows-drive checkout) was the Tracker itself: every tick check asked load_costs() twice and each call parsed
config/costs.yaml again (profile of one 10-minute simulated session: 52 of 75 s in YAML). The same parse ran on every
live tick in the trades service. Now load_costs parses once per file content (config_cache)."""
from __future__ import annotations

import yaml

from replay_lab.outcomes import load_costs


def test_costs_are_parsed_once_per_content_and_an_edit_applies_at_once(tmp_path, monkeypatch):
    path = tmp_path / "costs.yaml"
    path.write_text("brokerage: {orders_per_round_trip: 2}\nslippage: {pct: 0.5}\n", encoding="utf-8")
    calls = []
    real = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda text: calls.append(1) or real(text))
    first = load_costs(path)
    for _ in range(50):
        again = load_costs(path)
    assert len(calls) == 1                         # old code: 51 parses
    assert again == first and again is not first
    again["brokerage"]["orders_per_round_trip"] = 99   # a caller changing its copy never changes the next one
    assert load_costs(path)["brokerage"]["orders_per_round_trip"] == 2
    path.write_text("brokerage: {orders_per_round_trip: 4}\n", encoding="utf-8")
    edited = load_costs(path)
    assert edited["brokerage"]["orders_per_round_trip"] == 4 and edited["config_version"] != first["config_version"]
    assert len(calls) == 2
