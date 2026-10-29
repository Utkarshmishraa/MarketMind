"""T-1358 / P02 (live 23 Oct 2026: after the in-session decisions deploys every backtest gate verdict read only
"cache 8f2e4cd3b817 vs live c570c1b7c469" all afternoon, with no figure, until the rebuild after the close).

Root cause: on a version mismatch the last complete run's figure was stored only in ``verdict.older_version``, which
no card view carries (the Desk keeps verdict / code / reason / cell; the compact inbox view keeps reason), and the
verdict's reason named the mismatch alone. Pinned here: in every mode the stored verdict's reason, and the
CONFIG_VERSION_MISMATCH reason detail, name the previous build's figure labelled 'previous build <v> (as of <d>)';
the verdict stays HOLD with no top-level figure (an old figure never releases); with no previous-build cell the
reason is unchanged. Old code: the reason had no figure and no 'previous build' label.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import by_key, negative_store, scenario
from orchestrator.tests.test_t1358_older_version_hold import LABEL, OLD, older_run  # noqa: F401


@pytest.mark.parametrize("mode", ["shadow", "enforce_negative", "enforce"])
def test_mismatch_verdict_reason_shows_the_previous_build_figure(tmp_path, older_run, monkeypatch, mode):
    set_mode(monkeypatch, mode, allow_override=True)
    created = by_key(negative_store(tmp_path / "live.sqlite3").save_ideas(scenario()))
    for key, figure in (("neg1:NEW_IDEA", "expectancy after costs -211 rupees per lot (stressed -391)"),
                        ("pos1:NEW_IDEA", "expectancy after costs 150 rupees per lot (stressed 40)")):
        verdict = created[key]["payload"]["backtest_gate"]
        assert verdict["verdict"] == "HOLD" and verdict.get("expectancy") is None, key   # never a current figure
        assert verdict["older_version"]["label"] == LABEL, key
        assert LABEL in verdict["reason"] and figure in verdict["reason"], (key, verdict["reason"])
        assert "never releases" in verdict["reason"], key
        mismatch = [r for r in verdict["reasons"] if r["code"] == "CONFIG_VERSION_MISMATCH"]
        assert len(mismatch) == 1 and LABEL in mismatch[0]["detail"] and figure in mismatch[0]["detail"], key
    assert "T1 59% vs break-even 71%" in created["neg1:NEW_IDEA"]["payload"]["backtest_gate"]["reason"]
    unknown = created["unk1:NEW_IDEA"]["payload"]["backtest_gate"]   # no previous-build cell: nothing invented
    assert "older_version" not in unknown and "previous build" not in unknown["reason"]


def test_the_desk_card_reason_carries_the_previous_build_figure(tmp_path, older_run, monkeypatch):
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    pending = created["pos1:NEW_IDEA"]
    # an older positive figure releases nothing: T-2077 (owner 26 Oct 2026) holds it as having no current figure
    assert pending["status"] == "HELD_BACKTEST"
    assert pending["payload"]["backtest_hold"]["code"] == backtest_gate.NO_FIGURE_HOLD
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        body = client.get("/api/orchestrator/monitor", params={"view": "desk"}).json()
        cards = {r["event_id"]: r for lane in body["queue"].values() if isinstance(lane, list) for r in lane
                 if isinstance(r, dict) and r.get("event_id")}
        assert pending["event_id"] in cards
        # T-2243: a held list row leaves the gate reason out; the Desk case file reads it from GET /inbox/{event_id}
        # (desk-model.js withCaseDetail merges payload.backtest_gate), so that is the card reason the trader sees
        item = client.get(f"/api/orchestrator/inbox/{pending['event_id']}", params={"fresh": "true"}).json()["item"]
        reason = item["payload"]["backtest_gate"]["reason"]
        assert LABEL in reason and "150 rupees per lot" in reason, reason


def test_previous_build_text_states_only_the_figures_it_has():
    text = backtest_gate.previous_build_text({"config_version": OLD, "as_of": "2026-09-30", "expectancy": -5.0})
    assert text.startswith(f"previous build {OLD} (as of 2026-09-30): expectancy after costs -5 rupees per lot")
    assert "stressed" not in text and "T1" not in text and "n None" not in text
