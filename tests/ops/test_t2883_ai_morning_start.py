"""T-2883 (live Thu 5 Nov 2026): the night rest of 4 Nov stopped Ollama; overnight deploys brought the stack up before the
08:00 morning start, so the watchdog saw "the stack is up", never ran `mm start` (the only step that started Ollama)
and the local AI stayed off all session. Now each watchdog run inside the morning-start window starts Ollama when the
stack is up without it (ai-mode always), at most AI_START_MAX times a day, and every start is a rest-log row; the
`mm start` path says and logs what it did with the local AI. Old code: no start at all with the stack up.
Fixed clocks, a fake launcher and probe (no process is started, no Docker, no Kite)."""
from __future__ import annotations

import importlib.util
import json
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("rest_cycle_t2883", ROOT / "deploy" / "docker" / "rest_cycle.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)
IST = rc.POLICY.session_module().IST
THU = date(2026, 11, 5)
APP = Path("D:/Programs/Ollama/ollama app.exe")
UP = [{"service": s, "status": "running", "health": "healthy"} for s in rc.TIER1]


def at(hh: int, mm: int = 0) -> float:
    return datetime(THU.year, THU.month, THU.day, hh, mm, tzinfo=IST).timestamp()


def window(clock: str) -> dict:
    return {"day": THU.isoformat(), "session": True, "verified": True, "start": "08:00", "clock": clock}


def step(state, now, clock, tmp_path, launched, *, answering=False, ai_on=True, rested="2026-11-04", **kw):
    new = {}
    out = rc.start_step(state, new, now, window=window(clock), rested=rested, rows=UP, maintenance=False,
                        dry_run=False, launch=launched.append, state_dir=tmp_path, ai_on=ai_on,
                        ollama_up=lambda: answering, ai_app=lambda: APP, **kw)
    return out, new


def rows(tmp_path) -> list[dict]:
    return [json.loads(x) for x in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]


def test_a_morning_with_the_stack_already_up_starts_ollama(tmp_path):
    launched = []
    out, state = step({}, at(8, 1), "08:01", tmp_path, launched)
    assert out["action"] == "none" and out["reason"] == "the stack is up"       # no stack start
    assert launched == [rc.ollama_start_argv(APP)] and "started" in out["ai"]                  # but the local AI is started
    row = rows(tmp_path)[-1]
    assert row["event"] == "ai_start" and row["by"] == "watchdog" and row["attempt"] == 1
    out, state = step(state, at(8, 2), "08:02", tmp_path, launched, answering=True)   # it answers: said once
    assert len(launched) == 1 and rows(tmp_path)[-1]["event"] == "ai_started"
    step(state, at(8, 20), "08:20", tmp_path, launched, answering=True)
    assert [r["event"] for r in rows(tmp_path)] == ["ai_start", "ai_started"]


def test_a_start_that_never_answers_is_retried_then_given_up_once(tmp_path):
    launched, state = [], {}
    for minute in range(0, 60):
        _, state = step(state, at(8, 1) + minute * 60, "08:01", tmp_path, launched)
    assert len(launched) == rc.AI_START_MAX == 3                                 # 08:01, 08:11, 08:21
    assert [r["event"] for r in rows(tmp_path)] == ["ai_start"] * 3 + ["ai_start_gave_up"]


def test_no_start_outside_the_window_after_the_rest_or_on_an_on_demand_host(tmp_path):
    launched = []
    step({}, at(7, 30), "07:30", tmp_path, launched)                              # before MORNING_START
    step({}, at(18, 0), "18:00", tmp_path, launched, rested="2026-11-05")         # rested after today's chain
    step({}, at(8, 5), "08:05", tmp_path, launched, ai_on=False)                  # ai-mode on-demand
    step({}, at(8, 5), "08:05", tmp_path, launched, deploying="deploy abc (pid 1)")   # a deploy holds the lock
    step({}, at(8, 5), "08:05", tmp_path, launched, answering=True)               # Ollama already answers
    assert launched == [] and not (tmp_path / rc.REST_LOG).exists()


def test_the_ai_mode_switch_is_the_one_ai_mode_file(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "local_ai_start", lambda conf=None: True)   # the switch is off on this PC (10 Dec)
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    assert rc.ai_always(data) is False                                            # unset: on-demand (AiMode.ps1)
    (data / "ai-mode").write_text("always", encoding="utf-8")
    launched = []
    rc.start_step({}, {}, at(8, 1), window=window("08:01"), rested="2026-11-04", rows=UP, maintenance=False,
                  dry_run=False, launch=launched.append, state_dir=data / "watchdog", ollama_up=lambda: False,
                  ai_app=lambda: APP)
    assert launched == [rc.ollama_start_argv(APP)]


class StartHost:
    def __init__(self):
        self.lines, self.started = [], []

    def run(self, argv, timeout=3600):
        return (1, "stopped here") if "start-desired" in argv else (0, "")

    def http(self, url, timeout=10):
        return None, None

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return datetime(2026, 11, 5, 8, 0, tzinfo=IST)

    def say(self, line):
        self.lines.append(line)


def test_mm_start_says_and_logs_the_local_ai_start(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "local_ai_start", lambda conf=None: True)   # the switch is off on this PC (10 Dec)
    data = tmp_path / "docker"
    (data / "watchdog").mkdir(parents=True)
    (data / "ai-mode").write_text("always", encoding="utf-8")
    monkeypatch.setattr(rc, "deploy_lock", lambda *a, **k: "")
    monkeypatch.setattr(rc, "last_good", lambda *a, **k: "1234567890abcdef")
    monkeypatch.setattr(rc, "desired_stack", lambda *a, **k: {})
    monkeypatch.setattr(rc, "ollama_app", lambda: APP)
    host = StartHost()
    rc.do_start(host, state_dir=data / "watchdog", wait_login=False)
    assert host.started == [rc.ollama_start_argv(APP)] and any("starting the local AI (Ollama)" in x for x in host.lines)
    row = rows(data / "watchdog")[-1]
    assert row["event"] == "ai_start" and row["by"] == "mm start" and str(APP) in row["result"]
