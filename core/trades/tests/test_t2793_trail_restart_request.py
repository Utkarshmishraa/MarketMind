"""T-2793: the Tracker tells the trail rule which targets its last answer covered (``targets_answered``), so a target
reached since restarts the trail from that target as the idea engine does (ideas levels.trailing_step), and it keeps a
restarted trail base although the stop did not move. Mocked ideas service, fixed clock, SIMULATED positions."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx

from trades.tests.test_t2844_open_alerts import TrailUp, moves, trail_env  # noqa: F401  (fixture)
from trades.tests.test_t400_alerts import NOW, fill, poll, row


class RestartUp(TrailUp):
    """The stand-in answers one restart (no move, a new trail base 150) for the call that first sees T1."""

    def handler(self, request: httpx.Request) -> httpx.Response:
        response = super().handler(request)
        if request.url.path != "/api/ideas/levels":
            return response
        state = (json.loads(request.content).get("trail_state") or {})
        body = json.loads(response.content)
        if state and int(state.get("targets_hit") or 0) > int(state.get("targets_answered") or 0):
            body["trailing"].update(moved=False, trailing_stop=state.get("stop") or 96.0, trail_restarted_at_target=1)
            body["trailing"]["state"].update(trail_level=150.0, stop=state.get("stop") or 96.0)
        return httpx.Response(200, json=body)


def test_the_tracker_says_the_targets_answered_and_keeps_a_restarted_trail_base(trail_env):  # noqa: F811
    tracker, _ = trail_env
    up = RestartUp()
    tracker.transport = httpx.MockTransport(up.handler)
    up.rows = [row(65, 121.5)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1")]
    for minute, ltp in ((0, 121.5), (1, 151.0)):
        up.rows = [row(65, ltp)]
        poll(tracker, up, NOW + timedelta(minutes=minute))
    first_t1 = [c for c in up.trail_calls if int(c.get("targets_hit") or 0) == 1]
    assert first_t1 and first_t1[0]["targets_answered"] == 0             # old: no targets_answered sent
    with tracker.repo.connect() as conn:
        pos = json.loads(conn.execute("SELECT payload FROM personal_positions").fetchone()["payload"])
    assert moves(tracker) == []                                             # the restart moved no stop
    assert (pos.get("trail_state") or {}).get("trail_level") == 150.0    # old: the base was dropped
