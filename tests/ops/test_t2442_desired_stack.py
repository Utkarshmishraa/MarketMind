"""T-2442 (reliability review 30 Oct 2026, fix A): ONE desired-stack record (local-data/deploy-smoke/desired.json, per
service the commit that should run) written only by scripts/mm.ps1 deploy / rollback / hotfix, and ONE deploy lock
(deploy.lock). The morning start (rest_cycle.do_start -> scripts/mm.ps1 start-desired) and the watchdog read them.

Fails on the old code: the morning start took last-good.txt for every service (after a web hotfix that commit had only a
web image: a rebuild or "image missing", and on 30 Oct the watchdog's start undid the hotfix), and nothing stopped the
watchdog's start or the night rest while a deploy was still checking its result.

Fixed clocks, fake host, temporary folders: no Docker, no process started, no secret read. The PowerShell side (the
record writer, the lock, the pre-flight, a deploy into a resting stack) is deploy/docker/tests/Test-DesiredStack.ps1,
run here on Windows."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t2442", DOCKER / "rest_cycle.py")
APP = [s for s in rc.TIER1 if s not in rc.FEED]


def record(smoke: Path, services: dict[str, str], name: str = "desired.json") -> None:
    """A record as DesiredStack.ps1 Set-MmDesiredStack writes it."""
    smoke.mkdir(parents=True, exist_ok=True)
    body = {"record": "app", "state": "running",
            "services": {k: {"sha8": v, "by": "deploy/gate", "at": "2026-10-30T20:00:00+05:30", "why": "test"}
                         for k, v in services.items()},
            "updated": {"at": "2026-10-30T20:00:00+05:30", "by": "hotfix", "why": "test", "sha8": "", "services": ""}}
    (smoke / name).write_text(json.dumps(body), encoding="utf-8")


class Host:
    def __init__(self, now: datetime):
        self.clock, self.lines, self.commands, self.started = now, [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        if argv[:2] == ["docker", "ps"]:
            return 0, "\n".join(f"{s} Up 2 minutes (healthy)" for s in rc.TIER1)
        return 0, "POLICY OK" if any(str(a).endswith("settings_overview.py") for a in argv) else ""

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def say(self, line):
        self.lines.append(line)


MON = datetime(2026, 10, 19, 2, 30, tzinfo=timezone.utc)   # 08:00 IST


def test_the_record_is_read_per_service_and_bad_entries_are_ignored(tmp_path):
    smoke = tmp_path / "deploy-smoke"
    assert rc.desired_stack(smoke) == {}
    record(smoke, {**{s: "aaaa1111" for s in APP}, "web": "bbbb2222", "jobs": "not-a-sha"})
    got = rc.desired_stack(smoke)
    assert got["web"] == "bbbb2222" and got["decisions"] == "aaaa1111" and "jobs" not in got
    (smoke / "desired.json").write_text("{broken", encoding="utf-8")
    assert rc.desired_stack(smoke) == {}


def test_the_morning_start_runs_the_record_not_last_good_for_every_service(tmp_path, monkeypatch):
    smoke = tmp_path / "deploy-smoke"
    record(smoke, {**{s: "aaaa1111" for s in APP}, "web": "bbbb2222"})          # a web hotfix on top of aaaa1111
    record(smoke, {"live-signals": "cccc3333"}, name=rc.DESIRED_COLLECTOR_FILE)
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "bbbb2222")
    monkeypatch.setattr(rc, "ai_always", lambda data_root=None: False)
    host = Host(MON)
    assert rc.do_start(host, state_dir=tmp_path / "watchdog", wait_login=False, smoke_dir=smoke) == 0
    assert rc.START_DESIRED in host.commands and rc.START_DESIRED[-1] == "start-desired"
    assert not [c for c in host.commands if "-Action" in c and c[c.index("-Action") + 1] == "up"]   # never a direct up
    text = "\n".join(host.lines)
    assert "web bbbb2222" in text and "decisions aaaa1111" in text and "(no build)" in text
    verify = next(c for c in host.commands if str(c[1]).endswith("settings_overview.py"))
    assert verify[-1] == "bbbb2222"                                             # the stamp the web app must show
    feed = next(c for c in host.commands if "feed-up" in c)
    assert feed[feed.index("-Ref") + 1] == "cccc3333"                           # the collector's own record


def test_a_start_refused_by_its_preflight_says_so_and_stops(tmp_path, monkeypatch):
    smoke = tmp_path / "deploy-smoke"
    record(smoke, {s: "aaaa1111" for s in APP})
    monkeypatch.setattr(rc, "ai_always", lambda data_root=None: False)

    class Refusing(Host):
        def run(self, argv, timeout=3600):
            if argv == rc.START_DESIRED:
                self.commands.append(list(argv))
                return 3, "[mm] refused (T-2442 image pre-flight): missing marketmind/web:aaaa1111; nothing was started"
            return super().run(argv, timeout)

    host = Refusing(MON)
    assert rc.do_start(host, state_dir=tmp_path / "watchdog", wait_login=False, smoke_dir=smoke) == 1
    assert "missing marketmind/web:aaaa1111" in "\n".join(host.lines)
    assert not [c for c in host.commands if "feed-up" in c]


def test_no_record_yet_falls_back_to_last_good(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "" if "collector" in name else "dddd4444")
    monkeypatch.setattr(rc, "ai_always", lambda data_root=None: False)
    host = Host(MON)
    assert rc.do_start(host, state_dir=tmp_path / "watchdog", wait_login=False, smoke_dir=tmp_path / "none") == 0
    assert "every service dddd4444 (last-good.txt)" in "\n".join(host.lines)


def held(_path) -> bool:
    return True


def test_the_lock_names_its_holder_and_a_stale_file_is_no_lock(tmp_path):
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    assert rc.deploy_lock(smoke, probe=held) == ""                              # no file
    (smoke / rc.DEPLOY_LOCK).write_text(json.dumps({"action": "hotfix", "sha": "eeee5555 web", "pid": 7,
                                                    "since": "2026-10-30T14:43:50+05:30"}), encoding="utf-8")
    assert rc.deploy_lock(smoke, probe=held) == "hotfix eeee5555 web since 2026-10-30T14:43:50+05:30"
    assert rc.deploy_lock(smoke, probe=lambda p: False) == ""                   # a crashed holder: file left, lock gone


def test_no_morning_start_and_no_rest_while_a_deploy_holds_the_lock(tmp_path, monkeypatch):
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    (smoke / rc.DEPLOY_LOCK).write_text(json.dumps({"action": "deploy", "sha": "ffff6666"}), encoding="utf-8")

    monkeypatch.setattr(rc.deploy_lock, "__defaults__", (smoke, held))
    state = tmp_path / "watchdog"
    rc.write_marker(state, rc.RESTING_FILE, {"session": "2026-10-16"})
    host = Host(MON)
    assert rc.do_start(host, state_dir=state, wait_login=False, smoke_dir=smoke) == 3 and host.commands == []
    assert rc.read_marker(state, rc.RESTING_FILE) is not None                   # nothing changed
    assert "a deploy is running (deploy ffff6666" in host.lines[0]
    rc.clear_marker(state, rc.RESTING_FILE)
    host = Host(MON + timedelta(hours=10))
    assert rc.do_rest(host, "2026-10-19", state_dir=state, freeze_held=False, smoke_dir=smoke) == 2
    assert host.commands == [] and rc.read_marker(state, rc.RESTING_FILE) is None


def _window(clock: str) -> dict:
    return {"day": "2026-10-19", "session": True, "verified": True, "start": "08:00", "clock": clock}


def test_the_watchdog_never_starts_the_stack_while_a_deploy_holds_the_lock(tmp_path):
    # 30 Oct 14:44 (T-2412): the deploy had cleared its maintenance flag but was still checking its result; the lock
    # spans the whole deploy, so the watchdog's start waits however the containers look
    launched = []
    out = rc.start_step({}, {}, MON.timestamp(), window=_window("08:01"), rested=None, rows=[], maintenance=False,
                        dry_run=False, launch=launched.append, state_dir=tmp_path, deploying="hotfix eeee5555 web")
    assert out["action"] == "none" and "deploy lock" in out["reason"] and launched == []
    out = rc.start_step({}, {}, MON.timestamp(), window=_window("08:01"), rested=None, rows=[], maintenance=False,
                        dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "start" and launched == [rc.START_ARGV]


def test_the_watchdog_feeds_the_lock_to_the_start_and_both_rests():
    text = (DOCKER / "watchdog.py").read_text(encoding="utf-8")
    assert 'deploying = REST.deploy_lock(data_root.parent / "deploy-smoke")' in text
    assert "deploying=deploying)" in text.split("REST.start_step(", 1)[1].split("actions +=", 1)[0]
    rest = text.split("rest_note = REST.rest_step(", 1)[1].split("report = {", 1)[0]
    assert rest.count("maintenance=bool(paused or deploying)") == 2


def test_only_mm_writes_the_record_and_every_deploy_path_takes_the_lock():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    for action in ("TakeDeployLock $(if ($collector) { 'deploy collector' } else { 'deploy' })", "TakeDeployLock 'rollback'",
                   "TakeDeployLock 'hotfix'", "TakeDeployLock 'start'"):
        assert action in mm
    writers = [p for p in list(DOCKER.glob("*.ps1")) + [ROOT / "scripts" / "mm.ps1"]
               if "Set-MmDesiredStack " in p.read_text(encoding="utf-8-sig").replace("function Set-MmDesiredStack", "")]
    assert sorted(p.name for p in writers) == ["mm.ps1"]
    assert "desired.json" not in (DOCKER / "watchdog.py").read_text(encoding="utf-8")   # the watchdog never writes it


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell test")
def test_a_lock_held_by_powershell_is_seen_by_the_watchdog(tmp_path):
    local = tmp_path / "local-data"
    ready = tmp_path / "ready"
    lib = DOCKER / "DesiredStack.ps1"
    holder = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                               f". '{lib}'; $l = Enter-MmDeployLock -LocalData '{local}' -Action deploy -Sha abcd1234; "
                               f"Set-Content -LiteralPath '{ready}' -Value ok; Start-Sleep -Seconds 30"])
    try:
        deadline = time.time() + 30
        while not ready.exists() and time.time() < deadline and holder.poll() is None:
            time.sleep(0.2)
        assert rc.deploy_lock(local / "deploy-smoke").startswith("deploy abcd1234 since ")
    finally:
        holder.kill()
        holder.wait()
    assert rc.deploy_lock(local / "deploy-smoke") == ""                         # its handle closed with the process


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell test")
def test_powershell_behaviour():
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(DOCKER / "tests" / "Test-DesiredStack.ps1")], capture_output=True, text=True, timeout=300)
    assert out.returncode == 0 and "desired stack: PASSED" in out.stdout, out.stdout[-4000:] + out.stderr[-2000:]
