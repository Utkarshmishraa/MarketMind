"""CUSTOM v1 family (research, PAPER ONLY): the normalised trend-day trigger, the earlier-sessions-only norm, the mirror
baseline, the walk-forward choosing inside the training fold only, and the tuning log that never loses the count of
tries. Old behaviour: none of this existed (no CUSTOM family), so each test fails on the old tree. Synthetic bars only."""
from datetime import date, datetime, timedelta, timezone

import pytest

from backtest.tools import custom_family as cf
from backtest.tools import rules_test_program as rtp

IST = timezone(timedelta(hours=5, minutes=30))


class B:
    def __init__(self, ts, o, h, l, c):
        self.ts, self.open, self.high, self.low, self.close, self.volume = ts, o, h, l, c, 0


def day_of(d: date, closes: list[float], prev=(101.0, 99.0, 100.0)) -> rtp.Day:
    opened = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
    m1 = []
    for k, c in enumerate(closes):
        for j in range(5):
            m1.append(B(opened + timedelta(minutes=5 * k + j), c, c + 0.1, c - 0.1, c))
    c5 = [rtp.Candle(opened + timedelta(minutes=5 * k), c, c + 0.1, c - 0.1, c) for k, c in enumerate(closes)]
    return rtp.Day(d, opened, m1, c5, prev, 1, opened.replace(hour=15, minute=30))


QUIET = [100.0] + [100.5, 99.5] * 37            # |close - open| = 0.5 on every slot after the first
TREND = [100.0 + 0.2 * i for i in range(75)]     # z = 0.4 x slot against the quiet norm


class UpTrend:
    def at(self, _t):
        return {"ema_gap": 1.0}


def days_with_trend_day():
    quiet = [day_of(date(2019, 1, 1) + timedelta(days=i), QUIET) for i in range(12)]
    return quiet + [day_of(date(2019, 1, 13), TREND)]


def test_norm_uses_earlier_sessions_only():
    days = days_with_trend_day()
    norms = cf.SlotNorm(days)
    assert norms.by_day[days[0].day] == {}                       # no history yet: no norm, no trigger
    assert norms.by_day[days[-1].day][5] == pytest.approx(0.5)   # the trend day's own moves are not in its norm


def test_trend_day_needs_two_closes_beyond_k_and_waits_for_the_window():
    days = days_with_trend_day()
    norms = cf.SlotNorm(days)
    sigs = cf.custom_index(days, "NIFTY", UpTrend(), norms, {}, 1.0, "FO.open + 30m", "em")
    assert [(s.side, s.close_at.strftime("%H:%M")) for s in sigs] == [("CE", "09:45")]   # z >= 1 from slot 3, held at 4
    s = sigs[0]
    assert s.strike == "atm" and s.target == "em" and s.risk_cap == cf.RISK_CAP and s.exit == "close"
    assert s.invalidation == pytest.approx(100.0 + 1.0 * 0.5)                           # the band level open + k x norm
    later = cf.custom_index(days, "NIFTY", UpTrend(), norms, {}, 1.0, "FO.open + 60m", "close")
    assert [x.close_at.strftime("%H:%M") for x in later] == ["10:15"]
    assert cf.custom_index(days, "NIFTY", UpTrend(), norms, {}, 30.0, "FO.open + 30m", "em") == []  # z <= 24.8 by 14:30


def test_trend_against_the_own_15_minute_trend_does_not_fire():
    class Down:
        def at(self, _t):
            return {"ema_gap": -1.0}
    days = days_with_trend_day()
    assert cf.custom_index(days, "NIFTY", Down(), cf.SlotNorm(days), {}, 1.0, "FO.open + 30m", "em") == []


def test_mirror_is_the_opposite_side_at_the_same_instant():
    days = days_with_trend_day()
    s = cf.custom_index(days, "NIFTY", UpTrend(), cf.SlotNorm(days), {}, 1.0, "FO.open + 30m", "em")[0]
    m = cf.mirror(s)
    assert m.side == "PE" and m.close_at == s.close_at and m.rule == s.rule + cf.MIRROR
    assert m.invalidation == pytest.approx(2 * s.spot - s.invalidation)


