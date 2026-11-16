"""T-978 (owner 17 Oct 2026) after T-2063 (owner 26 Oct 2026): the heavy backtest and research jobs run in the one
after-close chain, and the night hold still keeps them out of market hours.

Fake clock, fake executor, test calendar (holidays Fri 2 Oct and Tue 20 Oct 2026). Covers: the hold from the fetch
blackout and the pre-open guard, a heavy job inside the hold (deferred, never executed; the next chain runs it), a
morning catch-up stopped at the hold, the expired-token wording, the loop's day hold and the freshness warning. The
retired 01:30 / 02:00 night schedule ({at_ist, for: previous_session}) is refused."""
from __future__ import annotations

from datetime import date, datetime, timedelta, time, timezone
from pathlib import Path

import pytest

from jobs import loop
from jobs.jobs import IST, ConfigError, load_settings, night_hold_reason
from jobs.loop import LoopState, due_actions
from jobs.runner import DEFERRED, FAILED, SUCCESS
from jobs.tests.test_batch_scheduler import CALENDAR, Exec, at, job, runner, settings_for

CORE = Path(__file__).resolve().parents[2]
BLACKOUT = {"start": "08:45", "end": "15:45"}
THU, FRI, SAT, SUN, MON, TUE, WED = (date(2026, 10, d) for d in (15, 16, 17, 18, 19, 20, 21))


