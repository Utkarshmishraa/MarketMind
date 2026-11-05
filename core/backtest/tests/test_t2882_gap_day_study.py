"""T-2882 gap-day plan study on fixed synthetic bars (no network, no cache). Pins: a gap day is an open outside the
previous cache session's high / low and an incomplete previous session fails closed; the development run reads no
session after the development window; GO trades the first close beyond the opening range on the gap's side and FADE
the first close beyond it against the gap, both only after the range completes, stop at the range's other side;
with-the-NIFTY-day is shared.contracts.nifty_day.with_day on NIFTY 50 bars and fails closed without a bar; a plan's
trade enters at the next bar's open through the one matrix walk; every non-reference variant is a registered trial;
a spent or premature holdout is refused."""
from datetime import date, timedelta

import pytest

from backtest import trial_ledger
from backtest.tests.test_t2737_owner_pattern_study import DAYS, FLAT, RISE, TIMES, FakePricer, session
from backtest.tools import gap_day_study as gd
from backtest.tools import strategy_matrix_study as sm
from shared.contracts.nifty_day import with_day

P = sm.load_prereg()["params"]
FALL = lambda k: -0.1 * k


def build(paths, bases):
    bars = [b for day, f, base in zip(DAYS, paths, bases) for b in session(day, f, base)]
    d = sm.build_data(bars, {x.isoformat() for x in DAYS[:len(paths)]}, 60)
    sm.daily_context(d, P)
    days, ohlc = gd.daily_ohlc(bars, None)
    return bars, d, gd.gap_days(d, days, ohlc, 60)


def test_a_gap_day_is_an_open_outside_the_previous_range():
    _, d, gaps = build([FLAT, FLAT, FLAT, FLAT], [100.0, 101.0, 101.02, 99.0])
    assert gaps[DAYS[1].isoformat()]["side"] == "GAPUP" and gaps[DAYS[1].isoformat()]["gap_pct"] == pytest.approx(1.0)
    assert DAYS[2].isoformat() not in gaps                     # opened inside the previous range
    assert gaps[DAYS[3].isoformat()]["side"] == "GAPDN"
    assert DAYS[0].isoformat() not in gaps                     # no previous session in the cache


def test_an_incomplete_previous_session_fails_closed():
    bars, d, _ = build([FLAT, FLAT], [100.0, 102.0])
    days, ohlc = gd.daily_ohlc(bars, None)
    ohlc[days[0]] = ohlc[days[0]][:3] + (59,)
    assert gd.gap_days(d, days, ohlc, 60) == {}


def test_the_development_run_reads_no_later_session():
    bars, _, _ = build([FLAT, FLAT, FLAT], [100.0, 101.0, 102.0])
    days, ohlc = gd.daily_ohlc(bars, DAYS[1].isoformat())
    assert days == [DAYS[0].isoformat(), DAYS[1].isoformat()] and set(ohlc) == set(days)
    h, l, c, n = ohlc[DAYS[0].isoformat()]
    assert (h, l, c, n) == (pytest.approx(100.05), pytest.approx(99.95), pytest.approx(100.0), 75)


@pytest.mark.parametrize("rng, bars", [("OR15", 3), ("OR30", 6)])
def test_go_takes_the_first_close_beyond_the_range_on_the_gap_side(rng, bars):
    _, d, gaps = build([FLAT, RISE], [100.0, 101.0])
    a = d.first[1]
    (sig,) = gd.plan_signals(d, gaps, "GAPUP", rng, "GO")
    hi, lo = max(d.h[a:a + bars]), min(d.l[a:a + bars])
    assert sig.side == 1 and sig.i >= a + bars and d.c[sig.i] > hi and sig.stop == lo
    assert all(d.c[i] <= hi for i in range(a + bars, sig.i))   # the first close beyond, after the range completes
    assert gd.plan_signals(d, gaps, "GAPUP", rng, "FADE") == []          # never closed below the range
    assert gd.plan_signals(d, gaps, "GAPDN", rng, "GO") == []            # not a gap-down day


