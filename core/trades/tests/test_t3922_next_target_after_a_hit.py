"""T-3922 (17 Nov 2026 click audit, Trades > Open, Account B, NIFTY 17 Nov 25000 Call): "Last alert Target 2 hit 11:17"
while the row's Target was still T2 452.45 (the price had come back to 447.50); the help line already said "next T3".

Root cause: the row's next target (view_parts._next_target) was the first target beyond the price now, whether or not
it was already recorded as reached. Now a reached target stays reached (the verdict's and the ladder's rule): the next
target is the first one not yet reached. Fails on the old code: the target is T2 again. The tracker itself builds the
view (mocked server and ideas service, fixed clock, SIMULATED prices); no Kite, no orders."""
from __future__ import annotations

from trades import view_parts
from trades.tests.test_owner_5nov_targets_extend import at_price, env, opened  # noqa: F401 - the fixture


def test_after_a_recorded_t2_hit_the_row_target_is_t3_when_the_price_comes_back(env):  # noqa: F811
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)                        # entry 120, stop 96, T1-T3 150 / 170 / 190
    at_price(tracker, up, 1, 152.0)                        # T1 150 reached
    at_price(tracker, up, 2, 172.0)                        # T2 170 reached a minute later
    view = at_price(tracker, up, 3, 165.0)                 # the price is back under T2
    row = view_parts.open_row(view)
    assert row["alert"]["type"] == "TARGET_2_HIT"          # the row's last alert
    assert row["target"] == 190.0                          # old code: 170.0, the target it says was hit
    assert [t["n"] for t in row["file"]["targets"] if t["hit_at"]] == [1, 2]


def test_a_target_not_yet_reached_is_still_the_next_one(env):  # noqa: F811
    tracker, up = env
    opened(up)
    view = at_price(tracker, up, 0, 121.5)
    assert view_parts.open_row(view)["target"] == 150.0


def test_without_recorded_hits_the_rule_is_the_price_and_the_stop():
    item = {"side": "BUY", "levels": {"targets": [150.0, 170.0, 190.0]}}
    assert view_parts._next_target(item, 160.0) == 170.0
    assert view_parts._next_target(item, 160.0, stop=170.0) == 190.0   # a stop trailed to a target's price (T-3811)
    hit_two = {**item, "level_hits": {"targets": [{"n": 1, "at": "a"}, {"n": 2, "at": "b"}]}}
    assert view_parts._next_target(hit_two, 160.0) == 190.0
