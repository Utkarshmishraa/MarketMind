"""T-3103 alert filter lab on fixed bars (no file, no network). Pins: Supertrend and EMA against bars worked by hand; the
crossover must be on a candle closed before the idea, so an unclosed candle and every later bar change nothing; both
readings of "crossing Supertrend"; a bearish idea is the mirror; large volume is against the same time of day; an index
without future volume is no data, never a pass; each extra filter is off by default and switches alone; config ranges."""
from datetime import date, datetime, timedelta

import pytest

from shared.contracts import setup_evaluator as af
from backtest import alert_filter_report as rep
from backtest.tools import alert_filter_lab as lab
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts import indicators as ind

DAY = date(2026, 11, 2)   # a Monday


def candle(day: date, k: int, o, h, l, c, v=1000.0, minutes=15) -> Bar:
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=k * minutes)
    return Bar(start, float(o), float(h), float(l), float(c), float(v))


def from_closes(closes, day=DAY, volumes=None) -> list[Bar]:
    return [candle(day, k, c, c + 0.5, c - 0.5, c, (volumes or {}).get(k, 1000.0)) for k, c in enumerate(closes)]


def after(k: int, day=DAY) -> datetime:
    """The moment candle ``k`` has just closed."""
    return datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=15 * (k + 1))


def fact(at, direction=1, symbol="X", **kw) -> af.IdeaFacts:
    return af.IdeaFacts("i", symbol, direction, at, **kw)


def only(result, key):
    return next(c for c in result["conditions"] if c["key"] == key)


def base_config(**extra):
    """EMA 2/3 so a hand-worked cross needs few candles; volume off unless a test turns it on."""
    return af.validate_config({"ema": {"fast": 2, "slow": 3}, "volume": {"enabled": False},
                               "supertrend": {"settings": [[2, 1]], "require_green": False}, **extra})


# ---------- indicators by hand

def test_supertrend_against_bars_worked_by_hand():
    """period 2, multiplier 1. Worked by hand: ATR 2 until bar 4 (TR 6, ATR 4), bar 5 TR 2 ATR 3, bar 6 TR 4.5 ATR 3.75.
    Bar 4 closes 9 under the lower band 11: red, band 13. Bar 5: upper band narrows to 12. Bar 6 closes 13 over 12: green,
    lower band 8.25."""
    rows = [(11, 9, 10), (12, 10, 11), (13, 11, 12), (14, 12, 13), (14, 8, 9), (10, 8, 9.5), (14, 10, 13)]
    line, trend, cross = ind.supertrend([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows], 2, 1.0)
    assert line[:4] == [None] * 4
    assert line[4:] == [13, 12, 8.25] and trend[4:] == [-1, -1, 1] and cross[4:] == [True, False, True]


def test_ema_cross_against_closes_worked_by_hand():
    """EMA 2 (alpha 2/3) and 3 (alpha 1/2) on 10 10 10 9 9 12: fast 9.111 below slow 9.25 on bar 4; bar 5 fast 11.037
    above slow 10.625: a bullish cross on bar 5."""
    bars = from_closes([10, 10, 10, 9, 9, 12])
    result = af.evaluate_idea(fact(after(5)), bars, base_config())
    c = only(result, "ema_cross")
    assert c["state"] == af.PASS and c["value"]["candles_since_cross"] == 0
    assert c["value"]["fast"] == pytest.approx(11.04, abs=0.01) and c["value"]["slow"] == pytest.approx(10.62, abs=0.01)
    assert only(af.evaluate_idea(fact(after(4)), bars, base_config()), "ema_cross")["state"] == af.FAIL


# ---------- no future bar

def test_a_candle_not_yet_closed_is_not_read():
    bars = from_closes([10, 10, 10, 9, 9, 12])
    one_minute_early = after(5) - timedelta(minutes=1)
    assert only(af.evaluate_idea(fact(one_minute_early), bars, base_config()), "ema_cross")["state"] == af.FAIL


