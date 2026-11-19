"""T-3856 (found 17 Nov 2026 in session, GET /api/ideas/operations/data-collection): the stream facts and the raw capture
line carried no Kite account, although 9,341 subscribed contracts (above one key's 9,000) meant both keys were in use:
the owner could not see which key runs the live stream and each capture connection. The collector's status names the
account of each capture connection (raw_capture ``connections``); the view dropped it. Now the stream facts carry the
live stream's account and the capture line one row per connection with its account label. Fails on the old code: no
``account`` in the stream facts, no ``connection_rows``. Fixture collector status; fixed clock; no Kite."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import shared.session
from ideas.data_collection import build_view, connection_rows, raw_capture_line, stream_account, stream_facts
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
ENGINE = {"connection": 0, "state": "connected", "planned": None, "subscribed": 3000, "reconnects": 0,
          "detail": "the engine's own connection"}


def conn(number: int, key: str, account: str | None, state: str = "connected", subscribed: int = 3000, detail: str = ""):
    return {"connection": number, "key": key, "account": account, "state": state, "planned": 3000,
            "subscribed": subscribed, "reconnects": 0, "detail": detail}


BOTH_KEYS = [ENGINE, conn(1, "the engine's key", "second"), conn(2, "the engine's key", "second"),
             conn(3, "the second key", "primary", subscribed=341)]
RAW = {"level": "ok", "word": "Capturing", "text": "updates flowing", "checks": [], "day": "2026-11-17",
       "instruments": {"subscribed": 9341, "received": 9341}, "coverage": {}, "connections": BOTH_KEYS}


@pytest.fixture(autouse=True)
def accounts(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def test_data_collection_accounts_the_stream_and_each_connection_say_their_account():
    assert stream_account(RAW) == {"id": "second", "letter": "b", "label": "Account B (main)", "role": "book"}
    rows = raw_capture_line({"raw_capture": RAW})["connection_rows"]
    assert [(r["label"], r["value"]) for r in rows] == [
        ("Live stream", "Account B (main) · connected"), ("Capture connection 1", "Account B (main) · connected"),
        ("Capture connection 2", "Account B (main) · connected"), ("Capture connection 3", "Account A · connected")]
    assert rows[0]["text"] == ("Live stream (the collector engine's own Kite connection): on Account B (main), connected, "
                               "3,000 instruments subscribed.")
    assert rows[3]["text"] == "Capture connection 3: on Account A, connected, 341 instruments subscribed."
    assert all(r["level"] == "info" for r in rows)
    facts = stream_facts({"raw_capture": RAW, "ws": {"state": "connected"}}, None, "2026-11-17")
    assert facts["account"]["label"] == "Account B (main)"


def test_data_collection_accounts_the_view_carries_them():
    now = datetime(2026, 11, 17, 5, 43, tzinfo=timezone.utc)     # 11:13 IST
    view = build_view(now, schedule=shared.session.load(), live={}, record=None, record_error="not read",
                      engine={"raw_capture": RAW, "ws": {"state": "connected"},
                              "ticks_today": {"session": "2026-11-17", "accepted": 10, "rejected": 0}},
                      engine_error=None, night=None)
    assert view["stream"]["account"]["id"] == "second"
    assert [r["account"]["label"] for r in view["raw_capture"]["connection_rows"]] == [
        "Account B (main)", "Account B (main)", "Account B (main)", "Account A"]


def test_data_collection_accounts_an_unnamed_or_closed_connection_is_said_never_guessed():
    # only the other key's connection names an account: the live stream's key is not reported (never "the other one")
    only_other = {**RAW, "connections": [ENGINE, conn(3, "the second key", "primary")]}
    assert stream_account(only_other) is None
    rows = connection_rows(only_other)
    assert rows[0]["value"] == "Account not reported · connected"
    assert "account not reported by the collector" in rows[0]["text"]
    # the collector names the live stream's account itself: that wins
    named = {**RAW, "connections": [{**ENGINE, "account": "primary"}, conn(1, "the engine's key", "second")]}
    assert stream_account(named)["label"] == "Account A"
    # a capture connection that is not open has no account and says why (the collector's words); a broken one is watch
    idle = conn(3, "the second key", None, state="idle", subscribed=0,
                detail="the second Kite key is not logged in: its contracts are not captured")
    down = conn(2, "the engine's key", "second", state="noreconnect", subscribed=0)
    rows = connection_rows({**RAW, "connections": [ENGINE, conn(1, "the engine's key", "second"), down, idle]})
    assert rows[3]["value"] == "No account · not open" and rows[3]["level"] == "info"
    assert rows[3]["text"].endswith("(the second Kite key is not logged in: its contracts are not captured).")
    assert rows[2]["value"] == "Account B (main) · stopped reconnecting" and rows[2]["level"] == "watch"
    assert connection_rows(None) == [] and connection_rows({"connections": None}) == []
    assert stream_facts(None, "collector resting", "2026-11-17") == {"answered": False, "error": "collector resting"}
