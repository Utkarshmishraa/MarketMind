"""T-1578 (approvals study 24 Oct 2026): a HELD_BACKTEST card's approval state says OVERRIDE with the hold's reason.

Owner, 22 Oct 2026 (docs/DECISIONS.md): a held card is approvable with a written reason (backtest_gate.allow_override).
Old code: approval_decision added no line for a held row, so a held card whose risk gate passed came back state OK and
the Desk showed "Not approvable (backtest gate allow_override is off)", which was false.

Synthetic cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places orders.
"""
from datetime import datetime

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas.read_views import HELD_PREFIX, held_override_reason
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import daily, gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, cells, negative_store, scenario  # noqa: F401


def held_card(client, event_id):
    """The case file's read (GET /inbox/{event_id}, the full annotation) and the row the approve route evaluates.
    /monitor lists held cards without an annotation (monitor.build_monitor annotates the pending rows only)."""
    r = client.get(f"/api/orchestrator/inbox/{event_id}", params={"fresh": "true"})
    assert r.status_code == 200, r.text
    return r.json()["item"]


def test_held_card_approval_is_override_with_the_backtest_loss(tmp_path, cells, monkeypatch):   # noqa: F811
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the held-card rule; the essentials are verified
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = held_card(client, held["event_id"])["approval"]
        assert approval["state"] == "OVERRIDE", approval
        first = approval["override"][0]
        assert first.startswith(HELD_PREFIX + ": the backtest loses money after costs"), first
        assert "expectancy -211 rupees per lot after costs" in first and "stressed -391" in first
        assert "n 406" in first and "T1 59% vs break-even 71%" in first
        assert not approval["never"]
        # T-2127 (owner 28 Oct, T-2111): the approve route takes TAKE cards only; a held card is a WATCH row and the
        # written reason no longer releases it (the card file keeps the hold's own line above)
        refused = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve",
                              json={"override_reason": "SIMULATED: owner takes the negative family knowingly"})
        assert refused.status_code == 409 and "Watch only - do not trade: Backtest loses" in refused.json()["detail"]
        assert store.inbox.get(held["event_id"])["status"] == "HELD_BACKTEST"


def test_held_card_without_allow_override_is_refused_with_that_reason(tmp_path, cells, monkeypatch):   # noqa: F811
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=False)
    store = negative_store(tmp_path / "live.sqlite3")
    held = by_key(store.save_ideas(scenario()))["neg1:NEW_IDEA"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        approval = held_card(client, held["event_id"])["approval"]
        assert approval["state"] == "REFUSED"
        assert any("allow_override is false" in n for n in approval["never"])


def test_held_reason_wording():
    neg = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "reason": "x",
           "figures": {"expectancy": -211.0, "stressed_expectancy": -391.0, "n": 406, "t1_rate": 0.59,
                       "break_even_t1_rate": 0.71, "as_of": "2026-10-22"},
           "older_version": {"label": "built for older version v1 (as of 2026-10-21)"}}
    assert held_override_reason(neg) == (
        "Held by the backtest gate: the backtest loses money after costs (expectancy -211 rupees per lot after costs, "
        "stressed -391, n 406, T1 59% vs break-even 71%, as of 2026-10-22; built for older version v1 (as of "
        "2026-10-21)); approve only with a written reason")
    # no figures: the stored reason, never invented numbers
    assert held_override_reason({"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "reason": "negative"}) == (
        "Held by the backtest gate: the backtest loses money after costs (negative); approve only with a written reason")
    assert held_override_reason({"code": "UNPROVEN_FAMILY", "reason": "family is unproven"}) == (
        "Held by the backtest gate: family is unproven (approve only with a written reason)")
