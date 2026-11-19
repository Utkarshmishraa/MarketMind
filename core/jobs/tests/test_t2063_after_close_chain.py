"""T-2063 (owner 26 Oct 2026): ONE after-close chain. The evening jobs, then the heavy jobs that used to wait for
01:30 / 02:00, straight after them in one pass, each starting when the previous one ends under its own timeout; a
failed job is recorded and the chain goes on; a step that truly needs a later time (the day candles' finality) waits
for it inside the chain; a non-trading day has no chain; the last job writes one summary with "the machine can close
at ~HH:MM" from measured run times. Fixed clocks and fake executors; the real config/batches.yaml where it is the
subject. Fails on the old schedule: the night jobs were due at 01:30 / 02:00 the next morning ({for: previous_session}),
the loop had 16:20 / 16:45 / 20:00 / night passes, no job waited inside a pass and no chain summary existed."""
from __future__ import annotations

import dataclasses
import json
from datetime import date, datetime, time, timedelta, timezone

import shared.session
from jobs import chain, loop
from jobs.jobs import IST, NOT_BEFORE_DAY_BARS, load_settings, not_before_at
from jobs.runner import DEFERRED, FAILED, SUCCESS, Runner
from jobs.tests.test_batch_scheduler import CALENDAR, Exec, at, job, runner, settings_for

FRI, SAT, MON, TUE = date(2026, 10, 16), date(2026, 10, 17), date(2026, 10, 19), date(2026, 10, 20)  # Tue: test holiday
MUHURAT = date(2026, 11, 8)                     # Sun, served special session (F&O 14:20-15:40, post-close to 16:00)
NIGHT_HOLD = {"backtest_fetch", "backtest_run", "backtest_certify", "backtest_verdicts", "edge_table", "forward_paper_trial",
              "test_day_run", "user_strategies_replay", "lab_strategies_replay", "fo_eod_load", "research_rules", "research_loop",
              "lane_challenger",
              "session_backfill", "fundamentals_refresh"}   # company research: web fetches, never in the market-day hold
DAY_BARS = {"vix_history", "gift_nifty_score", "replay_universe", "tomorrow_watchlist", "evening_stream_list", "session_backfill",
            "holding_review", "jump_risk"}   # T-3801: measures the session's final day bars; T-3427: each holding's trend / zones read the session's final day bar and tonight's watchlist; T-2771: ranks the session's stored day bars; T-2908: the GIFT score reads NIFTY's final day bar


def real(tmp_path=None):
    s = load_settings()
    return dataclasses.replace(s, state_file=tmp_path / "state.json", recovery_sessions=1) if tmp_path else s


class Clock:
    """A fake clock that each job and each wait moves on."""
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def chain_runner(settings, executor, clock: Clock, events: list | None = None):
    return Runner(settings, executor=executor, module_check=lambda m: (True, None), sleep=clock.sleep, clock=clock,
                  emit=(lambda e, **f: events.append((e, f))) if events is not None else (lambda e, **f: None))


# ── the real chain (config/batches.yaml) ──────────────────────────────────────────────────────────────────────

def test_every_job_is_due_at_the_chain_start_and_the_night_jobs_have_no_fixed_time():
    s = real()
    start = datetime.combine(FRI, time(16, 0), IST)                        # close + 30 min (CM_NONCAS.close 15:30)
    assert {j.name: j.due_at(FRI, s.close_on(FRI)) for j in s.jobs} == {j.name: start for j in s.jobs}
    assert all(j.at_ist is None for j in s.jobs)                           # old: backtest_fetch at 01:30 next morning
    assert {j.name for j in s.jobs if j.night_hold} == NIGHT_HOLD
    assert {j.name for j in s.jobs if j.not_before} == DAY_BARS
    assert all(j.not_before == NOT_BEFORE_DAY_BARS for j in s.jobs if j.not_before)
    assert loop.SCHEDULE.batch_slots == ("CM_NONCAS.close+30m",)          # one pass: the chain (old: 4 + night slots)


