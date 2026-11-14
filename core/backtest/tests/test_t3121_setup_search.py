"""T-3121 the setup search on fixed rows. Pins: the fast table equals counting row by row; a combination is read once; choosing
uses earlier years only and scoring later ones; the minimum sample; shuffled outcomes keep their session and leave the counts;
the luck test does not flag pure noise; the Supertrend, volume-on-index and holdout rules; presets load in the engine; the
search writes one record of its own and nothing to the study register."""
import json
from datetime import date, datetime, timedelta
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest

from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest.tools import setup_search as ss
from backtest.tools import ema_cross_timeframes_study as study
from shared.session import IST
from shared.contracts.bar import Bar


def random_rows(n=3000, seed=1):
    rng = np.random.default_rng(seed)
    matrices = [ss.option_matrix(d) for d in ss.DIM_NAMES]
    codes = [rng.integers(0, m.shape[1], n).astype(np.int8) for m in matrices]
    return codes, rng.normal(0, 1, n), rng.integers(0, 9, n).astype(np.int32), matrices


def test_the_table_equals_counting_row_by_row():
    codes, y, fold, matrices = random_rows()
    dims = (1, 2, 9)
    sums = ss.table_counts(codes, fold, 9, dims, matrices, y)
    counts = ss.table_counts(codes, fold, 9, dims, matrices)
    assert counts.shape == (9, matrices[9].shape[0], matrices[2].shape[0], matrices[1].shape[0])
    for f, c, b, a in ((0, 0, 0, 0), (3, 1, 2, 3), (8, 2, 5, 6), (1, 0, 3, 0)):
        m = (fold == f) & matrices[9][c][codes[9]].astype(bool) & matrices[2][b][codes[2]].astype(bool) & matrices[1][a][codes[1]].astype(bool)
        assert counts[f, c, b, a] == m.sum()
        assert sums[f, c, b, a] == pytest.approx(y[m].sum())


def test_a_combination_is_read_in_exactly_one_table():
    n = 6
    seen = {}
    for dims in combinations(range(n), 3):
        pattern = ss.canonical_pattern(dims, n)
        for on in np.ndindex(2, 2, 2):
            if pattern[on]:
                key = tuple(d for d, o in zip(dims, on) if o)
                assert key not in seen
                seen[key] = dims
    assert len(seen) == 1 + n + n * (n - 1) // 2 + n * (n - 1) * (n - 2) // 6


def test_the_grid_is_counted():
    assert ss.grid_size(0) == 1
    assert ss.grid_size(1) == 1 + sum(len(s["options"]) - 1 for s in ss.DIMS.values())
    assert ss.full_product() > 10 ** 7


Y0 = ss.YEARS[0]   # owner 13 Nov 2026: the tested years start at backtest.yaml history_from


def _folds(values):
    return np.array(values, dtype=float)[:, None]


def test_chosen_on_earlier_years_scored_on_later():
    train, test = ss.split_masks((((Y0, Y0 + 1), (Y0 + 2,)), ((Y0, Y0 + 1, Y0 + 2), (Y0 + 3,))))
    counts = _folds([50, 60, 40, 40, 0, 0, 0])
    sums = _folds([5, 5, -4, 8, 0, 0, 0])
    score, n, chosen = ss.walk_forward(sums, counts, train, test, 100, 30, 2)
    assert chosen[0] == 2 and n[0] == 80 and score[0] == pytest.approx((-4 + 8) / 80)   # the later years alone
    earlier_loses = _folds([-5, -5, 100, 100, 0, 0, 0])
    score, n, chosen = ss.walk_forward(earlier_loses, counts, train, test, 100, 30, 1)
    assert chosen[0] == 1 and n[0] == 40 and score[0] == pytest.approx(100 / 40)       # the first split did not choose it


def test_below_the_minimum_sample_is_not_scored():
    train, test = ss.split_masks((((Y0, Y0 + 1), (Y0 + 2,)),))
    counts = _folds([50, 49, 40, 0, 0, 0, 0])
    assert np.isnan(ss.walk_forward(_folds([5, 5, 5, 0, 0, 0, 0]), counts, train, test, 100, 30, 1)[0][0])
    counts = _folds([60, 40, 29, 0, 0, 0, 0])
    assert np.isnan(ss.walk_forward(_folds([5, 5, 5, 0, 0, 0, 0]), counts, train, test, 100, 30, 1)[0][0])


