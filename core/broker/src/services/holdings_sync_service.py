"""
Holdings sync — pull live holdings from a broker MCP server and write to snapshot.

Transport: remote SSE only — any URL starting with http(s):// (e.g. https://mcp.kite.trade/sse),
through mcp_sse_client (read-only tool allowlist; no Kite REST credentials are sent to the MCP host).
The local CLI fallback was removed (W5 F-W5-3).

No broker credentials are stored here.
"""
from __future__ import annotations

import logging
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

import httpx

from src.services import broker_config_service
from src.services import kite_auth_service
from src.services import market_state_service
from src.services import mcp_sse_client
from shared.contracts.numeric import parse_number

_log = logging.getLogger(__name__)

# Throttle: don't sync more than once every 60 seconds to prevent every page load
# from hitting Kite/MCP and causing timeouts. G1 (time-awareness audit, 24 Oct 2026): off-market (the session's bars
# are final, shared.session.bars_final_at) one successful sync serves the whole quiet spell; a failed sync is
# remembered per credentials (FailureMemory): logged out = no further Kite/MCP call until a new login.
_SYNC_CACHE: dict = {"result": None, "at": 0.0}
_SYNC_TTL_SECONDS = 60
_FAILURES = kite_auth_service.FailureMemory()
# the portfolio socket's push period: in session (prices move) and off-market (nothing can change)
PUSH_SESSION_SECONDS = 5.0
PUSH_QUIET_SECONDS = 60.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def push_period(now: datetime | None = None) -> float:
    """Seconds between /ws/portfolio pushes: PUSH_QUIET_SECONDS once the session's bars are final
    (shared.session.bars_final_at, the one quiet-market rule), else PUSH_SESSION_SECONDS (also on a day the calendar
    cannot verify: fail closed = keep the session cadence, never claim the market is shut)."""
    return PUSH_QUIET_SECONDS if market_state_service.settled_since(now or _now()) is not None else PUSH_SESSION_SECONDS


def _primary(kite_account: str | None) -> bool:
    return not kite_account or kite_account == kite_auth_service.PRIMARY_ACCOUNT


def _gateway_pin(kite_account: str | None) -> dict:
    """T-3396: the market-data account read pinned to this Kite account's own key whenever more than one account is
    registered (unpinned, market-data reads account data on the book's key); one account: no pin, as before."""
    from shared.contracts import kite_session
    if _primary(kite_account) and len(kite_session.ACCOUNTS) <= 1:
        return {}
    return {"account": kite_account or kite_auth_service.PRIMARY_ACCOUNT}


def _holdings_rows(answer) -> list | None:
    """T-3561: the answer as a holdings list (a list of row objects), or None when it is not one: an MCP text answer
    ({"text": "please log in ..."}), an error object, a missing ``data`` ({}), or a list holding non-rows. None is a
    FAILED read: the last good snapshot stays untouched (never read as "no holdings")."""
    if not isinstance(answer, list) or not all(isinstance(row, dict) for row in answer):
        return None
    return answer


def _try_kite_api_direct(kite_account: str | None = None) -> tuple[list | None, str]:
    """
    GET /portfolio/holdings with the stored session (env, then .env.local), read-only.
    Returns (holdings_list, "kite_api") on success, (None, "rejected") when Kite rejected the session (HTTP 403),
    (None, "malformed") when Kite's answer is not a holdings list (T-3561: never read as an empty book), or (None,
    "none") on any other failure. A verified empty list ([]) is a success: the account holds nothing. T-3396:
    ``kite_account`` reads that registered account's holdings on its own session and budget (the primary account reads
    exactly as before).
    """
    # T-1520: through the server's one Kite REST reader (broker_positions._get_json: the shared kite_limiter budget,
    # single flight, read counters). This call used to go straight to Kite with no rate budget at all.
    from shared.contracts import gateway_reads
    if gateway_reads.on():   # T-1554: the market-data gateway reads holdings (default off until proven live)
        from src.services import insight_data_client as gw
        try:
            data = gw.account("holdings", **_gateway_pin(kite_account))
        except gw.GatewayReadError as exc:
            return None, ("rejected" if exc.status == "TOKEN_EXPIRED" else "none")
        rows = _holdings_rows(data)
        return (rows, "kite_api") if rows is not None else (None, "malformed")
    from src.services import broker_positions as bp
    other = None if _primary(kite_account) else kite_account
    try:
        headers = bp._headers() if other is None else bp._headers(other)
    except bp.KiteUnconfigured:
        return None, "none"
    try:
        with httpx.Client(timeout=15) as client:
            data = (bp._get_json(client, "/portfolio/holdings", headers) if other is None
                    else bp._get_json(client, "/portfolio/holdings", headers, other))
    except bp.KiteSessionInvalid:
        return None, "rejected"
    except Exception:
        return None, "none"
    rows = _holdings_rows(data)
    return (rows, "kite_api") if rows is not None else (None, "malformed")


