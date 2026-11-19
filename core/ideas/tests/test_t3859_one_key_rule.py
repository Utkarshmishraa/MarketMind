"""T-3859 (found 17 Nov 2026 by the both-Kite-accounts check): Ideas kept its own copy of the "which key runs the app"
rule (key order + the file beside the primary one), so a change to the shared rule would split Ideas' "Kite credentials
unavailable; idea scanning paused" gate from market-data and the collector. Now ``current_kite_credentials`` IS the
shared rule (shared.contracts.kite_session.logged_in_keys) over this service's session files. Fails on the old code: a
changed shared rule was not followed, and a further account's SERVER_KITE_ENV_FILE_<ID> file was never read.
Temp files, placeholder values; no Kite."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from ideas.config import current_kite_credentials
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Account A", "tracked"), KiteAccount("second", "Account B (main)", "book"))
A = "ZERODHA_API_KEY=keyA\nZERODHA_ACCESS_TOKEN=tokA\n"
B = "ZERODHA_API_KEY=keyB\nZERODHA_ACCESS_TOKEN=tokB\n"


@pytest.fixture
def files(monkeypatch, tmp_path):
    primary = tmp_path / "session.env"
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(primary))          # the shared rule reads the same primary file
    for name in ("SERVER_KITE_ENV_FILE_SECOND", "ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY",
                 "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    settings = SimpleNamespace(server_kite_env_file=primary, zerodha_api_key=None, zerodha_access_token=None)
    return settings, primary, tmp_path / "session.second.env"


@pytest.mark.parametrize("a, b", [("", ""), (A, ""), ("", B), (A, B), (A, None), ("", None)])
def test_credentials_equal_the_shared_rule_for_the_same_files(files, a, b):
    settings, primary, second = files
    primary.write_text(a, encoding="utf-8")
    if b is not None:
        second.write_text(b, encoding="utf-8")
    assert current_kite_credentials(settings) == kite_session.active_session_credentials()


def test_credentials_follow_a_further_accounts_own_session_file_variable(files, monkeypatch, tmp_path):
    settings, primary, _ = files
    primary.write_text(A, encoding="utf-8")
    elsewhere = tmp_path / "other" / "b.env"
    elsewhere.parent.mkdir()
    elsewhere.write_text(B, encoding="utf-8")
    monkeypatch.setenv("SERVER_KITE_ENV_FILE_SECOND", str(elsewhere))
    assert kite_session.active_session_credentials() == ("keyB", "tokB")       # the book's key first
    assert current_kite_credentials(settings) == ("keyB", "tokB")              # old copy: ("keyA", "tokA")


def test_credentials_follow_a_change_of_the_shared_rule(files, monkeypatch):
    settings, primary, second = files
    primary.write_text(A, encoding="utf-8")
    second.write_text(B, encoding="utf-8")
    # the shared rule changes (here: the tracked key first): Ideas follows it, it has no rule of its own
    monkeypatch.setattr(kite_session, "key_order", lambda lane=None, accounts=None: ("primary", "second"))
    assert kite_session.active_session_credentials() == ("keyA", "tokA")
    assert current_kite_credentials(settings) == ("keyA", "tokA")

    seen = []

    def one_rule(lane=None, reader=None):
        seen.append(reader)
        return [("second", "ruleKey", "ruleTok")]
    monkeypatch.setattr(kite_session, "logged_in_keys", one_rule)
    assert current_kite_credentials(settings) == ("ruleKey", "ruleTok")       # old copy: its own loop, ("keyB", "tokB")
    assert len(seen) == 1 and callable(seen[0])


def test_credentials_of_an_env_only_install_and_a_logged_out_file(files):
    settings, primary, _ = files
    settings.zerodha_api_key, settings.zerodha_access_token = "envKey", "envTok"
    assert current_kite_credentials(settings) == ("envKey", "envTok")          # no session file: the injected settings
    primary.write_text("UNRELATED=1\n", encoding="utf-8")
    assert current_kite_credentials(settings) == (None, None)                  # a session file with no session: logged out
