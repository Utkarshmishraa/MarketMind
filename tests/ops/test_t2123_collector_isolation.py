"""T-2123 part B (owner 28-29 Oct 2026: "make data collection robust so no deployment touches it until a fix is pushed to
that service, in off-market hours") and T-2099 (owner 29 Oct: the night rest stops both projects and the local AI; the
host watchdog starts everything again on a trading morning, also after a PC restart; the owner only logs in to Kite).

* the collector runs in its own compose project <stack>-feed with its own image and build context (the
  import closure of collector), on the app project's network and volumes (external), with a LIVENESS healthcheck;
* the watchdog never restarts it (an alert instead), also not for a capture-down state in session (T-2067);
* MM_NOW is honoured only under tests (review 26 Oct #7);
* the morning start: from deploy/ops.conf MORNING_START (a schedule anchor) on a session day until that day's night rest.
Every container row here is SIMULATED; fixed clocks and fake hosts, no Docker.
"""
from __future__ import annotations

import importlib.util
import json
import os

import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wd = _load("watchdog_t2123", ROOT / "deploy" / "docker" / "watchdog.py")
rc = _load("rest_cycle_t2123", ROOT / "deploy" / "docker" / "rest_cycle.py")
fc = _load("feed_context_t2123", ROOT / "scripts" / "feed_context.py")
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
FEED = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.feed.yaml").read_text(encoding="utf-8"))

SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]
IST = timezone(timedelta(hours=5, minutes=30))   # fixture clocks only (the code reads shared.session)


# ---------------------------------------------------------------- the feed project
def test_the_collector_is_its_own_project_with_its_own_context_on_the_same_network_and_volumes():
    assert "collector" not in COMPOSE["services"]
    assert [s["name"] for s in SERVICES if s.get("project") == "feed"] == ["collector"]
    ls = FEED["services"]["collector"]
    assert ls["build"]["context"].startswith("${MARKETMIND_FEED_CONTEXT")       # never the shared core/ context
    assert ls["container_name"].endswith("-collector") and ls["image"].startswith("marketmind/collector:")
    assert FEED["networks"]["backend"] == {"external": True, "name": "${MARKETMIND_NAME_PREFIX:-marketmind-prod}_backend"}
    for key, vol in FEED["volumes"].items():
        assert vol["external"] is True and vol["name"] == "${MARKETMIND_NAME_PREFIX:-marketmind-prod}-" + key
        assert key in COMPOSE["volumes"]                                       # the app project's own volume
    mounts = {m["source"]: m for m in ls["volumes"] if m["type"] == "volume"}
    assert mounts["insight-data-state"].get("read_only") is True               # a reader mounts read-only
    # T-2067: the healthcheck is liveness; capture-down (/health 503) is an alert, never a restart
    assert "/health/live" in " ".join(ls["healthcheck"]["test"])
    assert COMPOSE["services"]["jobs"]["build"]["context"].endswith("/core")    # jobs keeps its own (app) recipe


def test_the_feed_context_holds_only_the_collectors_import_closure_and_it_imports(tmp_path):
    out = tmp_path / "feed"
    n, m = fc.build(ROOT / "core", out)
    assert (out / "collector" / "__main__.py").is_file() and (out / "requirements" / "runtime.lock.txt").is_file()
    assert (out / "config").is_dir()
    for app in ("ideas/api.py", "broker", "web", "trades", "market_data/api.py"):
        assert not (out / app).exists(), app                                   # app code never enters the image
    assert not list(out.rglob("tests"))
    if sys.platform.startswith("linux"):   # the deployed interpreter: every collector module imports from the context alone
        mods = sorted(p.relative_to(out).with_suffix("").as_posix().replace("/", ".")
                      for p in (out / "collector").glob("*.py") if p.name != "__init__.py")
        code = ("import importlib, sys; sys.path[:0] = [sys.argv[1]];\n"
                "for name in sys.argv[2:]:\n m = importlib.import_module(name)\n"
                " assert m.__file__.startswith(sys.argv[1]), (name, m.__file__)\n")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        done = subprocess.run([sys.executable, "-c", code, str(out), *mods], cwd=str(tmp_path), env=env,
                              capture_output=True, text=True, timeout=180)
        assert done.returncode == 0, done.stderr[-2000:]


