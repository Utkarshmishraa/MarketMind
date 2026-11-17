"""T-2063 (owner 26 Oct 2026): after the after-close chain the HOST stops the production stack and the local AI for the
night (a container cannot stop Docker); in the morning ONE command (scripts/mm.ps1 start) starts everything, waits until
it is healthy, checks readiness, says to log in to Kite and does the rest by itself after the login.

Fixed clocks, a fake host (no Docker, no Kite, no process is started, no secret is read). Fails on the old code: there
was no rest step (the stack ran all night for the 01:30 / 02:00 jobs), no resting state (a stopped stack read as
"docker not answering" every minute) and no start / morning command in scripts/mm.ps1."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t2063", ROOT / "deploy" / "docker" / "rest_cycle.py")


@pytest.fixture(autouse=True)
def _no_real_deploy_lock(monkeypatch):
    """T-2442: the rest takes the machine's deploy lock; a test never touches the real local-data one."""
    monkeypatch.setattr(rc, "acquire_deploy_lock", lambda *a, **k: rc._NoLock())
wd = _load("watchdog_t2063", ROOT / "deploy" / "docker" / "watchdog.py")
CONF = rc.POLICY.load_conf()   # T-3443: the rest's own time limits (MORNING_START, FREEZE_END) come from ops.conf
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
FRI, SAT, MON = date(2026, 10, 16), date(2026, 10, 17), date(2026, 10, 19)


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


# ── the session rule and the decision ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,expected", [
    (at(FRI, 16, 0), FRI),                         # after the F&O close (15:40): today's session
    (at(FRI, 15, 0), date(2026, 10, 15)),          # in session: the one before
    (at(SAT, 10, 0), FRI),                         # weekend: Friday's
    (at(date(2026, 11, 10), 18, 0), date(2026, 11, 9)),    # Tue 10 Nov, NSE holiday: Monday's
    (at(date(2026, 11, 8), 16, 30), date(2026, 11, 8)),     # Muhurat Sun 8 Nov after its close
])
def test_the_newest_closed_session_comes_from_the_session_schedule(now, expected):
    assert rc.newest_closed_session(now, SCHEDULE) == expected


def test_an_unreadable_schedule_never_rests():
    assert rc.newest_closed_session(at(FRI, 18), None) is None
    assert rc.rest_decision({"session": "2026-10-16", "done": True}, session=None, rested=None, awake=None,
                            enabled=True, freeze_held=False, maintenance=False)["action"] == "none"


DONE = {"session": "2026-10-16", "done": True, "verdict": "OK", "critical": ["backtest_fetch", "backtest_run"],
        "critical_not_ok": []}


@pytest.mark.parametrize("kw,summary,why", [
    ({"enabled": False}, DONE, "CHAIN_REST_ENABLED=0"),
    ({"rested": "2026-10-16"}, DONE, "already rested"),
    ({"awake": "2026-10-16"}, DONE, "the owner started the machine"),
    ({"freeze_held": True}, DONE, "change freeze"),
    ({"maintenance": True}, DONE, "a deploy is running"),
    ({}, None, "no chain summary"),
    ({}, {"session": "2026-10-15", "done": True}, "has not finished"),
    ({}, {"session": "2026-10-16", "done": False}, "still running"),
])
def test_the_stack_rests_only_after_the_newest_chain_is_done(kw, summary, why):
    args = {"session": FRI, "rested": None, "awake": None, "enabled": True, "freeze_held": False, "maintenance": False,
            **kw}
    decision = rc.rest_decision(summary, **args)
    assert decision["action"] == "none" and why in decision["reason"]


def test_a_done_chain_of_the_newest_session_rests():
    decision = rc.rest_decision(DONE, session=FRI, rested="2026-10-15", awake="2026-10-15", enabled=True,
                                freeze_held=False, maintenance=False)
    assert decision["action"] == "rest" and decision["session"] == "2026-10-16"


