"""T-3313 (owner 12 Nov 2026): the app runs on ANY one Kite key, and a further registered Kite account is tracked apart
(its own login, session file, positions and fills), never taking over market data. Mocked Kite, temp files; no network,
no real credentials (the values below are placeholders)."""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.contracts import kite_session  # noqa: E402
from src.services import broker_positions as bp  # noqa: E402
from src.services import kite_auth_service as kas  # noqa: E402
from src.services import trade_journal as journal  # noqa: E402

TWO = (kite_session.KiteAccount("primary", "Account A", "book"), kite_session.KiteAccount("second", "Account B", "tracked"))


@pytest.fixture
def two_accounts(monkeypatch, tmp_path):
    """Primary .env.local and the second account's own file (SERVER_KITE_ENV_FILE_SECOND), both temp."""
    primary = tmp_path / ".env.local"
    primary.write_text("ZERODHA_API_KEY=keyA\nZERODHA_ACCESS_TOKEN=tokA\nZERODHA_API_SECRET=secA\n", encoding="utf-8")
    second = tmp_path / ".env.second.local"
    monkeypatch.setattr(kite_session, "ACCOUNTS", TWO)
    monkeypatch.setattr(kas, "_ENV_LOCAL", primary)
    monkeypatch.setenv("SERVER_KITE_ENV_FILE_SECOND", str(second))
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "ZERODHA_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    kas._ACCOUNT_CACHES.clear()
    kas._ACCOUNT_VERIFY.clear()
    return primary, second


def test_t3313_one_account_login_url_and_status_are_unchanged(monkeypatch, tmp_path):
    env = tmp_path / ".env.local"
    env.write_text("ZERODHA_API_KEY=keyA\n", encoding="utf-8")
    monkeypatch.setattr(kas, "_ENV_LOCAL", env)
    assert kas.saved_login_url() == "https://kite.zerodha.com/connect/login?api_key=keyA&v=3"
    assert kas.other_accounts() == ()                       # the registry as shipped: one account
    status = kas.get_status()
    assert "account" not in status and "label" not in status   # the primary's status body is as before
    with pytest.raises(kas.UnknownAccount):
        kas.saved_login_url("second")                       # an unregistered id is refused, never guessed


def test_t3313_second_account_login_url_carries_its_id_back(two_accounts):
    _, second = two_accounts
    assert kas.save_app_credentials("keyB", "secB", account="second")["account"] == "second"
    url = kas.saved_login_url("second")
    query = parse_qs(urlsplit(url).query)
    assert query["api_key"] == ["keyB"] and parse_qs(query["redirect_params"][0]) == {"account": ["second"]}
    assert "keyA" not in second.read_text(encoding="utf-8")   # its own file only


def test_t3313_second_account_login_writes_only_its_own_file_and_never_returns_the_token(two_accounts, monkeypatch):
    primary, second = two_accounts
    before = primary.read_text(encoding="utf-8")
    kas.save_app_credentials("keyB", "secB", account="second")
    posted = {}

    def post(url, data, headers, timeout):
        posted.update(data)
        return httpx.Response(200, json={"status": "success", "data": {"access_token": "tokB", "user_id": "ZZ0002",
                                                                         "user_name": "B"}})
    monkeypatch.setattr(kas.httpx, "post", post)
    monkeypatch.setattr(kas, "notify_tracker_login", lambda: True)
    monkeypatch.setattr(kas, "verify_token", lambda account=None: False)
    result = kas.exchange_request_token_with_saved_secret("req-1", account="second")
    assert posted["api_key"] == "keyB" and "access_token" not in result and "tokB" not in str(result)
    assert result["account"] == "second"
    assert "ZERODHA_ACCESS_TOKEN=tokB" in second.read_text(encoding="utf-8")
    assert primary.read_text(encoding="utf-8") == before      # the primary's session is untouched
    assert kas.credentials("second") == ("keyB", "tokB") and kas.credentials() == ("keyA", "tokA")


def test_t3313_second_account_never_reads_the_process_environment(two_accounts, monkeypatch):
    monkeypatch.setenv("ZERODHA_API_KEY", "envKey")
    monkeypatch.setenv("ZERODHA_ACCESS_TOKEN", "envTok")
    assert kas.credentials("second") == ("", "")              # no file yet: not logged in, never the primary's env
    assert kas.get_status("second")["hasApiKey"] is False


def test_t3313_accounts_status_lists_each_account_without_secrets(two_accounts, monkeypatch):
    monkeypatch.setattr(kas, "verify_token", lambda account=None: account is None)
    rows = kas.accounts_status()
    assert [(r["account"], r["label"], r["connected"]) for r in rows] == [("primary", "Account A", True),
                                                                        ("second", "Account B", False)]
    assert "keyA" not in str(rows) and "tokA" not in str(rows)


def test_t3313_disconnect_of_the_second_account_keeps_the_primary(two_accounts):
    primary, second = two_accounts
    kas.save_app_credentials("keyB", "secB", account="second")
    before = primary.read_text(encoding="utf-8")
    kas.disconnect("second")
    assert "keyB" not in second.read_text(encoding="utf-8") and primary.read_text(encoding="utf-8") == before


# ── positions and fills per account ──────────────────────────────────────────────────────────────────────────────

POSITIONS = {"net": [{"tradingsymbol": "SBIN", "exchange": "NSE", "product": "MIS", "quantity": 1,
                      "instrument_token": 779521, "average_price": 800.0, "last_price": 801.0}], "day": []}


