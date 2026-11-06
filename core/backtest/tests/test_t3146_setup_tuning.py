"""T-3146 tuning on fixed rows, no files. Pins: an idea is the first passing candle of a cross, as the engine reads cross_within_bars; the exit grid agrees with the study's walk at its
own stop and target; a bar touching both counts as the stop; choosing reads the training years only and prefers a plateau to a lone peak; the shuffle stays inside a session; the
presets load in the engine."""
from datetime import date

import numpy as np
import pytest

from backtest import alert_filter as af
from backtest import ema_cross_cuts as ec
from backtest.tools import setup_search as ss
from backtest.tools import setup_tuning as st


def base_of(highs, lows, closes, day=20000):
    n = len(highs)
    ts = (day * 1440 - ec.IST_OFFSET_MINUTES + 9 * 60 + 15) + np.arange(n) * 5
    return ec.Base(ts.astype(np.int64), np.full(n, day, dtype=np.int64), np.array(closes, dtype=float), np.array(highs, dtype=float), np.array(lows, dtype=float), np.array(closes, dtype=float)), ts


def test_the_exit_grid_equals_the_study_walk_at_its_own_stop_and_target():
    rng = np.random.default_rng(3)
    closes = 100 + np.cumsum(rng.normal(0, 0.4, 70))
    base, ts = base_of(closes + 0.3, closes - 0.3, closes)
    close_at = ts[[3, 10, 20, 40]].astype(np.int64)
    day, atr, dirs = np.full(4, 20000), np.full(4, 0.8), np.array([1, -1, 1, -1])
    exit_minute = 15 * 60
    grid = st.walk_grid(base, close_at, day, atr, dirs, 15, exit_minute)
    walk = ec.walk(base, close_at, day, atr, dirs, 15, exit_minute)
    assert grid["valid"].tolist() == walk["valid"].tolist()
    assert grid["y"][:, st.CENTRE] == pytest.approx(walk["r"][walk["valid"]].astype(float), abs=1e-5)


def test_a_bar_touching_both_counts_as_the_stop_at_every_size():
    base, ts = base_of([100, 110, 100], [100, 90, 100], [100, 100, 100])
    grid = st.walk_grid(base, ts[[0]].astype(np.int64), np.array([20000]), np.array([1.0]), np.array([1]), 15, 15 * 60)
    for i, col in enumerate(st.COLUMNS):
        if col["trail"] is None and col["horizon"] is None and col["target"] is not None:
            assert grid["y"][0, i] == pytest.approx(-col["stop"])


def test_a_trail_never_uses_the_high_of_its_own_bar():
    base, ts = base_of([100, 103, 103, 103], [100, 100, 100.6, 100.6], [100, 102, 102, 101])
    grid = st.walk_grid(base, ts[[0]].astype(np.int64), np.array([20000]), np.array([1.0]), np.array([1]), 15, 15 * 60)
    trail_col = next(i for i, c in enumerate(st.COLUMNS) if c["trail"] == 1.0)
    # the bar that makes +3 also touches +0: the stop is still -1 there, so it survives; the next bar trails at +2 and is taken there
    assert grid["y"][0, trail_col] == pytest.approx(2.0)


def test_an_idea_is_the_first_passing_candle_of_each_cross():
    cross = np.array([7, 7, 7, 9, 9, 11], dtype=np.int64)
    mask = np.array([False, True, True, True, True, False])
    assert st.first_of_cross(cross, mask).tolist() == [1, 3]


