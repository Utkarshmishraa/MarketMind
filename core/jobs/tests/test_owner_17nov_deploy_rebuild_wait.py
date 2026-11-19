"""Owner 17 Nov 2026 ("Every time we deploy, the backtest is getting triggered, causing the system memory use and pausing
every development work"): on 16-17 Nov three deploys (21:50, 03:40, 06:55) each started an hour-long 12-worker rebuild
at once. Now a deploy only queues it and the jobs loop starts it (jobs.loop.rebuild_plan, batches.yaml loop.stale_rebuild):
after a quiet spell with no new deploy on a small pool, at the morning cut-off with the normal pool, and a request made
after the cut-off on a session day waits for the after-close chain, which clears it. On the old code every one of the
"not yet" cases below started the rebuild at once. Fixed clocks, the real session schedule; no Docker, no Kite."""
from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta, timezone

import pytest
import yaml

from backtest.core import incremental, stale_check
from jobs import loop
from jobs.jobs import CONFIG_PATH, ConfigError, parse_config


@pytest.fixture(autouse=True)
def _rebuild_on_deploy_switch_on(monkeypatch):
    """Owner 19 Nov 2026: batches.yaml ships loop.stale_rebuild.on_deploy false; these tests check the plan that applies
    with the switch ON (the other path: jobs/tests/test_owner_19nov_rebuild_switch.py)."""
    import dataclasses
    monkeypatch.setattr(loop, "SCHEDULE", dataclasses.replace(loop.SCHEDULE, rebuild_on_deploy=True))
    # T-4078 (3): the day hold's window ends come from the environment the deploy passes to a container (deploy/ops.conf
    # FREEZE_START / FREEZE_END). Without them shared.session reads scripts/mm_policy.py beside core, and a copy of core alone
    # has none: the whole trading day then counts as held and the 06:15 start below said "waits for the chain".
    monkeypatch.setenv("MIA_FREEZE_START", "CM_CAS.open-60m")
    monkeypatch.setenv("MIA_FREEZE_END", "FO.close+5m")

IST = loop.IST
SAT = date(2026, 10, 17)            # not a session: the quiet rule alone, no freeze
FRI = date(2026, 10, 16)            # a trading day: cut-off CM_CAS.open-180m = 06:15, chain 16:00


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def quiet_state(day):
    st = loop.LoopState(started_at=at(day, "00:01"), batch_on_start_done=True, aiad_intake_at=at(day, "23:59"))
    st.batch_slots_done.update((day, slot) for slot in loop.SCHEDULE.on(day).batch_slots)
    st.ban_slots_done.update((day, slot) for slot in loop.BAN_SLOTS)
    return st


def starts(now, requested, **kw):
    st = kw.pop("state", None) or quiet_state(now.date())
    return "stale_rebuild" in loop.due_actions(now, st, rebuild_requested_at=requested, **kw), st


def test_the_settings_are_the_lead_defaults():
    assert (loop.SCHEDULE.rebuild_quiet_minutes, loop.SCHEDULE.rebuild_quiet_workers,
            loop.SCHEDULE.rebuild_not_after) == (120, 4, "CM_CAS.open-180m")
    assert loop.SCHEDULE.rebuild_cutoff_on(FRI) == time(6, 15)


def test_a_fresh_request_waits_and_says_when_it_starts():
    started, _ = starts(at(SAT, "01:40"), at(SAT, "01:30"))
    assert not started                                         # old code: started at once
    line = loop.rebuild_plan(at(SAT, "01:40"), at(SAT, "01:30"))[2]
    assert line.startswith("backtest results are from the previous build; the rebuild starts at about 03:30")
    assert "(no deploy for 2 hours)" in line
    friday = loop.rebuild_plan(at(FRI, "01:40"), at(FRI, "01:30"))[2]
    assert friday.endswith("at about 03:30 (no deploy for 2 hours) or at 06:15 at the latest")


def test_a_second_deploy_restarts_the_wait_and_120_minutes_start_a_small_pool():
    first, second = at(SAT, "01:00"), at(SAT, "02:00")
    assert starts(at(SAT, "03:05"), first)[0]                  # 125 min after the first deploy alone ...
    assert not starts(at(SAT, "03:05"), second)[0]             # ... but the newer request replaced it: 65 min
    assert not starts(at(SAT, "03:59"), second)[0]
    started, st = starts(at(SAT, "04:00"), second)
    assert started and st.rebuild_workers == 4


def test_at_the_cut_off_a_younger_request_starts_with_the_normal_pool():
    requested = at(FRI, "05:30")
    assert not starts(at(FRI, "06:10"), requested)[0]          # 40 min old, before the cut-off
    started, st = starts(at(FRI, "06:15"), requested)
    assert started and st.rebuild_workers is None
    assert loop.rebuild_plan(at(FRI, "06:15"), requested)[2].endswith("starts now (the morning cut-off)")


def test_a_request_after_the_cut_off_waits_for_the_after_close_chain():
    requested = at(FRI, "06:55")                               # the 17 Nov case: a deploy after 06:15
    for hhmm in ("07:00", "08:00", "09:10", "15:50", "15:59"):  # never a quiet run beside the morning or the session
        assert not starts(at(FRI, hhmm), requested)[0], hhmm
    assert "after-close chain at about 16:00" in loop.rebuild_plan(at(FRI, "15:50"), requested)[2]
    # 16:00: the chain's batch pass goes, never the loop's rebuild beside it
    st = quiet_state(FRI)
    st.batch_slots_done.clear()
    acts = loop.due_actions(at(FRI, "16:00"), st, rebuild_requested_at=requested)
    assert "batch" in acts and "stale_rebuild" not in acts
    assert not starts(at(FRI, "16:30"), requested, batch_running=True)[0]


