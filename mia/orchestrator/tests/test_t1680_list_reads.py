"""T-1680 / T-1681 (perf capture 24 Oct: the Desk's idea list 1.1 s and its inbox read 0.9-2.4 s against 500 ms).

Root causes, measured on a copy of the live database (400 notified ideas, 200 inbox rows of which 144 held cards):
* ideas (T-1680): every idea of an earlier session has no catalogue check, so its contract went to the kept-check memory
  one by one: 400 SQLite connections per read (~130 ms), and the inbox status of each event was read with get_many,
  which decodes every row's payload and history JSON (37-90 ms) to use one column.
* inbox (T-1681): the full card annotation looked up each card's stored idea in a read of EVERY idea of the card's
  session (store.ideas(limit=5000, session=day): 44-100 ms per read, growing with the session), on every Desk poll.

Every idea, row and price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas.router import shared as router_shared
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.inbox import Inbox
from orchestrator.tests import test_t927_ideas_desk_list as t927
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (pytest fixture)
from orchestrator.tests.test_monitor_links import DAY

IDEAS = "/api/orchestrator/ideas"
INBOX = "/api/orchestrator/inbox"


def _count_contract_reads(monkeypatch) -> list[int]:
    """SQLite connections opened by the kept-contract reads (any thread)."""
    opened = [0]
    real = IdeaStore.connect

    @contextmanager
    def counted(self):
        frame = sys._getframe()
        while frame is not None:
            if frame.f_code.co_name in ("last_valid_contract", "last_valid_contracts"):
                opened[0] += 1
                break
            frame = frame.f_back
        with real(self) as conn:
            yield conn
    monkeypatch.setattr(IdeaStore, "connect", counted)
    return opened


def test_t1680_the_idea_list_reads_kept_checks_and_statuses_in_one_read_each(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    notified, _ = t927.seed(db)
    store = IdeaStore(db, "LIVE")
    today = datetime.now(IST).date()   # the list checks contracts against the real session date
    with store.connect() as conn:      # a kept VALID check today for the first ten contracts
        # contracts that never expire on the real clock this test runs on
        conn.execute("UPDATE ideas SET payload_json = json_set(payload_json, '$.contract.expiry', '2099-12-31')")
        for n in range(10):
            conn.execute("INSERT INTO contract_checks VALUES (?,?,?,?,?)",
                         (f"X26OCT{1100 + n}CE", 9000 + n, today.isoformat(), "listed in today's Kite instrument list",
                          datetime.now(IST).replace(hour=9, minute=21).isoformat()))
    store.inbox.accept(event_id="idea0000-e0", source="IDEAS", category="OPTION_IDEA", title="IDEA (SIMULATED)",
                       message="SIMULATED", payload={"idea_id": "idea0000", "event_type": "IDEA"}, symbol="X",
                       event_at=datetime.now(IST).isoformat())

    def no_full_rows(self, event_ids):
        raise AssertionError("the idea list decoded whole inbox rows for their status (old get_many)")
    monkeypatch.setattr(Inbox, "get_many", no_full_rows)
    with TestClient(create_app(replace_settings(db))) as c:
        opened = _count_contract_reads(monkeypatch)
        response = c.get(IDEAS, params={"mode": "live", "limit": 400, "notified_only": "true"})
    assert response.status_code == 200, response.text
    items = {i["idea_id"]: i for i in response.json()["items"]}
    assert len(items) == len(notified) == 400
    # old code: one connection per contract of an earlier session (400 here)
    assert opened[0] == 1, opened[0]
    for n in range(400):
        item = items[f"idea{n:04d}"]
        if n < 10:   # the same answers as the one-by-one reads
            assert item["contract_state"] == "VALID" and item["contract_reason"].startswith("verified 09:21 IST")
        else:
            assert item["contract_state"] == "UNVERIFIED"
    assert items["idea0000"]["approval"]["inbox_status"] == "PENDING_APPROVAL"
    assert items["idea0001"]["approval"]["inbox_status"] is None


def replace_settings(db):
    from dataclasses import replace
    return replace(make_settings(db, insight=False), trade_tracker_url=None)


def test_t1681_the_card_annotation_reads_only_the_ideas_its_cards_name(client, monkeypatch):  # noqa: F811
    c, store = client
    _, pending = seed(store, lapsed=5, pending=6)
    start = datetime.combine(DAY, datetime.min.time(), IST) + timedelta(hours=9, minutes=20)
    with store.connect() as conn:   # the session's other 300 ideas plus the six the pending cards name
        for n in range(306):
            idea_id = f"idea{n + 5:04d}" if n < 6 else f"other{n:04d}"
            payload = {"idea_id": idea_id, "kind": "OPTION", "symbol": "X", "side": "BUY", "family": "STAGED_BREAKOUT",
                       "horizon": "OPTION", "entry": 10.0, "entry_at": (start + timedelta(seconds=n)).isoformat(),
                       "stop": 8.0, "targets": [11.0, 12.0, 13.0], "reasons": ["SIMULATED"],
                       "opened_session": DAY.isoformat(), "status": "ACTIVE"}
            conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                         " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "OPTION", "X", "BUY", "STAGED_BREAKOUT", "OPTION", "ACTIVE", DAY.isoformat(),
                          payload["entry_at"], payload["entry_at"], json.dumps(payload)))
    reads: list[tuple[dict, int]] = []
    real = IdeaStore.ideas

    def recorded(self, *a, **k):
        out = real(self, *a, **k)
        reads.append((k, len(out)))
        return out
    monkeypatch.setattr(IdeaStore, "ideas", recorded)
    response = c.get(INBOX, params={"mode": "live", "limit": 200})
    assert response.status_code == 200, response.text
    rows = {i["event_id"]: i for i in response.json()["items"]}
    session_reads = [(k, n) for k, n in reads if k.get("session")]
    assert session_reads, reads
    # old code: store.ideas(limit=5000, session=day) returned all 306 ideas of the session
    assert all(k.get("idea_ids") for k, _ in session_reads), session_reads
    assert sum(n for _, n in session_reads) == len(pending) == 6
    for event_id in pending:   # the full annotation still ran for every card, with its stored idea found
        row = rows[event_id]
        assert row["risk_gate"]["verdict"] in ("PASS", "BLOCK", "UNAVAILABLE") and row["risk_gate"]["checks"]
        assert not row["risk_gate"].get("gate_error"), row["risk_gate"]


def test_t1703_the_monitor_build_reads_held_cards_from_yesterday_on_only(client, monkeypatch):  # noqa: F811
    """T-1703 (perf capture 24 Oct: /monitor 630 ms; first builds after each restart). Held cards never lapse, and the
    build's held lane read EVERY held row ever stored (639 live, growing each session) with its JSON to keep today's.
    Old code: the held select returned the 30 old rows too. Today's held entry cards are still all in the lane."""
    from orchestrator.inbox import HELD_BACKTEST
    from orchestrator.tests.test_monitor_links import at, contract
    c, store = client
    for n in range(33):
        day = DAY - timedelta(days=1 + n // 3) if n < 30 else DAY
        event_id = f"held{n:03d}"
        store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"IDEA {n} (SIMULATED)",
                           message="SIMULATED held option idea", symbol="X", status=HELD_BACKTEST,
                           event_at=at("09:40", day).isoformat(),
                           payload={"idea_id": f"hidea{n:03d}", "event_type": "IDEA", "kind": "OPTION", "mode": "ALERT",
                                    "side": "BUY", "symbol": "X", "price": 10.0,
                                    "contract": contract(f"X26OCT{300 + n}CE", 3000 + n),
                                    "detail": {"stop": 8.0, "targets": [11.0, 12.0, 13.0]}})
    selects: list[tuple[dict, int]] = []
    real = Inbox.select

    def recorded(self, **k):
        out = real(self, **k)
        selects.append((k, len(out)))
        return out
    monkeypatch.setattr(Inbox, "select", recorded)
    body = c.get("/api/orchestrator/monitor", params={"mode": "live"}).json()
    held_reads = [(k, n) for k, n in selects if list(k.get("statuses") or []) == [HELD_BACKTEST]]
    assert held_reads and all(n <= 6 for _, n in held_reads), held_reads   # today's 3 + yesterday's 3, never all 33
    assert sorted(i["event_id"] for i in body["queue"]["held"]) == ["held030", "held031", "held032"]