# ---------------------------------------------------------------- the watchdog never restarts it
def rows(**over):
    out = []
    for s in SERVICES:
        if s["tier"] != 1:
            continue
        r = {"name": f"marketmind-prod-{s['name']}", "service": s["name"], "status": "running", "health": "healthy"}
        r.update(over.get(s["name"].replace("-", "_"), {}))
        out.append(r)
    return out


def test_an_unhealthy_collector_is_a_handover_never_a_restart():
    state = {}
    for _ in range(4):
        actions, state = wd.decide(rows(collector={"health": "unhealthy"}), state, 0.0)
    assert not [a for a in actions if a["action"] == "restart"]
    (a,) = [a for a in actions if a["service"] == "collector"]
    assert a["action"] == "handover" and "never restarts the collector" in a["reason"]
    # a ideas problem is still healed as before (the rule is the collector's only)
    state = {}
    for _ in range(3):
        actions, state = wd.decide(rows(ideas={"health": "unhealthy"}), state, 0.0)
    assert [a["action"] for a in actions if a["service"] == "ideas"] == ["restart"]


def test_a_capture_down_collector_in_session_is_one_stream_incident_and_no_restart():
    # T-2067: /health answers 503 with the ticker down; the container is healthy (liveness), so nothing restarts it
    healthy = rows()
    body = {"session_open": True, "reason": "WEBSOCKET_DOWN; NO_RECENT_TICKS", "last_tick_age_s": 300,
            "capture": {"healthy": False, "state": "TICKER_DOWN"}}
    actions, _ = wd.decide(healthy, {}, 0.0)
    actions += wd.stream_actions(healthy, lambda name: body)
    assert not [a for a in actions if a["action"] == "restart"]
    incidents = wd.service_incidents({}, actions, healthy, "2026-10-29T05:00:00+00:00", in_session=True)
    assert list(incidents) == ["collector:stream"] and incidents["collector:stream"]["restart_offer"] is False


def test_an_owner_restart_of_the_collector_in_session_is_refused_even_when_confirmed():
    now = datetime(2026, 10, 29, 5, 0, tzinfo=timezone.utc)
    req = {"id": "a" * 16, "service": "collector", "requested_at": now.isoformat(), "reason": "stuck",
           "confirm_in_session": True, "by": "owner"}
    d = wd.owner_restart_decision(req, now, in_session=True, recent=[], budget=2, present={"collector"},
                                  freeze=("08:15", "15:45"))
    assert d["outcome"] == "refused" and "collector" in d["reason"]
    off = wd.owner_restart_decision(req, now, in_session=False, recent=[], budget=2, present={"collector"},
                                    freeze=("08:15", "15:45"))
    assert off["outcome"] == "restart"


def test_the_watchdog_sees_both_projects(monkeypatch):
    calls = []

    def docker(*args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "" if args[0] == "ps" else "[]", "")
    monkeypatch.setattr(wd, "_docker", docker)
    wd.inspect_project()
    assert [c[-1] for c in calls if c[0] == "ps"] == ["label=com.docker.compose.project=marketmind-prod",
                                                       "label=com.docker.compose.project=marketmind-prod-feed"]