def test_the_chains_rebuild_clears_the_request_it_made_current(tmp_path, monkeypatch):
    monkeypatch.setattr(stale_check, "request_root", lambda: tmp_path)
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "CURRENT", "version": "v2", "reason": ""})
    stale_check.request_rebuild(tmp_path, {"version": "v2"})
    assert stale_check.main(["--rebuild"]) == 0
    assert stale_check.rebuild_request(tmp_path) is None       # the loop finds nothing waiting afterwards
    stale_check.request_rebuild(tmp_path, {"version": "v3"})   # a newer deploy's version stays queued
    assert stale_check.main(["--rebuild"]) == 0
    assert stale_check.rebuild_request(tmp_path)["version"] == "v3"
    assert stale_check.main([]) == 0 and stale_check.rebuild_request(tmp_path) is not None   # a plain check clears nothing


def test_the_freeze_one_at_a_time_and_the_busy_lock_retry_still_hold():
    old = at(FRI, "01:00")
    assert not starts(at(FRI, "11:00"), old)[0]                # change freeze
    assert not starts(at(SAT, "05:00"), at(SAT, "01:00"), rebuild_running=True)[0]
    assert not starts(at(SAT, "05:00"), at(SAT, "01:00"), batch_running=True)[0]
    started, st = starts(at(SAT, "05:00"), at(SAT, "01:00"))
    assert started
    assert not starts(at(SAT, "05:01"), at(SAT, "01:00"), state=st)[0]       # busy lock: asked again later
    assert starts(at(SAT, "05:00") + timedelta(minutes=loop.REBUILD_RETRY_MINUTES), at(SAT, "01:00"), state=st)[0]


def test_the_small_pool_reaches_the_rebuild_through_the_jobs_runner(monkeypatch):
    env = loop.rebuild_env(4)
    assert env[incremental.WORKERS_ENV] == "4" and loop.rebuild_env(None) is None
    monkeypatch.setenv(incremental.WORKERS_ENV, env[incremental.WORKERS_ENV])
    off_market = datetime(2026, 10, 17, 20, 0, tzinfo=timezone.utc)
    assert incremental.worker_count({"parallel": {"max_workers": 12}}, now=off_market, cpus=16,
                                    memory_limit_mb=None) == 4
    assert stale_check._workers(["run", "--gate"]) == 4         # the rebuild's own count line says 4 as well


def test_the_waiting_line_is_logged_once_per_plan():
    st = quiet_state(SAT)
    request = {"requested_at": at(SAT, "01:30").isoformat()}
    assert loop.rebuild_said(st, at(SAT, "01:35"), request).startswith("backtest results are from the previous build")
    assert loop.rebuild_said(st, at(SAT, "01:40"), request) is None
    assert loop.rebuild_said(st, at(SAT, "03:30"), request).endswith("starts now (no deploy for a while)")
    assert loop.request_time({"requested_at": "junk"}) is None


@pytest.mark.parametrize("value", [{"on_deploy": True, "quiet_minutes": 120, "quiet_workers": 4, "not_after_ist": "06:15"},
                                   {"on_deploy": True, "quiet_minutes": 120, "quiet_workers": 0, "not_after_ist": "CM_CAS.open-180m"},
                                   {"on_deploy": True, "quiet_minutes": 120, "quiet_workers": 4, "not_after_ist": "CM_CAS.open-10m"},
                                   {"on_deploy": True, "quiet_minutes": 120, "quiet_workers": 4}, None])
def test_an_invalid_rebuild_wait_refuses_startup(value, monkeypatch):
    import jobs.jobs as jobs_module
    thu = datetime(2026, 10, 15, 12, 0, tzinfo=IST)
    monkeypatch.setattr(jobs_module, "datetime", type("Fixed", (datetime,), {"now": classmethod(lambda cls, tz=None: thu)}))
    raw = copy.deepcopy(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))
    if value is None:
        raw["loop"].pop("stale_rebuild")
    else:
        raw["loop"]["stale_rebuild"] = value
    with pytest.raises(ConfigError):
        parse_config(raw)


def test_t4060_the_deploy_reads_the_waiting_line_with_plain_words(monkeypatch, capsys):
    """T-4060 (17 Nov 16:18, 19:30, 19:33 IST): the deploy read this line with `python -c "from jobs import loop; ..."`;
    Windows PowerShell 5.1 dropped the quotes on the way to docker.exe, Python wrote a SyntaxError and a good start
    ended "FAILED (Run-Docker exit 1)". Now it is a subcommand with plain words. Old code: argparse exits 2."""
    from jobs import cli
    seen = []
    monkeypatch.setattr(loop, "rebuild_wait_line", lambda: seen.append(1) or "the rebuild starts at about 03:30")
    assert cli.main(["rebuild-wait"]) == 0
    assert capsys.readouterr().out == "the rebuild starts at about 03:30\n" and seen == [1]   # one line, printed once
    monkeypatch.undo()
    monkeypatch.setattr(loop, "rebuild_waiting", lambda: None)
    assert cli.main(["rebuild-wait"]) == 0 and capsys.readouterr().out == "no backtest rebuild is waiting\n"
