"""DF-2 data-quality states. Synthetic candles only; session times come from config/session_schedule.yaml."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from data_quality import candle_quality, quote_quality, series_report, split_valid
from data_quality.validate import parse_kite_ts

IST = timezone(timedelta(hours=5, minutes=30))
T = datetime(2026, 10, 14, 9, 15, tzinfo=IST)


def test_valid_candle_and_index_zero_volume_are_valid():
    assert candle_quality(T, 100, 101, 99, 100.5, 1200).state == "VALID"
    assert candle_quality(T, 100, 101, 99, 100.5, 0, kind="INDEX").state == "VALID"


def test_impossible_or_misplaced_candles_are_suspect_with_reasons():
    assert candle_quality(T, 100, 99, 101, 100, 5).state == "SUSPECT"                  # high below low
    assert candle_quality(T, 0, 1, 0, 1, 5).reasons == ("non-positive or non-finite price",)
    assert "outside the session" in candle_quality(T.replace(hour=8, minute=0), 1, 1, 1, 1, 1).reasons[0]
    late = candle_quality(T.replace(hour=15, minute=20), 1, 1, 1, 1, 1, kind="STOCK")    # CAS era: stocks end 15:15
    assert late.state == "SUSPECT" and "outside the session" in late.reasons[0]
    assert "not aligned" in candle_quality(T.replace(minute=17), 1, 1, 1, 1, 1, interval_minutes=5).reasons[0]
    jump = candle_quality(T, 150, 150, 150, 150, 1, prev_close=100.0)
    assert jump.state == "SUSPECT" and "moved" in jump.reasons[0]


def test_unknown_schedule_year_is_never_guessed():
    q = candle_quality(datetime(1999, 1, 4, 10, 0, tzinfo=IST), 1, 1, 1, 1, 1)
    assert q.state == "SUSPECT" and "no verified session schedule" in q.reasons[0]


def test_split_valid_keeps_last_duplicate_and_reports_every_refusal():
    rows = [["2026-10-14T09:15:00+0530", 100, 101, 99, 100, 10],
            ["2026-10-14T09:15:00+0530", 100, 101, 99, 100.5, 12],        # re-fetch replaces
            ["2026-10-14T09:16:00+0530", 100, 99, 101, 100, 5],           # impossible
            ["garbage", 1, 1, 1, 1, 1]]
    kept, refused = split_valid(rows)
    assert kept == [["2026-10-14T09:15:00+0530", 100, 101, 99, 100.5, 12]]
    assert len(refused) == 2 and all(r["reasons"] for r in refused)


def test_series_report_marks_missing_minutes_against_the_schedule():
    stamps = [T + timedelta(minutes=i) for i in range(360)]               # 09:15..15:14 = full CAS-era stock day
    full = series_report(stamps, kind="STOCK")
    assert full["incomplete_sessions"] == 0
    holed = series_report([s for s in stamps if s.minute != 30 or s.hour != 10], kind="STOCK")
    day = holed["by_session"]["2026-10-14"]
    assert day["state"] == "INCOMPLETE" and day["missing"] == 1 and day["first_missing"] == ["10:30"]


def test_quote_states():
    now = T + timedelta(seconds=30)
    assert quote_quality(T + timedelta(seconds=25), now, 100.0).state == "VALID"
    assert quote_quality(T, now, 100.0).state == "DELAYED"
    assert quote_quality(None, now, 100.0).state == "UNAVAILABLE"
    assert quote_quality(T - timedelta(minutes=10), now, 100.0).state == "UNAVAILABLE"


def test_kite_timestamp_formats():
    assert parse_kite_ts("2026-10-14T09:15:00+0530") == T
    assert parse_kite_ts("2026-10-14T09:15:00+05:30") == T


# T-2806: split_valid judged every close against the LAST KEPT bar, so one real level shift (IRFC 30 Jul 2018: 922 ->
# 1163 at 11:30, held to the close) refused every later bar of the day. A bar is now judged against its neighbours.
DAY5 = datetime(2024, 10, 7, 9, 15, tzinfo=IST)    # a Monday of a verified year (stocks 09:15-15:30)


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S%z")


def _bars(closes, *, start=DAY5, step=5):
    return [[_stamp(start + timedelta(minutes=step * i)), c, c, c, c, 10] for i, c in enumerate(closes)]


def _kept_closes(rows):
    kept, refused = split_valid(rows, interval_minutes=5)
    return [r[4] for r in kept], refused


def test_a_confirmed_level_shift_is_kept_from_the_shift_on():
    closes, refused = _kept_closes(_bars([922.0] * 15 + [1163.0] * 50))     # IRFC 30 Jul 2018 shape
    assert len(closes) == 65 and refused == []                             # old code: the 50 bars from the shift refused


def test_a_lone_bad_print_is_refused_alone_and_the_level_stays():
    closes, refused = _kept_closes(_bars([100.0] * 10 + [500.0] + [100.0] * 20))
    assert closes == [100.0] * 30 and len(refused) == 1 and "do not confirm" in refused[0]["reasons"][0]
    closes, refused = _kept_closes(_bars([100.0] * 10 + [500.0, 500.0] + [100.0] * 20))   # a two-bar run: both refused
    assert closes == [100.0] * 30 and len(refused) == 2


def test_a_jump_at_the_tail_is_unconfirmed_and_refused():
    """The newest bars of a fetch (the nightly archive fetch ends at the close): nothing after them confirms a jump, so
    it stays refused, never accepted on its own (not looser than the old check for a bad last tick)."""
    for tail in ([500.0], [500.0, 500.0]):
        closes, refused = _kept_closes(_bars([100.0] * 10 + tail))
        assert closes == [100.0] * 10 and len(refused) == len(tail)


def test_a_bad_first_close_of_a_day_does_not_drop_the_day():
    """Old code: a day's first bar was never judged and became the level, so a bad first close refused the rest."""
    today = _bars([500.0] + [100.0] * 74, start=DAY5 + timedelta(days=1))
    closes, refused = _kept_closes(_bars([100.0] * 75) + today)
    assert closes == [100.0] * 149 and len(refused) == 1