# ---------------------------------------------------------------- the test clock
def test_mm_now_is_ignored_outside_tests():
    guard = str(ROOT / "scripts" / "market_hours_guard.py")
    base = {k: v for k, v in os.environ.items() if k not in ("MM_NOW", "MM_TEST_CLOCK")}
    noon = "2026-10-21T12:00:00+05:30"   # a trading-day noon: held under the test clock
    held = subprocess.run([sys.executable, guard, "--json"], env={**base, "MM_NOW": noon, "MM_TEST_CLOCK": "1"},
                          capture_output=True, text=True, timeout=60)
    assert json.loads(held.stdout)["clock_ist"].startswith("2026-10-21T12:00")
    real = subprocess.run([sys.executable, guard, "--json"], env={**base, "MM_NOW": noon},
                          capture_output=True, text=True, timeout=60)
    assert not json.loads(real.stdout)["clock_ist"].startswith("2026-10-21T12:00")
    assert "MM_NOW is ignored outside tests" in real.stderr


# ---------------------------------------------------------------- the one dated exception (owner, 7 Nov 2026)
policy = _load("mm_policy_t2123", ROOT / "scripts" / "mm_policy.py")
OPS = policy.load_conf(root=ROOT)


def test_the_one_dated_exception_is_exactly_muhurat_sunday_or_nothing():
    # "exception this sunday": a new date is a new owner decision, never a quiet edit; empty once the day has passed
    assert OPS.get("COLLECTOR_SESSION_DEPLOY_ON", "") in ("", "2026-11-08")
    if OPS.get("COLLECTOR_SESSION_DEPLOY_ON"):
        assert "exception this sunday" in OPS["COLLECTOR_SESSION_DEPLOY_WHY"]


def test_the_exception_allows_a_collector_change_inside_the_freeze_on_8_nov_only():
    conf = {**OPS, "COLLECTOR_SESSION_DEPLOY_ON": "2026-11-08", "COLLECTOR_SESSION_DEPLOY_WHY": "owner: exception this sunday"}
    sunday = datetime(2026, 11, 8, 14, 30, tzinfo=IST)
    assert policy.freeze_at(sunday, conf, root=ROOT)["held"] is True      # the freeze itself is unchanged that day
    answer = policy.collector_deploy_at(sunday, conf, root=ROOT)
    assert answer["held"] is False
    assert "exception this sunday" in answer["exception"] and "back-fill" in answer["exception"]
    assert "ticks" in answer["exception"]
    # outside that day's freeze nothing needs excusing, so nothing is printed
    morning = policy.collector_deploy_at(datetime(2026, 11, 8, 11, 0, tzinfo=IST), conf, root=ROOT)
    assert morning["held"] is False and morning["exception"] == ""


@pytest.mark.parametrize("when", [
    datetime(2026, 11, 9, 10, 0, tzinfo=IST),      # the next session day
    datetime(2026, 11, 6, 10, 0, tzinfo=IST),      # the session before
    datetime(2026, 10, 21, 12, 0, tzinfo=IST),
    datetime(2027, 1, 5, 10, 0, tzinfo=IST),       # an unlisted later date: it expired by itself
])
def test_the_exception_refuses_every_other_session_day(when):
    conf = {**OPS, "COLLECTOR_SESSION_DEPLOY_ON": "2026-11-08", "COLLECTOR_SESSION_DEPLOY_WHY": "owner: exception this sunday"}
    assert policy.freeze_at(when, conf, root=ROOT)["held"] is True
    answer = policy.collector_deploy_at(when, conf, root=ROOT)
    assert answer["held"] is True and answer["exception"] == ""


def test_the_exception_refuses_7_nov_if_it_were_a_session_and_a_malformed_or_unverified_value_is_no_exception(monkeypatch):
    conf = {**OPS, "COLLECTOR_SESSION_DEPLOY_ON": "2026-11-08"}
    session = {"state": "SESSION", "session": True, "verified": True, "start": "08:15", "end": "15:45", "note": ""}
    monkeypatch.setattr(policy, "day_window", lambda *a, **k: dict(session))
    saturday = datetime(2026, 11, 7, 10, 0, tzinfo=IST)
    assert policy.collector_deploy_at(saturday, conf, root=ROOT)["held"] is True
    sunday = datetime(2026, 11, 8, 10, 0, tzinfo=IST)
    for bad in ("", "8 Nov", "2026-11-08 ", "2026-11-8", "*", "today"):
        answer = policy.collector_deploy_at(sunday, {**conf, "COLLECTOR_SESSION_DEPLOY_ON": bad}, root=ROOT)
        assert answer["held"] is (bad != "2026-11-08 ")   # surrounding spaces are the only tolerated difference
    monkeypatch.setattr(policy, "day_window", lambda *a, **k: {**session, "verified": False})
    assert policy.collector_deploy_at(sunday, conf, root=ROOT)["held"] is True    # an unverified day fails closed


