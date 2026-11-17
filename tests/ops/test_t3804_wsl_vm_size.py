"""T-3804 (owner 17 Nov 2026 07:58: "wsl should be restarted with less power for market hours so we have memory and cpu
and ram for us as well"): the WSL VM's size follows the part of the day, with no owner step. Session 12 GB / 12 CPUs from
the morning start to the end of the session window of a session day, night 22 GB / 16 CPUs otherwise (deploy/ops.conf
WSL_VM_*). Written to .wslconfig (memory= / processors= only) and applied by the proven WSL + Docker Desktop restart at
the morning start, after the collector's after-close work and at the night rest; never inside the session window.

Fixed clocks, a fake host (no WSL, no Docker, nothing restarts), a temp .wslconfig. Fails on the old code: there was one
size all day, no switch, no vm_size row and no incident; .wslconfig was an owner step."""
from __future__ import annotations

import importlib.util
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3804", ROOT / "deploy" / "docker" / "rest_cycle.py")
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
FRI, SAT, MON = date(2026, 10, 16), date(2026, 10, 17), date(2026, 10, 19)
SESSION = {"memory_mb": int(CONF["WSL_VM_SESSION_MEMORY_MB"]), "cpus": int(CONF["WSL_VM_SESSION_CPUS"])}
NIGHT = {"memory_mb": int(CONF["WSL_VM_NIGHT_MEMORY_MB"]), "cpus": int(CONF["WSL_VM_NIGHT_CPUS"])}
OWNER_WSLCONFIG = ("# owner's notes: keep this\r\n[wsl2]\r\nmemory=22GB\r\n# swap stays\r\nswap=4GB\r\nprocessors=16\r\n"
                   "networkingMode=mirrored\r\n\r\n[experimental]\r\nautoMemoryReclaim=dropCache\r\nsparseVhd=true\r\n")


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def test_the_two_sizes_are_the_owners_values_of_17_nov():
    assert (SESSION, NIGHT) == ({"memory_mb": 12288, "cpus": 12}, {"memory_mb": 22528, "cpus": 16})
    assert CONF["WSL_VM_SWITCH_ENABLED"] == "1" and rc.vm_sizes(CONF) == {"session": SESSION, "night": NIGHT}
    assert rc.vm_sizes({**CONF, "WSL_VM_NIGHT_CPUS": "x"}) is None   # a broken value switches nothing


# ── .wslconfig: memory= and processors= only ──────────────────────────────────────────────────────────────────────
def test_wslconfig_keeps_every_other_line_and_comment_and_one_dated_note():
    out = rc.wslconfig_set_size(OWNER_WSLCONFIG, 12288, 12, "17 Nov 2026 16:40 IST: session size")
    assert out.splitlines() == ["# owner's notes: keep this", "[wsl2]",
                                "# MarketMind vm-size 17 Nov 2026 16:40 IST: session size", "memory=12GB", "# swap stays",
                                "swap=4GB", "processors=12", "networkingMode=mirrored", "", "[experimental]",
                                "autoMemoryReclaim=dropCache", "sparseVhd=true"]
    assert "\r\n" in out and out.count("\n") == out.count("\r\n")          # the file's own line ending
    again = rc.wslconfig_set_size(out, 22528, 16, "18 Nov 2026 07:00 IST: night size")
    assert again.count(rc.VM_NOTE_PREFIX) == 1 and "memory=22GB" in again and "processors=16" in again
    assert "# swap stays" in again and "sparseVhd=true" in again
    bare = rc.wslconfig_set_size("[experimental]\nautoMemoryReclaim=dropCache\n", 12288, 12, "note")
    assert bare.splitlines()[:4] == ["[wsl2]", "# MarketMind vm-size note", "memory=12GB", "processors=12"]
    assert bare.endswith("[experimental]\nautoMemoryReclaim=dropCache\n")
    assert "memory=" in rc.wslconfig_set_size("", 12800, 12, "n") and "memory=12800MB" in rc.wslconfig_set_size("", 12800, 12, "n")