def test_changing_every_later_bar_changes_nothing():
    config = af.validate_config({"ema": {"fast": 2, "slow": 3}, "volume": {"profile_min_sessions": 1, "profile_sessions": 2},
                                 "supertrend": {"settings": [[2, 1]]},
                                 "extras": {"adx": {"enabled": True, "period": 2}, "rsi": {"enabled": True, "period": 2}}})
    first = from_closes([10, 11, 12, 13, 14, 15, 16, 17], date(2026, 10, 30))
    today = from_closes([10, 10, 10, 9, 9, 12, 13, 14, 15, 16])
    at = after(5)
    clean = af.evaluate_idea(fact(at), first + today, config)
    poison = [Bar(b.ts, 1e6, 2e6, 1.0, 1.5e6, 9e9) if b.ts + timedelta(minutes=15) > at else b for b in today]
    assert af.evaluate_idea(fact(at), first + poison, config) == clean


def test_a_shared_memo_gives_the_same_answer_as_none():
    bars = from_closes([10, 10, 10, 9, 9, 12, 13, 14, 9, 8, 7])
    memo: dict = {}
    for k in (5, 7, 10, 5):
        assert af.evaluate_idea(fact(after(k)), bars, base_config(), memo=memo) == af.evaluate_idea(fact(after(k)), bars, base_config())


# ---------- the readings

def test_cross_within_n_is_the_recently_reading_and_needs_the_side_held():
    bars = from_closes([10, 10, 10, 9, 9, 12, 13, 14])
    strict = base_config()
    recent = base_config(ema={"fast": 2, "slow": 3, "cross_within_bars": 3})
    assert only(af.evaluate_idea(fact(after(7)), bars, strict), "ema_cross")["state"] == af.FAIL
    assert only(af.evaluate_idea(fact(after(7)), bars, recent), "ema_cross")["state"] == af.PASS
    gone = from_closes([10, 10, 10, 9, 9, 12, 8])
    assert only(af.evaluate_idea(fact(after(6)), gone, recent), "ema_cross")["state"] == af.FAIL


def st_bars():
    """The hand-worked Supertrend bars: green flip on bar 6."""
    rows = [(11, 9, 10), (12, 10, 11), (13, 11, 12), (14, 12, 13), (14, 8, 9), (10, 8, 9.5), (14, 10, 13), (15, 12, 14)]
    return [candle(DAY, k, r[2], r[0], r[1], r[2]) for k, r in enumerate(rows)]


def test_is_green_and_crossing_are_separate_switches():
    green = base_config(supertrend={"settings": [[2, 1]], "require_green": True})
    flip = base_config(supertrend={"settings": [[2, 1]], "require_green": False, "require_flip": True})
    wide = base_config(supertrend={"settings": [[2, 1]], "require_green": False, "require_flip": True, "flip_within_bars": 2})
    bars = st_bars()
    assert only(af.evaluate_idea(fact(after(7)), bars, green), "supertrend_2_1_green")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(6)), bars, flip), "supertrend_2_1_flip")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(7)), bars, flip), "supertrend_2_1_flip")["state"] == af.FAIL
    assert only(af.evaluate_idea(fact(after(7)), bars, wide), "supertrend_2_1_flip")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(5)), bars, green), "supertrend_2_1_green")["state"] == af.FAIL


def test_a_bearish_idea_is_the_mirror():
    green = base_config(supertrend={"settings": [[2, 1]], "require_green": True})
    bars = st_bars()
    assert only(af.evaluate_idea(fact(after(5), -1), bars, green), "supertrend_2_1_green")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(7), -1), bars, green), "supertrend_2_1_green")["state"] == af.FAIL
    down = from_closes([10, 10, 10, 11, 11, 8])
    assert only(af.evaluate_idea(fact(after(5), -1), down, base_config()), "ema_cross")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(5), 1), down, base_config()), "ema_cross")["state"] == af.FAIL


