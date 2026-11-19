"""T-3391 (owner 12 Nov 2026 18:30): the app runs on whichever Kite key is logged in, so the broker publishes EVERY
registered account's session (key + token + login time only) to market-data's read-only folder, each to its own file
beside the primary one, and drops it on that account's disconnect. "Kite configured" means any account logged in.
Temp files, placeholder values; no network, no real credentials."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.contracts import kite_session  # noqa: E402
from src.services import kite_auth_service as kas  # noqa: E402
from src.services import market_state_service as mss  # noqa: E402
from tests.test_t3313_kite_accounts import two_accounts  # noqa: E402,F401 - fixture


def test_t3391_every_account_is_published_to_its_own_market_data_file(two_accounts, monkeypatch, tmp_path):
    primary, second = two_accounts
    insight = tmp_path / "insight" / "session.env"
    monkeypatch.setenv("INSIGHT_KITE_SESSION_FILE", str(insight))
    kas.save_app_credentials("keyB", "secB", account="second")
    kas._save_credentials("keyB", "tokB", account="second")          # the second account's login
    kas.sync_insight_kite_session()                                    # a broker start publishes every account
    published = insight.parent / "session.second.env"
    assert published == kite_session.sibling_session_file(insight, "second")
    body = published.read_text(encoding="utf-8")
    assert "ZERODHA_API_KEY=keyB" in body and "ZERODHA_ACCESS_TOKEN=tokB" in body and "secB" not in body
    assert "ZERODHA_ACCESS_TOKEN=tokA" in insight.read_text(encoding="utf-8")   # the primary's file as before
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(insight))           # market-data's view of that folder
    monkeypatch.delenv("SERVER_KITE_ENV_FILE_SECOND", raising=False)
    assert kite_session.read_session_credentials(account="second") == ("keyB", "tokB")
    kas.disconnect("second")
    assert not published.exists()                                       # old code: the key stayed with market data
    assert insight.exists()


def test_t3391_kite_is_configured_when_only_the_second_account_is_logged_in(two_accounts):
    primary, _ = two_accounts
    primary.write_text("ZERODHA_API_KEY=keyA\n", encoding="utf-8")       # the primary is logged out
    assert mss.kite_credentials_available() is False
    kas.save_app_credentials("keyB", "secB", account="second")
    kas._save_credentials("keyB", "tokB", account="second")
    assert mss.kite_credentials_available() is True                    # old code: primary only, so "offline"


def test_t3391_accounts_status_names_each_role(two_accounts, monkeypatch):
    monkeypatch.setattr(kas, "verify_token", lambda account=None: False)
    assert [(r["account"], r["role"]) for r in kas.accounts_status()] == [("primary", "book"), ("second", "tracked")]


def test_t4160_accounts_status_says_which_key_runs_the_app(two_accounts, monkeypatch):
    """T-4160 (19 Nov accounts batch): the Kite login tile could not say which account's key the app's data runs on. The row
    of the first logged-in key in the one key order (the book's, else a tracked one) says ``runsApp``; nobody logged in: none."""
    monkeypatch.setattr(kas, "verify_token", lambda account=None: False)
    primary, _ = two_accounts                                           # the book (primary) is logged in: it runs the app
    assert {r["account"]: r["runsApp"] for r in kas.accounts_status()} == {"primary": True, "second": False}
    kas.save_app_credentials("keyB", "secB", account="second")
    kas._save_credentials("keyB", "tokB", account="second")
    assert {r["account"]: r["runsApp"] for r in kas.accounts_status()} == {"primary": True, "second": False}   # the book first
    primary.write_text("ZERODHA_API_KEY=keyA\n", encoding="utf-8")       # the book logged out: the tracked key runs everything
    assert {r["account"]: r["runsApp"] for r in kas.accounts_status()} == {"primary": False, "second": True}
    kas.disconnect("second")
    assert {r["account"]: r["runsApp"] for r in kas.accounts_status()} == {"primary": False, "second": False}