# T-3561: why a holdings read failed, said with the kept snapshot (its stale label)
_FAILED_READ = {
    "rejected": "Kite rejected the session",
    "malformed": "Kite's holdings answer was not a holdings list",
    "none": "Kite's holdings read failed",
}


def _mcp_rows(answer) -> tuple[list | None, str | None]:
    """T-3561: an MCP holdings answer as rows, or (None, why). The MCP fallback can only ever ADD a book, never erase
    one: a text answer (Kite MCP's 'please log in'), an error, a malformed body or an EMPTY list is a failure (an empty
    book is written only from a verified Kite REST answer)."""
    if answer is None:
        return None, "the Kite MCP server could not be reached"
    rows = _holdings_rows(answer)
    if rows is None and isinstance(answer, dict):
        rows = next((_holdings_rows(answer[key]) for key in ("holdings", "data") if isinstance(answer.get(key), list)),
                    None)
    if rows is None:
        return None, "the Kite MCP answer was not a holdings list (for example its log-in text)"
    if not rows:
        return None, "the Kite MCP answer was an empty list (an empty book is written only from a verified Kite read)"
    return rows, None


def _stale_label(path: Path, reason: str) -> dict:
    """T-3561: a failed read keeps the last good snapshot untouched; the answer labels it stale with the reason, the
    failure time and when that snapshot was read (None = no readable snapshot)."""
    last_good = None
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        last_good = data.get("syncedAt") if isinstance(data, dict) else None
    except (OSError, ValueError) as exc:
        _log.warning("holdings sync: kept snapshot unreadable: %s", type(exc).__name__)
    return {"stale": True, "staleReason": reason, "failedAt": datetime.now(timezone.utc).isoformat(),
            "lastGoodSyncedAt": last_good}

_CANDLE_DIR = BROKER_DATA_DIR / "zerodha"
_HOLDINGS_SNAPSHOT = _CANDLE_DIR / "holdings_snapshot.json"


def _call_mcp(mcp_server: str, tool: str, args: dict, timeout: int = 30) -> list | dict | None:
    """Call a READ-ONLY MCP tool through the SSE client (host + tool-name allowlists apply).

    The legacy local `mcp call` CLI fallback was removed (W5 F-W5-3): it was unverifiable.
    """
    if mcp_sse_client.is_sse_url(mcp_server):
        return mcp_sse_client.call_tool(mcp_server, tool, args)
    return None


def _first(item: dict, *keys):
    for key in keys:
        if item.get(key) is not None:
            return item.get(key)
    return None


SECTOR_NOT_KNOWN = "Sector not known"


def _official_industries() -> tuple[dict[str, str], str | None]:
    """T-2454 item 3: the official NSE industry of each NIFTY 50 constituent (the 'Industry' column of NSE's index
    constituent file ind_nifty50list.csv, through the one shared dated reader core/index_constituents.py, loaded the
    way the dashboard loads it) and the label of that source. Kite holdings carry no sector; a stock outside the list,
    or no readable list, is "Sector not known" (never a guess, never a name-based mapping)."""
    try:
        from src.services.market_data.dashboard_market import _constituents
        listing = _constituents().load_nifty50()
    except Exception as exc:  # noqa: BLE001 - no list: every sector is not known, the holdings still load
        _log.warning("holdings sector: NIFTY 50 constituent list unreadable (%s)", type(exc).__name__)
        return {}, None
    if not listing.rows:
        return {}, None
    when = listing.fetched_on.isoformat() if listing.fetched_on else "date unknown"
    return listing.industries, f"NSE NIFTY 50 constituent list, Industry ({listing.source_url}, {when}, {listing.status})"


