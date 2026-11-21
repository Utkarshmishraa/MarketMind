"""T-4333 exit study: the exit rules on small hand-built paths (answers worked out in the comments). Pins: the entries are frozen (only the exit
varies); a resting stop fills inside the bar and wins a bar that touches both; a bar opening through the stop fills at its open; a rule that
reads the market decides at the CLOSE of a bar and exits at the NEXT bar's open (a later bar never changes it); the last bar exits at its
close; every indicator is causal; the grid is the 40 pre-registered, counted variants; the walk-forward pick, the correction and the
windows (nothing from 25 Apr 2024 is scored)."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pytest

from backtest.research import exit_rules as xr, exit_study as es


def make(po, ph, pl, pc, xc=None, xh=None, xl=None, xo=None, xv=None, entry=10.0, stop=8.0, t1=12.0, warm=0, i0=0, session="2023-03-01") -> xr.Trade:
    """A trade whose arrays are the given session bars (premium) and underlying bars (direction-adjusted: up = the trade wins); ``warm`` earlier
    bars are prepended to the underlying only (premium NaN there)."""
    n = len(pc)
    xc = np.array(xc if xc is not None else np.linspace(100, 100 + n, n), dtype=float)
    xh = np.array(xh if xh is not None else xc + 0.5, dtype=float)
    xl = np.array(xl if xl is not None else xc - 0.5, dtype=float)
    xo = np.array(xo if xo is not None else xc - 0.2, dtype=float)
    xv = np.array(xv if xv is not None else np.full(n, 1000.0), dtype=float)

    def pad(a):
        return np.concatenate([np.full(warm, np.nan), np.array(a, dtype=float)])

    def padx(a):
        return np.concatenate([np.full(warm, a[0]), a])
    ts = [None] * warm + [datetime(2023, 3, 1, 9, 15) + timedelta(minutes=5 * i) for i in range(n)]
    return xr.Trade(session=session, side="CE", lot=100, entry=entry, stop=stop, t1=t1, entry_at=datetime(2023, 3, 1, 9, 15), ts=ts, po=pad(po), ph=pad(ph),
                    pl=pad(pl), pc=pad(pc), xo=padx(xo), xh=padx(xh), xl=padx(xl), xc=padx(xc), xv=padx(xv), s0=warm, i0=warm + i0)


NO_COST = lambda t, price, j, why: 0.0   # noqa: E731 - R arithmetic only


def flat(n, price=10.0):
    return [price] * n


def test_the_grid_is_the_forty_pre_registered_variants_each_counted_once():
    assert len(xr.GRID) == 40 and len(set(xr.NAMES)) == 40
    assert xr.NAMES[0] == "plan" and "hold" in xr.NAMES and "partial:rest=ema9" in xr.NAMES
    assert sum(1 for r in xr.GRID if r["kind"] == "fixed") == 9


def test_a_stop_fills_inside_its_bar_and_wins_a_bar_that_touches_both():
    # entry 10, stop 8 (R = 2), target 12: bar 1 trades 7.9 to 12.5: both touched, the stop is first
    t = make(flat(4), [10.2, 12.5, 10, 10], [9.8, 7.9, 10, 10], flat(4))
    assert xr.simulate(t, 8.0, 12.0) == (8.0, 1, "STOP")
    t2 = make(flat(4), [10.2, 12.5, 10, 10], [9.8, 9.0, 10, 10], flat(4))
    assert xr.simulate(t2, 8.0, 12.0) == (12.0, 1, "TARGET")


def test_a_bar_that_opens_through_the_stop_fills_at_its_open():
    t = make([10, 7.0, 7, 7], [10.2, 7.5, 7, 7], [9.8, 6.5, 7, 7], [10, 7, 7, 7])
    assert xr.simulate(t, 8.0, None) == (7.0, 1, "STOP")      # the worse price: the open, not the stop


def test_a_market_rule_decides_at_the_close_and_exits_at_the_next_open_never_earlier():
    # time stop of 3 bars: signal at the close of bar 2, exit at the OPEN of bar 3 (premium 11.0)
    t = make([10, 10, 10, 11.0, 12], [10.5] * 5, [9.5] * 5, [10, 10, 10, 11.5, 12])
    px, j, why = xr.simulate(t, 8.0, None, xr._sig_time(t, 3))
    assert (px, j, why) == (11.0, 3, "RULE")
    t2 = make([10, 10, 10, 11.0, 5], [10.5] * 5, [9.5] * 5, [10, 10, 10, 11.5, 5])   # a later bar never changes it
    assert xr.simulate(t2, 8.0, None, xr._sig_time(t2, 3)) == (11.0, 3, "RULE")


def test_the_last_bar_exits_at_its_close():
    t = make(flat(3), [10.5] * 3, [9.5] * 3, [10, 10.4, 10.9])
    assert xr.simulate(t, 8.0, None) == (10.9, 2, "SESSION")
    sig = xr._sig_time(t, 3)                                     # a signal on the last bar has no next bar: the close
    assert xr.simulate(t, 8.0, None, sig) == (10.9, 2, "SESSION")


def test_no_progress_fires_only_when_the_premium_never_reached_the_level():
    # R = 2, level 0.5 R = 11.0 by bar 4 (index 3)
    stuck = make(flat(8), [10.4] * 8, [9.6] * 8, flat(8))
    assert xr.simulate(stuck, 8.0, None, xr._sig_no_progress(stuck, 4, 0.5))[2:] == ("RULE",)
    moved = make(flat(8), [10.4, 11.2, 10.4, 10.4, 10.4, 10.4, 10.4, 10.4], [9.6] * 8, flat(8))
    assert xr.simulate(moved, 8.0, None, xr._sig_no_progress(moved, 4, 0.5))[2] == "SESSION"


def test_giveback_exits_after_a_peak_of_half_an_r_when_a_share_of_the_gain_is_given_back():
    # entry 10, R 2: peak 13 (gain 3 >= 1) at bar 1; at bar 3 the close 11.5 gave back 50 % of 3 = 1.5 -> 11.5 <= 10 + 0.5*3 = 11.5: signal
    t = make([10, 12, 12.5, 11.8, 11.0, 11.0], [10.4, 13.0, 12.8, 12.0, 11.8, 11.2], [9.6, 11.5, 11.9, 11.4, 10.8, 10.9], [10.2, 12.5, 12.2, 11.5, 11.0, 11.0])
    px, j, why = xr.simulate(t, 8.0, None, xr._sig_giveback(t, 0.5))
    assert why == "RULE" and j == 4 and px == 11.0
    shallow = make([10, 12, 12.5, 12.4, 12.3], [10.4, 13.0, 12.8, 12.6, 12.5], [9.6, 11.5, 12, 12, 12], [10.2, 12.5, 12.4, 12.4, 12.3])
    assert xr.simulate(shallow, 8.0, None, xr._sig_giveback(shallow, 0.5))[2] == "SESSION"


def test_the_ema_rule_needs_a_cross_from_the_right_side_and_is_causal():
    xc = [100, 101, 102, 103, 102.0, 100.0, 99.0, 98.0]
    t = make(flat(8), [10.5] * 8, [9.5] * 8, flat(8), xc=xc)
    sig = xr._sig_ema(t, 3)
    fired = [j for j in range(8) if sig(j)]
    assert fired and fired[0] >= 4
    longer = make(flat(10), [10.5] * 10, [9.5] * 10, flat(10), xc=xc + [97, 96])
    assert [j for j in range(8) if xr._sig_ema(longer, 3)(j)] == fired      # appending future bars changes no earlier decision
    below = make(flat(5), [10.5] * 5, [9.5] * 5, flat(5), xc=[100, 99, 98, 97, 96], i0=2)   # already below the EMA at the entry: no cross, no exit
    assert not any(xr._sig_ema(below, 3)(j) for j in range(5))


def test_the_indicators_are_causal():
    rng = np.random.default_rng(1)
    c = 100 + np.cumsum(rng.normal(size=60))
    h, l = c + 0.4, c - 0.4
    d_full = xr.supertrend_dir(h, l, c, 7, 3.0)
    assert np.array_equal(xr.supertrend_dir(h[:40], l[:40], c[:40], 7, 3.0), d_full[:40])
    assert np.allclose(xr.ema_of(c[:30], 9), xr.ema_of(c, 9)[:30])
    assert np.allclose(xr.atr_of(h[:30], l[:30], c[:30]), xr.atr_of(h, l, c)[:30])


def test_the_supertrend_flip_exits_a_trade_the_trend_leaves():
    up = list(100 + np.arange(30) * 1.0)
    down = list(130 - np.arange(1, 31) * 2.5)
    xc = np.array(up + down)
    n = len(xc)
    t = make(flat(n), [10.5] * n, [9.5] * n, flat(n), xc=xc, xh=xc + 0.3, xl=xc - 0.3, i0=5)
    fired = [j for j in range(n) if xr._sig_supertrend(t, 7, 3.0)(j)]
    assert fired and fired[0] > 30


def test_swing_adverse_run_entry_bar_and_vol_spike():
    xc = [100, 101, 102, 101.5, 100.5, 99.0, 98.5]
    t = make(flat(7), [10.5] * 7, [9.5] * 7, flat(7), xc=xc, xl=[c - 0.5 for c in xc], xo=[c + 0.1 for c in xc], i0=1)
    assert [j for j in range(7) if xr._sig_swing(t, 3)(j)][0] == 5          # bar 4 closes AT the lowest low of the 3 bars before it (100.5): not below; bar 5 (99.0) is
    run = xr._sig_adverse_run(t, 2)
    assert [j for j in range(7) if run(j)][0] == 4                            # closes 101.5 -> 100.5 and 102 -> 101.5: two in a row at bar 4
    eb = xr._sig_entry_bar(t)
    assert [j for j in range(7) if eb(j)][0] == 5                             # the entry bar's low is 100.5; bar 4 closes at it, bar 5 below it
    xc2 = [100.0] * 30 + [100.0, 96.0]
    n = len(xc2)
    spike = make(flat(n), [10.5] * n, [9.5] * n, flat(n), xc=xc2, xh=[100.3] * 30 + [100.3, 100.3], xl=[99.7] * 30 + [99.7, 95.0], xo=[100.0] * 31 + [100.0], i0=2)
    assert [j for j in range(n) if xr._sig_vol_spike(spike)(j)] == [31]


def test_partial_booking_pays_two_legs_and_moves_the_rest_to_the_entry():
    # entry 10, R 2: +1 R = 12 reached at bar 1; the rest's stop is the entry 10: bar 3 trades down to 9.9 and fills at 10
    t = make([10, 11, 11.5, 11, 10], [10.3, 12.4, 11.8, 11.2, 10.5], [9.7, 10.8, 10.9, 9.9, 9.9], [10.1, 12.0, 11.5, 10.5, 10.0], xc=[100, 102, 101, 100, 99])
    legs = xr.walk(t, {"kind": "partial", "rest": "ema9"})
    assert legs[0] == (0.5, 12.0, 1, "TARGET") and legs[1][0] == 0.5 and legs[1][1] >= 10.0
    r = xr.net_r(t, {"kind": "partial", "rest": "ema9"}, NO_COST)
    assert r == pytest.approx(0.5 * (12 - 10) / 2 + 0.5 * (legs[1][1] - 10) / 2)
    stopped = make([10, 9, 8, 8], [10.3, 9.5, 8.1, 8], [9.7, 8.0, 7.5, 7.5], [10, 8.5, 8, 8])
    sl = xr.walk(stopped, {"kind": "partial", "rest": "ema9"})
    assert [leg[0] for leg in sl] == [0.5, 0.5] and sl[0][1:] == sl[1][1:]


def test_net_r_is_the_gross_less_cost_over_the_plans_risk():
    t = make([10, 10, 14, 14], [10.5, 14.5, 14.5, 14.5], [9.5, 9.5, 13.5, 13.5], [10, 14, 14, 14])
    # fixed stop 1 R (8), target 1 R (12): bar 1 trades 9.5..14.5: target hit, price 12: (12 - 10) * 100 = 200 gross, risk 2 * 100 = 200 -> 1.0 R
    assert xr.net_r(t, {"kind": "fixed", "stop_r": 1.0, "target_r": 1.0}, NO_COST) == pytest.approx(1.0)
    assert xr.net_r(t, {"kind": "fixed", "stop_r": 1.0, "target_r": 1.0}, lambda *a: 20.0) == pytest.approx(0.9)
    assert xr.net_r(t, {"kind": "fixed", "stop_r": 1.0, "target_r": 1.0}, lambda *a: float("nan")) is None


def test_a_trade_with_no_risk_or_no_bars_after_the_fill_is_refused_not_guessed():
    t = make(flat(3), [10.4] * 3, [9.6] * 3, flat(3), stop=10.0)
    assert xr.walk(t, xr.BASE) is None
    assert xr.net_r(t, xr.BASE, NO_COST) is None


# ── the study's windows, walk-forward pick and correction ──────────────────────────────────────────────────────────

def _trades(n_sel, n_conf, edge, seed=3, late=0):
    """Trades whose 'hold' exit pays +edge R on average on both windows (a bar that closes up by edge x R), plus ``late`` after the cut."""
    rng = np.random.default_rng(seed)
    out = []
    plan = [("2020-%02d-%02d" % (1 + i % 12, 1 + i % 27)) for i in range(n_sel)] + [("2023-%02d-%02d" % (1 + i % 12, 1 + i % 27)) for i in range(n_conf)] + \
           [("2025-%02d-%02d" % (1 + i % 12, 1 + i % 27)) for i in range(late)]
    last = 0.0
    for i, s in enumerate(plan):
        last = float(np.clip(rng.normal(0, 0.8), -0.4, 0.4)) if i % 2 == 0 else -last   # antithetic pairs: no edge means exactly zero mean
        end = 10.0 + 2.0 * (edge + last)
        hi, lo = max(10.6, end + 0.1), min(9.4, end - 0.1)   # a bar's range holds its close; only the last bar's close differs from the entry
        out.append(make(flat(6), [10.6] * 5 + [hi], [9.4] * 5 + [lo], [10, 10, 10, 10, 10, end],
                        session=s))
    return out


def test_windows_never_include_a_session_from_25_april_2024():
    assert es.window_of("2021-12-31") == "selection" and es.window_of("2022-01-01") == "confirmation"
    assert es.window_of("2024-04-24") == "confirmation" and es.window_of("2024-04-25") is None and es.window_of("2026-01-01") is None


def test_an_edge_on_both_windows_is_positive_and_a_no_edge_cell_passes_nothing():
    real = es.analyse_cell("A", _trades(120, 120, 0.8), NO_COST, seed=1, reps=300)
    flat_ = es.analyse_cell("B", _trades(120, 120, 0.0, seed=4), NO_COST, seed=1, reps=300)
    verdict = es.pick_and_correct([real, flat_])
    assert verdict["tries"] == 2 * 40                                              # every variant of every cell is a counted try
    hold = next(r for r in real["rows"] if r["variant"] == "hold")
    assert hold["selection"]["mean_r"] > 0 and hold["confirmation"]["mean_r"] > 0 and hold["positive_both_windows"] is True
    pick_a = next(p for p in verdict["picks"] if p["cell"] == "A")
    assert pick_a["pick"] is not None and pick_a["pick_passes"] is True
    pick_b = next(p for p in verdict["picks"] if p["cell"] == "B")
    assert pick_b["pick_passes"] is False
    assert all(not r["passes_correction_above_zero"] for r in flat_["rows"])


def test_a_session_after_the_cut_is_never_scored():
    cell = es.analyse_cell("A", _trades(60, 60, 0.5, late=40), NO_COST, seed=1, reps=200)
    plan = next(r for r in cell["rows"] if r["variant"] == "plan")
    assert plan["selection"]["n"] + plan["confirmation"]["n"] == 120 and cell["trades"] == 160


def test_the_correction_holm_and_the_bonferroni_over_the_cells():
    assert es.holm({"a": 0.001, "b": 0.02, "c": 0.5}, 0.05) == {"a", "b"}          # 0.001 <= 0.05/3 and 0.02 <= 0.05/2; 0.5 > 0.05
    assert es.holm({"a": 0.001, "b": 0.03, "c": 0.5}, 0.05) == {"a"}               # 0.03 > 0.05/2: the step-down stops
    assert es.holm({"a": None, "b": 0.5}) == set()
    cell = es.analyse_cell("A", _trades(60, 60, 0.0, seed=9), NO_COST, seed=1, reps=200)
    v = es.pick_and_correct([cell] * 5)
    for p in v["picks"]:
        if p["confirmation_p_above_zero"] is not None:
            assert p["confirmation_p_above_zero_bonferroni"] == pytest.approx(min(1.0, p["confirmation_p_above_zero"] * 5))


def test_a_finished_cell_is_kept_on_its_own_and_combine_gives_the_verdict_over_every_saved_cell(tmp_path):
    a = es.analyse_cell("CELL_A", _trades(60, 60, 0.8), NO_COST, seed=1, reps=200)
    b = es.analyse_cell("CELL_B", _trades(60, 60, 0.0, seed=4), NO_COST, seed=1, reps=200)
    es.save_cell(tmp_path, a, {"rows": 120, "built": 120}, {"n": 120})
    es.save_cell(tmp_path, b, {"rows": 120, "built": 120}, {"n": 120})
    es.save_cell(None, a, {}, {})                                              # no folder: nothing written, no error
    body = es.combine(tmp_path)
    assert [c["cell"] for c in body["cells"]] == ["CELL_A", "CELL_B"] and body["tries"] == 2 * 40
    assert set(body["capture"]) == {"CELL_A", "CELL_B"} and "ABOVE" not in body["label"]
    assert next(p for p in body["picks"] if p["cell"] == "CELL_A")["pick"] is not None
    import json
    assert json.dumps(es.clean(body), allow_nan=False)                        # strict JSON: no NaN
