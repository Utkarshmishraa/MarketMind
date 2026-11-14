"""T-2642 strategy matrix study: the walk and the signals on fixed synthetic bars. Pins: no look-ahead (changing bars
after a signal never changes it), entry at the NEXT 5-minute bar's open, complete higher-timeframe buckets only, the
clipped stop, stop first / an open through the stop fills at the open, the R2 minimum hold, the pre-registered verdict
and that every non-reference variant is recorded in the trial register."""
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

from backtest import trial_ledger
from backtest.tools import strategy_matrix_study as sm
from shared.session import IST
from shared.contracts.bar import Bar

P = sm.load_prereg()["params"]
TIMES = {"from": time(9, 20), "until": time(14, 30), "exit_by": time(15, 15), "cut": time(13, 30)}


def session(day: date, path, base=100.0):
    """75 five-minute bars from 09:15; ``path(k)`` = the close offset of bar k."""
    out, prev = [], base + path(0)
    for k in range(75):
        c = base + path(k)
        o = prev
        out.append(Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * k), o, max(o, c) + 0.05,
                       min(o, c) - 0.05, c, 0))
        prev = c
    return out


DAYS = [date(2026, 10, 5) + timedelta(days=i) for i in range(4)]


def data(paths, drop=()):
    bars = [b for day, f in zip(DAYS, paths) for b in session(day, f)]
    bars = [b for b in bars if b.ts not in drop]
    d = sm.build_data(bars, {x.isoformat() for x in DAYS}, 60)
    sm.daily_context(d, P)
    return d


FLAT = lambda k: 0.0
RISE = lambda k: 0.1 * k          # a steady trend up from the open
FALL = lambda k: -0.1 * k


def test_signals_never_look_ahead_and_enter_at_the_next_open():
    d = data([FLAT, FALL, RISE])
    for v in (sm.Variant("ORB", "15m", (15,)), sm.Variant("PDH", "5m"), sm.Variant("ST", "15m", (7, 4))):
        sig = [s for s in sm.signals(d, v, P) if d.sess[s.i] == 2]
        assert sig, v
        s0 = sig[0]
        later = list(d.c)                 # rewrite every bar after the signal bar: the signal must not move
        bars = [Bar(d.ts[i], d.o[i], d.h[i], d.l[i], d.c[i], 0) if i <= s0.i else
                Bar(d.ts[i], 50.0, 50.1, 49.9, 50.0, 0) for i in range(len(later))]
        e = sm.build_data(bars, {x.isoformat() for x in DAYS}, 60)
        sm.daily_context(e, P)
        again = [s for s in sm.signals(e, v, P) if e.sess[s.i] == 2]
        assert again and again[0] == s0, v
        t = sm.walk(d, s0, v, P, TIMES)
        assert t.i_entry == s0.i + 1 and t.entry == d.o[s0.i + 1]


def test_higher_timeframe_bars_need_every_five_minute_bar():
    missing = datetime.combine(DAYS[0], time(9, 50), IST)        # inside the 09:45-10:15 bucket
    d = data([FLAT, FLAT, FLAT, FLAT], drop={missing})
    s = sm.series(d, "30m")
    starts = [d.ts[e] - timedelta(minutes=25) for e, k in zip(s.end, s.sess) if k == 0]
    assert datetime.combine(DAYS[0], time(9, 45), IST) not in starts
    assert datetime.combine(DAYS[0], time(9, 15), IST) in starts
    assert sum(1 for k in sm.series(d, "D").sess) == 4


def test_the_stop_is_clipped_and_checked_first():
    d = data([FLAT, FLAT, RISE])
    i = d.first[2] + 3
    far = sm.Signal(i, 1, d.c[i] - 50)               # 50 % away: clipped to 0.75 % of the entry
    t = sm.walk(d, far, sm.Variant("PDH", "15m"), P, TIMES)
    assert t.risk == pytest.approx(t.entry * 0.0075)
    near = sm.Signal(i, 1, d.c[i] - 0.0001)          # clipped up to 0.25 %
    assert sm.walk(d, near, sm.Variant("PDH", "15m"), P, TIMES).risk == pytest.approx(d.o[i + 1] * 0.0025)