def _sector_sources() -> tuple[dict[str, str], dict[str, str]]:
    """Owner 16 Nov 2026 (10 of 13 holdings read "Sector not known": the NIFTY 50 list covers 50 stocks): the sector of
    each symbol and its source label. The dated NIFTY 50 list first, then NSE's NIFTY 500 list with the same 'Industry'
    column, which market_config already reads (no new source). A stock in neither stays "Sector not known"."""
    sectors: dict[str, str] = {}
    sources: dict[str, str] = {}
    try:
        from src.services.market_config import get_industries
        wide, wide_source = get_industries()
    except Exception as exc:  # noqa: BLE001 - no NIFTY 500 list: the NIFTY 50 list alone
        _log.warning("holdings sector: NIFTY 500 industry list unreadable (%s)", type(exc).__name__)
        wide, wide_source = {}, None
    narrow, narrow_source = _official_industries()
    for table, label in ((wide, wide_source), (narrow, narrow_source)):   # the NIFTY 50 list wins where both name one
        for symbol, industry in table.items():
            if industry:
                sectors[symbol.upper()], sources[symbol.upper()] = industry, label
    return sectors, sources


def _normalize_holdings(raw: list, broker: str) -> list[dict]:
    out = []
    industries, industry_sources = _sector_sources()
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
        # `quantity` is "Realised Quantity(T+2)", `t1_quantity` the shares bought but not yet delivered and
        # `collateral_quantity` "Quantity used as collateral" (page "Portfolio - Kite Connect 3 / API documentation",
        # retrieved 10 Dec 2026). The page gives no total; live 10 Dec 2026 shows pledged shares are NOT inside
        # `quantity`: 12 holdings read quantity 0 while Kite's own pnl was (last - average) x a whole share count. So
        # the shares held are quantity + t1_quantity + collateral_quantity.
        settled = parse_number(item.get("quantity"))
        t1 = parse_number(item.get("t1_quantity"))
        pledged = parse_number(_first(item, "collateral_quantity", "pledged_quantity"))
        # T-2389 (live 30 Oct: JPL sold on 29 Oct still listed as 6 shares held): `used_quantity` is "Quantity sold from
        # the net holding quantity" (same docs, retrieved 2026-10-30). Sold shares stay in Kite's holding quantity
        # until settlement, so used_quantity comes off the shares held above; the sold part is
        # reported apart (soldQuantity: "sold, settles <date>"), never as held.
        sold = parse_number(_first(item, "used_quantity", "soldQuantity"))
        quantity = max(0.0, settled + (t1 or 0) + (pledged or 0) - (sold or 0)) if settled is not None else None
        avg_price = parse_number(_first(item, "average_price", "avgPrice"))
        ltp = parse_number(_first(item, "last_price", "ltp"))
        pnl = parse_number(item.get("pnl"))
        if (pnl is None or sold) and None not in (ltp, avg_price, quantity):
            pnl = (ltp - avg_price) * quantity   # a sold part's result is the sale's (the Trade Tracker), not open
        missing = [name for name, value in (("quantity", quantity), ("avgPrice", avg_price), ("ltp", ltp),
                                            ("pnl", pnl)) if value is None]
        # T-463 (T-401 MF2): a day change Kite did not send is unknown (None), never 0 %.
        day_change_pct = parse_number(_first(item, "day_change_percentage", "dayChangePct"))
        basis = "BROKER_PERCENTAGE" if day_change_pct is not None else None
        # Kite Connect v3 portfolio docs (https://kite.trade/docs/connect/v3/portfolio/, read 23 Oct 2026): close_price
        # is "Closing price of the instrument from the last trading day" and the day change is measured from it. A row
        # whose close_price is 0 has no previous close, so its day_change_percentage (sent as 0) is not a measurement:
        # live 23 Oct, SHIPWAVES (BSE) read "+0.00 %" and Today "Rs 0 . 0.00 %" after T-1438. Unknown, never 0 %.
        close = parse_number(item.get("close_price"))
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
            "soldQuantity": sold,
            "pledgedQuantity": pledged,
            "sector": industries.get(symbol.upper()) or SECTOR_NOT_KNOWN,
            "sectorSource": industry_sources.get(symbol.upper()),
            "exchange": str(item.get("exchange") or "NSE"),
            "isin": str(item.get("isin") or ""),
            "instrument_token": int(item.get("instrument_token") or 0),
            "broker": broker,
            "dataComplete": not missing,
            "missingFields": missing,
        })
    return out


