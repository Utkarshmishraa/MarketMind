"""T-1736 (perf probe 24 Oct 13:32 / 14:02 IST: the Dashboard's /monitor read 531 / 539 ms against its 500 ms budget,
172-175 ms an hour before). Measured on a read-only copy of the live orchestrator database (Sat 24 Oct): a warm build
35-40 ms of which build.finish.held 20-25 ms, a cold one 290-320 ms with held 69-83 ms. Root cause: the held lane
(T-1703) started its read at the whole day before today, so every build decoded the previous session's held cards
(144 on Fri 23 Oct; every one of them a HELD_BACKTEST row since the held-lane change) only to drop them by the
IST-date test. The read now starts at today's IST midnight. Every row here is SIMULATED; no Kite, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.inbox import HELD_BACKTEST, Inbox
from orchestrator.tests.test_monitor_links import DAY, at, contract
from orchestrator.tests.test_t566_inbox_diet import client  # noqa: F401 (fixture)


def test_held_floor_is_todays_ist_midnight_in_both_stored_forms():
    floor = monitor.held_floor(date(2026, 10, 24))
    assert floor == "2026-10-23T18:30:00"
    today_ist = datetime(2026, 10, 24, 0, 5, tzinfo=IST)
    assert today_ist.isoformat() >= floor                                   # event_at, +05:30
    assert today_ist.astimezone(timezone.utc).isoformat() >= floor          # received_at, +00:00
    assert datetime(2026, 10, 23, 15, 3, tzinfo=IST).isoformat() < floor     # yesterday's session: not read
    assert datetime(2026, 10, 23, 18, 29, tzinfo=timezone.utc).isoformat() < floor


def _held(store, event_id: str, when: datetime | None, n: int) -> None:
    store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"IDEA {n} (SIMULATED)",
                       message="SIMULATED held option idea", symbol="X", status=HELD_BACKTEST,
                       event_at=when.isoformat() if when else None,
                       payload={"idea_id": f"hidea{n:03d}", "event_type": "IDEA", "kind": "OPTION", "mode": "ALERT",
                                "side": "BUY", "symbol": "X", "price": 10.0,
                                "contract": contract(f"X26OCT{300 + n}CE", 3000 + n),
                                "detail": {"stop": 8.0, "targets": [11.0, 12.0, 13.0]}})


def test_the_held_lane_reads_no_card_of_the_previous_session(client, monkeypatch):  # noqa: F811
    """Old code (not_before = the day before): the 20 cards of yesterday's session were read and decoded on every
    build. Now only today's (and a late-evening one of yesterday, dropped by the IST-date test) are read."""
    c, store = client
    yesterday = DAY - timedelta(days=1)
    for n in range(20):
        _held(store, f"old{n:03d}", at("09:40", yesterday) + timedelta(minutes=n), n)
    _held(store, "late-evening", datetime.combine(yesterday, datetime.min.time(), IST) + timedelta(hours=23), 50)
    for n in range(3):
        _held(store, f"today{n}", at("09:40") + timedelta(minutes=n), 60 + n)
    selects: list[int] = []
    real = Inbox.select

    def recorded(self, **k):
        out = real(self, **k)
        if list(k.get("statuses") or []) == [HELD_BACKTEST]:
            selects.append(len(out))
        return out
    monkeypatch.setattr(Inbox, "select", recorded)
    body = c.get("/api/orchestrator/monitor", params={"mode": "live"}).json()
    assert selects and all(n == 4 for n in selects), selects            # old code: 24 (all of yesterday too)
    assert sorted(i["event_id"] for i in body["queue"]["held"]) == ["today0", "today1", "today2"]
