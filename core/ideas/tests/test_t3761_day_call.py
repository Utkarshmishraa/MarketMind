"""T-3761 / T-3762 wired: Home's day-type call by the first hour with its record next to the base rate (ideas.day_call, GET
/api/ideas/day-type). Fixed session and clock, SIMULATED bars, a hand-made night table. The old code had the pure slices only: nothing
stored a table, read it, or told the owner a call or "no call"."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import day_call, day_call_router
from shared.contracts import night_results
from shared.contracts.bar import Bar
from shared.session import IST

TODAY = datetime(2026, 11, 20, 9, 15, tzinfo=IST)         # a Friday session; yesterday, Thursday 19 Nov, is the table's last session
KEY = "flat_open|drive_up|wide_open_range"
BODY = {"label": "RESEARCH / UNCALIBRATED: counts on our own recorded index history", "through": "2026-11-19", "through_close": 100.0,
        "typical_range_pct": 1.0, "typical_opening_range_pct": 0.3, "scored_sessions": 900, "scored_from": "2017-01-02", "scored_to": "2024-06-28",
        "scoring_note": "Calls are scored on the development sessions only",
        "call_table": {KEY: {"call": "TREND_UP", "n": 40, "share": 0.6, "base_rate": 0.2, "top": "TREND_UP", "reason": None},
                       "gap_up|drive_up|wide_open_range": {"call": None, "n": 12, "reason": "no call: only 12 earlier days like this (needs 30)"}},
        "record": {"days": 900, "no_call": 700, "by_call": {"TREND_UP": {"calls": 80, "right": 49, "hit_rate": 0.6125, "base_rate": 0.22},
                                                           "RANGE": {"calls": 20, "right": 12, "hit_rate": 0.6, "base_rate": 0.55}}}}


def first_hour(drive=1.0, open_=100.0):
    """Twelve 5-minute bars 09:15-10:10: a 0.5 % opening range, then up by ``drive`` % by 10:15."""
    out, price = [], open_
    for i in range(12):
        end = open_ * (1 + drive / 100.0 * (i + 1) / 12)
        out.append(Bar(TODAY + timedelta(minutes=5 * i), price, max(price, end, open_ * 1.005 if i < 3 else 0), min(price, end), end, 0))
        price = end
    return out


def at(hour, minute, day=20):
    return datetime(2026, 11, day, hour, minute, tzinfo=IST)


def test_after_the_first_hour_a_bucket_with_enough_earlier_days_is_called_with_its_record_beside_the_base_rate():
    card = day_call.card(BODY, first_hour(), at(10, 20))
    assert card["state"] == "CALLED" and card["title"] == "Day type call by 10:15" and card["today"]["call"] == "TREND_UP"
    assert card["today"]["words"].startswith("a trend-up day") and "60% of 40" in card["today"]["words"] and "20% of all days" in card["today"]["words"]
    assert "gapped" not in card["today"]["bucket"] and "opened flat" in card["today"]["bucket"]
    assert [r["line"] for r in card["record"]] == ["trend-up: right 61% of 80 calls; it is 22% of all days",
                                                   "range: right 60% of 20 calls; it is 55% of all days"]
    assert card["sample"]["scored_sessions"] == 900 and card["label"].startswith("RESEARCH / UNCALIBRATED")


def test_before_the_call_time_the_card_waits_and_it_never_calls_early():
    card = day_call.card(BODY, first_hour(), at(10, 5))
    assert card["state"] == "WAITING" and card["today"] is None and "10:15" in card["note"]


def test_at_the_call_minute_it_waits_until_the_last_bar_of_the_first_hour_is_held():
    card = day_call.card(BODY, first_hour()[:11], at(10, 15))              # the 10:10 bar has not reached the held bars yet
    assert card["state"] == "WAITING" and card["today"] is None and "last bar" in card["note"]
    assert day_call.card(BODY, first_hour(), at(10, 15))["state"] == "CALLED"


def test_a_bucket_that_may_not_call_says_no_call_with_the_reason_and_an_unseen_bucket_says_so():
    quiet = first_hour(drive=0.1)
    # a quiet first hour is a different bucket; give the table no row for it
    card = day_call.card(BODY, quiet, at(10, 20))
    assert card["state"] == "NO_CALL" and card["today"]["call"] is None and "no earlier day" in card["today"]["reason"]
    thin = {**BODY, "call_table": {KEY: {"call": None, "n": 12, "reason": "no call: only 12 earlier days like this (needs 30)"}}}
    assert "only 12 earlier days" in day_call.card(thin, first_hour(), at(10, 20))["today"]["reason"]


def test_a_table_not_built_through_yesterday_fails_closed_and_a_missing_table_is_stated():
    stale = {**BODY, "through": "2026-11-17"}
    card = day_call.card(stale, first_hour(), at(10, 20))
    assert card["state"] == "NO_CALL" and "last built through 2026-11-17" in card["today"]["reason"]
    gone = day_call.card(None, [], at(10, 20))
    assert gone["state"] == "UNAVAILABLE" and "not been built" in gone["note"] and gone["record"] == []


def test_off_a_session_the_card_says_there_is_none_but_keeps_the_record():
    card = day_call.card(BODY, [], at(10, 20, day=21))                     # Saturday
    assert card["state"] == "CLOSED" and card["today"] is None and len(card["record"]) == 2


def test_the_read_serves_the_stored_table_and_the_services_bars(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    night_results.write(night_results.DAY_STATE, BODY, tmp_path)
    asked = []

    def bars_of(start):
        asked.append(start)
        return first_hour()
    app = FastAPI()
    app.include_router(day_call_router.build_router(bars_of, lambda: at(10, 20)))
    got = TestClient(app).get("/api/ideas/day-type").json()
    assert got["state"] == "CALLED" and got["today"]["call"] == "TREND_UP"
    assert asked == [at(0, 0)]                                              # the service's bars from the IST day start: nothing else is read
    empty = tmp_path / "empty"
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(empty))
    assert TestClient(app).get("/api/ideas/day-type").json()["state"] == "UNAVAILABLE"