def _kite(user: str, seen: list):
    def respond(request):
        seen.append((request.url.path, request.headers.get("Authorization")))
        if request.url.path == "/portfolio/positions":
            return httpx.Response(200, json={"status": "success", "data": POSITIONS})
        if request.url.path == "/user/profile":
            return httpx.Response(200, json={"status": "success", "data": {"user_id": user}})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(respond))


@pytest.fixture
def isolated_reads(monkeypatch):
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: None)
    bp._kept.clear()
    bp._kept_by_account.clear()
    bp._user_marks.clear()
    monkeypatch.setattr(journal, "_changed_until", 0.0)   # a positions read marks a change; never leak it
    monkeypatch.setattr(bp, "_fills_signature", None)
    monkeypatch.setattr(bp, "_fills_signatures", {})


def test_t3313_second_account_positions_use_its_own_key_and_carry_its_id(two_accounts, isolated_reads):
    kas.save_app_credentials("keyB", "secB", account="second")
    kas._save_credentials("keyB", "tokB", account="second")
    seen: list = []
    with _kite("ZZ0002", seen) as client:
        body = bp.positions(client, account="second")
    assert {auth for _, auth in seen} == {"token keyB:tokB"}            # never the primary's key
    assert body["net"][0]["account_id"] == "second" and len(body["user_mark"]) == 12


def test_t3313_the_app_runs_on_whichever_key_is_primary(monkeypatch, tmp_path, isolated_reads):
    """Account A alone, then account B alone, as the ONE primary key: both read, each with its own login mark."""
    env = tmp_path / ".env.local"
    monkeypatch.setattr(kas, "_ENV_LOCAL", env)
    marks = []
    for key, token, user in (("keyA", "tokA", "AA0001"), ("keyB", "tokB", "BB0002")):
        env.write_text(f"ZERODHA_API_KEY={key}\nZERODHA_ACCESS_TOKEN={token}\n", encoding="utf-8")
        seen: list = []
        with _kite(user, seen) as client:
            body = bp.positions(client)
        assert {auth for _, auth in seen} == {f"token {key}:{token}"}
        assert "account_id" not in body["net"][0]                      # the primary's rows: as always
        marks.append(body["user_mark"])
    assert marks[0] != marks[1] and all(marks)                         # the Tracker can tell the two logins apart


def test_t3313_a_failed_profile_read_never_fails_positions(monkeypatch, tmp_path, isolated_reads):
    env = tmp_path / ".env.local"
    env.write_text("ZERODHA_API_KEY=keyA\nZERODHA_ACCESS_TOKEN=tokA\n", encoding="utf-8")
    monkeypatch.setattr(kas, "_ENV_LOCAL", env)

    def respond(request):
        if request.url.path == "/portfolio/positions":
            return httpx.Response(200, json={"status": "success", "data": POSITIONS})
        return httpx.Response(500)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        body = bp.positions(client)
    assert body["status"] == "AVAILABLE" and body["user_mark"] is None


def test_t3313_fills_capture_keeps_each_account_apart(two_accounts, monkeypatch, tmp_path):
    kas.save_app_credentials("keyB", "secB", account="second")
    kas._save_credentials("keyB", "tokB", account="second")
    monkeypatch.setattr(journal, "db_path", lambda: str(tmp_path / "journal.db"))
    monkeypatch.setattr(journal, "_kite_wait", lambda family, account=None: None)
    for name in ("_last_by_account", "_snapshots", "_snapshots_by_account"):   # this test's own capture state
        monkeypatch.setattr(journal, name, {})
    monkeypatch.setattr(journal, "_last", {"account": None, "captured_at": None, "status": None, "error_class": None})
    fill = {"trade_id": "T1", "order_id": "O1", "exchange": "NSE", "tradingsymbol": "SBIN", "product": "MIS",
            "transaction_type": "BUY", "quantity": 1, "average_price": 800.0,
            "fill_timestamp": "2026-11-12 10:00:00"}

    def respond(request):
        if request.url.path == "/user/profile":
            user = "AA0001" if "keyA" in request.headers["Authorization"] else "BB0002"
            return httpx.Response(200, json={"status": "success", "data": {"user_id": user}})
        if request.url.path == "/trades":
            return httpx.Response(200, json={"status": "success", "data": [fill]
                                             if "keyB" in request.headers["Authorization"] else []})
        return httpx.Response(200, json={"status": "success", "data": []})
    monkeypatch.setattr(journal, "_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(kas, "_read_env", lambda name: {"ZERODHA_API_KEY": "keyA", "ZERODHA_ACCESS_TOKEN": "tokA"}.get(name, ""))
    journal.capture(session_date="2026-11-12")
    journal.capture(session_date="2026-11-12", account="second")
    a, b = journal.stored("2026-11-12"), journal.stored("2026-11-12", account="second")
    assert a["items"] == [] and [f["trade_id"] for f in b["items"]] == ["T1"]   # never mixed, never counted twice
    assert a["_account"] != b["_account"]


def test_t3313_two_accounts_books_are_never_a_fill_change(monkeypatch, isolated_reads):
    marked = []
    monkeypatch.setattr(journal, "mark_changed", lambda: marked.append(1))
    a = [{"exchange": "NSE", "tradingsymbol": "SBIN", "product": "MIS", "quantity": 1}]
    b = [{"exchange": "NSE", "tradingsymbol": "TCS", "product": "MIS", "quantity": 5}]
    for _ in range(3):   # the Tracker reads A then B every pass
        bp._note_fills_change(a)
        bp._note_fills_change(b, "second")
    assert marked == []                                   # one global book would call this a fill on every read
    bp._note_fills_change(b + [{"exchange": "NSE", "tradingsymbol": "INFY", "product": "MIS", "quantity": 1}], "second")
    assert marked == [1]                                  # a real change in B's own book still counts
