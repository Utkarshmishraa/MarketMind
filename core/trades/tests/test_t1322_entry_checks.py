"""T-1322 (owner 22 Oct: weak-entry warning): 7 of 15 entries that day failed core's reward:risk check at entry, but the
positions read kept only rupees_to_stop and reward_risk_t1, so the Desk chip and the evening review could not see the
FAIL. The view now carries the stored entry checks. SIMULATED rows; no Kite, no orders."""
from __future__ import annotations

import httpx

from trades.tests.test_t400_alerts import NOW, Up, env, open_b, poll  # noqa: F401  (fixture)

CHECK = {"label": "Reward : risk", "limit": 1.5, "name": "risk_reward", "passed": False, "status": "FAIL",
         "reason": "R:R T1 0.72, T2 1.40, T3 2.13; gate uses T2: 1.40 is below the minimum 1.5", "value": 1.4,
         "unit": "ratio"}


def test_the_positions_view_carries_the_entry_reward_risk_check(env):
    tracker, up = env
    plain = up.handler

    def handler(request):
        response = plain(request)
        if request.url.path == "/api/ideas/levels":
            body = response.json()
            body["risk"]["checks"] = [CHECK]
            return httpx.Response(200, json=body)
        return response
    tracker.transport = httpx.MockTransport(handler)
    open_b(up)
    poll(tracker, up, NOW)
    view = tracker.positions(NOW)["items"][0]
    assert view["risk"]["checks"] == [CHECK]                 # old: the key was dropped
    assert view["risk"]["rupees_to_stop_at_entry"] == 1560.0   # T-2844: rupees_to_stop is risk_now's open risk


def test_a_position_without_stored_checks_gives_an_empty_list(env):
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    assert tracker.positions(NOW)["items"][0]["risk"]["checks"] == []