def rows_for(net_by_option, trades=200):
    """Five options of one ordered setting with a known net R, all years."""
    rows = {"adx": [], "day": [], "age": [], "sid_cross": []}
    y = []
    k = 0
    start = ec.to_day(date(2016, 1, 4))
    for v, net in zip((20.0, 22.5, 25.0, 27.5, 30.0), net_by_option):
        for i in range(trades):
            rows["adx"].append(v)
            rows["day"].append(start + (i * 3287) // trades)
            rows["age"].append(0)
            rows["sid_cross"].append(k)
            y.append(net)
            k += 1
    out = {a: np.array(b) for a, b in rows.items()}
    out["y"] = np.repeat(np.array(y, dtype=np.float16)[:, None], len(st.COLUMNS), axis=1)
    return out


def scorer_for(net_by_option):
    rows = rows_for(net_by_option)
    line = st.Line(rows, np.zeros(len(rows["day"]), dtype=np.float32), np.zeros(len(rows["day"]), dtype=np.float32))
    return st.Scorer({0: line}, ["adx"]), {"line": 0, "within": 1, "exit": st.CENTRE, "adx": ">=20"}


def test_choosing_takes_the_plateau_not_the_lone_peak():
    # >=20 means every row with adx at least 20, so the options nest; a lone good value would show only at the very top
    scorer, start = scorer_for([0.0, 0.0, 0.3, 0.3, 0.3])
    dims = {"adx": ([o[0] for o in st.FILTER_OPTIONS["adx"]], [[j for j in (i - 1, i, i + 1) if 0 <= j < 5] for i in range(5)])}
    picked = st.choose(scorer, start, dims, np.ones(len(ss.YEARS), dtype=bool), 60)
    assert picked["adx"] in (">=25", ">=27.5")
    scorer, start = scorer_for([0.1, 0.1, 0.1, -2.0, 3.0])       # the top alone shines: its neighbour is poor
    picked = st.choose(scorer, start, dims, np.ones(len(ss.YEARS), dtype=bool), 60)
    assert picked["adx"] != ">=30"


def test_choosing_reads_only_the_training_years():
    scorer, start = scorer_for([0.0, 0.0, 0.3, 0.3, 0.3])
    dims = {"adx": ([o[0] for o in st.FILTER_OPTIONS["adx"]], [[j for j in (i - 1, i, i + 1) if 0 <= j < 5] for i in range(5)])}
    train = np.array([y < 2020 for y in ss.YEARS])
    first = st.choose(scorer, start, dims, train, 60)
    line = scorer.lines[0]
    later = line.year >= 2020 - ss.YEARS[0]
    line.rows["y"][later] = -9.0
    line._net.clear()
    scorer.forget()
    assert st.choose(scorer, start, dims, train, 60) == first


def test_a_shuffle_stays_inside_each_session():
    rows = rows_for([0.1, 0.2, 0.3, 0.4, 0.5], trades=40)
    rows["y"][:, st.CENTRE] = np.arange(len(rows["day"]), dtype=np.float16)
    line = st.Line(rows, np.zeros(len(rows["day"]), dtype=np.float32), np.zeros(len(rows["day"]), dtype=np.float32))
    plain = line.net(st.CENTRE).copy()
    line.shuffle(np.random.default_rng(1))
    dealt = line.net(st.CENTRE)
    for d in np.unique(rows["day"]):
        here = rows["day"] == d
        assert sorted(dealt[here]) == sorted(plain[here])
    line.shuffle(None)
    assert (line.net(st.CENTRE) == plain).all()


def test_every_preset_loads_in_the_engine_and_says_what_it_cannot_express():
    for number, setup in st.SETUPS.items():
        defs = st.signal_defs(setup)
        tuned, dims, start = st.dims_of(setup, defs)
        assert all(start[name] in options for name, (options, _) in dims.items()), number
        preset = st.preset_of(setup, st.describe_cfg(start, defs, tuned))
        assert af.validate_config(preset["config"])["ema"]["fast"] == setup["fast"]
    one = st.preset_of(st.SETUPS[2], st.describe_cfg(st.dims_of(st.SETUPS[2], st.signal_defs(st.SETUPS[2]))[2], st.signal_defs(st.SETUPS[2]), st.dims_of(st.SETUPS[2], st.signal_defs(st.SETUPS[2]))[0]))
    assert set(one["not_in_engine"]) == {"adx rising rising", "gap with >=0.5", "days to expiry 0-1"}


def test_the_neighbours_of_a_line_are_one_step_away():
    setup = st.SETUPS[4]
    defs = st.signal_defs(setup)
    near = st.def_neighbours(defs, setup)
    centre = st.dims_of(setup, defs)[2]["line"]
    assert centre in near[centre]
    for j in near[centre]:
        d = defs[j]
        assert d["tf"] != setup["tf"] or (abs(d["fast"] - setup["fast"]) <= 1 and abs(d["slow"] - setup["slow"]) <= 2)


def test_tuning_keeps_to_development_bars_and_writes_only_its_own_record():
    from pathlib import Path
    text = Path(st.__file__).read_text(encoding="utf-8")
    assert "study.development_bars(cache.bars(" in text and "holdout_once" not in text and "trial_ledger.register" not in text
