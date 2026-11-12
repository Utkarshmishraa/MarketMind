"""T-3207: the pullback model bench on small fixed tables. Old code: no bench, no plain-number trigger points. SIMULATED bars only.
What matters here: nothing past a read's moment or the holdout reaches a fact, the targets are T-3196's own, falls are the mirror of
rises, the numpy models learn what is there and find nothing where nothing is, and the wiring rule cannot pass on geometry alone."""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from backtest.tools import pullback_model_bench as b
from shared.contracts import ema_pullback as rule
from shared.contracts import pullback_features as pf
from shared.contracts.session_date import IST
from trades import pullback_replay as replay


def stamp(day: date, minute: int) -> str:
    return f"{day.isoformat()}T{minute // 60:02d}:{minute % 60:02d}:00+0530"


def days_from(start: date, count: int) -> list[date]:
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def walk_bars(sessions: int = 40, seed: int = 1, start: date = date(2023, 1, 2), drift: float = 0.2) -> pf.Bars:
    rng = np.random.default_rng(seed)
    rows, price = [], 1000.0
    for day in days_from(start, sessions):
        for bar in range(75):
            minute = b.OPEN_MIN + bar * 5
            move = rng.normal(drift, 1.5)
            close = price + move
            rows.append((day.toordinal() * 1440 + minute, price, max(price, close) + 0.5, min(price, close) - 0.5, close, 100.0 + rng.integers(50)))
            price = close
    return pf.bars_of(rows)


def table_of(bars: pf.Bars) -> pf.DayTable:
    days = bars.t // 1440
    unique, first = np.unique(days, return_index=True)
    last = np.r_[first[1:] - 1, len(days) - 1]
    return pf.day_table(unique, np.array([bars.h[s:e + 1].max() for s, e in zip(first, last)]), np.array([bars.l[s:e + 1].min() for s, e in zip(first, last)]), bars.c[last])


