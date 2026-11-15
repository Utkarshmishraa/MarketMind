"""T-2954 variant search on fixed synthetic bars. Pins: the stepped trail raises the stop on completed closes only and
never lowers it; the runner books its part at +1 R and trails the rest from the entry price; ITM strikes move by the
pre-registered share of spot; with-the-NIFTY-day equals T-2737 H4 on the index's own bars and fails closed without a
NIFTY bar; the chop, window, TWAP, EMA and premium filters read only bars up to the signal; the staged base is the
recorded entries' decision bars; every non-reference variant is a registered trial and the T-2737 duplicates are left
out; BH-adjusted p agrees with the BH set; a spent holdout (or one without a development report) is refused."""
import random
from collections import namedtuple
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from backtest import trial_ledger
from backtest.core.certify import benjamini_hochberg, bh_adjusted
from backtest.tests.test_t2737_owner_pattern_study import DAYS, FLAT, RISE, TIMES, FakePricer, data
from backtest.tools import owner_pattern_study as op
from backtest.tools import strategy_matrix_study as sm
from backtest.tools import variant_search_study as vs

P = sm.load_prereg()["params"]
Q = vs.load_prereg()["params"]
ORB = sm.Variant("ORB", "15m", (60,))


def peak(k):                                      # +0.1 a bar to bar 30, then -0.1 a bar
    return 0.1 * k if k <= 30 else 3.0 - 0.1 * (k - 30)


def _walk(manage):
    d = data([FLAT, peak])
    i = d.first[1] + 20
    sig = sm.Signal(i, 1, d.c[i] - 0.3, target=False)
    return d, sm.walk(d, sig, ORB, P, TIMES, manage)


def test_the_stepped_trail_locks_whole_steps_of_the_best_close():
    d, t1 = _walk({"trail_step_r": 1.0})
    assert t1.outcome == "STOP" and t1.r == pytest.approx(2.0)          # best close +3.3 R -> stop at +2 R
    _, t05 = _walk({"trail_step_r": 0.5})
    assert t05.r == pytest.approx(2.5)                                    # 6 half steps -> stop at +2.5 R
    _, plain = _walk(None)
    assert plain.outcome == "STOP" and plain.r == pytest.approx(-1.0)     # no trail: rides back down to its stop


def test_the_runner_books_half_at_one_r_and_trails_the_rest():
    d, t = _walk({"partial_at_r": 1.0, "partial_frac": 0.5, "trail_step_r": 1.0})
    assert len(t.legs) == 2 and sorted(u for u, *_ in t.legs) == [0.5, 0.5]
    booked = next(x for x in t.legs if x[3] != t.i_exit)
    assert (booked[4] - t.entry) / t.risk == pytest.approx(1.0)
    assert t.r == pytest.approx(0.5 * 1.0 + 0.5 * 2.0)


def test_a_runner_that_falls_back_exits_the_rest_at_entry():
    bump = lambda k: 0.1 * k if k <= 24 else 2.4 - 0.1 * (k - 24)        # +1.3 R then straight down
    d = data([FLAT, bump])
    i = d.first[1] + 20
    t = sm.walk(d, sm.Signal(i, 1, d.c[i] - 0.3, target=False), ORB, P, TIMES,
                {"partial_at_r": 1.0, "partial_frac": 0.5, "trail_step_r": 1.0})
    assert t.outcome == "STOP" and t.exit == pytest.approx(t.entry) and t.r == pytest.approx(0.5)


Contract = namedtuple("Contract", "tradingsymbol qty underlying expiry strike side lot_size")


def _pricer(day):
    e = SimpleNamespace(modelled_expiries=lambda u, s, m: [s + timedelta(days=7)],
                        strike_step=lambda u, s, ref, spot, m: (50,), lot_reader=lambda u, s, m, cur: lambda x: (75, "TEST"),
                        Contract=Contract, modelled_name=lambda u, x, k, side: f"N{k}{side}")
    pr = object.__new__(sm.Pricer)
    pr.e, pr.ctx, pr.u, pr.current_lot = e, SimpleNamespace(model=None), "NIFTY", 75
    pr.vols = {day: ((0.12, "TEST"), 24000.0)}
    return pr


@pytest.mark.parametrize("vehicle, side, strike", [("ATM", "CE", 24000), ("ITM05", "CE", 23900), ("ITM10", "CE", 23750),
                                                   ("ITM10", "PE", 24250), ("OTM05", "CE", 24100)])
def test_itm_strikes_move_by_the_registered_share_of_spot(vehicle, side, strike):
    day = date(2026, 10, 5)
    assert _pricer(day).contract(day, 24000.0, side, vehicle, 2)[0].strike == strike


def test_with_nifty_is_t2737_h4_on_own_bars_and_fails_closed_without_a_nifty_bar():
    d = data([FLAT, RISE, FLAT])
    ref = vs.day_moves(d)
    h4 = {"with_day_since_open_pct": Q["with_day_since_open_pct"],
          "with_day_m60_against_max_pct": Q["with_day_m60_against_max_pct"]}
    for i in range(d.first[1] + 3, d.last[2], 7):
        for side in (1, -1):
            s = sm.Signal(i, side, d.c[i] - side)
            assert vs.with_nifty(d, s, ref, Q) == op.with_day(d, s, h4)
    i = d.first[1] + 30
    assert vs.with_nifty(d, sm.Signal(i, 1, 0), ref, Q)
    assert not vs.with_nifty(d, sm.Signal(i, 1, 0), {}, Q)