# ── the part of the day comes from the one session owner ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("now,part,refused", [
    (at(MON, 7, 59), "night", ""),                    # before MORNING_START (08:00): the night size still
    (at(MON, 8, 0), "session", ""),                   # the morning start: switch now
    (at(MON, 8, 6), "session", "begins within 10 min"),   # too close to the 08:15 window: no WSL restart
    (at(MON, 11, 0), "session", "inside the session window"),
    (at(MON, 15, 50), "night", ""),                   # after FREEZE_END
    (at(SAT, 8, 0), "night", ""),                     # a non-trading day keeps the night size
])
def test_the_part_of_the_day_and_the_hard_rule(now, part, refused):
    p = rc.vm_part(now, CONF, SCHEDULE)
    why = rc.vm_refusal(p, 10)
    assert p["part"] == part and (refused in why if refused else why == "")


# ── a fake machine ───────────────────────────────────────────────────────────────────────────────────────────────
class Machine:
    """WSL + Docker Desktop + the two compose projects. Docker Desktop reads .wslconfig when it starts."""

    def __init__(self, now: datetime, wslconfig: Path, *, size=(22528, 16), app=False, feed=False, wsl_exit=0,
                 ignores_config=False, down_exit=0):
        self.clock, self.path, self.events, self.lines, self.started = now, wslconfig, [], [], []
        self.size, self.engine, self.wsl_exit, self.ignores, self.down_exit = size, True, wsl_exit, ignores_config, down_exit
        self.app = set(rc.APP_SERVICES) if app else set()
        self.feed = set(rc.FEED) if feed else set()

    def run(self, argv, timeout=3600):
        argv = [str(a) for a in argv]
        self.events.append(argv)
        if argv[:2] == ["docker", "info"]:
            return (0, f"{int((self.size[0] - 300) * 1024 * 1024)} {self.size[1]}") if self.engine else (1, "")
        if argv[:2] == ["docker", "version"]:
            return (0, "27.0") if self.engine else (1, "")
        if argv[:2] == ["docker", "ps"]:
            running = self.app if f"project={rc.PROJECT}" in " ".join(argv) and "feed" not in " ".join(argv) else self.feed
            return 0, "\n".join(f"{s} Up 1 minute (healthy)" for s in sorted(running))
        if argv == ["wsl.exe", "--shutdown"]:
            if self.wsl_exit == 0:
                self.engine, self.app, self.feed = False, set(), set()
            return self.wsl_exit, "" if self.wsl_exit == 0 else "Wsl/Service/E_UNEXPECTED"
        if argv[:3] == ["docker", "desktop", "stop"]:
            self.engine = False
            return 0, ""
        if argv[:3] == ["docker", "desktop", "start"]:
            self.engine = True
            if not self.ignores:
                text = self.path.read_text(encoding="utf-8")
                mem = re.search(r"^memory=(\d+)GB", text, re.M)
                cpus = re.search(r"^processors=(\d+)", text, re.M)
                self.size = (int(mem.group(1)) * 1024, int(cpus.group(1)))
            return 0, ""
        if "Run-Docker.ps1" in " ".join(argv):
            if "down" in argv:
                if self.down_exit == 0:
                    self.app, self.feed = set(), set()
                return self.down_exit, "done"
            if "feed-up" in argv:
                self.feed = set(rc.FEED)
            return 0, "done"
        if argv == [str(a) for a in rc.START_DESIRED]:
            self.app = set(rc.APP_SERVICES)
            return 0, ""
        return 0, ""

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        self.started.append(argv)
        self.events.append(["START", *[str(a) for a in argv]])

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def say(self, line):
        self.lines.append(line)

    def index(self, prefix: list[str]) -> int:
        return next(i for i, e in enumerate(self.events) if e[:len(prefix)] == prefix)

    def has(self, prefix: list[str]) -> bool:
        return any(e[:len(prefix)] == prefix for e in self.events)


@pytest.fixture
def box(tmp_path, monkeypatch):
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    (data / "ai-mode").write_text("on-demand", encoding="utf-8")
    monkeypatch.setattr(rc, "acquire_deploy_lock", lambda *a, **k: rc._NoLock())   # never the machine's real lock
    monkeypatch.setattr(rc, "deploy_lock", lambda *a, **k: "")
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "1234567890abcdef")
    monkeypatch.setattr(rc, "desired_stack", lambda *a, **k: {})
    cfg = tmp_path / ".wslconfig"
    cfg.write_bytes(OWNER_WSLCONFIG.encode("utf-8"))
    return {"state": data / "watchdog", "cfg": cfg, "smoke": tmp_path / "smoke"}


