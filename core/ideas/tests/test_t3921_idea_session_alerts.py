"""T-3921 (17 Nov 2026, Ideas 1280 Buy MIDCPNIFTY NOV 14375 CE: alerts at 10:21 and 10:23, yet "This idea's alerts" said
"No alerts on this idea yet"). Root cause: ideas/idea_detail.py idea_alerts read only the monitor build's OPEN alerts,
so an idea whose alerts had closed showed none. Now the case reads the idea's alerts of the session from the alert
history (alert_history.with_idea_alerts), newest first, each with its time and state word. Fixed clock, fake rows."""
from __future__ import annotations

import asyncio
from datetime import date

from ideas import alert_history, idea_detail

ROWS = [   # the history's day, newest first (AlertHistory.day)
    {"event_id": "e2", "event_at": "2026-11-17T04:53:00+00:00", "tier": "action", "status": "RESOLVED",
     "summary": "Ready again · MIDCPNIFTY NOV 14375 CE", "idea_id": "1280"},
    {"event_id": "x1", "event_at": "2026-11-17T04:52:00+00:00", "tier": "info", "status": "FIRING",
     "summary": "Another idea", "idea_id": "99"},
    {"event_id": "e1", "event_at": "2026-11-17T04:51:00+00:00", "tier": "action", "status": "ACKED",
     "summary": "Ready · MIDCPNIFTY NOV 14375 CE", "idea_id": "1280"},
]


class FakeHistory:
    def __init__(self, fail=False):
        self.days, self.fail = [], fail

    def day(self, day, sync=True, steps=None):
        self.days.append((day, sync))
        if self.fail:
            raise RuntimeError("db locked")
        return {"date": day, "items": [dict(r) for r in ROWS]}


def _item(**extra):
    return {"event_id": "ev-1280", "payload": {"idea_id": "1280", "side": "BUY"}, **extra}


def _read(history):
    async def detail(event_id):
        return _item()
    reader = alert_history.with_idea_alerts(detail, lambda: history, today=lambda: date(2026, 11, 17))
    return asyncio.run(reader("ev-1280"))


def test_an_idea_whose_alerts_closed_lists_them_from_the_history_newest_first():
    full = _read(hist := FakeHistory())
    assert hist.days == [("2026-11-17", True)]
    assert [r["event_id"] for r in full["session_alerts"]] == ["e2", "e1"]   # the idea's own rows only
    # no OPEN alert in the monitor build: the old card said "No alerts on this idea yet"
    items = idea_detail.events_card(full, [])["items"]
    assert [i["at"] for i in items] == ["2026-11-17T04:53:00+00:00", "2026-11-17T04:51:00+00:00"]
    assert items[0]["text"].startswith("Ready again") and items[0]["text"].endswith("· closed")
    assert items[1]["text"].endswith("· seen") and items[0]["tier"] == "action"


def test_an_idea_with_no_alerts_today_really_has_none():
    async def detail(event_id):
        return {"event_id": "ev-7", "payload": {"idea_id": "7"}}
    full = asyncio.run(alert_history.with_idea_alerts(detail, lambda: FakeHistory(),
                                                      today=lambda: date(2026, 11, 17))("ev-7"))
    assert full["session_alerts"] == [] and idea_detail.events_card(full, [])["items"] == []


def test_an_unreadable_history_keeps_the_open_alerts_never_a_false_none():
    full = _read(FakeHistory(fail=True))
    assert "session_alerts" not in full
    open_alert = {"fired_at": "2026-11-17T04:53:00+00:00", "severity": "action", "title": "Ready again",
                  "state": "FIRING"}
    items = idea_detail.events_card(full, [open_alert])["items"]
    assert [i["text"] for i in items] == ["Ready again · open"]


def test_no_history_yet_or_no_idea_id_returns_the_record_unchanged():
    async def detail(event_id):
        return {"event_id": event_id, "payload": {}}
    assert asyncio.run(alert_history.with_idea_alerts(detail, lambda: FakeHistory())("ev")) == {"event_id": "ev",
                                                                                               "payload": {}}
    async def detail2(event_id):
        return _item()
    assert "session_alerts" not in asyncio.run(alert_history.with_idea_alerts(detail2, lambda: None)("ev-1280"))
