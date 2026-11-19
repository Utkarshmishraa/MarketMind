"""T-3854 (17 Nov 2026, both Kite accounts, read-only check): GET /kite/trades/history answered 0 fills while Account B's
journal held 22 that day, and a Console tradebook file of Account B was filed under Account A.

Root cause: both routes asked broker_positions.resolve_account() with no account, which reads the profile on the
primary account's key only (Account A), whoever the fills belong to. Now both take ``?account=`` (a, b or a registered
id; none: the main book's) and resolve THAT account's own identity on its own key; Both is refused (a fill belongs to
one account) and nothing stands in for a named account that is not logged in.

Fails on the old code: the routes take no account, so B's file lands under A and B's history is empty. Mocked Kite
identity (a stand-in for the profile read per account), a temp journal database; no Kite, no network, no orders."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parents[2]  # shared.observability lives at the core root
if str(CORE_ROOT) not in sys.path:
    sys.path.append(str(CORE_ROOT))

from shared.contracts import kite_session  # noqa: E402
from src.controllers import broker_controller  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import tradebook_import  # noqa: E402
from src.services import trade_journal as journal  # noqa: E402
from tests.test_broker_positions import CSV  # noqa: E402

TWO = (kite_session.KiteAccount("primary", "Account A", "tracked"),
       kite_session.KiteAccount("second", "Account B (main)", "book"))
DAY = date(2026, 10, 1)
FILES = {"file": ("tradebook.csv", CSV.encode(), "text/csv")}
RANGE = {"from": "2026-10-01", "to": "2026-10-01"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    asked: list[str] = []

    def headers(account=None):                       # whose key the read is made on (no credential is read)
        return {"Authorization": f"token key-{account or 'primary'}:x"}

    def identity(_client, used, account=None):       # the profile read: each key answers with its own identity
        asked.append(used["Authorization"].split(":")[0].removeprefix("token "))
        return f"hash-of-{account or 'primary'}"
    monkeypatch.setattr(bp, "_headers", headers)
    monkeypatch.setattr(bp, "_account_from_profile", identity)
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app), asked


def test_tradebook_account_an_import_for_the_second_account_is_stored_under_it(client):
    http, asked = client
    done = http.post("/kite/tradebook/import", params={"account": "second"}, files=FILES)
    assert done.status_code == 200 and done.json()["inserted"] == 2 and done.json()["account"] == "second"
    assert asked == ["key-second"]                                              # old code: the primary's key
    assert len(tradebook_import.history(DAY, DAY, "hash-of-second")["fills"]) == 2
    assert tradebook_import.history(DAY, DAY, "hash-of-primary")["fills"] == []    # old code: both rows landed here


def test_tradebook_account_history_reads_the_asked_account_and_names_it(client):
    http, _asked = client
    tradebook_import.import_tradebook(CSV.encode(), "hash-of-second")
    b = http.get("/kite/trades/history", params={**RANGE, "account": "b"}).json()   # the page's letter
    assert b["account"] == "second" and len(b["fills"]) == 2 and len(b["pairs"]) == 1   # old code: 0 fills, 0 pairs
    a = http.get("/kite/trades/history", params={**RANGE, "account": "a"}).json()
    assert a["account"] == "primary" and a["fills"] == []


def test_tradebook_account_none_asked_is_the_main_books(client):
    http, asked = client
    assert http.post("/kite/tradebook/import", files=FILES).json()["account"] == "second"   # the book here is B
    assert asked == ["key-second"]
    assert len(http.get("/kite/trades/history", params=RANGE).json()["fills"]) == 2


def test_tradebook_account_both_or_an_unknown_account_is_refused_before_any_read(client):
    http, asked = client
    assert http.post("/kite/tradebook/import", params={"account": "both"}, files=FILES).status_code == 422
    assert http.get("/kite/trades/history", params={**RANGE, "account": "both"}).status_code == 422
    assert http.get("/kite/trades/history", params={**RANGE, "account": "nobody!"}).status_code == 422
    assert asked == [] and tradebook_import.history(DAY, DAY, "hash-of-second")["fills"] == []


def test_tradebook_account_a_named_account_that_is_not_logged_in_gets_no_stand_in(client, monkeypatch):
    """The stored fills of the one account that has any may be the OTHER account's: never used for a named account."""
    http, _asked = client
    tradebook_import.import_tradebook(CSV.encode(), "hash-of-primary")

    def logged_out(_client, _headers, account=None):
        raise bp.KiteSessionInvalid(bp.SESSION_INVALID)
    monkeypatch.setattr(bp, "_account_from_profile", logged_out)
    refused = http.post("/kite/tradebook/import", params={"account": "second"}, files=FILES)
    assert refused.status_code == 503
    assert len(tradebook_import.history(DAY, DAY, "hash-of-primary")["fills"]) == 2   # nothing was added to A's rows
