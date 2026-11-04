"""
Broker account configuration — file-backed, stores NO credentials.
Persists to data/broker_accounts.json.
"""

import ipaddress
import json
import logging
import os
import re
import uuid
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

_CONFIG_PATH = BROKER_DATA_DIR / "broker_accounts.json"
_log = logging.getLogger(__name__)

_SUPPORTED_BROKERS = {"zerodha", "groww"}

_DEFAULT_MCP = {
    "zerodha": "https://mcp.kite.trade/sse",
    "groww": "groww-mcp-server",
}


# R-004: hosts that may receive broker credentials. Extend ONLY via the operator env var
# MIA_MCP_ALLOWED_HOSTS (comma separated "host" or "host:port"); never from an API caller.
_ALLOWED_MCP_HOSTS = frozenset({"mcp.kite.trade"})
_MCP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _allowed_hosts() -> set[str]:
    extra = os.environ.get("MIA_MCP_ALLOWED_HOSTS", "")
    return set(_ALLOWED_MCP_HOSTS) | {h.strip().lower() for h in extra.split(",") if h.strip()}


def mcp_url_problem(url: str) -> str | None:
    """Return why *url* may not receive credentials, or None when it is allowed."""
    if not isinstance(url, str) or any(c.isspace() or c == "\\" or ord(c) < 32 for c in url):
        return "mcpServer contains illegal characters"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return "mcpServer is not a valid URL"
    if parts.scheme.lower() != "https":
        return "mcpServer must use https"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return "mcpServer must not contain user info"
    if not host:
        return "mcpServer has no host"
    try:
        ipaddress.ip_address(host.strip("[]"))
        return "mcpServer must not be an IP address"
    except ValueError:
        pass
    allowed = _allowed_hosts()
    if port is None or port == 443:
        if host in allowed:
            return None
    elif f"{host}:{port}" in allowed:
        return None
    return "mcpServer host is not on the operator allowlist (MIA_MCP_ALLOWED_HOSTS)"


def validate_mcp_server(value: str) -> str:
    """Validate an mcpServer value (allowlisted https URL or a plain MCP server name)."""
    value = (value or "").strip()
    if value.lower().startswith(("http:", "https:")) or "/" in value or ":" in value:
        problem = mcp_url_problem(value)
        if problem:
            raise ValueError(problem)
    elif value and not _MCP_NAME_RE.match(value):
        raise ValueError("mcpServer must be an allowlisted https URL or a plain server name")
    return value


def mark_config_invalid(server: str) -> None:
    """Flag accounts whose stored mcpServer failed the call-time allowlist check."""
    try:
        data = _load()
        changed = False
        for acc in data.get("accounts", []):
            if acc.get("mcpServer") == server and not acc.get("config_invalid"):
                acc["config_invalid"] = True
                changed = True
        if changed:
            _save(data)
    except Exception as exc:   # R11-24: said, not swallowed (error type only: the accounts file is never logged)
        _log.warning("broker accounts: marking a config invalid failed: %s", type(exc).__name__)


def _load() -> dict:
    if not _CONFIG_PATH.exists():
        return {"accounts": []}
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"accounts": []}


def _save(data: dict) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_accounts() -> list[dict]:
    return _load().get("accounts", [])


def add_account(nickname: str, broker: str, mcp_server: str) -> dict:
    broker = broker.lower().strip()
    if broker not in _SUPPORTED_BROKERS:
        raise ValueError(f"Unsupported broker '{broker}'. Must be one of: {sorted(_SUPPORTED_BROKERS)}")

    mcp_server = validate_mcp_server(mcp_server)
    data = _load()
    account: dict = {
        "id": str(uuid.uuid4())[:8],
        "nickname": nickname.strip() or broker.capitalize(),
        "broker": broker,
        "mcpServer": mcp_server or _DEFAULT_MCP.get(broker, ""),
        "active": len(data["accounts"]) == 0,  # first account is auto-active
        "addedAt": datetime.now(timezone.utc).isoformat(),
    }
    data["accounts"].append(account)
    _save(data)
    return account


def set_active(account_id: str) -> dict | None:
    data = _load()
    found = None
    for acc in data["accounts"]:
        acc["active"] = acc["id"] == account_id
        if acc["id"] == account_id:
            found = acc
    if found:
        _save(data)
    return found


def update_account(account_id: str, fields: dict) -> dict | None:
    """Update mutable fields (nickname, mcpServer) of an existing account."""
    new_server = str(fields.get("mcpServer") or "").strip()
    if new_server:
        new_server = validate_mcp_server(new_server)  # raises ValueError before anything is stored
    data = _load()
    found = None
    for acc in data["accounts"]:
        if acc["id"] == account_id:
            if str(fields.get("nickname") or "").strip():
                acc["nickname"] = str(fields["nickname"]).strip()
            if new_server:
                acc["mcpServer"] = new_server
                acc.pop("config_invalid", None)
            found = acc
            break
    if found:
        _save(data)
    return found


def remove_account(account_id: str) -> bool:
    data = _load()
    before = len(data["accounts"])
    data["accounts"] = [a for a in data["accounts"] if a["id"] != account_id]
    if len(data["accounts"]) < before:
        # if removed account was active, promote the first remaining
        if data["accounts"] and not any(a["active"] for a in data["accounts"]):
            data["accounts"][0]["active"] = True
        _save(data)
        return True
    return False


def get_active_account() -> dict | None:
    accounts = list_accounts()
    for acc in accounts:
        if acc.get("active"):
            return acc
    return accounts[0] if accounts else None


def get_active_mcp_server(broker: str | None = None) -> str:
    """Return the MCP server name for the active account (or broker default)."""
    acc = get_active_account()
    if acc:
        if broker is None or acc["broker"] == broker:
            return acc["mcpServer"]
    return _DEFAULT_MCP.get(broker or "zerodha", "https://mcp.kite.trade/sse")
