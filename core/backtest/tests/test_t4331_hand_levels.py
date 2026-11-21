"""T-4331 hand-levels study on small hand-built bars (answers worked out in the comments). Pins: the level marker uses only bars completed
before the day's open (a moved future bar changes nothing; the unfinished week never makes a WEEK level); merge keeps the higher rank;
the touch outcome labels; the fade, retest and chop-then-confirm rules decide at the close of a bar (later bars never change a signal) and
say HOLD or BREAK by side; the trade walk (stop first when a bar holds both, a gap through the stop fills at the open, costs in R); random
levels keep the count per rank, the spacing and the seed; the report blocks (variant list = the counted tries, comparison with random
levels, the grade is never above NO EDGE without the checks)."""
import copy
import json
from datetime import date, timedelta

import numpy as np

from backtest.research import hand_level_events as ev
from backtest.research import hand_level_report as rep
from backtest.research import hand_levels as hl
from backtest.tools import hand_levels_study as study

CFG = json.loads(study.PREREG.read_text(encoding="utf-8"))
LV = LEVELS = CFG["levels"]


# ---------------------------------------------------------------------------------------------------------------- the marker
def daily(n=420, seed=7):
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    high, low = close + rng.uniform(0.2, 1.0, n), close - rng.uniform(0.2, 1.0, n)
    dates, d = [], date(2025, 1, 1)
    while len(dates) < n:
        if d.weekday() < 5:
            dates.append(d)
        d += timedelta(days=1)
    return dates, close, high, low


def series_of(dates, close, high, low):
    return hl.daily_series(dates, close, high, low, close, int(LV["atr_period"]))


def keyed(res):
    return [(x.price, x.kind, x.rank, x.known_on, x.source) for x in res["levels"]]


def test_a_moved_future_bar_does_not_change_the_days_levels():
    dates, c, h, l = daily()
    day_i = 380
    base = hl.levels_for(series_of(dates, c, h, l), dates[day_i], LV)
    h2, l2, c2 = h.copy(), l.copy(), c.copy()
    h2[day_i:] += 500.0                       # the day itself and every later bar moved: a spike no level may see
    l2[day_i + 3:] -= 500.0
    c2[day_i:] += 7.0
    moved = hl.levels_for(series_of(dates, c2, h2, l2), dates[day_i], LV)
    assert keyed(base) == keyed(moved) and base["atr"] == moved["atr"] and base["pc"] == moved["pc"]
    h3 = h.copy()
    h3[day_i - 1] += 500.0                    # the last COMPLETED bar is an input: moving it does change the set
    assert hl.levels_for(series_of(dates, c, h3, l), dates[day_i], LV)["atr"] != base["atr"]


def test_the_unfinished_week_never_makes_a_week_level():
    dates, c, h, l = daily()
    wed = next(i for i in range(300, 400) if dates[i].weekday() == 2)
    monday = dates[wed - 2]
    raw, _ = hl.raw_levels(series_of(dates, c, h, l), dates[wed], LV)
    assert all(x.known_on < monday for x in raw if x.source in ("week_swing", "last_week"))
    assert all(x.known_on < dates[wed] for x in raw)           # nothing is known from the day itself or later


def test_swing_fractal_by_hand():
    highs = [1, 2, 5, 3, 2, 2, 6, 3, 1, 1]
    lows = [h - 1 for h in highs]
    # N = 2: index 2 (5 > 1, 2 and >= 3, 2) is a swing high; index 6 (6 > 2, 2 and >= 3, 1) is one; the lows mirror nothing but index 0..1 / 8..9 edges
    assert [i for i, k in hl.swings(highs, lows, 2, 0, 9) if k == "H"] == [2, 6]
    assert [i for i, k in hl.swings(highs, lows, 2, 0, 7) if k == "H"] == [2]      # index 6 needs bars 7 and 8: not confirmed at last = 7


def test_the_unfinished_month_never_makes_a_month_level():
    dates, c, h, l = daily()
    day = next(d for d in dates[300:400] if d.day in (10, 11, 12))
    first_of_month = date(day.year, day.month, 1)
    raw, _ = hl.raw_levels(series_of(dates, c, h, l), day, LV)
    month_levels = [x for x in raw if x.source in ("month_swing", "last_month")]
    assert month_levels and all(x.known_on < first_of_month for x in month_levels)
    assert {x.rank for x in raw} == {hl.DAY, hl.WEEK, hl.MONTH, hl.YEAR}


