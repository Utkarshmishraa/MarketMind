"""8 Oct 2026: core's `mia` client was revoked and `client add mia` refused ("revoke it first to replace it") because the
revoked row kept the name, so core got HTTP 401 all day. A revoked client is now replaced; an active one still refuses."""
import pytest

from aiad.security.clients import create_client, revoke, verify
from aiad.storage.db import connect, migrate


def test_a_revoked_client_is_replaced_and_an_active_one_refuses(tmp_path):
    conn = connect(tmp_path / "aiad.sqlite3")
    migrate(conn)
    old = create_client(conn, "mia")
    with pytest.raises(ValueError, match="already exists"):
        create_client(conn, "mia")
    assert revoke(conn, "mia")
    assert verify(conn, old, "intelligence") is None
    new = create_client(conn, "mia")
    assert new != old
    assert verify(conn, new, "intelligence") == "mia" and verify(conn, old, "intelligence") is None