def test_the_chain_order_runs_evidence_first_then_the_heavy_jobs_then_the_summary():
    names = [j.name for j in real().jobs]
    first_heavy = min(names.index(n) for n in NIGHT_HOLD)
    assert max(names.index(n) for n in ("scoreboard", "paper_ledger", "kite_archive", "budget_report")) < first_heavy
    assert names.index("minute_history") < names.index("live_reconcile") < names.index("settle_reconcile")
    assert names.index("replay_universe") < names.index("kite_archive")      # the archive includes the universe
    assert names.index("backtest_fetch") < names.index("backtest_run") < names.index("backtest_certify")
    # owner 7 Nov: the automatic backfill spends its own reads after the last Kite-heavy step, before the coverage record reads the files
    assert names.index("backtest_fetch") < names.index("session_backfill") < names.index("data_coverage")
    assert names.index("backtest_run") < names.index("backtest_stale_rebuild")   # the run rebuilds; the check is then a no-op
    assert names[-1] == chain.SUMMARY_JOB
    # T-3606: the NSE F&O fetch is the last job before the summary (the rest never waits on NSE); the load reads the inbox before research
    assert names[-2] == "fo_bhavcopy_fetch" and names.index("fo_eod_load") < names.index("research_rules")


def test_one_pass_runs_the_whole_real_chain_in_order_each_job_after_the_one_before(tmp_path):
    s = real(tmp_path)
    clock = Clock(datetime.combine(FRI, time(16, 0), IST))
    order = []

    def executor(job_, argv, timeout):
        order.append((job_.name, f"{clock.now:%H:%M}"))
        clock.now += timedelta(minutes=60 if job_.name == "backtest_fetch" else 20 if job_.name == "backtest_run" else 1)
        return 0, None
    code, outcomes, _ = chain_runner(s, executor, clock).run()
    assert [name for name, _ in order] == [j.name for j in s.jobs]           # every job, in the listed order, one pass
    started = dict(order)
    assert started["replay_catalogue"] == "16:00"
    assert started["vix_history"] >= "16:05"                                 # the day-bar jobs never before 16:05
    assert started["backtest_run"] > started["backtest_fetch"] and started["backtest_certify"] > started["backtest_run"]
    assert started["backtest_fetch"] < "18:00"                               # old: 01:30 the next morning
    assert all(o.session == FRI.isoformat() for o in outcomes)


def test_a_failed_job_is_recorded_and_the_chain_goes_on(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("b", max_retries=0), job("c"), job(chain.SUMMARY_JOB, "jobs.chain")])
    clock = Clock(at(FRI, "16:00"))
    ex = Exec([(0, None), (1, "exit code 1"), (0, None), (0, None)])
    code, outcomes, _ = chain_runner(s, ex, clock).run()
    assert [(o.job, o.status) for o in outcomes] == [("a", SUCCESS), ("b", FAILED), ("c", SUCCESS),
                                                     (chain.SUMMARY_JOB, SUCCESS)]
    assert [name for name, _ in ex.calls] == ["a", "b", "c", chain.SUMMARY_JOB]


def test_a_kept_later_step_waits_inside_the_chain_and_the_jobs_after_it_wait_too(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("tail", not_before=NOT_BEFORE_DAY_BARS), job("b")])
    clock = Clock(at(FRI, "16:00"))
    starts, events = {}, []

    def executor(job_, argv, timeout):
        starts[job_.name] = f"{clock.now:%H:%M:%S}"
        clock.now += timedelta(minutes=2)
        return 0, None
    chain_runner(s, executor, clock, events).run()
    # day bars of Fri 16 Oct: CM post-close end 16:00 + BAR_SETTLE_SECONDS (300 s) = 16:05 (shared.session)
    assert starts == {"a": "16:00:00", "tail": "16:05:00", "b": "16:07:00"}
    wait = next(f for e, f in events if e == "batch_chain_wait")
    assert wait["job"] == "tail" and wait["until"] == datetime(2026, 10, 16, 16, 5, tzinfo=IST).isoformat()


class EarlyClock(Clock):
    """T-2098: the live sleep ended 12 ms before the wall clock reached 16:05:00 (prod chain 27 and 28 Oct)."""
    def sleep(self, seconds: float) -> None:
        self.now += timedelta(seconds=max(0.0, seconds - 0.012)) if seconds > 0.012 else timedelta(seconds=seconds)


