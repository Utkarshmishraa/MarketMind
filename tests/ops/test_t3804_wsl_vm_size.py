"""T-3804 (owner 17 Nov 2026 07:58: "wsl should be restarted with less power for market hours so we have memory and cpu
and ram for us as well"): the WSL VM's size follows the part of the day, with no owner step. Session 12 GB / 12 CPUs from
the morning start to the end of the session window of a session day, night 22 GB / 16 CPUs otherwise (deploy/ops.conf
WSL_VM_*). Written to .wslconfig (memory= / processors= only) and applied by the proven WSL + Docker Desktop restart,
only with the whole stack at rest (the morning start, the night rest), never inside or close to the session window, never
across a deploy, a snapshot, an external copy or a test run, every step bounded. Opt-in per machine (MM_WSL_VM_SWITCH=1).

Fixed clocks, a fake machine whose commands take time, hang or fail (no WSL, no Docker, nothing restarts), a temp
.wslconfig. Fails on the old code: one size all day, no switch, no vm_size row and no incident; and on the first T-3804
build (review 17 Nov): a switch that stopped a running stack mid-chain, ignored the Run-Docker / external-copy locks and
WSL test runs, had no deadline and overwrote its backup."""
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
wd = _load("watchdog_t3804", ROOT / "deploy" / "docker" / "watchdog.py")
LIVE = rc.POLICY.load_conf()
# the switch's behaviour is tested with two different sizes; the owner's live values are asserted once, below
CONF = {**LIVE, "WSL_VM_SESSION_MEMORY_MB": "16384", "WSL_VM_SESSION_CPUS": "16",
        "WSL_VM_NIGHT_MEMORY_MB": "22528", "WSL_VM_NIGHT_CPUS": "20"}
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
THU, FRI, SAT, MON = date(2026, 10, 15), date(2026, 10, 16), date(2026, 10, 17), date(2026, 10, 19)
SESSION = {"memory_mb": int(CONF["WSL_VM_SESSION_MEMORY_MB"]), "cpus": int(CONF["WSL_VM_SESSION_CPUS"])}
NIGHT = {"memory_mb": int(CONF["WSL_VM_NIGHT_MEMORY_MB"]), "cpus": int(CONF["WSL_VM_NIGHT_CPUS"])}
ON = {"MM_WSL_VM_SWITCH": "1"}
OWNER_WSLCONFIG = ("# owner's notes: keep this\r\n[wsl2]   # the VM\r\nmemory=22GB\r\n# swap stays\r\nswap=4GB\r\n"
                   "processors=16\r\nnetworkingMode=mirrored\r\n\r\n[experimental]\r\nautoMemoryReclaim=dropCache\r\n"
                   "sparseVhd=true\r\n")


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


@pytest.fixture(autouse=True)
def _switch_on(monkeypatch):
    monkeypatch.setenv("MM_WSL_VM_SWITCH", "1")   # this PC opts in; another machine never switches (own test below)


def test_the_two_sizes_are_the_owners_values_and_the_switch_is_opt_in():
    assert rc.vm_sizes(LIVE) == {"session": {"memory_mb": 16384, "cpus": 16},   # owner 10 Dec 2026
                                 "night": {"memory_mb": 20480, "cpus": 22}}
    assert rc.vm_sizes(CONF) == {"session": SESSION, "night": NIGHT} and "WSL_VM_SWITCH_ENABLED" not in CONF
    assert rc.vm_sizes({**CONF, "WSL_VM_NIGHT_CPUS": "x"}) is None   # a broken value switches nothing
    assert rc.vm_switch_on(ON) and not rc.vm_switch_on({}) and not rc.vm_switch_on({"MM_WSL_VM_SWITCH": "0"})


# ── .wslconfig ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_wslconfig_keeps_every_other_line_and_comment_and_one_dated_note():
    out = rc.wslconfig_set_size(OWNER_WSLCONFIG, 12288, 12, "17 Nov 2026 16:40 IST: session size")
    assert out.splitlines() == ["# owner's notes: keep this", "[wsl2]   # the VM",
                                "# MarketMind vm-size 17 Nov 2026 16:40 IST: session size", "memory=12GB", "# swap stays",
                                "swap=4GB", "processors=12", "networkingMode=mirrored", "", "[experimental]",
                                "autoMemoryReclaim=dropCache", "sparseVhd=true"]
    assert out.count("\n") == out.count("\r\n")                         # the file's own line ending
    again = rc.wslconfig_set_size(out, 22528, 16, "night size")
    assert again.count(rc.VM_NOTE_PREFIX) == 1 and "memory=22GB" in again and again.count("[wsl2]") == 1
    bare = rc.wslconfig_set_size("[experimental]\nautoMemoryReclaim=dropCache\n", 12288, 12, "note")
    assert bare.splitlines()[:4] == ["[wsl2]", "# MarketMind vm-size note", "memory=12GB", "processors=12"]
    assert "memory=12800MB" in rc.wslconfig_set_size("", 12800, 12, "n")