def test_fade_trades_back_into_the_range_against_the_gap():
    _, d, gaps = build([FLAT, FALL, FLAT, RISE], [100.0, 101.0, 100.0, 98.0])
    (up,) = gd.plan_signals(d, gaps, "GAPUP", "OR15", "FADE")
    a = d.first[1]
    assert up.side == -1 and d.sess[up.i] == 1 and up.stop == max(d.h[a:a + 3])
    (dn,) = gd.plan_signals(d, gaps, "GAPDN", "OR15", "FADE")
    assert dn.side == 1 and d.sess[dn.i] == 3 and dn.stop == min(d.l[d.first[3]:d.first[3] + 3])


def test_with_nifty_is_the_shared_rule_and_fails_closed():
    _, d, gaps = build([FLAT, RISE], [100.0, 101.0])
    ref = gd.nifty_closes(d)
    (sig,) = gd.plan_signals(d, gaps, "GAPUP", "OR15", "GO")
    a = d.first[1]
    back = d.c[sig.i - 12] if sig.i - 12 >= a else None
    assert gd.with_nifty(d, sig, ref) == with_day(1, d.o[a], d.c[sig.i], back, 0.2, 0.1)["ok"] is True
    assert gd.with_nifty(d, sm.Signal(sig.i, -1, 0.0), ref) is False
    assert gd.with_nifty(d, sig, {}) is False                   # no NIFTY 50 bar at that time


def test_a_plan_trade_enters_at_the_next_open_on_the_matrix_walk():
    _, d, gaps = build([FLAT, RISE], [100.0, 101.0])
    rows = gd.trial_rows(d, gaps, "GAPUP", "OR15", "GO", False, P, TIMES, FakePricer(), {})
    (sig,) = gd.plan_signals(d, gaps, "GAPUP", "OR15", "GO")
    assert len(rows) == 1 and rows[0]["side"] == "CE" and rows[0]["entry_at"] == d.ts[sig.i + 1].isoformat()
    assert rows[0]["outcome"] == "TARGET" and rows[0]["net_r"] > 0
    assert gd.trial_rows(d, gaps, "GAPUP", "OR15", "GO", True, P, TIMES, FakePricer(), {}) == []


def test_gap_size_buckets():
    assert [gd.size_bucket(x) for x in (0.2, -0.5, 0.99, -1.74, None)] == ["<0.5%", "0.5-1.0%", "0.5-1.0%", ">=1.0%", None]


def test_every_variant_but_the_reference_is_a_registered_trial(tmp_path):
    pre = gd.load_prereg()
    assert len(gd.VARIANTS) == pre["trials"]["total"] + 1 == 33 and len(set(gd.VARIANTS)) == 33
    rows = trial_ledger.study_rows(gd.TICKET, "backtest.tools.gap_day_study", ["MODELLED"], "2026-11-05", "x", gd.FAMILY)
    assert len(rows) == 32 and gd.REFERENCE not in {r["variant"] for r in rows}
    path = tmp_path / "trials.jsonl"
    assert trial_ledger.register(rows, path) == 32 and trial_ledger.register(rows, path) == 0


def test_a_spent_or_premature_holdout_is_refused(tmp_path, monkeypatch):
    from backtest.core import holdout_once
    # T-2968: the committed ledger records this study's holdout as read, so any fresh folder is refused as spent
    assert gd.run(tmp_path / "fresh", holdout=True)["status"] == "REFUSED_SPENT_HOLDOUT"
    monkeypatch.setattr(holdout_once, "LEDGER", tmp_path / "empty-ledger.jsonl")   # a study never read before
    assert gd.run(tmp_path, holdout=True)["status"] == "REFUSED_NO_DEVELOPMENT_REPORT"
    (tmp_path / f"holdout_spent_{gd.digest()}.json").write_text("{}", encoding="utf-8")
    assert gd.run(tmp_path, holdout=True)["status"] == "REFUSED_SPENT_HOLDOUT"