def test_t1680_the_same_body_bytes_reuse_their_etag_and_row_index(monkeypatch):
    """The ETag middleware parsed and canonically hashed every 0.8-1 MB list body (20-70 ms) also when the handler
    answered the very bytes it answered before (a reused idea list, an unchanged inbox). Old code: _read_answer ran on
    every read. Same tag, same 304 and the same deltas as before; changed bytes are parsed again."""
    from fastapi import FastAPI

    from orchestrator import http_perf
    rows = [{"id": f"r{n}", "v": n} for n in range(20)]
    app = FastAPI()

    @app.get("/api/list")
    def read():
        return {"items": rows}
    c = TestClient(http_perf.JsonETag(app, versioned={"/api/list": "list"}, deltas={"/api/list": "id"}))
    parses = []
    real = http_perf._read_answer
    monkeypatch.setattr(http_perf, "_read_answer", lambda *a: parses.append(1) or real(*a))
    first = c.get("/api/list")
    again = c.get("/api/list")
    assert again.headers["etag"] == first.headers["etag"] == http_perf.read_etag("list", first.content)
    assert len(parses) == 1
    assert c.get("/api/list", headers={"If-None-Match": first.headers["etag"]}).status_code == 304
    rows[2] = {"id": "r2", "v": -1}
    changed = c.get("/api/list", params={"since": first.headers["x-delta-cursor"]})
    assert len(parses) == 2 and [r["id"] for r in changed.json()["delta"]["changed"]] == ["r2"]