def test_merge_keeps_the_higher_rank_confluence_and_the_band_drops_far_levels():
    a = hl.Level(100.0, "H", hl.DAY, date(2026, 1, 5), "x")
    b = hl.Level(100.2, "H", hl.YEAR, date(2026, 1, 2), "y")
    c = hl.Level(110.0, "L", hl.WEEK, date(2026, 1, 3), "z")
    kept = hl.merge([a, b, c], lambda x, y: 0.5, 0.5)
    assert [(x.price, x.rank, x.conf) for x in kept] == [(100.2, hl.YEAR, 2), (110.0, hl.WEEK, 1)]     # the day level and the year level confirm each other
    three = hl.merge([a, hl.Level(100.1, "H", hl.WEEK, date(2026, 1, 3), "w"), hl.Level(100.3, "H", hl.MONTH, date(2026, 1, 2), "m")], lambda x, y: 0.5, 0.5)
    assert [(x.rank, x.conf) for x in three] == [(hl.MONTH, 3)]                                        # day, week and month on one price: three timeframes
    dates, cl, h, l = daily()
    for spacing in ("OWNER", "TIGHT"):
        res = hl.levels_for(series_of(dates, cl, h, l), dates[380], LV, spacing)
        thr = hl.spacing_fn(LV, spacing, res["pc"], res["atr"])
        assert all(abs(x.price - res["pc"]) <= LV["band_atr"] * res["atr"] for x in res["levels"])
        assert all(b.price - a.price > thr(a, b) for a, b in zip(res["levels"], res["levels"][1:]))
    day, htf = hl.Level(1, "H", hl.DAY, date.min, ""), hl.Level(1, "H", hl.WEEK, date.min, "")
    owner = hl.spacing_fn(LV, "OWNER", 25800.0, 200.0)
    assert (round(owner(day, day)), round(owner(htf, day)), round(owner(htf, htf))) == (258, 258, 490)   # 1.0 % for a day level, 1.9 % between higher timeframes
    assert hl.spacing_fn(LV, "TIGHT", 25800.0, 200.0)(day, htf) == 0.3 * 200.0


def test_body_levels_differ_from_wick_levels():
    dates, c, h, l = daily()
    s = series_of(dates, c, h, l)
    assert np.all(s.bh <= s.h) and np.all(s.bl >= s.l) and np.any(s.bh < s.h)
    wick = {x.price for x in hl.raw_levels(s, dates[380], LV, "wick")[0]}
    body = {x.price for x in hl.raw_levels(s, dates[380], LV, "body")[0]}
    assert wick != body


def test_random_levels_keep_count_per_rank_spacing_and_the_seed():
    dates, cl, h, l = daily()
    for spacing in ("OWNER", "TIGHT"):
        real = hl.levels_for(series_of(dates, cl, h, l), dates[380], LV, spacing)
        thr = hl.spacing_fn(LV, spacing, real["pc"], real["atr"])
        one = hl.random_levels(real, LV, np.random.default_rng([5, 1]), thr)
        again = hl.random_levels(real, LV, np.random.default_rng([5, 1]), thr)
        other = hl.random_levels(real, LV, np.random.default_rng([6, 1]), thr)
        count = lambda r: sorted((x.rank for x in r["levels"]))
        assert count(one) == count(real) and keyed(one) == keyed(again) and keyed(one) != keyed(other)
        assert all(b.price - a.price > thr(a, b) for a, b in zip(one["levels"], one["levels"][1:]))
        assert all(abs(x.price - real["pc"]) <= LV["band_atr"] * real["atr"] for x in one["levels"])


def test_30m_and_1h_levels_use_only_earlier_sessions():
    sessions = [date(2026, 1, 1) + timedelta(days=i) for i in range(40)]
    rng = np.random.default_rng(3)
    per = 13
    ords = np.repeat([d.toordinal() for d in sessions], per)
    high = 100 + np.cumsum(rng.normal(0, 1, len(ords)))
    low = high - 0.5
    dates, c, h, l = daily(60)
    daily_s = series_of([sessions[0] + timedelta(days=i) for i in range(60)], c, h, l)
    day = sessions[30]
    LV = {**LEVELS, "band_atr": 1e6}                                          # the synthetic prices are far from the daily close: no band here
    first = hl.intra_levels(hl.IntraSeries(30, high, low, ords, sessions), daily_s, day, LV)
    assert first is not None and first["levels"]
    high2, low2 = high.copy(), low.copy()
    cut = int(np.searchsorted(ords, day.toordinal()))
    high2[cut:] += 900.0                                                    # the day itself and everything later moved
    low2[cut:] -= 900.0
    again = hl.intra_levels(hl.IntraSeries(30, high2, low2, ords, sessions), daily_s, day, LV)
    assert keyed(first) == keyed(again)
    assert all(x.known_on < day and x.rank == hl.DAY for x in first["levels"])