def test_a_16_00_chain_waits_for_the_16_05_day_bars_and_runs_the_step_even_when_the_sleep_wakes_early(tmp_path):
    # Old code: one sleep of the gap, then a strict re-check at 16:04:59.988 -> DEFERRED "a later pass runs it", and
    # the night rest stopped the stack before any later pass (the retired backtest_tail never ran on 27 / 28 Oct).
    s = settings_for(tmp_path, [job("a"), job("tail", not_before=NOT_BEFORE_DAY_BARS), job("b")])
    clock = EarlyClock(at(FRI, "16:00"))
    starts = {}

    def executor(job_, argv, timeout):
        starts[job_.name] = clock.now
        clock.now += timedelta(minutes=2)
        return 0, None
    _, outcomes, _ = chain_runner(s, executor, clock).run()
    assert [(o.job, o.status) for o in outcomes] == [("a", SUCCESS), ("tail", SUCCESS), ("b", SUCCESS)]
    final = datetime(2026, 10, 16, 16, 5, tzinfo=IST)
    assert starts["tail"] >= final and starts["b"] > starts["tail"]            # never early; the order is kept


def test_a_wait_longer_than_the_limit_is_deferred_and_the_chain_still_ends(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("late", not_before="20:00"), job("b")], chain_wait_max_minutes=60)
    clock = Clock(at(FRI, "16:00"))
    ex = Exec()
    _, outcomes, _ = chain_runner(s, ex, clock).run()
    assert [(o.job, o.status) for o in outcomes] == [("a", SUCCESS), ("late", DEFERRED), ("b", SUCCESS)]
    assert "waits until 16 Oct 20:00 IST" in outcomes[1].reason and [n for n, _ in ex.calls] == ["a", "b"]
    _, outcomes, _ = chain_runner(s, ex, Clock(at(FRI, "20:00"))).run()      # a later pass (retry / on-start) runs it
    assert [(o.job, o.status) for o in outcomes] == [("late", SUCCESS)]


def test_the_day_bar_wait_is_read_from_the_session_schedule_muhurat_included():
    s = real()
    tail = next(j for j in s.jobs if j.name == "vix_history")
    assert not_before_at(s, tail, FRI)[0] == datetime(2026, 10, 16, 16, 5, tzinfo=IST)
    final = shared.session.bars_final_at(datetime.combine(MUHURAT, s.live_end_on(MUHURAT), IST), day_bars=True)
    assert final is not None and not_before_at(s, tail, MUHURAT)[0] == final
    assert s.close_on(MUHURAT) == shared.session.resolve_time("CM_NONCAS.close", MUHURAT)


def test_a_non_trading_day_has_no_chain(tmp_path):
    s = settings_for(tmp_path, [job("a", catch_up="latest")])
    ex = Exec()
    for day, runs in ((FRI, 1), (SAT, 0), (MON, 1), (TUE, 0)):                # weekend; Tue 20 Oct test holiday
        _, outcomes, _ = runner(s, ex, at(day, "16:00")).run()
        assert [o.session for o in outcomes] == ([day.isoformat()] if runs else []), day
    assert ex.calls == [("a", ()), ("a", ())]
    holiday = date(2026, 11, 10)                                              # an NSE holiday (config calendar)
    state = loop.LoopState(started_at=at(holiday, "09:00"), batch_on_start_done=True)
    assert "batch" not in loop.due_actions(at(holiday, "16:00"), state)


def test_muhurat_has_its_chain_after_its_own_close():
    s = real()
    start = min(j.due_at(MUHURAT, s.close_on(MUHURAT)) for j in s.jobs)
    assert chain.chain_start(s, MUHURAT) == start
    day = loop.SCHEDULE.on(MUHURAT)
    assert day.batch_slots == (start.time(),) and loop.session_day(MUHURAT)


# ── the chain summary ─────────────────────────────────────────────────────────────────────────────────────────

def _rec(status, start, minutes):
    a = datetime.combine(start[0], time(*start[1]), IST)
    return {"status": status, "started_at": a.isoformat(), "finished_at": (a + timedelta(minutes=minutes)).isoformat(),
            "reason": None if status == SUCCESS else "exit code 1"}


