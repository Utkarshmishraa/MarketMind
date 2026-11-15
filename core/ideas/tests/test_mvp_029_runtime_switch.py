"""T-3299 MM-MVP-003 + 029: one runtime on / off switch per option-lane scenario (core/ideas/runtime_switches.py).

Owner decision 12 Nov 2026 18:45: "OFF only in session" -- a scenario can be switched OFF from the app at any time;
switching it ON is refused inside the change freeze (shared.session.change_freeze, deploy/ops.conf FREEZE_START /
FREEZE_END on a trading day) and allowed after. The switch is laid over option_lane.scenarios.entries before
registry.load, never changes a scenario's config hash, and an unreadable store gives the config value (fail closed).
Fails on the old code: no scenario.<ID> switch existed (KeyError / 404) and the config's ``enabled`` was the only
value. Fixed clock (ideas.clock.ManualClock), temp SQLite store, the real config; nothing reaches a service.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from ideas import clock as clk, runtime_switches
from ideas.ideas.option_lane.scenarios import registry
from shared.contracts.ideas_params import load_params
from ideas.storage import Repository
from shared.observability.service_token import LOOPBACK_WRITE_HEADER

IST = shared.session.IST
DAY = date(2026, 11, 18)   # a Wednesday of the verified calendar (asserted below)


def _at(day: date, hours: int, minutes: int) -> datetime:
    return datetime(day.year, day.month, day.day, hours, minutes, tzinfo=IST)


def _in_session() -> datetime:
    """An instant inside today's change freeze as the one hold rule resolves it (no time written in this test)."""
    frozen = shared.session.change_freeze(_at(DAY, 12, 0))
    start = datetime.strptime(frozen["start"], "%H:%M").time()
    return _at(DAY, start.hour, start.minute) + timedelta(minutes=30)


def _after_close() -> datetime:
    end = datetime.strptime(shared.session.change_freeze(_at(DAY, 12, 0))["end"], "%H:%M").time()
    return _at(DAY, end.hour, end.minute) + timedelta(minutes=30)


@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    r = Repository(tmp_path / "s.sqlite3")
    ensure_persistence_schema(r.database_path)
    runtime_switches.bind(r)
    yield r
    runtime_switches.bind(None)


def _book():
    return registry.load(runtime_switches.apply(load_params()))


def _entries():
    return load_params()["option_lane"]["scenarios"]["entries"]


def _on_and_off():
    """(an entry the config has ON, one it has OFF)."""
    entries = _entries()
    on = next(sid for sid, e in entries.items() if e.get("enabled") is True)
    off = next(sid for sid, e in entries.items() if e.get("enabled") is False)
    return on, off


def test_the_day_is_a_trading_day_with_a_freeze_window():
    assert shared.session.load().day_state(DAY) == shared.session.OPEN
    assert shared.session.change_freeze(_in_session())["held"] is True
    assert shared.session.change_freeze(_after_close())["held"] is False


def test_off_in_session_works_and_keeps_the_config_hash(repo):
    on, _ = _on_and_off()
    asyncio.run(runtime_switches.refresh())
    before = _book().scenarios[on]
    assert before.enabled is True
    with clk.use(clk.ManualClock(_in_session())):
        row = runtime_switches.set_switch(repo, runtime_switches.SCENARIO_PREFIX + on, "off", "owner on this PC")
    assert row["value"] is False and row["previous"] is True and row["set_by"] == "owner on this PC"
    after = _book().scenarios[on]
    assert after.enabled is False
    assert after.config_hash == before.config_hash          # the switch is never part of the scenario's content
    assert _entries()[on]["enabled"] is True                # the config file is untouched


def test_on_in_session_is_refused_with_a_plain_reason(repo):
    _, off = _on_and_off()
    name = runtime_switches.SCENARIO_PREFIX + off
    with clk.use(clk.ManualClock(_in_session())):
        with pytest.raises(runtime_switches.SwitchRefused) as refused:
            runtime_switches.set_switch(repo, name, "on", "owner on this PC")
    why = str(refused.value)
    assert "only outside market hours" in why and "Switching off works at any time" in why
    frozen = shared.session.change_freeze(_in_session())
    assert f"after {frozen['end']} IST" in why             # the window as the one hold rule reads it
    assert runtime_switches.view()[name]["source"] == runtime_switches.FILE   # nothing stored
    assert _book().scenarios[off].enabled is False


def test_on_in_session_is_a_409_through_the_route(repo):
    _, off = _on_and_off()
    app = FastAPI()
    app.include_router(runtime_switches.build_router(repo))
    with clk.use(clk.ManualClock(_in_session())), TestClient(app) as client:
        got = client.post(f"/api/ideas/ui-prefs/switches/{runtime_switches.SCENARIO_PREFIX}{off}", json={"value": True},
                          headers={LOOPBACK_WRITE_HEADER: "1"})
        assert got.status_code == 409 and "only outside market hours" in got.json()["detail"]
        shown = client.get("/api/ideas/ui-prefs/switches").json()["switches"][runtime_switches.SCENARIO_PREFIX + off]
    assert shown["value"] is False and shown["kind"] == "scenario" and shown["label"] == _entries()[off]["name"]


def test_on_after_the_close_works_and_keeps_the_config_hash(repo):
    _, off = _on_and_off()
    before = _book().scenarios[off]
    with clk.use(clk.ManualClock(_after_close())):
        row = runtime_switches.set_switch(repo, runtime_switches.SCENARIO_PREFIX + off, "on", "owner on this PC")
    assert row["value"] is True and row["previous"] is False
    after = _book().scenarios[off]
    assert after.enabled is True and after.config_hash == before.config_hash


def test_a_broken_store_gives_the_config_value(repo):
    _, off = _on_and_off()
    name = runtime_switches.SCENARIO_PREFIX + off
    with clk.use(clk.ManualClock(_after_close())):
        runtime_switches.set_switch(repo, name, "on", "owner on this PC")
    assert _book().scenarios[off].enabled is True
    # a bad row (never written by set_switch) is not used: the config value applies
    with repo.connect() as c:
        c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES (?, ?, ?, ?)",
                  (runtime_switches.PREF_PREFIX + name, json.dumps({"value": "maybe"}), "2026-11-18T11:00:00+00:00", "x"))
    asyncio.run(runtime_switches.refresh())
    assert _book().scenarios[off].enabled is False
    # back to a good ON row, then a store that cannot be read: the scenario drops to the config value (OFF), fail closed
    with clk.use(clk.ManualClock(_after_close())):
        runtime_switches.set_switch(repo, name, "on", "owner on this PC")
    assert _book().scenarios[off].enabled is True

    class Broken:
        def connect(self):
            raise OSError("disk unreadable")

    runtime_switches._state["repo"] = Broken()   # the store breaks under a running service (the snapshot is kept)
    asyncio.run(runtime_switches.refresh())
    assert _book().scenarios[off].enabled is False
    assert runtime_switches.view()[name]["source"] == runtime_switches.FILE


def test_an_unknown_scenario_is_not_a_switch(repo):
    with pytest.raises(KeyError):
        runtime_switches.set_switch(repo, runtime_switches.SCENARIO_PREFIX + "NOPE", "off", "owner on this PC")
