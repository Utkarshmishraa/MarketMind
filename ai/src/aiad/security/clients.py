"""Named service clients (for example MIA) and their bearer tokens — AIAD's application registry.

A token is shown once when created and stored only as a SHA-256 hash, so the database cannot leak a
usable credential. Each client has scopes, can be revoked, and is separate from the browser session
token: a client token reaches only the endpoints its scopes allow.

Registry metadata (T-128): free-form tags (e.g. "market", "rtx2060"), an optional description, and an
optional capability allow-list. No allow-list (NULL) means every capability, which is how every client
created before T-128 keeps working. Patterns are exact ("text/generate") or a domain wildcard ("market/*").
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
_TAG = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,29}$")
_CAPABILITY = re.compile(r"^[a-z][a-z0-9_-]{0,39}/([a-z][a-z0-9_-]{0,59}|\*)$")
KNOWN_SCOPES = frozenset({"intelligence"})
MAX_TAGS = 10
MAX_CAPABILITIES = 20


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalize_tags(tags: list[str] | tuple[str, ...] | None) -> list[str]:
    out = sorted({t.strip().lower() for t in tags or [] if t.strip()})
    bad = [t for t in out if not _TAG.match(t)]
    if bad or len(out) > MAX_TAGS:
        raise ValueError(f"tags must be up to {MAX_TAGS} short lowercase words (letters, digits, '-', '_', '.'); bad: {bad}")
    return out


def normalize_capabilities(caps: list[str] | tuple[str, ...] | None) -> list[str] | None:
    """None = every capability. An empty list is refused (it would silently lock the client out)."""
    if caps is None:
        return None
    out = sorted({c.strip().lower() for c in caps if c.strip()})
    bad = [c for c in out if not _CAPABILITY.match(c)]
    if not out or bad or len(out) > MAX_CAPABILITIES:
        raise ValueError("capabilities must be 1-20 entries like 'text/generate' or 'market/*'"
                         + (f"; bad: {bad}" if bad else ""))
    return out


def capability_allowed(allowed: list[str] | None, capability: str) -> bool:
    if allowed is None:
        return True
    domain = capability.split("/", 1)[0]
    return capability in allowed or f"{domain}/*" in allowed


def create_client(
    conn: sqlite3.Connection, name: str, scopes: tuple[str, ...] = ("intelligence",), *,
    tags: list[str] | None = None, capabilities: list[str] | None = None, description: str | None = None,
) -> str:
    """Create a client and return its token. The token cannot be retrieved again."""
    if not _NAME.match(name):
        raise ValueError("client name must be 1-40 lowercase letters, digits, '-' or '_'")
    unknown = set(scopes) - KNOWN_SCOPES
    if unknown or not scopes:
        raise ValueError(f"unknown or empty scopes: {sorted(unknown) or 'none given'}")
    tag_list = normalize_tags(tags)
    caps = normalize_capabilities(capabilities)
    existing = conn.execute("SELECT revoked_at FROM api_clients WHERE name = ?", (name,)).fetchone()
    if existing and existing[0] is None:
        raise ValueError(f"a client named {name!r} already exists; revoke it first to replace it")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    if existing:   # 8 Oct 2026: "revoke it first to replace it" was impossible (the revoked row kept the name)
        with conn:
            conn.execute(
                "UPDATE api_clients SET token_hash = ?, scopes = ?, created_at = ?, revoked_at = NULL, last_used_at = NULL, "
                "tags = ?, capabilities = ?, description = ? WHERE name = ?",
                (_hash(token), ",".join(sorted(scopes)), _now(), ",".join(tag_list),
                 ",".join(caps) if caps is not None else None, (description or "")[:200] or None, name),
            )
        return token
    with conn:
        conn.execute(
            "INSERT INTO api_clients (name, token_hash, scopes, created_at, tags, capabilities, description) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, _hash(token), ",".join(sorted(scopes)), _now(), ",".join(tag_list),
             ",".join(caps) if caps is not None else None, (description or "")[:200] or None),
        )
    return token


def update_metadata(
    conn: sqlite3.Connection, name: str, *, tags: list[str] | None = None,
    capabilities: list[str] | None = None, all_capabilities: bool = False, description: str | None = None,
) -> bool:
    """Change tags/description/capabilities of an existing client. Never touches its token."""
    sets, params = [], []
    if tags is not None:
        sets.append("tags = ?")
        params.append(",".join(normalize_tags(tags)))
    if all_capabilities:
        sets.append("capabilities = NULL")
    elif capabilities is not None:
        sets.append("capabilities = ?")
        params.append(",".join(normalize_capabilities(capabilities) or []))
    if description is not None:
        sets.append("description = ?")
        params.append(description[:200] or None)
    if not sets:
        return False
    with conn:
        cur = conn.execute(f"UPDATE api_clients SET {', '.join(sets)} WHERE name = ?", (*params, name))
    return cur.rowcount > 0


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


def allowed_capabilities(conn: sqlite3.Connection, name: str) -> list[str] | None:
    row = conn.execute("SELECT capabilities FROM api_clients WHERE name = ?", (name,)).fetchone()
    if row is None or row[0] is None:
        return None
    return [c for c in row[0].split(",") if c]


def revoke(conn: sqlite3.Connection, name: str) -> bool:
    with conn:
        cur = conn.execute(
            "UPDATE api_clients SET revoked_at = ? WHERE name = ? AND revoked_at IS NULL", (_now(), name)
        )
    return cur.rowcount > 0


def list_clients(conn: sqlite3.Connection) -> list[dict]:
    """Registry view (never tokens or hashes)."""
    rows = conn.execute(
        "SELECT name, scopes, created_at, last_used_at, revoked_at, tags, capabilities, description "
        "FROM api_clients ORDER BY name"
    ).fetchall()
    out = []
    for name, scopes, created, used, revoked, tags, caps, description in rows:
        out.append({"name": name, "scopes": scopes, "created_at": created, "last_used_at": used,
                    "revoked_at": revoked, "tags": [t for t in (tags or "").split(",") if t],
                    "capabilities": None if caps is None else [c for c in caps.split(",") if c],
                    "description": description})
    return out