def test_both_ways_to_change_the_collector_ask_the_one_rule_and_nothing_else_got_the_exception():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8")
    run_docker = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "Get-DeployHold -Collector" in mm and "Get-DeployHold -Now $Now -Collector" in run_docker
    # owner 11 Dec 2026: the deploy hold is the one collector rule, lifted only by deploy/ops.conf DEPLOY_SESSION_HOLD=0
    holds = (ROOT / "deploy" / "docker" / "MarketHoursHold.ps1").read_text(encoding="utf-8")
    assert "Get-CollectorDeployHold -Now $Now } else { Get-ChangeFreezeHold -Now $Now }" in holds
    assert "['DEPLOY_SESSION_HOLD'])\" -eq '0'" in holds
    assert "COLLECTOR_SESSION_DEPLOY_ON" not in mm + run_docker              # the date has one reader: mm_policy
    # the collector's rest stays on the plain freeze
    rest = run_docker[run_docker.index("if ($Action -eq 'feed-down' -and $Stack -eq 'prod')"):]
    assert "Get-ChangeFreezeHold" in rest[:500] and "Get-CollectorDeployHold" not in rest[:500]


def test_the_guard_cli_answers_the_collectors_rule_under_the_test_clock():
    guard = str(ROOT / "scripts" / "market_hours_guard.py")
    base = {k: v for k, v in os.environ.items() if k not in ("MM_NOW", "MM_TEST_CLOCK")}
    other = subprocess.run([sys.executable, guard, "--json", "--collector-deploy"],
                           env={**base, "MM_NOW": "2026-11-09T10:00:00+05:30", "MM_TEST_CLOCK": "1"},
                           capture_output=True, text=True, timeout=60)
    assert json.loads(other.stdout)["held"] is True


# ---------------------------------------------------------------- the night rest and the morning start
def window(clock="08:05", *, session=True, verified=True, day="2026-10-29", start="08:00"):
    return {"day": day, "clock": clock, "session": session, "verified": verified, "start": start, "state": "OPEN"}


T0 = datetime(2026, 10, 29, 2, 35, tzinfo=timezone.utc).timestamp()   # 08:05 IST


def test_the_morning_start_rules():
    at = datetime.fromtimestamp(T0, timezone.utc)
    go = rc.start_decision(at, window=window(), rested="2026-10-28", stack_up=False, maintenance=False, attempts=[])
    assert go["action"] == "start" and go["note"] == ""
    for why, kw in (("before the morning start", {"window": window("07:59")}),
                    ("not a trading day", {"window": window(session=False)}),
                    ("rested after the after-close chain of 2026-10-29", {"window": window("20:00"), "rested": "2026-10-29"}),
                    ("a deploy is running", {"maintenance": True}),
                    ("the stack is up", {"stack_up": True})):
        args = {"window": window(), "rested": "2026-10-28", "stack_up": False, "maintenance": False, "attempts": [], **kw}
        d = rc.start_decision(at, **args)
        assert d["action"] == "none" and why in d["reason"], (why, d)
    unverified = rc.start_decision(at, window=window(verified=False), rested=None, stack_up=False, maintenance=False,
                                   attempts=[])
    assert unverified["action"] == "start" and "starting anyway" in unverified["note"]
    # after a PC restart in the afternoon (no rest yet for today): it starts
    assert rc.start_decision(at, window=window("13:40"), rested="2026-10-28", stack_up=False, maintenance=False,
                             attempts=[])["action"] == "start"