def test_the_owners_hand_marks_are_never_read_by_the_marker():
    for module in (hl, ev):
        text = open(module.__file__, encoding="utf-8").read()
        assert "hand_marks" not in text and "MARKS" not in text


# ---------------------------------------------------------------------------------------------------------------- bars
def intra(rows, prev_close=104.0, cfg=CFG):
    """Bars of one test session (o, h, l, c each), after one earlier bar closing at ``prev_close``; ATR 1 everywhere."""
    rows = [(prev_close, prev_close + 1, prev_close - 1, prev_close)] + list(rows)
    n = len(rows)
    arr = np.array(rows, dtype=float)
    z = np.zeros(n)
    return ev.Intra(5, np.arange(n, dtype=np.int64) * 5, arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3], np.ones(n), np.array([0] + [1] * (n - 1)),
                    np.array([0, 1]), np.array([0, n - 1]), np.array([0, n - 2]), np.array([0, n - 1]),
                    ha_color=z.astype(int), ha_run=z.astype(int), ha_nw_up=z.astype(bool), ha_nw_dn=z.astype(bool))


# touch at bar 1 (index in the session list), level 100, origin above (support): the bar reaches 99.9 and closes 101
FADE_ROWS = [(103, 103.5, 99.9, 101.0), (101.0, 102.0, 100.8, 101.6), (101.6, 102.4, 101.5, 102.2), (102.2, 102.6, 102.0, 102.5)]


def test_touch_episode_origin_side_and_the_fade_signal():
    it = intra(FADE_ROWS)
    assert ev.touch_events(it, 1, np.array([100.0]), CFG) == [(1, 0, 1)]           # origin above the level: s = +1
    sig = ev.fade_signal(it, 1, 100.0, 1, 3, CFG)
    # zone half width 0.25 ATR = 0.25; the close 101 is 1.0 above 100 (needs 0.25 + 0.25 beyond the level's zone); stop = 100 - (0.25 + 0.5 x ATR 1) = 99.25
    assert sig == {"i": 1, "d": 1, "stop": 99.25, "kind": "FADE"}
    # a close back through the level on the confirm bar cancels it
    broken = intra([(103, 103.5, 99.9, 99.8)] + FADE_ROWS[1:])
    assert ev.fade_signal(broken, 1, 100.0, 1, 3, CFG) is None


def test_a_wider_zone_moves_every_edge_with_it():
    pct = {**copy.deepcopy(CFG), "zone": {"mode": "PCT", "pct": 1.0}}                # 1 % of 100 = a zone half width of 1.0
    it = intra([(103, 103.5, 100.9, 101.2)] + FADE_ROWS[1:])                         # the first bar stops 0.9 above the line
    assert ev.touch_events(it, 1, np.array([100.0]), CFG) == []                      # outside the 0.25 ATR zone: no touch
    assert ev.touch_events(it, 1, np.array([100.0]), pct) == [(1, 0, 1)]             # inside the 1 % zone: a touch
    # the confirming close must be beyond the zone: 101.2 is only 1.2 above the line (needs 1.0 + 0.25), the next close 101.6 clears it
    sig = ev.fade_signal(it, 1, 100.0, 1, 3, pct)
    assert (sig["i"], sig["stop"]) == (2, 98.5)                                      # stop = 100 - (1.0 + 0.5)
    assert ev.zone_w(pct, 3.0, 250.0) == 2.5 and ev.zone_w(CFG, 3.0, 250.0) == 0.75


