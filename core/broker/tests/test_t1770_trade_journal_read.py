"""T-1770 (review MM-04): GET /broker/kite/trade-journal serves the stored fills only (with captured_at); it never calls
Kite or writes SQLite. Root cause: the GET route ran capture() (Kite /user/profile + /trades, order book, INSERTs) on
every read. Capture now runs from the trade_journal loop (woken at once by a position change) and an explicit POST.
Fabricated credentials and fake Kite bodies only; temp SQLite."""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import broker_controller
from src.services import trade_journal as journal
from tests.test_g1_kite_account_loops import auth, creds  # noqa: F401  (fixture)


@pytest.fixture
def server(monkeypatch, tmp_path, creds):  # noqa: F811
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(journal, "_snapshots", {})
    monkeypatch.setattr(journal, "_FAILURES", auth.FailureMemory())
    monkeypatch.setattr(journal, "_last", {"account": None, "captured_at": None, "status": None, "error_class": None})
    hits: list[str] = []
    fill = {"trade_id": "t1", "order_id": "o1", "quantity": 65, "average_price": 100, "transaction_type": "BUY",
            "tradingsymbol": "NIFTYCE", "exchange": "NFO", "product": "MIS",
            "fill_timestamp": journal.datetime.now(journal.ZoneInfo("Asia/Kolkata")).isoformat()}

    def respond(request):
        hits.append(request.url.path)
        data = {"user_id": "FAKE01"} if request.url.path == "/user/profile" else [fill] if request.url.path == "/trades" else []
        return httpx.Response(200, json={"status": "success", "data": data})
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app), hits


def test_a_read_before_any_capture_is_no_data_yet_and_calls_nothing(server):
    client, hits = server
    body = client.get("/broker/kite/trade-journal").json()
    assert body["status"] == "NOT_CAPTURED_YET" and body["items"] == [] and body["captured_at"] is None
    assert hits == []


def test_reads_serve_the_stored_fills_with_their_capture_time_and_never_call_kite(server, monkeypatch):
    client, hits = server
    captured = client.post("/broker/kite/trade-journal/capture").json()
    assert captured["status"] == "AVAILABLE" and len(captured["items"]) == 1
    calls = len(hits)
    writes: list[str] = []
    real = journal.connection

    def watched():
        conn = real()
        conn.set_trace_callback(lambda sql: writes.append(sql) if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")) else None)
        return conn
    monkeypatch.setattr(journal, "connection", watched)
    for _ in range(3):
        body = client.get("/broker/kite/trade-journal").json()
        assert body["status"] == "AVAILABLE" and [f["trade_id"] for f in body["items"]] == ["t1"]
        assert body["captured_at"] == captured["captured_at"] and "_account" not in body
    assert len(hits) == calls, "a read called Kite"
    assert writes == [], "a read wrote SQLite"


def test_a_position_change_wakes_the_capture_loop_at_once(server, monkeypatch):
    _, hits = server
    monkeypatch.setattr(journal, "_wake", journal.threading.Event())
    monkeypatch.setattr(journal, "_changed_until", 0.0)   # restored after the test (mark_changed sets it)
    monkeypatch.setattr(journal, "plan", lambda now, final_done: (False, 1800.0))   # a quiet spell: no capture due
    assert journal.run_once("done") == (1800.0, "done") and hits == []
    journal.mark_changed()
    assert journal._wake.is_set()
    wait, _ = journal.run_once("done")
    assert "/trades" in hits and wait <= 1.0           # captured now, and again at the short change cadence
    assert journal.stored()["status"] == "AVAILABLE"