def test_a_confirmed_overnight_gap_is_kept():
    closes, refused = _kept_closes(_bars([100.0] * 75) + _bars([140.0] * 75, start=DAY5 + timedelta(days=1)))
    assert len(closes) == 150 and refused == []


def test_a_stray_open_or_high_far_from_every_neighbour_is_refused():
    """PIIND 23 Nov 2016 09:15 (5-minute): open 118.7 / low 118.05 under a close 800.1, between closes ~800."""
    first = [_stamp(DAY5 + timedelta(days=1)), 118.7, 805, 118.05, 800.1, 45035]
    rest = _bars([800.1] * 74, start=DAY5 + timedelta(days=1, minutes=5))
    kept, refused = split_valid(_bars([797.65] * 75) + [first] + rest, interval_minutes=5)
    assert first not in kept and len(kept) == 149
    assert len(refused) == 1 and refused[0]["reasons"][0].startswith("open 118.7")
    spike = _bars([800.0] * 30)
    spike[12] = [spike[12][0], 800.0, 5000.0, 800.0, 800.0, 10]           # a lone high print
    kept, refused = split_valid(spike, interval_minutes=5)
    assert len(kept) == 29 and refused[0]["reasons"][0].startswith("high 5000")


def test_a_listing_first_bar_and_a_real_crash_bar_are_kept():
    """No previous close (a listing's first bar) is never judged a stray print; a crash bar whose low the next bar
    agrees with is a real move."""
    listing = [[_stamp(DAY5), 300.0, 370.0, 300.0, 370.0, 10]] + _bars([370.0] * 20, start=DAY5 + timedelta(minutes=5))
    assert len(split_valid(listing, interval_minutes=5)[0]) == 21
    crash = (_bars([100.0] * 10) + [[_stamp(DAY5 + timedelta(minutes=50)), 100.0, 100.0, 76.0, 80.0, 10]]
             + _bars([79.0] * 10, start=DAY5 + timedelta(minutes=55)))
    kept, refused = split_valid(crash, interval_minutes=5)
    assert len(kept) == 21 and refused == []


def test_the_neighbour_rule_values_are_the_registry_defaults():
    import yaml
    from pathlib import Path
    from data_quality import validate
    registry = Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml"
    rows = {r["id"]: r for r in yaml.safe_load(registry.read_text(encoding="utf-8"))["settings"]}
    for rid, value in (("data.candle_max_jump_pct", validate.MAX_JUMP_PCT), ("data.candle_confirm_bars",
                                                                             validate.CONFIRM_BARS)):
        assert rows[rid]["default"] == value and rows[rid]["status"] == "OWNER_CHOICE", rid   # T-4336: a data-quality rule, not a market value


def test_daily_bars_are_not_judged_against_other_sessions():
    days = [[f"2024-10-{d:02d}T00:00:00+0530", c, c, c, c, 10] for d, c in ((7, 100.0), (8, 500.0), (9, 100.0))]
    assert len(split_valid(days, interval_minutes=1440)[0]) == 3