def test_the_watchdog_step_starts_the_rest_once_and_reads_the_summary_from_the_jobs_container(tmp_path):
    calls, launched = [], []

    def docker(*args, timeout=60):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, json.dumps(DONE), "")
    now = at(FRI, 18, 10).timestamp()
    state, new = {}, {}
    out = rc.rest_step(state, new, {**CONF, "CHAIN_REST_ENABLED": "1"}, now, dry_run=False, maintenance=False,
                       freeze_held=False, schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "rest" and new["rest"]["rested_session"] == "2026-10-16"
    assert calls == [("exec", "marketmind-prod-jobs", "cat", "/var/lib/mia/jobs/batch_scheduler/chain/latest.json")]
    assert launched[0][-2:] == ["rest", "2026-10-16"] and launched[0][-3].endswith("mm.ps1")
    again = rc.rest_step(new, {}, {}, now + 60, dry_run=False, maintenance=False, freeze_held=False,
                         schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path)
    assert again["action"] == "none" and len(launched) == 1 and len(calls) == 1   # no second read, no second rest


def test_a_done_chain_with_a_failed_critical_job_keeps_the_stack_up_and_says_why_once(tmp_path):
    # T-2098 (prod 26 Oct): backtest_run FAILED in the chain and only a later retry succeeded; the rest must wait for it
    failed = {**DONE, "verdict": "FAILED", "critical_not_ok": [
        {"job": "backtest_run", "status": "FAILED", "reason": "another backtest run holds the lock"}]}
    decision = rc.rest_decision(failed, session=FRI, rested=None, awake=None, enabled=True, freeze_held=False,
                                maintenance=False)
    assert decision["action"] == "none"
    assert decision["reason"] == ("the after-close chain of 2026-10-16 ended, but backtest_run did not succeed "
                                  "(failed: another backtest run holds the lock): the stack stays up so it can run again")
    old = {k: v for k, v in DONE.items() if k not in ("critical", "critical_not_ok")}   # no critical check: fail closed
    assert rc.rest_decision(old, session=FRI, rested=None, awake=None, enabled=True, freeze_held=False,
                            maintenance=False)["action"] == "none"
    waiting = {"session": "2026-10-16", "done": False, "waiting": ["vix_history"]}
    assert "still to run: vix_history" in rc.rest_decision(waiting, session=FRI, rested=None, awake=None, enabled=True,
                                                             freeze_held=False, maintenance=False)["reason"]
    docker = lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(failed), "")   # noqa: E731
    launched, state = [], {}
    for minute in range(3):                                  # the watchdog runs every minute
        new = {}
        rc.rest_step(state, new, {}, at(FRI, 18, 10 + minute).timestamp(), dry_run=False, maintenance=False,
                     freeze_held=False, schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path)
        state = new
    rows = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert launched == [] and [r["event"] for r in rows] == ["rest_held"] and rows[0]["reason"] == decision["reason"]


def test_a_morning_catch_up_chain_never_stops_the_machine_the_owner_started(tmp_path):
    rc.write_marker(tmp_path, rc.AWAKE_FILE, {"session": "2026-10-16", "by": "mm start"})
    launched = []
    out = rc.rest_step({}, {}, {}, at(SAT, 9).timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=lambda *a, **k: pytest.fail("no read needed"),
                       launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "none" and "the owner started the machine" in out["reason"] and launched == []


def test_the_summary_path_is_the_scheduler_state_folder_of_compose():
    compose = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
    state = re.search(r"^x-batch-state-file:\s*&batch-state-file\s+(\S+)", compose, re.M).group(1)
    assert rc.summary_path() == state.rsplit("/", 1)[0] + "/chain/latest.json"
    chain_src = (ROOT / "core" / "jobs" / "chain.py").read_text(encoding="utf-8")
    assert 'DIR_NAME = "chain"' in chain_src and '"latest.json"' in chain_src


# ── rest and start through a fake host ─────────────────────────────────────────────────────────────────────────

class Host:
    def __init__(self, now: datetime, *, down_exit=0, healthy_after=0, login_after=0, facts="FRESH", go_exit=0,
                 facts_from: datetime | None = None):
        self.clock, self.lines, self.commands, self.started, self.facts_from = now, [], [], [], facts_from
        self.down_exit, self.healthy_after, self.login_after = down_exit, healthy_after, login_after
        self.facts, self.go_exit, self.ps_calls, self.health_calls = facts, go_exit, 0, 0

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        if "Run-Docker.ps1" in " ".join(argv):
            return (self.down_exit if "down" in argv else 0), "done"
        if argv[:2] == ["docker", "ps"]:
            self.ps_calls += 1
            ok = self.ps_calls > self.healthy_after
            return 0, "\n".join(f"{s} Up 2 minutes ({'healthy' if ok else 'health: starting'})" for s in rc.TIER1)
        if any(str(a).endswith("go_no_go.py") for a in argv):
            return self.go_exit, "MORNING GO / NO-GO\n  PASS Docker"
        if any(str(a).endswith("settings_overview.py") for a in argv):
            return 0, "POLICY OK"
        return 0, ""

    def http(self, url, timeout=10):
        assert url.count("/api/") == 1, url   # T-3091: an address names its service once (/api/ideas/api/ideas/... is a 404)
        if url.endswith("/api/version"):
            return None, None
        if url.endswith("/api/ideas/health"):
            self.health_calls += 1
            return 200, {"zerodha": "connected" if self.health_calls > self.login_after else "disconnected"}
        if url.endswith("/contract-facts"):
            early = self.facts_from is not None and self.clock < self.facts_from
            return 200, {"symbols": {"NIFTY": {"state": "EARLY" if early else self.facts}}}
        if url.endswith("/batch-health"):
            return 200, {"backtest_results": {"message": "Backtest results are current (through Fri 16 Oct 2026)."},
                         "backtest_version": {"version_state": "CURRENT"},
                         "chain": {"line": "After-close chain for Fri 16 Oct: 28 of 28 jobs succeeded.",
                                   "ready_line": "Overnight: priority list unchanged (2 listed). Nothing waits for your approval."}}
        return None, None

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def say(self, line):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines)