def snapshot_path(kite_account: str | None = None) -> Path:
    """T-3396: the holdings snapshot of one Kite account: the primary account's is holdings_snapshot.json (every older
    reader keeps it); another account's sits beside it, its id before the suffix (holdings_snapshot.<id>.json)."""
    if _primary(kite_account):
        return _HOLDINGS_SNAPSHOT
    kite_auth_service.known_account(kite_account)   # a registered id only (it names a file)
    return _HOLDINGS_SNAPSHOT.with_name(f"{_HOLDINGS_SNAPSHOT.stem}.{kite_account}{_HOLDINGS_SNAPSHOT.suffix}")


_SYNC_CACHES: dict[str, dict] = {}   # T-3396: each further Kite account's own sync cache (the primary keeps _SYNC_CACHE)


def _cache_of(kite_account: str | None) -> dict:
    return _SYNC_CACHE if _primary(kite_account) else _SYNC_CACHES.setdefault(kite_account, {"result": None, "at": 0.0})


def _sync_other_account(kite_account: str, fingerprint: str, final, cache: dict) -> dict:
    """T-3396: one further Kite account's holdings: its own session and budget only (no MCP fallback: the MCP session
    is the primary account's), its own snapshot. Not logged in = said, with no Kite call."""
    label = kite_auth_service.account_label(kite_account)
    base = {"synced": 0, "symbols": [], "broker": "zerodha", "source": "none", "account": label,
            "kiteAccount": kite_account, "syncedAt": ""}
    if not fingerprint:
        return {**base, "error": f"{label} is not logged in to Kite. Log in from Settings to read its holdings.",
                "errorCode": "kite_not_logged_in"}
    memory_key = f"{fingerprint}|holdings|kite-{kite_account}"
    wait = _FAILURES.retry_in(memory_key)
    remembered = _FAILURES.detail(memory_key)
    if wait > 0 and isinstance(remembered, dict):
        return {**remembered, "cached": True, "retryInSeconds": None if wait == float("inf") else round(wait)}
    raw, source = _try_kite_api_direct(kite_account)
    if raw is None:
        failure = {**base, "error": f"Kite did not give {label}'s holdings: its login may have expired. Log in again "
                                    "from Settings.", "errorCode": "kite_token_expired" if source == "rejected" else None,
                   **_stale_label(snapshot_path(kite_account), _FAILED_READ.get(source, _FAILED_READ["none"]))}
        (_FAILURES.rejected if source == "rejected" else _FAILURES.failed)(memory_key, failure)
        return failure
    normalized = _normalize_holdings(raw, "zerodha")
    path = snapshot_path(kite_account)
    path.parent.mkdir(parents=True, exist_ok=True)
    synced_at = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps({"holdings": normalized, "syncedAt": synced_at, "broker": "zerodha", "account": label,
                                "kiteAccount": kite_account}, indent=2, ensure_ascii=False), encoding="utf-8")
    result = {**base, "synced": len(normalized), "symbols": [h["symbol"] for h in normalized], "source": source,
              "syncedAt": synced_at, "error": None}
    _FAILURES.succeeded(memory_key)
    cache.update(result=result, at=time.time(), fingerprint=fingerprint, final_for=final)
    return result