# ── the part of the day comes from the one session owner ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("now,part,refused", [
    (at(MON, 7, 59), "night", ""),
    (at(MON, 8, 0), "session", ""),
    (at(MON, 8, 4), "session", ""),                         # 08:04 + 10 min ends before the 08:15 window
    (at(MON, 8, 6), "session", "begins within 10 min"),
    (at(MON, 11, 0), "session", "inside the session window"),
    (at(MON, 15, 50), "night", ""),
    (at(SAT, 8, 0), "night", ""),                           # a non-trading day keeps the night size
])
def test_the_part_of_the_day_and_the_hard_rule(now, part, refused):
    p = rc.vm_part(now, CONF, SCHEDULE)
    why = rc.vm_refusal(p, 10)
    assert p["part"] == part and (refused in why if refused else why == "")


# ── a fake machine ───────────────────────────────────────────────────────────────────────────────────────────────
class Machine:
    """WSL + Docker Desktop + the two compose projects. Commands take time (``slow``: argv prefix -> seconds; past its
    timeout a command times out like subprocess does), Docker Desktop reads .wslconfig when it starts."""

    def __init__(self, now: datetime, wslconfig: Path, *, size=(22528, 20), app=False, feed=False, wsl_exit=0,
                 ignores_config=False, desktop_start_exit=0, engine_never=False, wsl_busy=0, slow=None):
        self.clock, self.path, self.events, self.lines, self.started = now, wslconfig, [], [], []
        self.size, self.engine, self.wsl_exit, self.ignores = size, True, wsl_exit, ignores_config
        self.desktop_start_exit, self.engine_never, self.wsl_busy, self.slow = desktop_start_exit, engine_never, wsl_busy, slow or {}
        self.app = set(rc.APP_SERVICES) if app else set()
        self.others: set[str] = set()   # containers of no compose project here (a local copy, an agent's stack)
        self.feed = set(rc.FEED) if feed else set()

    def _took(self, argv, timeout) -> bool:
        took = next((s for p, s in self.slow.items() if " ".join(argv).startswith(p)), 0)
        self.clock += timedelta(seconds=min(took, timeout))
        return took > timeout

    def run(self, argv, timeout=3600):
        argv = [str(a) for a in argv]
        self.events.append((self.clock, argv))
        if self._took(argv, timeout):
            return 1, "TimeoutExpired"
        if argv[:2] == ["docker", "info"]:
            return (0, f"{int((self.size[0] - 300) * 1024 * 1024)} {self.size[1]}") if self.engine else (1, "")
        if argv[:2] == ["docker", "version"]:
            return (0, "27.0") if self.engine else (1, "")
        if argv == ["docker", "ps", "--format", "{{.Names}}"]:
            return 0, "\n".join([f"marketmind-prod-{s}" for s in sorted(self.app | self.feed)] + sorted(self.others))
        if argv[:2] == ["docker", "top"]:
            return 0, self.jobs_top
        if argv[:2] == ["docker", "ps"]:
            running = self.feed if "feed" in " ".join(argv) else self.app
            return 0, "\n".join(f"{s} Up 1 minute (healthy)" for s in sorted(running))
        if argv[:1] == ["wsl.exe"] and "pgrep" in " ".join(argv):
            return (0 if self.wsl_busy else 1), str(self.wsl_busy)
        if argv == ["wsl.exe", "--shutdown"]:
            if self.wsl_exit == 0:
                self.engine, self.app, self.feed = False, set(), set()
            return self.wsl_exit, "" if self.wsl_exit == 0 else "Wsl/Service/E_UNEXPECTED"
        if argv[:3] == ["docker", "desktop", "stop"]:
            self.engine = False
            return 0, ""
        if "Run-Docker.ps1" in " ".join(argv):
            if "down" in argv:   # the night rest's own stop (the switch never runs it)
                self.app, self.feed = set(), set()
            if "feed-up" in argv:
                self.feed = set(rc.FEED)
            return 0, "done"
        if argv == [str(a) for a in rc.START_DESIRED]:
            self.app = set(rc.APP_SERVICES)
            return 0, ""
        return 0, ""

    jobs_top = "PID COMMAND\n1 python -m jobs.loop"       # `docker top <jobs>`: only the loop
    rebuild = {"version_state": "CURRENT"}                # batch-health backtest_version

    def http(self, url, timeout=10):
        if url == rc.REBUILD_STATUS_URL and self.app:
            return 200, {"backtest_version": self.rebuild}
        return None, None

    def start(self, argv):
        self.started.append(argv)
        self.events.append((self.clock, ["START", *[str(a) for a in argv]]))
        if str(argv[-1]).endswith("Docker Desktop.exe") and not self.desktop_start_exit:   # Docker Desktop opened
            self.engine = not self.engine_never
            if not self.ignores:
                text = self.path.read_text(encoding="utf-8")
                self.size = (int(re.search(r"^memory=(\d+)GB", text, re.M).group(1)) * 1024,
                             int(re.search(r"^processors=(\d+)", text, re.M).group(1)))

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def say(self, line):
        self.lines.append(line)

    def index(self, prefix):
        return next(i for i, (_, e) in enumerate(self.events) if e[:len(prefix)] == prefix)

    def has(self, prefix) -> bool:
        return any(e[:len(prefix)] == prefix for _, e in self.events)

    def last_at(self) -> datetime:
        return self.events[-1][0]


