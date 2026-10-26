"""T-1319 (live 22 Oct 12:19 and 12:23 IST): two new NIFTY PE positions got a CRITICAL STOP_HIT on open, quoting
"NIFTY 22,750.90 is at or through the underlying invalidation" while NIFTY traded near 22,630. The signal engine had
lost NIFTY 50 ticks at 11:21; its /indicators `as_of` is the response time, so the frozen spot looked fresh.

The Tracker now judges the spot by the price's own tick time (`price.ltp_at`); a frozen spot gives no invalidation
alert, while the premium stop keeps working. SIMULATED rows; no Kite, no orders."""
from __future__ import annotations

from datetime import timedelta

import httpx

from trade_tracker.tests.test_t400_alerts import NOW, Up, env, open_b, poll, row  # noqa: F401  (fixture)


def _engine_with_tick_time(up: Up, tick_at):
    plain = up.handler

    def handler(request):
        response = plain(request)
        if request.url.path.startswith("/indicators/") and response.status_code == 200:
            body = response.json()
            body["price"]["ltp_at"] = tick_at().isoformat() if tick_at() else None
            return httpx.Response(200, json=body)
        return response
    return handler


def test_a_frozen_spot_with_a_fresh_response_time_fires_no_invalidation_stop(env):
    tracker, up = env
    frozen_at = NOW - timedelta(minutes=58)          # ticks stopped long ago; the response still says "now"
    tracker.transport = httpx.MockTransport(_engine_with_tick_time(up, lambda: frozen_at))
    open_b(up, ltp=101.0)
    poll(tracker, up, NOW)
    up.spot = 24935.0                                # through the 24,940 invalidation, but 58 minutes old
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert [e for e in up.inbox if e["event_type"] == "STOP_HIT"] == []
    up.rows = [row(65, 95.5)]                        # the premium stop still fires
    poll(tracker, up, NOW + timedelta(minutes=2))
    hits = [e for e in up.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hits) == 1 and "at or through the MIA rule stop 96.0" in hits[0]["message"]


def test_a_live_tick_time_still_fires_the_invalidation_stop(env):
    tracker, up = env
    tracker.transport = httpx.MockTransport(_engine_with_tick_time(up, lambda: up.clock))
    open_b(up, ltp=101.0)
    poll(tracker, up, NOW)
    up.spot, up.bar_close = 24935.0, {"15m": 24936.0}   # T-2005: broken = a closed bar through the invalidation
    poll(tracker, up, NOW + timedelta(minutes=1))
    hits = [e for e in up.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hits) == 1 and "underlying invalidation 24,940.00" in hits[0]["message"]
