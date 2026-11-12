"""T-3360: the options lane's afternoon-entry cut-off is a pre-registered forward test, never a split chosen on the days
that suggested it. Old code: no such test existed; the 12:00 split of the 12 Nov replay was the only reading, in-sample.
Fixed data, no clock, no network."""
from __future__ import annotations

from datetime import date

import pytest

import shared.session
from backtest.tools import lane_entry_cutoff_study as study

PREREG = study.load_prereg()


def _sessions(first: date, n: int) -> list[date]:
    out, day = [], first
    while len(out) < n:
        if shared.session.load().is_trading_day(day):
            out.append(day)
        day = shared.session.next_session(day)
    return out


def _row(day: date, hhmm: str, net: float) -> dict:
    return {"session": day.isoformat(), "fired_at": f"{day.isoformat()}T{hhmm}:05+05:30", "stress": {"net": net}}


def test_the_preregistration_fixes_the_cutoff_and_the_forward_window():
    assert PREREG["cutoff_minutes"] == 195 and PREREG["first_forward"] == date(2026, 11, 13)
    assert PREREG["min_sessions"] == 10 and PREREG["min_alerts"] == 20 and PREREG["min_t"] == 2.0


def test_the_clock_is_minutes_after_the_sessions_own_open():
    day = date(2026, 11, 13)
    assert study.minutes_after_open(f"{day}T12:29:59+05:30") == 194
    assert study.minutes_after_open(f"{day}T12:30:00+05:30") == 195
    got = study.split([_row(day, "12:29", 10.0), _row(day, "12:30", -5.0)], 195)
    assert got["before"]["alerts"] == 1 and got["after"]["alerts"] == 1 and got["after"]["net"] == -5.0


def test_too_few_forward_sessions_is_insufficient_never_a_pass():
    days = _sessions(PREREG["first_forward"], 5)
    rows = [_row(d, "10:00", 500.0) for d in days for _ in range(5)] + [_row(d, "13:00", -500.0) for d in days for _ in range(5)]
    got = study.verdict(rows, PREREG)
    assert got["state"] == study.INSUFFICIENT and any("forward sessions" in w for w in got["why"])


def _forward(after_net) -> list[dict]:
    rows = []
    for i, d in enumerate(_sessions(PREREG["first_forward"], 12)):
        rows += [_row(d, "10:00", 400.0 + 30 * (i % 3)), _row(d, "11:00", 350.0 - 20 * (i % 2))]
        rows += [_row(d, "13:00", after_net + 25 * (i % 3)), _row(d, "14:00", after_net - 15 * (i % 2))]
    return rows


def test_a_losing_afternoon_on_new_sessions_passes_and_a_winning_one_fails():
    assert study.verdict(_forward(-300.0), PREREG)["state"] == study.PASS
    got = study.verdict(_forward(+50.0), PREREG)
    assert got["state"] == study.FAIL and not got["checks"]["afternoon mean below zero"]


def test_development_days_never_enter_the_verdict():
    """The 19 replayed days formed the idea: rows before the first forward session are dropped whatever is passed."""
    old = [_row(d, "13:00", -9999.0) for d in _sessions(date(2026, 10, 15), 19) for _ in range(3)]
    got = study.verdict(old + _forward(+50.0), PREREG)
    assert got["state"] == study.FAIL and got["forward_sessions"] == 12


@pytest.mark.parametrize("row,expected", [({"stress_net": -12.5}, -12.5), ({"stress": {"net": 7}}, 7.0),
                                          ({"stress": {"net": None}}, None)])
def test_a_replay_row_and_a_scorecard_row_read_the_same(row, expected):
    assert study.stress_net(row) == expected
