"""T-2261 (owner, 29 Oct 2026 ~16:30 IST, docs/DECISIONS.md D-011: "flip the switch today", ALL FAMILIES): the
backtest gate is ADVISORY. risk.yaml backtest_gate.mode ``advisory`` is the one switch: the verdict is computed and
shown on every card, nothing is held, and the Desk's Ready-to-take rule (desk_action.py) never waits on it; every
other check (risk gate, liquidity, entry triggered, entry window) still gates Ready.

Fails on the old code: there was no advisory mode (INVALID_MODE), desk_action.verdict had no ``advisory`` argument and
a card whose backtest loses money was always Watch only. Fixed values, SIMULATED cards; no Kite, no network, no orders."""
from __future__ import annotations

import copy

import pytest

from ideas.ideas import backtest_gate, desk_action
from ideas.tests.test_t2111_desk_action import take_card
from backtest.core import gate_store


@pytest.fixture(autouse=True)
def _no_idea_cost(monkeypatch):
    """T-3153's cost figure is its own test's (test_t3153); here the verdict's other words are compared whole."""
    from ideas.ideas import desk_action as _desk
    monkeypatch.setattr(_desk, "plan_cost", lambda item, costs=None: None)

LOSING = {"verdict": "HOLD", "code": "UNPROVEN_FAMILY", "expectancy": -186.0, "n": 604, "t1_rate": 0.58,
          "break_even_t1_rate": 0.64, "stressed_expectancy": -410.0}


@pytest.fixture(autouse=True)
def _paper_switch_off(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)


def losing_card(**over) -> dict:
    return take_card(payload__backtest_gate=dict(LOSING), **over)


def _lanes(**lanes) -> dict:
    return {k: list(lanes.get(k, [])) for k in desk_action.LANES}


# ── the one switch ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_committed_switch_is_advisory_and_holds_nothing():
    assert "advisory" in backtest_gate.MODES and "advisory" not in backtest_gate.HOLDING_MODES
    assert backtest_gate.advisory_mode() is True and backtest_gate.enforce_mode() is False
    assert backtest_gate.enforce_mode({"gate": {"mode": "advisory"}}) is False
    assert backtest_gate.index_plan_policy() is None


def test_advisory_fails_closed_to_the_blocking_rule_when_the_config_is_unreadable():
    assert backtest_gate.advisory_mode({"gate": {}}) is False             # risk.yaml unreadable -> {} -> mode off
    assert backtest_gate.advisory_mode({"gate": {"mode": "enforce"}}) is False
    assert backtest_gate.advisory_mode({}) is False                       # no gate block at all


def test_switching_to_advisory_keeps_the_nightly_cache_valid():
    """mode is routing policy: every routing mode hashes as one value, so the flip does not invalidate the gate cache."""
    base = {"mode": "enforce_negative", "min_trades": 200}
    assert gate_store._verdict_inputs({**base, "mode": "advisory"}) == gate_store._verdict_inputs(base)


# ── Ready to take ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_losing_backtest_card_that_passes_every_other_check_is_ready_with_the_advisory_line():
    lanes = _lanes(items=[losing_card()])
    takes = desk_action.stamp(lanes, {})          # advisory read from the committed risk.yaml (the one switch)
    row = lanes["items"][0]
    assert takes == [row] and row["desk_action"] == "TAKE"
    assert row["backtest_advisory"] == {
        "text": "Backtest (managed exit): loses ₹186 / lot after costs (604 past trades, T1 58% vs 64% needed, "
                "with double costs −₹410) — advisory, not a block", "tone": "warn"}
    assert "Backtest" not in row["why_take"] and "Risk checks pass" in row["why_take"]
    # the same card under the old blocking rule (any other mode) stays Watch only
    assert desk_action.verdict(losing_card(), "items", advisory=False) == {
        "desk_action": "WATCH", "watch_reason": "Backtest loses: −₹186/lot after costs"}