def _cell(n=4000, seed=3, edge=0.0):
    rng = np.random.default_rng(seed)
    matrices = [ss.option_matrix(d) for d in ss.DIM_NAMES]
    codes = [rng.integers(0, m.shape[1], n).astype(np.int8) for m in matrices]
    day = np.sort(rng.integers(ec.to_day(date(Y0, 1, 2)), ec.to_day(date(2024, 4, 1)), n))
    y = rng.normal(-0.05, 1, n)
    if edge:
        y = y + edge * (codes[1] & 3 == 3)
    return codes, y, ss.fold_of_years(day), day


def test_the_luck_test_flags_a_real_filter_and_not_noise():
    train, test = ss.split_masks()
    codes, y, fold, day = _cell()
    noise = ss.search_cell(codes, y, fold, day, len(ss.YEARS), train, test, 50, 15, 3, 30, seed=1, max_filters=1)
    assert noise["tried"] > 0 and np.nanquantile(noise["luck"], 0.95) >= noise["best"] - 0.1
    codes, y, fold, day = _cell(edge=1.0)
    real = ss.search_cell(codes, y, fold, day, len(ss.YEARS), train, test, 50, 15, 3, 30, seed=1, max_filters=1)
    assert real["best"] > np.nanmax(real["luck"])
    assert any("supertrend" in ss.describe(c[1], c[2]) for c in real["found"][:3])


def test_the_search_finds_what_the_slow_walk_finds():
    train, test = ss.split_masks()
    codes, y, fold, day = _cell(n=6000, seed=9, edge=0.4)
    got = ss.search_cell(codes, y, fold, day, len(ss.YEARS), train, test, 50, 15, 3, 0, seed=1, max_filters=2, top=5)
    matrices = [ss.option_matrix(d) for d in ss.DIM_NAMES]
    for score, dims, index, oos_n, chosen in got["found"]:
        sums = ss.table_counts(codes, fold, len(ss.YEARS), dims, matrices, y)
        counts = ss.table_counts(codes, fold, len(ss.YEARS), dims, matrices)
        s, n, c = ss.walk_forward(sums, counts, train, test, 50, 15, 3)
        assert s[index] == pytest.approx(score) and n[index] == oos_n and c[index] == chosen
    assert got["found"] and got["best"] == pytest.approx(got["found"][0][0])


def test_a_shuffle_keeps_each_session_and_its_values():
    day = np.array([1, 1, 1, 2, 2, 3])
    y = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    order = np.lexsort((np.random.default_rng(1).random(6), day))
    ys = y[order]
    assert sorted(ys[:3]) == [1.0, 2.0, 3.0] and sorted(ys[3:5]) == [4.0, 5.0] and ys[5] == 6.0


def test_a_filter_reads_only_its_passing_codes():
    codes = {name: np.array([0, 1, 2]) for name in ss.DIM_NAMES}
    codes["supertrend"] = np.array([3, 1, 16])              # both green, 7,3 only, unknown
    assert list(ss.filter_mask(codes, {"supertrend": "both green"})) == [True, False, False]
    assert list(ss.filter_mask(codes, {"supertrend": "7,3 green"})) == [True, True, False]
    assert list(ss.filter_mask({"volume": np.array([0, 1, 2, 3, 4])}, {"volume": ">=1.5x"})) == [False, False, True, True, False]


def test_an_index_has_no_volume_or_vwap_codes_so_those_filters_never_pass_it():
    n = 2
    k = {name: np.full(n, 10.0) for name in study.FEATURE_COLUMNS}
    codes = ss.row_codes(k, np.zeros(n), np.zeros(n), True)
    assert (codes["volume"] == 4).all() and (codes["vwap"] == 2).all()
    assert (codes["time"] == 0).all()


def bars_of(days=40, seed=5):
    rng = np.random.default_rng(seed)
    out, price, day = [], 100.0, date(2026, 11, 2)
    while len(out) < days * 75:
        if day.weekday() < 5:
            for k in range(75):
                at = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k)
                close = price + float(rng.normal(0, 0.25))
                out.append(Bar(at, price, max(price, close) + 0.1, min(price, close) - 0.1, close, 1000.0 + float(rng.integers(0, 500))))
                price = close
        day += timedelta(days=1)
    return out


def _table():
    table = study.DayTable.__new__(study.DayTable)
    table.columns = lambda days, root: {"regime": np.zeros(len(days)), "dte": np.zeros(len(days)), "vix": np.full(len(days), 15.0)}
    return table


