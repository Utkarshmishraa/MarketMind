"""T-1357 (owner, 22 Oct 2026 ~15:00): risk.yaml backtest_gate.mode enforce_negative.

Owner: "Yes: families whose backtest expectancy after costs is negative are held from sound and To decide, shown in a
visible 'Held by backtest' section with the numbers; everything else unchanged."

Pinned here: an entry whose verdict carries a negative expectancy after costs is HELD_BACKTEST (never pending, no
alert, listed in the Desk's queue.held with its figures in payload.backtest_hold), and later events of that idea are
held too; a positive cell (ELIGIBLE or not) and the explicit shadow mode keep the shadow routing (T-2077, owner 26
Oct 2026: a verdict with no figure is held too, test_t2077_no_figure_hold.py); a held card is approvable only with a written reason. Old code: enforce_negative was not a mode
(INVALID_MODE, nothing held, no figures).

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network and nothing places
orders.
"""
import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from orchestrator.alerts import facts
from orchestrator.alerts import service as alert_service
from orchestrator.api import create_app
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import (daily, gate_root, good_cell, idea, live_store,  # noqa: F401
                                                   published_families)
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from replay_lab.backtest import gate_store

# the owner's live example of 22 Oct (STAGED_BREAKDOWN): n 406, T1 59% vs break-even 71%, -211 after costs, -391 stressed
NEGATIVE = dict(family="STAGED_BREAKDOWN", n=406, t1_rate=0.59, break_even_t1_rate=0.71, expectancy=-211.0,
                ci_low=-300.0, stressed_expectancy=-391.0, sessions=120)
POSITIVE_UNPROVEN = dict(symbol="Y", family="STAGED_BREAKDOWN", expectancy=150.0, stressed_expectancy=40.0)


@pytest.fixture
def cells(gate_root):   # noqa: F811
    """A second COMPLETE run (the newest) with the eligible X cell, a negative STAGED_BREAKDOWN X cell and a positive
    STAGED_BREAKDOWN Y cell (UNPROVEN family: HOLD verdict, positive figure). Symbol Z has no cell."""
    store = gate_root["store"]
    run_id = store.begin_run(gate_root["version"])
    store.finish_run(run_id, gate_root["version"], [good_cell(), good_cell(**NEGATIVE), good_cell(**POSITIVE_UNPROVEN)],
                     [], trials=1)
    with store.connect() as conn:
        conn.execute("UPDATE runs SET finished_at = ?", ("2026-09-30T13:00:00+00:00",))
    return gate_root


def negative_store(path):
    store = live_store(path)
    for symbol in ("Y", "Z"):
        store.upsert_daily_bars(symbol, daily(2600, -2))
    return store


def by_key(created):
    return {c["payload"]["idea_id"] + ":" + c["payload"]["event_type"]: c for c in created}


def scenario(stop: bool = False):
    neg = idea("STAGED_BREAKDOWN", "PE", idea_id="neg1")
    if stop:
        neg.emit("STOP_HIT", datetime(2026, 10, 1, 11, 30, tzinfo=IST), 42.0, return_pct=-17.65)
    return [idea("INTRADAY_BREAKDOWN", "PE", idea_id="good1"),            # ELIGIBLE, positive
            neg,                                                          # negative expectancy after costs
            idea("STAGED_BREAKDOWN", "PE", idea_id="pos1", symbol="Y"),   # HOLD (UNPROVEN) with a positive figure
            idea("STAGED_BREAKDOWN", "PE", idea_id="unk1", symbol="Z")]   # HOLD without any figure (no cell)


def alert_events(path, event_id):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT action FROM alert_events WHERE producer_ref = ?", (event_id,)).fetchall()
    finally:
        conn.close()


