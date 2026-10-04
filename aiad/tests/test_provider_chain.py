"""Provider order: Claude/Codex CLIs (opt-in per machine) with local Qwen, limits, fallbacks, shadow comparison."""
import json
import os
import stat
import threading

import pytest

from aiad.intelligence import runner
from aiad.intelligence.comparison import summary
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.providers import cli_agents
from aiad.providers.cli_agents import CloudAnswer
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_intelligence_market import FIXTURE, GOOD, NOW
from tests.test_phase2 import ollama, snap


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def fake_cloud(monkeypatch, answers: dict):
    asked = []

    def ask(name, prompt, timeout=None):
        asked.append(name)
        value = answers[name]
        return CloudAnswer(name, None, value, "simulated", 0.1) if value in {"RATE_LIMITED", "TIMEOUT", "UNAVAILABLE"} \
            else CloudAnswer(name, value, None, "ok", 0.2)
    monkeypatch.setattr(cli_agents, "ask", ask)
    return asked


def run(conn, replies, providers, bodies=None):
    bodies = bodies if bodies is not None else []
    t = ollama(capture_handler([json.dumps(r) if isinstance(r, dict) else r for r in replies], bodies))
    req = IntelligenceRequest(domain="market", task="explain_decision", context=FIXTURE)
    return run_intelligence(req, conn, now=NOW, transport=t, snap=snap(12), providers=providers), bodies


def test_limited_provider_is_skipped_and_the_next_one_answers(conn, monkeypatch):
    asked = fake_cloud(monkeypatch, {"claude": "RATE_LIMITED", "codex": json.dumps(GOOD)})
    r, bodies = run(conn, [GOOD], ["claude", "codex", "local"])
    assert r.status == "ok" and asked == ["claude", "codex"] and bodies == []  # local not needed
    path = [(m.model_id, m.location, m.outcome, m.failure_type) for m in r.model_path]
    assert path == [("claude-cli", "cloud", "error", "RATE_LIMITED"), ("codex-cli", "cloud", "pass", None)]


def test_invalid_cloud_answers_fall_back_to_local(conn, monkeypatch):
    fake_cloud(monkeypatch, {"claude": "You should buy NIFTY now."})
    r, bodies = run(conn, [GOOD], ["claude", "local"])
    assert r.status == "ok" and len(bodies) == 1
    assert [m.location for m in r.model_path] == ["cloud", "local"]


def test_cloud_after_local_answers_when_local_fails(conn, monkeypatch):
    fake_cloud(monkeypatch, {"claude": json.dumps(GOOD)})
    r, _ = run(conn, ["not json", "still not json", "nope"], ["local", "claude"])
    assert r.status == "ok" and r.model_path[-1].model_id == "claude-cli"


def test_default_order_is_local_only(monkeypatch):
    monkeypatch.delenv("AIAD_ANALYSIS_PROVIDERS", raising=False)
    assert cli_agents.provider_order() == ["local"] and not cli_agents.cloud_enabled()
    monkeypatch.setenv("AIAD_ANALYSIS_PROVIDERS", "claude, bogus ,local")
    assert cli_agents.provider_order() == ["claude", "local"]


def test_local_shadow_records_agreement_for_the_cutover_decision(conn, monkeypatch):
    fake_cloud(monkeypatch, {"claude": json.dumps(GOOD)})
    original = runner.run_intelligence

    def local_only(req, c, providers=None, **kw):  # the shadow thread's local run, served by fake Ollama
        t = ollama(capture_handler([json.dumps(GOOD)], []))
        return original(req, c, now=NOW, transport=t, snap=snap(12), providers=["local"])
    r, _ = run(conn, [], ["claude", "local"])  # shadow off: nothing recorded yet
    assert summary(conn)["comparisons"] == 0
    monkeypatch.setenv("AIAD_LOCAL_SHADOW", "1")
    monkeypatch.setattr(runner, "run_intelligence", local_only)
    runner._shadow_local(IntelligenceRequest(domain="market", task="explain_decision", context=FIXTURE), conn, r,
                         ["claude", "local"])
    for t in threading.enumerate():
        if t.name == "aiad-local-shadow":
            t.join(timeout=30)
    s = summary(conn)
    assert s["comparisons"] == 1 and s["local_answer_rate"] == 1.0
    assert s["contradictions_presence_agreement"] == 1.0


def _fake_cli(tmp_path, name, script):
    path = tmp_path / name
    path.write_text("#!/bin/sh\ncat >/dev/null\n" + script)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell scripts")
def test_cli_wrapper_reads_answers_and_detects_limits(tmp_path, monkeypatch):
    ok = _fake_cli(tmp_path, "claude-ok", "echo '{\"result\": \"OK\", \"is_error\": false}'\n")
    limited = _fake_cli(tmp_path, "claude-limit",
                        "echo '{\"result\": \"You have hit your usage limit. resets 9pm\", \"is_error\": true}'\nexit 1\n")
    codex_limited = _fake_cli(tmp_path, "codex-limit", "echo 'ERROR: 429 Too Many Requests' >&2\nexit 1\n")
    monkeypatch.setenv("AIAD_CLAUDE_CMD", str(ok))
    assert cli_agents.ask("claude", "hi").text == "OK"
    monkeypatch.setenv("AIAD_CLAUDE_CMD", str(limited))
    assert cli_agents.ask("claude", "hi").failure == "RATE_LIMITED"
    monkeypatch.setenv("AIAD_CODEX_CMD", str(codex_limited))
    assert cli_agents.ask("codex", "hi").failure == "RATE_LIMITED"
    monkeypatch.setenv("AIAD_CODEX_CMD", str(tmp_path / "missing"))
    assert cli_agents.ask("codex", "hi").failure == "UNAVAILABLE"
