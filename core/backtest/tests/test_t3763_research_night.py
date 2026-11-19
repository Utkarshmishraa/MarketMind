"""The after-close research steps (backtest.tools.research_night): the time-of-day profile table (T-3763), the day-state call table and its
record (T-3761 / T-3762) and the coverage matrix (T-3721). Hand-counted fixtures on mocked bars, no store, no clock. The old code
had the pure slices only: nothing stored a result for the ideas service to read."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from backtest.tools import research_night as rn
from shared.contracts import night_results
from shared.contracts import time_profile as tp
from shared.contracts.bar import Bar
from shared.session import IST


def weekdays(n, start=date(2026, 5, 4)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bar(day, minute, volume, high, low):
    ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=minute)
    return Bar(ts, low, high, low, high, volume)


def five_minute_series(n, volume_of=lambda k: 1000 + k):
    """n sessions, one bar at bucket 12 (10:15) each, range 0.5 %."""
    return [bar(d, 60, volume_of(k), 100.5, 100.0) for k, d in enumerate(weekdays(n))]


def test_a_profile_keeps_only_buckets_with_enough_sessions_and_survives_the_json_round_trip():
    days = weekdays(30)
    stored = rn.instrument_profile(five_minute_series(30), days[-1] + timedelta(days=1))
    assert stored["sessions"] == 30 and stored["through"] == days[-1].isoformat()
    assert list(stored["windows"]["20"]) == ["12"]                       # one bucket held bars; the 60-session window has 30 only
    assert stored["windows"]["20"]["12"]["sessions"] == 20
    assert rn.instrument_profile(five_minute_series(10), days[-1]) is None   # below tp.MIN_SESSIONS: nothing stored, not zeros
    prof = tp.revive(json.loads(json.dumps(stored)))                     # what the ideas service reads back
    flags = tp.unusual(prof, 12, {"volume": 9e9, "range_pct": 0.5}, "watch", 20)
    assert [f["flag"] for f in flags] == ["VOLUME_UNUSUAL"]              # a huge volume; the usual range is not flagged
    assert tp.unusual(prof, 13, {"volume": 9e9, "range_pct": 9.0}, "watch", 20)[0]["state"] == tp.NOT_ENOUGH


def test_the_profile_body_lists_the_names_with_too_few_sessions_apart():
    as_of = weekdays(30)[-1] + timedelta(days=1)
    body = rn.profile_body([("AAA", five_minute_series(30)), ("NEW", five_minute_series(5))], as_of)
    assert list(body["instruments"]) == ["AAA"] and body["not_enough"] == ["NEW"]
    assert body["label"].startswith("RESEARCH / UNCALIBRATED") and body["levels"]["watch"] == 95


def minute_day(day, points):
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    out, prev = [], points[0][1]
    for (m0, p0), (m1, p1) in zip(points, points[1:]):
        for m in range(m0, m1):
            nxt = p0 + (p1 - p0) * (m + 1 - m0) / (m1 - m0)
            out.append(Bar(start + timedelta(minutes=m), prev, max(prev, nxt), min(prev, nxt), nxt, 0))
            prev = nxt
    return out


QUIET = [(0, 100.0), (60, 100.5), (200, 99.5), (374, 100.1)]
UP = [(0, 100.0), (60, 101.5), (374, 102.4)]


def nifty(n_quiet=24, extra=(UP,)):
    days = weekdays(n_quiet + len(extra), date(2026, 5, 4))
    bars = []
    for d, pts in zip(days, [QUIET] * n_quiet + list(extra)):
        bars += minute_day(d, pts)
    return bars, days


def test_the_day_state_body_scores_development_sessions_only_and_stores_the_typical_ranges():
    bars, days = nifty(24)
    history = rn.day_records(bars)
    assert [r["day_type"] for r in history][-1] == "TREND_UP" and history[0]["day_type"] is None   # 20 earlier sessions needed
    allowed = {d.isoformat() for d in days[:-1]}                         # the last day is outside development: never scored
    body = rn.day_state_body(history, allowed)
    assert body["sessions"] == 25 and body["scored_to"] == days[-2].isoformat()
    assert body["scored_sessions"] == 4                                  # sessions 20..23 are labelled (20 earlier needed), all quiet
    assert body["through"] == days[-1].isoformat() and body["last"]["day_type"] == "TREND_UP"
    assert body["typical_range_pct"] is not None and body["record"]["days"] == 4
    assert body["base_rates"]["RANGE"] == 1.0 and body["base_rates"]["TREND_UP"] == 0.0   # counts on the scored days only
    assert body["label"].startswith("RESEARCH / UNCALIBRATED") and "holdout" in body["scoring_note"]
    everything = rn.day_state_body(history, None)
    assert everything["scored_sessions"] == 5 and everything["base_rates"]["TREND_UP"] == 0.2


def idea(family, symbol, option_type, underlying):
    return {"family": family, "contract": {"tradingsymbol": symbol, "option_type": option_type, "underlying": underlying}}


def test_the_coverage_body_counts_from_the_first_recorded_session_and_names_a_gap_as_a_gap():
    bars, days = nifty(24)
    history = rn.day_records(bars)
    first, last = days[21].isoformat(), days[24].isoformat()
    ideas = {first: [idea("STAGED_BREAKOUT", "NIFTY26NOV24000CE", "CE", "NIFTY")],
             last: [idea("STAGED_BREAKDOWN", "RELIANCE26NOV1300PE", "PE", "RELIANCE"), {"family": "EQUITY_X"}]}
    body = rn.coverage_body(history, lambda s: ideas.get(s, []))
    assert body["first_recorded_session"] == first and body["recorded_sessions"] == 4      # days 21..24: a labelled, recorded session each
    range_day = body["matrix"]["range_day"]
    assert range_day["sessions"] == 3
    assert range_day["index_option_calls"]["state"] == "THIN" and range_day["index_option_calls"]["alerts"] == 1
    assert range_day["index_option_puts"]["state"] == "GAP"                  # the day happened, no such alert
    up = body["matrix"]["up_trend_day"]
    assert up["sessions"] == 1 and up["stock_option_puts"]["alerts"] == 1 and up["stocks"]["alerts"] == 1
    assert body["matrix"]["down_trend_day"]["index_option_calls"]["state"] == "NOT SEEN"     # never happened: unknown, not a gap
    assert rn.kind_of(idea("F", "X", "CE", "BANKNIFTY")) == "index_option_calls" and rn.kind_of({}) == "stocks"


def test_a_result_is_stored_whole_and_read_back_labelled_and_a_missing_or_foreign_file_reads_as_nothing(tmp_path):
    assert night_results.read("day_state", tmp_path) is None
    night_results.write("day_state", {"label": "RESEARCH / UNCALIBRATED", "n": 1}, tmp_path)
    got = night_results.read("day_state", tmp_path)
    assert got["n"] == 1 and got["schema"] == night_results.SCHEMA and got["built_at"]
    night_results.path_of("other", tmp_path).write_text(json.dumps({"schema": 99}), encoding="utf-8")
    assert night_results.read("other", tmp_path) is None
    night_results.path_of("broken", tmp_path).write_text("{not json", encoding="utf-8")
    assert night_results.read("broken", tmp_path) is None
