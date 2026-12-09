"""11 Nov 2026 incident: the stack went down at 16:12 IST and seven automatic morning starts (16:12 to 21:14) failed.

Evidence (read-only): Windows System log 16:01:47 IST event 1074 "StartMenuExperienceHost ... restart ... Other
(Unplanned)" (the PC restarted from the Start menu); Docker Desktop came back at 16:03 with the stack; its own log at
16:12:23 IST "[APP] Quitting whole Docker Desktop" (quit from its window). From then `docker ps` failed every watchdog
run ("docker not answering"); each attempt ran `mm start`, which assumed a running engine and failed at once, its output
discarded. At 21:44:39 the owner opened Docker Desktop from Explorer and the containers came back by their
unless-stopped policy. The maintenance flag was never set (status "maintenance": false); the perf line "a deploy is
running (maintenance flag)" was a wrong label for "Docker not answering"; deploy.lock was a file left by the 20:44
attempt with no process holding it.

On the old code: `mm start` never started Docker Desktop (it ran start-desired on a dead engine), its output went
nowhere, a left-over maintenance flag paused the watchdog for two hours, and the perf line blamed a deploy.
Fake host, fixed clocks, temp folders: no Docker, no process started, no secret read."""
from __future__ import annotations

import importlib.util
import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_i1111", ROOT / "deploy" / "docker" / "rest_cycle.py")
wd = _load("watchdog_i1111", ROOT / "deploy" / "docker" / "watchdog.py")
pc = _load("perf_capture_i1111", ROOT / "deploy" / "docker" / "perf_capture.py")
IST = rc.POLICY.session_module().IST
WED = date(2026, 11, 11)
DESKTOP = Path("C:/Users/x/AppData/Local/Programs/DockerDesktop/Docker Desktop.exe")


def at(hh: int, mm: int = 0) -> datetime:
    return datetime(WED.year, WED.month, WED.day, hh, mm, tzinfo=IST)


class Host:
    """The machine as on 11 Nov: the engine answers only once Docker Desktop was started and ``boot_s`` passed."""

    def __init__(self, now: datetime, *, engine_up: bool = False, boot_s: float = 30, never: bool = False):
        self.clock, self.lines, self.commands, self.started = now, [], [], []
        self.engine_up, self.boot_s, self.never, self.desktop_at = engine_up, boot_s, never, None

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        up = self.engine_up or (not self.never and self.desktop_at is not None
                                and (self.clock - self.desktop_at).total_seconds() >= self.boot_s)
        if argv[:1] == ["docker"] or "Run-Docker.ps1" in " ".join(map(str, argv)) or argv == rc.START_DESIRED:
            if not up:
                return 1, "error during connect: open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file"
        if argv[:2] == ["docker", "ps"]:
            return 0, "\n".join(f"{s} Up 1 minute (healthy)" for s in rc.TIER1)
        if any(str(a).endswith("settings_overview.py") for a in argv):
            return 0, "POLICY OK"
        return 0, ""

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        self.started.append(list(argv))
        if argv and str(argv[-1]).endswith("Docker Desktop.exe"):
            self.desktop_at = self.clock

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def say(self, line):
        self.lines.append(line)


@pytest.fixture
def evening(tmp_path, monkeypatch):
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "1234567890abcdef")
    monkeypatch.setattr(rc, "desired_stack", lambda *a, **k: {})
    monkeypatch.setattr(rc, "deploy_lock", lambda *a, **k: "")
    monkeypatch.setattr(rc, "ai_always", lambda data_root=None: False)
    return data / "watchdog"