WSL_DOWN = ["wsl.exe", "--shutdown"]
DESIRED = [str(a) for a in rc.START_DESIRED]


@pytest.fixture
def box(tmp_path, monkeypatch):
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    (data / "ai-mode").write_text("on-demand", encoding="utf-8")
    desktop = tmp_path / "Programs" / "DockerDesktop" / "Docker Desktop.exe"   # what docker_desktop_app() finds
    desktop.parent.mkdir(parents=True)
    desktop.write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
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


def start(m: Machine, box, **kw) -> int:
    return rc.do_start(m, state_dir=box["state"], smoke_dir=box["smoke"], wait_login=False, poll_seconds=15,
                       conf=CONF, schedule=SCHEDULE, wslconfig=box["cfg"], mutex=kw.pop("mutex", lambda n: False), **kw)


def switch(m: Machine, box, **kw) -> int:
    return rc.do_vm_size(m, conf=CONF, schedule=SCHEDULE, state_dir=box["state"], smoke_dir=box["smoke"],
                         wslconfig=box["cfg"], mutex=kw.pop("mutex", lambda n: False), **kw)


def step(state, now, box, have=(12000.0, 12)):
    new = {}
    note = rc.vm_size_step(state, new, CONF, now.timestamp(), schedule=SCHEDULE, have_fn=lambda: have,
                           state_dir=box["state"], dry_run=False)
    return note, new


# ── the morning ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_morning_start_switches_to_the_session_size_before_the_stack_starts(box):
    m = Machine(at(MON, 8, 0), box["cfg"])                          # resting on the night size
    assert start(m, box) == 0
    order = [m.index(WSL_DOWN), m.index(["docker", "desktop", "stop"]), m.index(["START", "explorer.exe"]),
             m.index(DESIRED)]
    assert order == sorted(order) and m.size == (16384, 16), "WSL restarts first, then the stack starts"
    assert m.index(["docker", "ps", "--format"]) < m.index(WSL_DOWN) and m.has(["wsl.exe", "-d"])   # the busy checks first
    text = box["cfg"].read_text(encoding="utf-8")
    assert "memory=16GB" in text and "processors=16" in text and "sparseVhd=true" in text and "# swap stays" in text
    first = list(box["cfg"].parent.glob(".wslconfig.mm-backup-*"))
    assert [p.name for p in first] == [".wslconfig.mm-backup-20261019"]
    assert first[0].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    assert not list(box["cfg"].parent.glob("*.mm-tmp-*")), "the atomic write leaves no temp file"
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "switched" and row["part"] == "session" and row["by"] == "mm start"
    assert not (box["state"] / "maintenance").exists()
    # the night rest switches back; the FIRST backup is never overwritten and no second one is written
    night = Machine(at(MON, 19, 0), box["cfg"], size=(16384, 16))
    assert switch(night, box) == 0 and night.size == (22528, 20)
    assert [p.read_bytes() for p in box["cfg"].parent.glob(".wslconfig.mm-backup-*")] == [OWNER_WSLCONFIG.encode("utf-8")]


def test_inside_the_session_window_there_is_never_a_wsl_restart_and_the_refusal_is_a_plain_row(box):
    m = Machine(at(MON, 8, 20), box["cfg"])                         # a PC that came up late: night size, in the window
    assert start(m, box) == 0 and m.has(DESIRED)
    assert not m.has(WSL_DOWN) and not m.has(["docker", "desktop"]) and m.size == (22528, 20)
    assert box["cfg"].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "refused" and "inside the session window" in row["reason"]
    note, new = step({}, at(MON, 8, 21), box, have=None)
    assert note["incidents"] == [], "a refusal is a plain row, never an incident"


def test_a_stack_that_did_not_rest_keeps_its_size_and_no_container_is_stopped(box):
    m = Machine(at(MON, 8, 0), box["cfg"], app=True, feed=True)     # deployed overnight: the collector runs
    assert switch(m, box) == 2
    assert not m.has(WSL_DOWN) and not any("Run-Docker.ps1" in " ".join(e) for _, e in m.events)
    assert m.feed == set(rc.FEED) and m.app == set(rc.APP_SERVICES)
    assert "container(s) still run (marketmind-prod-ai, marketmind-prod-broker" in vm_rows(box["state"])[-1]["reason"]


def test_the_same_containers_blocking_two_moments_in_a_row_raise_one_plain_alert(box):
    for when in (at(MON, 8, 0), at(MON, 19, 0)):
        m = Machine(when, box["cfg"], size=(22528, 20) if when.hour == 8 else (12288, 12))
        m.others = {"mm-local-web"}                                 # the local copy on :3000
        assert switch(m, box) == 2
    note, state = step({}, at(MON, 19, 1), box)
    names = [i["reason"] for i in note["incidents"]]
    assert len(names) == 1 and "these containers kept running: mm-local-web" in names[0]
    assert step(state, at(MON, 19, 2), box)[0]["incidents"] == [], "one alert per repeat"


