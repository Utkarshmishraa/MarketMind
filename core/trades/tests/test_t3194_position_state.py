"""T-3194: one state per held position; only a change of state is delivered, every event stays in the position's Events.
The M&M, HEROMOTOCO and BANKNIFTY 58000 CE sequences of 6 Nov. Mocked server and ideas service, fixed clock, SIMULATED prices;
no Kite, no orders. Each sequence fails on the old code (every event was delivered)."""
from __future__ import annotations

from trades import plan_restart, position_state
from trades.stop_read import STOP_PRICE_DOUBT
from trades.tests.test_owner_5nov_plan_restart import stopped
from trades.tests.test_owner_5nov_targets_extend import at_price, env, of  # noqa: F401  (LadderUp fixture)

CFG = {"deeper_r": 0.5}
DAY = "2026-11-06"


def play(events, memory=None):
    """(kind, level) events through the rule: which sounded."""
    out = []
    for kind, level in events:
        sounds, _why, memory = position_state.decide(memory, kind, level, DAY, cfg=CFG)
        out.append(sounds)
    return out


def test_mm_a_restart_then_a_rehit_on_one_level_sounds_once():
    """M&M 3150 CE: hit 136.55, restart 10:31, hit 136.55 at 10:32."""
    assert play([("TRAILING_STOP_HIT", 136.55), (plan_restart.PLAN_RESTARTED, 136.55),
                 ("TRAILING_STOP_HIT", 136.55)]) == [True, False, False]


def test_banknifty_four_hits_at_one_level_and_five_restarts_are_one_alert():
    seq = [("STOP_HIT", 473.2), (plan_restart.PLAN_RESTARTED, 473.2), ("TRAIL_MOVED", 583.7), ("TRAIL_MOVED", 653.85)]
    for _ in range(4):
        seq += [("TRAILING_STOP_HIT", 653.85), (plan_restart.PLAN_RESTARTED, 653.85)]
    sounded = [event for event, s in zip(seq, play(seq)) if s]
    assert sounded == [("STOP_HIT", 473.2), ("TRAILING_STOP_HIT", 653.85)]   # old: all 12 delivered


def test_hero_no_stop_near_after_its_stop_hit():
    assert play([("STOP_HIT", 71.65), (plan_restart.PLAN_RESTARTED, 71.65), ("STOP_NEAR", 71.65)]) == [True, False, False]
    assert play([("STOP_NEAR", 80.0), ("STOP_NEAR", 80.0), ("STOP_HIT", 80.0)]) == [True, False, True]


def test_targets_one_to_six_are_one_alert_and_a_new_session_begins_afresh():
    seq = [(f"TARGET_{n}_HIT", 100.0 + n) for n in range(1, 7)] + [("TARGETS_EXTENDED", None)]
    assert play(seq) == [True] + [False] * 6
    _s, _w, memory = position_state.decide(None, "TARGET_1_HIT", 100, DAY, cfg=CFG)
    assert position_state.decide(memory, "TARGET_2_HIT", 110, "2026-11-09", cfg=CFG)[0] is True
    _s, _w, memory = position_state.decide(None, "STOP_HIT", 100, DAY, cfg=CFG)
    assert position_state.decide(memory, "STOP_HIT", 100, "2026-11-09", cfg=CFG)[0] is True   # a later session


def test_a_new_stop_level_sounds_and_other_kinds_are_untouched():
    assert play([("STOP_HIT", 473.2), ("TRAILING_STOP_HIT", 653.85)]) == [True, True]
    assert play([("PERSONAL_OPENED", None), ("PLAN_EXIT_REACHED", None), ("WATCH_LOST", None), ("PERSONAL_CLOSED", None)]) == [True] * 4


def test_doubt_once_per_level_and_the_opening_note_never():
    assert play([(STOP_PRICE_DOUBT, 900.0), (STOP_PRICE_DOUBT, 900.0), (STOP_PRICE_DOUBT, 950.0)]) == [True, False, True]
    assert position_state.decide(None, STOP_PRICE_DOUBT, 900.0, DAY, quiet=True, cfg=CFG)[0] is False


def test_no_config_delivers_everything(tmp_path):
    assert position_state.decide({"day": DAY, "stops": ["1.00"]}, "STOP_HIT", 1.0, DAY, cfg=None)[0] is True
    assert position_state.decide(None, "TRAIL_MOVED", 1.0, DAY, cfg=None)[0] is True
    bad = tmp_path / "ideas.yaml"
    bad.write_text("exits:\n  position_alerts:\n    deeper_r: 0\n", encoding="utf-8")
    assert position_state.load_config(bad) is None
    assert position_state.load_config() == CFG