def vm_rows(state_dir: Path) -> list[dict]:
    path = state_dir / rc.REST_LOG
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return [r for r in rows if r.get("event") == rc.VM_SIZE_EVENT]


def start(m: Machine, box) -> int:
    return rc.do_start(m, state_dir=box["state"], smoke_dir=box["smoke"], wait_login=False, poll_seconds=15,
                       conf=CONF, schedule=SCHEDULE, wslconfig=box["cfg"])


# ── the morning ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_morning_start_switches_to_the_session_size_before_the_stack_starts(box):
    m = Machine(at(MON, 8, 0), box["cfg"])                          # resting on the night size
    assert start(m, box) == 0
    order = [m.index(["wsl.exe", "--shutdown"]), m.index(["docker", "desktop", "stop"]),
             m.index(["docker", "desktop", "start"]), m.index([str(a) for a in rc.START_DESIRED])]
    assert order == sorted(order), "WSL restarts first, then the stack starts"
    assert m.size == (12288, 12)
    assert not any("Run-Docker.ps1" in " ".join(e) and "down" in e for e in m.events), "a resting stack needs no stop"
    text = box["cfg"].read_text(encoding="utf-8")
    assert "memory=12GB" in text and "processors=12" in text and "sparseVhd=true" in text and "# swap stays" in text
    assert (box["cfg"].with_name(".wslconfig.mm-backup")).read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "switched" and row["part"] == "session" and row["by"] == "mm start"
    assert not (box["state"] / "maintenance").exists(), "the watchdog heals again after the switch"


def test_inside_the_session_window_there_is_never_a_wsl_restart_and_the_stack_still_starts(box):
    m = Machine(at(MON, 8, 20), box["cfg"])                         # a PC that came up late: night size, in the window
    assert start(m, box) == 0 and m.has([str(a) for a in rc.START_DESIRED])
    assert not m.has(["wsl.exe"]) and not m.has(["docker", "desktop"]) and m.size == (22528, 16)
    assert box["cfg"].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "refused" and "inside the session window" in row["reason"]
    # the hand command is refused the same way (no override), whatever runs
    assert rc.do_vm_size(Machine(at(MON, 11, 0), box["cfg"], app=True), conf=CONF, schedule=SCHEDULE,
                         state_dir=box["state"], wslconfig=box["cfg"]) == 2


def test_the_watchdog_never_launches_a_switch_inside_the_session_window(box):
    asked, launched = [], []
    note = rc.vm_size_step({}, {}, CONF, at(MON, 11, 0).timestamp(), schedule=SCHEDULE,
                           have_fn=lambda: asked.append(1) or (22000.0, 16), resting=False, maintenance=False,
                           deploying="", start_launched=False, launch=launched.append, state_dir=box["state"],
                           dry_run=False)
    assert note["action"] == "none" and "inside the session window" in note["reason"] and not asked and not launched


def test_a_stack_already_up_on_a_trading_morning_is_switched_by_the_watchdog(box):
    launched = []
    note = rc.vm_size_step({}, new := {}, CONF, at(MON, 8, 1).timestamp(), schedule=SCHEDULE,
                           have_fn=lambda: (21900.0, 16), resting=False, maintenance=False, deploying="",
                           start_launched=False, launch=launched.append, state_dir=box["state"], dry_run=False)
    assert note["action"] == "switch" and note["part"] == "session" and launched == [rc.VM_SIZE]
    again = rc.vm_size_step(new, {}, CONF, at(MON, 8, 2).timestamp(), schedule=SCHEDULE,
                            have_fn=lambda: (21900.0, 16), resting=False, maintenance=False, deploying="",
                            start_launched=False, launch=launched.append, state_dir=box["state"], dry_run=False)
    assert again["action"] == "none" and len(launched) == 1, "one launch, then its back-off"
    m = Machine(at(MON, 8, 2), box["cfg"], app=True, feed=True)
    assert rc.do_vm_size(m, conf=CONF, schedule=SCHEDULE, state_dir=box["state"], smoke_dir=box["smoke"],
                         wslconfig=box["cfg"]) == 0
    down = m.index(["powershell.exe"])
    assert "down" in m.events[down] and down < m.index(["wsl.exe", "--shutdown"])   # stopped the way the rest does
    assert m.size == (12288, 12) and m.app == set(rc.APP_SERVICES) and m.feed == set(rc.FEED)   # both back up