def test_rest_marks_the_night_stops_the_stack_and_the_local_ai(tmp_path):
    host = Host(at(FRI, 18, 12))
    assert rc.do_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False) == 0
    assert rc.read_marker(tmp_path, rc.RESTING_FILE)["session"] == "2026-10-16"
    down = host.commands[0]
    assert down[-2:] == ["-Action", "down"] and down[0] == "powershell.exe" and "-File" in down
    # T-3804: then the VM size is read (docker info; this fake reports none, so nothing switches)
    assert [c[:3] for c in host.commands[1:]] == [["taskkill", "/IM", "ollama app.exe"], ["taskkill", "/IM", "ollama.exe"],
                                                   ["docker", "info", "--format"]]
    row = json.loads((tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    assert row["event"] == "rest" and row["docker_down_exit"] == 0 and len(row["ollama"]) == 2
    # T-2123: the night's full suite (a report, never a blocker) starts once the stack rests
    assert host.started == [rc.NIGHTLY] and rc.NIGHTLY[-1] == "nightly" and row["nightly"]


def test_rest_is_refused_in_the_freeze_and_a_failed_stop_leaves_no_resting_state(tmp_path):
    host = Host(at(FRI, 10, 0))
    assert rc.do_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=True) == 2 and host.commands == []
    failing = Host(at(FRI, 18, 12), down_exit=1)
    assert rc.do_rest(failing, "2026-10-16", state_dir=tmp_path, freeze_held=False) == 1
    assert rc.read_marker(tmp_path, rc.RESTING_FILE) is None and len(failing.commands) == 1   # Ollama left alone


@pytest.fixture
def morning(tmp_path, monkeypatch):
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    (data / "ai-mode").write_text("always", encoding="utf-8")
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "1234567890abcdef")
    # T-2442: no desired-stack record yet and no deploy running (never the machine's own local-data)
    monkeypatch.setattr(rc, "desired_stack", lambda *a, **k: {})
    monkeypatch.setattr(rc, "deploy_lock", lambda *a, **k: "")
    # the host's Ollama install is not part of the test: a fixed tray-app path (PATH differs per machine and gate)
    monkeypatch.setattr(rc, "ollama_app", lambda: Path("C:/Ollama/ollama app.exe"))
    rc.write_marker(data / "watchdog", rc.RESTING_FILE, {"session": "2026-10-16"})
    return data / "watchdog"


def test_the_morning_start_brings_everything_up_and_waits_for_the_kite_login(morning):
    host = Host(at(MON, 8, 0), healthy_after=2, login_after=2)
    assert rc.do_start(host, state_dir=morning, session="2026-10-16", poll_seconds=15) == 0
    assert rc.read_marker(morning, rc.RESTING_FILE) is None                         # the watchdog heals again
    assert rc.read_marker(morning, rc.AWAKE_FILE)["session"] == "2026-10-16"         # no rest after a catch-up chain
    assert host.started and host.started[0][0].endswith("ollama app.exe")            # ai-mode always: Ollama first
    # T-2442: the app stack as the desired-stack record says (start-desired: its images, -NoBuild, never a build)
    assert rc.START_DESIRED in host.commands and rc.START_DESIRED[-2:] == ["start-desired", "-FromStart"]
    assert "1234567890abcdef"[:8] in host.text()                                     # no record yet: last-good.txt
    names = [Path(str(c[1])).name for c in host.commands if len(c) > 1 and str(c[1]).endswith(".py")]
    assert names == ["settings_overview.py", "go_no_go.py", "go_no_go.py"]          # readiness, then again after login
    verify = next(c for c in host.commands if str(c[1]).endswith("settings_overview.py"))
    assert verify[2:] == ["--verify-live", "--expect-sha", "1234567890abcdef"]
    text = host.text()
    assert text.index("every service is healthy") < text.index("NEXT: log in to Kite") < text.index("Kite connected")
    assert "http://127.0.0.1:4000/system#kite" in text and "contract facts: FRESH" in text
    assert "backtest results: Backtest results are current" in text and "last chain: After-close chain" in text
    assert "Overnight: priority list unchanged (2 listed). Nothing waits for your approval." in host.lines   # T-3203
    # T-2123: each health poll reads both projects (the app and the collector's own), so the fake turns healthy a poll sooner
    assert host.clock == at(MON, 8, 0) + timedelta(seconds=15 * 3)                  # 1 health wait + 2 login waits