# T-3396: Kite's held stocks in a running exchange auction (GET /portfolio/holdings/auctions, Kite Connect v3 portfolio
# docs, https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-11-12), per account, read through market-data's
# one reader (T-3393) on that account's own key. Read at most once per _SYNC_TTL_SECONDS in session and once per quiet
# spell off-market (the same rule as the holdings), so the page's poll is not a Kite call each time.
_AUCTIONS: dict[str, dict] = {}


def auctions(kite_account: str | None = None, now: datetime | None = None) -> set[str] | None:
    """The trading symbols (upper case) of this account's holdings in an exchange auction now; None = the auctions
    could not be read (never "none in auction"). Read only; the bodies are never logged."""
    account = kite_account or kite_auth_service.PRIMARY_ACCOUNT
    final = market_state_service.settled_since(now or _now())
    kept = _AUCTIONS.get(account)
    if kept and ((time.time() - kept["at"]) < _SYNC_TTL_SECONDS or (final is not None and kept["final_for"] == final)):
        return kept["symbols"]
    from src.services import insight_data_client as gw
    try:
        data = gw.account("auctions", account=account)
    except gw.GatewayReadError as exc:
        _log.info("holdings_auctions_unread account=%s status=%s", account, exc.status)
        return None
    symbols = {str(row.get("tradingsymbol") or "").upper() for row in (data if isinstance(data, list) else [])
               if isinstance(row, dict) and row.get("tradingsymbol")}
    _AUCTIONS[account] = {"symbols": symbols, "at": time.time(), "final_for": final}
    return symbols