# ── after the close ──────────────────────────────────────────────────────────────────────────────────────────────
def test_after_the_close_the_night_switch_waits_for_the_collectors_work_then_restarts_the_app_stack(box):
    launched = []
    kw = dict(schedule=SCHEDULE, have_fn=lambda: (12000.0, 12), resting=False, maintenance=False, deploying="",
              start_launched=False, launch=launched.append, state_dir=box["state"], dry_run=False)
    waiting = rc.vm_size_step({"rest": {"collector_rested_session": "2026-10-16"}}, {}, CONF, at(FRI, 16, 30).timestamp(), **kw)
    assert waiting["action"] == "none" and "collector's after-close work" in waiting["reason"] and not launched
    assert rc.vm_expected(at(FRI, 16, 30), CONF, SCHEDULE, {})["part"] == "session"   # no warning while it waits
    done = {"rest": {"collector_rested_session": "2026-10-16", "collector_rest_confirmed": "2026-10-16"}}
    note = rc.vm_size_step(done, {}, CONF, at(FRI, 16, 40).timestamp(), **kw)
    assert note["action"] == "switch" and note["part"] == "night" and launched == [rc.VM_SIZE]
    assert rc.vm_expected(at(FRI, 16, 40), CONF, SCHEDULE, done["rest"])["part"] == "night"
    # the launched command: the app stack (the collector rested) is stopped, WSL restarts, the app stack starts again
    m = Machine(at(FRI, 16, 41), box["cfg"], size=(12288, 12), app=True, feed=False)
    box["cfg"].write_text(OWNER_WSLCONFIG.replace("memory=22GB", "memory=12GB").replace("processors=16", "processors=12"),
                          encoding="utf-8")
    assert rc.do_vm_size(m, conf=CONF, schedule=SCHEDULE, state_dir=box["state"], smoke_dir=box["smoke"],
                         wslconfig=box["cfg"]) == 0
    order = [m.index(["powershell.exe"]), m.index(["wsl.exe", "--shutdown"]), m.index(["docker", "desktop", "start"]),
             m.index([str(a) for a in rc.START_DESIRED])]
    assert order == sorted(order) and m.size == (22528, 16)
    assert m.app == set(rc.APP_SERVICES) and not m.feed and not any("feed-up" in e for e in m.events), \
        "the rested collector stays stopped"
    assert vm_rows(box["state"])[-1]["result"] == "switched"


def test_the_night_rest_switches_before_the_nightly_suite(box, monkeypatch):
    monkeypatch.setattr(rc, "nightly_decision", lambda *a, **k: {"action": "start", "reason": "room tonight"})
    m = Machine(at(FRI, 19, 0), box["cfg"], size=(12288, 12), app=True)
    assert rc.do_rest(m, "2026-10-16", state_dir=box["state"], freeze_held=False, conf=CONF, schedule=SCHEDULE,
                      wslconfig=box["cfg"]) == 0
    assert m.index(["wsl.exe", "--shutdown"]) < m.index(["START", *[str(a) for a in rc.NIGHTLY]])
    assert m.size == (22528, 16) and not m.has([str(a) for a in rc.START_DESIRED]), "the stack stays at rest"


def test_a_resting_stack_is_left_to_the_morning_start_and_the_rest(box):
    note = rc.vm_size_step({}, {}, CONF, at(MON, 8, 1).timestamp(), schedule=SCHEDULE, have_fn=lambda: (21900.0, 16),
                           resting=True, maintenance=False, deploying="", start_launched=False, launch=list().append,
                           state_dir=box["state"], dry_run=False)
    assert note["action"] == "none" and "rests" in note["reason"]


