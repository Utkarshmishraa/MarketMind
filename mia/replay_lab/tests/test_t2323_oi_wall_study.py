"""T-2323: the OI wall study's pre-registered wall, touch, outcome and cooldown rules on synthetic minutes."""
from __future__ import annotations

import random

from replay_lab.tools import oi_wall_study as s

T0 = 10 * 60          # 10:00 IST
W = s.window("2026-10-27", "amended")


def flat(prices: dict[int, float]) -> dict[int, tuple[float, float, float]]:
    return {m: (p, p, p) for m, p in prices.items()}


def test_wall_is_largest_oi_on_its_side_with_lead():
    book = {"PE": {19800.0: 100, 19900.0: 400, 19950.0: 200, 20050.0: 900}, "CE": {}}
    strike, lead, strikes = s.wall(book, "put", 20000.0)
    assert strike == 19900.0 and lead == 2.0 and 20050.0 not in strikes   # the 900 above spot is not a put wall
    assert s.lead_bucket(lead) == ">=2" and s.lead_bucket(1.1) == "<1.25"


def test_support_touch_then_hold_or_break():
    level = 19900.0
    held = flat({T0: 19950.0, T0 + 1: 19915.0, T0 + 2: 19915.0 * 1.0021})
    broke = flat({T0: 19950.0, T0 + 1: 19915.0, T0 + 2: level * 0.9989})
    x = s.TOUCH_PCT * 19950.0
    assert s.touch(held, "put", level, x, T0) == T0 + 1
    assert s.outcome(held, "put", level, T0 + 1, 30, W.last_min) == "HELD"
    assert s.outcome(broke, "put", level, T0 + 1, 30, W.last_min) == "BROKE"
    assert s.outcome(flat({T0 + 1: 19915.0, T0 + 5: 19920.0}), "put", level, T0 + 1, 30, W.last_min) == "NEITHER"


def test_resistance_mirror_and_censored_near_close():
    level = 20100.0
    late = W.last_min - 10
    path = flat({late: 20090.0, late + 1: 20095.0})
    assert s.touch(path, "call", level, 20.0, late) == late
    assert s.outcome(path, "call", level, late, 30, W.last_min) == "CENSORED"
    assert s.outcome(flat({T0: 20090.0, T0 + 3: 20090.0 * 0.9979}), "call", level, T0, 30, W.last_min) == "HELD"


def test_placebo_is_another_strike_in_the_distance_band():
    strikes = [19500.0, 19700.0, 19800.0, 19900.0, 19950.0]
    picks = {s.placebo(strikes, 19800.0, 20000.0, random.Random(i)) for i in range(50)}
    assert picks <= {19700.0, 19900.0} and 19800.0 not in picks      # 0.5-1.5x of 200 points: 100..300 away


def test_cooldown_keeps_one_event_per_strike_per_30_minutes():
    book = {"expiry": "2026-10-27", "PE": {19700.0: 50, 19800.0: 100, 19900.0: 900, 19950.0: 200}, "CE": {}}
    marks = {T0: book, T0 + 5: book, T0 + 40: book}
    path = flat({m: 19905.0 for m in range(T0, T0 + 60)})
    mark_prices = flat({T0: 19920.0, T0 + 5: 19920.0, T0 + 40: 19920.0})
    skipped = {"no_chain": 0, "not_live": 0, "no_price": 0, "thin_side": 0}
    walls = [e for e in s.session_events("2026-10-27", "NIFTY", marks, path, mark_prices, skipped, W)
             if e["kind"] == "wall"]
    assert [e["minute"] for e in walls] == [T0, T0 + 40] and walls[0]["expiry_day"] is True
    assert skipped["thin_side"] == 3          # no call strikes above spot at any mark


def test_windows_come_from_market_schedule_and_amendment_stops_at_the_index_freeze():
    reg, amd = s.window("2026-10-27", "registered"), s.window("2026-10-27", "amended")
    assert reg.first == amd.first and reg.open_end == amd.open_end
    assert amd.last_min < reg.last_min and amd.last_mark < reg.last_mark   # CAS era: the index is frozen before 15:30
    assert s.phase(amd.last_hour, amd) == "last hour" and s.phase(amd.open_end - 1, amd) == "open hour"
