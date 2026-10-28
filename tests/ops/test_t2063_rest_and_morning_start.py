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
wd = _load("watchdog_t2063", ROOT / "deploy" / "docker" / "watchdog.py")
SCHEDULE = rc.POLICY.session_reader(rc.POLICY.load_conf())
IST = rc.POLICY.market_schedule().IST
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
    out = rc.rest_step(state, new, {"CHAIN_REST_ENABLED": "1"}, now, dry_run=False, maintenance=False,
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
    waiting = {"session": "2026-10-16", "done": False, "waiting": ["backtest_tail"]}
    assert "still to run: backtest_tail" in rc.rest_decision(waiting, session=FRI, rested=None, awake=None, enabled=True,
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
    chain_src = (ROOT / "mia" / "batch_scheduler" / "chain.py").read_text(encoding="utf-8")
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
        if url.endswith("/api/version"):
            return None, None
        if url.endswith("/api/orchestrator/health"):
            self.health_calls += 1
            return 200, {"zerodha": "connected" if self.health_calls > self.login_after else "disconnected"}
        if url.endswith("/contract-facts"):
            early = self.facts_from is not None and self.clock < self.facts_from
            return 200, {"symbols": {"NIFTY": {"state": "EARLY" if early else self.facts}}}
        if url.endswith("/batch-health"):
            return 200, {"backtest_results": {"message": "Backtest results are current (through Fri 16 Oct 2026)."},
                         "backtest_version": {"version_state": "CURRENT"},
                         "chain": {"line": "After-close chain for Fri 16 Oct: 28 of 28 jobs succeeded."}}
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
    assert [c[:3] for c in host.commands[1:]] == [["taskkill", "/IM", "ollama app.exe"], ["taskkill", "/IM", "ollama.exe"]]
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
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT: "1234567890abcdef")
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
    up = next(c for c in host.commands if "Run-Docker.ps1" in " ".join(c))
    assert up[up.index("-Action") + 1] == "up" and up[up.index("-Ref") + 1] == "1234567890abcdef"
    assert "-ReuseImages" in up and "-AllowInSession" in up and "-Reason" in up      # same images, never a build
    names = [Path(str(c[1])).name for c in host.commands if len(c) > 1 and str(c[1]).endswith(".py")]
    assert names == ["settings_overview.py", "go_no_go.py", "go_no_go.py"]          # readiness, then again after login
    verify = next(c for c in host.commands if str(c[1]).endswith("settings_overview.py"))
    assert verify[2:] == ["--verify-live", "--expect-sha", "1234567890abcdef"]
    text = host.text()
    assert text.index("every service is healthy") < text.index("NEXT: log in to Kite") < text.index("Kite connected")
    assert "http://127.0.0.1:4000/system#kite" in text and "contract facts: FRESH" in text
    assert "backtest results: Backtest results are current" in text and "last chain: After-close chain" in text
    # T-2123: each health poll reads both projects (the app and the collector's own), so the fake turns healthy a poll sooner
    assert host.clock == at(MON, 8, 0) + timedelta(seconds=15 * 3)                  # 1 health wait + 2 login waits


def test_a_login_before_the_instrument_list_exists_waits_for_it_and_says_so(morning):
    # T-1950: the day's Kite instrument list exists from 08:35 IST (market_schedule.INSTRUMENT_LIST_READY)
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
    assert re.search(r"\{ \$_ -in @\('start', 'morning', 'rest'\) \}", text)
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
