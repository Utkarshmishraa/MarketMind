"""
Holdings sync — pull live holdings from a broker MCP server and write to snapshot.

Transport: remote SSE only — any URL starting with http(s):// (e.g. https://mcp.kite.trade/sse),
through mcp_sse_client (read-only tool allowlist; no Kite REST credentials are sent to the MCP host).
The local CLI fallback was removed (W5 F-W5-3).

No broker credentials are stored here.
"""
from __future__ import annotations

import math
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src.services import broker_config_service
from src.services import mcp_sse_client

_KITE_API_BASE = "https://api.kite.trade"

# Throttle: don't sync more than once every 60 seconds to prevent every page load
# from hitting Kite/MCP and causing timeouts.
_SYNC_CACHE: dict = {"result": None, "at": 0.0}
_SYNC_TTL_SECONDS = 60


def _try_kite_api_direct() -> tuple[list | None, str]:
    """
    Call the Kite REST API directly using stored credentials.
    Reads from os.environ first, then falls back to .env.local on disk
    (handles the case where the server restarted after credentials were saved).
    Returns (holdings_list, "kite_api") on success, or (None, "none") on failure.
    No kiteconnect SDK required — uses httpx.
    """
    from src.services.kite_auth_service import _read_env   # reads env + .env.local
    api_key = _read_env("ZERODHA_API_KEY")
    access_token = _read_env("ZERODHA_ACCESS_TOKEN")
    if not api_key or not access_token:
        return None, "none"
    try:
        resp = httpx.get(
            f"{_KITE_API_BASE}/portfolio/holdings",
            headers={
                "Authorization": f"token {api_key}:{access_token}",
                "X-Kite-Version": "3",
            },
            timeout=15,
        )
        if resp.status_code != 200:
            return None, "none"
        body = resp.json()
        if body.get("status") != "success":
            return None, "none"
        return body.get("data", []), "kite_api"
    except Exception:
        return None, "none"

_CANDLE_DIR = Path(__file__).resolve().parents[2] / "data" / "zerodha"
_HOLDINGS_SNAPSHOT = _CANDLE_DIR / "holdings_snapshot.json"


def _call_mcp(mcp_server: str, tool: str, args: dict, timeout: int = 30) -> list | dict | None:
    """Call a READ-ONLY MCP tool through the SSE client (host + tool-name allowlists apply).

    The legacy local `mcp call` CLI fallback was removed (W5 F-W5-3): it was unverifiable.
    """
    if mcp_sse_client.is_sse_url(mcp_server):
        return mcp_sse_client.call_tool(mcp_server, tool, args)
    return None