def sync_holdings(account_id: str | None = None, now: datetime | None = None, kite_account: str | None = None) -> dict:
    """
    Fetch live holdings from the active broker and overwrite holdings_snapshot.json.

    Priority order when Kite credentials are configured:
      1. Kite REST API (fast, 10s timeout — always tried first when credentials exist)
      2. Kite MCP SSE  (fallback when REST fails or no credentials)

    Results are TTL-cached for 60 s so every page load doesn't trigger a sync; off-market one sync per quiet spell
    (G1). A failure is remembered per credentials and returned (``cached`` True, ``retryInSeconds``) without a new
    Kite/MCP call until its back-off ends (a rejected session: until the credentials change).
    Returns dict with keys: synced, symbols, broker, account, syncedAt, error.
    T-3396: ``kite_account`` (a registered Kite account id) syncs that account's holdings on its own session and
    budget into its own snapshot, cache and failure memory (holdings_snapshot.<id>.json); the primary account (None)
    syncs exactly as before. Two accounts' holdings are never written into one snapshot.
    T-3561: only a holdings LIST is a read; any other answer (MCP text, error, malformed) is a failure that leaves the
    last good snapshot untouched and labels it stale (stale, staleReason, failedAt, lastGoodSyncedAt). An empty book
    is written only from a verified empty Kite REST list, never from the MCP fallback.
    """
    wall = now or _now()
    primary = _primary(kite_account)
    if not primary:
        kite_account = kite_auth_service.known_account(kite_account)
    fingerprint = kite_auth_service.current_fingerprint() if primary else kite_auth_service.current_fingerprint(kite_account)
    final = market_state_service.settled_since(wall)
    cache = _cache_of(kite_account)
    cached = cache.get("result")
    if cached and cache.get("fingerprint", fingerprint) == fingerprint:
        if (time.time() - cache.get("at", 0.0)) < _SYNC_TTL_SECONDS:
            return cached
        if final is not None and cache.get("final_for") == final:
            return cached     # off-market: the holdings read after this spell's close stands until the next pre-open

    if not primary:
        return _sync_other_account(kite_account, fingerprint, final, cache)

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
    memory_key = f"{fingerprint}|holdings|{acc.get('id', '')}"
    wait = _FAILURES.retry_in(memory_key)
    remembered = _FAILURES.detail(memory_key)
    if wait > 0 and isinstance(remembered, dict):
        return {**remembered, "cached": True, "retryInSeconds": None if wait == float("inf") else round(wait)}

    # --- Kite REST first (fast, no 30s MCP wait) when credentials available ---
    if broker == "zerodha":
        raw, source = _try_kite_api_direct()

    reason = _FAILED_READ.get(source, _FAILED_READ["none"]) if broker == "zerodha" else "no Kite REST read"
    # --- MCP fallback (only if REST failed or not zerodha). T-3561: it can only add a book, never erase one ---
    if raw is None and mcp_server:
        mcp_raw, why = _mcp_rows(_call_mcp(mcp_server, "get_holdings", {}))
        if mcp_raw is not None:
            raw = mcp_raw
            source = "mcp"
            # T-1554: evidence for retiring the MCP fallback (kept while its use is unproven): one line per use
            _log.warning("kite_mcp_fallback_used read=holdings")
        else:
            reason = f"{reason}; {why}"
            _log.warning("kite_mcp_fallback_refused read=holdings reason=%s", why)

    if raw is None:
        rejected = source == "rejected" and not mcp_server
        from src.services.kite_auth_service import get_status
        kite = get_status()
        error_code = None
        if kite["connected"] or source == "rejected":
            err_msg = (
                "Kite API call failed — your access token may have expired. "
                "Go to Settings → Zerodha API Connection and reconnect to refresh the token."
            )
            error_code = "kite_token_expired"
        else:
            err_msg = (
                f"Could not reach MCP server '{mcp_server}'. "
                "Fix options: (1) update MCP server to https://mcp.kite.trade/sse and ensure "
                "VS Code has an active Kite session, or (2) connect via Kite API in Settings → "
                "Zerodha API Connection."
            )
        failure = {
            "synced": 0, "symbols": [], "broker": broker, "source": "none",
            "account": acc.get("nickname", ""), "syncedAt": "",
            "error": err_msg, "errorCode": error_code,
            **_stale_label(_HOLDINGS_SNAPSHOT, reason),
        }
        (_FAILURES.rejected if rejected else _FAILURES.failed)(memory_key, failure)
        return failure

    # raw is a list of rows here (T-3561: a verified Kite REST list, possibly empty, or a non-empty MCP list)
    # Pre-normalized dicts (from live Kite API fallback) skip re-normalization
    if raw and "symbol" in raw[0] and "avgPrice" in raw[0]:
        normalized = raw
    else:
        normalized = _normalize_holdings(raw, broker)

    # Preserve mutual_funds from existing snapshot
    existing: dict = {}
    if _HOLDINGS_SNAPSHOT.exists():
        try:
            existing = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        except Exception as exc:   # R11-24: said, not swallowed; the new snapshot then has no mutual funds carried over
            _log.warning("holdings sync: previous snapshot unreadable: %s", type(exc).__name__)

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
    except Exception as exc:  # noqa: BLE001 - the sync result stands; only the offline ISIN map misses this update
        # T-2821: was a silent pass; one warning names the error type (never the holdings themselves)
        _log.warning("isin_map_update_failed error=%s", type(exc).__name__)

    result = {
        "synced": len(normalized),
        "symbols": [h["symbol"] for h in normalized],
        "broker": broker,
        "source": source,
        "account": acc.get("nickname", ""),
        "syncedAt": snapshot["syncedAt"],
        "error": None,
    }

    # Cache the successful result (with the quiet spell it was read in: off-market it serves the whole spell)
    _FAILURES.succeeded(memory_key)
    _SYNC_CACHE["result"] = result
    _SYNC_CACHE["at"] = time.time()
    _SYNC_CACHE["fingerprint"] = fingerprint
    _SYNC_CACHE["final_for"] = final

    return result


def holdings_sync_status(kite_account: str | None = None) -> dict:
    """Return metadata about the current holdings snapshot without syncing (T-3396: of one Kite account)."""
    path = snapshot_path(kite_account)
    if not path.exists():
        return {"exists": False, "synced": 0, "symbols": [], "syncedAt": None, "broker": None, "account": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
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

