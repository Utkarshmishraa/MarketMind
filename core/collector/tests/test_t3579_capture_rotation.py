"""T-3579: a share of the capture slots rotates, one window per session day, through the contracts the plan cannot
hold; classes 1-3 (positions, evaluated contracts, near the money) stay pinned. Old behaviour these tests fail on: the
planner cut the ranked list at the slots, so the same contracts beyond it were never captured on any day, and the
coverage record had no rotation facts. Fixed data and clocks; no Kite."""
from __future__ import annotations

from datetime import timedelta

from collector import instruments as ins
from collector.capture_pool import RawCapture, read_rotation, write_rotation
from collector.tests.test_t3531_capture_priority import DAY, RULES, SPOT, VALUE, _engine, master  # noqa: F401

SLOTS = 3 * 3000


def _ranked(master):
    uni = ins.intended_universe(master, DAY, ("SENSEX", "BANKEX"))
    by_sym = {i.tradingsymbol: i for i in uni}
    positions = {by_sym["S2902027-01-261200PE"].token}
    evaluating = ins.resolve_ids(uni, ["NFO:S1002026-12-29900PE"])
    return uni, ins.tiers(uni, set(), RULES, SPOT, VALUE, positions, evaluating)


def _flat(order):
    return [i.token for t in (*ins.TIERS, ins.ROTATION) for i in order.get(t, ())]


def test_nothing_rotates_when_the_plan_holds_everything_or_the_share_is_zero(master):
    _uni, ranked = _ranked(master)
    total = sum(len(v) for v in ranked.values())
    order, facts, _ = ins.rotate(ranked, total, 0.1, {}, DAY)
    assert facts["slots"] == 0 and not order[ins.ROTATION] and len(_flat(order)) == total
    order, facts, _ = ins.rotate(ranked, SLOTS, 0.0, {}, DAY)
    assert facts["slots"] == 0 and _flat(order) == _flat(ranked)[:SLOTS]


def test_pinned_classes_keep_every_slot_and_the_window_moves_each_day(master):
    _uni, ranked = _ranked(master)
    pinned = {i.token for t in ins.PINNED_TIERS for i in ranked[t]}
    old_plan = _flat(ranked)[:SLOTS]
    order, facts, ledger = ins.rotate(ranked, SLOTS, 0.1, {}, DAY)
    flat = _flat(order)
    assert len(flat) == SLOTS and len(set(flat)) == SLOTS and pinned <= set(flat)
    window = {i.token for i in order[ins.ROTATION]}
    assert facts["slots"] == facts["today"] == len(window) == 900
    assert window == set(old_plan[SLOTS - 900:])            # day one: the slots' own contracts (none dropped yet)
    assert facts["pool"] == sum(len(v) for v in ranked.values()) - (SLOTS - 900)
    assert facts["cycle_sessions"] == -(-facts["pool"] // 900)
    # the next session day: never-rotated contracts first, so no contract repeats until the remainder is used up
    nxt, facts2, ledger2 = ins.rotate(ranked, SLOTS, 0.1, ledger, DAY + timedelta(days=1))
    assert not {i.token for i in nxt[ins.ROTATION]} & set(old_plan)   # then the ones the old cut never captured
    assert facts2["never_rotated"] == facts["never_rotated"] - 900
    assert set(ledger2.values()) == {DAY.isoformat(), (DAY + timedelta(days=1)).isoformat()}


def test_a_restart_in_the_session_plans_the_same_window_and_expired_ids_leave_the_ledger(master):
    _uni, ranked = _ranked(master)
    first, _, ledger = ins.rotate(ranked, SLOTS, 0.1, {"NFO:GONE": "2026-11-01"}, DAY)
    again, _, _ = ins.rotate(ranked, SLOTS, 0.1, ledger, DAY)
    assert _flat(again) == _flat(first) and "NFO:GONE" not in ledger


def test_the_ledger_round_trips_and_coverage_counts_the_window(tmp_path, master):
    uni, ranked = _ranked(master)
    order, facts, ledger = ins.rotate(ranked, SLOTS, 0.1, {}, DAY)
    write_rotation(tmp_path, DAY.isoformat(), ledger)
    assert read_rotation(tmp_path) == ledger
    window = facts["tokens"]
    cov = ins.coverage(uni, set(window[:10]), set(window[:4]), DAY, SLOTS, rotation=facts, full=True)
    rot = cov["rotation"]
    assert (rot["today"], rot["subscribed"], rot["seen"], rot["pool"]) == (900, 10, 4, facts["pool"])
    assert "tokens" not in rot and len(cov["contracts"]["rotated"]) == 900
    assert "rotation" not in ins.coverage(uni, set(), set(), DAY, SLOTS)


def test_the_morning_plan_rotates_and_records_the_window(tmp_path):
    engine = _engine(tmp_path)
    engine.cfg.capture._d["rotation_share"] = 0.5
    raw = RawCapture(tmp_path / "data", extra_connections=1, per_connection=80)
    engine._plan_raw_capture(raw, DAY)
    rot = raw.rotation
    # 84 intended; pinned 64 (1 position leg, 31 NIFTY + 31 SENSEX + 1 AAA near the money): 16 slots rotate through 20
    assert (rot["today"], rot["pool"], rot["slots"]) == (16, 20, 16)
    assert set(rot["tokens"]) <= set(raw.conns[0].tokens) and len(raw.conns[0].tokens) == 80
    assert set(read_rotation(raw.root).values()) == {DAY.isoformat()}
    assert "16 of 20 unplanned contracts rotated in today" in raw.plan_note


def test_rotation_share_is_bounded_in_the_config():
    from collector.config import load_config
    assert 0 <= load_config().capture.rotation_share <= 0.5