def is_trading(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in CALENDAR["holidays"]


def night(name="fetch", **kw):
    return job(name, f"mod.{name}", schedule={"after_close_minutes": 30, "hold": "night"}, catch_up="latest", **kw)


def night_settings(tmp_path, jobs=None):
    return settings_for(tmp_path, jobs or [night()], night_blackout_ist=BLACKOUT)


def test_the_retired_night_schedule_and_an_unknown_hold_are_refused(tmp_path):
    with pytest.raises(ConfigError):
        settings_for(tmp_path, [job(schedule={"at_ist": "01:30", "for": "previous_session"})])
    with pytest.raises(ConfigError):
        settings_for(tmp_path, [job(schedule={"after_close_minutes": 30, "hold": "day"})])


def test_a_night_hold_job_is_due_at_the_chain_start_of_its_own_session(tmp_path):
    s = night_settings(tmp_path)
    fetch = s.jobs[0]
    assert fetch.night_hold and fetch.due_at(THU, s.close_on(THU)) == datetime(2026, 10, 15, 16, 0, tzinfo=IST)


def test_the_hold_comes_from_the_fetch_blackout_in_backtest_yaml(tmp_path):
    s = settings_for(tmp_path, [night()])          # no explicit window: config/backtest.yaml fetch.blackout_ist
    import yaml
    fetch = yaml.safe_load((CORE / "config" / "backtest.yaml").read_text(encoding="utf-8"))["fetch"]
    assert (s.night_blackout_start, s.night_blackout_end) == (fetch["blackout_ist"]["start"], fetch["blackout_ist"]["end"])
    assert "blackout_weekdays" not in fetch        # G8 #5: the trading-day answer decides the day, no weekday list
    assert s.blackout_on(FRI) == (time(8, 45), time(15, 45))


def test_the_pre_open_guard_also_holds_when_the_blackout_starts_later(tmp_path):
    s = settings_for(tmp_path, [night()], night_blackout_ist={"start": "09:00", "end": "15:45"},
                     night_hold_before_open_minutes=30)
    assert night_hold_reason(s, at(FRI, "08:44"), is_trading) is None
    assert "before the 09:15 IST open" in night_hold_reason(s, at(FRI, "08:45"), is_trading)
    assert night_hold_reason(s, at(SAT, "08:50"), is_trading) is None          # no open on a Saturday


def test_a_night_hold_job_inside_the_hold_is_deferred_and_the_next_chain_runs_it(tmp_path):
    s = night_settings(tmp_path)
    ex = Exec()
    _, outcomes, _ = runner(s, ex, at(FRI, "10:00")).run()                  # Thursday's chain missed (machine off)
    assert ex.calls == [] and [(o.session, o.status) for o in outcomes] == [("2026-10-15", DEFERRED)]
    assert "next after-close chain" in outcomes[0].reason
    _, outcomes, _ = runner(s, ex, at(FRI, "16:00")).run()                  # Friday's chain: the newest session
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


# ── the real schedule ─────────────────────────────────────────────────────────────────────────────────────────

def real():
    return load_settings(CORE / "config" / "batches.yaml")


def test_the_loop_hold_start_matches_the_runner_rule():
    s = real()
    start = datetime.combine(FRI, s.blackout_on(FRI)[0], IST)
    guard = s.opens_on(FRI) - timedelta(minutes=s.night_hold_before_open_minutes)
    assert loop.SCHEDULE.on(FRI).day_hold_start == min(start, guard).time()


# ── the loop ──────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("start,first_batch", [("03:00", "03:05"), ("07:00", "07:05"), ("08:39", "08:44")])
def test_a_morning_start_before_the_hold_catches_up_after_the_delay(start, first_batch):
    state = LoopState()
    h, m = map(int, start.split(":"))
    fired = None
    for minute in range(h * 60 + m, 16 * 60 + 1):
        if "batch" in due_actions(at(FRI, f"{minute // 60:02d}:{minute % 60:02d}"), state):
            fired = f"{minute // 60:02d}:{minute % 60:02d}"
            break
    assert fired == first_batch


def test_a_start_inside_the_hold_waits_for_the_after_close_chain():
    state = LoopState()
    fired = [f"{m // 60:02d}:{m % 60:02d}" for m in range(8 * 60 + 41, 23 * 60 + 59)
             if "batch" in due_actions(at(FRI, f"{m // 60:02d}:{m % 60:02d}"), state)]
    assert fired == ["16:00"]                                                # T-2063: one pass, no night passes


def test_a_due_retry_inside_the_hold_waits_for_the_chain_and_a_restart_does_not_repeat_it(tmp_path):
    """Owner brief 10 Nov 2026: the market-day hold still holds a back-off retry (in session the 16:00 chain runs the
    job); the retry is then handled once, also across a jobs-container restart (loop-memory.json)."""
    from jobs.eligibility import RetryWake
    wake = RetryWake(at(FRI, "09:00"), "fetch", "2026-10-15")
    state = LoopState()
    fired = [f"{m // 60:02d}:{m % 60:02d}" for m in range(8 * 60 + 41, 18 * 60)
             if "batch" in due_actions(at(FRI, f"{m // 60:02d}:{m % 60:02d}"), state, wake)]
    assert fired == ["16:00"]
    assert state.batch_cause.startswith("slot 16:00; startup; retry fetch@2026-10-15")   # the held start-up pass too
    path = loop.memory_path(tmp_path / "state.json")
    loop.save_memory(path, state, at(FRI, "16:00"))
    again = LoopState()
    loop.load_memory(path, again)
    assert [m for m in range(17 * 60, 17 * 60 + 4)
            if "batch" in due_actions(at(FRI, f"{m // 60:02d}:{m % 60:02d}"), again, wake)] == []


# ── freshness warning ─────────────────────────────────────────────────────────────────────────────────────────

def run_row(covered: date) -> dict:
    """A COMPLETE gate run finished at 18:30 IST on ``covered`` (the after-close chain; covers ``covered``)."""
    done = datetime.combine(covered, time(18, 30), IST).astimezone(timezone.utc)
    return {"run_id": "r1", "status": "COMPLETE", "finished_at": done.isoformat(), "as_of": None,
            "started_at": done.isoformat()}


def freshness(now, covered, state=None, latest_any=None):
    from ideas import backtest_freshness as bf
    from jobs.scheduler_view import view_of
    view = view_of(real(), now.astimezone(IST).date(), is_trading_day=is_trading)   # T-3004: what the loop writes
    return bf.assess(now=now, expected=bf.expected_session(view, now), latest_complete=run_row(covered),
                     latest_any=latest_any, state=state or {})


def test_results_of_the_last_chain_are_current():
    v = freshness(at(FRI, "10:00"), THU)
    assert v["state"] == "CURRENT" and not v["stale"] and v["expected_session"] == "2026-10-15"


def test_until_the_next_morning_hold_the_previous_results_are_still_current():
    # T-2063: Thursday's chain must be done by the next market-day hold (Fri 08:45), not at a fixed night time
    v = freshness(at(THU, "22:00"), date(2026, 10, 14))
    assert v["state"] == "CURRENT" and v["expected_session"] == "2026-10-14"
    assert freshness(at(FRI, "08:44"), date(2026, 10, 14))["expected_session"] == "2026-10-14"
    assert freshness(at(FRI, "08:45"), date(2026, 10, 14))["state"] == "STALE"


def test_old_results_in_the_morning_get_the_plain_warning():
    state = {"jobs": {"backtest_run": {"2026-10-16": {"status": "DEFERRED", "reason": "heavy job not started"}}}}
    v = freshness(at(MON, "09:00"), THU, state)
    assert v["state"] == "STALE" and v["stale"] and v["expected_session"] == "2026-10-16"
    assert v["message"].startswith("Backtest results are from Thu 15 Oct 2026; the after-close run did not finish")
    assert "backtest_run DEFERRED (heavy job not started)" in v["message"]
    v = freshness(at(MON, "09:00"), THU)
    assert "no night job ran for Fri 16 Oct 2026 yet" in v["message"]


def test_no_gate_cache_is_never_shown_as_current():
    from ideas import backtest_freshness as bf
    v = bf.assess(now=at(FRI, "10:00"), expected=THU, latest_complete=None, latest_any=None,
                  cache_error="no gate cache at /x")
    assert v["state"] == "UNAVAILABLE" and v["stale"] and "not current" in v["message"]


def test_the_operations_page_lists_the_stale_results_as_a_warning():
    from ideas.batch_health import build_snapshot
    from jobs.scheduler_view import view_of
    stale = freshness(at(MON, "09:00"), THU)
    snap = build_snapshot(settings=view_of(real(), MON, is_trading_day=is_trading), state={"jobs": {}}, events_config={}, source_status=[],
                          ban_loaded=lambda d: True, is_trading_day=is_trading, today=MON,
                          observed_at=at(MON, "09:00"), backtest_results=stale)
    alert = next(a for a in snap["alerts"] if a["kind"] == "BACKTEST_RESULTS_STALE")
    assert alert["severity"] == "WARNING" and alert["message"] == stale["message"]
    assert snap["backtest_results"]["state"] == "STALE"
    fresh = build_snapshot(settings=view_of(real(), FRI, is_trading_day=is_trading), state={"jobs": {}}, events_config={}, source_status=[],
                           ban_loaded=lambda d: True, is_trading_day=is_trading, today=FRI,
                           observed_at=at(FRI, "10:00"), backtest_results=freshness(at(FRI, "10:00"), THU))
    assert not [a for a in fresh["alerts"] if a["kind"] == "BACKTEST_RESULTS_STALE"]


def test_the_desk_day_policy_carries_the_freshness_verdict(monkeypatch):
    from ideas import backtest_freshness, desk_day
    monkeypatch.setattr(backtest_freshness, "current_cached", lambda now=None: {"state": "STALE", "stale": True,
                                                                                 "message": "m"})
    body = desk_day.build_policy(None, at(MON, "09:00"))
    assert body["backtest_results"] == {"state": "STALE", "stale": True, "message": "m"}