def test_rows_read_no_future_bar_and_read_supertrend_on_the_floor():
    bars = bars_of()
    nifty = ec.Reference(bars_of(seed=6))
    last = ec.stamps(bars)[1][-1]
    keep = int((ec.stamps(bars)[1] < last).sum())
    dirty = bars[:keep] + [Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 9e9) for b in bars[keep:]]
    a = ss.symbol_rows(bars, nifty, _table(), "RELIANCE", 915, 3)
    b = ss.symbol_rows(dirty, nifty, _table(), "RELIANCE", 915, 3)
    mine, theirs = a["day"] < last, b["day"] < last
    for name in ("cell", "r", "c0", "c1", "c2", "c4", "day"):
        assert np.array_equal(a[name][mine], b[name][theirs]), name
    frames = {tf: ec.build_frame(bars, tf) for tf in af.TIMEFRAMES}
    idx = np.arange(50, 60)
    assert ss.flips(frames, 5, idx, np.ones(10, dtype=np.int64))[0].shape == (10,)


def test_rows_only_from_development_bars_through_the_guard():
    text = Path(ss.__file__).read_text(encoding="utf-8")
    assert "study.development_bars(cache.bars(" in text and "holdout_once" not in text and "trial_ledger.register" not in text


def test_friction_is_one_replaceable_table():
    time_code = np.array([0, 1, 2, 3, 4])
    held = {"r": np.array([1.0] * 5), "atr_pct": np.array([0.5] * 5), f"c{ss.DIM_NAMES.index('time')}": time_code}
    assumed = ss.net_rows(held, "STOCK", ss.FRICTION_ASSUMED)
    assert assumed == pytest.approx(1.0 - ss.ec.COST_PCT_OF_SPOT / 0.5) and ss.FRICTION_ASSUMED["label"] == "ASSUMED"
    measured = {"label": "MEASURED", "rows": [{"who": "stock", "moneyness": "*", "time": "first 45 min", "premium": "*", "spot_pct": 0.2, "stress_spot_pct": 0.0},
                                              {"who": "*", "moneyness": "*", "time": "*", "premium": "*", "spot_pct": 0.1, "stress_spot_pct": 0.0}]}
    got = ss.net_rows(held, "STOCK", measured)
    assert got[0] == pytest.approx(0.6) and got[1] == pytest.approx(0.8)
    assert ss.net_rows(held, "NIFTY", measured)[0] == pytest.approx(0.8)


def test_the_measured_table_reads_as_rows_per_group_and_time():
    table = ss.load_friction(Path(ss.__file__).resolve().parents[2] / "config" / "friction_table.json")
    assert table["label"] == "MEASURED" and {r["who"] for r in table["rows"]} == set(ss.WHO_CLASSES)
    held = {"r": np.zeros(5), "atr_pct": np.ones(5), f"c{ss.DIM_NAMES.index('time')}": np.arange(5)}
    stock, nifty, other = (-ss.net_rows(held, who, table) for who in ("STOCK", "NIFTY", "OTHER INDEX"))
    assert (nifty < other).all() and (stock > 0).all()
    side, _ = ss.class_side_pct("STOCK", "10:00-11:30", {"premium_bands": [[None, "all"]], "time_bands": [[0, 1440, "day"]], "min_n": 1, "min_sessions": 1, "classes": {"STOCK": {"source": "TAPE"}},
                                                         "unmeasured_falls_to": {}, "version": "t", "execution_excess": {"charged": ["INDEX|MARKET"], "groups": {"INDEX|MARKET": {"excess_mean": 0.27}}},
                                                         "cells": {"STOCK|*|day|all": [9, 9, 1.0, 1.0, 2.0], "STOCK|*|*|*": [9, 9, 1.0, 1.0, 2.0]}})
    assert side == pytest.approx(1.0)                                  # the index excess is not charged on a stock
    assert stock[1] == pytest.approx(next(r["spot_pct"] for r in table["rows"] if r["who"] == "STOCK" and r["time"] == "10:00-11:30"))


def test_a_named_group_wins_over_its_kind_in_the_friction_rows():
    table = {"rows": [{"who": "NIFTY", "time": "*", "spot_pct": 0.3}, {"who": "index", "time": "*", "spot_pct": 0.1}]}
    assert ss.friction_of(table, "NIFTY", np.array([0]))[0] == pytest.approx(0.3)
    assert ss.friction_of(table, "BANKNIFTY", np.array([0]))[0] == pytest.approx(0.1)


def test_a_worker_waits_while_free_memory_is_under_the_floor():
    readings = iter([3.0, 5.9, 6.5])
    waits = []
    ss.wait_for_memory(6.0, read=lambda: next(readings), pause=waits.append)
    assert len(waits) == 2 and ss.free_memory_gb() > 0


