"""The momentum continuation study (owner 7 Nov 2026): facts known at the close, mirrored for falls; the rule list; the owner's pullback. Mocked bars, fixed dates, never an order."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from shared.contracts import setup_evaluator as af
from backtest.tools import momentum_continuation_study as m

START = date(2024, 1, 1)


def sessions(n: int) -> list[date]:
    out, day = [], START
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def bars_of(closes: list[float]) -> tuple:
    c = np.array(closes, dtype=float)
    return sessions(len(c)), c, c + 2, c - 2, c, np.full(len(c), 100.0)


def wave(n: int = 120, seed: int = 7) -> list[float]:
    rng = np.random.default_rng(seed)
    return list(100 + np.cumsum(rng.normal(0.1, 1.0, n)))


def test_a_run_of_big_closes_is_counted_and_mirrored():
    closes = [100.0] * 30 + [101.0, 103.0, 106.0, 110.0]
    facts = m.day_facts(*bars_of(closes))
    assert facts["run"][1][-1] == 4 and facts["run"][-1][-1] == 0
    assert facts["big_run"][1][-1] >= 3
    down = m.day_facts(*bars_of([100.0] * 30 + [99.0, 97.0, 94.0, 90.0]))
    assert down["run"][-1][-1] == 4 and down["run"][1][-1] == 0
    assert down["ret1"][-1][-1] > 0 and down["ret1"][1][-1] < 0


def test_a_fact_never_reads_a_later_day():
    closes = wave(200)
    whole = m.day_facts(*bars_of(closes))
    later = list(closes)
    later[150:] = [c * 3 for c in closes[150:]]
    changed = m.day_facts(*bars_of(later))
    for name, sides in whole.items():
        for s in (1, -1):
            assert np.allclose(sides[s][:150], changed[name][s][:150], equal_nan=True), name


def test_the_volume_ratio_excludes_today_from_the_usual():
    days, o, h, l, c, v = bars_of(wave(60))
    v[-1] = 400.0
    assert m.day_facts(days, o, h, l, c, v)["volume"][1][-1] == 4.0


def test_the_closed_week_read_is_the_live_rule():
    days, _, _, _, closes, _ = bars_of(wave(220))
    day_sign, week_sign = m.closed_trends(days, closes)
    trend = {"average": "EMA", "fast": 9, "slow": 20}
    pairs = list(zip(days, map(float, closes)))
    for i in (60, 120, 160, 190, 218):
        want = af.closed_day_week_trend(pairs, days[i + 1], trend)
        agreed = day_sign[i] if day_sign[i] == week_sign[i] else 0
        if want is None:
            assert not np.isfinite(week_sign[i])
        else:
            assert agreed == want, i


def test_a_locked_stock_is_left_out_and_only_from_the_lock_on():
    c = np.array([100.0] * 10 + [105.0] + [106.0 + k for k in range(70)])
    h, l = c + 1, c - 1
    h[10] = c[10]                  # +5 %, closed exactly on its high: a fixed limit
    out = m.price_banded(h, l, c)
    assert not out[:10].any()      # never earlier: only this day and earlier ones are read
    assert out[10] and out[10 + m.BAND_LOOKBACK] and not out[11 + m.BAND_LOOKBACK]
    flat = c.copy()
    assert m.price_banded(flat, flat, flat).all()     # never moved all day
    free = m.price_banded(c + 1, c - 1, c)     # the same +5 % not on its high: traded freely
    assert not free.any()


def test_a_rule_never_passes_on_an_unknown_fact():
    table = {"run": np.array([3.0, np.nan]), "rsi_day": np.array([80.0, 80.0])}
    conditions = (("a", "run", ">=", 2), ("b", "rsi_day", ">=", 70.0))
    assert m.rule_mask(table, conditions).tolist() == [True, False]


def test_the_rule_list_never_puts_two_conditions_of_one_fact_together():
    conditions = (("a", "x", ">=", 1), ("b", "x", ">=", 2), ("c", "y", ">=", 1))
    assert m.rule_list(conditions, 3) == [(0,), (1,), (2,), (0, 2), (1, 2)]
    assert m.rule_from_words(m.rule_words((0, 3))) == (0, 3)


def test_the_owner_pullback_touches_or_dips_and_closes_back():
    slow = np.array([100.0, 100.0, 100.0, 100.0])
    fast = np.array([101.0, 101.0, 101.0, 101.0])
    close = np.array([103.0, 102.0, 102.0, 99.5])
    low = np.array([102.0, 100.1, 99.5, 99.0])       # 1: inside the band over the line; 2: a small dip under it, closed back; 3: closed under: no
    assert m.touched(close + 1, low, close, fast, slow, 1, m.TOUCH_DAY).tolist() == [False, True, True, False]
    assert not m.touched(close + 1, low - 5, close, fast, slow, 1, m.TOUCH_DAY).any()     # a fall through the band is no slight dip
    high, mirror = 200 - low, 200 - close
    assert m.touched(high, mirror - 1, mirror, 200 - fast, 200 - slow, -1, m.TOUCH_DAY).tolist() == [False, True, True, False]


def test_a_stock_has_no_weekly_so_the_weekly_type_is_a_modelled_one_and_an_index_uses_its_own():
    days = [date(2024, 1, 8), date(2024, 1, 9)]
    listed = [date(2024, 1, 11), date(2024, 1, 25)]
    assert m.contract_of(0, False, days, 0, 1, listed, lambda a, b: 99) == date(2024, 1, 15)
    assert m.contract_of(0, True, days, 0, 1, listed, lambda a, b: 99) == date(2024, 1, 11)
    assert m.contract_of(1, True, days, 0, 1, listed, lambda a, b: 99) == date(2024, 1, 25)


def test_one_position_at_a_time_counts_the_entry_session():
    picks = np.array([1, 2, 3, 4, 8])
    assert m.one_at_a_time(picks, 2, "open").tolist() == [0, 2, 4]     # in on day 2, out at 3's close; the pick of 3 enters on 4
    assert m.one_at_a_time(picks, 2, "close").tolist() == [0, 3, 4]    # in at 1's close, out at 3's; the pick of 3 would enter on the exit's close


def test_the_nested_walk_chooses_on_earlier_years_alone():
    years = np.array([2019, 2020, 2021, 2022, 2023, 2024])
    splits = (((2019,), (2020,)),)
    counts = np.full((2, 6), 200.0)
    sums = np.array([[400.0, -100.0, 0, 0, 0, 0], [100.0, 900.0, 0, 0, 0, 0]])
    mean, trades, chosen = m.nested_walk(sums, counts, years, splits)
    assert chosen == [0] and trades == 200 and mean == -0.5     # rule 1's better 2020 cannot pick it


def test_the_day_clustered_t_treats_one_day_as_one():
    values = np.array([1.0, 1.0, 1.0, 1.0, -1.0, 0.5])
    day = np.array([0, 0, 0, 0, 1, 2])
    assert m.clustered_t(values, day) == round((0.5 / 3) / (np.std([1.0, -1.0, 0.5], ddof=1) / np.sqrt(3)), 2)


def test_every_condition_reads_a_fact_the_table_holds():
    assert {c[1] for c in m.CONDITIONS} <= set(m.OWN_FACTS) | set(m.ACROSS)
    assert all(words in {c[0] for c in m.CONDITIONS} for words in m.PULLBACKS)
    assert len({c[0] for c in m.CONDITIONS}) == len(m.CONDITIONS)


def test_more_luck_draws_join_their_own_kind_and_can_lift_the_line(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s_more").mkdir()
    name = "stock_CE_open_3m.npz"
    np.savez(tmp_path / "s" / name, luck=np.array([[1.0, 0.0], [2.0, 0.0], [90.0, 0.0]]), n_maps=2)
    np.savez(tmp_path / "s_more" / name, luck=np.array([[50.0, 0.0], [60.0, 0.0]]), n_maps=1)
    found = m.read_search(tmp_path, "stock", 0, "open|3m")
    assert found["n_maps"] == 3 and found["luck"][:, 0].tolist() == [1.0, 2.0, 50.0, 90.0, 60.0]
    lines = m.luck_lines([found])
    assert lines["moved_typical"] == 2.0 and lines["shifted_typical"] == 75.0


def test_a_rule_passes_only_with_every_check():
    good = {"oos": 50.0, "windows": {k: {"beats_control": True} for k in "abc"}, "walk_forward_all": {"excess_t": 2.5, "mean": 9.0, "control": 1.0}, "rupees_less_benchmark": 10, "stress_mean": 1.0, "one_at_a_time": {"mean": 1.0}}
    assert m.passes(good, 40.0, 42.0)["passes"]
    assert not m.passes(good, 40.0, 51.0)["passes"]     # under one luck line
    assert not m.passes({**good, "rupees_less_benchmark": -1}, 40.0, 42.0)["passes"]
    assert not m.passes({**good, "windows": {"a": {"beats_control": True}}}, 40.0, 42.0)["passes"]
