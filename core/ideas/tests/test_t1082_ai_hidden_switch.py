"""T-1082 (owner 1 Nov 2026): one owner-only switch hides every AI element of the trader's pages for a client demo.
It is a runtime switch like the option-bar ones (core/ideas/runtime_switches.py): default off from core/config/ideas.yaml,
the owner's newest ui_prefs row wins, only the owner writes, and the read re-reads the store so a page sees the owner's
value even before the first pass after a restart. Fails on the old code: no ``ai_hidden`` switch (404 on the write,
KeyError on the read). Temporary database only; nothing reaches a service, no order path."""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ideas import runtime_switches
from shared.contracts.ideas_params import load_params
from shared.observability.service_token import HEADER, LOOPBACK_WRITE_HEADER


def test_the_switch_defaults_off_and_takes_on_or_off_only():
    assert load_params()["ai_hidden"] is False
    assert runtime_switches.CHOICES["ai_hidden"] == (True, False)
    assert runtime_switches._parse("ai_hidden", "on") is True and runtime_switches._parse("ai_hidden", "off") is False
    with pytest.raises(ValueError):
        runtime_switches._parse("ai_hidden", "maybe")


def test_only_the_owner_flips_it_and_every_reader_sees_it_at_once():
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    with tempfile.TemporaryDirectory() as directory:
        try:
            with TestClient(create_app(make_settings(Path(directory) / "api.sqlite3", insight=False))) as client:
                path = "/api/ideas/ui-prefs/switches/ai_hidden"
                owner = {HEADER: client.headers[HEADER], LOOPBACK_WRITE_HEADER: "1"}
                client.headers.pop(LOOPBACK_WRITE_HEADER)
                first = client.get("/api/ideas/ui-prefs/switches").json()["switches"]["ai_hidden"]
                assert first["value"] is False and first["source"] == runtime_switches.FILE
                assert client.post(path, json={"value": True}).status_code == 403          # a viewer never writes
                saved = client.post(path, json={"value": True}, headers=owner)
                assert saved.status_code == 200 and saved.json()["value"] is True and saved.json()["previous"] is False
                runtime_switches._state["rows"] = {}                                    # a restart: the snapshot is empty
                again = client.get("/api/ideas/ui-prefs/switches").json()["switches"]["ai_hidden"]
                assert again["value"] is True and again["source"].startswith("owner")   # the read re-reads the store
        finally:
            runtime_switches.bind(None)
