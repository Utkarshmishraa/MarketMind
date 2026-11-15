"""T-634: indicator formulas (hand-checked) and no look-ahead of the user-conditions study. Simulated bars only:
no replay cache, no Kite."""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

import pytest

from shared.session import IST
from shared.contracts.bar import Bar
from backtest.tools import user_conditions_study as st

T0 = datetime(2025, 3, 3, 9, 15, tzinfo=IST)


def bars(rows):
    return [Bar(T0 + timedelta(minutes=5 * i), o, h, l, c, 0) for i, (o, h, l, c) in enumerate(rows)]


def test_ema_is_sma_seeded_with_alpha_2_over_n_plus_1():
    # n = 3: seed SMA(1, 2, 3) = 2; alpha 0.5: 0.5*4 + 0.5*2 = 3; 0.5*5 + 0.5*3 = 4
    assert st.ema([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]


def test_rsi_wilder_hand_example():
    # changes +1 +1 -1 +1; RMA(2): gains 1, 0.5, 0.75; losses 0, 0.5, 0.25 -> RSI 100, 50, 75
    assert st.rsi([1, 2, 3, 2, 3], 2) == [None, None, 100.0, 50.0, 75.0]


SAMPLE = [(10, 11, 9, 10), (10, 12, 10, 11), (11, 13, 11, 12.5), (12.5, 15, 12.5, 14.8), (14.8, 15, 11, 11.2)]


def test_atr_wilder_hand_example():
    # TR 2, 2, 2, 2.5, 4; ATR(2): SMA seed 2, then 2, 2.25, 3.125
    assert st.true_range(bars(SAMPLE)) == [2, 2, 2, 2.5, 4]
    assert st.atr(bars(SAMPLE), 2) == [None, 2.0, 2.0, 2.25, 3.125]


def test_supertrend_tradingview_rule_hand_example():
    """Period 2, multiplier 1, worked by hand with TradingView's rule:
    bar1 hl2 11: bands 9 / 13 (previous bands nz = 0), ATR[1 bar back] missing -> DOWN, line 13
    bar2 hl2 12: lower 10 (> 9), upper stays 13 (14 > 13, prev close 11 <= 13); prev line = upper, 12.5 <= 13 -> DOWN
    bar3 hl2 13.75, ATR 2.25: lower 11.5, upper 13; prev line = upper and 14.8 > 13 -> UP, line = lower 11.5
    bar4 hl2 13, ATR 3.125: lower stays 11.5 (9.875 < 11.5, prev close 14.8 >= 11.5); upper 16.125 (prev close 14.8 > 13);
         prev line = lower and 11.2 < 11.5 -> DOWN, line 16.125"""
    line, direction = st.supertrend(bars(SAMPLE), 2, 1.0)
    assert direction == [None, st.DOWN, st.DOWN, st.UP, st.DOWN]
    assert line == [None, 13.0, 13.0, 11.5, 16.125]


def test_adx_is_bounded_and_warms_up_after_2n_minus_1_bars():
    rng = random.Random(1)
    price, rows = 100.0, []
    for _ in range(60):
        o = price
        price += rng.uniform(-1, 1.2)
        rows.append((o, max(o, price) + 0.3, min(o, price) - 0.3, price))
    out = st.adx(bars(rows), 14)
    assert all(v is None for v in out[:27]) and out[27] is not None
    assert all(0 <= v <= 100 for v in out[27:])


def test_simulate_stop_first_and_gaps():
    b = lambda o, h, l, c: Bar(T0, o, h, l, c, 0)
    assert st.simulate([b(100, 103, 98, 101)], 100, 99, 102) == ("stop", 99, 0)          # both touched: stop
    assert st.simulate([b(100, 101, 99.5, 100.5), b(98, 99, 97, 98)], 100, 99, 102) == ("stop", 98, 1)   # gap
    assert st.simulate([b(100, 101, 99.5, 100.5), b(103, 104, 102.5, 103)], 100, 99, 102) == ("target", 103, 1)
    assert st.simulate([b(100, 101, 99.5, 100.5)], 100, 99, 102) == ("time", 100.5, 0)


def _sessions(seed: int, days: int = 14) -> dict:
    """Pre-CAS weekdays (09:15-15:30 in config/session_schedule.yaml), 75 five-minute bars each, a drifting walk."""
    rng, price, out, day = random.Random(seed), 20000.0, {}, date(2025, 3, 3)
    while len(out) < days:
        if day.weekday() < 5:
            rows, ts = [], datetime.combine(day, time(9, 15), IST)
            for k in range(75):
                o = price
                price += rng.gauss(2, 18)
                rows.append(Bar(ts + timedelta(minutes=5 * k), o, max(o, price) + abs(rng.gauss(0, 6)),
                                min(o, price) - abs(rng.gauss(0, 6)), price, 0))
            out[day] = rows
            price += rng.gauss(0, 40)
        day += timedelta(days=1)
    return out


def _signals(by_session):
    fr = st.build_frame(by_session)
    c1 = {(k, rel): [fr.c15[s] for s, _ in st.triggers_c1(fr, k, rel)] for k in (0.5, 1.0) for rel in ("a", "b")}
    c2 = {p: [fr.c5[s] for s, _ in st.triggers_c2(fr, *p)] for p in st.ST_PARAMS}
    return fr, c1, c2


def test_last_closed_15_minute_bar_has_no_look_ahead():
    fr = st.build_frame(_sessions(3, 3))
    day = sorted(fr.first5)[1]
    first15 = fr.first15[day]
    at = lambda hm: datetime.combine(day, time.fromisoformat(hm), IST)
    assert st.last_closed15(fr, at("09:25")) == first15 - 1          # 09:15-09:30 bar not closed yet: previous day
    assert st.last_closed15(fr, at("09:30")) == first15
    assert st.last_closed15(fr, at("09:40")) == first15


def test_entries_are_next_bar_open_inside_the_repo_window():
    by = _sessions(7)
    fr, _, _ = _signals(by)
    c1, c2 = st.triggers_c1(fr, 0.5, "b"), st.triggers_c2(fr, 7, 3.0)
    assert c1 and c2, "the simulated walk should produce some triggers"
    pairs = [(fr.c15[s], e) for s, e in c1] + [(fr.c5[s], e) for s, e in c2]
    for signal_close, e in pairs:
        entry = fr.b5[e]
        assert entry.ts == signal_close                             # opens exactly at the signal bar's close
        t = entry.ts.astimezone(IST).time()
        r = st.rules()                                               # T-874: no opening window; last entry INDEX.close
        assert time(9, 15) <= t and t <= r["last_entry"]


@pytest.mark.parametrize("cut_day, cut_hm", [(5, "11:00"), (9, "13:35"), (12, "10:05")])
def test_changing_future_bars_never_changes_past_signals(cut_day, cut_hm):
    by = _sessions(11)
    _, c1, c2 = _signals(by)
    days = sorted(by)
    cut = datetime.combine(days[cut_day], time.fromisoformat(cut_hm), IST)
    rng = random.Random(99)
    changed = {}
    for d in days:
        rows = []
        for b in by[d]:
            if b.ts >= cut:                                             # rewrite every bar from the cut onwards
                f = rng.uniform(0.97, 1.03)
                b = Bar(b.ts, b.open * f, b.high * f * 1.002, b.low * f * 0.998, b.close * f, 0)
            rows.append(b)
        changed[d] = rows
    _, c1x, c2x = _signals(changed)
    for key in c1:
        assert [t for t in c1[key] if t <= cut] == [t for t in c1x[key] if t <= cut]
    for key in c2:
        assert [t for t in c2[key] if t <= cut] == [t for t in c2x[key] if t <= cut]


def test_frequency_variants():
    fr = st.build_frame(_sessions(5))
    trig = st.triggers_c2(fr, 7, 3.0)
    one = st.apply_frequency(fr, trig, "i")
    cool = st.apply_frequency(fr, trig, "ii")
    assert len({fr.b5[e].session for _, e in one}) == len(one)
    for (s1, e1), (s2, e2) in zip(cool, cool[1:]):
        if fr.b5[e1].session == fr.b5[e2].session:
            assert fr.b5[e2].ts - fr.b5[e1].ts >= timedelta(minutes=st.COOLDOWN_MINUTES)