def test_the_summary_checks_every_job_and_says_when_the_machine_can_close(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("tail", not_before=NOT_BEFORE_DAY_BARS), job("fetch"),
                                job(chain.SUMMARY_JOB, "jobs.chain")])
    days = [date(2026, 10, d) for d in (12, 13, 14, 15)]
    state = {"jobs": {
        "a": {d.isoformat(): _rec(SUCCESS, (d, (16, 0)), 2) for d in days},
        "tail": {d.isoformat(): _rec(SUCCESS, (d, (16, 5)), m) for d, m in zip(days, (10, 20, 30, 20))},
        "fetch": {d.isoformat(): _rec(SUCCESS, (d, (16, 30)), m) for d, m in zip(days, (60, 70, 90, 70))},
    }}
    state["jobs"]["a"][FRI.isoformat()] = _rec(SUCCESS, (FRI, (16, 0)), 2)
    state["jobs"]["tail"][FRI.isoformat()] = _rec(FAILED, (FRI, (16, 5)), 1)
    state["jobs"]["fetch"][FRI.isoformat()] = _rec(SUCCESS, (FRI, (16, 6)), 75)
    summary = chain.summarize(s, state, FRI, at(FRI, "17:22"))
    assert summary["done"] and summary["verdict"] == "FAILED" and summary["failed"] == ["tail"]
    assert summary["counts"] == {"ok": 2, "failed": 1, "waiting": 0, "not_run": 0}
    close = summary["machine_can_close_at"]
    # typical: 16:00 + 2 (a) -> wait for 16:05 -> + median(10,20,30,20,1)=20 -> + median(60,70,90,70,75)=70 = 17:35
    assert close["typical"] == datetime(2026, 10, 16, 17, 35, tzinfo=IST).isoformat()
    # worst: 16:00 + 2 -> 16:05 + 30 + 90 = 18:05
    assert close["worst"] == datetime(2026, 10, 16, 18, 5, tzinfo=IST).isoformat() and close["sessions_measured"] == 5
    # T-2098: done -> the close line gives the chain's real end (fetch 16:06 + 75 min) and keeps the estimate
    assert summary["close_line"] == ("Machine can close at ~17:21 IST: the chain has ended (estimate ~17:35 IST "
                                     "(typical), ~18:05 at the worst (measured over the last 5 session(s))).")
    assert summary["line"].endswith(summary["close_line"]) and "1 failed (tail)" in summary["line"]
    path = chain.write(s, summary)
    assert json.loads(path.read_text(encoding="utf-8"))["session"] == FRI.isoformat()
    assert chain.read_latest(s)["machine_can_close_at"] == close


def test_a_chain_with_a_job_not_run_yet_is_not_done(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("b"), job(chain.SUMMARY_JOB, "jobs.chain")])
    state = {"jobs": {"a": {FRI.isoformat(): _rec(SUCCESS, (FRI, (16, 0)), 1)}}}
    summary = chain.summarize(s, state, FRI, at(FRI, "16:05"))
    assert not summary["done"] and summary["verdict"] == "INCOMPLETE" and summary["counts"]["not_run"] == 1
    assert chain.read_latest(s) is None                                       # nothing written yet


def test_a_chain_with_a_waiting_or_retrying_job_is_not_done_and_its_close_line_is_the_estimate(tmp_path):
    # T-2098 (prod 27 / 28 Oct): backtest_tail DEFERRED, counts waiting 1, yet done true -> the rest stopped the stack
    s = settings_for(tmp_path, [job("a"), job("tail", not_before=NOT_BEFORE_DAY_BARS), job("run"),
                                job(chain.SUMMARY_JOB, "jobs.chain")])
    state = {"jobs": {"a": {FRI.isoformat(): _rec(SUCCESS, (FRI, (16, 0)), 1)},
                      "tail": {FRI.isoformat(): _rec(DEFERRED, (FRI, (16, 4)), 0)},
                      "run": {FRI.isoformat(): _rec(SUCCESS, (FRI, (16, 5)), 10)}}}
    summary = chain.summarize(s, state, FRI, at(FRI, "16:20"))
    assert not summary["done"] and summary["waiting"] == ["tail"] and summary["verdict"] == "INCOMPLETE"
    assert summary["close_line"].startswith("Machine can close at ~") and "(typical)" in summary["close_line"]
    assert summary["line"].endswith(summary["close_line"])
    state["jobs"]["tail"][FRI.isoformat()] = _rec(SUCCESS, (FRI, (16, 5)), 3)
    state["jobs"]["run"][FRI.isoformat()] = {**_rec(FAILED, (FRI, (16, 8)), 1), "stopped": False,
                                             "next_attempt_at": at(FRI, "16:24").isoformat()}
    summary = chain.summarize(s, state, FRI, at(FRI, "16:20"))
    assert not summary["done"] and summary["retrying"] == ["run"]           # a back-off pass is still to come
    state["jobs"]["run"][FRI.isoformat()].update(stopped=True, next_attempt_at=None)
    summary = chain.summarize(s, state, FRI, at(FRI, "16:20"))
    assert summary["done"] and summary["verdict"] == "FAILED" and summary["retrying"] == []
    assert summary["close_line"].startswith("Machine can close at ~16:09 IST: the chain has ended")


