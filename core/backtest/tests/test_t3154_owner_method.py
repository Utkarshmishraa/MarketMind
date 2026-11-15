"""T-3154: the owner's method as engine settings and its study, on fixed bars. Pins: a running trend has no age limit; the defaults change nothing;
the hold plan's exit for each horizon, a gap through a stop fills at the open, an add fills after the candle that earned it; no later bar changes a
verdict or an exit; the study's tables read as the engine reads; the luck test breaks a filter constant across a day where a within-day shuffle cannot;
a bar past the holdout is refused before any candle exists; the named configs validate."""
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from shared.contracts import setup_evaluator as af
from backtest import ema_cross_cuts as ec
from backtest.setup_runs import my_strategies
from backtest.setup_view import WORDS, form_fields
from backtest.tools import ema_cross_timeframes_study as study
from backtest.tools import owner_method_study as o
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts.option_facts import bs_price

MONDAY = date(2023, 1, 2)


def session_days(count: int, start: date = MONDAY) -> list[date]:
    out, day = [], start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def bars_of(closes_per_day: list[list[float]], days: list[date] | None = None, minutes: int = 5) -> list[Bar]:
    days = days or session_days(len(closes_per_day))
    out = []
    for day, closes in zip(days, closes_per_day):
        for k, c in enumerate(closes):
            start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=k * minutes)
            out.append(Bar(start, c, c + 0.5, c - 0.5, c, 100.0))
    return out


def rising(days: int = 12, per_day: int = 75, step: float = 0.2, start: float = 1000.0) -> list[list[float]]:
    return [[start + step * (d * per_day + k) for k in range(per_day)] for d in range(days)]


def hold(**kw) -> dict:
    return af.validate_config({"hold": kw})["hold"]


# ------------------------------------------------------------------------------------------- engine settings

def test_defaults_change_nothing_for_a_config_that_names_no_new_setting():
    cfg = af.validate_config({})
    assert cfg["ema"]["mode"] == "cross" and cfg["ema"]["min_age_bars"] == 0
    assert cfg["hold"]["horizon"] == "same_day" and cfg["hold"]["add_on_strength"]["enabled"] is False
    bars = bars_of(rising())
    at = bars[-1].ts
    verdict = af.evaluate_idea(af.IdeaFacts("i", "X", 1, at), bars, af.validate_config({"volume": {"enabled": False}, "supertrend": {"require_green": False}}))
    assert verdict["conditions"][0]["key"] == "ema_cross" and verdict["verdict"] == af.FAILS   # an old cross still fails the cross rule


@pytest.mark.parametrize("raw, word", [
    ({"ema": {"mode": "sideways"}}, "ema.mode"), ({"ema": {"min_age_bars": -1}}, "ema.min_age_bars"), ({"hold": {"horizon": "forever"}}, "hold.horizon"),
    ({"hold": {"sessions": 0}}, "hold.sessions"), ({"hold": {"stop_atr": -1.0}}, "hold.stop_atr"), ({"hold": {"horizon": "stop_target"}}, "hold.horizon"),
    ({"hold": {"add_on_strength": {"max_adds": 9}}}, "hold.add_on_strength.max_adds")])
def test_new_settings_are_validated(raw, word):
    with pytest.raises(af.ConfigError) as caught:
        af.validate_config(raw)
    assert any(p.startswith(word) for p in caught.value.problems)


def test_every_new_setting_is_on_the_form_with_plain_words():
    paths = {f["path"] for group in form_fields() for f in group["fields"]}
    for path in ("ema.mode", "ema.min_age_bars", "hold.horizon", "hold.sessions", "hold.stop_atr", "hold.target_atr", "hold.add_on_strength.enabled"):
        assert path in paths and path in WORDS


