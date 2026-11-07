"""T-3217 (owner 7 Nov 2026): the GIFT NIFTY estimate carries its side (UP / DOWN / FLAT) and the held-back record of
the fixed read it comes from, counted from the GIFT gap study's committed raw result (backtest/studies/results); a live
value takes the record of the fixed read it follows; no study file or an unstudied slot gives no record. Old code: the
estimate had no side and no record, so the Trades page had nothing to show beside a GIFT read."""
from __future__ import annotations

from market_data import gift_nifty as g

CFG = {"estimate": {"flat_gap_pct": 0.10}}


def test_the_record_is_counted_from_the_committed_holdout_tables():
    rec = g.held_back_record("preopen", "DOWN")
    assert rec["all"] == {"right": 215, "of": 249}          # 0.863 x 249
    assert rec["this_side"] == {"right": 91, "of": 98}      # 0.929 x 98 (pre-open reads that pointed lower)
    assert rec["held_back_after"] == "2025-10-31" and rec["study"] == "2026-11-07-gift-holdout"
    assert rec["ran"] == "2026-11-07" and "planning read" in rec["note"]
    assert g.held_back_record("night", "UP")["all"] == {"right": 174, "of": 247}   # 0.704 x 247: the weaker read


def test_no_record_is_invented():
    assert g.held_back_record("live", "UP") is None
    assert g.held_back_record(None, "UP") is None
    assert g.held_back_record("preopen", "UP", folder="/nonexistent/study") is None


def test_an_ok_estimate_gains_its_side_and_the_record_of_its_read():
    out = g.with_held_back({"status": "OK", "implied_gap_pct": 0.42, "read_slot": "morning"}, CFG)
    assert out["gap_side"] == "UP" and out["held_back"]["slot"] == "morning"
    assert out["held_back"]["this_side"] == {"right": 102, "of": 114}
    flat = g.with_held_back({"status": "OK", "implied_gap_pct": -0.05, "read_slot": "preopen"}, CFG)
    assert flat["gap_side"] == "FLAT"


def test_a_live_value_takes_the_record_of_the_fixed_read_it_follows():
    out = g.with_held_back({"status": "OK", "implied_gap_pct": -0.3, "read_slot": "live",
                            "recorded": {"read_slot": "night"}}, CFG)
    assert out["gap_side"] == "DOWN" and out["held_back"]["slot"] == "night"


def test_a_stale_estimate_is_left_as_it_is():
    stale = {"status": "STALE", "reason": "last GIFT NIFTY quote 21:30 IST is too old"}
    assert g.with_held_back(stale, CFG) == stale
