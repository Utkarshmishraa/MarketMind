"""Named service clients (for example MIA) and their bearer tokens.

A token is shown once when created and stored only as a SHA-256 hash, so the database cannot leak a
usable credential. Each client has scopes, can be revoked, and is separate from the browser session
token: a client token reaches only the endpoints its scopes allow.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import UTC, datetime

TOKEN_PREFIX = "aiad_"
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
KNOWN_SCOPES = frozenset({"intelligence"})


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def create_client(
    conn: sqlite3.Connection, name: str, scopes: tuple[str, ...] = ("intelligence",)
) -> str:
    """Create a client and return its token. The token cannot be retrieved again."""
    if not _NAME.match(name):
        raise ValueError("client name must be 1-40 lowercase letters, digits, '-' or '_'")
    unknown = set(scopes) - KNOWN_SCOPES
    if unknown or not scopes:
        raise ValueError(f"unknown or empty scopes: {sorted(unknown) or 'none given'}")
    if conn.execute("SELECT 1 FROM api_clients WHERE name = ?", (name,)).fetchone():
        raise ValueError(f"a client named {name!r} already exists; revoke it first to replace it")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with conn:
        conn.execute(
            "INSERT INTO api_clients (name, token_hash, scopes, created_at) VALUES (?, ?, ?, ?)",
            (name, _hash(token), ",".join(sorted(scopes)), _now()),
        )
    return token


def verify(conn: sqlite3.Connection, token: str | None, scope: str) -> str | None:
    """Return the client name if the token is valid, unrevoked and allowed `scope`; else None."""
    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
        return None
    digest = _hash(token)
    row = conn.execute(
        "SELECT name, token_hash, scopes, revoked_at FROM api_clients WHERE token_hash = ?", (digest,)
    ).fetchone()
    if row is None or row[3] is not None or not hmac.compare_digest(row[1], digest):
        return None
    if scope not in row[2].split(","):
        return None
    with conn:
        conn.execute("UPDATE api_clients SET last_used_at = ? WHERE name = ?", (_now(), row[0]))
    return str(row[0])


def revoke(conn: sqlite3.Connection, name: str) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE api_clients SET revoked_at = ? WHERE name = ? AND revoked_at IS NULL", (_now(), name)
        )
    return cur.rowcount > 0


def list_clients(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT name, scopes, created_at, last_used_at, revoked_at FROM api_clients ORDER BY name"
    ).fetchall()
    return [dict(zip(("name", "scopes", "created_at", "last_used_at", "revoked_at"), r, strict=True))
            for r in rows]