def test_the_start_and_rest_log_say_whether_switching_is_on_and_where_from(box, monkeypatch):
    assert rc.vm_switch_line({"MM_WSL_VM_SWITCH": "1"}, lambda n: "1") == (
        "WSL size switching ON: this process sees MM_WSL_VM_SWITCH=1; the user environment has MM_WSL_VM_SWITCH=1")
    stale = rc.vm_switch_line({}, lambda n: "1")
    assert stale.startswith("WSL size switching OFF: this process does not see MM_WSL_VM_SWITCH") and "restart the watchdog task" in stale
    assert rc.vm_switch_line({}, lambda n: None).endswith("the user environment does not set MM_WSL_VM_SWITCH")
    monkeypatch.setattr(rc, "user_env_value", lambda n: None)
    m = Machine(at(MON, 8, 0), box["cfg"])
    start(m, box)
    log = (box["state"] / rc.START_LOG).read_text(encoding="utf-8")
    assert "WSL size switching ON: this process sees MM_WSL_VM_SWITCH=1" in log
    monkeypatch.setattr(rc, "nightly_decision", lambda *a, **k: {"action": "skip", "reason": "no room"})
    rc.do_rest(Machine(at(FRI, 19, 0), box["cfg"], size=(16384, 16)), "2026-10-16", state_dir=box["state"],
               freeze_held=False, conf=CONF, schedule=SCHEDULE, wslconfig=box["cfg"], mutex=lambda n: False)
    rows = [json.loads(x) for x in (box["state"] / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert next(r for r in reversed(rows) if r.get("event") == "rest")["vm_switch"].startswith("WSL size switching ON")


@pytest.mark.parametrize("busy,why", [
    ({"mutex": lambda n: n == rc.RUN_DOCKER_MUTEX}, "Run-Docker lock"),       # the 04:30 snapshot run late at 08:00
    ({"mutex": lambda n: n == rc.EXTERNAL_COPY_MUTEX}, "external-copy lock"),  # Copy-BackupToDrive, Mirror-Archive, a compact
    ({"wsl_busy": 2}, "2 test, gate, study or AI-training process(es) run in WSL"),
])
def test_compact_disks_refusals_hold_the_switch(box, busy, why):
    m = Machine(at(MON, 8, 0), box["cfg"], wsl_busy=busy.get("wsl_busy", 0))
    assert switch(m, box, mutex=busy.get("mutex", lambda n: False)) == 2 and not m.has(WSL_DOWN)
    assert why in vm_rows(box["state"])[-1]["reason"]
    assert step({}, at(MON, 8, 1), box)[0]["incidents"] == []


def test_lock_contention_with_the_rest_is_a_refusal(box):
    def held(*a, **k):
        raise rc.DeployLockBusy("rest 2026-10-16")
    m = Machine(at(MON, 7, 30), box["cfg"], size=(16384, 16))
    assert switch(m, box, locker=held) == 2 and not m.has(WSL_DOWN)
    assert "deploy lock (rest 2026-10-16)" in vm_rows(box["state"])[-1]["reason"]


def test_the_hard_rule_is_asked_again_just_before_the_restart(box):
    # the busy checks took 2 min (08:04 -> 08:06): the window is now within the switch's 10 min
    m = Machine(at(MON, 8, 4), box["cfg"], slow={"docker ps --format": 59, "wsl.exe -d": 59})
    assert switch(m, box) == 2 and not m.has(WSL_DOWN)
    assert "checked again just before the restart" in vm_rows(box["state"])[-1]["reason"]


# ── bounded: a slow or failing restart ───────────────────────────────────────────────────────────────────────────
def test_at_0804_a_slow_restart_with_a_silent_engine_gives_up_before_the_window(box):
    m = Machine(at(MON, 8, 4), box["cfg"], slow={"docker desktop stop": 240}, engine_never=True)
    assert switch(m, box, desktop_app=lambda: None) == 1
    assert m.last_at() <= at(MON, 8, 14), "every step counted down to the deadline, before the 08:15 window"
    assert box["cfg"].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    row = vm_rows(box["state"])[-1]
    assert row["result"] == "failed" and "did not answer by 08:14 IST" in row["reason"]
    assert "unknown until Docker answers" in row["reason"] and "earlier size" in row["reason"]
    note, new = step({}, at(MON, 8, 15), box, have=(22000.0, 16))
    reasons = [i["reason"] for i in note["incidents"]]
    assert len(reasons) == 2 and reasons[0].startswith("WSL size switch to the session size failed")
    assert "in the session of 2026-10-19" in reasons[1]          # the wrong size in the session says so too
    again, _ = step(new, at(MON, 9, 0), box, have=(22000.0, 16))
    assert again["incidents"] == [], "one incident each"


def test_a_hanging_wsl_shutdown_times_out_and_the_vm_keeps_its_size(box):
    m = Machine(at(MON, 7, 0), box["cfg"], size=(16384, 16), slow={"wsl.exe --shutdown": 9999})   # night: wants 22 GB
    assert switch(m, box) == 1 and m.size == (16384, 16)
    assert m.last_at() <= at(MON, 7, 10)
    reason = vm_rows(box["state"])[-1]["reason"]
    assert "wsl --shutdown failed" in reason and "the VM keeps 15.7 GB / 16 CPUs" in reason


def test_a_failed_docker_desktop_start_says_which_size_boots_next(box):
    m = Machine(at(MON, 8, 0), box["cfg"], desktop_start_exit=1)
    assert switch(m, box) == 1 and box["cfg"].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    assert "a VM that boots from now on gets the earlier size" in vm_rows(box["state"])[-1]["reason"]


def test_docker_back_on_the_wrong_size_says_the_size_in_force(box):
    m = Machine(at(MON, 8, 0), box["cfg"], ignores_config=True)
    assert switch(m, box) == 1
    reason = vm_rows(box["state"])[-1]["reason"]
    assert "The VM runs at 21.7 GB / 20 CPUs now" in reason and "applies from the next WSL restart" in reason


def test_a_partial_write_leaves_the_owners_file_whole_and_nothing_restarts(box, monkeypatch):
    def broken(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(rc.os, "replace", broken)
    m = Machine(at(MON, 8, 0), box["cfg"])
    assert switch(m, box) == 1 and not m.has(WSL_DOWN)
    assert box["cfg"].read_bytes() == OWNER_WSLCONFIG.encode("utf-8")
    assert not list(box["cfg"].parent.glob("*.mm-tmp-*"))
    assert "could not be written" in vm_rows(box["state"])[-1]["reason"]


# ── the night and other days ─────────────────────────────────────────────────────────────────────────────────────
def test_the_night_rest_switches_after_the_stack_stopped_and_before_the_nightly_suite(box, monkeypatch):
    monkeypatch.setattr(rc, "nightly_decision", lambda *a, **k: {"action": "start", "reason": "room tonight"})
    m = Machine(at(FRI, 19, 0), box["cfg"], size=(16384, 16), app=True)
    assert rc.do_rest(m, "2026-10-16", state_dir=box["state"], freeze_held=False, conf=CONF, schedule=SCHEDULE,
                      wslconfig=box["cfg"], mutex=lambda n: False) == 0
    assert m.index(WSL_DOWN) < m.index(["START", *[str(a) for a in rc.NIGHTLY]])
    assert m.size == (22528, 20) and not m.has(DESIRED), "the stack stays at rest"


def test_after_the_close_the_night_size_is_expected_and_the_watchdog_switches_to_it(box):
    # owner 10 Dec 2026: the after-close jobs run on the night size, not on the market-hours one until the night rest
    assert rc.vm_expected(at(FRI, 16, 30), CONF, SCHEDULE, {})["part"] == "night"
    on_session = (16084.0, 16)
    note, state, launched = align_run({}, at(FRI, 16, 0), box, have=on_session)
    assert launched == [rc.ALIGN_ARGV] and state["vm_align"]["part"] == "night" and "start" not in state
    assert align_run(state, at(FRI, 16, 5), box, have=on_session)[2] == [], "the switch is given its time"
    assert align_run(state, at(FRI, 16, 11), box, have=on_session)[2] == [rc.ALIGN_ARGV], "retried until it is right"
    note, state, launched = align_run(state, at(FRI, 16, 12), box)
    assert launched == [] and "at the night size" in note["reason"] and state["vm_align"] == {}


def test_a_running_job_or_rebuild_never_holds_the_switch(box):
    m = Machine(at(FRI, 16, 0), box["cfg"], size=(16384, 16), app=True, feed=True)
    m.jobs_top = "PID COMMAND\n1 python -m jobs.loop\n77 python -m backtest.core.cli run"
    m.rebuild = {"version_state": "STALE", "rebuild": {"state": "RUNNING", "started_at": "15:50"}}
    assert align(m, box) == 0 and m.size == (22528, 20)
    assert m.app == set(rc.APP_SERVICES) and m.feed == set(rc.FEED), "everything is up again"
    row = vm_rows(box["state"])[-1]
    assert (row["result"], row["part"], row["by"]) == ("switched", "night", "mm vm-align")


def test_a_non_trading_day_keeps_the_night_size(box):
    m = Machine(at(SAT, 8, 0), box["cfg"])
    assert start(m, box) == 0 and not m.has(WSL_DOWN) and m.size == (22528, 20)
    assert rc.vm_expected(at(SAT, 10, 0), CONF, SCHEDULE, {})["part"] == "night"
    assert step({}, at(SAT, 10, 0), box)[0]["incidents"] == []


def test_another_machine_never_switches(box, monkeypatch):
    monkeypatch.delenv("MM_WSL_VM_SWITCH")
    m = Machine(at(MON, 8, 0), box["cfg"])
    assert switch(m, box) == 0 and m.events == [] and vm_rows(box["state"]) == []


def test_the_alert_keys_survive_midnight(box):
    # a failed row is one incident however many runs and days follow; the wrong size is one per session day
    rc.log_row(box["state"], {"at": at(THU, 19, 5).isoformat(), "event": rc.VM_SIZE_EVENT, "session": "2026-10-15",
                              "part": "night", "result": "failed", "reason": "x"})
    first, state = step({}, at(THU, 23, 59), box)
    after, state = step(state, at(FRI, 0, 1), box)
    assert len(first["incidents"]) == 1 and after["incidents"] == []
    fri, state = step(state, at(FRI, 9, 0), box, have=(22000.0, 16))
    assert ["in the session of 2026-10-16" in i["reason"] for i in fri["incidents"]] == [True]
    later, state = step(state, at(FRI, 14, 0), box, have=(22000.0, 16))
    assert later["incidents"] == []


# ── wiring and the heavy profile's config line ───────────────────────────────────────────────────────────────────
def test_the_watchdog_only_alerts_and_the_heavy_profile_asks_the_vm_size():
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    body = src.split("rest_incidents = rest_incident_actions(rest_note)", 1)[1].split("report = {", 1)[0]
    assert "REST.vm_size_step(" in body and 'rest_incidents += vm_size_note.get("incidents")' in body
    assert "launch" not in body.split("REST.vm_size_step(", 1)[1].split(")", 1)[0]
    assert "vm_size_fn=vm_size_live if live else None" in src and "vm_size_fn=vm_size_live, vm_switch=" in src
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    assert "'vm-size'" in mm and "rest_cycle.py" in mm


def test_the_heavy_profile_above_the_night_vm_is_one_plain_line():
    over = {**CONF, "JOBS_CPUS_HEAVY": "18", "WSL_VM_NIGHT_CPUS": "16"}
    assert wd.heavy_fit_line(over) == ("deploy/ops.conf: JOBS_CPUS_HEAVY 18 is above WSL_VM_NIGHT_CPUS 16 minus the 2 CPUs "
                                       "kept for the live services: heavy jobs get 14 CPUs (the owner's values are kept; "
                                       "the owner decides)")
    # the live ops.conf: a mismatch is always said (17 Nov: the owner's 18 in the 16-CPU night VM), a fit never
    live = float(CONF["JOBS_CPUS_HEAVY"]) > float(CONF["WSL_VM_NIGHT_CPUS"]) - wd.JOBS_HEAVY_LIVE_CPUS_DEFAULT
    assert ("JOBS_CPUS_HEAVY" in wd.heavy_fit_line(CONF)) == live
    assert wd.heavy_fit_line({**CONF, "JOBS_CPUS_HEAVY": "14"}) == ""
    assert "JOBS_MEMORY_HEAVY_MB 22000" in wd.heavy_fit_line({**CONF, "JOBS_CPUS_HEAVY": "14", "JOBS_MEMORY_HEAVY_MB": "22000"})


# ── reopened 19 Nov 2026: a night release had the stack up before 08:00, so no morning start ran and the VM kept the
# night size all session (20 CPUs / 21.5 GiB at 08:54, no vm_size row since 17 Nov). Old code: every test below fails
# (no wake size, no align step, no vm-align, a warning that said only "did not happen or failed"). ─────────────────────
def resting(box, session="2026-10-16"):
    rc.write_marker(box["state"], rc.RESTING_FILE, {"session": session, "since": "2026-10-16T16:08:00+00:00", "by": "mm rest"})


def wake(m: Machine, box, **kw) -> int:
    return rc.do_wake_size(m, state_dir=box["state"], smoke_dir=box["smoke"], conf=CONF, schedule=SCHEDULE,
                           wslconfig=box["cfg"], mutex=lambda n: False, **kw)


def align(m: Machine, box, **kw) -> int:
    return rc.do_align(m, state_dir=box["state"], smoke_dir=box["smoke"], conf=CONF, schedule=SCHEDULE,
                       wslconfig=box["cfg"], mutex=kw.pop("mutex", lambda n: False), poll_seconds=15, **kw)


def rows_of(state_dir: Path, event: str) -> list[dict]:
    path = state_dir / rc.REST_LOG
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    return [r for r in rows if r.get("event") == event]


def align_run(state, now, box, *, have=(22016.0, 20), resting_now=False, busy=""):
    new, launched = {}, []
    note = rc.align_step(state, new, CONF, now.timestamp(), schedule=SCHEDULE, have_fn=lambda: have,
                         resting=resting_now, busy=busy, launch=launched.append, state_dir=box["state"], dry_run=False)
    return note, new, launched


@pytest.mark.parametrize("now,part", [
    (at(MON, 5, 59), "night"),      # a rest can still follow: the heavy night jobs keep the night size
    (at(MON, 6, 0), "session"),     # the night's last rest time (NIGHTLY_RUN_MINUTES before 08:00) is over
    (at(MON, 7, 59), "session"),
    (at(MON, 8, 0), "session"),
    (at(FRI, 16, 30), "night"),     # after the close: the next session morning is Monday
    (at(SAT, 10, 0), "night"),
])
def test_a_stack_started_after_the_nights_last_rest_time_is_the_sessions_stack(now, part):
    assert rc.vm_wake_part(now, CONF, SCHEDULE) == part


def test_a_night_release_onto_the_resting_stack_sets_the_session_size_before_it_starts_anything(box):
    resting(box)
    m = Machine(at(MON, 6, 27), box["cfg"])                         # 19 Nov: the release of 06:27, stack at rest
    assert wake(m, box) == 0 and m.size == (16384, 16)
    assert not any("Run-Docker.ps1" in " ".join(e) for _, e in m.events) and not m.has(DESIRED), "the deploy starts it"
    row = vm_rows(box["state"])[-1]
    assert (row["result"], row["part"], row["by"]) == ("switched", "session", "mm deploy (resting stack)")
    early = Machine(at(MON, 2, 0), box["cfg"])                      # a rest can still follow: the night size stays
    assert wake(early, box) == 0 and not early.has(WSL_DOWN) and early.size == (22528, 20)


def test_a_wake_never_switches_a_stack_that_is_not_at_rest_and_stops_the_deploy_only_without_docker(box):
    up = Machine(at(MON, 6, 27), box["cfg"], app=True, feed=True)
    assert wake(up, box) == 0 and not up.has(WSL_DOWN), "no resting mark: nothing switched"
    resting(box)
    news = Machine(at(MON, 6, 27), box["cfg"])
    news.others = {"marketmind-prod-ai"}                            # the ai container up for a news run
    assert wake(news, box) == 0 and not news.has(WSL_DOWN) and "container(s) still run" in vm_rows(box["state"])[-1]["reason"]
    dead = Machine(at(MON, 6, 27), box["cfg"], engine_never=True, slow={"docker desktop stop": 240})
    assert wake(dead, box, desktop_app=lambda: None, engine_wait_minutes=1) == 1
    assert any("Docker is not answering" in line for line in dead.lines)


def test_before_a_session_morning_the_watchdog_starts_the_align_once(box):
    assert align_run({}, at(MON, 7, 44), box)[2] == [], "before the window"
    note, state, launched = align_run({"start": {"day": "2026-10-19", "attempts": []}}, at(MON, 7, 45), box)
    assert launched == [rc.ALIGN_ARGV] and note["result"] == "vm-align launched"
    assert state["vm_align"]["part"] == "session" and state["start"]["attempts"] == [at(MON, 7, 45).timestamp()]
    assert [r["result"] for r in rows_of(box["state"], rc.VM_ALIGN_EVENT)] == ["launched"]
    assert align_run(state, at(MON, 7, 46), box)[2] == [], "the switch is given its time"
    # the 08:00 start waits for it (the align is the morning's start attempt), and takes over after its grace
    waits = rc.start_decision(at(MON, 8, 0), window={"day": "2026-10-19", "session": True, "start": "08:00", "clock": "08:00"},
                              rested=None, stack_up=False, maintenance=False, attempts=state["start"]["attempts"])
    assert waits["action"] == "none" and "still being given its time" in waits["reason"]


@pytest.mark.parametrize("now,kw,why", [
    (at(MON, 7, 50), {}, "session window is on or close"),           # the switch's worst case would pass the morning start
    (at(SAT, 7, 46), {}, "at the night size"),                      # not a session morning
    (at(MON, 7, 46), {"resting_now": True}, "its next start sets the size"),
    (at(MON, 7, 46), {"have": (16084.0, 16)}, "at the session size"),
    (at(MON, 12, 0), {}, "session window is on or close"),           # never inside the session
])
def test_the_align_starts_nothing_at_any_other_time_or_when_it_is_not_needed(box, now, kw, why):
    note, _, launched = align_run({}, now, box, **kw)
    assert launched == [] and why in note["reason"] and rows_of(box["state"], rc.VM_ALIGN_EVENT) == []


def test_a_deploy_holds_the_align_with_one_plain_row_and_it_is_tried_again(box):
    note, state, launched = align_run({}, at(MON, 7, 45), box, busy="a deploy holds the deploy lock (deploy abc)")
    again, state, launched2 = align_run(state, at(MON, 7, 46), box, busy="a deploy holds the deploy lock (deploy abc)")
    assert launched == launched2 == [] and len(rows_of(box["state"], rc.VM_ALIGN_EVENT)) == 1
    assert rows_of(box["state"], rc.VM_ALIGN_EVENT)[0]["result"] == "held"
    assert align_run(state, at(MON, 7, 47), box)[2] == [rc.ALIGN_ARGV], "the deploy ended inside the window"


def test_the_align_stops_the_stack_sets_the_session_size_and_starts_it_again(box):
    m = Machine(at(MON, 7, 45), box["cfg"], app=True, feed=True)    # woken by a release at 04:19: up on the night size
    assert align(m, box) == 0
    down = next(i for i, (_, e) in enumerate(m.events) if "Run-Docker.ps1" in " ".join(e) and "down" in e)
    order = [down, m.index(WSL_DOWN), m.index(["START", "explorer.exe"]), m.index(DESIRED)]
    assert order == sorted(order) and m.size == (16384, 16)
    assert m.app == set(rc.APP_SERVICES) and m.feed == set(rc.FEED), "both projects are up again"
    assert m.last_at() < at(MON, 8, 0) and not (box["state"] / rc.RESTING_FILE).exists()
    assert [r["result"] for r in rows_of(box["state"], rc.VM_ALIGN_EVENT)] == ["stopped"]
    row = vm_rows(box["state"])[-1]
    assert (row["result"], row["part"], row["by"]) == ("switched", "session", "mm vm-align")


@pytest.mark.parametrize("now,setup,why", [
    (at(MON, 6, 30), {}, "not now"),                                # either size is right until the morning's minutes
    (at(MON, 7, 51), {}, "not now"),
    (at(MON, 11, 0), {}, "not now"),                                # the session: never
    (at(MON, 7, 45), {"wsl_busy": 3}, "3 test, gate, study or AI-training process(es) run in WSL"),
    (at(MON, 7, 45), {"others": {"mm-local-web"}}, "outside the production stack run (mm-local-web)"),
    (at(MON, 7, 45), {"mutex": lambda n: n == rc.RUN_DOCKER_MUTEX}, "Run-Docker lock"),
])
def test_the_align_refuses_and_stops_nothing(box, now, setup, why):
    m = Machine(now, box["cfg"], app=True, feed=True, wsl_busy=setup.get("wsl_busy", 0))
    m.others = setup.get("others", set())
    assert align(m, box, **({"mutex": setup["mutex"]} if "mutex" in setup else {})) == 2
    assert not any("Run-Docker.ps1" in " ".join(e) for _, e in m.events) and not m.has(WSL_DOWN)
    assert m.app == set(rc.APP_SERVICES) and m.feed == set(rc.FEED) and not (box["state"] / rc.RESTING_FILE).exists()
    row = rows_of(box["state"], rc.VM_ALIGN_EVENT)[-1]
    assert row["result"] == "refused" and why in row["reason"]


def test_an_align_under_a_deploy_or_with_a_failed_stop_changes_nothing(box):
    def held(*a, **k):
        raise rc.DeployLockBusy("deploy 215603b3")
    m = Machine(at(MON, 7, 45), box["cfg"], app=True, feed=True)
    assert align(m, box, locker=held) == 2 and m.events[-1][1][:2] == ["docker", "info"]
    assert "deploy lock (deploy 215603b3)" in rows_of(box["state"], rc.VM_ALIGN_EVENT)[-1]["reason"]

    class StuckDown(Machine):
        def run(self, argv, timeout=3600):
            if "Run-Docker.ps1" in " ".join(str(a) for a in argv) and "down" in argv:
                return 1, "compose down failed"
            return super().run(argv, timeout)
    stuck = StuckDown(at(MON, 7, 45), box["cfg"], app=True, feed=True)
    assert align(stuck, box) == 1 and not stuck.has(WSL_DOWN) and not (box["state"] / rc.RESTING_FILE).exists()
    assert rows_of(box["state"], rc.VM_ALIGN_EVENT)[-1]["result"] == "failed"


def test_a_wrong_size_in_the_session_says_what_was_tried_and_that_the_owner_has_no_step(box):
    rc.log_row(box["state"], {"at": at(THU, 7, 45).isoformat(), "event": rc.VM_ALIGN_EVENT, "result": "refused",
                              "by": "mm vm-align", "session": "2026-10-15", "reason": "a backtest rebuild is running"})
    note, _ = step({}, at(THU, 9, 0), box, have=(22016.0, 20))
    line = note["incidents"][0]["reason"]
    assert "Last attempt 15 Oct 07:45 IST (mm vm-align): refused, a backtest rebuild is running" in line
    assert "Nothing restarts in the session" in line and "no step for the owner" in line
    assert "on the morning of 2026-10-16 the watchdog stops the stack at 07:45 IST" in line
    assert "after the session window the watchdog sets the night size by itself" in line
    off = rc.vm_advice(at(THU, 19, 0), CONF, SCHEDULE, box["state"])
    assert "The watchdog keeps the size by itself" in off and off.endswith("scripts\\mm.ps1 vm-align.")
    assert rc.vm_advice(at(THU, 9, 0), CONF, SCHEDULE, box["state"] / "none").startswith("No switch was tried yet.")
    # the watchdog's warning (heavy-work.json) carries the same words instead of "did not happen or failed"
    warned = wd.vm_size_warning(22016, CONF, {"part": "session", **SESSION, "advice": lambda: "what follows"})
    assert warned == "WSL VM has 22016 MB, the session size is WSL_VM_SESSION_MEMORY_MB=16384. what follows"


def test_after_the_nights_last_rest_time_both_sizes_are_right_until_the_align_minutes(box):
    early = rc.vm_expected(at(MON, 6, 30), CONF, SCHEDULE, {"rested_session": "2026-10-16"})
    assert early["part"] == "night" and early["also_mb"] == SESSION["memory_mb"]
    assert wd.vm_size_warning(16084, CONF, early) == "" and wd.vm_size_warning(22016, CONF, early) == ""
    assert rc.vm_expected(at(MON, 7, 46), CONF, SCHEDULE, {"rested_session": "2026-10-16"})["part"] == "session"
    assert "also_mb" not in rc.vm_expected(at(MON, 5, 0), CONF, SCHEDULE, {"rested_session": "2026-10-16"})


def test_the_deploy_and_the_watchdog_are_wired_to_the_two_new_moments():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    deploy = mm.split("function DeployWithSmoke", 1)[1]
    assert deploy.index("(WakeVmSize) -ne 0") < deploy.index("Set-MmDesiredStack"), "before anything is recorded or started"
    assert "'vm-size' '--wake'" in mm and "'vm-align'" in mm
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "REST.align_step(" in src and "REST.vm_advice(" in src
    assert rc.ALIGN_ARGV[-1] == "vm-align"
