"""T-978 (owner 17 Oct 2026): heavy backtest jobs run at night (~01:30-04:30 IST) for the previous session; no wake task.

Fake clock, fake executor, test calendar (holidays Fri 2 Oct and Tue 20 Oct 2026). Covers: the previous-session mapping
(weekday, Saturday night, holiday), the catch-up decisions at several clock times, the blackout / pre-open hold, the
chain re-plan (backtest_run after backtest_fetch in one pass), the loop's night slots and the freshness warning."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, time, timezone
from pathlib import Path

import pytest

from batch_scheduler import loop
from batch_scheduler.jobs import (IST, ConfigError, load_settings, night_hold_reason, night_start_decision,
                                  parse_config)
from batch_scheduler.loop import LoopState, due_actions
from batch_scheduler.runner import DEFERRED, FAILED, SUCCESS
from orchestrator.tests.test_batch_scheduler import CALENDAR, Exec, at, job, runner, settings_for

MIA = Path(__file__).resolve().parents[2]
BLACKOUT = {"start": "08:45", "end": "15:45"}
THU, FRI, SAT, SUN, MON, TUE, WED = (date(2026, 10, d) for d in (15, 16, 17, 18, 19, 20, 21))
TRADING = {THU, FRI, MON, WED}

def is_trading(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in CALENDAR["holidays"]

def night(name="fetch", hhmm="01:30", **kw):
    return job(name, f"mod.{name}", schedule={"at_ist": hhmm, "for": "previous_session"}, catch_up="latest", **kw)

def night_settings(tmp_path, jobs=None):
    return settings_for(tmp_path, jobs or [night()], night_blackout_ist=BLACKOUT)

# ── previous-session mapping ──────────────────────────────────────────────────────────────────────────────────

def test_a_night_job_is_due_the_morning_after_its_session(tmp_path):
    s = night_settings(tmp_path)
    fetch = s.jobs[0]
    assert fetch.previous_session and fetch.due_at(THU, s.close_on(THU)) == datetime(2026, 10, 16, 1, 30, tzinfo=IST)

@pytest.mark.parametrize("now,expected", [
    (at(FRI, "01:29"), "2026-10-14"),     # Thursday's night window not open yet: the newest due session is Wednesday's
    (at(FRI, "01:30"), "2026-10-15"),     # weekday night: Thursday's session
    (at(SAT, "01:30"), "2026-10-16"),     # Saturday night (after Friday): Friday's session
    (at(SUN, "01:30"), "2026-10-16"),     # Sunday night: still Friday (no new session)
    (at(TUE, "01:30"), "2026-10-19"),     # Monday's session
    (at(WED, "01:30"), "2026-10-19"),     # Tue 20 Oct is a holiday: the night after it maps to Monday
])
def test_the_newest_due_session_is_the_last_completed_trading_session(tmp_path, now, expected):
    r = runner(night_settings(tmp_path), Exec(), now)
    assert r.due_sessions(r.settings.jobs[0], now)[-1].isoformat() == expected

@pytest.mark.parametrize("first,second", [(at(SAT, "01:30"), at(SUN, "01:30")),    # weekend nights
                                          (at(TUE, "01:30"), at(WED, "01:30"))])   # the night after a holiday
def test_nothing_runs_twice_for_one_session(tmp_path, first, second):
    s = night_settings(tmp_path)
    ex = Exec()
    runner(s, ex, first).run()
    runner(s, ex, second).run()
    assert len(ex.calls) == 1

def test_schedule_for_needs_at_ist_and_a_known_target(tmp_path):
    with pytest.raises(ConfigError):
        settings_for(tmp_path, [job(schedule={"after_close_minutes": 5, "for": "previous_session"})])
    with pytest.raises(ConfigError):
        settings_for(tmp_path, [job(schedule={"at_ist": "01:30", "for": "next_session"})])

def test_the_hold_comes_from_the_fetch_blackout_in_backtest_yaml(tmp_path):
    s = settings_for(tmp_path, [night()])          # no explicit window: config/backtest.yaml fetch.blackout_ist
    import yaml
    fetch = yaml.safe_load((MIA / "config" / "backtest.yaml").read_text(encoding="utf-8"))["fetch"]
    assert (s.night_blackout_start, s.night_blackout_end) == (fetch["blackout_ist"]["start"], fetch["blackout_ist"]["end"])
    assert "blackout_weekdays" not in fetch        # G8 #5: the trading-day answer decides the day, no weekday list
    assert s.blackout_on(FRI) == (time(8, 45), time(15, 45))

# ── catch-up decisions ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("session,now,runs", [
    (THU, at(FRI, "01:30"), True),        # on time
    (THU, at(FRI, "07:00"), True),        # slept through the night, woke before the hold: catch up now
    (THU, at(FRI, "08:44"), True),
    (THU, at(FRI, "08:45"), False),       # blackout start = 30 min before the 09:15 open
    (THU, at(FRI, "12:00"), False),       # market hours
    (THU, at(FRI, "15:50"), False),       # after the blackout, but a hold began since the night window opened
    (THU, at(FRI, "19:00"), False),       # office hours: waits for the next night window
    (THU, at(SAT, "01:30"), True),        # the next night window
    (FRI, at(SAT, "10:00"), True),        # weekend day: no hold
    (FRI, at(SUN, "22:00"), True),
    (FRI, at(MON, "07:30"), True),        # Monday morning before the hold
    (FRI, at(MON, "16:00"), False),
    (MON, at(TUE, "10:00"), True),        # weekday holiday: no session, so no market-hours blackout (one trading-day
    (MON, at(TUE, "16:00"), True),        # rule from market_schedule, T-956; an UNKNOWN day still counts as open)
])
def test_catch_up_decision_at_clock_times(tmp_path, session, now, runs):
    s = night_settings(tmp_path)
    assert (night_start_decision(s, s.jobs[0], session, now, is_trading) is None) is runs

def test_the_pre_open_guard_also_holds_when_the_blackout_starts_later(tmp_path):
    s = settings_for(tmp_path, [night()], night_blackout_ist={"start": "09:00", "end": "15:45"},
                     night_hold_before_open_minutes=30)
    assert night_hold_reason(s, at(FRI, "08:44"), is_trading) is None
    assert "before the 09:15 IST open" in night_hold_reason(s, at(FRI, "08:45"), is_trading)
    assert night_hold_reason(s, at(SAT, "08:50"), is_trading) is None          # no open on a Saturday

def test_a_night_job_inside_the_hold_is_deferred_and_never_executed(tmp_path):
    s = night_settings(tmp_path)
    ex = Exec()
    _, outcomes, _ = runner(s, ex, at(FRI, "10:00")).run()
    assert ex.calls == [] and [(o.session, o.status) for o in outcomes] == [("2026-10-15", DEFERRED)]
    assert "next night window (from 01:30 IST)" in outcomes[0].reason
    _, outcomes, _ = runner(s, ex, at(FRI, "16:00")).run()                  # the evening pass does not make it up
    assert ex.calls == [] and outcomes[0].status == DEFERRED
    _, outcomes, _ = runner(s, ex, at(SAT, "01:30")).run()                  # the next night: the newest session
    assert ex.calls == [("fetch", ())] and [(o.session, o.status) for o in outcomes] == [("2026-10-16", SUCCESS)]

def test_a_morning_catch_up_is_stopped_at_the_hold_not_at_the_open(tmp_path):
    s = night_settings(tmp_path, [night(timeout_seconds=7200, kite_heavy=True)])
    seen = []

    def executor(job_, argv, timeout):
        seen.append(timeout)
        return None, f"timed out after {int(timeout)}s"
    _, outcomes, _ = runner(s, executor, at(FRI, "07:45")).run()
    assert seen == [3600.0]                                                  # 07:45 -> 08:45, not 09:15
    assert outcomes[0].status == DEFERRED and "market-day hold" in outcomes[0].reason

def test_an_expired_kite_token_in_a_morning_catch_up_says_so(tmp_path):
    s = night_settings(tmp_path)
    _, outcomes, _ = runner(s, Exec([(77, "exit code 77")]), at(FRI, "07:00")).run()
    assert outcomes[0].status == FAILED and "06:00 IST" in outcomes[0].reason
    # T-1746: LOGIN_NEEDED, run again at the next pass before the 08:45 hold (no timer), not stopped
    assert outcomes[0].failure_class == "LOGIN_NEEDED" and outcomes[0].next_attempt_at is None
    assert not outcomes[0].stopped and outcomes[0].retry_until == at(FRI, "08:45").isoformat()

def test_the_chain_re_plans_so_the_run_follows_the_fetch_in_one_pass(tmp_path):
    s = night_settings(tmp_path, [night("fetch", "01:30"), night("run", "02:00"), night("certify", "02:00")])
    now = [at(FRI, "01:30")]
    order = []

    def executor(job_, argv, timeout):
        order.append((job_.name, f"{now[0].astimezone(IST):%H:%M}"))
        now[0] += timedelta(minutes=80 if job_.name == "fetch" else 60)      # the fetch uses its 75-minute budget
        return 0, None
    r = runner(s, executor, now[0])
    r.clock = lambda: now[0]
    r.run()
    assert order == [("fetch", "01:30"), ("run", "02:50"), ("certify", "03:50")]

# ── the real schedule ─────────────────────────────────────────────────────────────────────────────────────────

def real():
    return load_settings(MIA / "config" / "batches.yaml")

def test_the_backtest_jobs_run_at_night_for_the_previous_session():
    jobs = {j.name: j for j in real().jobs}
    times = {n: (jobs[n].previous_session, f"{jobs[n].at_ist:%H:%M}")
             for n in ("backtest_fetch", "backtest_run", "backtest_certify")}
    assert times == {"backtest_fetch": (True, "01:30"), "backtest_run": (True, "02:00"),
                     "backtest_certify": (True, "02:00")}
    names = [j.name for j in real().jobs]
    assert names.index("backtest_fetch") < names.index("backtest_run") < names.index("backtest_certify")
    assert {f"{jobs[n].at_ist:%H:%M}" for n in times} <= {f"{t:%H:%M}" for t in loop.NIGHT_SLOTS}

# T-1774: settle_reconcile compares held bars with minute_history's archive, which can run until ~17:45, so it is due at
# 18:00 and runs in the 20:00 evening slot. Every other small job stays due before 17:00.
EVENING_JOBS = {"settle_reconcile"}

def test_the_small_jobs_stay_after_the_close_and_are_due_before_1700():
    s = real()
    slots = loop.SCHEDULE.on(FRI).batch_slots
    for j in s.jobs:
        if j.previous_session:
            continue
        due = j.due_at(FRI, s.close_on(FRI))
        assert due.date() == FRI and any(due.time() <= slot for slot in slots), f"no pass on the day for {j.name}"
        if j.name in EVENING_JOBS:
            assert due.time() >= time(17, 45), j.name          # after minute_history's latest finish
            continue
        assert due.time() < time(17, 0), j.name
        assert any(due.time() <= slot < time(17, 0) for slot in slots), f"no pass before 17:00 for {j.name}"
    assert EVENING_JOBS <= {j.name for j in s.jobs}
    for name in ("scoreboard", "paper_ledger", "signal_outcomes", "live_reconcile"):
        assert not {j.name: j for j in s.jobs}[name].previous_session

def test_the_loop_hold_start_matches_the_runner_rule():
    s = real()
    start = datetime.combine(FRI, s.blackout_on(FRI)[0], IST)
    guard = s.opens_on(FRI) - timedelta(minutes=s.night_hold_before_open_minutes)
    assert loop.SCHEDULE.on(FRI).day_hold_start == min(start, guard).time()

# ── the loop ──────────────────────────────────────────────────────────────────────────────────────────────────

def t(day: date, hhmm: str) -> datetime:
    return at(day, hhmm)

@pytest.mark.parametrize("start,first_batch", [("03:00", "03:05"), ("07:00", "07:05"), ("08:39", "08:44")])
def test_a_morning_start_before_the_hold_catches_up_after_the_delay(start, first_batch):
    state = LoopState()
    h, m = map(int, start.split(":"))
    fired = None
    for minute in range(h * 60 + m, 16 * 60 + 1):
        if "batch" in due_actions(t(FRI, f"{minute // 60:02d}:{minute % 60:02d}"), state):
            fired = f"{minute // 60:02d}:{minute % 60:02d}"
            break
    assert fired == first_batch

def test_a_start_inside_the_hold_waits_for_the_after_close_slot():
    state = LoopState()
    fired = [f"{m // 60:02d}:{m % 60:02d}" for m in range(8 * 60 + 41, 16 * 60 + 1)
             if "batch" in due_actions(t(FRI, f"{m // 60:02d}:{m % 60:02d}"), state)]
    assert fired == ["16:00"]

def test_night_slots_fire_every_night_and_a_missed_one_runs_on_waking_before_the_hold():
    state = LoopState()
    due_actions(t(THU, "20:30"), state)
    due_actions(t(THU, "20:40"), state)                                     # the on-start run
    assert "batch" in due_actions(t(FRI, "01:30"), state)
    assert "batch" in due_actions(t(FRI, "02:00"), state)
    assert "batch" in due_actions(t(SAT, "01:30"), state)                    # the night after Friday's session
    asleep = LoopState()
    due_actions(t(THU, "20:30"), asleep)
    due_actions(t(THU, "20:40"), asleep)
    assert due_actions(t(FRI, "06:50"), asleep).count("batch") == 1         # woke at 06:50: one catch-up pass
    late = LoopState()
    due_actions(t(THU, "20:30"), late)
    due_actions(t(THU, "20:40"), late)
    assert "batch" not in due_actions(t(FRI, "10:00"), late)                # woke in market hours: no pass
    assert "batch" in due_actions(t(FRI, "16:00"), late)                    # the after-close slot (night jobs wait)

# ── freshness warning ─────────────────────────────────────────────────────────────────────────────────────────

def run_row(covered: date) -> dict:
    """A COMPLETE gate run finished at 03:00 IST the morning after ``covered`` (covers ``covered``)."""
    done = datetime.combine(covered + timedelta(days=1), time(3, 0), IST).astimezone(timezone.utc)
    return {"run_id": "r1", "status": "COMPLETE", "finished_at": done.isoformat(), "as_of": None,
            "started_at": done.isoformat()}

def freshness(now, covered, state=None, latest_any=None):
    from orchestrator import backtest_freshness as bf
    s = real()
    return bf.assess(now=now, expected=bf.expected_session(s, now, is_trading), latest_complete=run_row(covered),
                     latest_any=latest_any, state=state or {})

def test_results_from_last_night_are_current():
    v = freshness(at(FRI, "10:00"), THU)
    assert v["state"] == "CURRENT" and not v["stale"] and v["expected_session"] == "2026-10-15"

def test_before_the_night_run_could_finish_the_previous_results_are_still_current():
    v = freshness(at(FRI, "03:30"), date(2026, 10, 14))                      # Thursday's run may still be going
    assert v["state"] == "CURRENT" and v["expected_session"] == "2026-10-14"

def test_old_results_in_the_morning_get_the_plain_warning():
    state = {"jobs": {"backtest_run": {"2026-10-16": {"status": "DEFERRED", "reason": "night job not started"}}}}
    v = freshness(at(MON, "09:00"), THU, state)
    assert v["state"] == "STALE" and v["stale"] and v["expected_session"] == "2026-10-16"
    assert v["message"].startswith("Backtest results are from Thu 15 Oct 2026; last night's run did not finish")
    assert "backtest_run DEFERRED (night job not started)" in v["message"]
    v = freshness(at(MON, "09:00"), THU)
    assert "no night job ran for Fri 16 Oct 2026 yet" in v["message"]

def test_no_gate_cache_is_never_shown_as_current():
    from orchestrator import backtest_freshness as bf
    v = bf.assess(now=at(FRI, "10:00"), expected=THU, latest_complete=None, latest_any=None,
                  cache_error="no gate cache at /x")
    assert v["state"] == "UNAVAILABLE" and v["stale"] and "not current" in v["message"]

def test_the_operations_page_lists_the_stale_results_as_a_warning():
    from orchestrator.batch_health import build_snapshot
    s = real()
    stale = freshness(at(MON, "09:00"), THU)
    snap = build_snapshot(settings=s, state={"jobs": {}}, events_config={}, source_status=[],
                          ban_loaded=lambda d: True, is_trading_day=is_trading, today=MON,
                          observed_at=at(MON, "09:00"), backtest_results=stale)
    alert = next(a for a in snap["alerts"] if a["kind"] == "BACKTEST_RESULTS_STALE")
    assert alert["severity"] == "WARNING" and alert["message"] == stale["message"]
    assert snap["backtest_results"]["state"] == "STALE"
    fresh = build_snapshot(settings=s, state={"jobs": {}}, events_config={}, source_status=[],
                           ban_loaded=lambda d: True, is_trading_day=is_trading, today=FRI,
                           observed_at=at(FRI, "10:00"), backtest_results=freshness(at(FRI, "10:00"), THU))
    assert not [a for a in fresh["alerts"] if a["kind"] == "BACKTEST_RESULTS_STALE"]

def test_the_desk_day_policy_carries_the_freshness_verdict(monkeypatch):
    from orchestrator import backtest_freshness, desk_day
    monkeypatch.setattr(backtest_freshness, "current_cached", lambda now=None: {"state": "STALE", "stale": True,
                                                                                 "message": "m"})
    body = desk_day.build_policy(None, at(MON, "09:00"))
    assert body["backtest_results"] == {"state": "STALE", "stale": True, "message": "m"}