def test_the_real_chain_marks_the_backtest_and_archive_jobs_critical():
    assert {j.name for j in real().jobs if j.critical} == {"insight_archive", "kite_archive", "backtest_fetch",
                                                           "backtest_run"}


def test_a_failed_critical_job_is_listed_and_the_close_line_says_the_machine_stays_up(tmp_path):
    s = settings_for(tmp_path, [job("a"), job("run", critical=True), job(chain.SUMMARY_JOB, "jobs.chain")])
    state = {"jobs": {"a": {FRI.isoformat(): _rec(SUCCESS, (FRI, (16, 0)), 1)},
                      "run": {FRI.isoformat(): {**_rec(FAILED, (FRI, (16, 1)), 1), "stopped": True}}}}
    summary = chain.summarize(s, state, FRI, at(FRI, "16:05"))
    assert summary["done"] and summary["critical"] == ["run"]
    assert summary["critical_not_ok"] == [{"job": "run", "status": FAILED, "reason": "exit code 1"}]
    assert summary["close_line"] == "Machine stays up: run failed (exit code 1)."
    state["jobs"]["run"][FRI.isoformat()] = _rec(SUCCESS, (FRI, (16, 30)), 10)
    assert chain.summarize(s, state, FRI, at(FRI, "16:45"))["critical_not_ok"] == []


def test_a_job_run_again_in_a_later_pass_writes_the_summary_again(tmp_path):
    # T-2098 (prod 26 Oct): backtest_run failed in the chain, the 15-minute back-off pass ran it with SUCCESS, but the
    # summary (SUCCESS, final) still said FAILED, so the night rest would wait for ever / read stale news
    s = settings_for(tmp_path, [job("a"), job("run", critical=True, max_retries=0),
                                job(chain.SUMMARY_JOB, "jobs.chain")])
    clock = Clock(at(FRI, "16:00"))
    results = [(0, None), (1, "exit code 1"), (0, None)]

    def executor(job_, argv, timeout):
        clock.now += timedelta(minutes=1)
        return results.pop(0) if results else (0, None)
    _, first, _ = chain_runner(s, executor, clock).run()
    assert [(o.job, o.status) for o in first] == [("a", SUCCESS), ("run", FAILED), (chain.SUMMARY_JOB, SUCCESS)]
    clock.now = datetime.fromisoformat(first[1].next_attempt_at)               # the back-off pass
    _, second, _ = chain_runner(s, executor, clock).run()
    assert [(o.job, o.status) for o in second] == [("run", SUCCESS), (chain.SUMMARY_JOB, SUCCESS)]
    _, third, _ = chain_runner(s, executor, clock).run()
    assert third == []                                                          # up to date: nothing runs again


def test_the_summary_job_writes_the_file_the_jobs_read_shows(tmp_path, monkeypatch):
    s = settings_for(tmp_path, [job("a"), job(chain.SUMMARY_JOB, "jobs.chain")])
    (tmp_path / "state.json").write_text(json.dumps({"jobs": {"a": {FRI.isoformat(): _rec(SUCCESS, (FRI, (16, 0)), 1)}}}))
    monkeypatch.setattr(chain, "load_settings", lambda: s)
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    assert chain.main(["--session", FRI.isoformat()]) == 0
    latest = chain.read_latest(s)
    assert latest["session"] == FRI.isoformat() and latest["done"] and latest["verdict"] == "OK"
    assert json.loads(result.read_text())["present"] == 1                     # require_output: the runner sees it
    assert datetime.fromisoformat(latest["checked_at"]).tzinfo == timezone.utc