def test_running_trend_passes_far_beyond_the_old_limits_and_keeps_a_minimum_age():
    bars = bars_of(rising(days=30))
    at = bars[-1].ts
    idea = af.IdeaFacts("i", "X", 1, at)
    base = {"volume": {"enabled": False}, "supertrend": {"require_green": False}}
    old = af.evaluate_idea(idea, bars, af.validate_config({**base, "ema": {"cross_within_bars": 20}}))
    assert old["verdict"] == af.FAILS                 # 30 sessions of trend is past the 20 candle limit and the 30 candle search
    age = af.evaluate_idea(idea, bars, af.validate_config({**base, "ema": {"mode": "running", "min_age_bars": 0}}))["conditions"][0]["value"]["age_candles"]
    assert age > af.CROSS_SEARCH_BARS
    assert af.evaluate_idea(idea, bars, af.validate_config({**base, "ema": {"mode": "running", "min_age_bars": age}}))["verdict"] == af.QUALIFIES
    too_much = af.evaluate_idea(idea, bars, af.validate_config({**base, "ema": {"mode": "running", "min_age_bars": age + 1}}))
    assert too_much["verdict"] == af.FAILS and too_much["failed"] == ["ema_trend"]
    assert af.evaluate_idea(af.IdeaFacts("i", "X", -1, at), bars, af.validate_config({**base, "ema": {"mode": "running"}}))["verdict"] == af.FAILS   # mirror


def test_running_trend_reads_no_later_bar():
    bars = bars_of(rising(days=12))
    at = bars[600].ts
    cfg = af.validate_config({"volume": {"enabled": False}, "ema": {"mode": "running", "min_age_bars": 5}})
    idea = af.IdeaFacts("i", "X", 1, at)
    clean = af.evaluate_idea(idea, bars[:600], cfg)
    poisoned = [*bars[:600], *(Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 1.0) for b in bars[600:])]
    assert af.evaluate_idea(idea, poisoned, cfg) == clean


def test_time_window_is_the_entry_window():
    bars = bars_of(rising())
    base = {"volume": {"enabled": False}, "ema": {"mode": "running"}, "extras": {"time_window": {"enabled": True, "from_minutes_after_open": 255, "to_minutes_after_open": 375}}}
    day = bars[-1].session
    early = af.IdeaFacts("i", "X", 1, datetime(day.year, day.month, day.day, 11, 0, tzinfo=IST))
    late = af.IdeaFacts("i", "X", 1, datetime(day.year, day.month, day.day, 13, 30, tzinfo=IST))
    assert af.evaluate_idea(early, bars, af.validate_config(base))["failed"] == ["time_window"]
    assert af.evaluate_idea(late, bars, af.validate_config(base))["verdict"] == af.QUALIFIES


# ------------------------------------------------------------------------------------------- the hold plan

TWO_FOUR = [[100.0, 101.0, 102.0], [110.0, 111.0, 112.0], [120.0, 121.0, 122.0], [130.0, 131.0, 132.0], [140.0, 141.0, 142.0]]


@pytest.mark.parametrize("setting, price, on_day", [
    ({"horizon": "same_day"}, 102.0, 0), ({"horizon": "next_open"}, 110.0, 1), ({"horizon": "next_close"}, 112.0, 1),
    ({"horizon": "sessions", "sessions": 3}, 132.0, 3)])
def test_each_horizon_exits_where_it_says(setting, price, on_day):
    bars = bars_of(TWO_FOUR)
    days = session_days(5)
    done = af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, hold(**setting))
    assert done["complete"] and done["price"] == price and done["exit_at"].date() == days[on_day]


def test_horizon_past_the_bars_is_incomplete_never_a_result():
    bars = bars_of(TWO_FOUR)
    done = af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, hold(horizon="sessions", sessions=9))
    assert done["complete"] is False and done["reason"] == "NO_MORE_BARS"


