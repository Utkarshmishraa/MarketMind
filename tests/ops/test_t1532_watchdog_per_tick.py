"""T-1532: the host watchdog does less per run (every minute): the redactor loads once per process, ops.conf is read by
the one parser (scripts/mm_policy.py), the decisions readiness probe (a `docker exec`) runs at most every
READY_PROBE_EVERY_S while healthy, and ports and the hotfix lane's per-service facts come from the services.json rows.

Before: redact() re-imported mia/market_observability/redact.py on every call, read_ready() spawned
`docker exec decisions python -c ...` every run, watchdog.ops_conf() was a second ops.conf parser (it cut any '#'),
and scripts/hotfix_plan.py kept OWNED / PY_SUITE / PAGES / ALSO_IN tables outside services.json. No Docker is used.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wd = _load(DOCKER / "watchdog.py", "watchdog_t1532")
hp = _load(ROOT / "scripts" / "hotfix_plan.py", "hotfix_plan_t1532")
SERVICES = json.loads((DOCKER / "services.json").read_text(encoding="utf-8"))["services"]
DECISIONS = [{"name": "marketmind-prod-decisions", "service": "decisions", "status": "running", "health": "healthy"}]


def test_watchdog_redactor_loads_once_per_process(monkeypatch):
    loads = []

    def load(path=wd.REDACT_MODULE):
        loads.append(path)
        return lambda text: text.replace("secret", "[REDACTED]")

    monkeypatch.setattr(wd, "_load_redactor", load)
    monkeypatch.setattr(wd, "_REDACTOR", [])
    assert [wd.redact(f"token secret {i}") for i in range(5)] == [f"token [REDACTED] {i}" for i in range(5)]
    assert len(loads) == 1
    # a redactor that cannot load is also remembered: the text stays withheld, never written raw
    monkeypatch.setattr(wd, "_load_redactor", lambda path=None: loads.append(path) or None)
    monkeypatch.setattr(wd, "_REDACTOR", [])
    assert wd.redact("a") == wd.redact("b") == wd.WITHHELD and len(loads) == 2


def test_watchdog_reads_ops_conf_with_the_one_parser(tmp_path):
    src = (DOCKER / "watchdog.py").read_text(encoding="utf-8")
    assert "def ops_conf" not in src and "conf = POLICY.load_conf()" in src
    assert "FREEZE = (" not in src and "POLICY.freeze_window(conf)" in src
    conf = wd.POLICY.load_conf()
    assert conf["DISK_WARN_GB"] == "20" and conf["RESTART_BACKOFF_SECONDS"] == "0 120 600"
    f = tmp_path / "ops.conf"
    f.write_text('READY_FAIL_LIMIT=4   # minutes\nCLOCK_REFERENCE_URL=https://x.example/#frag\n', encoding="utf-8")
    parsed = wd.POLICY.load_conf(f)
    assert parsed["READY_FAIL_LIMIT"] == "4" and parsed["CLOCK_REFERENCE_URL"] == "https://x.example/#frag"


def test_watchdog_ready_probe_skips_docker_exec_while_healthy():
    calls = []

    def reader(name):
        calls.append(name)
        return {"ready": True, "degraded": [], "degraded_detail": []}

    ids = {"decisions": {"id": "abc123"}}
    state, now = {}, 1_000_000.0
    for tick in range(10):   # ten one-minute runs, the state carried like run() does
        new_state = dict(state)
        assert wd.ready_actions(DECISIONS, wd.cached_ready_reader(state, new_state, ids, now + 60 * tick, reader)) == []
        state = new_state
    assert len(calls) == 2   # minute 0 and minute 5 (READY_PROBE_EVERY_S = 300), not ten docker exec calls
    assert wd.READY_PROBE_EVERY_S == 300


def test_watchdog_ready_probe_reads_again_for_a_new_container_or_a_degraded_body():
    degraded = {"ready": True, "degraded": ["ideas_fast_pass"],
                "degraded_detail": [{"name": "ideas_fast_pass", "reason": "3 fast passes in a row failed"}]}
    calls = []
    body = {"now": {"ready": True, "degraded": []}}

    def reader(name):
        calls.append(name)
        return body["now"]

    state = {}
    new_state = {}
    wd.ready_actions(DECISIONS, wd.cached_ready_reader(state, new_state, {"decisions": {"id": "old"}}, 0.0, reader))
    state = new_state
    new_state = dict(state)   # a deploy recreated decisions: a new id is probed at once
    wd.ready_actions(DECISIONS, wd.cached_ready_reader(state, new_state, {"decisions": {"id": "new"}}, 60.0, reader))
    assert len(calls) == 2
    body["now"] = degraded
    state = {}
    for tick in range(3):   # a degraded body is never trusted from the cache: reported every run
        new_state = dict(state)
        acts = wd.ready_actions(DECISIONS, wd.cached_ready_reader(state, new_state, {"decisions": {"id": "x"}},
                                                                  60.0 * tick, reader))
        assert acts and acts[0]["degraded"] == ["ideas_fast_pass"]
        assert "ready_probe" not in new_state
        state = new_state
    body["now"] = None   # unreadable: not cached either
    new_state = {}
    wd.cached_ready_reader({}, new_state, {"decisions": {"id": "x"}}, 0.0, reader)("d")
    assert "ready_probe" not in new_state


def test_watchdog_ports_come_from_one_place():
    decisions = next(s for s in SERVICES if s["name"] == "decisions")
    compose = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))["services"]
    cmd = [str(x) for x in compose["decisions"]["command"]]
    assert cmd[cmd.index("--port") + 1] == str(decisions["port"])
    assert wd.READY_URL == f"http://127.0.0.1:{decisions['port']}/health/ready"
    env = json.loads((DOCKER / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]
    assert wd.PUBLISHED == {"web": int(env["port"])}
    # no host script carries a loopback address with the production web port or the decisions port
    literal = re.compile(r"(?:127\.0\.0\.1|localhost):(?:%s|%s)(?!\d)" % (env["port"], decisions["port"]))
    hits = []
    for pattern in ("deploy/docker/*.py", "deploy/docker/*.ps1", "deploy/docker/*.sh", "scripts/*.py", "scripts/*.ps1",
                    "scripts/*.sh", "scripts/*.cjs"):
        for p in ROOT.glob(pattern):
            if p.name.endswith(".test.cjs"):
                continue
            hits += [f"{p.relative_to(ROOT).as_posix()}:{n}" for n, line in
                     enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1) if literal.search(line)]
    assert hits == [], hits


def test_hotfix_plan_service_facts_are_the_services_json_rows():
    src = (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")
    assert '"mia/orchestrator/"' not in src and '"/personal-trades"' not in src   # no second per-service table
    assert hp.OWNED == {s["name"]: tuple(s["owns"]) for s in SERVICES}
    assert hp.OWNED["decisions"] == ("mia/orchestrator/", "mia/replay_lab/", "mia/tests/")
    assert hp.ALSO_IN == {"mia/orchestrator/dashboard/alerts-fx.js": "web", "mia/orchestrator/dashboard/desk-format.js": "web",
                          "mia/orchestrator/dashboard/fmt-core.js": "web"}   # T-1724: the alert rules read fmt-core.js
    assert hp.PY_SUITE == {"server": ("mia/server", "tests"), "decisions": ("mia", "orchestrator/tests"),
                           "trades": ("mia", "trade_tracker/tests"), "market-data": ("mia", "insight_data/tests")}
    assert hp.PAGES["web"] == () and hp.PAGES["trades"] == ("/dashboard", "/personal-trades", "/portfolio")
    assert set(hp.PAGES) == set(hp.PY_SUITE) | {"web"}
    for s in SERVICES:   # every owned prefix and also-copied file exists in the repository
        assert all((ROOT / prefix).is_dir() for prefix in s["owns"]), s["name"]
        assert all((ROOT / f).is_file() for f in s.get("also_copies", ())), s["name"]
