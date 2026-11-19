"""T-3940 (17 Nov 2026 click audit, Trades > Open, Account A, BANKNIFTY hedged pair): the pair's future said "Next:
Trail stop to 59,636.60" while its put already covers the pair below 60,000 and the pair's stop is 58,350.

Root cause: the protected leg kept its own rule verdict unchanged inside the pair, so the lifecycle advice "after T1 move
the stop to cost" was offered although cost lies below the put's strike. Now a trail on the covered side of the
protection is not offered (trades.hedges.base_verdict); one on the open side still is. Fails on the old code: the keep
line says trail 59,636.60. Every value is SIMULATED (shaped on the live read); no Kite, no network, no orders. (The
card's margin on the owner's own Account A: test_t3853_basket_margin_account.py.)"""
from __future__ import annotations

from trades import hedges, view_lines, view_parts
from trades.tests.test_t3356_hedges import _fut, _opt

T2 = ("T2 reached: stop 58,350.00 · advice: move it to cost 59,636.60 · next T3 63,703.20 (extended)")


def _pair(advised: float, headline: str, side: str = "BUY", strike: float = 60000.0, right: str = "PE"):
    fut = _fut("bf", "BANKNIFTY", 30, 59636.6, 62700.0, 58350.0, side=side)
    fut["verdict"] = {"action": "HOLD", "tone": "good", "stop": fut["levels"]["stop"], "advised_stop": advised,
                      "reason": "TARGET_REACHED_SINGLE_LOT", "headline": headline}
    return [fut, _opt("bpe", "BANKNIFTY", strike, right, 30, 1638.15, 654.6, 1441.55)]


def test_a_trail_below_the_protective_strike_is_not_offered():
    items = _pair(59636.6, T2)
    [group] = hedges.annotate(items)
    fut = items[0]
    assert group["covered_at"] == 60000.0 and fut["hedge"]["role"] == hedges.BASE
    assert fut["verdict"]["advised_stop"] is None                         # old code: 59636.6
    assert fut["verdict"]["headline"] == ("T2 reached: stop 58,350.00 · no trail below 60,000.00: the put already "
                                          "covers there · next T3 63,703.20 (extended)")
    assert fut["verdict"]["stop"] == 58350.0 and group["stop"] == 58350.0  # the pair's stop is unchanged
    assert view_lines.keep(fut) is None                                   # old code: {'word': 'trail', 'stop': 59636.6}
    assert view_parts.open_row(fut)["keep"] is None


def test_a_trail_above_the_protective_strike_is_still_offered():
    words = "T3 reached: stop 58,350.00 · advice: move it to the rule trail 61,130.00 · next T4 64,989.80 (extended)"
    items = _pair(61130.0, words)
    hedges.annotate(items)
    assert items[0]["verdict"]["advised_stop"] == 61130.0 and items[0]["verdict"]["headline"] == words
    assert view_lines.keep(items[0])["word"] == "trail"


def test_a_short_with_its_call_is_the_mirror():
    words = "T1 reached: stop 61,000.00 · advice: move it to cost 59,636.60 · next T2 57,000.00"
    items = _pair(59636.6, words, side="SELL", strike=59000.0, right="CE")
    items[0]["levels"]["stop"] = items[0]["verdict"]["stop"] = 61000.0
    [group] = hedges.annotate(items)
    assert group["direction"] == "SHORT" and group["covered_at"] == 59000.0
    assert items[0]["verdict"]["advised_stop"] is None                    # 59,636.60 is above the call's strike
    assert "no trail above 59,000.00: the call already covers there" in items[0]["verdict"]["headline"]


def test_a_leg_outside_a_pair_keeps_its_trail():
    fut = _pair(59636.6, T2)[0]
    assert hedges.annotate([fut]) == [] and fut["verdict"]["advised_stop"] == 59636.6
