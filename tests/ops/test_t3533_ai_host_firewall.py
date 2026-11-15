"""T-3533 (owner 15 Nov 2026: a firewall rule): the ai container may reach the Windows host only on Ollama's port.

Measured 15 Nov with a throwaway network on this PC's Docker Desktop: host.docker.internal:4000 (the web app, which reads
Host 127.0.0.1:4000 as the owner), :11434 and :445 all open from a container; with deploy/docker/ai_host_firewall.sh on
its bridge 4000 and 445 refused, 11434, DNS and the internet still open.

Old code: no rule, no deploy step and no post-deploy check (these tests fail: no script, no module, no ``reach``). The
shell script runs here against a recording fake ``iptables`` (no Docker, no network); the post-deploy probe gets a fake
``docker exec``."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
SCRIPT = DOCKER / "ai_host_firewall.sh"
MODULE = DOCKER / "AiHostFirewall.ps1"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pdc = _load("post_deploy_check_t3533", ROOT / "scripts" / "post_deploy_check.py")


# ── the rule (the shell script, run against a fake iptables) ───────────────────────────────────────────────────────────
FAKE_IPTABLES = """#!/bin/sh
echo "$*" >> "$LOG"
if [ "$1" = "-S" ]; then
    echo "-N DOCKER-USER"
    echo "-A DOCKER-USER -i br-oldoldoldold -j MM-AI-HOST"
    echo "-A DOCKER-USER -i eth0 -j ACCEPT"
fi
"""


def test_the_rule_lets_only_ollama_through_to_the_host_and_replaces_old_jumps(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "iptables").write_text(FAKE_IPTABLES, encoding="utf-8")
    (fake / "iptables").chmod(0o755)
    log = tmp_path / "calls.txt"
    env = {"PATH": f"{fake}:/usr/bin:/bin", "LOG": str(log)}
    done = subprocess.run(["sh", str(SCRIPT), "MM-AI-HOST", "192.168.65.254", "11434", "br-aaaa", "br-bbbb"],
                          env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls[:2] == ["-N MM-AI-HOST", "-F MM-AI-HOST"]                     # rebuilt on every run (idempotent)
    rules = [c for c in calls if c.startswith("-A MM-AI-HOST")]
    assert rules[0] == "-A MM-AI-HOST -p tcp -d 192.168.65.254 --dport 11434 -j RETURN"   # Ollama first
    refused = {c.split(" -d ")[1].split()[0] for c in rules[1:]}
    assert refused == {"192.168.65.254/32", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                       "169.254.0.0/16"}
    assert all(c.endswith(("--reject-with tcp-reset", "--reject-with icmp-port-unreachable")) for c in rules[1:])
    assert "-D DOCKER-USER -i br-oldoldoldold -j MM-AI-HOST" in calls          # a recreated network's old jump goes
    jumps = [c for c in calls if c.startswith("-I DOCKER-USER")]
    assert jumps == ["-I DOCKER-USER 1 -i br-aaaa -j MM-AI-HOST", "-I DOCKER-USER 1 -i br-bbbb -j MM-AI-HOST"]
    assert calls.index(jumps[0]) > calls.index(rules[-1])                      # the chain is whole before any jump


def test_the_rule_refuses_to_run_without_a_bridge(tmp_path):
    done = subprocess.run(["sh", str(SCRIPT), "MM-AI-HOST", "192.168.65.254", "11434"],
                          env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    assert done.returncode == 2


# ── the deploy step (wiring and values agree with compose) ─────────────────────────────────────────────────────────────
def test_the_guarded_networks_and_port_are_the_ai_services_own():
    module = MODULE.read_text(encoding="utf-8")
    compose = yaml.safe_load((DOCKER / "compose.yaml").read_text(encoding="utf-8"))
    overlay = yaml.safe_load((DOCKER / "compose.ai-always.yaml").read_text(encoding="utf-8"))
    nets = {**compose["networks"], **overlay["networks"]}
    routed = {n for n in set(compose["services"]["ai"]["networks"]) | set(overlay["services"]["ai"]["networks"])
              if not nets[n].get("internal")}
    assert routed == {"ollama-egress", "ai-egress"}
    assert "$MmAiFirewallNetworks = @('ollama-egress', 'ai-egress')" in module
    assert compose["services"]["ai"]["environment"]["AIAD_OLLAMA_URL"] == "http://host.docker.internal:11434"
    assert "$MmAiFirewallPort = 11434" in module and pdc.OLLAMA_PORT == 11434
    assert "alpine@sha256:" in module                                          # a pinned helper image
    assert "docker stop $AiContainer" in module                                # fail closed: ai stops, trading untouched


def test_every_production_up_and_ai_on_applies_it():
    runner = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert ". (Join-Path $PSScriptRoot 'AiHostFirewall.ps1')" in runner
    up = runner[runner.index('if ($composeExit -ne 0) { throw'):]
    assert up.index("Set-MmAiHostFirewall") < up.index("if ($Action -eq 'up') {")
    assert "if ($Action -eq 'up' -and $Stack -eq 'prod')" in up[:up.index("Set-MmAiHostFirewall")]
    started = runner.index("up --detach --no-build @AiServices")                # ai-on's own compose up
    assert started < runner.index("Set-MmAiHostFirewall", started) < runner.index("AI is on: the ai service", started)


# ── the post-deploy check (from inside the ai container) ───────────────────────────────────────────────────────────────
def fake_exec(stdout: str, code: int = 0):
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return SimpleNamespace(returncode=code, stdout=stdout)
    return run, seen


def test_the_check_fails_while_ai_reaches_the_web_port():
    run, seen = fake_exec("4000 open\n11434 open\n")
    why = pdc.ai_host_reach("marketmind-prod-ai", 4000, run=run, host_open=lambda h, p: True)
    assert why and "4000" in why
    assert seen[0][:4] == ["docker", "exec", "marketmind-prod-ai", "python"] and seen[0][-2:] == ["4000", "11434"]


def test_the_check_passes_with_the_web_port_refused_and_ollama_open():
    run, _ = fake_exec("4000 closed\n11434 open\n")
    assert pdc.ai_host_reach("c", 4000, run=run, host_open=lambda h, p: True) is None


def test_ollama_refused_from_ai_fails_only_while_it_answers_on_the_host():
    run, _ = fake_exec("4000 closed\n11434 closed\n")
    assert "11434" in pdc.ai_host_reach("c", 4000, run=run, host_open=lambda h, p: True)
    assert pdc.ai_host_reach("c", 4000, run=run, host_open=lambda h, p: False) is None   # Ollama stopped: no fault


def test_a_probe_without_an_answer_is_a_failure():
    run, _ = fake_exec("", code=1)
    assert pdc.ai_host_reach("c", 4000, run=run, host_open=lambda h, p: True)


def test_the_deploy_check_runs_it_for_ai_on_the_web_port_of_the_base():
    asked = []

    def reach(container, port):
        asked.append((container, port))
        return "ai reaches the Windows host's port 4000 (the AI host firewall is missing)"
    rows = {"ai": {"health_reads": []}}
    result = pdc.check(["ai"], "http://127.0.0.1:4000", "marketmind-prod", "none", 0, rows,
                       health=lambda name: "healthy", reach=reach, sleep=lambda s: None)
    assert asked == [("marketmind-prod-ai", 4000)]
    assert not result["ok"] and "firewall" in result["problems"]["ai"]