def test_outcome_labels():
    cfg = copy.deepcopy(CFG)
    cfg["outcome"]["K"]["5"] = 3
    # the zone is 0.25 wide and the outcome needs 1 ATR beyond it: 1.25 from the line
    assert ev.classify(intra(FADE_ROWS), 1, 100.0, 1, 4, cfg) == "HOLD"            # bar 2 closes 1.6 on the origin side
    down = [(103, 103.5, 99.9, 100.1), (100.1, 100.2, 98.5, 98.8), (98.8, 99.0, 98.2, 98.5), (98.5, 98.9, 98.0, 98.2)]
    assert ev.classify(intra(down), 1, 100.0, 1, 4, cfg) == "BREAK"               # bar 3 closes 1.5 beyond, and the next close stays beyond
    flick = [(103, 103.5, 99.9, 100.1), (100.1, 100.4, 98.5, 98.8), (98.8, 100.5, 98.7, 100.2), (100.2, 100.5, 100.0, 100.3)]
    assert ev.classify(intra(flick), 1, 100.0, 1, 4, cfg) == "CHOP"               # a close beyond that is given back, never 1 ATR above
    assert ev.classify(intra(FADE_ROWS[:2]), 1, 100.0, 1, 2, cfg) == "INCOMPLETE"


def test_retest_signal_by_hand():
    # level 100, origin above, zone 0.25: bar 1 touches and closes 100.1; bar 2 closes 99.4 (0.6 beyond: past the zone by 0.25 ATR, the break);
    # bar 3 rises back into the zone (high 100.1 >= 99.75) and closes 99.4 again: signal at bar 3, short, stop 100 + (0.25 + 0.5) = 100.75
    rows = [(103, 103.5, 99.9, 100.1), (100.1, 100.2, 99.3, 99.4), (99.4, 100.1, 99.3, 99.4), (99.4, 99.5, 98.9, 99.0)]
    sig = ev.retest_signal(intra(rows), 1, 100.0, 1, 3, CFG)
    assert sig == {"i": 3, "d": -1, "stop": 100.75, "kind": "RETEST"}
    failed = [rows[0], rows[1], (99.4, 100.6, 99.3, 100.4), rows[3]]               # bar 3 closes back above the level: the break failed
    assert ev.retest_signal(intra(failed), 1, 100.0, 1, 3, CFG) is None


CTC_ROWS = [(101.0, 101.2, 99.9, 100.3),     # 1 touch bar, chop (close 0.3 from the level, band 0.5)
            (100.3, 100.8, 99.8, 100.1),     # 2 chop (overlaps bar 1)
            (100.2, 100.9, 100.1, 100.8),    # 3 green, closes above the level
            (100.8, 101.9, 100.7, 101.7),    # 4 green, closes 101.7 > the chop's highest high 101.2
            (101.7, 102.5, 101.6, 102.4),    # 5 green
            (102.4, 103.0, 102.3, 102.9), (102.9, 103.2, 102.5, 103.0), (103.0, 103.1, 102.6, 102.8)]


def test_chop_then_confirm_by_hand():
    it = intra(CTC_ROWS)
    two = ev.ctc_signal(it, 1, 100.0, 1, 2, 7, CFG)
    # chop = bars 1-2 (high 101.2, low 99.8); confirm = bars 3-4, green, last close 101.7 > 101.2: signal at bar 4, long (the origin side: HOLD);
    # stop = the chop's far side 99.8 - 0.1 x ATR 1 = 99.7
    assert (two["i"], two["d"], round(two["stop"], 6), two["result"], two["kind"]) == (4, 1, 99.7, "HOLD", "CTC2")
    three = ev.ctc_signal(it, 1, 100.0, 1, 3, 7, CFG)
    assert (three["i"], three["d"], three["result"]) == (5, 1, "HOLD")             # bars 3-5 green, bar 5 closes 102.4 > 101.2
    # the same pattern from below the level is a BREAK upwards
    assert ev.ctc_signal(it, 1, 100.0, -1, 2, 7, CFG)["result"] == "BREAK"
    # a chop bar closing outside the band (0.5 ATR) is no chop
    wide = [(101.0, 101.2, 99.9, 100.7)] + CTC_ROWS[1:]
    assert ev.ctc_signal(intra(wide), 1, 100.0, 1, 2, 7, CFG) is None
    # the continuation label: from the close 101.7, +1 ATR (102.7) is reached before -1 ATR (100.7) within K bars
    cfg = copy.deepcopy(CFG)
    cfg["outcome"]["K"]["5"] = 3
    assert ev.continuation(it, two, 8, cfg) == "RIGHT"