def test_state_line_reads_as_a_state():
    pos = {"display_name": "BANKNIFTY NOV 58000 CE", "targets_hit": 6, "unrealised": 7370.0, "realised": 44244.0,
           "events_seen": []}
    assert position_state.state_line(pos) == "BANKNIFTY NOV 58000 CE · RUNNER · +₹7,370 open, ₹44,244 booked · T6 passed"
    assert "ON PLAN" in position_state.state_line({"tradingsymbol": "X", "targets_hit": 0})
    assert "PAST RULE STOP" in position_state.state_line({"tradingsymbol": "X", "events_seen": ["STOP_HIT"]})
    assert "BACK OVER RULE STOP" in position_state.state_line({"tradingsymbol": "X", "plan_restarts": [{}]})
    assert "PRICE NOT BELIEVABLE" in position_state.state_line({"tradingsymbol": "X", "stop_doubt": {"level": 1}})


def test_a_price_through_its_stop_with_no_event_reads_past_the_stop():
    """Committee review 13 Nov 2026 (action 7): account B's NIFTY 25500 CE arrived at 19:30 already under its stop (LTP
    102.60, stop 113.20) with only an opened event, and read ON PLAN (old code: events only)."""
    leg = {"tradingsymbol": "NIFTY25NOV25500CE", "side": "BUY", "ltp": 102.60, "current_stop": 113.20,
           "levels": {"status": "AVAILABLE", "stop": 113.20}, "events_seen": ["PERSONAL_OPENED"]}
    assert position_state.word_of(leg) == "PAST RULE STOP"
    assert position_state.word_of({**leg, "ltp": 120.0}) == "ON PLAN"
    assert position_state.word_of({**leg, "user_plan": {"stop": 100.0}}) == "ON PLAN"   # the owner's own stop is in force
    sold = {**leg, "side": "SELL", "ltp": 113.20, "current_stop": 113.20}
    assert position_state.word_of(sold) == "PAST RULE STOP" and position_state.word_of({**sold, "ltp": 110.0}) == "ON PLAN"
    assert position_state.word_of({**leg, "ltp": None}) == "ON PLAN"                   # no price: no claim


# ── through the Tracker: what was delivered, what stayed in History ──
def delivered(tracker):
    with tracker.repo.connect() as conn:
        return {r[0]: r[1] for r in conn.execute("SELECT type, MIN(delivered) FROM personal_events GROUP BY type")}


def rows(tracker, kind):
    with tracker.repo.connect() as conn:
        return [r[0] for r in conn.execute("SELECT delivered FROM personal_events WHERE type=? ORDER BY at, rowid", (kind,))]


def test_mm_sequence_through_the_tracker_every_event_stays_in_history(env):
    tracker, up = env
    stopped(tracker, up)                                         # T1, the ladder to 120, the stop 120 hit at 10:02
    at_price(tracker, up, 20, 125.0)                             # still held: the plan restarts, the stop stays 120
    view = at_price(tracker, up, 21, 119.0)                      # the same level again, a minute later
    hits = of(view, "TRAILING_STOP_HIT")
    assert len(hits) == 2 and len(of(view, plan_restart.PLAN_RESTARTED)) == 1   # History keeps every event
    kept = rows(tracker, "TRAILING_STOP_HIT")
    assert kept[0] != position_state.FOLDED and kept[1] == position_state.FOLDED   # old: both sent to the alert service
    assert rows(tracker, plan_restart.PLAN_RESTARTED) == [position_state.FOLDED]
    assert all(v == position_state.FOLDED for v in rows(tracker, "TRAIL_MOVED"))


def test_a_real_fall_after_a_folded_rehit_sounds_once_more(env):
    """Never silence on a real stop: 0.5 R (12) past the level 120."""
    tracker, up = env
    stopped(tracker, up)
    at_price(tracker, up, 20, 125.0)
    at_price(tracker, up, 21, 119.0)
    at_price(tracker, up, 22, 110.0)
    assert len(rows(tracker, "TRAILING_STOP_HIT")) == 2          # not 0.5 R yet
    at_price(tracker, up, 23, 107.0)
    kept = rows(tracker, "TRAILING_STOP_HIT")
    assert len(kept) == 3 and kept[-1] != position_state.FOLDED  # old: nothing more after the second hit
    at_price(tracker, up, 24, 90.0)
    assert len(rows(tracker, "TRAILING_STOP_HIT")) == 3          # once


def test_the_view_carries_the_state_line(env):
    tracker, up = env
    view = stopped(tracker, up)
    assert " · PAST RULE STOP" in view["state_line"] and "T1 passed" in view["state_line"]
