"""T-2077 (owner decision 26 Oct 2026 ~21:15; architecture review 26 Oct defect #8, C-alerts-trading.md 5c): under
risk.yaml backtest_gate.mode enforce_negative a verdict with NO figure (NO_CACHE, a config-version mismatch, UNPROVEN
with no cell, an evaluation error) is HELD, not released. Before, the rule held only a negative figure, so every
unknown went to the Desk as approvable with an alert ("gates fail CLOSED" broken): the funnel review of 28 Oct found
those unknown ideas lost about 3x more per idea than the held ones.

The hold reason says plainly why: "no backtest figure: <fault>". The Desk shows it as Watch through desk_action, which
already reads the hold reason. A verdict with zero or positive figures keeps the shadow routing (unchanged).

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
from datetime import datetime

from ideas.ideas import backtest_gate, desk_action
from ideas.ideas.series import IST
from ideas.tests.test_backtest_gate import (bundle, gate_root, good_cell, idea, live_store,  # noqa: F401
                                                   published_families, regime, verdict)
from ideas.tests.test_backtest_gate_enforce import set_mode
from ideas.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401
import pytest


@pytest.fixture(autouse=True)
def _no_idea_cost(monkeypatch):
    """T-3153's cost figure is its own test's (test_t3153); here the verdict's other words are compared whole."""
    from ideas.ideas import desk_action as _desk
    monkeypatch.setattr(_desk, "plan_cost", lambda item, costs=None: None)


@pytest.fixture(autouse=True)
def _no_confidence_label(monkeypatch):
    """T-3200's label is an idea line and its own test's (test_t3200); here the verdict's other words are compared whole."""
    from ideas.alerts import service as alert_service
    tiers = alert_service.inbox_tiers()
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**tiers, "alert_confidence": False})


class _Idea:
    def __init__(self, idea_id, events):
        self.idea_id, self.events = idea_id, events
        self.kind, self.symbol, self.side, self.family, self.contract = "OPTION", "X", "BUY", "STAGED_BREAKDOWN", {}


class _Event:
    def __init__(self, event_id, type_="NEW_IDEA"):
        self.event_id, self.type, self.at = event_id, type_, datetime(2026, 10, 1, 10, 50, tzinfo=IST)


def _route(verdicts: dict) -> tuple[dict, set]:
    ideas = [_Idea(f"i-{k}", [_Event(k)]) for k in verdicts]
    return backtest_gate.holds_for(ideas, verdicts, {}, set(), {"NEW_IDEA"}, "enforce_negative")


def test_every_no_figure_verdict_is_held_with_its_plain_fault():
    no_cache = verdict(bun=bundle(status="NO_CACHE", run=None, detail="no gate cache at /SIMULATED/gate.sqlite3"))
    mismatch = verdict(bun=bundle(run={"run_id": "r1", "config_version": "OLD"}))
    no_cell = verdict(bun=bundle(own=None))
    positive = verdict(bun=bundle(own=good_cell()), reg=regime(alignment="AGAINST"))   # HOLD, positive figure
    assert positive["verdict"] == "HOLD" and positive["expectancy"] > 0
    verdicts = {"cache": no_cache, "version": mismatch, "cell": no_cell, "positive": positive}
    holds, held = _route(verdicts)
    assert held == {"i-cache", "i-version", "i-cell"}               # old code: set() (all three released)
    assert {k: holds[k]["code"] for k in holds} == dict.fromkeys(("cache", "version", "cell"), "NO_BACKTEST_FIGURE")
    assert holds["cache"]["reason"] == ("no backtest figure: no backtest results on this machine yet "
                                        "(no gate cache at /SIMULATED/gate.sqlite3)")
    assert holds["version"]["reason"].startswith(
        "no backtest figure: the backtest results were built for an older code version (rebuilt after the close) "
        "(cache OLD vs live v1")
    assert holds["cell"]["reason"].startswith("no backtest figure: no ")
    assert holds["cache"]["evidence_state"] == "DATA_FAULT" and holds["cache"]["data_faults"] == ["NO_CACHE"]
    assert holds["cell"]["evidence_state"] == "NO_EVIDENCE"
    assert verdicts["positive"]["routing"] == "UNCHANGED" and verdicts["cache"]["routing"] == "HELD_BACKTEST"


def test_a_missing_verdict_is_held_not_released():
    ideas = [_Idea("i-x", [_Event("x")])]
    verdicts: dict = {}
    holds, held = backtest_gate.holds_for(ideas, verdicts, {}, set(), {"NEW_IDEA"}, "enforce_negative")
    assert held == {"i-x"} and holds["x"]["code"] == "NO_BACKTEST_FIGURE"
    assert holds["x"]["reason"].startswith("no backtest figure: the backtest check could not run")


def test_a_negative_figure_keeps_its_own_hold_and_not_applicable_is_never_held():
    negative = verdict(bun=bundle(own=good_cell(expectancy=-50.0)))
    holds, _ = _route({"neg": negative, "na": {"verdict": "N/A", "code": "N/A", "reasons": []}})
    assert holds["neg"]["code"] == "NEGATIVE_EXPECTANCY_AFTER_COSTS" and "na" not in holds


def test_live_save_holds_the_no_cell_idea_and_the_desk_shows_watch_with_the_reason(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    unknown = created["unk1:NEW_IDEA"]                              # STAGED_BREAKDOWN on Z: no cell at all
    assert unknown["status"] == "HELD_BACKTEST"                     # old code: PENDING_APPROVAL with an alert
    hold = unknown["payload"]["backtest_hold"]
    assert hold["code"] == "NO_BACKTEST_FIGURE" and hold["reason"].startswith("no backtest figure: ")
    assert created["pos1:NEW_IDEA"]["status"] == "PENDING_APPROVAL"   # a positive figure: unchanged
    row = {"status": unknown["status"], "payload": unknown["payload"]}
    passes, words = desk_action.backtest_figure(row)
    assert passes is False and words == f"Backtest held it: {hold['reason']}"
    plan = "Plan: exit at target ₹60 or stop ₹42; holding longer is your own call."   # owner 7 Nov: every option alert states its plain exit
    assert unknown["payload"]["idea_lines"] == [plan]
    assert desk_action.verdict(row, "held") == {"desk_action": "WATCH", "watch_reason": words, "idea_lines": [plan]}