def test_short_history_is_no_data_never_a_pass():
    result = af.evaluate_idea(fact(after(1)), from_closes([10, 11]), af.validate_config())
    assert result["verdict"] == af.UNKNOWN and "ema_cross" in result["no_data"]
    assert "supertrend_7_3_green" in result["no_data"]


def test_a_session_without_candles_is_no_data_not_yesterdays_values():
    """6 Nov: five symbols have bars only to 5 Nov; their ideas must not be judged on 5 Nov's last candles."""
    yesterday = from_closes([10, 10, 10, 9, 9, 12], date(2026, 10, 30))
    result = af.evaluate_idea(fact(after(3)), yesterday, base_config())
    assert result["verdict"] == af.UNKNOWN and result["no_data"] == ["bars"]
    before_first_close = datetime(2026, 11, 2, 9, 20, tzinfo=IST)
    assert af.evaluate_idea(fact(before_first_close), yesterday, base_config())["no_data"] != ["bars"]


# ---------- volume

def days_with_volume(volume_today, slot=5, earlier=3):
    days = [date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29), date(2026, 10, 30)][-earlier:]
    bars = [b for d in days for b in from_closes([10] * 8, d, {slot: 400.0, 0: 9000.0})]
    return bars + from_closes([10, 10, 10, 9, 9, 12], DAY, {5: volume_today})


def volume_config(**volume):
    return af.validate_config({"ema": {"fast": 2, "slow": 3}, "supertrend": {"settings": [[2, 1]], "require_green": False},
                               "volume": {"profile_min_sessions": 3, "profile_sessions": 5, **volume}})


def test_volume_is_against_the_same_time_of_day_not_the_session_mean():
    """Candle 5's slot usually trades 400; the opening slot's 9000 must not raise the bar."""
    result = af.evaluate_idea(fact(after(5)), days_with_volume(700.0), volume_config())
    c = only(result, "volume")
    assert c["state"] == af.PASS and c["value"]["ratio"] == 1.75
    assert only(af.evaluate_idea(fact(after(5)), days_with_volume(500.0), volume_config()), "volume")["state"] == af.FAIL


def test_volume_uses_the_crossing_candle_when_the_cross_is_recent():
    config = volume_config()
    config["ema"]["cross_within_bars"] = 2
    bars = days_with_volume(700.0) + [candle(DAY, 6, 13, 13.5, 12.5, 13, 1.0)]
    c = only(af.evaluate_idea(fact(after(6)), bars, config), "volume")
    assert c["state"] == af.PASS and c["value"]["ratio"] == 1.75


def test_too_few_earlier_sessions_is_no_data():
    assert only(af.evaluate_idea(fact(after(5)), days_with_volume(700.0, earlier=2), volume_config()), "volume")["state"] == af.NO_DATA


def test_an_index_without_future_volume_is_no_data_never_a_pass():
    # T-3121: only when the future's volume is asked for; by default an index has no volume rule at all (owner, 6 Nov 2026)
    bars = days_with_volume(0.0)
    future = volume_config(index_volume="future")
    c = only(af.evaluate_idea(fact(after(5), is_index=True), bars, future), "volume")
    assert c["state"] == af.NO_DATA and "no volume" in c["why"]
    good = only(af.evaluate_idea(fact(after(5), is_index=True), days_with_volume(700.0), future), "volume")
    assert good["state"] == af.PASS


# ---------- verdict and extras

def test_verdict_needs_every_condition():
    config = volume_config()
    assert af.evaluate_idea(fact(after(5)), days_with_volume(700.0), config)["verdict"] == af.QUALIFIES
    failing = af.evaluate_idea(fact(after(5)), days_with_volume(500.0), config)
    assert failing["verdict"] == af.FAILS and failing["failed"] == ["volume"]
    unknown = af.evaluate_idea(fact(after(5)), days_with_volume(700.0, earlier=2), config)
    assert unknown["verdict"] == af.UNKNOWN and unknown["no_data"] == ["volume"]