def test_a_login_before_the_instrument_list_exists_waits_for_it_and_says_so(morning):
    # T-1950: the day's Kite instrument list exists from 08:35 IST (shared.session.INSTRUMENT_LIST_READY)
    host = Host(at(MON, 7, 50), facts_from=at(MON, 8, 35))
    assert rc.do_start(host, state_dir=morning, poll_seconds=60, facts_wait_minutes=5) == 0
    assert "instrument list exists from 08:35 IST" in host.text() and "contract facts: FRESH" in host.text()
    assert at(MON, 8, 35) <= host.clock < at(MON, 8, 37)   # without the list rule: gave up at 07:55, 5 min after login


def test_the_morning_start_without_waiting_stops_after_the_readiness_checks(morning):
    host = Host(at(MON, 8, 0))
    assert rc.do_start(host, state_dir=morning, wait_login=False) == 0
    assert "NEXT: log in to Kite" in host.text() and "Kite connected" not in host.text()


def test_the_morning_start_says_so_when_a_service_stays_unhealthy(morning):
    host = Host(at(MON, 8, 0), healthy_after=10_000)
    assert rc.do_start(host, state_dir=morning, healthy_wait_minutes=1, poll_seconds=15) == 1
    assert "NOT HEALTHY" in host.text() and "NEXT: log in to Kite" not in host.text()


def test_mm_ps1_has_the_start_morning_and_rest_commands():
    text = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    assert re.search(r"\{ \$_ -in @\('start', 'morning', 'rest', 'rest-collector'\) \}", text)
    assert "deploy\\docker\\rest_cycle.py" in text and "--no-wait" in text
    assert "start (or morning)" in text and "rest [session]" in text


# ── the watchdog while the stack rests ─────────────────────────────────────────────────────────────────────────

def test_a_resting_stack_is_one_plain_row_never_an_incident():
    action = wd.resting_action({"session": "2026-10-16", "since": "2026-10-16T12:45:00+00:00"})
    assert action["action"] == wd.RESTING_ACTION and "mm.ps1 start" in action["reason"]
    assert wd.RESTING_ACTION not in wd.INCIDENT_ACTIONS
    report = {"at": "20261016T131000Z", "actions": [action], "disk": {"level": "ok"}, "resting": True}
    body = wd.status_body(report, interval_seconds=60)
    assert body["resting"] is True and body["required_failing"] == "" and body["platform"] == "ok"


def test_a_missing_ollama_never_stops_the_morning_start(morning, monkeypatch):
    """28 Oct: the start crashed with FileNotFoundError looking for Ollama in the default folder; the AI is optional."""
    monkeypatch.setattr(rc, "ollama_app", lambda: None)
    host = Host(at(MON, 8, 0), healthy_after=2, login_after=2)
    assert rc.do_start(host, state_dir=morning, session="2026-10-16", poll_seconds=15) == 0
    assert not [a for a in host.started if str(a[0]).endswith("ollama app.exe")]


# ── T-2344: the collector rests right after its own after-close work, not after the whole chain ───────────────────

COLLECTOR_JOBS = ("live_reconcile", "kite_archive")   # T-2989: signal_outcomes retired


def _jobs_state(session: str, **status) -> dict:
    return {name: {session: {"status": status.get(name, "SUCCESS")}} for name in COLLECTOR_JOBS}


def _collector(jobs_state, compacted=True, **kw):
    args = {"session": FRI, "today": FRI, "collector_rested": None, "rested": None, "awake": None, "enabled": True,
            "freeze_held": False, "maintenance": False, "jobs": COLLECTOR_JOBS, **kw}
    return rc.collector_rest_decision(jobs_state, compacted, **args)


def test_the_collector_jobs_are_the_ones_batches_yaml_flags_and_the_scheduler_parses(monkeypatch):
    import sys
    import yaml
    raw = yaml.safe_load((ROOT / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))
    flagged = tuple(j["name"] for j in raw["jobs"] if j.get("collector") is True)
    assert rc.collector_jobs() == flagged == COLLECTOR_JOBS
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    sys.modules.pop("jobs.jobs", None)
    from jobs.jobs import parse_config
    assert tuple(j.name for j in parse_config(raw).jobs if j.collector) == COLLECTOR_JOBS
    for job in raw["jobs"]:   # each reads the collector's data of the session: live bars, the tick tape
        if job["name"] in COLLECTOR_JOBS:
            assert "{session}" in " ".join(job["args"]), job["name"]


