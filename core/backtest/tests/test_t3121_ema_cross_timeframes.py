"""T-3121 EMA cross on six timeframes, on fixed bars (no file, no network). Pins: 45 is a validated timeframe anchored on the
session open; every timeframe validates with the higher-timeframe extra off; no value at a candle changes when later bars
change; the walk reads only bars after the signal and takes the stop first; the usual-volume arrays equal shared.contracts.slot_volume;
the holdout guard cuts before any candle and refuses a bar past it; nothing marks a holdout spent; session clustering; the
verdict rule; the cut thresholds; every combination is registered."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest.core import holdout_once
from backtest.core.data import resample
from backtest.tools import ema_cross_timeframes_study as study
from shared.contracts.slot_volume import build_slot_profile, slot_of
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts import indicators as ind

DAY = date(2026, 11, 2)
STRADDLE = date(2024, 4, 15)   # T-3317: synthetic days on both sides of the pinned research holdout start


def bars_of(days: int = 12, start=DAY, seed: int = 1, volume: float = 1000.0) -> list[Bar]:
    """A wandering 5-minute series, Monday to Friday, 75 bars a day."""
    rng = np.random.default_rng(seed)
    out, price, day = [], 100.0, start
    while len(out) < days * 75:
        if day.weekday() < 5:
            for k in range(75):
                at = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k)
                step = float(rng.normal(0, 0.25))
                close = price + step
                out.append(Bar(at, price, max(price, close) + 0.1, min(price, close) - 0.1, close, volume + float(rng.integers(0, 500))))
                price = close
        day += timedelta(days=1)
    return out


def equal(a: np.ndarray, b: np.ndarray) -> bool:
    return bool(np.array_equal(a, b, equal_nan=True))


# ------------------------------------------------------------------------------------------- the timeframe setting

@pytest.mark.parametrize("tf", [5, 10, 15, 30, 45, 60])
def test_every_timeframe_validates_with_the_default_extras(tf):
    assert af.validate_config({"timeframe_minutes": tf})["timeframe_minutes"] == tf


@pytest.mark.parametrize("tf", [1, 7, 20, 90])
def test_other_timeframes_are_refused(tf):
    with pytest.raises(af.ConfigError) as caught:
        af.validate_config({"timeframe_minutes": tf})
    assert "timeframe_minutes" in str(caught.value) and "45" in str(caught.value)


def test_the_higher_timeframe_extra_must_still_be_above_the_timeframe_when_on():
    with pytest.raises(af.ConfigError, match="higher_timeframe"):
        af.validate_config({"timeframe_minutes": 60, "extras": {"higher_timeframe": {"enabled": True, "minutes": 60}}})
    assert af.validate_config({"timeframe_minutes": 45, "extras": {"higher_timeframe": {"enabled": True, "minutes": 60}}})


def test_a_45_minute_candle_is_anchored_on_the_session_open_with_a_stub_at_the_end():
    rows = resample(bars_of(1), 45)
    assert [c.ts.strftime("%H:%M") for c in rows] == ["09:15", "10:00", "10:45", "11:30", "12:15", "13:00", "13:45", "14:30", "15:15"]
    bars = bars_of(1)
    assert rows[0].open == bars[0].open and rows[0].close == bars[8].close     # nine 5-minute bars
    assert rows[-1].close == bars[-1].close


def test_the_evaluator_reads_a_45_minute_cross_on_closed_candles_only():
    closes = [100 - 0.5 * k for k in range(40)] + [120 + k for k in range(4)]
    rows = []
    for k, c in enumerate(closes):
        at = datetime(2026, 11, 2, 9, 15, tzinfo=IST) + timedelta(days=k // 8, minutes=45 * (k % 8))
        rows.append(Bar(at, c, c + 0.5, c - 0.5, c, 1000.0))
    cfg = af.validate_config(study.cross_config(45, 20))
    at = rows[40].ts + timedelta(minutes=45)
    got = af.evaluate_idea(af.IdeaFacts("i", "X", 1, at), rows, cfg)
    later = rows[:41] + [Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 1.0) for b in rows[41:]]
    assert got == af.evaluate_idea(af.IdeaFacts("i", "X", 1, at), later, cfg)


# ------------------------------------------------------------------------------------------- the one cross definition

@pytest.mark.parametrize("prev,now,bull,bear", [(-1.0, 1.0, True, False), (0.0, 1.0, True, False), (1.0, -1.0, False, True),
                                                (0.0, -1.0, False, True), (1.0, 2.0, False, False), (-1.0, 0.0, False, False),
                                                (0.0, 0.0, False, False), (float("nan"), 1.0, False, False)])
def test_the_owners_rule_on_floats_and_arrays(prev, now, bull, bear):
    assert bool(af.crossed(1, prev, now)) is bull and bool(af.crossed(-1, prev, now)) is bear
    assert bool(af.crossed(1, np.array([prev]), np.array([now]))[0]) is bull


def test_the_condition_says_aligned_from_the_exact_values_not_the_rounded_ones():
    closes = [100.0] * 20 + [100.000001]        # the first closed candle where fast is a hair above slow
    rows = [Bar(datetime(2026, 11, 2, 9, 15, tzinfo=IST) + timedelta(minutes=15 * k), c, c, c, c, 1000.0) for k, c in enumerate(closes)]
    at = rows[-1].ts + timedelta(minutes=15)
    cfg = af.validate_config(study.cross_config(15, 1))
    got = af.evaluate_idea(af.IdeaFacts("i", "X", 1, at), rows, cfg)
    value = next(c for c in got["conditions"] if c["key"] == "ema_cross")["value"]
    assert value["fast"] == value["slow"] and value["aligned"] is True and got["verdict"] == af.QUALIFIES


def test_the_replay_events_and_the_idea_evaluator_see_the_same_crosses():
    assert ec.crossed is af.crossed
    bars = bars_of(12, seed=11)
    fr = ec.build_frame(bars, 15)
    up, down = ec.crosses(fr)
    cfg = af.validate_config(study.cross_config(15, 1))
    closed = resample(bars, 15)
    for i in range(25, len(closed) - 1):
        at = closed[i].ts + timedelta(minutes=15)
        for d, found in ((1, up), (-1, down)):
            got = af.evaluate_idea(af.IdeaFacts("i", "X", d, at), bars, cfg)["verdict"] == af.QUALIFIES
            assert got == (i in found), (i, d)


# ------------------------------------------------------------------------------------------- an index has no traded volume

def _index_case():
    closes = [100 - 0.5 * k for k in range(30)] + [100 + 3 * k for k in range(1, 4)]
    rows = [Bar(datetime(2026, 11, 2, 9, 15, tzinfo=IST) + timedelta(days=k // 25, minutes=15 * (k % 25)), c, c + 0.5, c - 0.5, c, 0.0)
            for k, c in enumerate(closes)]
    return rows, rows[-1].ts + timedelta(minutes=15)


def test_the_index_volume_setting_is_off_by_default_and_validated():
    assert af.validate_config({})["volume"]["index_volume"] == "off"
    assert af.validate_config({"volume": {"index_volume": "future"}})["volume"]["index_volume"] == "future"
    with pytest.raises(af.ConfigError, match="index_volume"):
        af.validate_config({"volume": {"index_volume": "spot"}})


def test_an_index_with_the_rule_off_has_no_volume_condition_at_all():
    rows, at = _index_case()
    got = af.evaluate_idea(af.IdeaFacts("i", "NIFTY", 1, at, is_index=True), rows, af.validate_config({"ema": {"cross_within_bars": 20}}))
    assert "volume" not in {c["key"] for c in got["conditions"]} and "volume" not in got["no_data"] and "volume" not in got["failed"]


def test_an_index_on_future_volume_with_none_recorded_is_no_data_never_a_pass():
    rows, at = _index_case()
    cfg = af.validate_config({"ema": {"cross_within_bars": 20}, "volume": {"index_volume": "future"}})
    got = af.evaluate_idea(af.IdeaFacts("i", "NIFTY", 1, at, is_index=True), rows, cfg)
    assert "volume" in got["no_data"] and got["verdict"] != af.QUALIFIES


def test_a_stock_keeps_the_volume_rule_whatever_the_index_setting_says():
    rows, at = _index_case()
    got = af.evaluate_idea(af.IdeaFacts("i", "X", 1, at), rows, af.validate_config({"ema": {"cross_within_bars": 20}}))
    assert "volume" in {c["key"] for c in got["conditions"]}


def test_the_form_offers_the_index_volume_setting():
    from backtest import setup_view
    fields = [f for g in setup_view.form_fields() for f in g["fields"]]
    assert [c["value"] for c in next(f for f in fields if f["path"] == "volume.index_volume")["choices"]] == ["off", "future"]


# ------------------------------------------------------------------------------------------- DEMA

def test_dema_against_values_worked_by_hand():
    # EMA(2), alpha 2/3, seed the mean of the first 2: -, 3, 6.3333, 4.7778, 2.9259. EMA of that, seed (3 + 6.3333) / 2 = 4.6667,
    # then 4.7407, 3.5309. DEMA = 2 x first - second: 8.0, 4.8148, 2.3210.
    got = ind.dema([2.0, 4.0, 8.0, 4.0, 2.0], 2)
    assert got[:2] == [None, None]
    assert got[2:] == pytest.approx([8.0, 4.8148, 2.3210], abs=1e-3)


def test_dema_tracks_a_straight_line_and_waits_for_its_warm_up():
    line = ind.dema([float(k) for k in range(30)], 5)
    assert all(v is None for v in line[:8]) and line[8] is not None
    assert line[8:] == pytest.approx([float(k) for k in range(8, 30)])
    assert ind.dema([1.0, 2.0], 5) == [None, None]


def test_the_average_setting_is_validated_and_defaults_to_ema():
    assert af.validate_config({})["ema"]["average"] == "EMA"
    assert af.validate_config({"ema": {"average": "DEMA", "fast": 10}})["ema"]["fast"] == 10
    with pytest.raises(af.ConfigError, match="ema.average"):
        af.validate_config({"ema": {"average": "SMA"}})


def test_the_form_offers_the_average():
    from backtest import setup_view
    fields = [f for g in setup_view.form_fields() for f in g["fields"]]
    assert [c["value"] for c in next(f for f in fields if f["path"] == "ema.average")["choices"]] == ["EMA", "DEMA"]


def test_the_engine_and_the_replay_see_the_same_dema_crosses_with_the_same_rule():
    bars = bars_of(12, seed=31)
    fr = ec.with_average(ec.build_frame(bars, 15), "DEMA10/20")
    up, down = ec.crosses(fr)
    assert len(up) and len(down)
    cfg = af.validate_config(study.cross_config(15, 1, False, "DEMA10/20"))
    closed = resample(bars, 15)
    for i in range(45, len(closed) - 1):
        at = closed[i].ts + timedelta(minutes=15)
        for d, found in ((1, up), (-1, down)):
            assert (af.evaluate_idea(af.IdeaFacts("i", "X", d, at), bars, cfg)["verdict"] == af.QUALIFIES) == (i in found), (i, d)


def test_dema_lines_read_no_future_bar():
    bars = bars_of(10)
    cut = len(bars) * 3 // 4
    poisoned = bars[:cut] + [Bar(b.ts, b.open * 50, b.high * 50, b.low * 50, b.close * 50, 1.0) for b in bars[cut:]]
    clean, dirty = ec.build_frame(bars, 15), ec.build_frame(poisoned, 15)
    closed = int(np.searchsorted(clean.close_at, int(bars[cut].ts.timestamp()) // 60, "right"))
    assert equal(clean.dema_fast[:closed], dirty.dema_fast[:closed]) and equal(clean.dema_slow[:closed], dirty.dema_slow[:closed])


def test_nearest_lead_and_whipsaw():
    idx = np.array([10, 20, 30])
    got = ec.nearest_lead(idx, np.array([8, 23, 99]))
    assert got[0] == 2 and got[1] == -3 and np.isnan(got[2])        # + the other came first, - it came later, none in 6
    assert list(ec.whipsawed(np.array([10, 20]), np.array([10, 14, 20, 40]))) == [1.0, 0.0]


# ------------------------------------------------------------------------------------------- the Supertrend floor

@pytest.mark.parametrize("tf,expected", [(5, 15), (10, 15), (15, 15), (30, 30), (45, 45), (60, 60)])
def test_supertrend_is_read_on_the_signal_timeframe_floored_at_15(tf, expected):
    assert af.supertrend_timeframe(tf) == expected
    assert af.validate_config({"timeframe_minutes": tf})["supertrend"]["min_timeframe_minutes"] == 15


@pytest.mark.parametrize("value", [5, 10, 14, 20, 90, "15", None, True])
def test_the_supertrend_floor_refuses_anything_else(value):
    with pytest.raises(af.ConfigError, match="min_timeframe_minutes"):
        af.validate_config({"supertrend": {"min_timeframe_minutes": value}})


def test_the_supertrend_floor_can_be_raised_and_the_longer_candle_wins():
    assert af.supertrend_timeframe(15, 30) == 30 and af.supertrend_timeframe(60, 30) == 60
    assert af.validate_config({"supertrend": {"min_timeframe_minutes": 60}})["supertrend"]["min_timeframe_minutes"] == 60


def _st_key(result, name="7_3"):
    return next(c for c in result["conditions"] if c["key"] == f"supertrend_{name}_green")


def test_a_5_minute_idea_checks_supertrend_on_closed_15_minute_candles():
    bars = bars_of(12, seed=21)
    at = bars[len(bars) - 40].ts + timedelta(minutes=2)    # inside a 5-minute candle and inside a 15-minute candle
    cfg5 = af.validate_config({"timeframe_minutes": 5, "volume": {"enabled": False}})
    cfg15 = af.validate_config({"timeframe_minutes": 15, "volume": {"enabled": False}})
    idea = af.IdeaFacts("i", "X", 1, at)
    assert _st_key(af.evaluate_idea(idea, bars, cfg5))["value"] == _st_key(af.evaluate_idea(idea, bars, cfg15))["value"]


def test_the_engine_supertrend_does_not_change_with_later_bars_or_the_unclosed_15_minute_candle():
    bars = bars_of(12, seed=22)
    i = next(k for k in range(len(bars) - 40, len(bars)) if bars[k].ts.minute % 15 == 5)   # one 5-minute bar into a 15-minute candle
    at = bars[i].ts + timedelta(minutes=5)
    cfg = af.validate_config({"timeframe_minutes": 5, "volume": {"enabled": False}})
    idea = af.IdeaFacts("i", "X", 1, at)
    clean = _st_key(af.evaluate_idea(idea, bars, cfg))
    poison = bars[:i - 1] + [Bar(b.ts, 1.0, 1e6, 0.5, 2.0, 1.0) for b in bars[i - 1:]]   # the 15-minute candle still open, and all later
    # the 5-minute bars of the open 15-minute candle change: its Supertrend must not be read
    assert _st_key(af.evaluate_idea(idea, poison, cfg))["value"] == clean["value"]


def test_replay_features_read_supertrend_on_the_floor_with_no_look_ahead():
    bars = bars_of(14, seed=23)
    frames = {tf: ec.build_frame(bars, tf) for tf in af.TIMEFRAMES}
    fr5, fr15 = frames[5], frames[15]
    idx = np.arange(200, len(fr5.c))
    st7, st10 = ec.supertrend_read(frames, 5, idx)
    for k, i in zip(idx, range(len(idx))):
        j = int(np.searchsorted(fr15.close_at, fr5.close_at[k], "right")) - 1
        assert fr15.close_at[j] <= fr5.close_at[k]             # that 15-minute candle had closed by the signal
        assert equal(np.array([st7[i]]), np.array([fr15.st7[j]])) and equal(np.array([st10[i]]), np.array([fr15.st10[j]]))
    own7, own10 = ec.supertrend_read(frames, 30, np.arange(50, 60))
    assert equal(own7, frames[30].st7[50:60]) and equal(own10, frames[30].st10[50:60])


def test_the_form_offers_the_supertrend_floor():
    from backtest import setup_view
    fields = [f for g in setup_view.form_fields() for f in g["fields"]]
    field = next(f for f in fields if f["path"] == "supertrend.min_timeframe_minutes")
    assert [c["value"] for c in field["choices"]] == [15, 30, 45, 60]


# ------------------------------------------------------------------------------------------- no future bars

@pytest.mark.parametrize("tf", [5, 15, 45, 60])
def test_no_value_at_a_candle_changes_when_later_bars_change(tf):
    bars = bars_of(10)
    cut = len(bars) * 3 // 4
    poisoned = bars[:cut] + [Bar(b.ts, b.open * 50, b.high * 50, b.low * 50, b.close * 50, 9e9) for b in bars[cut:]]
    clean, dirty = ec.build_frame(bars, tf), ec.build_frame(poisoned, tf)
    closed = int(np.searchsorted(clean.close_at, int(bars[cut].ts.timestamp()) // 60, "right"))
    assert closed > 10
    for name in ("c", "fast", "slow", "atr", "rsi", "hist", "st7", "st10", "adx", "vwap", "rvol", "squeeze"):
        assert equal(getattr(clean, name)[:closed], getattr(dirty, name)[:closed]), name


def test_day_facts_are_known_before_the_day():
    bars = bars_of(30)
    facts = ec.build_days(bars)
    last_day = ec.stamps(bars)[1][-1]
    cut = [b for b in bars if ec.stamps([b])[1][0] < last_day]
    earlier = ec.build_days(cut + [b for b in bars if ec.stamps([b])[1][0] == last_day][:1])
    assert facts.daily_sign[-1] == earlier.daily_sign[-1] and facts.prev_close[-1] == earlier.prev_close[-1]


def test_walk_enters_after_the_signal_and_takes_the_stop_first():
    day = ec.to_day(DAY)
    bars = [Bar(datetime(2026, 11, 2, 10, 0, tzinfo=IST) + timedelta(minutes=5 * k), o, h, l, c, 1.0) for k, (o, h, l, c) in enumerate(
        [(1000, 1000, 1000, 1000), (100, 101, 99, 100), (100, 103, 99.5, 102), (102, 110, 101, 109)])]
    base = ec.build_base(bars)
    signal = np.array([int(bars[1].ts.timestamp()) // 60])     # the candle that closed when bar 1 opened
    got = ec.walk(base, signal, np.array([day]), np.array([4.0]), np.array([1]), 5, 15 * 60 + 15)
    assert got["valid"][0] and got["entry"][0] == 100           # never bar 0
    assert got["r"][0] == 2.0 and got["hit2"][0] == 1 and got["hit1"][0] == 1 and got["stopped"][0] == 0
    touch = [Bar(bars[1].ts, 100, 110, 90, 100, 1.0)]
    got = ec.walk(ec.build_base(touch), signal, np.array([day]), np.array([4.0]), np.array([1]), 5, 15 * 60 + 15)
    assert got["r"][0] == -1.0 and got["stopped"][0] == 1 and got["hit2"][0] == 0
    short = ec.walk(base, signal, np.array([day]), np.array([4.0]), np.array([-1]), 5, 15 * 60 + 15)
    assert short["r"][0] == -1.0                               # the mirror: the high reaches 1 ATR against it


def test_walk_refuses_a_signal_with_no_bar_left_in_the_session():
    bars = bars_of(2)
    base = ec.build_base(bars)
    day = ec.stamps(bars)[1][0]
    late = int(bars[74].ts.timestamp()) // 60 + 5        # the session's last bar has closed
    got = ec.walk(base, np.array([late]), np.array([day]), np.array([1.0]), np.array([1]), 5, 15 * 60 + 15)
    assert not got["valid"][0]


def test_events_are_the_same_with_later_bars_poisoned():
    bars, nifty = bars_of(40, seed=2), bars_of(40, seed=3)
    cut = ec.stamps(bars)[1] < ec.stamps(bars)[1][-1]
    keep = int(cut.sum())
    table = _table()
    dirty = bars[:keep] + [Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 9e9) for b in bars[keep:]]
    clean_e, _ = study.symbol_events(bars, ec.Reference(nifty), table, "RELIANCE", 15 * 60 + 15)
    dirty_e, _ = study.symbol_events(dirty, ec.Reference(nifty), table, "RELIANCE", 15 * 60 + 15)
    last = ec.stamps(bars)[1][-1]
    for name in ("day", "tf", "dir", "kind", "r", "mfe", "mae", "adx", "rvol", "multi"):
        assert equal(clean_e[name][clean_e["day"] < last], dirty_e[name][dirty_e["day"] < last]), name


def _table():
    table = study.DayTable.__new__(study.DayTable)
    table.vix_days, table.vix = np.array([], dtype=np.int64), np.array([], dtype=float)
    table.columns = lambda days, root: {"regime": np.zeros(len(days)), "dte": np.zeros(len(days)), "vix": np.full(len(days), 15.0)}
    return table


# ------------------------------------------------------------------------------------------- pullback

def test_the_first_pullback_is_after_the_cross_and_before_the_next():
    bars = bars_of(20, seed=5)
    fr = ec.build_frame(bars, 15)
    up, down = ec.crosses(fr)
    assert len(up) and len(down)
    idx, sides = ec.pullbacks(fr, up, down)
    every = np.sort(np.concatenate((up, down)))
    assert len(idx) and set(np.unique(sides)) <= {1, -1}
    for i, s in zip(idx, sides):
        before = every[every < i][-1]
        assert (before in up) == (s == 1) and i - before <= ec.PULLBACK_MAX_BARS
        assert (fr.l[i] <= fr.fast[i]) if s > 0 else (fr.h[i] >= fr.fast[i])


# ------------------------------------------------------------------------------------------- usual volume

@pytest.mark.parametrize("tf", [15, 45])
def test_usual_volume_equals_the_repo_profile(tf):
    rows = resample(bars_of(16, seed=7), tf)
    ts, day = ec.stamps(rows)
    got = ec.slot_ratios(day, ec.clock(ts), np.array([float(b.volume) for b in rows]), tf)
    days = sorted({b.session for b in rows})
    for i in (len(rows) - 1, len(rows) - 12, len(rows) // 2, 3):
        b = rows[i]
        profile = build_slot_profile([r for r in rows if r.session < b.session], b.session, tf, ec.SLOT_SESSIONS, ec.SLOT_MIN_SESSIONS)
        usual = profile.avg.get(slot_of(b.ts, tf)) if profile else None
        if usual:
            assert got[i] == pytest.approx(b.volume / usual)
        else:
            assert np.isnan(got[i])
    assert len(days) == 16


# ------------------------------------------------------------------------------------------- the holdout guard

def test_the_holdout_never_reaches_a_candle():
    bars = bars_of(20, start=STRADDLE)   # T-3317: the pinned research holdout start is 2024-04-30
    days = sorted({b.ts.date().isoformat() for b in bars})
    windows = study.development_windows(days)
    assert windows["holdout_from"] and windows["development"]
    kept = study.development_bars(bars, windows["development"], windows["holdout_from"])
    assert kept and max(b.ts.date().isoformat() for b in kept) < windows["holdout_from"]
    assert {b.ts.date().isoformat() for b in kept} == windows["development"]


def test_a_holdout_bar_is_refused():
    bars = bars_of(4)
    days = sorted({b.ts.date().isoformat() for b in bars})
    with pytest.raises(study.HoldoutReadError):
        study.development_bars(bars, set(days), days[-1])


def test_results_do_not_depend_on_the_holdout():
    nifty = bars_of(40, start=STRADDLE, seed=3)
    days = sorted({b.ts.date().isoformat() for b in nifty})
    windows = study.study_windows(nifty)
    poison = [Bar(b.ts, 1.0, 1e6, 0.5, 2.0, 9e9) if b.ts.date().isoformat() >= windows["holdout_from"] else b for b in nifty]
    a = study.development_bars(nifty, windows["development"], windows["holdout_from"])
    b = study.development_bars(poison, study.study_windows(poison)["development"], windows["holdout_from"])
    assert a == b and len(days) == 40


def test_the_study_spends_no_holdout():
    text = Path(study.__file__).read_text(encoding="utf-8")
    assert "marker" not in text and "--holdout" not in text
    written = json.loads(study.PREREG.read_text(encoding="utf-8"))
    digest = holdout_once.digest(study.PREREG)
    assert digest not in {r.get("digest") for r in holdout_once.ledger_rows(study.PREREG.parents[1] / "holdout_spent.jsonl")}
    assert "no holdout spent" in written["layers_never_blended"]["B"]


# ------------------------------------------------------------------------------------------- tests and verdicts

def test_session_clustering_counts_a_session_once():
    day = np.array([1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3])
    y = np.array([1.0] * 4 + [-1.0] * 4 + [1.0] * 4)
    many = ec.Cell(np.tile(y, 10), np.tile(day, 10) + np.repeat(np.arange(10) * 0, 12))
    one = ec.Cell(y, day).mean()
    assert one["n"] == 12 and one["sessions"] == 3 and one["mean"] == pytest.approx(1 / 3)
    independent = ec.Cell(y, np.arange(12)).mean()
    assert one["se"] > independent["se"]                      # four correlated events are one bet, not four
    assert many.mean()["sessions"] == 3


def test_lift_of_a_condition_against_the_rest():
    y = np.array([2.0, 2.0, -1.0, -1.0, 1.0, 1.5, 0.0, -0.5])
    day = np.array([1, 2, 1, 2, 3, 4, 3, 4])
    yes = np.array([True, True, False, False, True, True, False, False])
    got = ec.Cell(y, day).lift(yes, ~yes)
    assert got["diff"] == pytest.approx(1.625 - (-0.625)) and got["n"] == 4 and got["other_n"] == 4 and got["p"] is not None


LINE = {"n": 300, "sessions": 50, "mean": 0.1, "other_mean": 0.0, "diff": 0.1}


def test_the_verdict_rule():
    assert ec.judge(LINE, LINE, 0.01, 0.01, 0.1, 200, 40) == ec.HOLDS_AND_PAYS
    assert ec.judge(LINE, {**LINE, "mean": -0.1}, 0.01, 0.01, 0.1, 200, 40) == ec.HOLDS
    assert ec.judge(LINE, {**LINE, "diff": -0.1}, 0.01, 0.01, 0.1, 200, 40) == ec.NOT_HELD     # did not hold later
    assert ec.judge(LINE, LINE, 0.5, 0.01, 0.1, 200, 40) == ec.NOT_HELD                        # failed the correction
    assert ec.judge(LINE, LINE, 0.01, None, 0.1, 200, 40) == ec.NOT_HELD
    assert ec.judge(LINE, {**LINE, "n": 199}, 0.01, 0.01, 0.1, 200, 40) == ec.CANNOT_TELL      # below the minimum
    assert ec.judge({**LINE, "sessions": 39}, LINE, 0.01, 0.01, 0.1, 200, 40) == ec.CANNOT_TELL


def test_a_too_small_test_still_counts_in_the_correction():
    p = {"early": {"n": 300, "sessions": 50, "p": 0.04, "diff": 0.2, "mean": 0.2}, "late": {"n": 300, "sessions": 50, "p": 0.01, "diff": 0.2, "mean": 0.2}}
    small = {"early": {"n": 3, "sessions": 2, "p": 0.0001, "diff": 1.0, "mean": 1.0}, "late": {"n": 3, "sessions": 2, "p": 0.0001, "diff": 1.0, "mean": 1.0}}
    alone = [{**p}]
    study.apply_correction(alone, 0.1, 200, 40)
    assert alone[0]["verdict"] == ec.HOLDS_AND_PAYS
    crowded = [{**p}] + [{**small} for _ in range(9)]
    outcome = study.apply_correction(crowded, 0.1, 200, 40)
    assert crowded[0]["verdict"] == ec.NOT_HELD and crowded[1]["verdict"] == ec.CANNOT_TELL
    assert outcome["comparisons"] == 10


def _event(**kw) -> dict:
    base = {name: np.array([np.nan]) for name in study.FEATURE_COLUMNS}
    base.update({k: np.array([float(v)]) for k, v in kw.items()})
    base["mins"] = np.array([float(kw.get("mins", 100))])
    base["weekday"] = np.array([float(kw.get("weekday", 0))])
    base["multi"] = np.array([float(kw.get("multi", 0))])
    base["regime"] = np.array([float(kw.get("regime", -1))])
    base["dte"] = np.array([float(kw.get("dte", -1))])
    return base


@pytest.mark.parametrize("cut,kw,label", [
    ("time of day", {"mins": 0}, "first 45 min"), ("time of day", {"mins": 45}, "10:00-11:30"),
    ("time of day", {"mins": 315}, "13:30-14:30"), ("time of day", {"mins": 316}, "after 14:30"),
    ("NIFTY today vs the trade", {"nifty": -0.5}, "against >=0.5 %"), ("NIFTY today vs the trade", {"nifty": 0.0}, "flat"),
    ("NIFTY today vs the trade", {"nifty": 0.5}, "with >=0.5 %"), ("gap at the open", {"gap": 0.5}, "with >=0.5 %"),
    ("days to expiry", {"dte": 1}, "0-1"), ("days to expiry", {"dte": 8}, "8+"), ("VIX, previous close", {"vix": 14}, "14-18"),
    ("trend age, bars since last cross", {"age": 3}, "up to 3"), ("trend age, bars since last cross", {"age": 31}, "over 30"),
    ("volume vs usual at this time", {"rvol": 1.5}, "1.5-2.5x"), ("ADX", {"adx": 20}, "20-30"),
    ("RSI, mirrored for a fall", {"rsi": 70}, "50-70"), ("VWAP", {"vwap": 1}, "right side"), ("VWAP", {"vwap": -1}, "wrong side"),
    ("Bollinger squeeze before", {"squeeze": 1}, "yes"), ("other timeframes crossing", {"multi": 2}, "two or more"),
    ("NIFTY daily regime", {"regime": 2}, "TREND_DOWN"), ("cross of the day", {"first": 1}, "first"), ("day of week", {"weekday": 4}, "Fri")])
def test_cut_levels(cut, kw, label):
    code = ec.cuts(_event(**kw))[cut][0]
    assert ec.CUT_LEVELS[cut][code] == label


def test_an_unknown_value_is_no_level_never_a_pass():
    codes = ec.cuts(_event())
    for cut in ("VIX, previous close", "ADX", "VWAP", "strength vs NIFTY", "days to expiry", "NIFTY daily regime"):
        assert codes[cut][0] == -1, cut
    passes, known = ec.condition_mask(codes, "ADX>=20")
    assert not passes[0] and not known[0]


def test_net_takes_the_cost_of_a_small_atr_harder():
    assert ec.net_r(np.array([0.0]), np.array([0.07]))[0] == pytest.approx(-1.0)
    assert ec.net_r(np.array([0.0]), np.array([0.7]))[0] == pytest.approx(-0.1)


# ------------------------------------------------------------------------------------------- the register

def test_every_combination_is_registered_and_counted():
    rows = study.registered_variants()
    names = [r[2] for r in rows]
    assert len(names) == len(set(names))
    assert {r[1] for r in rows} == {"REAL_OPTION", "UNDERLYING_REPLAY"}
    assert "B|EMA9/20|STOCK|45m|breakdown|CROSS_VS_CONTROL" in names and "A|EMA9/20|5m|breakout|WITHIN=LAST_HOUR" in names
    assert "B|DEMA10/20|INDEX|60m|breakout|PAIRS" in names and "B|DEMA10/20|STOCK|15m|breakdown|CUT=ADX" in names
    assert "B|STOCK|15m|breakout|DEMA_VS_EMA" in names and "A|15m|breakdown|DEMA_VS_EMA" in names
    assert "A|DEMA10/20|5m|breakout|WITHIN=1|ST_BOTH" in names
    counted = study.comparison_count()
    per_cell = 2 + sum(len(v) for v in ec.CUT_LEVELS.values()) + 136
    assert counted["comparisons"]["UNDERLYING_REPLAY"] == 24 * (2 * per_cell + 1)


def test_the_win_line_counts_a_win_on_net_r():
    y = np.array([1.0, -1.0, -0.5, 2.0])
    g = ec.win_line(y, np.array([1, 1, 2, 2]))
    assert g["n"] == 4 and g["sessions"] == 2 and g["win_pct"] == 50.0
    assert g["avg_win"] == 1.5 and g["avg_loss"] == -0.75 and g["net_r"] == 0.375
    assert ec.win_line(np.array([]), np.array([])) == {"n": 0}


def test_shards_cover_every_symbol_once():
    names = list(range(23))
    parts = [study.shard_of(names, f"{k}/5") for k in range(5)]
    assert sorted(x for p in parts for x in p) == names and study.shard_of(names, None) == names


def test_the_register_gets_one_row_per_family_and_layer_carrying_every_comparison():
    rows = study.register_rows()
    assert len(rows) == 8 and {r["family"] for r in rows} == {"EMA_CROSS_TF_BREAKOUT", "EMA_CROSS_TF_BREAKDOWN", "DEMA_CROSS_TF_BREAKOUT", "DEMA_CROSS_TF_BREAKDOWN"}
    assert sum(r["comparisons"] for r in rows) == study.comparison_count()["total_comparisons"]
    assert all(r["exploratory"] for r in rows)


def test_last_hour_is_about_one_clock_hour():
    assert [study.last_hour_bars(tf) for tf in af.TIMEFRAMES] == [12, 6, 4, 2, 2, 1]


def test_the_report_runs_end_to_end_on_fixed_bars(tmp_path):
    events, control = [], []
    nifty = ec.Reference(bars_of(60, seed=41))
    for group, seed in ((0, 42), (1, 43)):
        e, c = study.symbol_events(bars_of(60, seed=seed), nifty, _table(), "RELIANCE", 15 * 60 + 15)
        e["group"], c["group"] = np.full(len(e["day"]), group, dtype=np.int8), np.full(len(c["day"]), group, dtype=np.int8)
        events.append(e)
        control.append(c)
    ev = {k: np.concatenate([x[k] for x in events]) for k in events[0]}
    ctrl = {k: np.concatenate([x[k] for x in control]) for k in control[0]}
    assert set(np.unique(ev["avg"])) == {0, 1} and set(np.unique(ev["kind"])) == {ec.KIND_CROSS, ec.KIND_PULLBACK}
    b = study.analyse_b(ev, ctrl, 0.1, 1, 1)
    meta = {"windows": {"range": [], "development": 1, "selection": 1, "later": 0, "holdout_from": "x", "embargo": 2, "short_sessions_left_out": 0},
            "symbols": [], "no_bars": []}
    b.update(q=0.1, min_n=1, min_sessions=1)
    text = "\n".join(study.text_b(b, meta))
    assert "EMA 9/20 AGAINST DEMA 10/20" in text and "SUPERTREND RULE, DEMA10/20" in text
    assert b["correction"]["comparisons"] >= 24
    wins = study.win_table_b({**ev, "sym": np.where(ev["group"] == 0, 0, 1)}, {"symbols": [{"symbol": "NIFTY 50"}, {"symbol": "X"}]}, 10 ** 9)
    assert wins["EMA9/20|cross alone|15|breakout|NIFTY"]["n"] > 0 and wins["EMA9/20|owner's setup|15|breakout|INDEX"]["n"] >= 0
    assert "BANKNIFTY" not in " ".join(wins) and "win %" in "\n".join(study.text_wins_b(wins))
    assert json.dumps({k: b[k] for k in ("cells", "side_by_side", "correction")}, default=str)
