"""T-2430 (owner 31 Oct 2026): the live option-bar switches (option_bars_source, option_bars_lease_picks) are flipped by
the owner in session with no deploy: the newest ui_prefs row wins over core/config/ideas.yaml, every pass re-reads it,
only the owner writes (service token + the web proxy's owner marker), and /api/ideas/list/status shows the effective
value with its source. Fails on the old code: no runtime_switches module, no route, the passes read the yaml only.
Fake Kite and a temporary database only; nothing reaches a service, no order path."""
from __future__ import annotations

import asyncio
import json
import tempfile
from datetime import timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ideas import bar_source, runtime_switches
from shared.observability.service_token import HEADER, LOOPBACK_WRITE_HEADER
from shared.contracts.ideas_params import load_params
from ideas.ideas.pacing import PassTuning
from ideas.ideas.stream_leases import pick_lease_max
from ideas.storage import Repository
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    r = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(r.database_path)
    runtime_switches.bind(r)
    yield r
    runtime_switches.bind(None)


def _write_row(repo, name, value, by="owner on this PC"):
    """A row as the POST writes it, straight into the store (as the web process would, behind the pass's back)."""
    with repo.connect() as c:
        c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES (?, ?, ?, ?)",
                  (runtime_switches.PREF_PREFIX + name, json.dumps({"value": value, "previous": None}),
                   "2026-11-02T04:00:00+00:00", by))


def test_the_yaml_default_applies_when_no_override_is_set(repo):
    asyncio.run(runtime_switches.refresh())
    yaml = load_params()
    view = runtime_switches.view()
    for name in ("option_bars_source", "option_bars_lease_picks"):
        assert view[name]["value"] == yaml[name] and view[name]["source"] == runtime_switches.FILE
        assert view[name]["set_at"] is None and view[name]["set_by"] is None
    assert runtime_switches.apply(load_params())["option_bars_source"] == yaml["option_bars_source"]


def test_an_override_switches_the_source_on_the_next_pass_without_a_restart(tmp_path, monkeypatch, repo):
    service, _, _ = build_service(tmp_path / "svc", symbols=4, watch=2, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    at = at_ist(SESSION, "11:00").astimezone(UTC)
    yaml = load_params()
    asyncio.run(service.fast_pass(at))
    assert service.option_bars == bar_source.option_bars_source(yaml) == bar_source.STREAM   # the file's value
    _write_row(repo, "option_bars_source", "kite_history")         # the owner flips it; the same process keeps running
    _write_row(repo, "option_bars_lease_picks", False)
    asyncio.run(service.fast_pass(at))
    assert service.option_bars == bar_source.KITE_HISTORY                       # old code: still stream
    assert service.state["timeliness"]["option_bars_source"] == bar_source.KITE_HISTORY
    assert pick_lease_max(service.params()) == 0 and pick_lease_max(yaml) > 0   # the pick reader follows it too
    _write_row(repo, "option_bars_source", "measure")
    asyncio.run(service.slow_pass(at))
    assert service.option_bars == bar_source.MEASURE                            # the slow pass reads it as well


def test_an_unknown_value_is_refused_and_nothing_changes(repo):
    with pytest.raises(ValueError):
        runtime_switches.set_switch(repo, "option_bars_source", "engine", "owner on this PC")
    with pytest.raises(ValueError):
        runtime_switches.set_switch(repo, "option_bars_lease_picks", "maybe", "owner on this PC")
    assert runtime_switches.view()["option_bars_source"]["source"] == runtime_switches.FILE


def test_only_the_owner_writes_and_the_status_shows_the_effective_value():
    """The test client sends the service token and the owner marker by default (service_token_setup.py); the refusals
    take them off, as a viewer's (proxied, no owner marker) or a forged (no token) request arrives."""
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    with tempfile.TemporaryDirectory() as directory:
        try:
            with TestClient(create_app(make_settings(Path(directory) / "api.sqlite3", insight=False))) as client:
                path = "/api/ideas/ui-prefs/switches/option_bars_source"
                owner = {HEADER: client.headers[HEADER], LOOPBACK_WRITE_HEADER: "1"}
                client.headers.pop(LOOPBACK_WRITE_HEADER)
                assert client.get("/api/ideas/ui-prefs/switches").json()["switches"]["option_bars_source"]["value"] \
                    == load_params()["option_bars_source"]                            # a viewer reads
                refused = client.post(path, json={"value": "measure"})                # proxied, not the owner
                assert refused.status_code == 403 and refused.json()["detail"] == "View only from this device"
                client.headers.pop(HEADER)
                assert client.post(path, json={"value": "measure"}).status_code == 401   # no service token
                status = client.get("/api/ideas/list/status").json()
                assert status["timeliness"]["bar_source"]["switches"]["option_bars_source"]["source"] \
                    == runtime_switches.FILE                                          # the refused writes stored nothing
                saved = client.post(path, json={"value": "measure"}, headers=owner)
                assert saved.status_code == 200
                assert saved.json().items() >= {"value": "measure", "previous": load_params()["option_bars_source"],
                                                "set_by": "owner on this PC"}.items() and saved.json()["set_at"]
                assert client.post(path, json={"value": "fast"}, headers=owner).status_code == 422
                assert client.post("/api/ideas/ui-prefs/switches/anything", json={"value": "on"},
                                   headers=owner).status_code == 404
                shown = client.get("/api/ideas/list/status").json()["timeliness"]["bar_source"]["switches"]
                assert shown["option_bars_source"]["value"] == "measure"              # old code: KeyError
                assert shown["option_bars_source"]["source"].startswith("owner")
                assert shown["option_bars_lease_picks"]["source"] == runtime_switches.FILE
        finally:
            runtime_switches.bind(None)