def test_a_signal_never_depends_on_bars_after_it():
    it = intra(CTC_ROWS)
    base = ev.ctc_signal(it, 1, 100.0, 1, 2, 4, CFG)
    for q in range(5, len(it.c)):
        it.h[q], it.l[q], it.c[q], it.o[q] = it.h[q] + 50, it.l[q] - 50, it.c[q] - 30, it.o[q] + 20
    assert ev.ctc_signal(it, 1, 100.0, 1, 2, 4, CFG) == base
    fade = intra(FADE_ROWS)
    f = ev.fade_signal(fade, 1, 100.0, 1, 3, CFG)
    fade.c[3], fade.l[3], fade.h[3] = 50.0, 40.0, 60.0
    assert ev.fade_signal(fade, 1, 100.0, 1, 3, CFG) == f


# ---------------------------------------------------------------------------------------------------------------- the walk
def walk_rows(rows):
    return intra([(103, 103.5, 99.9, 101.0)] + rows)


def test_walk_target_stop_first_gap_time_and_cost_in_r():
    cfg = copy.deepcopy(CFG)
    sig = {"i": 1, "d": 1, "stop": 99.5, "kind": "FADE", "rank": 3}
    # entry = open 101.2 + 1 point of slippage = 102.2; risk 2.7; target = 102.2 + 1.5 x 2.7 = 106.25; the bar reaching 107 fills at 106.25, less 1 slippage
    win = walk_rows([(101.2, 107.0, 101.0, 106.0), (106.0, 106.5, 105.5, 106.2)])
    t = ev.walk(win, sig, 1, 0.0, cfg)
    assert (t[8], t[4], round(t[6], 4)) == ("TARGET", 105.25, round((105.25 - 102.2) / 2.7, 4))
    # a bar holding both the stop and the target counts as the stop (a gap-free fill at the stop, less slippage)
    both = walk_rows([(101.2, 107.0, 99.0, 100.0), (100, 101, 99, 100)])
    t = ev.walk(both, sig, 1, 0.0, cfg)
    assert (t[8], t[4]) == ("STOP", 98.5)
    # an open through the stop fills at the open
    gap = walk_rows([(101.2, 101.5, 101.0, 101.2), (98.0, 98.5, 97.5, 98.0)])
    assert ev.walk(gap, sig, 1, 0.0, cfg)[4] == 97.0
    # no stop, no target: out at the last allowed bar's close; the fee (percent of the entry) comes off in R
    quiet = walk_rows([(101.2, 102.0, 101.0, 101.5), (101.5, 102.0, 101.0, 101.8)])
    t = ev.walk(quiet, sig, 1, 0.1, cfg)
    assert t[8] == "TIME" and abs(t[7] - (t[6] - 0.001 * 102.2 / 2.7)) < 1e-9
    short = {"i": 1, "d": -1, "stop": 105.0, "kind": "FADE", "rank": 1}
    t = ev.walk(walk_rows([(101.2, 101.5, 92.0, 96.0), (96, 97, 95, 96)]), short, 1, 0.0, cfg)
    assert t[8] == "TARGET" and t[3] == 100.2


def test_one_position_at_a_time_and_filters():
    it = walk_rows([(101.2, 107.0, 101.0, 106.0), (106.0, 106.5, 105.5, 106.2), (106.2, 106.8, 106.0, 106.5)])
    a = {"i": 1, "d": 1, "stop": 99.5, "kind": "FADE", "rank": 3, "k": 1, "conf": 1}
    b = {"i": 1, "d": 1, "stop": 99.5, "kind": "RETEST", "rank": 1, "k": 1, "conf": 2}
    ctx = {"st": {}, "ha": np.array([0, -1]), "ha_run_min": 3}
    fee = np.zeros(2)
    both = ev.run_variant(it, [a, b], ("FADE", "RETEST"), (3, 2, 1), None, ctx, fee, CFG)
    assert len(both) == 1 and both[0][10] == "FADE"                                  # the higher rank first, the second signal waits
    assert ev.run_variant(it, [a, b], ("RETEST",), (3,), None, ctx, fee, CFG) == []   # rank set excludes it
    assert ev.run_variant(it, [a], ("FADE",), (3,), ("HA", "DAILY"), ctx, fee, CFG) == []   # the daily HA colour is red, the trade is long
    only_multi = ev.run_variant(it, [a, b], ("FADE", "RETEST"), (3, 2, 1), None, ctx, fee, CFG, None, False, 2)
    assert [t[10] for t in only_multi] == ["RETEST"]                                   # a level confirmed on two timeframes only; the plain one is out


