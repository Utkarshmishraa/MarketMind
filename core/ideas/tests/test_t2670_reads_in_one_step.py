"""T-2670 / T-2671 / T-2672 / T-2673 / T-2654 (watchdog perf capture 2-4 Nov, in session: /inbox 0.6-1.2 s, the case
file /inbox/{event_id} up to 3.3 s with ``a-row-card_facts`` 3.1 s, /alerts/history 0.55-1.3 s, /desk/watch up to 3.1 s,
/nifty-context 0.5-0.7 s).

Root cause, the same as T-2300's: CPython's sqlite3 takes the GIL back after every ``sqlite3_step`` (one per row), so
while another thread of the ideas process runs Python each row waits up to the 5 ms switch interval. The reads behind
these routes still fetched one row per step. Measured on the 4 Nov after-close copy with ONE busy thread beside the
read (median, before -> after): a symbol's ~320 stored daily bars (card facts, the watch's previous-session context)
116 -> 40 ms each; the day's ~400 alerts plus the history mirror read and sync 1.9 s -> 0.23 s; a day's 735 NIFTY
contexts (the watch's first read of a day) 620 -> 48 ms; the day's idea links / side caps / ideas by id (every list
read's annotation) 74 -> 43, 150 -> 49, 388 -> 67 ms. Every one of these reads now asks SQLite for ONE row (a JSON
array of the rows, ideas.sqlite_rows.rows_at_once), and the history sync no longer re-inserts the alerts it already
holds (one INSERT step each).

Counted here, no timing: how many rows the reads pull from SQLite (a counting connection factory), and that each answer
equals the plain one-row-per-step read of the same fixture."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.alert_history import AlertHistory
from ideas.alerts import service
from ideas.alerts.model import Fact
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository

AT = datetime(2026, 11, 3, 4, 0, tzinfo=timezone.utc)   # Tuesday 09:30 IST
DAY = "2026-11-03"


class _CountingCursor:
    def __init__(self, cursor: sqlite3.Cursor, tally: dict) -> None:
        self._cursor, self._tally = cursor, tally

    def fetchone(self):
        row = self._cursor.fetchone()
        self._tally["rows"] += row is not None
        return row

    def fetchall(self):
        rows = self._cursor.fetchall()
        self._tally["rows"] += len(rows)
        return rows

    def __iter__(self):
        for row in self._cursor:
            self._tally["rows"] += 1
            yield row

    def __getattr__(self, name):
        return getattr(self._cursor, name)


@pytest.fixture
def counted(monkeypatch):
    tally = {"rows": 0, "inserts": 0}

    class Counting(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if str(sql).lstrip().upper().startswith("INSERT"):
                tally["inserts"] += 1
            return _CountingCursor(super().execute(sql, *args, **kwargs), tally)

    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{"factory": Counting, **k}))

    def reset():
        tally.update(rows=0, inserts=0)
        return tally
    tally["reset"] = reset
    return tally


def _plain(path, sql, params=()):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _store(tmp_path) -> IdeaStore:
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    return store


def test_daily_bars_come_in_one_step_and_equal_the_plain_read(tmp_path, counted):
    store = _store(tmp_path)
    start = date(2025, 8, 1)
    bars = [Bar(datetime.combine(start + timedelta(days=n), datetime.min.time(), IST), 100 + n * 0.1, 101 + n * 0.2,
                99.5 + n / 3, (0.1 + 0.2) * (n + 1), 1e6 + n) for n in range(300)]
    store.upsert_daily_bars("NIFTY_50", bars)
    store.upsert_daily_bars("OTHER", bars[:5])
    counted["reset"]()
    got = store.daily_bars("NIFTY_50")
    assert counted["rows"] <= 4, counted["rows"]   # old: 300 rows, one step each
    plain = _plain(store.database_path, "SELECT * FROM idea_daily_bars WHERE symbol=? ORDER BY session", ("NIFTY_50",))
    assert got == [Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"],
                       r["high"], r["low"], r["close"], r["volume"]) for r in plain]
    assert got[2].close == (0.1 + 0.2) * 3 and store.daily_bars("NONE") == []


def test_nifty_contexts_come_in_one_step(tmp_path, counted):
    repo = Repository(tmp_path / "orchestrator.sqlite3")
    repo.initialize()
    for n in range(120):
        at = (AT + timedelta(minutes=n)).isoformat()
        repo.save_nifty_context({"as_of": at, "close": 25000 + n * 0.05, "n": n})
    repo.save_nifty_context({"as_of": (AT - timedelta(days=1)).isoformat(), "n": -1})
    counted["reset"]()
    day = repo.nifty_contexts_for_date(DAY)
    recent = repo.recent_nifty_contexts(12)
    latest = repo.latest_nifty_context()
    assert counted["rows"] <= 8, counted["rows"]   # old: 120 + 12 + 1 rows
    assert [c["n"] for c in day] == list(range(120))   # oldest first, the previous day left out
    assert [c["n"] for c in recent] == list(range(119, 107, -1)) and latest["n"] == 119
    assert day[3]["close"] == 25000 + 3 * 0.05


def _alerts(store: IdeaStore, n: int) -> None:
    with store.connect() as conn:
        for k in range(n):
            fact = Fact(kind="QUOTE_STALE", subject=f"pos:p{k}", severity="action" if k % 2 else "info",
                        producer="desk-derived", producer_ref=f"ref-{k}", at=AT + timedelta(seconds=k),
                        data_as_of=AT, title=f"quote {k} is stale", category="POSITION", position_id=f"p{k}")
            service.report_in(conn, fact, now=AT + timedelta(seconds=k))


def test_the_alert_service_read_comes_in_one_step_and_keeps_order_and_view(tmp_path, counted):
    store = _store(tmp_path)
    _alerts(store, 40)
    now = AT + timedelta(minutes=5)
    with store.connect() as conn:
        plain = [service.view(r, now) for r in _plain(
            store.database_path, f"SELECT {','.join(service.COLUMNS)} FROM alerts WHERE session=?"
                                 " ORDER BY fired_at DESC, alert_id LIMIT 5000", (DAY,))]
        counted["reset"]()
        got = service.read(conn, open_only=False, day=DAY, limit=5000, now=now)
        assert counted["rows"] <= 4, counted["rows"]   # old: 40 rows
        assert got == plain and len(got) == 40
        assert service.read(conn, open_only=False, day=DAY, limit=3, now=now) == plain[:3]


def test_alert_history_reads_and_sync_skip_rows_it_holds(tmp_path, counted):
    store = _store(tmp_path)
    _alerts(store, 30)
    from ideas.alert_history import default_source
    hist = AlertHistory(Repository(store.database_path), default_source(store))
    first = hist.day(DAY)
    assert first["count"] == 30
    counted["reset"]()
    again = hist.day(DAY)   # no change bus: this read syncs the whole day again
    assert counted["inserts"] == 0, counted["inserts"]   # old: one INSERT OR IGNORE step per alert (30)
    assert counted["rows"] <= 20, counted["rows"]        # old: 30 alerts + 30 history rows + their marks
    assert again["items"] == first["items"]
    plain = _plain(store.database_path, "SELECT event_id, session, event_at, recorded_at, tier, event_type, category, "
                                        "status, symbol, tradingsymbol, name, position_id, idea_id, summary FROM "
                                        "alert_history WHERE session=? ORDER BY event_at DESC, event_id DESC", (DAY,))
    marks = ("shown", "collapsed", "capped", "acked", "snoozed")
    assert [{k: v for k, v in r.items() if k not in marks} for r in again["items"]] == plain
    # a new firing is recorded once; the marks still land on their rows
    fresh = Fact(kind="QUOTE_STALE", subject="pos:new", severity="critical", producer="desk-derived",
                        producer_ref="ref-new", at=AT + timedelta(minutes=2), data_as_of=AT, title="new",
                        category="POSITION", position_id="pn")
    with store.connect() as conn:
        service.report_in(conn, fresh, now=AT + timedelta(minutes=2))
    hist.mark([{"event_id": "ref-3", "state": "SHOWN"}, {"event_id": "ref-3", "state": "CAPPED"}])
    counted["reset"]()
    after = hist.day(DAY)
    assert counted["inserts"] == 1 and after["count"] == 31 and after["items"][0]["event_id"] == "ref-new"
    row = next(r for r in after["items"] if r["event_id"] == "ref-3")
    assert row["shown"] and row["capped"] and not row["acked"] and after["by_state"]["shown"] == 1


def test_links_side_caps_and_ideas_by_id_come_in_one_step(tmp_path, counted):
    store = _store(tmp_path)
    conn = sqlite3.connect(store.database_path)
    ids = [f"idea-{n:03d}" for n in range(30)]
    for n, idea_id in enumerate(ids):
        at = f"2026-11-03T{4 + n // 60:02d}:{n % 60:02d}:00+00:00"
        conn.execute("INSERT INTO ideas (idea_id, mode, symbol, status, opened_session, entry_at, updated_at,"
                     " payload_json) VALUES (?,?,?,?,?,?,?,?)",
                     (idea_id, "LIVE", "RELIANCE", "OPEN", DAY, at, at,
                      json.dumps({"idea_id": idea_id, "symbol": "RELIANCE", "family": "F"})))
        for k in range(3):
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                         " VALUES (?,?,?,?,?,?,?,?)", (f"{idea_id}:{k}", idea_id, "LIVE", "IDEA" if k == 0 else "UPDATE",
                                                       at, (0.1 + 0.2) * (k + 1), "{}", "m"))
        conn.execute("INSERT INTO idea_side_cap (idea_id, mode, session, direction, capped, counted, open_same_side,"
                     " max_open_same_side, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (idea_id, "LIVE", DAY, 1 if n % 2 else -1, n % 3 == 0, 1, n % 4, 3, at))
        conn.execute("INSERT INTO idea_position_links (link_id, idea_id, inbox_event_id, category, segment, session,"
                     " state, approved_at, updated_at, history_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (f"l{n:03d}", idea_id, f"e{n:03d}", "IDEA", "FNO", DAY, "WAITING_ENTRY",
                      at if n % 5 else None, at, json.dumps([{"to": "WAITING_ENTRY", "at": at}])))
    conn.commit()
    conn.close()
    plain_links = [IdeaStore._link(r) for r in _plain(store.database_path,
                                                       "SELECT * FROM idea_position_links ORDER BY approved_at, link_id")]
    counted["reset"]()
    links = store.links()
    assert counted["rows"] <= 6, counted["rows"]   # old: 30 rows
    assert links == plain_links and store.links(idea_ids=ids[:2]) == [l for l in plain_links if l["idea_id"] in ids[:2]]
    counted["reset"]()
    caps = store.side_cap_now(ids)
    assert counted["rows"] <= 4 and len(caps) == 30, counted["rows"]
    counted["reset"]()
    found = store.ideas_by_id(ids)
    assert counted["rows"] <= 6, counted["rows"]   # old: 30 ideas + 90 events
    assert [e["event_id"] for e in found["idea-004"]["events"]] == ["idea-004:0", "idea-004:1", "idea-004:2"]
    assert found["idea-004"]["events"][2]["price"] == (0.1 + 0.2) * 3 and set(found) == set(ids)