def test_the_entry_filters_read_only_bars_up_to_the_signal():
    d = data([RISE, RISE, RISE], bases=[90.0, 98.0, 106.0])               # a steady three-day rise
    i = d.first[2] + 30
    up, down = sm.Signal(i, 1, d.c[i] - 1), sm.Signal(i, -1, d.c[i] + 1)
    assert vs.chop_er(d, up, Q) and vs.twap_side(d, up) and not vs.twap_side(d, down)
    assert vs.ema_side(d, up, Q) and not vs.ema_side(d, down, Q)
    assert vs.in_window(d, up, Q["windows"]["W1100_1330"]) and not vs.in_window(d, up, Q["windows"]["W0930_1100"])
    zig = data([FLAT, lambda k: 0.3 * (k % 2)])
    assert not vs.chop_er(zig, sm.Signal(zig.first[1] + 30, 1, 99.0), Q)
    # a bar after the signal never changes a filter
    later = data([RISE, RISE, lambda k: RISE(k) if k <= 30 else -5.0], bases=[90.0, 98.0, 106.0])
    assert vs.chop_er(later, up, Q) == vs.chop_er(d, up, Q) and vs.twap_side(later, up) == vs.twap_side(d, up)
    assert vs.premium_ok(d, up, "ATM", P, Q, FakePricer())
    assert not vs.premium_ok(d, up, "ATM", P, dict(Q, premium_floor_pct_of_spot=50), FakePricer())


def test_the_staged_base_decides_on_the_bar_before_each_recorded_entry():
    d = data([RISE, RISE])
    j = d.first[1] + 20
    entries = [(d.ts[j].isoformat(), "STAGED_BREAKOUT", "CE"), (d.ts[j + 5].isoformat(), "STAGED_BREAKDOWN", "PE"),
               (d.ts[j].isoformat(), "INTRADAY_BREAKOUT", "CE")]
    sigs = vs.staged_signals(d, entries, P)
    assert [(s.i, s.side) for s in sigs] == [(j - 1, 1), (j + 4, -1)]


def test_the_modifier_plan():
    assert vs.plan(("NOT1",), Q) == ("ATM", False, None)
    assert vs.plan(("ITM10", ), Q) == ("ITM10", True, None)
    assert vs.plan(("TRAIL05",), Q) == ("ATM", False, {"trail_step_r": 0.5})
    assert vs.plan(("WITHNIFTY", "TRAIL10"), Q) == ("ATM", False, {"trail_step_r": 1.0})
    assert vs.plan(("RUNNER",), Q)[2] == {"partial_at_r": 1.0, "partial_frac": 0.5, "trail_step_r": 1.0}


def test_every_variant_but_the_reference_is_a_registered_trial_and_t2737_duplicates_are_out(tmp_path):
    pre = vs.load_prereg()
    names = vs.VARIANTS[1:]
    assert vs.VARIANTS[0] == vs.REFERENCE and len(names) == len(set(names)) == pre["trials"]["total"] == 100
    assert not set(pre["trials"]["excluded_duplicates_of_T-2737"]) & set(names)
    assert "NIFTY BANK|ORB(60)|15m|WITHNIFTY" in names                     # BANK with NIFTY's day is new
    rows = trial_ledger.study_rows(vs.TICKET, "backtest.tools.variant_search_study", ["MODELLED"], "2026-11-05", "abc",
                                   vs.FAMILY)
    reg = tmp_path / "trials.jsonl"
    assert trial_ledger.register(rows, reg) == 100 and trial_ledger.register(rows, reg) == 0


def test_bh_adjusted_p_agrees_with_the_bh_set():
    rng = random.Random(7)
    p = {f"v{i}": rng.random() ** 3 for i in range(60)}
    p["none"] = None
    adj = bh_adjusted(p)
    for q in (0.05, 0.10, 0.2):
        assert {k for k, v in adj.items() if v <= q} == benjamini_hochberg(p, q)
    assert adj["none"] == 1.0


def test_tiers_follow_the_preregistered_proof_rule():
    assert vs.tier("SUPPORTED", "PROVEN", True) == "PROVEN + BH"
    assert vs.tier("SUPPORTED", "PROVEN", False) == "PROVEN"
    assert vs.tier("SUPPORTED", "REFUTED", True) == "SUPPORTED, HOLDOUT FAILED"
    assert vs.tier("NOT PROVEN", "PROVEN", True) == "NOT PROVEN"                # a holdout alone is not evidence


def test_a_spent_or_premature_holdout_is_refused(tmp_path, monkeypatch):
    from backtest.core import holdout_once
    # T-2968: the committed ledger records this study's holdout as read, so any fresh folder is refused as spent
    assert vs.run(tmp_path / "fresh", holdout=True)["status"] == "REFUSED_SPENT_HOLDOUT"
    monkeypatch.setattr(holdout_once, "LEDGER", tmp_path / "empty-ledger.jsonl")   # a study never read before
    assert vs.run(tmp_path, holdout=True)["status"] == "REFUSED_NO_DEVELOPMENT_REPORT"
    (tmp_path / f"holdout_spent_{vs.digest()}.json").write_text("{}", encoding="utf-8")
    assert vs.run(tmp_path, holdout=True)["status"] == "REFUSED_SPENT_HOLDOUT"