# ---------------------------------------------------------------------------------------------------------------- the report
def test_variant_list_is_the_counted_tries():
    specs = rep.variant_specs(CFG)
    names = [s["name"] for s in specs]
    assert len(names) == len(set(names)) == 220
    groups = {g: sum(1 for s in specs if s["group"] == g) for g in ("base", "nl", "st", "ha", "zone", "body", "tight", "intra")}
    # six level sets x 2 bar sizes x 5 rules; the next-level target; Supertrend 2 x 2 x 2 and Heikin Ashi 4 on four rules and two bar sizes; three zone
    # widths; the body, the first design's spacing and the 30m / 1h sources
    assert groups == {"base": 60, "nl": 4, "st": 64, "ha": 32, "zone": 30, "body": 10, "tight": 10, "intra": 10}
    assert len(rep.naive_specs(CFG)) == 10
    assert {s["pass"] for s in specs} == {"HAND", "HAND|Z0.1%", "HAND|Z0.25%", "HAND|Z0.5%", "BODY", "TIGHT", "I30", "I60"}
    assert all(s["bars"] == 5 for s in specs if s["group"] == "intra") and all(s["min_conf"] == 2 for s in specs if s["set"] == "MULTI")
    tried = study.tried_names(CFG)
    assert len(tried) == len(set(tried)) == 220 + 10 + 220 * 4
    assert {s["rule"] for s in specs if s["group"] in ("st", "ha")} == set(CFG["filtered_rules"])


def test_comparison_with_random_levels_by_hand():
    owner = {"net": np.array([1.0, 1.0, -1.0, 1.0]), "gross": np.zeros(4), "n": np.array([1.0, 1.0, 1.0, 1.0])}     # average +0.5 R
    rand_net = np.array([[0.0, 0.0, 0.0, 0.0], [-1.0, 0.0, 0.0, -1.0], [0.0, -1.0, -1.0, 0.0]])
    rand_n = np.ones((3, 4))                                                           # seed averages 0, -0.5, -0.5
    boot = np.random.default_rng(1).integers(0, 4, size=(300, 4))
    out = rep.compare_random(owner, rand_net, rand_n, 2, boot)
    assert out["owner_avg_r"] == 0.5 and out["random_avg_r"] == round(-1.0 / 3, 4) and out["diff"] == round(0.5 + 1 / 3, 4)
    assert out["seed_rank_p"] == round(1 / 4, 4)                                       # no seed reaches 0.5: the p is 1 / (seeds + 1)
    assert out["owner_first_avg_r"] == 1.0 and out["owner_second_avg_r"] == 0.0 and out["diff_ci"][0] <= out["diff"] <= out["diff_ci"][1]


def test_metrics_and_the_grade_words():
    pos, n = {1: 0, 2: 1}, 2
    tr = lambda k, net, reason="STOP": (k, 5, 1, 100.0, 99.0, 1.0, net + 0.2, net, reason, 3, "FADE", 6)
    m = rep.trade_metrics([tr(1, 1.0, "TARGET"), tr(1, -1.0), tr(2, 1.0, "TARGET"), tr(2, -1.0)], pos, n, 1)
    assert m["all"]["n"] == 4 and m["all"]["win_pct"] == 50.0 and m["all"]["mean"] == 0.0 and m["all"]["pf"] == 1.0
    assert m["all"]["max_dd_r"] == 1.0 and m["first"]["n"] == 2 and m["second"]["n"] == 2
    assert rep.max_drawdown([1, -1, -1, 2]) == 2.0 and rep.profit_factor([2.0, -1.0, 1.0]) == 3.0
    own = {"all": {"n": 12, "mean": 0.3, "t": 2.5}, "first": {"n": 6, "mean": 0.2}, "second": {"n": 6, "mean": 0.4}}
    cmp = {"diff": 0.3, "t_diff": 2.5, "diff_first": 0.2, "diff_second": 0.4}
    g = rep.grade(own, [{"n": 12, "mean": 0.1}], 0.05, cmp, 0.05)
    assert g["grade"] == "NO EDGE" and "not n>=30" in g["own_reasons"]                # fewer than 30 trades never grades above NO EDGE
    big = {"all": {"n": 60, "mean": 0.3, "t": 2.5}, "first": {"n": 30, "mean": 0.2}, "second": {"n": 30, "mean": 0.4}}
    assert rep.grade(big, [{"n": 60, "mean": 0.1}], 0.05, cmp, 0.05)["grade"] == "SMALL EDGE"
    assert rep.grade(big, [{"n": 60, "mean": 0.1}], 0.05, {**cmp, "diff_second": -0.1}, 0.05)["grade"] == "NO EDGE"   # the edge over random lives in one half


