"""T-4031 (live 17 Nov 2026, Account B, NIFTY 17th w NOV 25400 CE): a leg opened at 49.50 and added to at 54.90 and
75.30 (average 72.42) read "target hit" and "Book part at T4" at 71.95 with P&L -393: the rule targets set at the first
entry sit under the new average. A target at or past the average on the losing side is no hit and never "book part";
the row says where the ladder was set, the next target past the average and the break-even after charges.
SYNTHETIC fixture shaped like the live leg; fixed event times, no clock."""
from __future__ import annotations

from trades import view_lines, view_parts
from trades.personal_rules import break_even, verdict_for

# 13 lots x 65; T1-T3 as live, T4 under the average (the live T4 was reached at 71.95), T5 81.65 as live
LEG = {"avg_price": 72.42, "anchor_entry": 49.50, "quantity": 845, "lots": 13, "lot_size": 65, "side": "BUY",
       "ltp": 71.95, "pnl": -393.26, "break_even": 72.61,
       "levels": {"stop": 45.0, "targets": [54.50, 58.60, 65.35, 70.10, 81.65]},
       "events": [{"type": "PLAN_RESTARTED", "at": "2026-11-17T08:31:00+00:00"},
                  *({"type": f"TARGET_{n}_HIT", "at": "2026-11-17T08:31:00+00:00", "level": lv, "traded": 70.70}
                    for n, lv in ((1, 54.50), (2, 58.60), (3, 65.35)))]}


def test_targets_under_the_average_after_adds_are_no_hit_and_no_book_part():
    v = verdict_for(LEG)
    assert v["action"] == "HOLD" and v["reason"] == "TARGETS_UNDER_AVERAGE" and v["advised_stop"] is None
    assert v["next_target"] == 81.65 and v["break_even"] == 72.61
    assert v["headline"] == ("Past rule stop, plan restarted 14:01 · No target hit — T1–T4 set at first entry 49.50; "
                             "average 72.42 after adds is above them · next T5 81.65 · break-even 72.61 after charges")
    assert "Book part" not in v["headline"] and "reached" not in v["headline"]


def test_the_row_word_keep_line_and_target_never_contradict_the_loss():
    item = {**LEG, "verdict": verdict_for(LEG), "risk_now": {"stop": 45.0}, "price": {"ltp": 71.95, "state": "live"}}
    row = view_parts.open_row(item)
    assert row["word"] == "hold" and row["target"] == 81.65
    assert row["keep"] is None or row["keep"]["word"] != "book part"
    assert view_lines.keep(item) is None


def test_every_target_under_the_average_says_there_is_none_past_it_not_exit():
    leg = {**LEG, "levels": {"stop": 45.0, "targets": [54.50, 58.60, 65.35]}, "events": [], "break_even": None}
    v = verdict_for(leg)
    assert v["action"] == "HOLD" and v["reason"] == "TARGETS_UNDER_AVERAGE"
    assert v["headline"] == ("No target hit — T1–T3 set at first entry 49.50; average 72.42 after adds is above them"
                             " · no target past your average")


def test_a_short_leg_added_to_lower_is_mirrored():
    short = {"avg_price": 100.0, "anchor_entry": 130.0, "quantity": -100, "lots": 2, "side": "SELL", "ltp": 104.0,
             "levels": {"stop": 150.0, "targets": [120.0, 110.0, 90.0]}}
    v = verdict_for(short)
    assert v["action"] == "HOLD" and v["reason"] == "TARGETS_UNDER_AVERAGE" and v["next_target"] == 90.0
    assert "average 100.00 after adds is below them" in v["headline"]


def test_a_target_past_the_average_still_reads_book_part():
    v = verdict_for({**LEG, "ltp": 82.0, "levels": {"stop": 45.0, "targets": [*LEG["levels"]["targets"], 90.0]}})
    assert v["action"] == "BOOK" and v["reason"] == "TARGET_REACHED" and "Book part at T5" in v["headline"]


def test_break_even_is_side_signed_and_includes_the_charges():
    flat = lambda entry, exit_, qty: 100.0   # noqa: E731 - a fixed round-trip charge
    assert break_even(72.42, 845, "BUY", flat) == round(72.42 + 100.0 / 845, 2)
    assert break_even(100.0, -50, "SELL", flat) == 98.0
    assert break_even(72.42, 845, "BUY", lambda *a: None) is None and break_even(None, 845, "BUY", flat) is None