def facts_for(bars: pf.Bars, sign: int = 1, *, market: pf.Market | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Rows through symbol_rows; the market is the same name unless given."""
    got = b.symbol_rows(10, "X", bars, market or pf.market_of(bars), None, 0.07, 3)
    return got["touch_X"], got["touch_Y"]


# ---- the holdout and the moment of a read ----

def test_a_candle_at_or_past_the_holdout_never_loads():
    rows = [[stamp(date(2024, 4, 25), 600), 1, 2, 0.5, 1.5, 10], [stamp(date(2024, 4, 26), 600), 1, 2, 0.5, 1.5, 10], [stamp(date(2024, 5, 2), 600), 1, 2, 0.5, 1.5, 10]]
    kept = b.development_rows(rows)
    assert [r[0] // 1440 for r in kept] == [date(2024, 4, 25).toordinal()]
    assert b.development_before() == date(2024, 4, 26)   # T-3317: the embargo of the one pinned research split


def test_load_never_opens_a_later_year(tmp_path):
    folder = tmp_path / "5minute" / "X"
    folder.mkdir(parents=True)
    import gzip
    with gzip.open(folder / "2024.json.gz", "wt", encoding="utf-8") as fh:
        json.dump({"candles": [[stamp(date(2024, 1, 2), 600), 1, 2, 0.5, 1.5, 10]]}, fh)
    (folder / "2025.json.gz").write_bytes(b"not gzip: opening this file would raise")
    assert len(b.load_development(tmp_path, "X").t) == 1


def test_changing_only_the_future_changes_no_fact_and_changes_the_outcome():
    bars = walk_bars(60, seed=4)
    X, Yrows = facts_for(bars)
    meta = b.symbol_rows(10, "X", bars, pf.market_of(bars), None, 0.07, 3)["touch_M"]
    assert len(X) > 5
    day = int(np.median(meta[:, b.M["ord"]]))
    cut = int(np.searchsorted(bars.t // 1440, day, side="right"))   # everything after this session changes
    changed = bars._replace(o=bars.o.copy(), h=bars.h.copy(), l=bars.l.copy(), c=bars.c.copy())
    for arr in (changed.o, changed.h, changed.l, changed.c):
        arr[cut:] = arr[cut:] * 0.5
    X2, _ = facts_for(changed, market=pf.market_of(bars))
    meta2 = b.symbol_rows(10, "X", changed, pf.market_of(bars), None, 0.07, 3)["touch_M"]
    early, early2 = meta[:, b.M["ord"]] <= day, meta2[:, b.M["ord"]] <= day
    assert early.sum() == early2.sum() > 0
    order, order2 = np.lexsort((meta[early, b.M["side"]], meta[early, b.M["ord"]], meta[early, b.M["slot"]])), np.lexsort((meta2[early2, b.M["side"]], meta2[early2, b.M["ord"]], meta2[early2, b.M["slot"]]))
    np.testing.assert_array_equal(X[early][order], X2[early2][order2])


def test_a_later_bar_of_the_same_day_does_not_reach_the_day_facts():
    bars = walk_bars(40, seed=2)
    table = table_of(bars)
    ord_ = np.array([bars.t[-1] // 1440])
    one = np.array([1000.0])
    before = pf.day_facts(table, ord_, one, one, 1)
    last_day = int(np.searchsorted(bars.t // 1440, ord_[0]))
    h2 = bars.h.copy()
    h2[last_day:] = 1e6
    after = pf.day_facts(table_of(bars._replace(h=h2)), ord_, one, one, 1)
    for key in before:
        np.testing.assert_array_equal(before[key], after[key])


def test_weekly_fact_reads_only_a_closed_week():
    bars = walk_bars(200, seed=5)
    table = table_of(bars)
    ord_ = np.array([int(bars.t[-1] // 1440)])
    got = pf.day_facts(table, ord_, np.array([1000.0]), np.array([1000.0]), 1)["weekly_gap"]
    this_week = pf.week_key(ord_[0])
    w = int(np.searchsorted(table.week_keys, this_week)) - 1
    assert table.week_keys[w] < this_week
    assert got[0] == pytest.approx((table.week_close[w] - table.week_e20[w]) / table.atr[np.searchsorted(table.days, ord_[0]) - 1])


# ---- the targets are T-3196's ----

def test_held_matches_the_live_score_on_the_same_candles():
    day0, day1, day2 = date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)
    closes = {day0: [100, 101, 99, 102], day1: [103, 102, 100, 104], day2: [105, 106, 95, 99]}   # one close under 98, on the third day
    candles, flat = {}, []
    for day, values in closes.items():
        for k, value in enumerate(values):
            at = datetime(day.year, day.month, day.day, 10, 5 * k, tzinfo=IST)
            candles.setdefault(day, []).append(rule.Candle(at, value, value, value, value, 1.0))
            flat.append(float(value))
    live = rule.score({"trigger_at": candles[day0][1].at, "failure_level": 98.0, "direction": 1}, candles, {}, (day0, day1, day2), day2)
    held, broke = b.holds_through(np.array(flat), 1, [3, 7, 11], 98.0)
    assert held == [float(live["held_day"]), float(live["held_next"]), float(live["held_second"])] == [1.0, 1.0, 0.0]
    assert broke == 10


def test_a_session_that_does_not_exist_is_unknown_never_held():
    held, _ = b.holds_through(np.array([100.0, 101.0]), 0, [1, None, None], 98.0)
    assert held[0] == 1.0 and np.isnan(held[1]) and np.isnan(held[2])


def test_broken_stays_broken_even_with_no_later_session():
    held, broke = b.holds_through(np.array([100.0, 90.0]), 0, [1, None, None], 98.0)
    assert held == [0.0, 0.0, 0.0] and broke == 1


def test_a_touch_needs_the_trend_the_reach_and_the_rearm():
    n = 120
    c = np.linspace(100, 220, n)
    h, l = c + 0.5, c - 0.5
    frame = {"e20": c - 20, "atr": np.full(n, 2.0), "trend": np.ones(n, dtype=bool)}
    minutes = np.full(n, 600)
    assert b.find_touches(frame, h, l, c, minutes) == []
    l2 = l.copy()
    l2[100], l2[101] = frame["e20"][99] - 0.1, frame["e20"][100] - 0.1   # two bars in a row at the line: the first touch only
    assert b.find_touches(frame, h, l2, c, minutes) == [100]
    no_trend = {**frame, "trend": np.zeros(n, dtype=bool)}
    assert b.find_touches(no_trend, h, l2, c, minutes) == []
    late = np.full(n, 905)
    assert b.find_touches(frame, h, l2, c, late) == []


# ---- falls are the mirror of rises ----

def test_mirrored_facts_read_the_same_way():
    n = 1
    arrays = {"line": np.array([100.0]), "atr": np.array([2.0])}
    day = {k: np.array([0.5]) for k in ("daily_gap", "daily_same", "weekly_gap", "weekly_same", "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite")}
    market = {k: np.array([0.25]) for k in ("nifty_same", "nifty_dist", "nifty_day_pct")}
    common = {"minutes_left": np.array([230.0]), "vol_recent": np.array([50.0]), "vol_prior": np.array([100.0]), "age": np.array([9.0]), "day": day, "market": market}
    up = pf.assemble(sign=1, reach=np.array([99.0]), price=np.array([100.5]), e20=np.array([100.0]), e50=np.array([96.0]), e20_before=np.array([99.0]), rsi=np.array([40.0]), **arrays, **common)
    down = pf.assemble(sign=-1, reach=np.array([101.0]), price=np.array([99.5]), e20=np.array([100.0]), e50=np.array([104.0]), e20_before=np.array([101.0]), rsi=np.array([60.0]), **arrays, **common)
    assert n == len(up)
    same = [k for k in range(len(pf.FEATURES)) if pf.FEATURES[k] not in ("is_short", "atr_bp")]   # the two prices differ, so ATR in bp does
    np.testing.assert_allclose(up[0, same], down[0, same], rtol=1e-5)
    assert up[0, pf.F["is_short"]] == 0.0 and down[0, pf.F["is_short"]] == 1.0
    assert up[0, pf.F["depth_atr"]] == pytest.approx(0.5)
    assert up[0, pf.F["closed_back"]] == 1.0


def test_no_volume_is_missing_never_light():
    arrays = {"line": np.array([100.0]), "atr": np.array([2.0]), "reach": np.array([99.0]), "price": np.array([100.5])}
    day = {k: np.array([0.0]) for k in ("daily_gap", "daily_same", "weekly_gap", "weekly_same", "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite")}
    market = {k: np.array([0.0]) for k in ("nifty_same", "nifty_dist", "nifty_day_pct")}
    row = pf.assemble(sign=1, minutes_left=np.array([230.0]), vol_recent=np.array([0.0]), vol_prior=np.array([0.0]), age=np.array([1.0]), e20=np.array([100.0]), e50=np.array([96.0]), e20_before=np.array([99.0]), rsi=np.array([50.0]), day=day, market=market, **arrays)
    assert np.isnan(row[0, pf.F["vol_log_ratio"]]) and row[0, pf.F["vol_missing"]] == 1.0


# ---- the models ----

def _table(n=20000, seed=7):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(n, len(pf.FEATURES)))
    X[:, pf.F["sqrt_left"]] = rng.uniform(0.2, 1.0, n)
    return X, rng


def test_logistic_recovers_a_known_coefficient():
    X, rng = _table()
    y = (rng.random(len(X)) < b.sigmoid(1.5 * X[:, pf.F["rsi"]] - 0.5)).astype(float)
    model = b.fit_linear_model("logit", X, y)
    model["platt"] = [0.0, 1.0]
    assert b.auc(y, b.predict(model, X)) > 0.75
    keep = np.array(model["keep"])
    rsi_at = int(np.flatnonzero(keep)[:].tolist().index(pf.F["rsi"])) + 1
    assert model["beta"][rsi_at] == pytest.approx(1.5, abs=0.15)


def test_stump_and_tree_find_a_threshold_and_a_tree_finds_an_interaction():
    X, rng = _table()
    y = (rng.random(len(X)) < np.where(X[:, pf.F["gap"]] > 0.5, 0.8, 0.2)).astype(float)
    stump = b.fit_boost(X, y, 60, 1, subsample=1.0)
    assert b.auc(y, b.raw_score(stump, X)) > 0.65
    xor = (X[:, pf.F["rsi"]] > 0) ^ (X[:, pf.F["atr_bp"]] > 0)
    y2 = (rng.random(len(X)) < np.where(xor, 0.85, 0.15)).astype(float)
    tree = b.fit_boost(X, y2, 80, 3)
    flat = b.fit_boost(X, y2, 80, 1)
    assert b.auc(y2, b.raw_score(tree, X)) > 0.8 > 0.6 > b.auc(y2, b.raw_score(flat, X))


def test_boost_sends_a_missing_value_its_own_way():
    X, rng = _table(5000)
    X[:, pf.F["gap"]] = np.where(rng.random(len(X)) < 0.3, np.nan, X[:, pf.F["gap"]])
    y = np.isnan(X[:, pf.F["gap"]]).astype(float)
    model = b.fit_boost(X, y, 30, 1, subsample=1.0)
    assert b.auc(y, b.raw_score(model, X)) > 0.99


def test_on_pure_noise_nothing_beats_a_coin_on_new_rows():
    X, rng = _table(8000)
    y = (rng.random(len(X)) < 0.3).astype(float)
    X2, rng2 = _table(8000, seed=8)
    y2 = (rng2.random(len(X2)) < 0.3).astype(float)
    for name in ("logit", "stump", "tree3"):
        model = b.fit_any(name, X, y)
        assert abs(b.auc(y2, b.raw_score(model, X2)) - 0.5) < 0.03, name


def test_platt_corrects_an_overconfident_score():
    rng = np.random.default_rng(3)
    truth = rng.normal(0, 1, 20000)
    y = (rng.random(len(truth)) < b.sigmoid(truth)).astype(float)
    a, slope = b.fit_platt(truth * 3 + 1, y)
    assert slope == pytest.approx(1 / 3, abs=0.03)
    p = b.sigmoid(a + slope * (truth * 3 + 1))
    assert b.calibration_gap(b.calibration_table(y, p)) < 2.0
    assert b.calibration_gap(b.calibration_table(y, b.sigmoid(truth * 3 + 1))) > 5.0


def test_geometry_control_reads_only_time_left_and_distance():
    X, _ = _table(100)
    Y2 = X.copy()
    others = [k for k in range(len(pf.FEATURES)) if pf.FEATURES[k] not in ("sqrt_left", "close_vs_line", "is_short")]
    Y2[:, others] = 123.0
    np.testing.assert_array_equal(b.design_columns("geometry", X), b.design_columns("geometry", Y2))
    np.testing.assert_array_equal(b.design_columns("clock", X), b.design_columns("clock", Y2))


def test_folds_never_touch_and_keep_the_embargo():
    days = [date(y, m, 15) for y in range(2016, 2025) for m in (1, 6, 12) if date(y, m, 15) < b.development_before()] + [date(2022, 12, 29), date(2023, 12, 30), date(2024, 1, 1)]
    meta = np.zeros((len(days), len(b.META)), dtype=np.int32)
    meta[:, b.M["ord"]] = [d.toordinal() for d in days]
    meta[:, b.M["year"]] = [d.year for d in days]
    fit, cal, test = b.fold_masks(meta, 2024, np.ones(len(days), dtype=bool))
    assert not (fit & cal).any() and not (cal & test).any() and not (fit & test).any()
    assert meta[fit, b.M["ord"]].max() < date(2023, 1, 1).toordinal() - b.EMBARGO_DAYS
    assert meta[cal, b.M["ord"]].max() < date(2024, 1, 1).toordinal() - b.EMBARGO_DAYS
    assert date(2024, 1, 1).toordinal() in meta[test, b.M["ord"]]


# ---- scores and luck ----

def test_auc_with_ties_and_edges():
    assert b.auc(np.array([0, 0, 1, 1.0]), np.array([0.1, 0.2, 0.3, 0.4])) == 1.0
    assert b.auc(np.array([0, 1.0]), np.array([0.5, 0.5])) == 0.5
    assert np.isnan(b.auc(np.array([1, 1.0]), np.array([0.5, 0.6])))


def test_the_interval_is_by_date_not_by_row():
    values = np.r_[np.full(1000, 1.0), np.full(1000, -1.0)]
    by_row = b.date_interval(values, np.arange(2000))
    by_date = b.date_interval(values, np.r_[np.zeros(1000), np.ones(1000)])
    assert by_date[2] - by_date[1] > 3 * (by_row[2] - by_row[1])


def test_the_luck_shuffle_moves_whole_days():
    dates = np.repeat(np.arange(50), 4)
    y = np.repeat(np.arange(50, dtype=float), 4)
    moved = b.shuffled_labels(y, dates, None, np.random.default_rng(1))
    for d in range(50):
        assert len(set(moved[dates == d])) == 1
    assert (moved != y).mean() > 0.8


def test_the_same_clock_shuffle_stays_in_its_slot():
    dates = np.repeat(np.arange(40), 2)
    slots = np.tile([0, 1], 40)
    y = slots.astype(float)
    moved = b.shuffled_labels(y, dates, slots, np.random.default_rng(1))
    np.testing.assert_array_equal(moved, y)


def test_decile_ranks_within_a_year_so_a_year_level_is_not_skill():
    p = np.r_[np.linspace(0.1, 0.2, 100), np.linspace(0.8, 0.9, 100)]
    years = np.r_[np.full(100, 2020), np.full(100, 2021)]
    y = np.r_[np.zeros(100), np.ones(100)]
    rates = b.decile_rates(y, p, years)
    assert rates == pytest.approx([50.0] * 10)


# ---- the rule that decides whether anything goes live ----

def passing() -> dict:
    return {"ll_gain_low": 0.001, "ll_gain_by_year": {2019: 0.002, 2020: 0.003}, "auc": 0.60, "luck_p95": 0.51, "top_decile": 60.0, "bottom_decile": 20.0, "base": 40.0, "calibration_gap": 1.0,
            "auc_by_regime": {"up": 0.6, "down": 0.58, "sideways": 0.59}, "ll_gain_vs_geometry_low": 0.0005, "live_ll_gain_high": 0.01}


def test_all_seven_pass():
    assert b.clearly_beats(passing()) == (True, [])


@pytest.mark.parametrize("change", [{"ll_gain_low": -0.001}, {"ll_gain_by_year": {2019: 0.002, 2020: -0.001}}, {"auc": 0.54}, {"luck_p95": 0.61}, {"top_decile": 44.0}, {"bottom_decile": 36.0},
                                    {"calibration_gap": 2.5}, {"auc_by_regime": {"up": 0.6, "down": 0.49, "sideways": 0.59}}, {"ll_gain_vs_geometry_low": -0.0001}, {"live_ll_gain_high": -0.01}, {"live_ll_gain_high": None}])
def test_any_one_failure_stops_it(change):
    passed, fails = b.clearly_beats({**passing(), **change})
    assert passed is False and len(fails) == 1


def test_a_nan_never_passes():
    assert b.clearly_beats({**passing(), "calibration_gap": float("nan")})[0] is False
    assert b.clearly_beats({**passing(), "ll_gain_vs_geometry_low": float("nan")})[0] is False


# ---- end to end on simulated bars, and the live trigger points ----

def test_touch_rows_exist_both_ways_with_their_controls():
    bars = walk_bars(120, seed=11, drift=0.05)
    got = b.symbol_rows(10, "X", bars, pf.market_of(bars), None, 0.07, 3)
    assert len(got["touch_X"]) > 0 and len(got["random_X"]) > 0
    assert got["touch_X"].shape[1] == len(pf.FEATURES) and got["touch_Y"].shape[1] == len(b.OUTCOMES)
    held = got["touch_Y"][:, [b.Y["held_day"], b.Y["held_next"], b.Y["held_second"]]]
    known = np.isfinite(held).all(axis=1)
    assert ((held[known, 0] >= held[known, 1]) & (held[known, 1] >= held[known, 2])).all()   # cumulative
    assert (got["touch_X"][:, pf.F["close_vs_line"]] >= -b.BAND_ATR - 1e-4).all()   # a bar that already closed past the level is not a read
    assert set(np.unique(got["touch_M"][:, b.M["regime"]])) <= {-1, 0, 1}
    assert got["touches_seen"][0] >= len(got["touch_X"])


def test_live_facts_are_the_same_facts_as_history_on_the_same_bar():
    bars = walk_bars(80, seed=4)
    market = pf.market_of(bars)
    got = b.symbol_rows(10, "X", bars, market, None, 0.07, 3)
    frame = pf.frame_context(bars)
    meta, X = got["touch_M"], got["touch_X"]
    longs = np.flatnonzero(meta[:, b.M["side"]] == 1)
    pick = int(longs[len(longs) // 2])
    ord_, slot = int(meta[pick, b.M["ord"]]), int(meta[pick, b.M["slot"]])
    i = int(np.flatnonzero(bars.t == ord_ * 1440 + b.OPEN_MIN + slot * 5)[0])
    table = table_of(bars)
    live = pf.at_trigger(direction=1, line=float(frame["e20"][i - 1]), atr=float(frame["atr"][i - 1]), price=float(bars.c[i]), reach=(float(bars.l[i]), float(bars.h[i])),
                         minutes_left=float(b.CLOSE_MIN - (b.OPEN_MIN + slot * 5 + 5)), bars=bars, frame=frame, k=i - 1, table=table, market=market,
                         market_bar_open=ord_ * 1440 + b.OPEN_MIN + slot * 5, session_ord=ord_, session_open=float(bars.o[np.searchsorted(bars.t // 1440, ord_)]))
    for name in ("depth_atr", "close_vs_line", "closed_back", "minutes_left", "sqrt_left", "trend_age", "trend_gap", "ema_slope", "daily_gap", "weekly_gap", "gap",
                 "to_year_extreme", "atr_bp", "nifty_same", "nifty_dist", "is_short"):
        assert live[pf.F[name]] == pytest.approx(X[pick, pf.F[name]], abs=1e-3, nan_ok=True), name


def test_an_index_reads_no_volume_live_as_in_history():
    bars = walk_bars(40, seed=6)
    frame = pf.frame_context(bars)
    k = len(bars.t) - 2
    row = pf.at_trigger(direction=1, line=float(frame["e20"][k]), atr=float(frame["atr"][k]), price=float(bars.c[k]), reach=None, minutes_left=100.0, bars=bars, frame=frame, k=k,
                        table=table_of(bars), market=pf.market_of(bars), market_bar_open=int(bars.t[k]), session_ord=int(bars.t[k] // 1440), session_open=1000.0, no_volume=True)
    assert np.isnan(row[pf.F["vol_log_ratio"]]) and row[pf.F["vol_missing"]] == 1.0


def test_the_replay_writes_every_trigger_as_plain_numbers(tmp_path):
    at = datetime(2026, 11, 2, 11, 0, tzinfo=IST)
    reads = [{"leg": {"id": f"p{k}", "underlying": "NIFTY", "tradingsymbol": "NIFTY26NOV24000CE", "kind": "OPTION", "side": "BUY", "option_type": "CE", "strike": 24000, "expiry": "2026-11-24", "lot_size": 65},
              "timeframe": "5m", "at": at + timedelta(minutes=k), "index": 100 + k, "hit": {"direction": 1, "line": 24000.5, "atr": 10.0, "failure_level": 23995.5, "price": 24001.0}} for k in range(5)]
    path = tmp_path / "points.jsonl"
    replay.write_points(reads, path, 2, 2)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 5
    assert [r["sampled"] for r in rows] == [True, False, True, False, False]
    assert rows[0]["failure_level"] == 23995.5 and rows[0]["side"] == "BUY" and rows[3]["at"] == (at + timedelta(minutes=3)).isoformat()
    assert not {"held_day", "pnl", "outcome"} & set(rows[0])


def test_an_index_names_its_option_root_from_the_one_alias_home():
    assert b._root("NIFTY_50") == "NIFTY" and b._root("NIFTY_BANK") == "BANKNIFTY" and b._root("RELIANCE") == "RELIANCE"


def test_tries_are_counted_in_full():
    assert b.tries_counted() == (3 + 2) * 4 * 2 + (3 + 2) * 2


# ---- the step log (owner 7 Nov: a run must say what it is doing and must not wait forever) ----

def log_at(tmp_path, **over):
    return b.StepLog(tmp_path / "run.log", also_print=False, **over), tmp_path / "run.log"


def test_each_step_writes_stamped_start_and_end_with_memory(tmp_path):
    log, path = log_at(tmp_path)
    with log.step("build", total=2, limit=60, stall=60):
        log.done(2)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert "START build" in lines[0] and "END build" in lines[1] and "2 of 2 done" in lines[1]
    assert all(line[:4].isdigit() and " IST " in line and "memory" in line for line in lines)


def test_a_line_is_readable_while_the_step_still_runs(tmp_path):
    log, path = log_at(tmp_path)
    with log.step("fit", total=1, limit=60, stall=60):
        assert "START fit" in path.read_text(encoding="utf-8")


def test_progress_comes_on_its_own_during_one_long_call(tmp_path):
    log, path = log_at(tmp_path, every=0.1)
    with log.step("fit", total=10, limit=60, stall=60):
        log.done(5)
        time.sleep(0.5)
    progress = [line for line in path.read_text(encoding="utf-8").splitlines() if "PROGRESS" in line]
    assert progress and "5 of 10 done" in progress[0] and "a minute" in progress[0] and "min left" in progress[0] and "memory" in progress[0]


@pytest.mark.parametrize("limits, word", [({"limit": 0.2, "stall": 60}, "time limit"), ({"limit": 60, "stall": 0.2}, "stalled")])
def test_past_a_limit_the_step_writes_why_and_stops(tmp_path, limits, word):
    log, path = log_at(tmp_path, every=0.05)
    with pytest.raises(b.StepStopped, match=word):   # a step that never stopped would sleep through and raise nothing
        with log.step("live", total=3, **limits):
            time.sleep(30)
    text = path.read_text(encoding="utf-8")
    assert "STOPPED live" in text and word in text and "END live" not in text


def test_steady_progress_is_not_a_stall(tmp_path):
    log, path = log_at(tmp_path, every=0.05)
    with log.step("build", total=8, limit=60, stall=0.5):
        for _ in range(8):
            time.sleep(0.1)
            log.done()
    assert "STOPPED" not in path.read_text(encoding="utf-8")


def test_an_error_is_logged_with_its_traceback_and_later_steps_do_not_run(tmp_path):
    log, path = log_at(tmp_path)
    ran = []

    def broken():
        raise ValueError("a bad candle file")
    code = b.run_steps(log, [("build", broken), ("fit", lambda: ran.append("fit"))])
    text = path.read_text(encoding="utf-8")
    assert code == 1 and ran == []
    assert "ERROR build" in text and "Traceback" in text and "a bad candle file" in text


def _maybe_fails(item):
    if item == "bad":
        raise ValueError("this one item")
    return item


def test_one_bad_item_keeps_the_rest_and_shows_its_traceback(tmp_path):
    log, path = log_at(tmp_path)
    with log.step("build", total=3, limit=60, stall=60):
        b.run_items(log, _maybe_fails, ["a", "bad", "c"], 2)
    text = path.read_text(encoding="utf-8")
    assert log.count == 3 and log.errors == 1
    assert "this one item" in text and "Traceback" in text and "1 errors" in text


def test_the_replay_reads_the_schedule_once_not_per_row(monkeypatch):
    """Known problem 22: a stat per row across /mnt/d took a replay from a minute to over an hour."""
    from shared import session
    calls = []
    real = session.load

    def counted(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)
    monkeypatch.setattr(session, "load", counted)
    t0 = datetime(2026, 11, 2, 9, 15, tzinfo=IST)
    rows = [replay.Row(t0 + timedelta(minutes=k), 100.0, 101.0, 99.0, 100.0, 1.0) for k in range(300)]
    replay.Series(rows, rule.settings_of({"band_atr": 0.5, "trend": {"fast": 20, "slow": 50, "rising_bars": 5}, "atr_period": 14}))
    assert len(calls) <= 1