def test_the_end_of_day_mark_is_the_collectors_own_compaction_marker_on_the_shared_volume():
    spool = (ROOT / "core" / "collector" / "spool.py").read_text(encoding="utf-8")
    assert f'COMPACTED_MARKER = "{rc.COMPACTED_MARKER}"' in spool
    assert f'return Path(root) / "{rc.SPOOL_DIR}" / day.isoformat()' in spool
    service = (ROOT / "core" / "collector" / "service.py").read_text(encoding="utf-8")
    assert "mark_compacted(self.cfg.data_root, day)" in service.split("async def end_session", 1)[1][:600]
    feed = (ROOT / "deploy" / "docker" / "compose.feed.yaml").read_text(encoding="utf-8")
    data_dir = re.search(r"MIA_SIGNAL_DATA_DIR:\s*(\S+)", feed).group(1)   # the collector writes where jobs reads
    assert rc.compacted_marker_path("2026-10-16") == f"{data_dir}/spool/2026-10-16/.compacted"
    assert rc.state_path() == "/var/lib/mia/jobs/batch_scheduler/state.json"


@pytest.mark.parametrize("jobs_state,compacted,why", [
    ({}, True, "live_reconcile (not started yet)"),                                  # the chain has not reached them
    (_jobs_state("2026-10-16", kite_archive="RUNNING"), True, "kite_archive (running)"),
    (_jobs_state("2026-10-16", live_reconcile="FAILED"), True, "live_reconcile (failed)"),
    (_jobs_state("2026-10-15"), True, "not yet succeeded"),                           # yesterday's results only
    (_jobs_state("2026-10-16"), False, "tick tape not compacted"),                    # its own end of day first
    (_jobs_state("2026-10-16"), None, "tick tape not compacted"),
    (None, True, "could not be read"),
])
def test_the_collector_never_rests_before_its_own_work_succeeded(jobs_state, compacted, why):
    decision = _collector(jobs_state, compacted)
    assert decision["action"] == "none" and why in decision["reason"]


def test_the_collector_rests_once_its_jobs_succeeded_and_its_tape_is_compacted():
    decision = _collector(_jobs_state("2026-10-16"), True)
    assert decision["action"] == "rest-collector" and decision["session"] == "2026-10-16"
    assert "the app stack rests after the whole chain" in decision["reason"]


@pytest.mark.parametrize("kw,why", [
    ({"freeze_held": True}, "change freeze"),
    ({"session": date(2026, 10, 15)}, "not today"),                    # in session (15:00): yesterday's session closed
    ({"session": FRI, "today": MON}, "not today"),                     # Monday 08:05: never stops Friday's collector
    ({"session": None}, "no closed trading session"),                  # unverified / unreadable schedule
    ({"enabled": False}, "CHAIN_REST_ENABLED=0"),
    ({"maintenance": True}, "a deploy is running"),
    ({"collector_rested": "2026-10-16"}, "already rested"),
    ({"rested": "2026-10-16"}, "whole stack rested"),
    ({"awake": "2026-10-16"}, "the owner started the machine"),
    ({"jobs": ()}, "flags no collector job"),
])
def test_the_collector_rest_is_never_in_session_and_never_for_another_day(kw, why):
    decision = _collector(_jobs_state("2026-10-16"), True, **kw)
    assert decision["action"] == "none" and why in decision["reason"]


def test_in_session_the_newest_closed_session_is_not_today_so_the_step_reads_nothing(tmp_path):
    launched = []
    out = rc.collector_rest_step({}, {}, {}, at(FRI, 15, 0).timestamp(), dry_run=False, maintenance=False,
                                 freeze_held=True, schedule=SCHEDULE, docker=lambda *a, **k: pytest.fail("no read"),
                                 launch=launched.append, state_dir=tmp_path, jobs=COLLECTOR_JOBS)
    assert out["action"] == "none" and "not today" in out["reason"] and launched == []
    assert not (tmp_path / rc.REST_LOG).exists()                        # no held row for a check that cannot pass


