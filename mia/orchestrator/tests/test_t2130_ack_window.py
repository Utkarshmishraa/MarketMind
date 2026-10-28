"""T-2130 (index audit 29 Oct): GET /alerts/acks without keys read ``action='ACK' OR acked_at >= ?`` and so returned
every acknowledgement ever written (ACKs never expire), i.e. the whole table, growing every day. It now reads a window
from the session owner (market_schedule): the last session that has opened and the trading day before it, on the
acked_at index, plus every ack of an alert that is still open however old (T-366: an open alert's acknowledgement never
lapses). The explicit keys lookup stays unbounded by design (T-366). Old code: the Monday ack of a key that names no
open alert is still listed on Thursday, and the read has no index to use."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

import market_schedule
from orchestrator.alert_acks import AlertAcks, ack_window_start
from orchestrator.ideas.persistence_migrations import ensure_persistence_schema
from orchestrator.storage import Repository

IST = market_schedule.IST
CRIT = {"STOP_HIT"}


def ist(day: int, hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 10, day, hh, mm, tzinfo=IST)


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self):
        return self.now.astimezone(timezone.utc)


@pytest.fixture(autouse=True)
def _week_is_verified():
    schedule = market_schedule.load()
    assert all(schedule.is_trading_day(ist(d, 0).date()) is True for d in (22, 23, 26, 27, 28, 29))


def test_window_is_the_last_opened_session_and_the_day_before():
    utc = lambda d: d.astimezone(timezone.utc)
    assert ack_window_start(utc(ist(29, 10))) == utc(ist(28, 0))   # Thursday in session: Wednesday and Thursday
    assert ack_window_start(utc(ist(29, 8))) == utc(ist(27, 0))    # before Thursday's open: Tuesday and Wednesday
    assert ack_window_start(utc(ist(26, 8))) == utc(ist(22, 0))    # Monday before the open: Thursday and Friday
    assert ack_window_start(utc(ist(26, 15))) == utc(ist(23, 0))   # a Friday ack is listed all of Monday


def _open_alert(repo: Repository, alert_id: str) -> None:
    with repo.connect() as c:
        c.execute("INSERT INTO alerts (alert_id, kind, subject, session, severity, state, first_fired_at, fired_at,"
                  " last_seen_at, expires_at, cooldown_s, producer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (alert_id, "STOP_HIT", "pos:1", "2026-10-26", "critical", "FIRING", "2026-10-26T05:00:00+00:00",
                   "2026-10-26T05:00:00+00:00", "2026-10-26T05:00:00+00:00", "2026-12-31T00:00:00+00:00", 0, "TRACKER"))


def test_unkeyed_list_is_bounded_but_open_alert_acks_and_key_lookups_stay(tmp_path):
    repo = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(repo.database_path)
    _open_alert(repo, "alert-open-1")
    clock = Clock(ist(26, 11))
    acks = AlertAcks(repo, clock=clock, critical_events=CRIT)
    acks.ack("monday-old", kind="TARGET_HIT")         # Monday: no open alert behind this key
    acks.ack("alert-open-1", kind="STOP_HIT")         # Monday: the alert is still FIRING / ACKED on Thursday
    clock.now = ist(28, 11)
    acks.ack("wednesday", kind="TARGET_HIT")
    clock.now = ist(29, 10)

    seen: list[str] = []
    with repo.connect() as conn:   # the pool keeps one connection per database per thread (T-565)
        conn.set_trace_callback(seen.append)
    try:
        listed = {a["key"]: a for a in acks.current()["acks"]}
    finally:
        with repo.connect() as conn:
            conn.set_trace_callback(None)
    assert set(listed) == {"wednesday", "alert-open-1"}, listed
    assert listed["alert-open-1"]["acked"] is True and listed["wednesday"]["acked"] is True
    # the explicit keys lookup stays unbounded (T-366)
    assert acks.current(keys=["monday-old"])["acks"][0]["acked"] is True

    window = [s for s in seen if s.startswith("SELECT * FROM alert_acks WHERE acked_at >=")]
    assert len(window) == 1, seen
    conn = sqlite3.connect(repo.database_path)
    try:
        plan = " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + window[0]))
    finally:
        conn.close()
    assert "idx_alert_acks_at" in plan and "SCAN alert_acks" not in plan, plan
