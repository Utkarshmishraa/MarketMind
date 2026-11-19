"""T-3443 (P0, 13 Nov 2026): the night rest of session 2026-11-12 ran at 07:59 IST on Fri 13 Nov, a trading day, and
took the whole stack down one minute before the morning start. The after-close chain of 12 Nov ended only at 07:55 (a
backtest rebuild started by a 06:08 deploy held it), and rest_step rested as soon as the chain said done: nothing in
it looked at the time of day except the change freeze (from 08:15). Its rest-log row also said "the next session is
tomorrow, 2026-11-13": keep_ai_tonight counted the next session from the rested session, not from now.

Fixed clocks through the one session schedule (core/shared/session.py via scripts/mm_policy.py) and the machine's
deploy/ops.conf, fake reads (no Docker, no HTTP, no process is started). Fails on the old code: the 07:59 and 08:05
passes launched ``mm rest 2026-11-12`` and keep_ai_tonight took no ``now``."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rest_cycle_t3443", ROOT / "deploy" / "docker" / "rest_cycle.py")
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
THU, FRI = date(2026, 11, 12), date(2026, 11, 13)     # both NSE sessions; Fri is followed by Mon 16 Nov
DONE = {"session": "2026-11-12", "done": True, "verdict": "OK", "critical": [], "critical_not_ok": []}
NONE = {"state": "none", "line": ""}
RUNNING = {"state": "running", "line": "a backtest rebuild is running (started 06:08)"}


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def docker(*args, timeout=60):
    return subprocess.CompletedProcess(args, 0, json.dumps(DONE), "")


def step(when: datetime, state: dict, tmp_path: Path, launched: list, rebuild=NONE, freeze_held=False):
    new: dict = {}
    out = rc.rest_step(state, new, CONF, when.timestamp(), dry_run=False, maintenance=False, freeze_held=freeze_held,
                       schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path,
                       rebuild=lambda: rebuild)
    return out, new


def rows(tmp_path: Path) -> list[dict]:
    log = tmp_path / rc.REST_LOG
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_the_days_are_sessions_and_the_morning_start_is_the_one_in_ops_conf():
    assert SCHEDULE.is_trading_day(THU) is True and SCHEDULE.is_trading_day(FRI) is True
    assert rc.next_morning_start(at(FRI, 7, 59), CONF, SCHEDULE)[0] == FRI
    assert rc.newest_closed_session(at(FRI, 7, 59), SCHEDULE) == THU


def test_a_chain_that_ends_at_0755_on_a_session_morning_never_stops_the_stack(tmp_path):
    launched: list = []
    out, state = step(at(FRI, 7, 59), {}, tmp_path, launched)
    assert out["action"] == "none" and launched == []
    assert "rested_session" not in state["rest"]
    assert "is done, but too late for a night rest" in out["reason"]
    assert [r["event"] for r in rows(tmp_path)] == ["rest_skipped"]
    # the next minutes say nothing new and never rest: up to the morning start, after it, up to the freeze
    for when in (at(FRI, 7, 59) + timedelta(minutes=1), at(FRI, 8, 0), at(FRI, 8, 5), at(FRI, 8, 14)):
        out, state = step(when, state, tmp_path, launched)
        assert out["action"] == "none" and launched == []
    assert [r["event"] for r in rows(tmp_path)] == ["rest_skipped", "rest_skipped"]   # the night's end, then the day's
    assert "inside the trading day of 2026-11-13" in rows(tmp_path)[-1]["reason"]


def test_a_rebuild_that_ran_into_the_morning_is_never_cut_by_a_late_rest(tmp_path):
    launched: list = []
    out, state = step(at(FRI, 5, 0), {}, tmp_path, launched, rebuild=RUNNING)      # before the night's last rest time
    assert out["action"] == "none" and "rest waits until it ends" in out["reason"]
    out, state = step(at(FRI, 7, 55), state, tmp_path, launched, rebuild=RUNNING)  # past it: no rest, no read needed
    assert out["action"] == "none" and launched == [] and "too late for a night rest" in out["reason"]


def test_in_the_morning_start_window_before_the_freeze_nothing_rests(tmp_path):
    launched: list = []
    out, _ = step(at(FRI, 8, 5), {}, tmp_path, launched)
    assert out["action"] == "none" and launched == [] and "MORNING_START to FREEZE_END" in out["reason"]


def test_the_night_rest_after_the_chain_is_as_before(tmp_path):
    launched: list = []
    out, state = step(at(THU, 23, 30), {}, tmp_path, launched)
    assert out["action"] == "rest" and state["rest"]["rested_session"] == "2026-11-12"
    assert launched[0][-2:] == ["rest", "2026-11-12"] and rows(tmp_path) == []


def test_the_refusal_comes_from_the_hold_rule_and_the_nightly_latest_time():
    latest = rc.rest_latest(at(THU, 23, 30), CONF, SCHEDULE)
    assert rc.rest_refusal(latest - timedelta(minutes=1), CONF, SCHEDULE) is None
    assert "too late" in rc.rest_refusal(latest, CONF, SCHEDULE)
    # without NIGHTLY_RUN_MINUTES the morning start itself is the limit
    no_run = {**CONF, "NIGHTLY_RUN_MINUTES": ""}
    assert rc.rest_refusal(at(FRI, 7, 59), no_run, SCHEDULE) is None
    assert "inside the trading day" in rc.rest_refusal(at(FRI, 8, 0), no_run, SCHEDULE)
    assert rc.rest_refusal(at(FRI, 18, 0), CONF, SCHEDULE) is None                  # after the day: the night again


@pytest.mark.parametrize("now,keep,said", [
    (at(FRI, 7, 59), False, "the next session is today, 2026-11-13"),     # the 13 Nov row said "tomorrow"
    (at(THU, 23, 30), False, "the next session is tomorrow, 2026-11-13"),
])
def test_the_next_session_counts_from_now_not_from_the_rested_session(now, keep, said):
    conf = {**CONF, "REST_KEEP_AI_OFF_DAYS": "1"}   # the keep-AI rule itself (owner 13 Nov 2026 set it to 0 live)
    out = rc.keep_ai_tonight("2026-11-12", conf, SCHEDULE, ai_on=True, now=now)
    assert out["keep"] is keep and said in out["reason"]
    friday = rc.keep_ai_tonight("2026-11-13", conf, SCHEDULE, ai_on=True, now=at(FRI, 23, 30))
    assert friday["keep"] is True and "2026-11-16" in friday["reason"]


def test_the_morning_start_of_the_day_still_runs_after_a_rest_of_the_day_before():
    window = rc.POLICY.hold_at(at(FRI, 8, 0), CONF.get("MORNING_START"), CONF.get("FREEZE_END"), CONF,
                               schedule=SCHEDULE)
    out = rc.start_decision(at(FRI, 8, 0), window=window, rested="2026-11-12", stack_up=False, maintenance=False,
                            attempts=[])
    assert out["action"] == "start"


# ── T-3899 (17 Nov 2026 08:01:39 IST): the same window for a rest run by hand ───────────────────────────────────────
# rest-log.jsonl: "rest" of session 2026-11-16 at 08:01:39, then "start ... after the morning start 08:00 IST, stack not
# up" at 08:01:43; the collector was back at 08:03. It was `mm rest` by hand (to shrink the WSL VM for the session,
# before T-3804 did that by itself): do_rest refused only inside the change freeze (from 08:15), so between
# MORNING_START and FREEZE_START it stopped everything and the watchdog's morning start undid it at once.
class HandHost:
    def __init__(self, now: datetime):
        self.clock, self.lines, self.commands, self.started = now, [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        return 0, "done"

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def say(self, line):
        self.lines.append(line)


def hand_rest(when: datetime, tmp_path: Path):
    host = HandHost(when)
    freeze = rc.POLICY.freeze_at(when, CONF, schedule=SCHEDULE)["held"]
    code = rc.do_rest(host, "2026-11-12", state_dir=tmp_path / "state", freeze_held=freeze, conf=CONF,
                      schedule=SCHEDULE, smoke_dir=tmp_path / "smoke")
    return code, host


@pytest.mark.parametrize("hh,mm", [(8, 0), (8, 1), (8, 14)])
def test_t3899_a_rest_by_hand_after_the_morning_start_of_a_trading_day_is_refused(tmp_path, hh, mm):
    assert rc.POLICY.freeze_at(at(FRI, hh, mm), CONF, schedule=SCHEDULE)["held"] is False   # before the freeze: old code rested
    code, host = hand_rest(at(FRI, hh, mm), tmp_path)
    assert code == 2 and host.commands == [] and host.started == []            # nothing stopped, no nightly suite
    assert rc.read_marker(tmp_path / "state", rc.RESTING_FILE) is None and rows(tmp_path / "state") == []
    assert host.lines == ["refused: 2026-11-13 is a trading day and its morning start (08:00 IST) has passed: the stack "
                          "stays up until 15:45 IST (the watchdog would start it again at once). The night rest comes "
                          "after the after-close chain."]


def test_t3899_a_rest_by_hand_before_the_morning_start_and_at_night_is_as_before(tmp_path):
    for n, when in enumerate((at(FRI, 7, 59), at(THU, 23, 30), at(FRI, 18, 0))):
        code, host = hand_rest(when, tmp_path / str(n))
        assert code == 0 and host.commands[0][-2:] == ["-Action", "down"], when
        assert rc.read_marker(tmp_path / str(n) / "state", rc.RESTING_FILE)["session"] == "2026-11-12"


def test_t3899_the_watchdog_and_the_hand_rest_read_the_same_window():
    for when, held in ((at(FRI, 7, 59), False), (at(FRI, 8, 0), True), (at(FRI, 15, 44), True), (at(FRI, 15, 45), False)):
        assert rc.trading_day_hold(when, CONF, SCHEDULE)["held"] is held, when
    sat = at(FRI, 9, 0) + timedelta(days=1)
    assert rc.trading_day_hold(sat, CONF, SCHEDULE)["held"] is False              # not a session: a hand rest runs
