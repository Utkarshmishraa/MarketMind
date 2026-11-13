"""T-3220 (owner 7 Nov 2026: "Keep AI up for news: on weekend and holiday nights the rest stops everything except the AI
service, so news keeps collecting and cleaning. Ollama embeds as usual").

The night rest after a session whose next session is not the next calendar day stops every app service except ai
(Run-Docker.ps1 -Action down -Service ...) and keeps Ollama; before a trading next day the rest is full. The morning
start brings the rest up with ai already running; the watchdog stays quiet about the services the rest stopped and a
kept ai that restarts in the night never ends the rest. Fixed dates through the one session schedule
(core/shared/session.py), a fake host (no Docker, no process, no secret). Fails on the old code: no keep_ai_tonight,
the rest always ran the full down and taskkill of Ollama, and a restarted ai cleared the resting marker."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3220", ROOT / "deploy" / "docker" / "rest_cycle.py")
wd = _load("watchdog_t3220", ROOT / "deploy" / "docker" / "watchdog.py")
SCHEDULE = rc.POLICY.session_reader(rc.POLICY.load_conf())
IST = rc.POLICY.session_module().IST
FRI, MON, TUE = date(2026, 10, 16), date(2026, 10, 26), date(2026, 10, 27)   # Fri -> Mon 19; Mon 26 -> Tue 27
PRE_HOLIDAY = date(2026, 11, 9)   # Mon 9 Nov: Tue 10 Nov is an NSE holiday, the next session is Wed 11 Nov
# the machine's ops.conf without the new switch: the rest's default (on) is what is tested
CONF = {k: v for k, v in rc.POLICY.load_conf().items() if k != "REST_KEEP_AI_OFF_DAYS"}


@pytest.fixture(autouse=True)
def _no_real_deploy_lock(monkeypatch):
    monkeypatch.setattr(rc, "acquire_deploy_lock", lambda *a, **k: rc._NoLock())


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


class Host:
    def __init__(self, clock: datetime):
        self.clock, self.commands, self.started, self.lines = clock, [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        return 0, ""

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def say(self, line):
        self.lines.append(line)


def _rest(tmp_path, day: date, *, conf=None, ai_on=True):
    host = Host(at(day, 18, 30))
    assert rc._rest(host, day.isoformat(), state_dir=tmp_path, conf=dict(CONF if conf is None else conf),
                    schedule=SCHEDULE, ai_on=ai_on) == 0
    row = json.loads((tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    return host, row, rc.read_marker(tmp_path, rc.RESTING_FILE)


def _actions(host):
    return [c for c in host.commands if "-Action" in c]


@pytest.mark.parametrize("day", [FRI, PRE_HOLIDAY])
def test_the_rest_before_a_day_without_a_session_keeps_ai_and_ollama(tmp_path, day):
    host, row, marker = _rest(tmp_path, day)
    (down,) = _actions(host)
    assert down[down.index("-Action") + 1] == "down"
    stopped = down[down.index("-Service") + 1].split(",")
    assert "ai" not in stopped and set(stopped) == set(rc.APP_SERVICES) - {"ai"}
    assert not any(c[0] == "taskkill" for c in host.commands)                 # Ollama keeps embedding news
    assert marker["kept"] == ["ai"] and row["kept"] == ["ai"] and "keep running for news" in row["keep_ai"]
    assert "except ai" in "\n".join(host.lines)


def test_the_rest_before_a_trading_next_day_stops_everything(tmp_path):
    host, row, marker = _rest(tmp_path, MON)
    (down,) = _actions(host)
    assert down[-2:] == ["-Action", "down"]                                   # the full down, no -Service
    assert [c[:3] for c in host.commands if c[0] == "taskkill"] == [["taskkill", "/IM", n] for n in rc.OLLAMA_PROCESSES]
    assert "kept" not in marker and "kept" not in row and TUE.isoformat() in row["keep_ai"]


@pytest.mark.parametrize("conf,ai_on,why", [
    ({**CONF, "REST_KEEP_AI_OFF_DAYS": "0"}, True, "REST_KEEP_AI_OFF_DAYS=0"),
    (CONF, False, "on-demand"),
])
def test_the_switch_and_an_on_demand_ai_give_the_full_rest(tmp_path, conf, ai_on, why):
    host, row, marker = _rest(tmp_path, FRI, conf=conf, ai_on=ai_on)
    assert _actions(host)[0][-2:] == ["-Action", "down"] and "kept" not in marker and why in row["keep_ai"]


def test_the_switch_is_on_by_default_and_an_unreadable_schedule_is_a_full_rest():
    night = at(FRI, 18, 30)
    assert rc.keep_ai_tonight(FRI.isoformat(), CONF, SCHEDULE, ai_on=True, now=night)["keep"] is True
    assert rc.keep_ai_tonight(FRI.isoformat(), CONF, None, ai_on=True, now=night)["keep"] is False
    assert rc.keep_ai_tonight("not-a-day", CONF, SCHEDULE, ai_on=True, now=night)["keep"] is False
    assert rc.POLICY.load_conf().get("REST_KEEP_AI_OFF_DAYS") == "0"          # owner 13 Nov 2026: ai rests with the stack


def test_run_docker_down_with_services_stops_only_those():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    down = text.split("        'down' {", 1)[1].split("        'feed-down' {", 1)[0]
    assert "if ($Service.Count -gt 0) { $dockerArgs += $aiProfile + @('rm', '--stop', '--force') + $Service }" in down
    assert down.index("& docker @feedDown") < down.index("'rm', '--stop'")    # the collector's project as before


# ── the morning start and the watchdog ──────────────────────────────────────────────────────────────────────

def _window(day: date, clock: str) -> dict:
    return {"day": day.isoformat(), "session": True, "verified": True, "start": "08:00", "clock": clock}


def test_the_morning_start_with_ai_still_up_starts_the_rest_once(tmp_path):
    ai_only = [{"service": "ai", "status": "running", "health": "healthy"}]
    launched = []
    nxt = date(2026, 10, 19)
    out = rc.start_step({}, {}, at(nxt, 8, 1).timestamp(), window=_window(nxt, "08:01"), rested=FRI.isoformat(),
                        rows=ai_only, maintenance=False, dry_run=False, launch=launched.append, state_dir=tmp_path)
    assert out["action"] == "start" and launched == [rc.START_ARGV]
    # the start brings up what the record says; a running ai is part of the wanted set, never started twice
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    start_desired = mm.split("function StartDesired", 1)[1].split("\nfunction ", 1)[0]
    assert "-AiRunning (Test-MmAiRunning -Project $ProdEnv.name)" in start_desired
    # a weekend morning starts nothing while ai runs alone
    sat = date(2026, 10, 17)
    assert rc.start_step({}, {}, at(sat, 9, 0).timestamp(), window={"day": sat.isoformat(), "session": False},
                         rested=FRI.isoformat(), rows=ai_only, maintenance=False, dry_run=True, launch=launched.append,
                         state_dir=tmp_path)["action"] == "none"


MARKER = {"session": "2026-10-16", "since": "2026-10-16T13:00:00+00:00", "by": "mm rest", "kept": ["ai"]}


def _container(service: str, started: str) -> dict:
    return {"Name": f"/marketmind-prod-{service}", "Id": "abc",
            "Config": {"Labels": {"com.docker.compose.service": service, wd.COMPOSE_MADE_LABEL: "1"}},
            "State": {"Status": "running", "StartedAt": started}}


def test_the_watchdog_stays_quiet_while_ai_runs_through_the_rest():
    restarted_ai = [_container("ai", "2026-10-17T02:00:00Z")]                 # its restart policy, in the night
    assert wd.started_since_rest(MARKER, restarted_ai) is False                # the rest goes on: nothing reported or healed
    assert wd.started_since_rest({k: v for k, v in MARKER.items() if k != "kept"}, restarted_ai) is True   # old rule
    assert wd.started_since_rest(MARKER, restarted_ai + [_container("web", "2026-10-19T02:30:00Z")]) is True
    row = wd.resting_action(MARKER)
    assert row["action"] == wd.RESTING_ACTION and "kept running for news: ai" in row["reason"]
    assert wd.RESTING_ACTION not in wd.INCIDENT_ACTIONS


def test_the_nightly_suite_still_runs_after_a_keep_ai_rest(tmp_path):
    host, row, _ = _rest(tmp_path, FRI)
    assert host.started == [rc.NIGHTLY] and row["nightly"]