def test_an_open_through_the_stop_fills_at_the_open():
    d = data([FLAT, FLAT, FLAT])
    i = d.first[1] + 3
    j = i + 2
    d.o[j], d.h[j], d.l[j], d.c[j] = 98.0, 98.1, 97.9, 98.0           # gap below a 0.25 % stop
    t = sm.walk(d, sm.Signal(i, 1, 99.9), sm.Variant("PDH", "5m"), P, TIMES)
    assert t.outcome == "STOP" and t.exit == 98.0 and t.exit_at_open and t.i_exit == j


def test_min_hold_defers_the_target_and_time_exit_is_the_plan_exit():
    d = data([FLAT, FLAT, RISE])
    i = d.first[2] + 2
    base = sm.walk(d, sm.Signal(i, 1, d.c[i] - 0.3), sm.Variant("PDH", "5m"), P, TIMES)
    held = sm.walk(d, sm.Signal(i, 1, d.c[i] - 0.3), sm.Variant("PDH", "5m", min_hold=True), P, TIMES)
    assert base.outcome == "TARGET" and held.outcome == "TARGET"
    assert d.ts[held.i_exit] + sm.STEP - d.ts[held.i_entry] >= timedelta(minutes=60) > \
        d.ts[base.i_exit] + sm.STEP - d.ts[base.i_entry]
    flat = data([FLAT, FLAT, FLAT])
    k = flat.first[2] + 2
    t = sm.walk(flat, sm.Signal(k, 1, flat.c[k] - 0.3, False), sm.Variant("PDH", "5m"), P, TIMES)
    assert t.outcome == "TIME" and flat.close_time(t.i_exit) == time(15, 15)


def test_daily_signals_enter_next_session_and_hold_their_horizon():
    d = data([FLAT, FLAT, FLAT, FLAT])
    s = sm.series(d, "D")
    sig = sm.Signal(s.end[0], 1, d.c[s.end[0]] - 5, False)
    t = sm.walk(d, sig, sm.Variant("PDH", "D", hold=2), P, TIMES)
    assert t.i_entry == d.first[1] and t.outcome == "TIME" and t.i_exit == d.last[2]


def test_the_plan_window_comes_from_shared_session(monkeypatch):
    # a regular session day, never the real day (Muhurat Sun 8 Nov 2026 opens 14:20: its window differs)
    from shared.contracts import session_date
    monkeypatch.setattr(session_date, "ist_today", lambda now=None: date(2026, 10, 5))
    entry_from, until, exit_by = sm.session_times()
    assert (entry_from, until, exit_by) == ("09:20", "14:30", "15:15")


def test_verdict_follows_the_preregistered_bar():
    sel = {"trades": 100, "mean_net_r": 0.1}
    assert sm.status(sel, {"trades": 50, "mean_net_r": 0.05, "mean_net_r_ci95": [0.01, 0.1]}, 0.6) == "SUPPORTED"
    assert sm.status(sel, {"trades": 50, "mean_net_r": 0.05, "mean_net_r_ci95": [-0.01, 0.1]}, 0.6) == "PROMISING"
    assert sm.status(sel, {"trades": 50, "mean_net_r": 0.05, "mean_net_r_ci95": [0.01, 0.1]}, 0.4) == "NOT PROVEN"
    assert sm.status({"trades": 0}, {"trades": 0}, None) == "NOT PROVEN"


def test_every_variant_but_the_reference_is_a_registered_trial(tmp_path):
    assert len(sm.VARIANTS) == len(set(sm.VARIANTS)) and sm.VARIANTS[0] == "NIFTY 50|ORB(15)|15m"
    rows = trial_ledger.study_rows("T-2642", "backtest.tools.strategy_matrix_study", ["MODELLED"], "2026-11-05",
                                   "abc", "STRATEGY_MATRIX")
    assert len(rows) == len(sm.VARIANTS) - 1 and sm.VARIANTS[0] not in {r["variant"] for r in rows}
    reg = tmp_path / "trials.jsonl"
    assert trial_ledger.register(rows, reg) == len(rows) and trial_ledger.register(rows, reg) == 0
