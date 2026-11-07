"""T-3232: the swing structure detector (the card's own rule over a whole series), the two setups, the walk and the bar, on small synthetic series whose
answers are worked out by hand; and the parity with the live check confirmation._swing_structure."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from backtest.tools import double_top_bottom_study as dt
from backtest.tools import swing_structure_study as ss

# (open, high, low, close). k = 1 swing highs: bar 1 (12) and bar 3 (13): a higher high; swing lows: bar 2 (8) and bar 4 (9): a higher low.
# Both are known at the close of bar 5 (a swing is known one bar after it): UP from bar 5. Bar 6 closes 13.5 above the last swing high 13 (bar 5 closed
# 12.8): the continuation signal; entry at bar 7's open 13.6, stop the last swing low 9 (risk 4.6). Bar 8 makes a swing low 12 (known at bar 9); bar 10
# closes 11.8 under it: the swing break, exit at bar 11's open 11.7 (-1.9 points, -0.413 R).
UP = [
    (9.5, 10.0, 9.0, 9.5),
    (10.0, 12.0, 10.0, 11.5),
    (11.0, 11.0, 8.0, 8.5),
    (9.6, 13.0, 9.5, 12.5),
    (12.0, 12.0, 9.0, 9.5),
    (10.0, 12.5, 10.0, 12.8),
    (12.8, 13.8, 12.5, 13.5),
    (13.6, 14.5, 13.2, 14.2),
    (14.2, 14.4, 12.0, 12.2),
    (12.4, 13.0, 12.4, 12.9),
    (12.9, 13.1, 11.5, 11.8),
    (11.7, 12.0, 11.0, 11.5),
]
# Swing highs 12 (bar 1) then 11 (bar 3): lower; swing lows 8 (bar 2) then 7 (bar 4): lower: DOWN from bar 5. Bar 6 is a higher low 7.5 (known at bar 7:
# MIXED). Bar 8 closes 11.2 above the last swing high 11 (bar 7 closed 9.8): Dow's turn, signal at bar 8; no continuation (the structure is not UP).
TURN = [
    (9.5, 10.0, 9.0, 9.5),
    (10.0, 12.0, 10.0, 11.0),
    (10.5, 10.5, 8.0, 8.5),
    (9.0, 11.0, 9.0, 10.0),
    (10.0, 10.0, 7.0, 7.5),
    (7.8, 9.5, 7.8, 9.0),
    (9.0, 9.0, 7.5, 8.0),
    (8.0, 10.0, 8.0, 9.8),
    (9.8, 11.5, 9.5, 11.2),
    (11.2, 12.0, 11.0, 11.8),
]
READ = replace(ss.PRIMARY, hold=5)


def series(bars) -> dt.Series:
    o, h, l, c = (np.array(col, dtype=float) for col in zip(*bars))
    n = len(bars)
    return dt.Series(o, h, l, c, np.ones(n), np.arange(n, dtype=np.int64), np.zeros(n, dtype=np.int64), np.ones(n, dtype=bool), np.full(n, -1, dtype=np.int64),
                     np.ones(n), np.zeros(n, dtype=np.int8), False)


def test_pivots_are_strict_and_known_one_bar_later():
    s = series(UP)
    assert ss.pivots(s.h, 1).tolist() == [1, 3, 7, 10]
    assert ss.pivots(-s.l, 1).tolist() == [2, 4, 8]
    assert ss.pivots(np.array([1.0, 2.0, 2.0, 1.0]), 1).tolist() == []      # a flat top is no swing (the card's rule: strictly above both)


def test_structure_up_from_the_bar_both_swings_are_known():
    st = ss.swing_structure(series(UP).h, series(UP).l)
    assert st["known"][:5].tolist() == [False] * 5
    assert st["state"][5] == 1 and st["last_high"][5] == 13.0 and st["prev_high"][5] == 12.0 and st["last_low"][5] == 9.0 and st["prev_low"][5] == 8.0
    assert st["latest_low"][8] == 9.0 and st["latest_low"][9] == 12.0


def test_lookback_drops_old_swings():
    st = ss.swing_structure(series(UP).h, series(UP).l, lookback=3)
    assert not st["known"][5]


def test_down_then_mixed_then_turn():
    s = series(TURN)
    st = ss.swing_structure(s.h, s.l)
    assert st["state"][5] == -1 and st["state"][7] == 0
    assert ss.signals(s, READ, "turn").tolist() == [8]
    assert ss.signals(s, READ, "continuation").tolist() == []


def test_continuation_trade_exits_on_the_swing_break():
    s = series(UP)
    assert ss.signals(s, READ, "continuation").tolist() == [6]
    rows, skipped = ss.trades(s, READ, "continuation")
    assert skipped["signals"] == 1 and len(rows) == 1
    r = rows[0]
    assert (r["entry_i"], r["entry"], r["stop"], r["risk"]) == (7, 13.6, 9.0, 13.6 - 9.0)
    assert (r["exit_i"], r["exit"], r["outcome"]) == (11, 11.7, "SWING")
    assert round(r["points"] / r["risk"], 3) == -0.413


def test_time_exit_reading_holds_to_the_last_bar():
    rows, _ = ss.trades(series(UP), replace(READ, exit="time"), "continuation")
    assert (rows[0]["exit_i"], rows[0]["exit"], rows[0]["outcome"]) == (11, 11.5, "TIME")


def test_stop_and_gap_and_small_risk():
    s = series(UP)
    assert ss.walk(s, 7, 11, 13.0, None) == (8, 13.0, "STOP")              # bar 8 opens 14.2 above the stop, its low 12.0 touches it: filled at the stop
    bars = [list(b) for b in UP]
    bars[7] = [8.5, 14.5, 8.5, 14.2]                                        # entry open under the stop
    _, _, why = ss.plan(series(bars), READ, 6, 9.0)
    assert why == "gapped past the stop"
    _, _, why = ss.plan(s, READ, 6, 13.5)                                   # 13.6 - 13.5 = 0.1 < 0.2 ATR
    assert why == "stop under 0.2 ATR"


def test_short_is_the_mirror():
    m = series(UP).mirror()
    st = ss.swing_structure(m.h, m.l)
    assert st["state"][5] == -1                                             # the mirror of higher highs and lows is lower highs and lows


def test_parity_with_the_card_check():
    from ideas.ideas import confirmation as cf
    rng = np.random.default_rng(3232)
    c = 100 + np.cumsum(rng.normal(0, 1, 260))
    h, l = c + rng.uniform(0, 1, 260), c - rng.uniform(0, 1, 260)
    h[50], h[52] = h[51], h[51]                                             # ties are no swing on either side
    st = ss.swing_structure(h, l, 1, 36)
    for i in range(260):
        b = SimpleNamespace(bars=list(range(i + 1)), h=list(h[:i + 1]), l=list(l[:i + 1]))
        got = cf._swing_structure(b, SimpleNamespace(direction=1), {"swing_lookback_bars": 36})
        assert got["vote"] == (int(st["state"][i]) if st["known"][i] else None), i


def test_tiers():
    good = {"net_r": 0.1, "t": 3.2, "half1_r": 0.05, "half2_r": 0.1, "stress_r": 0.05, "vs_control": 0.08}
    nb = {"a": {"net_r": 0.02}, "b": {"net_r": 0.01}}
    assert ss.tier(good, nb)["tier"] == "PROVEN"
    assert ss.tier({**good, "t": 2.4}, {**nb, "c": {"net_r": -0.01}})["tier"] == "SMALL EDGE"
    assert ss.tier({**good, "t": 2.4}, {"a": {"net_r": -0.01}, "b": {"net_r": 0.01}})["tier"] == "NO EDGE"   # half of the neighbours is not most
    assert ss.tier({**good, "vs_control": -0.01}, nb)["tier"] == "NO EDGE"


def test_live_value_splits_with_and_against():
    rows = [{"id": "a", "session": "2026-11-05", "recorded": {"net_r": 1.0}}, {"id": "b", "session": "2026-11-05", "recorded": {"net_r": -1.0}},
            {"id": "c", "session": "2026-11-06", "recorded": None}]
    facts = {"a": {"swing": 1, "market": "WITH", "structure_against": False}, "b": {"swing": -1, "market": "AGAINST", "structure_against": True},
             "c": {"swing": 0, "market": "MIXED", "structure_against": False}}
    out = ss.live_value(rows, facts, {"c": 0.5})
    assert out["ledger"]["swing_counts"] == {"with": 1, "against": 1, "mixed or against": 1}
    assert out["ledger"]["held_by_structure_vs_rest"]["mean_a"] == -1.0 and out["ledger"]["held_by_structure_vs_rest"]["mean_b"] == 1.0
    assert out["tracker"]["swing_counts"] == {"mixed": 1, "mixed or against": 1}
    assert out["ledger"]["swing_with_vs_against"]["by_session"] == {"with": {"2026-11-05": [1, 1.0]}, "against": {"2026-11-05": [1, -1.0]}}