def test_exit_reads_no_bar_after_it():
    bars = bars_of(TWO_FOUR)
    plan = hold(horizon="next_close")
    clean = af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, plan)
    after = [b for b in bars if b.ts > clean["exit_at"]]
    poisoned = [*(b for b in bars if b.ts <= clean["exit_at"]), *(Bar(b.ts, 1.0, 1.0, 1.0, 1.0, 1.0) for b in after)]
    assert after and af.held_exit(100.0, 1, 1.0, bars[0].ts, poisoned, plan) == clean


def test_gap_through_the_stop_fills_at_the_open_not_at_the_stop():
    closes = [[100.0, 100.0, 100.0], [90.0, 89.0, 88.0], [87.0, 86.0, 85.0]]
    done = af.held_exit(100.0, 1, 2.0, bars_of(closes)[0].ts, bars_of(closes), hold(horizon="sessions", sessions=2, stop_atr=2.0))
    assert done["reason"] == "STOP_GAP" and done["price"] == 90.0     # a stop at 96 could not be filled overnight
    mirror = [[100.0, 100.0], [110.0, 111.0], [112.0, 113.0]]
    down = af.held_exit(100.0, -1, 2.0, bars_of(mirror)[0].ts, bars_of(mirror), hold(horizon="next_close", stop_atr=2.0))
    assert down["reason"] == "STOP_GAP" and down["price"] == 110.0


def test_stop_and_target_only_runs_until_one_is_hit_and_stop_wins_a_tie():
    closes = [[100.0 + k for k in range(4)], [104.0 + k for k in range(4)]]
    bars = bars_of(closes)
    assert af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, hold(horizon="stop_target", target_atr=4.4))["reason"] == "TARGET"
    wide = [Bar(bars[0].ts, 100.0, 110.0, 90.0, 100.0, 1.0)]
    assert af.held_exit(100.0, 1, 1.0, wide[0].ts, wide, hold(horizon="stop_target", stop_atr=5.0, target_atr=5.0))["reason"] == "STOP"


def test_contract_last_day_ends_a_hold():
    days = session_days(5)
    bars = bars_of(TWO_FOUR, days)
    done = af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, hold(horizon="sessions", sessions=3), last_day=days[1])
    assert done["reason"] == "CONTRACT_LAST_DAY" and done["price"] == 112.0


def test_add_on_strength_is_a_switch_and_fills_after_the_candle_that_earned_it():
    bars = bars_of([[100.0, 103.0, 104.0, 105.0], [106.0, 107.0]])
    off = af.held_exit(100.0, 1, 2.0, bars[0].ts, bars, hold(horizon="next_close"))
    assert off["adds"] == []
    on = af.held_exit(100.0, 1, 2.0, bars[0].ts, bars, hold(horizon="next_close", add_on_strength={"enabled": True, "after_atr": 1.0, "max_adds": 2}))
    assert [a["price"] for a in on["adds"]] == [104.0, 105.0]     # 103 earns the first (102+) and the next bar's open fills it; 104 earns the second (104+)
    assert on["price"] == off["price"]


# ------------------------------------------------------------------------------------------- the study reads as the engine reads

def test_signed_age_is_the_engines_trend_age():
    closes = list(np.concatenate((np.linspace(100, 90, 60), np.linspace(90, 120, 80))))
    fast, slow = af.average_line("EMA", closes, 9), af.average_line("EMA", closes, 20)
    fa, sa = np.array(fast, dtype=float), np.array(slow, dtype=float)
    ages = o.signed_age(fa, sa)
    for i in (40, 65, 90, 139):
        for side in (1, -1):
            age = af.trend_age(fast[:i + 1], slow[:i + 1], side)
            run = ages[i] * side
            assert (age is None and run <= 0) or (age is not None and run - 1 == age)