def test_event_counts_by_rank_outcome_and_chop_confirm():
    events = [{"rank": 3, "outcome": "HOLD", "ctc": {2: {"result": "HOLD", "cont": "RIGHT"}}},
              {"rank": 3, "outcome": "BREAK", "ctc": {}}, {"rank": 1, "outcome": "CHOP", "ctc": {3: {"result": "BREAK", "cont": "WRONG"}}}]
    c = rep.event_counts(events)
    assert c[("touch", 3)] == 2 and c[("outcome", 3, "HOLD")] == 1 and c[("ctc_result", 3, 2, "HOLD")] == 1
    assert c[("ctc_cont", 1, 3, "WRONG")] == 1 and rep.merge_counts([c, c])[("touch", 3)] == 4
    multi = rep.event_counts([{"rank": 2, "conf": 2, "outcome": "HOLD", "ctc": {}}, {"rank": 2, "conf": 1, "outcome": "BREAK", "ctc": {}}])
    assert multi[("touch", 2)] == 2 and multi[("touch", 0)] == 1 and multi[("outcome", 0, "HOLD")] == 1      # rank 0 = confirmed on two or more timeframes


# ---------------------------------------------------------------------------------------------------------------- the runner's blocks
def test_sessions_left_out_when_not_a_full_session():
    sessions = [date(2026, 11, d) for d in (3, 4, 5, 6)]
    arr = {"sessions": sessions, "counts": {5: np.array([75, 75, 14, 75]), 15: np.array([25, 25, 4, 25])}}
    cfg = {"window": {"from": "2026-11-03", "to": "last stored session"}}
    used, left = study.window_sessions(arr, cfg)
    assert used == [0, 1, 3] and left == [{"date": "2026-11-05", "bars_5m": 14, "reason": "not a full session"}]
    cfg["window"]["to"] = "2026-11-04"                                            # a window with an end date stops there
    assert study.window_sessions(arr, cfg)[0] == [0, 1]


def test_filter_effect_and_headline_by_hand():
    spec = lambda name, group, label="": {"name": name, "group": group, "bars": 5, "rule": "FADE", "label": label}
    specs = [spec("ALL|5m|FADE", "base"), spec("ALL|5m|FADE|HA:RUN", "ha", "HA:RUN")]
    vs = lambda avg, rnd, trades: {"owner_avg_r": avg, "random_avg_r": rnd, "owner_trades": trades, "diff": round(avg - rnd, 4), "diff_ci": [-0.1, 0.5],
                                   "t_diff": 2.0, "seed_rank_p": 0.04}
    own = lambda n: {"all": {"n": n, "mean": -0.3}}
    rows = {"ALL|5m|FADE": {"vs_random": vs(-0.30, -0.40, 40), "owner": own(40), "grade": {"grade": "NO EDGE"}},
            "ALL|5m|FADE|HA:RUN": {"vs_random": vs(0.10, -0.35, 12), "owner": own(12), "grade": {"grade": "NO EDGE"}}}
    flat = {"net": np.array([1.0, 0.0, 0.0, 1.0]), "n": np.array([1.0, 0.0, 0.0, 1.0])}
    arrs = {k: (flat, np.array([-0.2, -0.2, -0.2, -0.2]), np.array([0.5, 0.5, 0.5, 0.5])) for k in rows}
    boot = np.random.default_rng(3).integers(0, 4, size=(200, 4))
    (row,) = study.filter_effects(specs, rows, arrs, boot)
    assert row["owner_change"] == 0.4 and row["random_change_filter_alone"] == 0.05           # 0.10 - (-0.30); -0.35 - (-0.40)
    assert row["filter_adds_on_hand_levels"] == 0.0 and row["filter_adds_ci"] == [0.0, 0.0]    # identical arrays for the filtered and the plain run
    h = study.headline(rows)
    assert h["variants"] == 2 and h["seed_rank_p_at_or_below_0.05"] == 2 and h["expected_by_chance_at_0.05"] == 0.1
    assert h["grades"] == {"NO EDGE": 2} and [b["variant"] for b in h["best_by_edge_over_random_n30"]] == ["ALL|5m|FADE"]   # the 12-trade row is below n 30