def test_every_extra_is_off_by_default():
    keys = {c["key"] for c in af.evaluate_idea(fact(after(5)), from_closes([10] * 6), af.validate_config())["conditions"]}
    assert not keys & set(af.DEFAULT_CONFIG["extras"])
    assert all(extra["enabled"] is False for extra in af.DEFAULT_CONFIG["extras"].values())


@pytest.mark.parametrize("name", sorted(af.DEFAULT_CONFIG["extras"]))
def test_each_extra_switches_on_alone(name):
    keys = {c["key"] for c in af.evaluate_idea(fact(after(5)), from_closes([10] * 6), base_config(extras={name: {"enabled": True}}))["conditions"]}
    assert keys & set(af.DEFAULT_CONFIG["extras"]) == {name}


def test_spread_premium_and_rsi_mirror():
    on = base_config(extras={"spread": {"enabled": True, "max_pct": 2.0}, "premium": {"enabled": True, "max_rupees_per_lot": 100.0}})
    idea = fact(after(5), spread_pct=3.0, premium_per_lot=50.0)
    result = af.evaluate_idea(idea, from_closes([10] * 6), on)
    assert only(result, "spread")["state"] == af.FAIL and only(result, "premium")["state"] == af.PASS
    missing = af.evaluate_idea(fact(after(5)), from_closes([10] * 6), on)
    assert only(missing, "spread")["state"] == af.NO_DATA and only(missing, "premium")["state"] == af.NO_DATA
    rising = from_closes([10 + k for k in range(20)])
    band = base_config(extras={"rsi": {"enabled": True, "period": 14, "min": 50.0, "max": 100.0}})
    assert only(af.evaluate_idea(fact(after(19), 1), rising, band), "rsi")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(19), -1), rising, band), "rsi")["state"] == af.FAIL


def test_nifty_day_reads_closed_bars_only():
    nifty = [candle(DAY, k, 100 + k, 100.5 + k, 99.5 + k, 100 + k, 0, minutes=5) for k in range(10)]
    on = base_config(extras={"nifty_day": {"enabled": True}})
    at = datetime(2026, 11, 2, 9, 15, tzinfo=IST) + timedelta(minutes=30)
    bars = from_closes([10, 10, 10])
    assert only(af.evaluate_idea(fact(at, 1), bars, on, nifty), "nifty_day")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(at, -1), bars, on, nifty), "nifty_day")["state"] == af.FAIL
    assert only(af.evaluate_idea(fact(at, 1), bars, on, None), "nifty_day")["state"] == af.NO_DATA
    poisoned = nifty[:6] + [Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 0.0) for b in nifty[6:]]
    assert af.evaluate_idea(fact(at, 1), bars, on, poisoned) == af.evaluate_idea(fact(at, 1), bars, on, nifty)


def test_time_window_is_minutes_after_the_session_open():
    on = base_config(extras={"time_window": {"enabled": True, "from_minutes_after_open": 30, "to_minutes_after_open": 60}})
    assert only(af.evaluate_idea(fact(after(1)), from_closes([10, 10]), on), "time_window")["state"] == af.PASS
    assert only(af.evaluate_idea(fact(after(5)), from_closes([10] * 6), on), "time_window")["state"] == af.FAIL


# ---------- config

def test_the_defaults_are_the_owners_values_and_uncalibrated():
    cfg = af.validate_config()
    assert cfg["calibration"] == "UNCALIBRATED" and cfg["timeframe_minutes"] == 15
    assert (cfg["ema"]["fast"], cfg["ema"]["slow"]) == (9, 20) and cfg["supertrend"]["settings"] == [[7, 3], [10, 3]]


