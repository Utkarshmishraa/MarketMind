"""T-1495: one service list, deploy/docker/services.json, read by every script that needs the stack's service names.

Before, the eight names were copied into Run-Docker.ps1 (ValidateSet, AllServices, DevServices, CaptureServices),
mm.ps1 (KnownServices, the hotfix list and its usage text), go_no_go.py, hotfix_plan.py, watchdog.py,
Test-DeployImages.ps1 and six ops tests, so a new or retired service had to be edited in a dozen places.
"""
import json
import re
from pathlib import Path

import yaml

from stack_compose import stack_services   # T-2123: both compose projects

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
SERVICES = json.loads((DOCKER / "services.json").read_text(encoding="utf-8"))["services"]
NAMES = [s["name"] for s in SERVICES]
COMPOSE = stack_services()   # T-2123: the app project and the collector's own project

READERS = ["deploy/docker/Run-Docker.ps1", "scripts/mm.ps1", "scripts/go_no_go.py", "scripts/hotfix_plan.py",
           "deploy/docker/watchdog.py", "deploy/docker/tests/Test-DeployImages.ps1"]


def test_services_list_rows_are_well_formed():
    assert len(NAMES) == len(set(NAMES)) and NAMES
    for s in SERVICES:
        assert {"name", "tier", "capture", "dev", "restart", "owns"} <= set(s), s
        # T-1532: the hotfix lane's per-service facts and the probe port live in the row, nothing else
        # T-2123: health_reads = the post-deploy check's key GET reads (the browser smoke's pages are gone)
        assert set(s) <= {"name", "tier", "capture", "dev", "restart", "owns", "py_suite", "health_reads",
                          "port", "project", "emergency_hotfix"}, s
        assert all(r.startswith("/") for r in s.get("health_reads", [])), s["name"]
        assert s["tier"] in (1, 3) and isinstance(s["capture"], bool) and isinstance(s["dev"], bool)
        # T-1519: what a restart does and costs, shown on System > Health before the owner restarts the service
        assert isinstance(s["restart"], str) and 20 <= len(s["restart"]) <= 300, s["name"]
        if s["capture"]:
            assert s["restart"].startswith("Capture service:") and "lost" in s["restart"], s["name"]


def test_services_list_and_compose_agree():
    assert set(NAMES) == set(COMPOSE)
    for s in SERVICES:   # tier 3 = on demand = behind a compose profile; tier 1 = always starts with the stack
        assert ("profiles" in COMPOSE[s["name"]]) == (s["tier"] == 3), s["name"]


def test_services_list_keeps_the_safety_properties():
    # T-1130: the capture services are never rebuilt in session; T-1137: the dev stack has no jobs (Kite archive) and no ai
    assert {s["name"] for s in SERVICES if s["capture"]} == {"live-signals", "jobs", "market-data"}   # T-2105: its Recorder
    assert not {s["name"] for s in SERVICES if s["dev"]} & {"jobs", "ai"}
    # T-2208: the owner-approved in-session emergency hotfix is market-data's only; never the collector, never jobs
    assert {s["name"] for s in SERVICES if s.get("emergency_hotfix")} == {"market-data"}


def test_services_list_readers_read_it_and_hold_no_copy():
    many = re.compile(r"""['"](%s)['"]""" % "|".join(map(re.escape, NAMES)))
    copies = []
    for rel in READERS + [p.relative_to(ROOT).as_posix() for p in (ROOT / "tests" / "ops").glob("test_*.py")
                          if p.name != Path(__file__).name]:
        text = (ROOT / rel).read_text(encoding="utf-8-sig")
        for n, line in enumerate(text.splitlines(), 1):
            if len(set(many.findall(line))) >= 5:   # five or more service names on one line = a copy of the list
                copies.append(f"{rel}:{n}")
        if rel in READERS:
            assert "services.json" in text or "Services.ps1" in text, rel
    assert not copies, f"service-name arrays outside services.json/compose.yaml: {copies}"


def test_services_list_python_readers_derive_the_same_sets():
    import importlib.util

    def load(path, name):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    hp = load(ROOT / "scripts" / "hotfix_plan.py", "hp_t1495")
    wd = load(DOCKER / "watchdog.py", "wd_t1495")
    assert set(hp.CAPTURE) == {"live-signals", "jobs", "market-data"}
    assert set(hp.HOTFIXABLE) == {s["name"] for s in SERVICES if s["tier"] == 1 and not s["capture"]}
    assert wd.ON_DEMAND == {"ai"}


def test_services_list_hotfix_usage_text_comes_from_the_list():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    assert "usage: hotfix <sha> <service>   ($((Get-MmServices -Kind hotfixable) -join ', '))" in mm
    helper = (DOCKER / "Services.ps1").read_text(encoding="utf-8")
    assert "'hotfixable' { $rows | Where-Object { [int]$_.tier -eq 1 -and -not $_.capture } }" in helper