def test_the_watchdog_step_rests_the_collector_after_its_jobs_not_before(tmp_path):
    calls, launched = [], []
    phase = {"state": _jobs_state("2026-10-16", kite_archive="WAITING")}

    def docker(*args, timeout=60):
        calls.append(args)
        if args[2] == "cat":
            return subprocess.CompletedProcess(args, 0, json.dumps({"jobs": phase["state"]}), "")
        return subprocess.CompletedProcess(args, 0, "", "")             # test -f: the tape is compacted
    state = {}
    for minute in range(2):                                             # kite_archive still waiting: held, said once
        new = {}
        out = rc.collector_rest_step(state, new, {}, at(FRI, 16, 20 + minute).timestamp(), dry_run=False,
                                     maintenance=False, freeze_held=False, schedule=SCHEDULE, docker=docker,
                                     launch=launched.append, state_dir=tmp_path, jobs=COLLECTOR_JOBS)
        state = new
        assert out["action"] == "none" and "kite_archive (waiting)" in out["reason"]
    assert launched == [] and "collector_rested_session" not in state["rest"]
    phase["state"] = _jobs_state("2026-10-16")                          # 16:25: the last collector job succeeded
    new = {}
    out = rc.collector_rest_step(state, new, {}, at(FRI, 16, 25).timestamp(), dry_run=False, maintenance=False,
                                 freeze_held=False, schedule=SCHEDULE, docker=docker, launch=launched.append,
                                 state_dir=tmp_path, jobs=COLLECTOR_JOBS)
    assert out["action"] == "rest-collector" and new["rest"]["collector_rested_session"] == "2026-10-16"
    assert len(launched) == 1 and launched[0][-2:] == ["rest-collector", "2026-10-16"]
    assert launched[0][-3].endswith("mm.ps1")
    assert calls[-2:] == [("exec", "marketmind-prod-jobs", "cat", "/var/lib/mia/jobs/batch_scheduler/state.json"),
                          ("exec", "marketmind-prod-jobs", "test", "-f",
                           "/opt/mia/replay_lab/data/market_minds/spool/2026-10-16/.compacted")]
    before = len(calls)
    again = rc.collector_rest_step(new, {}, {}, at(FRI, 16, 26).timestamp(), dry_run=False, maintenance=False,
                                   freeze_held=False, schedule=SCHEDULE, docker=docker, launch=launched.append,
                                   state_dir=tmp_path, jobs=COLLECTOR_JOBS)
    assert again["action"] == "none" and len(launched) == 1 and len(calls) == before   # once, no second read
    rows = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows] == ["collector_rest_held"]


def test_the_app_stack_still_rests_only_after_the_whole_chain(tmp_path):
    state = {"rest": {"collector_rested_session": "2026-10-16"}}       # the collector rested at 16:25
    running = {"session": "2026-10-16", "done": False, "waiting": ["backtest_run"]}
    launched = []
    out = rc.rest_step(state, {}, {}, at(FRI, 17, 0).timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(running), ""),
                       launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "none" and "still running" in out["reason"] and launched == []
    new = {}
    out = rc.rest_step(state, new, CONF, at(FRI, 18, 40).timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(DONE), ""),
                       launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "rest" and launched[0][-2:] == ["rest", "2026-10-16"]
    assert new["rest"]["collector_rested_session"] == "2026-10-16"     # kept: the morning start reads it