def test_split_cells_writes_every_row_once_sorted_by_day(tmp_path):
    (tmp_path / "s").mkdir()
    for k in range(2):
        rows = {"cell": np.array([1, 25, 1, 25]), "day": np.array([5 - k, 3, 2 + k, 9]), "r": np.array([1.0, 2.0, 3.0, 4.0]) + k,
                "counts": np.array([[1, 2, 2], [25, 2, 2]])}
        np.savez(tmp_path / "s" / f"{k}.npz", **rows)
    ss.run_split_cells(tmp_path)
    with np.load(tmp_path / "cells" / "1.npz") as held:
        assert list(held["day"]) == sorted(held["day"]) and len(held["day"]) == 4
    assert json.loads((tmp_path / "cell_totals.json").read_text(encoding="utf-8")) == {"1": 4, "25": 4}


def test_a_candidate_finds_its_layer_a_cell_and_a_pullback_cannot():
    stock = {"average": "EMA", "fast": 9, "slow": 20, "tf": 45, "direction": "breakdown", "entry": "within 2", "who": "STOCK"}
    assert ss.candidate_key(stock) == (2, 4, 1, 1, 3)
    assert ss.candidate_key({**stock, "who": "NIFTY"})[4] == 1
    assert ss.candidate_key({**stock, "entry": "pullback"}) is None


def test_the_check_reads_real_results_and_says_when_it_is_too_few():
    rows = [{"session": "2026-10-2%d" % k, "recorded": {"net_r": v, "net_rs": 100 * v, "st_r": v - 0.1}} for k, v in enumerate((1.0, -1.0, 2.0))]
    got = ss.check_line(rows, np.array([True, False, True]))
    assert got["n"] == 2 and got["win_pct"] == 100.0 and got["rs_total"] == 300 and got["verdict"] == "too few to read"
    assert got["stress_r_assumed"] == pytest.approx(1.4)


def test_cell_ids_round_trip():
    cell = ss.cell_id(8, 3, 1, 4, 2)
    parts = ss.cell_parts(cell)
    assert parts["average"] == "DEMA" and (parts["fast"], parts["slow"]) == (8, 21)
    assert parts["tf"] == 30 and parts["direction"] == "breakdown" and parts["entry"] == "pullback" and parts["who"] == "BANKNIFTY"


def test_a_candidate_becomes_a_config_the_engine_accepts():
    parts = {"average": "DEMA", "fast": 10, "slow": 20, "tf": 45, "entry": "within 3", "direction": "breakout", "who": "STOCK"}
    config, missing = ss.preset(parts, {"supertrend": "both flipped", "volume": ">=1.5x", "rsi": "50-70", "VIX": "<14", "adx": ">=25", "time": "10:00-11:30"})
    assert config["ema"] == {"fast": 10, "slow": 20, "cross_within_bars": 3, "average": "DEMA", "only_that_candle": False, "mode": "cross", "min_age_bars": 0}
    assert config["supertrend"]["require_flip"] is True and config["volume"]["min_ratio"] == 1.5 and config["extras"]["adx"]["min"] == 25.0
    assert config["extras"]["time_window"]["from_minutes_after_open"] == 45
    assert missing == ["VIX <14"]
    # T-3125: the engine now reads what the search's candidates lean on, so a preset runs as tested
    rising, missing = ss.preset(parts, {"adx": ">=20 rising", "days to expiry": "8+", "gap": "against", "NIFTY day": "with", "strength vs NIFTY": "stronger"})
    assert missing == []
    assert rising["extras"]["adx"]["rising"] is True and rising["extras"]["adx"]["min"] == 20.0
    assert (rising["extras"]["days_to_expiry"]["min"], rising["extras"]["days_to_expiry"]["max"]) == (8, 400)
    assert rising["extras"]["gap"]["side"] == "against" and rising["extras"]["nifty_day"]["since_open_pct"] == 0.15 and rising["extras"]["strength"]["enabled"]
    assert rising["extras"]["direction"]["side"] == "breakout" and rising["extras"]["who"]["kind"] == "stock"
    assert af.validate_config(json.loads(json.dumps(config)))


def test_the_search_record_is_its_own_file(tmp_path, monkeypatch):
    from backtest import trial_ledger
    monkeypatch.setattr(trial_ledger, "__file__", str(tmp_path / "trial_ledger.py"))
    ss.write_record({"tried_combinations": 5, "shuffles": 200})
    row = json.loads((tmp_path / "research_searches.jsonl").read_text(encoding="utf-8"))
    assert row["exploratory"] is True and row["layer_b_combinations_tried"] == 5
