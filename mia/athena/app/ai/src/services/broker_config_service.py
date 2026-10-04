"""
Broker account configuration — file-backed, stores NO credentials.
Persists to data/broker_accounts.json.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

_CONFIG_PATH = Path(__file__).resolve().parents[4] / "data" / "broker_accounts.json"

_SUPPORTED_BROKERS = {"zerodha", "groww"}

_DEFAULT_MCP = {
    "zerodha": "https://mcp.kite.trade/sse",
    "groww": "groww-mcp-server",
}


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

    data = _load()
    account: dict = {
        "id": str(uuid.uuid4())[:8],
        "nickname": nickname.strip() or broker.capitalize(),
        "broker": broker,
        "mcpServer": mcp_server.strip() or _DEFAULT_MCP.get(broker, ""),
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
    data = _load()
    found = None
    for acc in data["accounts"]:
        if acc["id"] == account_id:
            if fields.get("nickname", "").strip():
                acc["nickname"] = fields["nickname"].strip()
            if fields.get("mcpServer", "").strip():
                acc["mcpServer"] = fields["mcpServer"].strip()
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