# ── a failed switch ──────────────────────────────────────────────────────────────────────────────────────────────
def test_a_failed_restart_puts_the_config_back_starts_the_stack_again_and_alerts_once(box):
    m = Machine(at(FRI, 16, 41), box["cfg"], size=(12288, 12), app=True, wsl_exit=1)
    before = box["cfg"].read_bytes()
    assert rc.do_vm_size(m, conf=CONF, schedule=SCHEDULE, state_dir=box["state"], smoke_dir=box["smoke"],
                         wslconfig=box["cfg"]) == 1
    assert box["cfg"].read_bytes() == before, "no later restart picks up a half-done switch"
    assert m.app == set(rc.APP_SERVICES) and m.size == (12288, 12), "the stack runs on the size it has"
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "failed" and "wsl --shutdown failed" in row["reason"]
    kw = dict(schedule=SCHEDULE, have_fn=lambda: (12000.0, 12), resting=False, maintenance=False, deploying="",
              start_launched=False, launch=list().append, state_dir=box["state"], dry_run=False)
    state = {"rest": {"collector_rest_confirmed": "2026-10-16"},
             "vm_size": {"key": "2026-10-16:night", "attempts": [at(FRI, 16, 40).timestamp()]}}
    first = rc.vm_size_step(state, new := {}, CONF, at(FRI, 16, 45).timestamp(), **kw)
    assert first["incident"]["service"] == "wsl-vm-size" and "keeps running on the size it has" in first["incident"]["reason"]
    assert first["action"] == "none" and "min ago" in first["reason"]           # retried after its back-off ...
    second = rc.vm_size_step({**new, "rest": state["rest"]}, {}, CONF, at(FRI, 17, 15).timestamp(), **kw)
    assert "incident" not in second and second["action"] == "switch"           # ... one incident, then the retry


def test_docker_coming_back_on_the_wrong_size_is_a_failure_not_a_success(box):
    m = Machine(at(FRI, 16, 41), box["cfg"], size=(12288, 12), app=True, ignores_config=True)
    assert rc.do_vm_size(m, conf=CONF, schedule=SCHEDULE, state_dir=box["state"], smoke_dir=box["smoke"],
                         wslconfig=box["cfg"]) == 1
    assert "not 22.0 GB / 16 CPUs" in vm_rows(box["state"])[-1]["reason"] and m.app == set(rc.APP_SERVICES)


# ── a non-trading day ────────────────────────────────────────────────────────────────────────────────────────────
def test_a_non_trading_day_keeps_the_night_size(box):
    m = Machine(at(SAT, 8, 0), box["cfg"])
    assert start(m, box) == 0 and not m.has(["wsl.exe"]) and m.size == (22528, 16)
    assert rc.vm_expected(at(SAT, 10, 0), CONF, SCHEDULE, {})["part"] == "night"
    launched = []
    note = rc.vm_size_step({}, {}, CONF, at(SAT, 10, 0).timestamp(), schedule=SCHEDULE, have_fn=lambda: (12000.0, 12),
                           resting=False, maintenance=False, deploying="", start_launched=False, launch=launched.append,
                           state_dir=box["state"], dry_run=False)
    assert note["part"] == "night" and launched == [rc.VM_SIZE]   # a weekend on the session size goes back to night


# ── wiring ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_watchdog_runs_the_step_and_raises_its_incident_and_mm_has_the_hand_command():
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    body = src.split("rest_incidents = rest_incident_actions(rest_note)", 1)[1].split("report = {", 1)[0]
    assert "REST.vm_size_step(" in body and 'rest_incidents.append(vm_size_note["incident"])' in body
    assert "vm_size_fn=vm_size_live if live else None" in src   # the heavy profile asks the VM size
    assert "vm_size_fn=vm_size_live)" in src                     # ... also the deploy's --jobs-cpus step


def test_another_machine_turns_the_switch_off_in_its_own_environment():
    assert rc.vm_switch_on(CONF, env={}) and rc.vm_switch_on(CONF, env={"MM_WSL_VM_SWITCH": "1"})
    assert not rc.vm_switch_on(CONF, env={"MM_WSL_VM_SWITCH": "0"})
    assert not rc.vm_switch_on({**CONF, "WSL_VM_SWITCH_ENABLED": "0"}, env={})
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    assert "'vm-size'" in mm and "rest_cycle.py" in mm