def test_collector_rest_stops_only_the_feed_project_and_records_it(tmp_path):
    host = Host(at(FRI, 16, 25))
    assert rc.do_collector_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False) == 0
    assert len(host.commands) == 1 and host.commands[0][-2:] == ["-Action", "feed-down"]   # no taskkill, no app down
    assert host.started == [] and rc.read_marker(tmp_path, rc.RESTING_FILE) is None      # the app is not resting
    row = json.loads((tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    assert row["event"] == "collector_rest" and row["session"] == "2026-10-16" and row["docker_down_exit"] == 0
    in_session = Host(at(FRI, 10, 0))
    assert rc.do_collector_rest(in_session, "2026-10-16", state_dir=tmp_path, freeze_held=True) == 2
    assert in_session.commands == []


LOCK_BUSY = ("T-897: another Run-Docker (deploy or nightly snapshot) is still running after 30 min; 'feed-down' was not "
             "started in parallel. Run it again when the other one has finished.")


class FeedHost(Host):
    """Run-Docker answers each feed-down / down with the next of ``exits`` (the machine-wide Run-Docker lock busy = 1)."""
    def __init__(self, now, exits):
        super().__init__(now)
        self.exits = list(exits)

    def run(self, argv, timeout=3600):
        if "Run-Docker.ps1" in " ".join(argv):
            self.commands.append(list(argv))
            code = self.exits.pop(0)
            return code, ("done" if code == 0 else LOCK_BUSY)
        return super().run(argv, timeout)


def _collector_pass(state, when, tmp_path, launched):
    def docker(*args, timeout=60):
        if args[2] == "cat":
            return subprocess.CompletedProcess(args, 0, json.dumps({"jobs": _jobs_state("2026-10-16")}), "")
        return subprocess.CompletedProcess(args, 0, "", "")
    new = {}
    out = rc.collector_rest_step(state, new, {}, when.timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                                 schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path,
                                 jobs=COLLECTOR_JOBS)
    return out, new


def test_t2625_a_collector_rest_that_found_the_run_docker_lock_busy_is_tried_again(tmp_path):
    # 30 Oct 2026: the 16:10 after-close copy held the Run-Docker lock for 47 min; the 16:25 collector rest waited 30 min,
    # gave up, and the watchdog (session already marked) never tried again: the collector ran until 18:11.
    launched = []
    out, state = _collector_pass({}, at(FRI, 16, 25), tmp_path, launched)
    assert out["action"] == "rest-collector" and len(launched) == 1
    host = FeedHost(at(FRI, 16, 55), exits=[1, 0])
    assert rc.do_collector_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False) == 1   # lock busy 30 min
    out, state = _collector_pass(state, at(FRI, 16, 57), tmp_path, launched)   # 2 min after: not yet
    assert out["action"] == "none" and len(launched) == 1 and "tried again" in out["retry"]
    out, state = _collector_pass(state, at(FRI, 17, 1), tmp_path, launched)    # the next try
    assert out["action"] == "rest-collector" and len(launched) == 2
    assert launched[1][-2:] == ["rest-collector", "2026-10-16"] and "attempt 2" in out["retry"]
    assert state["rest"]["collector_rested_session"] == "2026-10-16"
    host.clock = at(FRI, 17, 4)
    assert rc.do_collector_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False) == 0   # the copy ended
    for minute in (10, 30):
        out, state = _collector_pass(state, at(FRI, 17, minute), tmp_path, launched)
        assert out["action"] == "none" and "retry" not in out and len(launched) == 2      # done: no third launch
    rows = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows] == ["collector_rest", "collector_rest_retry", "collector_rest"]
    assert rows[0]["docker_down_exit"] == 1 and "not started in parallel" in rows[0]["detail"]
    assert rows[1]["attempt"] == 2 and rows[2]["docker_down_exit"] == 0


def test_t2625_a_rest_refused_by_a_deploy_writes_its_outcome_and_is_tried_again(tmp_path):
    def busy(*a, **k):
        raise rc.DeployLockBusy("deploy abc123 (process 42) since 16:20")
    host = Host(at(FRI, 16, 30))
    assert rc.do_collector_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False, locker=busy) == 2
    assert rc.do_rest(host, "2026-10-16", state_dir=tmp_path, freeze_held=False, locker=busy) == 2
    assert host.commands == []
    rows = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert [(r["event"], r["docker_down_exit"]) for r in rows] == [("collector_rest", None), ("rest", None)]
    assert all("deploy abc123" in r["refused"] for r in rows)
    # the full rest: launched at 16:29, refused, tried again on a pass at least 5 min after the refusal
    state = {"rest": {"rested_session": "2026-10-16", "rest_launched_at": at(FRI, 16, 29).isoformat(),
                      "rest_attempts": {"session": "2026-10-16", "n": 1}}}
    launched, new = [], {}
    out = rc.rest_step(state, new, CONF, at(FRI, 16, 40).timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(DONE), ""),
                       launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "rest" and launched[0][-2:] == ["rest", "2026-10-16"]
    assert new["rest"]["rest_attempts"] == {"session": "2026-10-16", "n": 2}