def _known(value) -> float | None:
    """A finite number, or None when missing/invalid (never a silent 0)."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _first(item: dict, *keys):
    for key in keys:
        if item.get(key) is not None:
            return item.get(key)
    return None


def _normalize_holdings(raw: list, broker: str) -> list[dict]:
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        # Kite MCP: tradingsymbol, quantity, average_price, last_price, pnl, instrument_token
        # Groww MCP: symbol, quantity, avgPrice, ltp, pnl (may vary)
        symbol = str(
            item.get("tradingsymbol")
            or item.get("symbol")
            or item.get("ticker")
            or "UNKNOWN"
        )
        # T-154 (Codex finding, closed 5 Oct): a missing or invalid number stays unknown (None) instead of
        # becoming 0 or the average price, so totals can say PARTIAL rather than understate silently.
        # T-463 (T-401 MF1, Kite Connect v3 portfolio docs, read 9 Oct 2026, https://kite.trade/docs/connect/v3/portfolio/):
        # `quantity` is "Realised Quantity(T+2)" and `t1_quantity` the shares bought but not yet delivered, so the
        # holding is quantity + t1_quantity; `collateral_quantity` (pledged) is reported, never subtracted.
        settled = _known(item.get("quantity"))
        t1 = _known(item.get("t1_quantity"))
        pledged = _known(_first(item, "collateral_quantity", "pledged_quantity"))
        quantity = settled + (t1 or 0) if settled is not None else None
        avg_price = _known(_first(item, "average_price", "avgPrice"))
        ltp = _known(_first(item, "last_price", "ltp"))
        pnl = _known(item.get("pnl"))
        if pnl is None and None not in (ltp, avg_price, quantity):
            pnl = (ltp - avg_price) * quantity
        missing = [name for name, value in (("quantity", quantity), ("avgPrice", avg_price), ("ltp", ltp),
                                            ("pnl", pnl)) if value is None]
        # T-463 (T-401 MF2): a day change Kite did not send is unknown (None), never 0 %.
        day_change_pct = _known(_first(item, "day_change_percentage", "dayChangePct"))
        basis = "BROKER_PERCENTAGE" if day_change_pct is not None else None
        # Kite Connect v3 portfolio docs (https://kite.trade/docs/connect/v3/portfolio/, read 23 Oct 2026): close_price
        # is "Closing price of the instrument from the last trading day" and the day change is measured from it. A row
        # whose close_price is 0 has no previous close, so its day_change_percentage (sent as 0) is not a measurement:
        # live 23 Oct, SHIPWAVES (BSE) read "+0.00 %" and Today "Rs 0 . 0.00 %" after T-1438. Unknown, never 0 %.
        close = _known(item.get("close_price"))
        if "close_price" in item and (close is None or close <= 0):
            day_change_pct, basis = None, None
        # T-1438: some Kite reads carry no day_change_percentage but do carry close_price (the previous close; 0 = unknown):
        # the day change is then (last price - close) / close, from the same row. Still unknown when neither is usable.
        if day_change_pct is None and close is not None and close > 0 and ltp is not None:
            day_change_pct, basis = round((ltp - close) / close * 100, 4), "CLOSE_PRICE"
        out.append({
            "symbol": symbol,
            "quantity": quantity,
            "avgPrice": avg_price,
            "ltp": ltp,
            "pnl": pnl,
            "dayChangePct": day_change_pct,
            # the row's previous close and where the day change came from, so a 0.00 % can be audited in the snapshot
            "closePrice": close,
            "dayChangeBasis": basis,
            "settledQuantity": settled,
            "t1Quantity": t1,
            "pledgedQuantity": pledged,
            "sector": str(item.get("sector") or "Unknown"),
            "exchange": str(item.get("exchange") or "NSE"),
            "isin": str(item.get("isin") or ""),
            "instrument_token": int(item.get("instrument_token") or 0),
            "broker": broker,
            "dataComplete": not missing,
            "missingFields": missing,
        })
    return out


def sync_holdings(account_id: str | None = None) -> dict:
    """
    Fetch live holdings from the active broker and overwrite holdings_snapshot.json.

    Priority order when Kite credentials are configured:
      1. Kite REST API (fast, 10s timeout — always tried first when credentials exist)
      2. Kite MCP SSE  (fallback when REST fails or no credentials)

    Results are TTL-cached for 60 s so every page load doesn't trigger a sync.
    Returns dict with keys: synced, symbols, broker, account, syncedAt, error.
    """
    # TTL cache — return last good result if it's fresh enough
    now = time.time()
    if _SYNC_CACHE["result"] and (now - _SYNC_CACHE["at"]) < _SYNC_TTL_SECONDS:
        return _SYNC_CACHE["result"]

    # Resolve target account
    accounts = broker_config_service.list_accounts()
    acc = None
    if account_id:
        acc = next((a for a in accounts if a["id"] == account_id), None)
    if acc is None:
        acc = broker_config_service.get_active_account()
    if acc is None:
        # 5 Oct (FT-14): a connected Kite session is itself a broker account. The legacy broker-accounts list is
        # not required when the Kite API credentials work, otherwise Portfolio said "No broker account" while Kite
        # was connected.
        try:
            from src.services.kite_auth_service import get_status as _kite_status
            kite_connected = bool(_kite_status().get("connected"))
        except Exception:
            kite_connected = False
        if kite_connected:
            acc = {"id": "kite-api", "broker": "zerodha", "mcpServer": "", "nickname": "Zerodha (Kite API)"}
    if acc is None:
        return {
            "synced": 0, "symbols": [], "broker": "unknown",
            "account": "", "syncedAt": "",
            "error": "No broker account configured. Add one in Settings → Broker Connections.",
        }

    mcp_server = acc["mcpServer"]
    broker = acc["broker"]
    raw = None
    source = "none"

    # --- Kite REST first (fast, no 30s MCP wait) when credentials available ---
    if broker == "zerodha":
        raw, source = _try_kite_api_direct()

    # --- MCP fallback (only if REST failed or not zerodha) ---
    if raw is None and mcp_server:
        mcp_raw = _call_mcp(mcp_server, "get_holdings", {})
        if mcp_raw is not None:
            raw = mcp_raw
            source = "mcp"

    if raw is None:
        from src.services.kite_auth_service import _read_env, get_status
        kite = get_status()
        error_code = None
        if kite["connected"]:
            err_msg = (
                "Kite API call failed — your access token may have expired. "
                "Go to Settings → Zerodha API Connection and reconnect to refresh the token."
            )
            error_code = "kite_token_expired"
        else:
            err_msg = (
                f"Could not reach MCP server '{mcp_server}'. "
                "Fix options: (1) update MCP server to https://mcp.kite.trade/sse and ensure "
                "VS Code has an active Kite session, (2) connect via Kite API in Settings → "
                "Zerodha API Connection, or (3) use Manual Holdings Import."
            )
        return {
            "synced": 0, "symbols": [], "broker": broker, "source": "none",
            "account": acc.get("nickname", ""), "syncedAt": "",
            "error": err_msg, "errorCode": error_code,
        }

    holdings_list: list = raw if isinstance(raw, list) else raw.get("holdings", raw.get("data", []))
    # Pre-normalized dicts (from live Kite API fallback) skip re-normalization
    if holdings_list and isinstance(holdings_list[0], dict) and "symbol" in holdings_list[0] and "avgPrice" in holdings_list[0]:
        normalized = holdings_list
    else:
        normalized = _normalize_holdings(holdings_list, broker)

    # Preserve mutual_funds from existing snapshot
    existing: dict = {}
    if _HOLDINGS_SNAPSHOT.exists():
        try:
            existing = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        except Exception:
            pass

    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "holdings": normalized,
        "mutual_funds": existing.get("mutual_funds", []),
        "syncedAt": datetime.now(timezone.utc).isoformat(),
        "broker": broker,
        "account": acc.get("nickname", ""),
        "mcpServer": mcp_server,
    }
    _HOLDINGS_SNAPSHOT.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Persist ISIN → symbol mappings so CSV imports (which only have ISIN, not tickers)
    # can be resolved even when Kite is unavailable later.
    try:
        from src.services.offline_data_store import update_isin_map_from_holdings
        update_isin_map_from_holdings(normalized)
    except Exception:
        pass

    result = {
        "synced": len(normalized),
        "symbols": [h["symbol"] for h in normalized],
        "broker": broker,
        "source": source,
        "account": acc.get("nickname", ""),
        "syncedAt": snapshot["syncedAt"],
        "error": None,
    }

    # Cache the successful result
    _SYNC_CACHE["result"] = result
    _SYNC_CACHE["at"] = time.time()

    return result


def holdings_sync_status() -> dict:
    """Return metadata about the current holdings snapshot without syncing."""
    if not _HOLDINGS_SNAPSHOT.exists():
        return {"exists": False, "synced": 0, "symbols": [], "syncedAt": None, "broker": None, "account": None}
    try:
        data = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        holdings = data.get("holdings", data) if isinstance(data, dict) else data
        return {
            "exists": True,
            "synced": len(holdings) if isinstance(holdings, list) else 0,
            "symbols": [h.get("symbol", "") for h in (holdings if isinstance(holdings, list) else [])],
            "syncedAt": data.get("syncedAt") if isinstance(data, dict) else None,
            "broker": data.get("broker") if isinstance(data, dict) else None,
            "account": data.get("account") if isinstance(data, dict) else None,
        }
    except Exception:
        return {"exists": True, "synced": 0, "symbols": [], "syncedAt": None, "broker": None, "account": None}


def import_holdings(raw_holdings: list[dict], broker: str = "zerodha", account_label: str = "manual") -> dict:
    """
    Accept a manually-provided list of holdings (any supported format) and write
    it to holdings_snapshot.json.  Works offline — no MCP required.

    Supported input formats:
      - Kite API  : {tradingsymbol, quantity, average_price, last_price, pnl, ...}
      - Our format: {symbol, quantity, avgPrice, ltp, pnl, ...}
      - Groww     : {symbol, quantity, avgPrice, ltp, pnl, ...}
    """
    if not isinstance(raw_holdings, list):
        raise ValueError("holdings must be a JSON array")

    normalized = _normalize_holdings(raw_holdings, broker)
    if not normalized:
        raise ValueError("No valid holdings entries found. Check the format.")

    # Preserve existing mutual_funds
    existing: dict = {}
    if _HOLDINGS_SNAPSHOT.exists():
        try:
            existing = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        except Exception:
            pass

    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "holdings": normalized,
        "mutual_funds": existing.get("mutual_funds", []),
        "syncedAt": datetime.now(timezone.utc).isoformat(),
        "broker": broker,
        "account": account_label,
        "mcpServer": "manual-import",
    }
    _HOLDINGS_SNAPSHOT.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return {
        "imported": len(normalized),
        "symbols": [h["symbol"] for h in normalized],
        "broker": broker,
        "account": account_label,
        "syncedAt": snapshot["syncedAt"],
    }