def test_a_study_setup_picks_what_the_engine_passes():
    bars = bars_of(rising(days=14) + [[1200.0 - 0.3 * k for k in range(75)] for _ in range(2)])
    facts = ec.build_days(bars)
    tables = o.signal_tables(bars, facts.days, facts.open_minute, {"EMA9/20": o.LINES["EMA9/20"]}, (60,))
    cfg = {"line": "EMA9/20", "tf": 60, "rule": ("running", 10), "st": True, "rsi": None, "window": (255, 375)}
    mask = o.side_mask(tables, cfg, 1)
    engine = af.validate_config({"timeframe_minutes": 60, "volume": {"enabled": False}, "ema": {"mode": "running", "min_age_bars": 10},
                                 "extras": {"time_window": {"enabled": True, "from_minutes_after_open": 255, "to_minutes_after_open": 375}}})
    checked = 0
    for di, d in enumerate(facts.days):
        day = ec.from_day(int(d))
        for si, minute in enumerate(o.SLOTS):
            if minute % 60:
                continue
            verdict = af.evaluate_idea(af.IdeaFacts("i", "X", 1, o.at_clock(day, minute)), bars, engine)["verdict"]
            assert (verdict == af.QUALIFIES) == bool(mask[di, si]), (day, minute, verdict)
            checked += verdict == af.QUALIFIES
    assert checked > 0


def test_the_within_rule_is_the_engines_cross_within():
    # falling long enough for the averages to warm up first: the very first run of a series has no cross behind it
    bars = bars_of([[1000.0 - (d * 75 + k) * 0.5 for k in range(75)] for d in range(6)] + [[775.0 + (d * 75 + k) * 0.5 for k in range(75)] for d in range(6)])
    facts = ec.build_days(bars)
    tables = o.signal_tables(bars, facts.days, facts.open_minute, {"EMA9/20": o.LINES["EMA9/20"]}, (60,))
    mask = o.side_mask(tables, {"line": "EMA9/20", "tf": 60, "rule": ("within", 5), "st": False, "rsi": None, "window": (0, 400)}, 1)
    engine = af.validate_config({"timeframe_minutes": 60, "volume": {"enabled": False}, "supertrend": {"require_green": False}, "ema": {"cross_within_bars": 5}})
    agree = 0
    for di, d in enumerate(facts.days):
        for si, minute in enumerate(o.SLOTS):
            if minute % 60 == 0:
                got = af.evaluate_idea(af.IdeaFacts("i", "X", 1, o.at_clock(ec.from_day(int(d)), minute)), bars, engine)["verdict"] == af.QUALIFIES
                assert got == bool(mask[di, si])
                agree += got
    assert agree >= 1


@pytest.mark.parametrize("horizon, where", [("same_day", (0, "close")), ("next_open", (1, "open")), ("1", (1, "close")), ("3", (3, "close"))])
def test_a_study_horizon_exits_where_the_engine_exits(horizon, where):
    assert o.exit_of(0, horizon) == where
    bars = bars_of(TWO_FOUR)
    done = af.held_exit(100.0, 1, 1.0, bars[0].ts, bars, af.validate_config({"hold": o.hold_setting(horizon)})["hold"])
    day = session_days(5)[where[0]]
    assert done["exit_at"].date() == day
    assert done["price"] == TWO_FOUR[where[0]][0 if where[1] == "open" else -1]


def test_study_entry_is_the_bar_after_the_close():
    bars = bars_of(rising(days=2))
    base, facts = ec.build_base(bars), ec.build_days(bars)
    entry = o.entry_table(base, facts.days, facts.open_minute)
    assert entry[0, o.SLOTS.index(15)] == bars[3].open    # the candle closing at 09:30: the 09:30 bar's open, never its own close
    assert entry[1, o.SLOTS.index(360)] == bars[75 + 72].open