@pytest.mark.parametrize("bad, field", [
    ({"ema": {"fast": 20, "slow": 9}}, "ema.fast"),
    ({"ema": {"fast": 2.5}}, "ema.fast"),
    ({"ema": {"cross_within_bars": 0}}, "ema.cross_within_bars"),
    ({"volume": {"min_ratio": -1}}, "volume.min_ratio"),
    ({"volume": {"profile_min_sessions": 9, "profile_sessions": 5}}, "volume.profile_min_sessions"),
    ({"timeframe_minutes": 7}, "timeframe_minutes"),
    ({"evaluate_at": "later"}, "evaluate_at"),
    ({"supertrend": {"settings": []}}, "supertrend.settings"),
    ({"supertrend": {"settings": [[7]]}}, "supertrend.settings"),
    ({"supertrend": {"flip_scope": "some"}}, "supertrend.flip_scope"),
    ({"supertrend": {"require_green": "yes"}}, "supertrend.require_green"),
    ({"extras": {"rsi": {"min": 80.0, "max": 60.0}}}, "extras.rsi.min"),
    ({"extras": {"time_window": {"from_minutes_after_open": 100, "to_minutes_after_open": 50}}}, "extras.time_window"),
    ({"extras": {"nope": {}}}, "extras.nope"),
    ({"calibration": "VALIDATED"}, "calibration"),
    ({"nonsense": 1}, "nonsense"),
])
def test_config_validation_names_the_field(bad, field):
    with pytest.raises(af.ConfigError) as caught:
        af.validate_config(bad)
    assert any(p.startswith(field) for p in caught.value.problems)


def test_config_reports_every_problem_at_once():
    with pytest.raises(af.ConfigError) as caught:
        af.validate_config({"ema": {"cross_within_bars": 0}, "volume": {"min_ratio": 0}})
    assert len(caught.value.problems) == 2


# ---------- report and lab pieces

def row(session, side, net_r, verdict="QUALIFIES", hits=0, exit_type="STOP_HIT"):
    return {"session": session, "side": side, "is_index": False, "verdict": verdict, "failed": [], "no_data": [],
            "conditions": [], "label": "x", "p": {"net_r": net_r, "net_rs": net_r * 100, "hits": hits, "exit_type": exit_type, "st_r": net_r - 0.1}}


def test_group_line_counts_targets_stops_and_names_extremes():
    rows = [row("a", "CE", -1.0), row("a", "CE", 2.0, hits=3, exit_type="TARGET_3_HIT"), row("b", "CE", 0.5, hits=1, exit_type="TRAILING_STOP_HIT")]
    g = rep.group_line(rows, "p")
    assert (g["t1"], g["t2"], g["t3"], g["stopped"]) == (2, 1, 1, 1)
    assert g["mean_r"] == 0.5 and g["rs_total"] == 150 and g["worst"]["net_r"] == -1.0 and g["best"]["net_r"] == 2.0


def test_the_interval_resamples_sessions_and_says_when_it_cannot():
    assert rep.session_ci([row("a", "CE", 1.0)], "p") is None
    low, high = rep.session_ci([row("a", "CE", 1.0), row("b", "CE", -1.0), row("c", "CE", 0.0)], "p")
    assert -1.0 <= low < high <= 1.0


def test_random_benchmark_keeps_session_and_side():
    pool = [row("a", "CE", 1.0), row("a", "CE", 1.0), row("a", "PE", -5.0), row("b", "CE", -1.0)]
    out = rep.random_pick_benchmark([pool[0]], pool, "p", draws=50)
    assert out["random_mean_r"] == 1.0 and out["share_at_least"] == 1.0   # never drew the PE or the other session


def test_direction_of_every_kind():
    assert lab.direction_of("OPTION", "BUY", "CE") == 1 and lab.direction_of("OPTION", "BUY", "PE") == -1
    assert lab.direction_of("OPTION", "SELL", "CE") == -1 and lab.direction_of("OPTION", "SELL", "PE") == 1
    assert lab.direction_of("EQUITY", "BUY", None) == 1 and lab.direction_of("EQUITY", "SELL", None) == -1


