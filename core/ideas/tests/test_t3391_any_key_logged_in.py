"""T-3391 (owner 12 Nov 2026 18:30): idea scanning and the Kite state run on whichever Kite key is logged in, so a
login of the book's account alone (the second account, its session file beside the primary one) is a logged-in Kite.
Temp files, placeholder values; no Kite."""
from __future__ import annotations

from types import SimpleNamespace

from ideas.config import current_kite_credentials
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


def test_t3391_the_books_key_alone_is_a_logged_in_kite(monkeypatch, tmp_path):
    primary = tmp_path / "session.env"
    settings = SimpleNamespace(server_kite_env_file=primary, zerodha_api_key=None, zerodha_access_token=None)
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    primary.write_text("", encoding="utf-8")
    assert current_kite_credentials(settings) == (None, None)
    (tmp_path / "session.second.env").write_text("ZERODHA_API_KEY=keyM\nZERODHA_ACCESS_TOKEN=tokM\n", encoding="utf-8")
    assert current_kite_credentials(settings) == ("keyM", "tokM")           # old code: (None, None), scanning paused
    primary.write_text("ZERODHA_API_KEY=keyO\nZERODHA_ACCESS_TOKEN=tokO\n", encoding="utf-8")
    assert current_kite_credentials(settings) == ("keyM", "tokM")           # both: the book's key first
