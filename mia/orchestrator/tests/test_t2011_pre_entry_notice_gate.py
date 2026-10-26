"""T-2011 (P0, expert review 26 Oct 2026 section 2d): APPROACHING notices were never checked by the backtest gate
(only idea_gate.entry_events were), so 25 went out as PENDING_APPROVAL alerts on 26 Oct, 5 for ideas whose entry was
held minutes later.

Pinned here: an APPROACHING notice of a negative-expectancy cell gets the gate verdict, is saved HELD_BACKTEST (quiet
information, never pending, no alert fact); a positive cell's notice keeps its
routing. Old code: the notice had no verdict and was PENDING_APPROVAL with an alert fact.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
from datetime import datetime

from orchestrator.alerts import facts
from orchestrator.alerts import service as alert_service
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store  # noqa: F401

AT = datetime(2026, 10, 1, 10, 40, tzinfo=IST)


def approaching(idea_id, symbol="X", family="STAGED_BREAKDOWN"):
    item = idea(family, "PE", idea_id=idea_id, symbol=symbol)
    item.events.clear()
    item.emit("APPROACHING", AT, 0.0, level=2140.0, spot=2150.0, distance_atr=0.3, volume_ratio=1.4)
    return item


def test_gated_events_always_include_the_pre_entry_notices():
    assert backtest_gate.gated_events({"entry_events": ["IDEA"]}) == {"IDEA", "APPROACHING", "WATCHLIST"}
    assert backtest_gate.gated_events({}) >= {"APPROACHING", "WATCHLIST"}


def test_negative_cell_notice_is_quiet_info_and_positive_keeps_routing(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas([approaching("neg1"), approaching("pos1", symbol="Y")]))
    held = created["neg1:APPROACHING"]
    assert held["status"] == "HELD_BACKTEST"                                       # old: PENDING_APPROVAL
    assert held["payload"]["backtest_hold"]["code"] == backtest_gate.NEGATIVE_EXPECTANCY_HOLD
    assert held["payload"]["backtest_gate"]["expectancy"] == -211.0
    assert facts.from_inbox(store.inbox.get(held["event_id"]), alert_service.inbox_tiers()) is None   # no alert
    kept = created["pos1:APPROACHING"]                                             # positive cell: routing unchanged
    assert kept["status"] == "PENDING_APPROVAL" and "backtest_hold" not in kept["payload"]
    assert kept["payload"]["backtest_gate"]["routing"] == "UNCHANGED"