def test_the_morning_start_is_idempotent_logs_each_action_retries_with_back_off_and_alerts(tmp_path):
    launched = []
    state, new = {}, {}
    down = []   # nothing runs (the night rest removed the containers)
    d = rc.start_step(state, new, T0, window=window(), rested="2026-10-28", rows=down, maintenance=False,
                      dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert d["action"] == "start" and launched == [rc.START_ARGV] and rc.START_ARGV[-3:] == ["start", "-NoWait", "-Auto"]
    state = new; new = {}
    d = rc.start_step(state, new, T0 + 60, window=window("08:06"), rested="2026-10-28", rows=down, maintenance=False,
                      dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert d["action"] == "none" and len(launched) == 1 and d["actions"] == []          # one start per attempt
    state = new; new = {}
    late = T0 + rc.START_GRACE_S + 1
    d = rc.start_step(state, new, late, window=window("08:26"), rested="2026-10-28", rows=down, maintenance=False,
                      dry_run=False, launch=launched.append, state_dir=tmp_path)
    tier1 = {s["name"] for s in SERVICES if s["tier"] == 1}
    assert {a["service"] for a in d["actions"]} == tier1 and all(a["action"] == "report" for a in d["actions"])
    assert d["action"] == "start" and len(launched) == 2                                 # tried again after the grace
    incidents = wd.service_incidents({}, d["actions"], [], "2026-10-29T03:00:00+00:00", in_session=False)
    assert set(incidents) == tier1 and all(i["stage"] == "down" for i in incidents.values())   # the T-2126 alert
    state = new; new = {}
    d = rc.start_step(state, new, late + 60, window=window("08:27"), rested="2026-10-28", rows=rows(), maintenance=False,
                      dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert d["action"] == "none" and len(launched) == 2
    events = [json.loads(line)["event"] for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert events == ["start", "start_failed", "start", "started"]


def test_the_morning_start_time_comes_from_the_one_hold_rule():
    policy = _load("mm_policy_t2123", ROOT / "scripts" / "mm_policy.py")
    conf = policy.load_conf(root=ROOT)
    assert conf.get("MORNING_START") == "CM_CAS.open-75m"
    regular = policy.hold_at(datetime(2026, 10, 29, 8, 5, tzinfo=IST), conf["MORNING_START"], conf["FREEZE_END"], conf,
                             root=ROOT)
    assert regular["session"] and regular["start"] == "08:00"


class FakeHost:
    def __init__(self):
        self.commands, self.started, self.lines = [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(argv)
        if argv[:2] == ["docker", "ps"]:
            project = argv[3].split("=", 2)[-1]
            names = ["collector"] if project.endswith("-feed") else [s["name"] for s in SERVICES
                                                                         if s["tier"] == 1 and s["name"] != "collector"]
            return 0, "\n".join(f"{n} Up 1 minute (healthy)" for n in names)
        return 0, ""

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return datetime(2026, 10, 29, 2, 35, tzinfo=timezone.utc)

    def sleep(self, s):
        pass

    def say(self, line):
        self.lines.append(line)


def test_mm_start_starts_the_app_then_the_collector_from_its_image_and_waits_for_both(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "last_good", lambda root=rc.ROOT, name="last-good.txt": "abcdef1234")
    monkeypatch.setattr(rc, "ai_always", lambda data_root=None: False)
    host = FakeHost()
    rc.do_start(host, state_dir=tmp_path, wait_login=False, smoke_dir=tmp_path / "deploy-smoke")
    # T-2442: the app stack from the desired-stack record (scripts\mm.ps1 start-desired), then the collector's project
    starts = [c for c in host.commands if c == rc.START_DESIRED or "feed-up" in c]
    assert starts[0] == rc.START_DESIRED and "feed-up" in starts[1]
    feed = next(c for c in host.commands if "feed-up" in c)
    assert "-StartOnly" in feed and "every service is healthy" in host.lines
