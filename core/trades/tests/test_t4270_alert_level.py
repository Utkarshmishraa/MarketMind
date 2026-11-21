"""T-4270 (live review 20 Nov 2026): 'Last alert Target 1 hit' sat beside a card whose Target was 6% away. A target alert
now carries the level it was hit at, so the row says which target that was; other alerts carry no level.
Fixture rows, fixed times; no Kite."""
from trades import view_lines

AT = "2026-11-19T10:08:00+00:00"


def test_a_target_alert_carries_the_level_it_was_hit_at():
    item = {"events": [{"type": "TARGET_1_HIT", "at": AT, "level": "225.00", "summary": "T1 225.00 reached"}]}
    assert view_lines.latest_alert(item)["level"] == 225.0   # old: no level, the row read as the card's next target


def test_other_alerts_and_target_alerts_without_a_level_carry_none():
    near = {"events": [{"type": "STOP_NEAR", "at": AT, "level": 90, "summary": "near the stop"}]}
    assert "level" not in view_lines.latest_alert(near)
    bare = {"events": [{"type": "TARGET_2_HIT", "at": AT, "summary": "T2 reached"}]}
    assert "level" not in view_lines.latest_alert(bare)