def test_a_positive_backtest_is_green_and_a_missing_figure_is_amber_never_a_block():
    good = desk_action.verdict(take_card(), "items", advisory=True)
    assert good["desk_action"] == "TAKE"
    assert good["backtest_advisory"] == {"text": "Backtest (managed exit): makes +₹420 / lot after costs — advisory",
                                         "tone": "good"}
    none = desk_action.verdict(take_card(payload__backtest_gate={"verdict": "HOLD", "code": "NO_CACHE"}), "items",
                               advisory=True)
    assert none["desk_action"] == "TAKE"
    assert none["backtest_advisory"] == {"text": "Backtest not available: no backtest results on this machine yet "
                                                 "— advisory, not a block",   # T-2121
                                         "tone": "warn"}


@pytest.mark.parametrize("over, lane, reason", [
    ({"risk_gate__verdict": "BLOCK", "risk_gate__reasons": ["premium chase 14% above 10%"]}, "blocked",
     "Risk check fails: premium chase 14% above 10%"),
    ({"risk_gate__verdict": "UNAVAILABLE", "risk_gate__checks": [{"name": "quote_vs_levels", "status": "UNAVAILABLE",
                                                                  "label": "Quote vs levels"}]}, "items",
     "Risk checks could not run: Quote vs levels"),
    ({"liquidity__verdict": "THIN", "liquidity__spread_pct": 2.4}, "hard_to_exit", "Spread too wide: 2.4 % (max 2 %)"),
    ({"liquidity__ask": 121.0, "liquidity__bid": 120.6}, "items", "Entry not triggered: wait for 121.68"),
    ({"risk_gate__checks": [{"name": "last_entry_time", "status": "FAIL", "reason": "no new entry after 15:00"}]},
     "items", "Entry window closed: no new entry after 15:00"),
])
def test_every_other_check_still_keeps_a_card_out_of_ready(over, lane, reason):
    out = desk_action.verdict(losing_card(**over), lane, advisory=True)
    assert out["desk_action"] == "WATCH" and out["watch_reason"] == reason
    assert out["backtest_advisory"]["tone"] == "warn"     # the verdict is still shown on the Watch only card


def test_a_card_held_before_the_switch_stays_watch_only_its_stored_status_is_history():
    card = losing_card(status="HELD_BACKTEST")
    card["payload"]["backtest_hold"] = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "figures": {"expectancy": -186.0}}
    assert desk_action.verdict(card, "held", advisory=True) == {
        "desk_action": "WATCH", "watch_reason": "Backtest loses: −₹186/lot after costs"}
    assert card["status"] == "HELD_BACKTEST"


def test_stamping_never_moves_a_row_between_monitor_lanes_t1972():
    """The monitor's lanes are its own (T-1972): stamping adds fields only, every row stays in its lane and order."""
    held = losing_card(status="HELD_BACKTEST", event_id="ev-h")
    lanes = _lanes(items=[losing_card(event_id="ev-a"), take_card(event_id="ev-b")],
                   blocked=[losing_card(event_id="ev-c", risk_gate__verdict="BLOCK")], held=[held],
                   watch=[take_card(event_id="ev-w")])
    before = {k: [r["event_id"] for r in v] for k, v in lanes.items()}
    statuses = {r["event_id"]: r["status"] for v in lanes.values() for r in v}
    desk_action.stamp(lanes, {}, advisory=True)
    assert {k: [r["event_id"] for r in v] for k, v in lanes.items()} == before
    assert {r["event_id"]: r["status"] for v in lanes.values() for r in v} == statuses
    assert [r["desk_action"] for r in lanes["items"]] == ["TAKE", "TAKE"]
    # a later stamp in another mode clears the advisory line (no stale field)
    again = copy.deepcopy(lanes)
    desk_action.stamp(again, {}, advisory=False)
    assert all("backtest_advisory" not in r for v in again.values() for r in v)
