"""T-1890: a config read that raises fails closed with its reason; it never crashes IdeaStore.initialize / save_ideas.

Root cause (T-921 probe, 25 Oct): ``rule_version.versions()`` was called unguarded in ``save_ideas``, and
``monitor.load_monitoring`` let a ``load_params`` error escape as a plain exception, which ``initialize`` (catching only
``MonitoringConfigError``) did not handle."""
from __future__ import annotations

import pytest

import orchestrator.ideas.params as params_module
from orchestrator import rule_version
from orchestrator.ideas import monitor
from orchestrator.tests.test_idea_lifecycle_t252 import (ACTIVATED, IDEA, STOP, WATCH, make, session_clock,  # noqa: F401
                                                          store)


def _boom(*_a, **_k):
    raise RuntimeError("disk read failed")


def test_unreadable_ideas_config_skips_the_backlog_lapse_with_its_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(params_module, "load_params", _boom)
    with pytest.raises(monitor.MonitoringConfigError, match="unreadable: RuntimeError: disk read failed"):
        monitor.load_monitoring()
    s = store(tmp_path)   # initialize fails closed: nothing lapses, the store still opens
    assert s.save_ideas([make("A", [WATCH, IDEA], "PENDING")]) is not None


def test_unavailable_rule_versions_stamp_unversioned_with_the_reason(tmp_path, monkeypatch):
    s = store(tmp_path)
    monkeypatch.setattr(rule_version, "versions", _boom)
    s.save_ideas([make("A", [WATCH, IDEA, ACTIVATED, STOP], "CLOSED")])
    assert s.last_save["rule_versions_unavailable"] == "RuntimeError: disk read failed"
    with s.connect() as conn:
        stamps = {row[0] for row in conn.execute("SELECT rule_version FROM idea_events WHERE idea_id = 'A'")}
    assert stamps == {"UNVERSIONED:STAGED_BREAKOUT"}
