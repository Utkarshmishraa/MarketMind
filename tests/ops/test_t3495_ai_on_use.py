"""T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"): ai and Ollama rest with
the stack every night (REST_KEEP_AI_OFF_DAYS=0) and start again only when the ideas service asks the AI for something
(core/ideas/ai_demand.py marks it) or for a short scheduled news run while the stack rests; ai the watchdog started
stops after AI_IDLE_STOP_MINUTES without a use. Fixed clock, a fake host and a fake launcher: no Docker, no process,
no secret. Fails on the old code: no ai_demand_step / ai-up / ai-down, a resting stack never started ai."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3495", ROOT / "deploy" / "docker" / "rest_cycle.py")
NOW_DT = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)   # Sat 14 Nov 10:30 IST: the stack rests for the weekend
NOW = NOW_DT.timestamp()
CONF = {"AI_ON_USE": "1", "AI_IDLE_STOP_MINUTES": "20", "AI_NEWS_EVERY_MINUTES": "180"}
RESTING = {"session": "2026-11-13", "since": (NOW_DT - timedelta(hours=1)).isoformat(), "by": "mm rest"}


def decide(*, ai_running=False, demand=None, rec=None, resting=RESTING, freeze=False, maintenance=False,
           manual_off=False, conf=CONF, now=NOW):
    return rc.ai_demand_decision(now, conf=conf, resting=resting, ai_running=ai_running, demand_at=demand,
                                 rec=rec or {}, freeze_held=freeze, maintenance=maintenance, manual_off=manual_off)


def test_a_use_while_ai_rests_starts_it_and_an_old_or_seen_mark_does_not():
    assert decide(demand=NOW - 30) == {"action": "start", "by": "use",
                                       "reason": "the AI was asked for while it was not running"}
    assert decide(demand=NOW - 30, resting=None)["action"] == "start"   # the stack up without ai (on-demand machine)
    assert decide(demand=NOW - rc.AI_DEMAND_MAX_AGE_S - 1)["action"] == "none"   # a mark from before the watchdog ran
    assert decide(demand=NOW - 900, rec={"last_start_at": NOW - 700})["action"] == "none"   # already started for it
    assert decide(demand=NOW - 30, rec={"last_start_at": NOW - 60})["reason"].startswith("a start was launched")
    assert decide(demand=NOW - 30, manual_off=True)["action"] == "none"     # mm ai off today holds
    assert decide(demand=NOW - 30, maintenance=True)["action"] == "none"    # never inside a deploy
    assert decide(demand=NOW - 30, conf={**CONF, "AI_ON_USE": "0"})["action"] == "none"


def test_while_the_stack_rests_news_runs_every_few_hours_not_24x7():
    assert decide(resting={**RESTING, "since": (NOW_DT - timedelta(hours=1)).isoformat()})["action"] == "none"
    due = decide(resting={**RESTING, "since": (NOW_DT - timedelta(hours=3)).isoformat()})
    assert due["action"] == "start" and due["by"] == "news"
    assert decide(rec={"last_news_at": NOW - 3600}, resting={**RESTING, "since": "2026-11-13T20:00:00+05:30"})[
        "action"] == "none"
    assert decide(resting=None)["action"] == "none"   # the stack is up: no scheduled run, ai is the stack's
    assert decide(resting={**RESTING, "since": "2026-11-13T20:00:00+05:30"},
                  conf={**CONF, "AI_NEWS_EVERY_MINUTES": "0"})["action"] == "none"


def test_ai_started_on_use_stops_after_its_idle_spell_but_never_in_the_freeze_or_while_used():
    started = {"since": NOW - 25 * 60, "by": "news", "last_start_at": NOW - 25 * 60}
    stop = decide(ai_running=True, rec=started)
    assert stop["action"] == "stop" and stop["by"] == "news" and "idle for 25 min" in stop["reason"]
    assert decide(ai_running=True, rec=started, demand=NOW - 60)["action"] == "none"   # asked for a minute ago
    assert decide(ai_running=True, rec=started, freeze=True)["action"] == "none"
    assert decide(ai_running=True, rec={"since": NOW - 5 * 60})["action"] == "none"
    assert decide(ai_running=True, rec={}, resting=None)["reason"] == "ai runs with the stack"   # never the stack's ai
    assert decide(ai_running=True, rec=started, conf={**CONF, "AI_IDLE_STOP_MINUTES": "0"})["action"] == "none"


def test_the_watchdog_step_launches_once_records_and_logs(tmp_path):
    state_dir = tmp_path / "watchdog"
    demand = tmp_path / "restart-requests" / rc.AI_DEMAND_FILE
    demand.parent.mkdir(parents=True)
    demand.write_text(json.dumps({"schema": "mm.ai_demand.v1", "at": (NOW_DT - timedelta(seconds=40)).isoformat()}),
                      encoding="utf-8")
    launched, new_state = [], {}
    note = rc.ai_demand_step({}, new_state, CONF, NOW, ai_running=False, resting=RESTING, freeze_held=False,
                             maintenance=False, manual_off=False, launch=launched.append, dry_run=False,
                             state_dir=state_dir)
    assert note["action"] == "start" and launched == [rc.AI_UP + ["--by", "use"]]
    assert new_state["ai_demand"]["last_start_at"] == NOW and new_state["ai_demand"]["by"] == "use"
    row = json.loads((state_dir / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    assert row["event"] == "ai_start" and row["result"] == "launched"
    # the next minute: ai is up, used a minute ago: nothing; 25 min later without a use: one stop, not one per minute
    later = {}
    assert rc.ai_demand_step(new_state, later, CONF, NOW + 60, ai_running=True, resting=RESTING, freeze_held=False,
                             maintenance=False, manual_off=False, launch=launched.append, dry_run=False,
                             state_dir=state_dir)["action"] == "none"
    stop_state = {}
    assert rc.ai_demand_step(later, stop_state, CONF, NOW + 25 * 60, ai_running=True, resting=RESTING,
                             freeze_held=False, maintenance=False, manual_off=False, launch=launched.append,
                             dry_run=False, state_dir=state_dir)["action"] == "stop"
    again = {}
    assert rc.ai_demand_step(stop_state, again, CONF, NOW + 26 * 60, ai_running=True, resting=RESTING,
                             freeze_held=False, maintenance=False, manual_off=False, launch=launched.append,
                             dry_run=False, state_dir=state_dir)["action"] == "none"
    assert launched == [rc.AI_UP + ["--by", "use"], rc.AI_DOWN]
    # an unreadable or oversized mark is no use
    demand.write_text("x" * 5000, encoding="utf-8")
    assert rc.read_demand(demand) is None


def test_after_the_morning_start_a_running_ai_is_the_stacks():
    new_state = {}
    note = rc.ai_demand_step({"ai_demand": {"since": NOW - 3600, "by": "news"}}, new_state, CONF, NOW, ai_running=True,
                             resting=None, freeze_held=False, maintenance=False, manual_off=False,
                             launch=lambda argv: None, dry_run=False, state_dir=Path("unused"), ai_on=True)
    assert note == {"action": "none", "reason": "ai runs with the stack"} and "since" not in new_state["ai_demand"]


class Host:
    def __init__(self):
        self.commands, self.started, self.lines = [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        return 0, ""

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return NOW_DT

    def say(self, line):
        self.lines.append(line)


def test_ai_up_marks_ai_kept_before_starting_ollama_and_the_container(tmp_path):
    rc.write_marker(tmp_path, rc.RESTING_FILE, dict(RESTING))
    host = Host()
    assert rc.do_ai_up(host, "news", state_dir=tmp_path, answering=lambda: False, app=lambda: Path("ollama app.exe"),
                       ref="abc12345") == 0
    assert rc.read_marker(tmp_path, rc.RESTING_FILE)["kept"] == ["ai"]   # the stack still reads as resting
    assert host.started == [["ollama app.exe"]]
    assert host.commands == [rc.run_docker("ai-on", "-Ref", "abc12345")]
    assert not any("feed" in " ".join(c) or "collector" in " ".join(c) for c in host.commands)   # never the collector


def test_ai_down_stops_the_container_and_ollama_while_resting_and_unmarks_it(tmp_path):
    rc.write_marker(tmp_path, rc.RESTING_FILE, {**RESTING, "kept": ["ai"]})
    host = Host()
    assert rc.do_ai_down(host, state_dir=tmp_path, ref="abc12345") == 0
    assert host.commands[0] == rc.run_docker("ai-off", "-Ref", "abc12345")
    assert [c[:3] for c in host.commands[1:]] == [["taskkill", "/IM", n] for n in rc.OLLAMA_PROCESSES]
    assert "kept" not in rc.read_marker(tmp_path, rc.RESTING_FILE)
    # the stack up (no resting marker): the container stops, Ollama stays for the stack
    (tmp_path / rc.RESTING_FILE).unlink()
    host = Host()
    rc.do_ai_down(host, state_dir=tmp_path, ref="abc12345")
    assert host.commands == [rc.run_docker("ai-off", "-Ref", "abc12345")]


def test_the_watchdog_and_run_docker_carry_it():
    source = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "REST.ai_demand_step(" in source
    runner = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "Get-MmAiSwitch -Action $Action -AiAlways $aiAlways -ContainerUp $aiContainerUp" in runner
    assert "if ($aiSwitch -eq 'model') {" in runner
    conf = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
    for line in ("\nAI_ON_USE=0\n", "\nLOCAL_AI_START=0\n", "\nAI_IDLE_STOP_MINUTES=20\n", "\nAI_NEWS_EVERY_MINUTES=180\n",
                 "\nREST_KEEP_AI_OFF_DAYS=0\n"):
        assert line in conf
    aiad = (ROOT / "core" / "ideas" / "ai_text.py").read_text(encoding="utf-8")
    assert "ai_demand.note" in aiad