def test_negative_cell_is_held_with_its_figures_and_never_alerts(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    held = created["neg1:NEW_IDEA"]
    assert held["status"] == "HELD_BACKTEST"
    assert held["payload"]["backtest_gate"]["routing"] == "HELD_BACKTEST"
    hold = held["payload"]["backtest_hold"]
    assert hold["code"] == "NEGATIVE_EXPECTANCY_AFTER_COSTS" and hold["mode"] == "enforce_negative"
    assert "-211" in hold["reason"] and "T1 59% vs break-even 71%" in hold["reason"]
    figures = hold["figures"]
    assert {k: figures[k] for k in ("family", "n", "t1_rate", "break_even_t1_rate", "expectancy",
                                    "stressed_expectancy", "sessions", "as_of", "source")} == {
        "family": "STAGED_BREAKDOWN", "n": 406, "t1_rate": 0.59, "break_even_t1_rate": 0.71, "expectancy": -211.0,
        "stressed_expectancy": -391.0, "sessions": 120.0, "as_of": "2026-09-30", "source": "SYMBOL"}
    # held from To decide and from sound: not pending, and the one alert service never makes it an alert
    assert {i["event_id"] for i in store.inbox.items("PENDING_APPROVAL")} == {
        created[k]["event_id"] for k in ("good1:NEW_IDEA", "pos1:NEW_IDEA")}
    assert store.inbox.counts() == {"PENDING_APPROVAL": 2, "HELD_BACKTEST": 2}   # T-2077: unk1 (no cell) held too
    assert facts.from_inbox(store.inbox.get(held["event_id"]), alert_service.inbox_tiers()) is None
    with store.connect() as conn:
        assert alert_service.has_tables(conn)
    assert alert_events(tmp_path / "live.sqlite3", created["good1:NEW_IDEA"]["event_id"])   # the check can see alerts
    assert not [a for a in alert_events(tmp_path / "live.sqlite3", held["event_id"]) if a[0] != "NOT_ALERT"]


def test_positive_expectancy_keeps_the_shadow_routing(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    for key, verdict in (("good1:NEW_IDEA", "ELIGIBLE"), ("pos1:NEW_IDEA", "HOLD")):
        item = created[key]
        assert item["status"] == "PENDING_APPROVAL", key
        assert "backtest_hold" not in item["payload"], key
        assert item["payload"]["backtest_gate"]["verdict"] == verdict, key
        assert item["payload"]["backtest_gate"]["routing"] == "UNCHANGED", key   # exactly the shadow routing
    assert created["pos1:NEW_IDEA"]["payload"]["backtest_gate"]["expectancy"] > 0
    unknown = created["unk1:NEW_IDEA"]   # T-2077 (owner 26 Oct 2026): no figure is held, never released
    assert unknown["status"] == "HELD_BACKTEST" and unknown["payload"]["backtest_gate"].get("expectancy") is None
    assert unknown["payload"]["backtest_hold"]["code"] == backtest_gate.NO_FIGURE_HOLD


def test_pure_rule_holds_a_negative_figure_or_none_at_all():
    hold = lambda v: backtest_gate._holds_entry(v, "enforce_negative")   # noqa: E731
    assert hold({"verdict": "HOLD", "expectancy": -0.01}) is True
    assert hold({"verdict": "HOLD", "expectancy": 0.0}) is False
    assert hold({"verdict": "HOLD", "expectancy": 5.0}) is False                     # positive: shadow routing
    # T-2077 (owner 26 Oct 2026): a HOLD with no figure fails closed
    assert hold({"verdict": "HOLD", "code": "UNPROVEN_FAMILY"}) is True
    assert hold({"verdict": "HOLD", "code": "REGIME_INELIGIBLE", "expectancy": None}) is True
    assert hold({"verdict": "HOLD", "code": "EVALUATION_ERROR"}) is True
    assert hold({"verdict": "HOLD", "expectancy": float("nan")}) is True
    assert hold({"verdict": "N/A"}) is False
    assert backtest_gate._holds_entry({"verdict": "HOLD", "expectancy": 5.0}, "enforce") is True   # enforce as built


def test_later_events_of_a_held_idea_are_held(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    first = by_key(store.save_ideas(scenario(stop=False)))
    later = by_key(store.save_ideas(scenario(stop=True)))          # a later pass: the held idea's stop arrives
    stop = later["neg1:STOP_HIT"]
    assert stop["status"] == "HELD_BACKTEST"
    assert stop["payload"]["backtest_hold"]["held_by_event_id"] == first["neg1:NEW_IDEA"]["event_id"]
    assert facts.from_inbox(store.inbox.get(stop["event_id"]), alert_service.inbox_tiers()) is None


def test_explicit_shadow_holds_nothing(tmp_path, cells, monkeypatch):
    set_mode(monkeypatch, "shadow")
    # four live PE ideas: the T-2014 same-side cap (its own rule, test_t2014_side_cap_and_direction) is off here so
    # this test sees only the backtest gate's shadow routing
    from orchestrator.ideas import direction_arbiter
    monkeypatch.setattr(direction_arbiter, "side_cap_settings",
                        lambda params=None: {"enabled": False, "max_open_same_side": 3})
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario(stop=True)))
    assert {c["status"] for c in created.values()} == {"PENDING_APPROVAL"}
    assert not [c for c in created.values() if "backtest_hold" in c["payload"]]
    assert created["neg1:NEW_IDEA"]["payload"]["backtest_gate"]["routing"] == "UNCHANGED"
    assert created["neg1:NEW_IDEA"]["payload"]["backtest_gate"]["expectancy"] == -211.0


def test_desk_held_list_carries_the_figures_and_approval_needs_a_reason(tmp_path, cells, monkeypatch):
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the held-card rule; the essentials are verified
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce_negative", allow_override=True)
    store = negative_store(tmp_path / "live.sqlite3")
    created = by_key(store.save_ideas(scenario()))
    held, unknown = created["neg1:NEW_IDEA"], created["unk1:NEW_IDEA"]
    settings = make_settings(tmp_path / "live.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        for params in ({}, {"view": "desk"}):
            body = client.get("/api/orchestrator/monitor", params=params).json()
            rows = {r["event_id"]: r for r in body["queue"]["held"]}
            assert set(rows) == {held["event_id"], unknown["event_id"]}, params   # T-2077: no figure is held too
            figures = rows[held["event_id"]]["payload"]["backtest_hold"]["figures"]
            assert (figures["n"], figures["expectancy"], figures["stressed_expectancy"]) == (406, -211.0, -391.0)
            assert held["event_id"] not in {r["event_id"] for r in body["queue"]["items"] + body["queue"]["blocked"]}
        short = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve", json={"override_reason": "x"})
        assert short.status_code == 409 and "override reason" in short.json()["detail"]
        assert store.inbox.get(held["event_id"])["status"] == "HELD_BACKTEST"
        ok = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve",
                         json={"override_reason": "SIMULATED: owner takes the negative family knowingly"})
        assert ok.status_code == 200 and ok.json()["status"] == "APPROVED", ok.text
        assert "OVERRIDE of backtest gate HOLD (backtest expectancy after costs -211" in ok.json()["decision_note"]


def test_mode_switch_keeps_the_gate_cache_valid():
    """enforce_negative is routing policy: it hashes like shadow, so switching keeps the nightly cache valid."""
    base = {"mode": "shadow", "allow_override": False, "min_trades": 200}
    assert gate_store._verdict_inputs({**base, "mode": "enforce_negative", "allow_override": True}) == base
    assert "enforce_negative" in backtest_gate.MODES