def test_modelled_outcome_holds_decay_friction_and_stays_apart_from_the_underlying():
    days = session_days(3)
    entry = np.full((3, len(o.SLOTS)), np.nan)
    entry[0, o.SLOTS.index(255)] = 20000.0
    day_open, day_close = np.array([20000.0] * 3), np.array([20000.0] * 3)
    expiry = days[-1] + timedelta(days=30)

    class Flat:
        pass
    import option_charges as oc
    pricing = o.Pricing("NIFTY", {}, 0.05, oc.backtest_costs(oc.load_costs()), oc.load_friction(), 50)
    got = o.outcome_tables(days, entry, day_open, day_close, [0.15] * 3, [[expiry]] * 3, [50.0] * 3, pricing, lambda d, e: 50, o.SLOTS)
    si, hi = o.SLOTS.index(255), o.HORIZONS.index("1")
    assert got["move"][0, si, hi] == 0                         # no move at all
    assert got["net"][0, 0, 0, si, hi] < got["decay"][0, 0, 0, hi] < 0   # decay alone loses, friction and charges take more on top
    assert got["stress"][0, 0, 0, si, hi] < got["net"][0, 0, 0, si, hi]
    assert np.isnan(got["net"][0, 0, 2, si, hi])               # nothing past the sessions held, and no entry on a day with no price
    assert np.isnan(got["net"][0, 0, 0, si, o.HORIZONS.index("5")])
    at_in, at_out = o.at_clock(days[0], 255), o.at_clock(days[1], 375)
    expiry_at = __import__("shared.session").session.option_expiry_at(expiry, index=True).astimezone(o.IST)
    p_in = bs_price(20000.0, 20000.0, o.years_between(expiry_at, at_in), 0.15, 0.05, "CE")
    p_out = bs_price(20000.0, 20000.0, o.years_between(expiry_at, at_out), 0.15, 0.05, "CE")
    assert got["decay"][0, 0, 0, hi] == pytest.approx((p_out / p_in - 1) * 100, abs=1e-3)


def test_session_length_comes_from_the_session_owner():
    assert o.session_minutes(MONDAY) == 375 and o.at_clock(MONDAY, 0) == __import__("shared.session").session.fetch_start(MONDAY)


def test_near_never_enters_on_the_contracts_last_day_and_far_is_far():
    day = date(2023, 1, 5)
    expiries = [day, date(2023, 1, 12), date(2023, 1, 25)]
    assert o.expiry_choice(expiries, day, day, "near") == date(2023, 1, 12)
    assert o.expiry_choice(expiries, day, day, "far") == date(2023, 1, 25)
    assert o.expiry_choice(expiries, day, date(2023, 1, 13), "near") == date(2023, 1, 25)


# ------------------------------------------------------------------------------------------- the luck test

def test_luck_test_breaks_a_filter_constant_across_a_day():
    rng = np.random.default_rng(1)
    days = 400
    y = rng.normal(0, 1, (days, 24))
    good_days = rng.random(days) < 0.3
    y[good_days] += 3.0                     # a day-level filter that truly works
    d = np.nonzero(good_days)[0]
    s = rng.integers(0, 24, len(d))
    real = y[d, s].mean()
    within = np.array([y[d, rng.permuted(np.arange(24))[s]].mean() for _ in range(100)])   # a shuffle inside each day keeps the filter's whole effect
    assert real <= np.quantile(within, 0.95) + 0.2
    means = o.luck_means(y, d, s, o.day_perms(days, 200, 3))
    assert real > np.quantile(means, 0.95) + 1.0
    # on noise it does not claim anything
    noise = rng.normal(0, 1, (days, 24))
    assert abs(o.luck_means(noise, d, s, o.day_perms(days, 200, 4)).mean() - noise.mean()) < 0.1


def test_time_shift_keeps_runs_of_days_together():
    shifts = o.day_shifts(500, 10, 2)
    for row in shifts:
        assert all((row[(i + 1) % 500] - row[i]) % 500 == 1 for i in range(499))
        assert row[0] != 0


