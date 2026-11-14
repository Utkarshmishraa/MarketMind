"""T-3382 (board review 12 Nov 2026, live 9-12 Nov: BANKNIFTY JAN 60000 PE 852.00 under its stop 1,441.55, about 41% past
it, read a static "At stop" / "is at or through the stop" for 3 sessions, and the stop alert came on the hit day only).

A leg held through its stop now carries the live distance past the stop (points and % of the stop) in its verdict, and
the Tracker (the trades monitor owns the stop alerts) raises the stop alert again once per later session while the leg
stays through, escalated with the session count ("2nd session past it", "3rd session ..."). Mocked server and ideas
service, fixed clock (Thu 8 Oct 2026 in session, then Fri 9 and Mon 12 Oct), SIMULATED prices; no Kite, no orders.
Fails on the old code: no distance in the headline and no stop alert after the hit session."""
from __future__ import annotations

from datetime import datetime, timedelta

from trades import position_state
from trades.personal_rules import verdict_for
from trades.tests.test_t400_alerts import IST, NOW, env, fill, poll, row  # noqa: F401  (env fixture) entry 120, stop 96

FRI = datetime(2026, 10, 9, 10, 0, tzinfo=IST)
MON = datetime(2026, 10, 12, 10, 0, tzinfo=IST)


def at(tracker, up, when, ltp):
    up.rows = [row(65, ltp)]
    poll(tracker, up, when)
    return tracker.positions(when)["items"][0]


def stop_rows(tracker):
    """The stop hit and its session reminders (the T-3194 one 'deeper' alert of the hit session is left out)."""
    with tracker.repo.connect() as conn:
        return [(r[0], r[1]) for r in conn.execute(
            "SELECT payload, delivered FROM personal_events WHERE type='STOP_HIT' ORDER BY at, rowid")
            if '"deeper": true' not in r[0]]


def held_through_the_stop(tracker, up):
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1")]
    at(tracker, up, NOW, 121.5)
    return at(tracker, up, NOW + timedelta(minutes=5), 60.0)        # through the stop 96 on Thursday


def test_the_verdict_says_how_far_past_the_stop_the_price_is():
    leg = {"avg_price": 1500.0, "anchor_entry": 1500.0, "quantity": 30, "lots": 1, "ltp": 852.0,
           "levels": {"stop": 1441.55, "targets": [1600.0]}}
    out = verdict_for(leg)
    assert out["reason"] == "STOP" and out["past"] == {"points": 589.55, "pct": 40.9}
    assert out["headline"] == "Exit — LTP 852.00 is 589.55 (40.9%) past the stop 1,441.55"   # old: "is at or through"
    assert verdict_for({**leg, "ltp": 1441.55})["headline"] == "Exit — LTP 1,441.55 is at the stop 1,441.55"


def test_distance_and_breach_start_are_side_generic_and_survive_re_hits():
    assert position_state.distance_past(852.0, 1441.55, "BUY") == {"points": 589.55, "pct": 40.9}
    assert position_state.distance_past(110.0, 100.0, "SELL") == {"points": 10.0, "pct": 10.0}
    assert position_state.distance_past(120.0, 100.0, "BUY") is None                      # safe side: no claim
    events = [{"type": "STOP_HIT", "at": "2026-10-08T04:35:00+00:00"},
              {"type": "STOP_HIT", "at": "2026-10-09T04:30:00+00:00"}]                   # a session reminder
    assert position_state.breach_since(events)["at"] == "2026-10-08T04:35:00+00:00"
    moved = [*events, {"type": "PLAN_RESTARTED", "at": "2026-10-09T05:00:00+00:00"}]
    assert position_state.breach_since(moved) is None                                     # a new plan: a new count


def test_the_stop_alert_escalates_every_session_the_leg_stays_through(env):
    tracker, up = env
    held_through_the_stop(tracker, up)
    first = stop_rows(tracker)
    assert len(first) == 1 and first[0][1] != position_state.FOLDED
    at(tracker, up, NOW + timedelta(minutes=30), 58.0)                # same session: no repeat
    assert len(stop_rows(tracker)) == 1

    fri = at(tracker, up, FRI, 58.0)
    rows = stop_rows(tracker)
    assert len(rows) == 2 and rows[1][1] != position_state.FOLDED     # old: nothing after the hit session
    assert '"session": 2' in rows[1][0] and "2nd session past it (hit Thu 10:05)" in rows[1][0]
    assert "38.00 (39.6%) past the stop 96.00" in rows[1][0]
    assert fri["verdict"]["past"]["session"] == 2 and "2nd session past it" in fri["verdict"]["headline"]
    at(tracker, up, FRI + timedelta(minutes=20), 50.0)                # once per session (already past the deeper level)
    assert len(stop_rows(tracker)) == 2

    mon = at(tracker, up, MON, 57.0)
    rows = stop_rows(tracker)
    assert len(rows) == 3 and rows[2][1] != position_state.FOLDED and '"session": 3' in rows[2][0]
    assert mon["verdict"]["headline"] == ("Exit — LTP 57.00 is 39.00 (40.6%) past the stop 96.00 · "
                                          "3rd session past it (hit Thu 10:05)")


def test_a_leg_back_over_its_stop_gets_no_reminder(env):
    tracker, up = env
    held_through_the_stop(tracker, up)
    at(tracker, up, FRI, 100.0)
    assert len(stop_rows(tracker)) == 1