def test_t2625_a_rest_that_keeps_failing_is_given_up_after_the_last_attempt(tmp_path):
    rc.log_row(tmp_path, {"at": at(FRI, 17, 0).isoformat(), "event": "collector_rest", "session": "2026-10-16",
                          "docker_down_exit": 1, "detail": LOCK_BUSY})
    rest = {"collector_rested_session": "2026-10-16", "collector_launched_at": at(FRI, 16, 30).isoformat(),
            "collector_attempts": {"session": "2026-10-16", "n": rc.REST_MAX_ATTEMPTS}}
    said = rc.retry_failed_launch(rest, mark="collector_rested_session", kind="collector", event="collector_rest",
                                  state_dir=tmp_path, when=at(FRI, 17, 10), dry_run=False)
    assert "not tried again" in said and rest["collector_rested_session"] == "2026-10-16"   # the night rest takes it
    assert "collector_launched_at" not in rest                                            # said once
    assert rc.retry_failed_launch(rest, mark="collector_rested_session", kind="collector", event="collector_rest",
                                  state_dir=tmp_path, when=at(FRI, 17, 11), dry_run=False) == ""
    last = json.loads((tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    assert last["event"] == "collector_rest_gave_up" and last["attempts"] == rc.REST_MAX_ATTEMPTS


def test_feed_down_is_the_same_stop_the_full_rest_runs_first():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "'feed-up', 'feed-down')]" in text
    assert "$feedDown = @('compose', '--project-name', \"$Project-feed\", '--file', 'compose.feed.yaml', 'down')" in text
    down = text.split("        'down' {", 1)[1].split("        'feed-up' {", 1)[0]
    assert down.index("& docker @feedDown") < down.index("@('down', '--remove-orphans')")
    assert "'feed-down' {" in down and "$dockerArgs = $feedDown" in down
    hold = text.split("if ($Action -eq 'feed-down' -and $Stack -eq 'prod') {", 1)[1].split("\n}", 1)[0]
    assert "Get-ChangeFreezeHold" in hold and "AllowInSession" not in hold   # no override


def _window(day: date, clock: str) -> dict:
    return {"day": day.isoformat(), "session": True, "verified": True, "start": "08:00", "clock": clock}


def test_a_collector_resting_today_is_not_morning_started_but_the_next_morning_starts_both(tmp_path):
    app_up = [{"service": s, "status": "running", "health": "healthy"} for s in rc.TIER1 if s not in rc.FEED]
    launched = []
    out = rc.start_step({}, {}, at(FRI, 16, 30).timestamp(), window=_window(FRI, "16:30"), rested=None, rows=app_up,
                        maintenance=False, dry_run=False, launch=launched.append, state_dir=tmp_path,
                        collector_rested="2026-10-16")
    assert out["action"] == "none" and out["reason"] == "the stack is up" and launched == []
    out = rc.start_step({}, {}, at(MON, 8, 1).timestamp(), window=_window(MON, "08:01"), rested="2026-10-16",
                        rows=[], maintenance=False, dry_run=False, launch=launched.append, state_dir=tmp_path,
                        collector_rested="2026-10-16")
    assert out["action"] == "start" and launched == [rc.START_ARGV]
    # without the collector rest, a missing collector after the close is still a stack that is not up (T-2099)
    assert rc.start_step({}, {}, at(FRI, 16, 30).timestamp(), window=_window(FRI, "16:30"), rested=None, rows=app_up,
                         maintenance=False, dry_run=True, launch=launched.append, state_dir=tmp_path)["action"] == "start"


def test_the_morning_start_brings_up_both_projects(morning):
    host = Host(at(MON, 8, 0))
    assert rc.do_start(host, state_dir=morning, wait_login=False) == 0
    actions = [c[c.index("-Action") + 1] for c in host.commands if "-Action" in c]
    assert actions == ["feed-up"] and host.commands.index(rc.START_DESIRED) < next(
        i for i, c in enumerate(host.commands) if "feed-up" in c)                 # T-2442: the app first, from the record
    assert "-StartOnly" in next(c for c in host.commands if "feed-up" in c)   # its existing image, never a build


def test_the_watchdog_runs_the_collector_rest_after_the_app_rest_and_feeds_the_morning_start():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    block = text.split("rest_note = REST.rest_step(", 1)[1].split("report = {", 1)[0]
    assert 'if rest_note.get("result") != "rest started":' in block and "REST.collector_rest_step(" in block
    assert 'collector_rested=(state.get("rest") or {}).get("collector_rested_session")' in text


def test_t2409_a_container_starting_after_a_deploy_is_not_a_stack_that_is_down(tmp_path):
    # 30 Oct 14:44: the web hotfix's new container was 'health: starting' after compose up (the deploy had cleared its
    # maintenance flag); counting only 'healthy' read that as a stack that is down, and the watchdog started the whole
    # stack from the older build, undoing the hotfix 30 s later
    rows = [{"service": s, "status": "running", "health": "healthy"} for s in rc.TIER1]
    rows = [{**r, "health": "starting"} if r["service"] == "web" else r for r in rows]
    launched = []
    out = rc.start_step({}, {}, at(MON, 14, 44).timestamp(), window=_window(MON, "14:44"), rested=None, rows=rows,
                        maintenance=False, dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "none" and out["reason"] == "the stack is up" and launched == []
    # a container that is not running is still missing
    gone = [r for r in rows if r["service"] != "web"]
    assert rc.start_step({}, {}, at(MON, 14, 44).timestamp(), window=_window(MON, "14:44"), rested=None, rows=gone,
                         maintenance=False, dry_run=True, launch=launched.append, state_dir=tmp_path)["action"] == "start"