def test_walk_scores_choose_on_earlier_years_only():
    years = np.array([2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2024])
    counts = np.full((1, 9), 50.0)
    sums = np.array([[5.0, 5, 5, 5, 10, 10, 10, 5, 5]])
    score, n, chosen = o.walk_scores(sums, counts, years)
    assert chosen[0] == 4 and n[0] == 250 and score[0] == pytest.approx(40 / 250)
    losing_early = np.array([[-5.0, -5, -5, -5, 100, 100, 100, 100, 100]])
    assert np.isnan(o.walk_scores(losing_early, counts, years)[0][0]) or o.walk_scores(losing_early, counts, years)[2][0] < 4


def test_drawdown_and_one_at_a_time():
    assert o.drawdown(np.array([10.0, -5.0, -7.0, 3.0]))["worst_fall"] == -12.0
    assert o.drawdown(np.array([10.0, -5.0, -7.0, 3.0]))["longest_losing_run"] == 2
    assert list(o.not_overlapping(np.array([1, 2, 3, 4, 6]), "2")) == [0, 3]
    assert list(o.not_overlapping(np.array([1, 2, 3]), "same_day")) == [0, 1, 2]


def search_fixture(edge: float) -> dict:
    rng = np.random.default_rng(7)
    days = 1500
    data: dict = {"days": np.arange(days) + 16000}
    data["year"] = np.array([2016 + min(i * 9 // days, 8) for i in range(days)])
    shape = (2, 2, days, len(o.SLOTS), len(o.HORIZONS))
    data["net"] = rng.normal(0, 5, shape).astype(np.float32)
    trend = rng.random(days) < 0.5
    for tf in o.TFS:
        data[f"st:{tf}"] = np.full((days, len(o.SLOTS)), 1, dtype=np.int8)
        data[f"rsi:{tf}"] = np.full((days, len(o.SLOTS)), 50.0, dtype=np.float32)
        for line in o.LINES:
            data[f"age:{line}:{tf}"] = np.where(trend[:, None], 200, -200) * np.ones((days, len(o.SLOTS)), dtype=np.int32)
    data["net"][0, :, trend, :, :] += edge
    return data


def test_search_finds_a_true_filter_and_not_noise_and_far_only_reads_only_far():
    real = o.search_symbol(search_fixture(3.0), 0, 20, expiries=("far",))
    assert real["beats_luck_95"] and all(r["expiry"] == "far" for r in real["top"])
    noise = o.search_symbol(search_fixture(0.0), 0, 20, expiries=("far",))
    assert not noise["beats_luck_95"]
    assert o.stable_pick(real["top"])["neighbours_median"] > 1


# ------------------------------------------------------------------------------------------- holdout, configs

def test_a_bar_past_the_holdout_is_refused_before_any_candle():
    days = session_days(3)
    bars = bars_of(rising(days=3), days)
    kept = {d.isoformat() for d in days}
    with pytest.raises(study.HoldoutReadError):
        study.development_bars(bars, kept, days[0].isoformat())
    assert study.development_bars(bars, set(), days[0].isoformat()) == []


def test_build_reads_history_only_through_the_holdout_guard():
    source = __import__("inspect").getsource(o.build_symbol) + __import__("inspect").getsource(o.run_plans)
    assert source.count('cache.bars("5minute", symbol)') == source.count('study.development_bars(cache.bars("5minute", symbol)')


def test_owner_method_rows_validate_and_stay_research_with_a_held_plan():
    rows = {r["id"]: r for r in my_strategies() if r["id"].startswith("owner-")}
    assert {"owner-p1-index-calls-late", "owner-p2-strong-running-trend", "owner-p3-slower-clock"} <= set(rows)
    for row in rows.values():
        cfg = af.validate_config(row["settings"])
        assert row["status"] == "research" and row["evidence"]
        assert cfg["hold"]["horizon"] != "same_day"


def test_a_preset_converts_to_settings_the_engine_accepts():
    for key, cfg in o.PRESETS.items():
        settings = af.validate_config(o.engine_settings(cfg, "breakout", "next_open"))
        assert settings["hold"]["horizon"] == "next_open" and settings["timeframe_minutes"] == cfg["tf"]
    assert af.validate_config(o.engine_settings(o.PRESETS["R1"], None, "2"))["ema"]["mode"] == "running"


# ------------------------------------------------------------------------------------------------- T-3165: the owner's index rule

def test_t3165_the_true_monthly_is_the_last_expiry_of_its_month_past_the_exit():
    book = [date(2023, 1, 5), date(2023, 1, 12), date(2023, 1, 25), date(2023, 2, 2), date(2023, 2, 23), date(2023, 3, 29)]
    assert o.expiry_choice(book, date(2023, 1, 9), date(2023, 1, 11), "monthly") == date(2023, 1, 25)
    assert o.expiry_choice(book, date(2023, 1, 23), date(2023, 1, 25), "monthly") == date(2023, 2, 23)   # never expires on the exit
    assert o.expiry_choice(book, date(2023, 1, 9), date(2023, 1, 9), "near") == date(2023, 1, 12)


def t3165_rows(days: int, exit_after: int = 2) -> np.ndarray:
    rows = np.full((2, days, 5), np.nan)
    for d in range(days - exit_after):
        rows[:, d] = (1.0, 100.0, 1000.0, 0.5, d + exit_after)
    return rows


def test_t3165_one_position_at_a_time_a_new_contract_only_while_the_trend_still_agrees():
    signal = np.array([0, 1, 1, 1, 1, 1, 0, -1, -1, 0, 0, 0], dtype=np.int8)
    rows = t3165_rows(len(signal))
    assert o.walk_trades(signal, rows, "2", True) == [(1, 0), (4, 0), (7, 1)]   # out on day 3's close, in on day 4; no trade with no signal
    assert o.walk_trades(signal, rows, "2", False) == [(1, 0), (7, 1)]          # no new contract until the trend has gone away


def test_t3165_an_open_exit_frees_that_session_and_a_session_with_no_price_is_skipped():
    signal = np.ones(6, dtype=np.int8)
    rows = t3165_rows(6, 1)
    assert o.walk_trades(signal, rows, "next_open", True) == [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]
    rows[0, 1] = np.nan
    assert o.walk_trades(signal, rows, "next_open", True)[:2] == [(0, 0), (2, 0)]


def test_t3165_the_signal_of_a_day_knows_only_candles_closed_before_it():
    days = session_days(400)
    closes = [(d, 1000.0 + i) for i, d in enumerate(days)]
    plain = o.trend_signal(closes, days, ("EMA", 9, 20))
    future = [(d, c if i < 300 else 1.0) for i, (d, c) in enumerate(closes)]   # a crash from session 300 on
    crashed = o.trend_signal(future, days, ("EMA", 9, 20))
    assert plain[-1] == 1 and (plain[:301] == crashed[:301]).all() and crashed[-1] != 1
    assert (plain[:5] == 0).all()   # too few candles: no trade, never a pass


def test_t3165_rupees_a_lot_falling_quarters_and_the_worst_trade():
    days = session_days(70)
    rows = np.full((2, 70, 5), np.nan)
    rows[0, 3] = (5.0, 500.0, 1000.0, 4.0, 4)
    rows[1, 10] = (-20.0, -200.0, 1000.0, -21.0, 11)
    words = np.array(["down"] * 70, dtype=object)
    r = o.read_trades([(3, 0), (10, 1)], rows, days, words, 180.0)
    assert r["n"] == 2 and r["rupees_mean"] == 150 and r["rupees_mean_less_benchmark"] == -30 and r["by_side"]["PE"]["rupees_mean"] == -200
    assert r["worst_trade"]["rupees"] == -200 and r["worst_trade"]["side"] == "PE" and r["quarters"]["down"]["n"] == 2 and r["worst_fall_rupees"] == -200
