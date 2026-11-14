"""T-3568 (live 14 Nov 2026 08:09-08:11): near_atm_band for 5 sessions failed with exit 77 (LOGIN_NEEDED) and reached
3 attempts each just before the owner's Kite login, then needed manual reruns: the login file's change woke one pass
while the start-up pass was still running (the wake was spent), and before market-data had verified the token.

Now a LOGIN_NEEDED record is held while the Kite session is not verified (not run, no attempt counted), an exit 77
counts no attempt, and the loop starts a pass once market-data says the session is verified, never spending that wake
while a batch pass still runs. Fake clock, fake executor, a login flip, httpx mock transport; no Kite, no Docker."""
from __future__ import annotations

import json
from datetime import date, timedelta

import httpx

from jobs import loop, retry_policy
from jobs.runner import FAILED, SUCCESS
from jobs.tests.test_batch_scheduler import Exec, at, job, runner, settings_for
from backtest.kite_session import EXIT_KITE_SESSION

BLACKOUT = {"start": "08:45", "end": "15:45"}
FRI, SAT = date(2026, 10, 16), date(2026, 10, 17)
DEAD = (EXIT_KITE_SESSION, f"exit code {EXIT_KITE_SESSION}")


def night_settings(tmp_path):
    fetch = job("fetch", "mod.fetch", schedule={"after_close_minutes": 30, "hold": "night"}, catch_up="latest",
                kite_heavy=True)
    return settings_for(tmp_path, [fetch], night_blackout_ist=BLACKOUT)


def record(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())["jobs"]["fetch"][FRI.isoformat()]


def test_a_dead_login_counts_no_attempt(tmp_path):
    _, outcomes, _ = runner(night_settings(tmp_path), Exec([DEAD]), at(SAT, "01:30")).run()
    assert outcomes[0].failure_class == retry_policy.LOGIN_NEEDED and outcomes[0].attempts == 0   # old: 1


def test_held_while_not_verified_then_runs_after_the_login_flip(tmp_path):
    s = night_settings(tmp_path)
    ex = Exec([DEAD, (0, None)])
    runner(s, ex, at(SAT, "01:30")).run()
    verified = {"now": False}
    for now in (at(SAT, "01:45"), at(SAT, "02:45"), at(SAT, "07:59")):    # passes before the login: held, not run
        _, outcomes, _ = runner(s, ex, now, login_probe=lambda: verified["now"]).run()
        o = outcomes[0]
        assert o.status == FAILED and o.failure_class == retry_policy.LOGIN_NEEDED and o.attempts == 0
        assert "waits for the Kite login" in o.retry_status and o.retry_until and not o.stopped
    assert len(ex.calls) == 1                                               # old: run (and failed) at every pass
    assert record(tmp_path)["retry_until"]                                   # still a login-waiting record
    verified["now"] = True                                                   # the owner logged in, market-data verified
    _, outcomes, _ = runner(s, ex, at(SAT, "08:12"), login_probe=lambda: verified["now"]).run()
    assert len(ex.calls) == 2 and outcomes[0].status == SUCCESS


def test_market_data_unreadable_lets_the_job_decide(tmp_path):
    s = night_settings(tmp_path)
    ex = Exec([DEAD, DEAD])
    runner(s, ex, at(SAT, "01:30")).run()
    runner(s, ex, at(SAT, "01:45"), login_probe=lambda: None).run()
    assert len(ex.calls) == 2 and record(tmp_path)["attempts"] == 0


def waiting_loop():
    st = loop.LoopState(started_at=at(SAT, "00:10"), batch_on_start_done=True)
    st.batch_slots_done.update((SAT, slot) for slot in loop.SCHEDULE.on(SAT).batch_slots)
    return st


def test_a_verified_login_wakes_one_pass_but_not_while_a_pass_runs():
    st = waiting_loop()
    assert "batch" not in loop.due_actions(at(SAT, "08:10"), st, login_ready=False)
    # the start-up pass is still running when the login is verified: the wake is kept (old: spent)
    assert "batch" not in loop.due_actions(at(SAT, "08:11"), st, login_ready=True, batch_running=True)
    assert "batch" in loop.due_actions(at(SAT, "08:40"), st, login_ready=True)
    assert st.batch_cause == "login"
    assert "batch" not in loop.due_actions(at(SAT, "08:41"), st, login_ready=True)
    assert "batch" in loop.due_actions(at(SAT, "08:40") + timedelta(minutes=loop.LOGIN_WAKE_MINUTES), st,
                                       login_ready=True)


def health(state=None, code=200):
    def handle(request):
        assert request.url.path == "/health"
        return httpx.Response(code, json={"kite_token_state": state} if state else {})
    return httpx.MockTransport(handle)


def test_login_verified_reads_market_datas_kite_state():
    assert retry_policy.login_verified(transport=health("VALID")) is True
    for state in ("EXPIRED", "UNVERIFIED", "NOT_LOGGED_IN", "UNREACHABLE"):
        assert retry_policy.login_verified(transport=health(state)) is False
    assert retry_policy.login_verified(transport=health(None)) is None
    assert retry_policy.login_verified(transport=health("VALID", code=503)) is None

    def down(request):
        raise httpx.ConnectError("refused")
    assert retry_policy.login_verified(transport=httpx.MockTransport(down)) is None
