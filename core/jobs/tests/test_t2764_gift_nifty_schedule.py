"""T-2764 (owner 5 Nov 2026: a few fixed reads, not every 5 minutes): the GIFT NIFTY reads at ~15:25 (basis), 21:30
(night), ~08:30 (morning; retried at ~08:45 and ~09:00 only while Kite is not logged in) and ~09:05 (pre-open) on
verified trading days only; a start-up read before the open when the stack starts late. The job client maps
market-data's answers to exit codes. Fixed clocks and a fake transport only."""
from __future__ import annotations

from datetime import date, datetime, time

import httpx
import pytest

from jobs import gift_nifty as job
from jobs import loop
from jobs.jobs import ConfigError, IST, parse_config

WED = date(2026, 11, 4)        # a verified trading day; index close 15:15 in this era (shared.session)
HOLIDAY = date(2026, 11, 10)   # NSE holiday
SUNDAY = date(2026, 11, 1)
UNKNOWN = date(2027, 1, 4)     # no 2027 holiday list


def ist(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


def started(state: loop.LoopState, day: date, minutes: range, start_hh: int, finish_code: int = 0) -> list[str]:
    """Run the loop every minute from start_hh:00 for ``minutes``; each started read finishes at once with ``finish_code``."""
    out = []
    for m in minutes:
        now = ist(day, start_hh + m // 60, m % 60)
        if "gift_nifty" in loop.due_actions(now, state):
            slot = state.gift_running[0]
            out.append(f"{now:%H:%M} {slot}")
            loop.gift_finished(state, finish_code, now)
    return out


def _after_start(day: date, hh: int, mm: int) -> loop.LoopState:
    """A loop that started earlier the same day after the open (no start-up read)."""
    state = loop.LoopState()
    loop.due_actions(ist(day, 10, 0), state)
    return state


def test_the_four_fixed_reads_of_a_trading_day():
    assert loop.SCHEDULE.gift_on(WED) == (("morning", time(8, 30)), ("morning_retry", time(8, 45)),
                                          ("morning_retry", time(9, 0)), ("preopen", time(9, 5)),
                                          ("basis", time(15, 25)), ("night", time(21, 30)))
    state = _after_start(WED, 10, 0)
    assert started(state, WED, range(0, 14 * 60), 10) == ["15:25 basis", "21:30 night"]   # once each, never every 5 min
    morning = loop.LoopState(gift_startup=False)       # a loop running since the night: no start-up read
    assert started(morning, WED, range(0, 4 * 60), 7) == ["08:30 morning", "09:05 preopen"]   # retries not needed


def test_no_read_on_a_day_that_is_not_a_verified_trading_day():
    for day in (HOLIDAY, SUNDAY, UNKNOWN):
        assert started(loop.LoopState(), day, range(0, 24 * 60), 0) == []


def test_kite_not_logged_in_at_0830_is_retried_at_0845_and_0900():
    state = loop.LoopState(gift_startup=False)
    assert started(state, WED, range(0, 3 * 60), 7, finish_code=job.NO_LOGIN) == [
        "08:30 morning", "08:45 morning_retry", "09:00 morning_retry", "09:05 preopen"]
    # logged in by 08:45: the 09:00 retry is not needed
    state = loop.LoopState(gift_startup=False)
    out = []
    for m in range(0, 3 * 60):
        now = ist(WED, 7 + m // 60, m % 60)
        if "gift_nifty" in loop.due_actions(now, state):
            out.append(state.gift_running[0])
            loop.gift_finished(state, job.NO_LOGIN if now.time() < time(8, 45) else 0, now)
    assert out == ["morning", "morning_retry", "preopen"]


def test_a_late_start_takes_one_read_at_once_and_retries_until_kite_is_logged_in():
    state = loop.LoopState()
    assert loop.due_actions(ist(WED, 7, 40), state).count("gift_nifty") == 1   # the stack started at 07:40
    assert state.gift_running[0] == "startup"
    loop.gift_finished(state, job.NO_LOGIN, ist(WED, 7, 40))          # Kite not logged in yet
    assert "gift_nifty" not in loop.due_actions(ist(WED, 7, 42), state)   # tried again after startup_retry_minutes
    assert "gift_nifty" in loop.due_actions(ist(WED, 7, 45), state) and state.gift_running[0] == "startup"
    loop.gift_finished(state, 0, ist(WED, 7, 45))                       # logged in: read (or a read already existed)
    assert state.gift_startup is False
    assert started(state, WED, range(46, 135), 7) == ["08:30 morning", "09:05 preopen"]
    # a start at 08:57 (the morning slots' grace over): the start-up read, then the 09:00 retry while it fails
    late = loop.LoopState()
    assert "gift_nifty" in loop.due_actions(ist(WED, 8, 57), late) and late.gift_running[0] == "startup"
    loop.gift_finished(late, job.NO_LOGIN, ist(WED, 8, 57))
    assert started(late, WED, range(0, 15), 9) == ["09:00 morning_retry", "09:05 preopen"]
    assert late.gift_startup is False                                    # the retry's read ended the start-up read
    # a restart inside a slot's grace still takes that slot (a deploy at 15:27 keeps the basis read)
    restarted = loop.LoopState()
    loop.due_actions(ist(WED, 15, 27), restarted)
    assert restarted.gift_running[0] == "basis"


def test_no_startup_read_after_the_open_or_on_a_holiday():
    assert "gift_nifty" not in loop.due_actions(ist(WED, 9, 20), loop.LoopState())
    assert "gift_nifty" not in loop.due_actions(ist(HOLIDAY, 8, 0), loop.LoopState())
    state = loop.LoopState()                     # a start before the open that never succeeds stops at the open
    loop.due_actions(ist(WED, 9, 12), state)
    loop.gift_finished(state, job.DOWN, ist(WED, 9, 12))
    assert "gift_nifty" not in loop.due_actions(ist(WED, 9, 17), state) and state.gift_startup is False


def test_a_bad_gift_nifty_schedule_refuses_startup():
    from jobs.jobs import load_yaml, CONFIG_PATH
    raw = load_yaml(CONFIG_PATH)
    good = dict(raw["loop"]["gift_nifty"])
    for bad in ({"basis_read_ist": "INDEX.close"},                                     # keys missing
                {**good, "preopen_read_ist": "CM_CAS.open-50m"},                         # before the morning read
                {**good, "night_read_ist": "15:00"}):                                    # night before the basis read
        with pytest.raises(ConfigError, match="gift_nifty"):
            parse_config({**raw, "loop": {**raw["loop"], "gift_nifty": bad}})
    without = {k: v for k, v in raw["loop"].items() if k != "gift_nifty"}
    assert parse_config({**raw, "loop": without}).loop.gift_on(WED) == ()   # not configured: no reads


def _transport(status: int, body: dict | None = None, error: Exception | None = None, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == job.PATH
        if seen is not None:
            seen.append(dict(request.url.params))
        if error is not None:
            raise error
        return httpx.Response(status, json=body or {})
    return httpx.MockTransport(handler)


def test_job_exit_codes_and_slot():
    seen: list = []
    assert job.run(_transport(200, {"status": "RECORDED", "detail": "GIFT NIFTY 25100"}, seen=seen), slot="night") == (
        0, {"status": "RECORDED", "detail": "GIFT NIFTY 25100"})
    assert seen == [{"slot": "night"}]
    assert loop.gift_command("startup")[-2:] == ["--slot", "startup"]
    assert job.run(_transport(200, {"status": "REFUSED", "detail": "token"}))[0] == 0      # logged by market-data
    assert job.run(_transport(200, {"status": "ALREADY_READ", "detail": "x"}))[0] == 0
    assert job.run(_transport(200, {"status": "SKIPPED", "detail": "Kite not logged in"}))[0] == job.NO_LOGIN
    assert job.run(_transport(503, {"detail": "Kite session expired"}))[0] == 1
    assert job.run(_transport(0, error=httpx.ConnectError("refused")))[0] == job.DOWN