def test_spread_at_entry_prefers_the_quote():
    assert lab.spread_at_entry({"bid": 99, "ask": 101}, "spread 5.0%", 7.0) == pytest.approx(2.0)
    assert lab.spread_at_entry({}, "spread 5.0%", 7.0) == 5.0 and lab.spread_at_entry({}, "", 7.0) == 7.0
    assert lab.spread_at_entry({}, "", None) is None


def test_walk_uses_the_live_lifecycle_and_nets_costs():
    from shared.contracts.ideas_params import load_params
    from option_charges import backtest_costs, load_costs
    entry = datetime(2026, 11, 2, 10, 0, tzinfo=IST)
    bars = [Bar(entry + timedelta(minutes=k), 100, 100.5, 99.5, 100, 10) for k in range(3)]
    bars.append(Bar(entry + timedelta(minutes=3), 100, 100, 89, 90, 10))
    r = {"id": "w", "symbol": "ABC", "family": "STAGED_BREAKOUT", "side": "CE", "entry_at": entry, "card": 100.0, "stop": 90.0,
         "lot": 100, "fill": 100.0, "fill_basis": "FALLBACK", "tradingsymbol": "ABC26NOV100CE", "risk": 10.0}
    out = lab.walk_option(r, bars, [115.0, 120.0, 125.0], load_params(), backtest_costs(load_costs()))
    assert out["exit_type"] == "STOP_HIT" and out["hits"] == 0 and out["net_r"] < -1.0


def recording(day: date, minutes: int, volume=2.0) -> list[Bar]:
    return [candle(day, k, 100, 100, 100, 100, volume, minutes=1) for k in range(minutes)]


def test_index_bars_take_the_recorded_future_volume_and_a_partial_day_has_none(monkeypatch, tmp_path):
    full, partial = date(2026, 10, 30), date(2026, 10, 22)
    source = lab.RecordedBars(tmp_path, [partial.isoformat(), full.isoformat()])
    monkeypatch.setattr(source, "_recorded", lambda name, day: recording(full, 360) if day == full.isoformat() else recording(partial, 95))
    index_bars = [candle(full, k, 100, 100, 100, 100, 0, minutes=5) for k in range(3)] + [candle(partial, 0, 100, 100, 100, 100, 0, minutes=5)]
    index_bars.sort(key=lambda b: b.ts)
    out = {b.ts: b.volume for b in source._with_future_volume("NIFTY_50", index_bars)}
    assert out[index_bars[0].ts] == 0   # 22 Oct: 95 minutes recorded of 360, so no volume, never a small one
    assert [out[b.ts] for b in index_bars[1:]] == [10.0, 10.0, 10.0]   # five minutes of 2 each


def test_a_session_after_the_cache_comes_from_the_archive_then_the_recording(monkeypatch, tmp_path):
    cached, archived, recorded = "2026-11-04", "2026-11-05", "2026-11-06"
    source = lab.RecordedBars(tmp_path, [cached, archived, recorded])
    row = lambda day: [[f"{day}T09:15:00+0530", 1, 1, 1, 1, 5]]
    monkeypatch.setattr(source, "_cached_5m", lambda name: row(cached))
    monkeypatch.setattr(source, "_archive_1m", lambda name: row(archived))
    monkeypatch.setattr(source, "_recorded", lambda name, day: recording(date(2026, 11, 6), 1) if day == recorded else None)
    assert len(source.underlying("ABC")) == 3
    assert source.sources["ABC"] == {cached: lab.KITE, archived: lab.KITE_1M, recorded: lab.RECORDED_LIVE}


def test_every_grid_combination_is_a_named_trial():
    assert len(lab.GRID_VARIANTS) == 54 and len(set(lab.VARIANTS)) == len(lab.VARIANTS) == 57
    assert lab.grid_name(20, 1.5, 1, ((7, 3), (10, 3))) == "EMA9/20|V1.5|X1|ST7,3+10,3|GREEN"
    af.validate_config(lab.grid_config(21, 2.0, 3, ((10, 3),)))
