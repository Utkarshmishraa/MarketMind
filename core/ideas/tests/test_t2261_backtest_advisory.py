"""T-2261 (owner, 29 Oct 2026 ~16:30 IST, docs/DECISIONS.md D-011: "flip the switch today", ALL FAMILIES): the
backtest gate is ADVISORY. risk.yaml backtest_gate.mode ``advisory`` is the one switch: the verdict is computed and
shown on every card, nothing is held, and the Desk's Ready-to-take rule (desk_action.py) never waits on it; every
other check (risk gate, liquidity, entry triggered, entry window) still gates Ready.

D-013 (owner 12 Nov 2026): the Desk no longer reads the mode at all; each line also carries its chip (grade, n). Fixed values, SIMULATED cards; no Kite, no network, no orders."""
from __future__ import annotations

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


@pytest.fixture(autouse=True)
def _judged_exit(monkeypatch):
    """The exit the night's file names (T-2421 / T-3591); a stored verdict's own ``judged_exit`` comes first."""
    monkeypatch.setattr(backtest_gate, "judged_exit_words", lambda root=None: "managed exit")


def losing_card(**over) -> dict:
    return take_card(payload__backtest_gate=dict(LOSING), **over)


def _lanes(**lanes) -> dict:
    return {k: list(lanes.get(k, [])) for k in desk_action.LANES}


# ── the one switch ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_committed_switch_is_advisory_and_holds_nothing():
    assert backtest_gate.MODES == ("off", "advisory")   # T-3591: the holding modes are deleted


def test_the_advisory_mode_hashes_as_one_fixed_value():
    """mode changes no cell and no verdict: advisory hashes as gate_store.HASHED_MODE, a threshold still counts."""
    base = {"mode": "advisory", "min_trades": 200}
    assert gate_store._verdict_inputs(base)["mode"] == gate_store.HASHED_MODE
    assert gate_store._verdict_inputs(base) != gate_store._verdict_inputs({**base, "min_trades": 31})


def test_the_line_names_the_exit_the_stored_verdict_was_judged_on():
    card = take_card(payload__backtest_gate={**LOSING, "judged_exit": "T1 or stop"})
    assert desk_action.backtest_advisory(card)["text"].startswith("Backtest (T1 or stop): loses")


# ── Ready to take ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_losing_backtest_card_that_passes_every_other_check_is_ready_with_the_advisory_line():
    lanes = _lanes(items=[losing_card()])
    takes = desk_action.stamp(lanes, {})
    row = lanes["items"][0]
    assert takes == [row] and row["desk_action"] == "TAKE"
    assert row["backtest_advisory"] == {
        "text": "Backtest (managed exit): loses ₹186 / lot after costs (604 past trades, T1 58% vs 64% needed, "
                "with double costs −₹410) — advisory, not a block", "tone": "warn", "grade": "NO EDGE", "n": 604}
    assert "Backtest" not in row["why_take"] and "Risk checks pass" in row["why_take"]


def test_a_positive_backtest_is_green_and_a_missing_figure_is_amber_never_a_block():
    good = desk_action.verdict(take_card(), "items")
    assert good["desk_action"] == "TAKE"
    assert good["backtest_advisory"] == {"text": "Backtest (managed exit): makes +₹420 / lot after costs — advisory",
                                         "tone": "good", "grade": good["backtest_advisory"]["grade"], "n": None}
    assert good["backtest_advisory"]["grade"] in ("PROVEN", "POSITIVE SO FAR")
    none = desk_action.verdict(take_card(payload__backtest_gate={"verdict": "HOLD", "code": "NO_CACHE"}), "items")
    assert none["desk_action"] == "TAKE"
    assert none["backtest_advisory"] == {"text": "Backtest not available: no backtest results on this machine yet "
                                                 "— advisory, not a block",   # T-2121
                                         "tone": "warn", "grade": "NOT TESTED", "n": None}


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
    out = desk_action.verdict(losing_card(**over), lane)
    assert out["desk_action"] == "WATCH" and out["watch_reason"] == reason
    assert out["backtest_advisory"]["tone"] == "warn"     # the verdict is still shown on the Watch only card


def test_a_card_held_before_the_switch_stays_watch_only_its_stored_status_is_history():
    card = losing_card(status="HELD_BACKTEST")
    card["payload"]["backtest_hold"] = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "figures": {"expectancy": -186.0}}
    assert desk_action.verdict(card, "held") == {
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
    desk_action.stamp(lanes, {})
    assert {k: [r["event_id"] for r in v] for k, v in lanes.items()} == before
    assert {r["event_id"]: r["status"] for v in lanes.values() for r in v} == statuses
    assert [r["desk_action"] for r in lanes["items"]] == ["TAKE", "TAKE"]