def test_iv_filter_skips_rich_premium_only():
    row = {"iv": 0.20, "tags": ["rv_fc=0.10"]}
    assert cf.iv_ok(row, "any") and not cf.iv_ok(row, "iv<=1.25")
    assert cf.iv_ok({"iv": 0.12, "tags": ["rv_fc=0.10"]}, "iv<=1.25")
    assert not cf.iv_ok({"iv": 0.12, "tags": ["rv_fc=None"]}, "iv<=1.25")    # no forecast: no trade under the filter


def _sessions():
    out, d = [], date(2018, 1, 1)
    while d <= date(2021, 12, 31):
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _row(rule, s, net, side="CE"):
    return {"rule": rule, "root": "NIFTY", "side": side, "session": s, "close_at": s + "T10:00", "state": "PRICED",
            "base": {"result": "TIME", "net": net}, "stress": {"net": net - 10}, "risk_pct": 30.0}


def test_walk_forward_chooses_inside_the_training_fold_only():
    ss = _sessions()
    by = {"RA": [_row("RA", s, 100.0 if s < "2020-01-01" else -100.0) for s in ss],
          "RB": [_row("RB", s, -50.0 if s < "2020-01-01" else 200.0) for s in ss],
          "RA" + cf.MIRROR: [_row("RA" + cf.MIRROR, s, 0.0, "PE") for s in ss]}
    res = cf.walk_cell(by, [("A", "RA", "any"), ("B", "RB", "any")], ss, lambda r: r["side"] == "CE")
    first = res["picks"][0]
    assert first["choice"] == "A" and first["test_from"] >= "2020-01-01"     # the test year's winner B is not seen
    assert all(r["base"]["net"] == -100.0 for r in res["oos"] if r["session"] <= first["test_to"])
    assert res["diffs"] and res["diffs"][0] == -100.0                         # paired against its mirror


def test_a_cell_abstains_when_nothing_was_positive_in_training():
    ss = _sessions()
    by = {"RA": [_row("RA", s, -10.0) for s in ss]}
    res = cf.walk_cell(by, [("A", "RA", "any")], ss, lambda r: True)
    assert res["oos"] == [] and all(p["choice"] is None for p in res["picks"])


def test_tuning_log_keeps_the_cumulative_count_and_refuses_the_holdout(tmp_path):
    log = tmp_path / "tuning.jsonl"
    entry = {k: "x" for k in cf.TUNING_KEYS}
    entry.update(variants_tried_this_round=16, data="development 2018-01-01..2024-04-25")
    assert cf.append_tuning(log, entry)["variants_tried_cumulative"] == 16
    assert cf.append_tuning(log, {**entry, "variants_tried_this_round": 4})["variants_tried_cumulative"] == 20
    with pytest.raises(ValueError):
        cf.append_tuning(log, {k: v for k, v in entry.items() if k != "why"})
    with pytest.raises(ValueError):
        cf.append_tuning(log, {**entry, "data": "frozen holdout 16-27 Nov 2026"})


def test_bonferroni_bar_rises_with_the_number_of_cells():
    assert cf.bonferroni_t(1) == pytest.approx(1.64, abs=0.01)
    assert cf.bonferroni_t(60) > cf.bonferroni_t(10) > 2.0


def test_session_times_come_from_the_session_owner_and_follow_the_era():
    """Every CUSTOM clock time is a shared.session anchor: the last entry is an hour before the F&O close of that day's
    era (15:30 in 2019, 15:40 from the 2026 era), never a hard-coded time."""
    from datetime import time
    assert cf.at(cf.END, date(2019, 1, 2)) == time(14, 30)
    assert cf.at(cf.END, date(2026, 11, 17)) == time(14, 40)


def test_a_frozen_rule_name_rebuilds_the_same_signals():
    """The forward recorder rebuilds a frozen cell from its rule name alone (k, start anchor and target parsed back)."""
    days = days_with_trend_day()
    name = cf.index_rule(1.0, "FO.open + 30m", "em")
    again = cf.signals_for_rule(name, days, "NIFTY", UpTrend())
    assert [(s.rule, s.close_at, s.side) for s in again] == [
        (s.rule, s.close_at, s.side) for s in cf.custom_index(days, "NIFTY", UpTrend(), cf.SlotNorm(days), {}, 1.0, "FO.open + 30m", "em")]
    assert again and again[0].rule == name