def test_t1680_an_unchanged_live_list_is_reused_until_the_store_changes(tmp_path, monkeypatch):
    """The Desk re-reads this list every 60 s (and on every change event); with no write since, the stored rows, the
    date and the instrument list are the same, so the body is too. Old code rebuilt it each time (~0.2 s live). A write
    by another process on the same file (no change hint) shows at the latest READ_REVALIDATE_SECONDS after the kept
    body was built (perf sweep 30 Oct: inside that window the kept body answers while one background build replaces
    it, test_t1963_kept_lists.py); an announced change is built at once."""
    db = tmp_path / "orchestrator.sqlite3"
    t927.seed(db)
    with TestClient(create_app(replace_settings(db))) as c:
        reads = []
        real = IdeaStore.ideas

        def recorded(self, *a, **k):
            reads.append(k)
            return real(self, *a, **k)
        monkeypatch.setattr(IdeaStore, "ideas", recorded)
        params = {"mode": "live", "limit": 400, "notified_only": "true"}
        first = c.get(IDEAS, params=params)
        again = c.get(IDEAS, params=params)
        assert first.status_code == again.status_code == 200 and again.content == first.content
        assert len(reads) == 1                             # old code: one store read per GET
        assert len(c.get(IDEAS, params={**params, "limit": 5}).json()["items"]) == 5   # another query: its own body
        # another process records an inbox row for an idea's opening event: a new store version
        newest = first.json()["items"][0]
        assert newest["approval"]["inbox_status"] is None
        other = IdeaStore(db, "LIVE")
        other.inbox.accept(event_id=newest["events"][0]["event_id"], source="IDEAS", category="OPTION_IDEA",
                           title="IDEA (SIMULATED)", message="SIMULATED",
                           payload={"idea_id": newest["idea_id"], "event_type": "IDEA"}, symbol="X",
                           event_at=datetime.now(IST).isoformat())
        monkeypatch.setattr(router_shared, "kept_clock", lambda: float("inf"))   # past the window: built while waiting
        fresh = c.get(IDEAS, params=params).json()["items"][0]
        assert fresh["idea_id"] == newest["idea_id"] and fresh["approval"]["inbox_status"] == "PENDING_APPROVAL"
