"""T-2764: the GIFT NIFTY recording runs only in its trading-day evening and morning windows, every 5 minutes; never in
session, on a holiday, a weekend or an UNKNOWN day. The job client maps market-data's answers to exit codes.
Fixed clocks and a fake transport only."""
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


@pytest.mark.parametrize("hh,mm,open_", [(6, 29, False), (6, 30, True), (8, 59, True), (9, 14, True), (9, 15, False),
                                          (12, 0, False), (15, 14, False), (15, 15, True), (23, 44, True), (23, 45, False)])
def test_window_follows_the_schedule(hh, mm, open_):
    assert loop.gift_window_open(ist(WED, hh, mm)) is open_


@pytest.mark.parametrize("day", [HOLIDAY, SUNDAY, UNKNOWN])
def test_no_recording_on_a_day_that_is_not_a_verified_trading_day(day):
    assert not loop.gift_window_open(ist(day, 20, 0)) and not loop.gift_window_open(ist(day, 8, 0))


def test_the_loop_starts_it_every_five_minutes_inside_the_window_only():
    state = loop.LoopState()
    started = [m for m in range(0, 30) if "gift_nifty" in loop.due_actions(ist(WED, 20, m), state)]
    assert started == [0, 5, 10, 15, 20, 25]
    assert "gift_nifty" not in loop.due_actions(ist(WED, 11, 0), loop.LoopState())   # in session: never


def test_a_bad_gift_nifty_schedule_refuses_startup():
    from jobs.jobs import load_yaml, CONFIG_PATH
    raw = load_yaml(CONFIG_PATH)
    loop_raw = dict(raw["loop"])
    loop_raw["gift_nifty"] = {"evening_from_ist": "INDEX.close"}
    with pytest.raises(ConfigError, match="gift_nifty"):
        parse_config({**raw, "loop": loop_raw})
    without = {k: v for k, v in raw["loop"].items() if k != "gift_nifty"}
    assert parse_config({**raw, "loop": without}).loop.gift_on(WED) == ()   # not configured: no recording


def _transport(status: int, body: dict | None = None, error: Exception | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == job.PATH
        if error is not None:
            raise error
        return httpx.Response(status, json=body or {})
    return httpx.MockTransport(handler)


def test_job_exit_codes():
    assert job.run(_transport(200, {"status": "RECORDED", "detail": "GIFTNIFTY26NOVFUT 25100"})) == (
        0, {"status": "RECORDED", "detail": "GIFTNIFTY26NOVFUT 25100"})
    assert job.run(_transport(200, {"status": "REFUSED", "detail": "token"}))[0] == 0      # logged by market-data
    assert job.run(_transport(503, {"detail": "Kite session expired"}))[0] == 1
    assert job.run(_transport(0, error=httpx.ConnectError("refused")))[0] == job.DOWN
