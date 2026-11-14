"""T-2011 (P0, expert review 26 Oct 2026 section 2d): APPROACHING notices were never checked by the backtest gate
(only idea_gate.entry_events were), so 25 went out as PENDING_APPROVAL alerts on 26 Oct, 5 for ideas whose entry was
held minutes later.

Pinned here: an APPROACHING notice gets the gate verdict like an entry. T-3591 (D-013): the verdict is a label, so
a negative or a positive cell's notice keeps its routing (the holding modes are deleted). Old code: the notice had no
verdict.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
from datetime import datetime

from ideas.ideas import backtest_gate
from ideas.ideas.series import IST
from ideas.tests.test_backtest_gate import gate_root, idea, live_store  # noqa: F401
from ideas.tests.test_backtest_gate_advisory import set_mode
from ideas.tests.gate_scenarios import by_key, cells, negative_store  # noqa: F401

AT = datetime(2026, 10, 1, 10, 40, tzinfo=IST)


def approaching(idea_id, symbol="X", family="STAGED_BREAKDOWN"):
    item = idea(family, "PE", idea_id=idea_id, symbol=symbol)
    item.events.clear()
    item.emit("APPROACHING", AT, 0.0, level=2140.0, spot=2150.0, distance_atr=0.3, volume_ratio=1.4)
    return item


def test_gated_events_always_include_the_pre_entry_notices():
    assert backtest_gate.gated_events({"entry_events": ["IDEA"]}) == {"IDEA", "APPROACHING", "WATCHLIST"}
    assert backtest_gate.gated_events({}) >= {"APPROACHING", "WATCHLIST"}


def test_a_notice_carries_the_verdict_as_a_label_and_keeps_its_routing(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "advisory")
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas([approaching("neg1"), approaching("pos1", symbol="Y")]))
    for key, expectancy in (("neg1:APPROACHING", -211.0), ("pos1:APPROACHING", 150.0)):
        card = created[key]
        assert card["status"] == "PENDING_APPROVAL" and "backtest_hold" not in card["payload"], key
        assert card["payload"]["backtest_gate"]["expectancy"] == expectancy, key
        assert card["payload"]["backtest_gate"]["routing"] == "UNCHANGED", key