def rows(state: Path) -> list[dict]:
    return [json.loads(line) for line in (state / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]


def test_mm_start_starts_docker_desktop_first_when_the_engine_does_not_answer(evening):
    host = Host(at(16, 12))
    assert rc.do_start(host, state_dir=evening, wait_login=False, desktop_app=lambda: DESKTOP) == 0
    assert host.started[0] == ["explorer.exe", str(DESKTOP)]                   # old: never started; 10 Dec: via the shell
    first_up = host.commands.index(rc.START_DESIRED)
    assert all(c[:2] == ["docker", "version"] for c in host.commands[:first_up])   # only engine checks before it
    engine = [r for r in rows(evening) if r["event"] == "engine_start"]
    assert engine and engine[-1]["result"] == "answering" and engine[-1]["seconds"] >= 30
    log = (evening / rc.START_LOG).read_text(encoding="utf-8")
    assert "starting Docker Desktop" in log and "every service is healthy" in log     # old: the output went nowhere


def test_a_running_engine_is_left_alone(evening):
    host = Host(at(8, 0), engine_up=True)
    assert rc.do_start(host, state_dir=evening, wait_login=False, desktop_app=lambda: DESKTOP) == 0
    assert host.started == [] and host.commands[0][:2] == ["docker", "version"]


def test_an_engine_that_never_answers_fails_the_start_with_the_reason_and_starts_nothing_else(evening):
    host = Host(at(16, 12), never=True)
    assert rc.do_start(host, state_dir=evening, wait_login=False, desktop_app=lambda: DESKTOP,
                       engine_wait_minutes=2) == 1
    assert rc.START_DESIRED not in host.commands
    assert "did not answer within 2 min" in host.lines[-1]
    assert rows(evening)[-1]["result"] == "no answer"
    host = Host(at(16, 12))
    assert rc.do_start(host, state_dir=evening, wait_login=False, desktop_app=lambda: None) == 1
    assert "Docker Desktop was not found" in host.lines[-1] and host.started == []


def test_a_left_over_deploy_lock_file_does_not_block_the_start(tmp_path, evening, monkeypatch):
    """deploy.lock of the 20:44 attempt: the file stays when its process ends, the lock does not (no handle held)."""
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    (smoke / rc.DEPLOY_LOCK).write_text(json.dumps({"action": "start", "sha": "", "pid": 15240,
                                                    "since": "2026-11-11T20:44:44+05:30"}))
    state = rc.deploy_lock_state(smoke, probe=lambda p: False)
    assert state["held"] is False and rc.deploy_lock(smoke, probe=lambda p: False) == ""
    # held by a process that is gone: stale, never waited for
    dead = rc.deploy_lock_state(smoke, probe=lambda p: True, alive=lambda pid: False)
    assert dead["stale"] is True and "15240" in dead["reason"]


def test_the_watchdog_start_rows_say_docker_was_not_answering(tmp_path):
    window = {"day": WED.isoformat(), "session": True, "verified": True, "start": "08:00", "clock": "16:12"}
    launched = []
    out = rc.start_step({}, new := {}, at(16, 12).timestamp(), window=window, rested=None, rows=[], maintenance=False,
                        dry_run=False, launch=launched.append, state_dir=tmp_path, engine_down=True)
    assert out["action"] == "start" and launched == [rc.START_ARGV]
    assert rows(tmp_path)[-1]["docker"].startswith("not answering")
    later = at(16, 33).timestamp()
    out = rc.start_step(new, {}, later, window={**window, "clock": "16:33"}, rested=None, rows=[], maintenance=False,
                        dry_run=False, launch=launched.append, state_dir=tmp_path, engine_down=True)
    failed = next(r for r in rows(tmp_path) if r["event"] == "start_failed")
    assert failed["docker"] == "not answering" and failed["missing"]


def test_a_left_over_maintenance_flag_no_longer_pauses_the_watchdog(tmp_path):
    flag = tmp_path / "maintenance"
    flag.write_text("deploy 1234abcd", encoding="utf-8")
    now = time.time()
    # no Run-Docker and no deploy lock: the flag is left over (old: paused up to MAINTENANCE_MAX_S)
    paused, why = wd.maintenance_state(flag, now, lock_held=False, run_docker=lambda: False)
    assert paused is False and "left over" in why and "deploy 1234abcd" in why
    assert wd.maintenance_state(flag, now, lock_held=False, run_docker=lambda: True) == (True, "")   # a deploy runs
    assert wd.maintenance_state(flag, now, lock_held=True, run_docker=lambda: False) == (True, "")
    assert wd.maintenance_state(flag, now, lock_held=False, run_docker=lambda: None) == (True, "")  # cannot tell
    os.utime(flag, (now - wd.MAINTENANCE_MAX_S - 5, now - wd.MAINTENANCE_MAX_S - 5))
    assert wd.maintenance_state(flag, now, lock_held=False, run_docker=lambda: True) == (False, "")   # too old
    assert wd.maintenance_state(tmp_path / "none", now, lock_held=False) == (False, "")


def test_the_watchdog_passes_the_docker_state_and_the_real_reason():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    block = text.split("start_note = REST.start_step(", 1)[1].split(")\n", 1)[0]
    assert "engine_down=bool(stalled)" in block
    assert '"Docker is not answering" if stalled' in text
    assert 'actions.append({"service": "maintenance-flag", "action": "report"' in text


def test_the_perf_line_names_why_the_probe_was_skipped(tmp_path):
    conf = {"PERF_CAPTURE_ENABLED": "1"}
    fakes = {"launch": lambda root, log: "started", "slow_reader": lambda port: None, "tasks": lambda *a, **k: None}
    note = pc.perf_step(conf, tmp_path, tmp_path / "p", ROOT, time.time(), dry_run=False,
                        paused="Docker is not answering", port=4000, **fakes)
    assert note["probe"] == "skipped: Docker is not answering"              # old: "a deploy is running" for 5 h
    note = pc.perf_step(conf, tmp_path, tmp_path / "p", ROOT, time.time(), dry_run=False, paused=True, port=4000,
                        **fakes)
    assert note["probe"] == "skipped: a deploy is running (maintenance flag)"


def test_10_dec_2026_docker_is_never_a_child_of_whoever_starts_it():
    """04:57:31 IST: a desktop app's update ended its process tree, Docker Desktop (started by a session's `mm start`)
    with it. Docker Desktop is started through the Windows shell only: no `docker desktop start` anywhere."""
    assert rc.desktop_start_argv(DESKTOP) == ["explorer.exe", str(DESKTOP)]
    for script in (ROOT / "deploy" / "docker").glob("*.ps1"):
        code = [l for l in script.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if not l.lstrip().startswith("#")]
        assert not [l for l in code if l.lstrip().startswith("& docker desktop start")], script.name
    assert '"docker", "desktop", "start"' not in (ROOT / "deploy" / "docker" / "rest_cycle.py").read_text(encoding="utf-8")


def test_10_dec_2026_compact_snapshot_cleanup_and_rest_never_stop_docker_under_each_other(tmp_path):
    class Silent:
        started: list = []

        def run(self, argv, timeout=3600):
            return (1, "") if argv[:2] == ["docker", "version"] else (0, "0")

        def start(self, argv):
            self.started.append(argv)

    # a compact has Docker stopped: no start, by mm start or the watchdog
    ok, line = rc.ensure_engine(Silent(), state_dir=tmp_path, app=lambda: DESKTOP, mutex=lambda n: n == rc.COMPACT_MUTEX)
    assert not ok and "compact" in line and Silent.started == []
    # the WSL size switch of the night rest / morning start refuses under each of them
    for held in (rc.RUN_DOCKER_MUTEX, rc.EXTERNAL_COPY_MUTEX, rc.NIGHTLY_SNAPSHOT_MUTEX, rc.COMPACT_MUTEX):
        assert rc.machine_busy(Silent(), mutex=lambda n: n == held), held
    scripts = {n: (ROOT / "deploy" / "docker" / n).read_text(encoding="utf-8-sig")
               for n in ("Compact-Disks.ps1", "Daily-Cleanup.ps1", "Nightly-Snapshot.ps1")}
    # the PowerShell side uses the same names, and the cleanup holds the lock before it touches Docker or WSL
    assert "'Global\\MarketMind-CompactDisks'" in scripts["Compact-Disks.ps1"]
    assert "'Global\\MarketMind-NightlySnapshot'" in scripts["Nightly-Snapshot.ps1"]
    cleanup = scripts["Daily-Cleanup.ps1"]
    lock = cleanup.index("Enter-RunDockerLock -Action 'cleanup' -WaitMinutes 0")
    assert lock < cleanup.index("& docker image prune") and lock < cleanup.index("# 4. WSL leftovers")
    # and it never deletes Test a day run folders (backtest.sandbox.run_retention owns them, behind a verified copy)
    assert "jobs-state:/v" not in cleanup and "copy_status.json'" not in cleanup
