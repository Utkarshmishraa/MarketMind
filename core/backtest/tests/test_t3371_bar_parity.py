"""T-3371: the parity measure of live TICKS bars vs Kite all-trade candles computes every trigger with the same code
on both bar sets. A print between two snapshot packets (a wick live never saw) must show as a missed high and as a
wick-break Kite fires and live does not. SIMULATED bars; no Kite, no network, no orders."""
from __future__ import annotations

from backtest.tools import bar_parity as P


def _bars(closes, wick_at=None, wick=0.0, start=(9, 15)):
    out = {}
    h, m = start
    for i, c in enumerate(closes):
        minute = f"{h:02d}:{m:02d}"
        hi = c + 0.5 + (wick if i == wick_at else 0.0)
        out[minute] = (minute, c, hi, c - 0.5, c)
        m += 1
        if m == 60:
            h, m = h + 1, 0
    return out


def test_a_missed_wick_is_a_positive_high_gap_and_a_kite_only_wick_break():
    flat = [100.0] * 80
    kite, live = _bars(flat, wick_at=70, wick=5.0), _bars(flat)
    day = P.compare_day(kite, live)
    gaps = [d[1] for d in day["diffs"]]
    assert max(gaps) > 400 and min(gaps) == 0.0          # 5 rupees on 100: 500 bp, live high below Kite's
    k, l = day["WICK_BREAK20"]
    assert k - l == {("10:25", "UP")}
    assert day["CLOSE_BREAK20"][0] == day["CLOSE_BREAK20"][1]   # the closes agree, so close triggers agree


def test_orb60_breaks_on_the_first_close_beyond_the_opening_range():
    closes = [100.0] * 60 + [100.2, 101.0, 99.0]
    got = P.orb60(list(_bars(closes).values()))
    assert got == (100.5, 99.5, "10:16", "UP")
    assert P.orb60(list(_bars([100.0] * 70).values()))[2:] == (None, None)


def test_summary_counts_same_minute_orb_and_agreement():
    flat = [100.0] * 60 + [101.0] * 20
    same = P.compare_day(_bars(flat), _bars(flat))
    out = P.summarize([same, same])
    assert out["ORB60"] == {**out["ORB60"], "days": 2, "same_break_side": 2, "same_break_minute": 2}
    assert out["CLOSE_BREAK20"]["jaccard"] == 1.0 and out["share_close_over_5bp"] == 0.0


def test_agreement_shares():
    assert P.agreement({1, 2, 3, 4}, {3, 4, 5}) == {"kite": 4, "live": 3, "both": 2, "jaccard": 0.4,
                                                     "recall": 0.5, "precision": 0.667}
