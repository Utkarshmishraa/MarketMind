"""T-2663 (2 Nov 2026 NTPC 322.5CE): a critical STOP_HIT at the very instant a personal trade opened (09:17:36), "NTPC
closed a 5m bar at 315.55, through the underlying invalidation 320.05", while the premium 7.20 sat far above the stop
4.95. The bar was the previous session's last one: today's first 5m bar had not closed yet. Only a bar that closed at or
after the position opened can break its invalidation; a real close through after the open still is the stop hit.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.personal_config import _bar_closed_since
from trades.storage import TradeRepository
from trades.tests.test_t400_alerts import Up, fill, row

OPEN = datetime(2026, 10, 8, 10, 2, 36, tzinfo=IST)   # Thursday, in session; the 15m bar 10:00-10:15 is still open


class BarUp(Up):
    """The engine's indicators with the closed bar's open time (``bar_at``) when set."""

    def __init__(self):
        super().__init__()
        self.clock = OPEN
        self.bar_at: dict = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/indicators/"):
            return httpx.Response(200, json={"as_of": self.clock.isoformat(), "price": {"ltp": self.spot},
                                             "tf": {tf: {"atr14": v, "close": self.bar_close.get(tf),
                                                         **({"bar_at": self.bar_at[tf]} if tf in self.bar_at else {})}
                                                    for tf, v in self.atr.items()}})
        return super().handler(request)


def _env(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = BarUp()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler)), up


def _poll(tracker, up, at):
    up.clock = at
    asyncio.run(tracker.sync_once(at, price_alerts=True))


def _hits(up):
    return [e for e in up.inbox if e["event_type"] == "STOP_HIT"]


def _open(up, ltp=121.5):
    # premium 121.5 far above the rule stop 96; the last CLOSED 15m bar (09:45-10:00, before the entry) closed at
    # 24,930, through the invalidation 24,940, and the spot has since recovered to 25,000
    up.rows = [row(65, ltp)]
    up.fills = [fill("BUY", 120.0, OPEN, "b1")]
    up.spot, up.bar_close = 25000.0, {"15m": 24930.0}


def test_a_bar_that_closed_before_the_open_never_raises_stop_hit(tmp_path):
    tracker, up = _env(tmp_path)
    _open(up)
    _poll(tracker, up, OPEN)
    up.rows = [row(65, 122.0)]
    _poll(tracker, up, OPEN + timedelta(minutes=1))       # first ticks above the stop, no bar closed since the open
    assert _hits(up) == []                                # old: STOP_HIT at the open instant on the 09:45 bar


def test_with_the_bar_time_an_old_bar_never_breaks_a_new_position_however_late(tmp_path):
    tracker, up = _env(tmp_path)
    _open(up)
    up.bar_at = {"15m": datetime(2026, 10, 8, 9, 45, tzinfo=IST).isoformat()}   # a lagging engine, still that bar
    _poll(tracker, up, OPEN)
    _poll(tracker, up, OPEN + timedelta(minutes=20))
    assert _hits(up) == []
    up.bar_at = {"15m": datetime(2026, 10, 8, 10, 0, tzinfo=IST).isoformat()}   # the 10:00-10:15 bar, after the open
    up.bar_close = {"15m": 24936.0}
    _poll(tracker, up, OPEN + timedelta(minutes=21))
    hits = _hits(up)
    assert len(hits) == 1 and "closed a 15m bar at 24,936.00, through the rule stop on the underlying 24,940.00" \
        in hits[0]["message"]


def test_a_real_close_through_after_the_open_still_is_the_stop_hit(tmp_path):
    tracker, up = _env(tmp_path)
    _open(up)
    _poll(tracker, up, OPEN)
    up.spot, up.bar_close = 24935.0, {"15m": 24936.0}     # the 10:00-10:15 bar closed through the invalidation
    _poll(tracker, up, datetime(2026, 10, 8, 10, 15, 5, tzinfo=IST))
    assert len(_hits(up)) == 1


def test_bar_closed_since_rule():
    opened = datetime(2026, 11, 2, 9, 17, 36, tzinfo=IST)
    at = lambda h, m: datetime(2026, 11, 2, h, m, tzinfo=IST)
    assert not _bar_closed_since(opened.isoformat(), "5m", None, opened)          # the live case: 09:17:36
    assert not _bar_closed_since(opened.isoformat(), "5m", None, at(9, 19))
    assert _bar_closed_since(opened.isoformat(), "5m", None, at(9, 20))           # 09:15-09:20 closed
    assert not _bar_closed_since(opened, "5m", at(9, 10).isoformat(), at(9, 40))  # previous bars, however late
    assert _bar_closed_since(opened, "5m", at(9, 15).isoformat(), at(9, 20))
    assert not _bar_closed_since(None, "5m", None, at(10, 0))                     # unknown open: fails closed
    assert _bar_closed_since(datetime(2026, 10, 30, 14, 0, tzinfo=timezone.utc), "5m", None, at(9, 16))   # carried
