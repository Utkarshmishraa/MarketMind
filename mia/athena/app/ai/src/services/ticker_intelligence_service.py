from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.services.market_config import get_keyword_ticker_map
from src.services.decision_fusion_service import fuse_holding_decision, rank_opportunities
from src.services.nifty50_universe import NIFTY50_SYMBOLS, parse_nifty50_constituents
from src.services.signal_calibration_service import get_runtime_params
from src.services.wealth_db import connect_db, db_path as _shared_db_path
from src.core.numbers import finite_or

# Sector map used to group tickers by theme in the UI
_NSE_SECTOR_MAP: dict[str, str] = {
    "HDFCBANK": "Banking", "ICICIBANK": "Banking", "SBIN": "Banking", "KOTAKBANK": "Banking",
    "AXISBANK": "Banking", "INDUSINDBK": "Banking", "BANKBARODA": "Banking", "PNB": "Banking",
    "BAJFINANCE": "NBFC", "BAJAJFINSV": "NBFC", "IRFC": "NBFC", "HDFCLIFE": "Insurance",
    "TCS": "IT", "INFY": "IT", "WIPRO": "IT", "HCLTECH": "IT", "TECHM": "IT", "LTIM": "IT",
    "MPHASIS": "IT", "COFORGE": "IT", "PERSISTENT": "IT",
    "RELIANCE": "Energy", "ONGC": "Energy", "BPCL": "Energy", "NTPC": "Power",
    "POWERGRID": "Power", "ADANIPOWER": "Power", "NHPC": "Power", "TATAPOWER": "Power",
    "ADANIGREEN": "Renewables", "IREDA": "Renewables", "RVNL": "Railways",
    "IRCTC": "Railways", "RAILTEL": "Railways",
    "LT": "Capital Goods", "HAL": "Defence", "BEL": "Defence", "COCHINSHIP": "Defence",
    "MAZAGON": "Defence", "BHEL": "Capital Goods", "SIEMENS": "Capital Goods",
    "MARUTI": "Auto", "TATAMOTORS": "Auto", "M&M": "Auto", "BAJAJ-AUTO": "Auto",
    "HEROMOTOCO": "Auto", "EICHERMOT": "Auto", "TVSMOTORS": "Auto",
    "SUNPHARMA": "Pharma", "DRREDDY": "Pharma", "CIPLA": "Pharma", "DIVISLAB": "Pharma",
    "APOLLOHOSP": "Healthcare", "FORTIS": "Healthcare",
    "HINDUNILVR": "FMCG", "ITC": "FMCG", "NESTLEIND": "FMCG", "BRITANNIA": "FMCG",
    "DABUR": "FMCG", "MARICO": "FMCG",
    "TATASTEEL": "Metals", "JSWSTEEL": "Metals", "HINDALCO": "Metals",
    "VEDL": "Metals", "NATIONALUM": "Metals",
    "DLF": "Real Estate", "GODREJPROP": "Real Estate", "PRESTIGE": "Real Estate",
    "TITAN": "Consumer", "ASIANPAINT": "Consumer", "PIDILITIND": "Consumer",
    "DMART": "Consumer", "ZOMATO": "Consumer", "PAYTM": "Fintech",
}
_DEFAULT_SECTOR = "Others"
_SECTOR_NAME_HINTS: list[tuple[str, str]] = [
    ("Banking", "BANK"),
    ("NBFC", "FINANCE"),
    ("Insurance", "INSURANCE"),
    ("IT", "SOFTWARE"),
    ("IT", "TECH"),
    ("Telecom", "TELECOM"),
    ("Power", "POWER"),
    ("Energy", "OIL"),
    ("Energy", "GAS"),
    ("Metals", "STEEL"),
    ("Metals", "ALUMIN"),
    ("Metals", "METAL"),
    ("Auto", "MOTOR"),
    ("Auto", "AUTO"),
    ("Pharma", "PHARMA"),
    ("Pharma", "LAB"),
    ("Healthcare", "HOSPITAL"),
    ("FMCG", "CONSUMER"),
    ("FMCG", "FOODS"),
    ("Real Estate", "REALTY"),
    ("Real Estate", "PROPERTY"),
    ("Capital Goods", "ENGINEER"),
    ("Capital Goods", "INFRA"),
    ("Defence", "DEFENCE"),
    ("Defence", "AEROSPACE"),
    ("Chemicals", "CHEM"),
    ("Textiles", "TEXTILE"),
    ("Retail", "RETAIL"),
]

_DB_PATH_ENV = "DB_PATH"
_UNIVERSE_CACHE_PATH = Path(__file__).resolve().parents[4] / "data" / "config" / "nifty50_universe.json"
_HOLDINGS_SNAPSHOT_PATH = Path(__file__).resolve().parents[4] / "data" / "zerodha" / "holdings_snapshot.json"
_NSE_EQUITY_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
_NIFTY50_EQUITY_URL = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
_MIN_ACTIONABLE_ADTV_CR = 20.0
# NSE SME is in the same CSV as regular equity â€” series SM/ST
_NSE_SME_SERIES = {"SM", "ST"}
# BSE active equity list (JSON API)
_BSE_EQUITY_URL = "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?Group=&Scripcode=&industry=&segment=Equity&status=Active"
# Deep parallel scan (yfinance IO) takes ~3-5 min for 2700 symbols; default 300s cycle
_SCAN_INTERVAL_SECONDS = int(os.environ.get("TICKER_SCAN_INTERVAL_SECONDS", "120"))
# Lowered from 8: a full-universe scan running 8 CPU-bound worker threads in the
# same process as the FastAPI/uvicorn event loop starves it of the GIL for
# minutes at a time, causing unrelated endpoints (e.g. /settings, /tickers/alerts)
# to 502/503 while a scan is in progress. 4 workers keeps scan throughput
# reasonable while leaving more headroom for the event loop to service requests.
_MAX_SCAN_WORKERS = max(1, int(os.environ.get("TICKER_SCAN_WORKERS", "4")))
_SCAN_SYMBOL_BUDGET = int(os.environ.get("TICKER_SCAN_SYMBOL_BUDGET", "0"))
_SCAN_WRITE_COMMIT_BATCH = int(os.environ.get("TICKER_SCAN_WRITE_COMMIT_BATCH", "25"))
_SCAN_FUTURE_STALL_TIMEOUT_SECONDS = int(os.environ.get("TICKER_SCAN_FUTURE_STALL_TIMEOUT_SECONDS", "12"))
_MAX_ALERT_STOCKS_PER_SCAN = int(os.environ.get("TICKER_TOP_ALERT_STOCKS_PER_SCAN", "30"))
# Feed cap raised from 30 â†’ 200: at 30, "latest alert per symbol" ranked
# critical-first could get entirely monopolized by critical-severity symbols,
# hiding every high/medium alert from the UI even though they existed in the
# DB (users only ever saw "Critical: N, High: 0, Medium: 0").
_MAX_ALERT_STOCKS_FEED = int(os.environ.get("TICKER_ALERTS_FEED_TOP_STOCKS", "200"))
_SCAN_PROTECTED_RELEVANCE = float(os.environ.get("TICKER_SCAN_PROTECTED_RELEVANCE", "120"))
_SCAN_PROTECTED_EVENT_HOURS = float(os.environ.get("TICKER_SCAN_PROTECTED_EVENT_HOURS", "48"))

_NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,text/csv,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
_LOGGER = logging.getLogger(__name__)

_ALERT_SIGNALS = {
    "BUY",
    "SELL",
    "BREAKOUT",
    "BREAKDOWN",
    "BUY WATCH",
    "BOOK PROFIT WATCH",
    "AVERAGE WATCH",
    "RESULT ALERT",
    "NEWS ALERT",
    "SUPPORT REACHED",
    "RESISTANCE REACHED",
    "HIGH RISK",
}
_ALERT_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
_TRACKED_EXIT_SIGNALS = {"SELL", "BREAKDOWN", "HIGH RISK", "BOOK PROFIT WATCH"}

_SIGNAL_PRIORITY = {
    "HIGH RISK": 10,
    "BREAKDOWN": 9,
    "BREAKOUT": 8,
    "SELL": 7,
    "BUY": 7,
    "RESISTANCE REACHED": 6,
    "SUPPORT REACHED": 6,
    "RESULT ALERT": 5,
    "NEWS ALERT": 5,
    "BOOK PROFIT WATCH": 4,
    "BUY WATCH": 4,
    "AVERAGE WATCH": 4,
    "WATCH": 2,
}

_scanner_started = False
_scanner_lock = threading.Lock()
_manual_scan_lock = threading.Lock()
_scan_execution_lock = threading.Lock()
_db_initialized = False
_db_init_lock = threading.Lock()
_scanner_state = {
    "running": False,
    "lastRunAt": None,
    "lastDurationMs": 0,
    "lastError": None,
    "currentSymbol": None,
    "blockedSymbols": [],
    "symbolsProcessed": 0,
    "symbolsTotal": 0,
    "nextRunAt": None,
    "resumeFrom": 0,
    "phase": "idle",
}

_sse_alert_queue: list[dict] = []
_sse_queue_lock = threading.Lock()
_SSE_MAX_QUEUE = 500
_SCAN_PROGRESS_RUN_ID = 1
_SCAN_ALGORITHM_VERSION = 3
_scan_generation = 0
_scan_generation_lock = threading.Lock()


def push_sse_alert(alert: dict) -> None:
    with _sse_queue_lock:
        alert_key = _normalize_for_dedup(alert.get("companyName") or alert.get("symbol") or "")
        if alert_key:
            _sse_alert_queue[:] = [
                row
                for row in _sse_alert_queue
                if not _dedup_keys_equivalent(
                    _normalize_for_dedup(row.get("companyName") or row.get("symbol") or ""),
                    alert_key,
                )
            ]
        _sse_alert_queue.append(alert)
        if len(_sse_alert_queue) > _SSE_MAX_QUEUE:
            del _sse_alert_queue[0]


def get_sse_alerts_since(since_id: int = 0) -> list[dict]:
    with _sse_queue_lock:
        return [a for a in _sse_alert_queue if int(a.get("id", 0)) > since_id]


def _infer_sector_from_name(company_name: str) -> str:
    raw = str(company_name or "").upper().strip()
    if not raw:
        return _DEFAULT_SECTOR
    compact = re.sub(r"\s+", " ", raw)
    for sector, needle in _SECTOR_NAME_HINTS:
        if needle in compact:
            return sector
    return _DEFAULT_SECTOR


def get_sector(symbol: str, company_name: str = "") -> str:
    mapped = _NSE_SECTOR_MAP.get(str(symbol).upper())
    if mapped:
        return mapped
    inferred = _infer_sector_from_name(company_name)
    return inferred if inferred else _DEFAULT_SECTOR


def _db_path() -> str:
    return _shared_db_path()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_db() -> None:
    global _db_initialized
    if _db_initialized:
        return
    with _db_init_lock:
        if _db_initialized:  # double-check after acquiring lock
            return
        path = _db_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with connect_db(path, timeout=30) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_universe (
                    symbol TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL,
                    exchange TEXT NOT NULL DEFAULT 'NSE',
                    active INTEGER NOT NULL DEFAULT 1,
                    last_analyzed_at TEXT,
                    last_signal TEXT NOT NULL DEFAULT '',
                    last_confidence REAL NOT NULL DEFAULT 0,
                    last_event_at TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_universe_listings (
                    symbol TEXT NOT NULL,
                    exchange TEXT NOT NULL,
                    company_name TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(symbol, exchange)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    alert_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    signal TEXT NOT NULL,
                    confidence REAL NOT NULL DEFAULT 0,
                    message TEXT NOT NULL,
                    event_at TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(symbol, signal, event_at)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_watchlist (
                    symbol TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL DEFAULT '',
                    exchange TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'manual',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_scan_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    symbols_scanned INTEGER NOT NULL,
                    alerts_created INTEGER NOT NULL,
                    source TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ticker_scan_progress (
                    run_id INTEGER PRIMARY KEY CHECK(run_id = 1),
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT '',
                    total_symbols INTEGER NOT NULL DEFAULT 0,
                    next_index INTEGER NOT NULL DEFAULT 0,
                    symbols_json TEXT NOT NULL DEFAULT '[]',
                    last_error TEXT NOT NULL DEFAULT '',
                    algorithm_version INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Migration: strategy_id column added for crossover alerts
            try:
                conn.execute("ALTER TABLE ticker_alerts ADD COLUMN strategy_id TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("ALTER TABLE ticker_universe ADD COLUMN last_gate_status TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("ALTER TABLE ticker_universe ADD COLUMN last_rejection_reason TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            for statement in (
                "ALTER TABLE ticker_universe ADD COLUMN last_snapshot TEXT",
                "ALTER TABLE ticker_universe ADD COLUMN current_price REAL",
                "ALTER TABLE ticker_universe ADD COLUMN day_high REAL",
                "ALTER TABLE ticker_universe ADD COLUMN day_low REAL",
                "ALTER TABLE ticker_universe ADD COLUMN day_change_pct REAL",
                "ALTER TABLE ticker_universe ADD COLUMN high_52w REAL",
                "ALTER TABLE ticker_universe ADD COLUMN low_52w REAL",
                "ALTER TABLE ticker_universe ADD COLUMN support REAL",
                "ALTER TABLE ticker_universe ADD COLUMN resistance REAL",
                "ALTER TABLE ticker_universe ADD COLUMN scan_generation INTEGER DEFAULT 0",
                "ALTER TABLE ticker_universe ADD COLUMN is_pending_rescan INTEGER DEFAULT 0",
                "ALTER TABLE ticker_scan_progress ADD COLUMN algorithm_version INTEGER NOT NULL DEFAULT 0",
                # Liquidity engine columns (migration-safe)
                "ALTER TABLE ticker_universe ADD COLUMN liquidity_score INTEGER DEFAULT NULL",
                "ALTER TABLE ticker_universe ADD COLUMN tradability_class TEXT DEFAULT NULL",
                "ALTER TABLE ticker_universe ADD COLUMN investability_class TEXT DEFAULT NULL",
                "ALTER TABLE ticker_universe ADD COLUMN liquidity_stars INTEGER DEFAULT NULL",
                "ALTER TABLE ticker_universe ADD COLUMN exit_risk INTEGER DEFAULT NULL",
                "ALTER TABLE ticker_universe ADD COLUMN adtv_cr REAL DEFAULT NULL",
            ):
                try:
                    conn.execute(statement)
                except sqlite3.OperationalError:
                    pass
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ticker_alerts_created_at ON ticker_alerts(created_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ticker_universe_active ON ticker_universe(active, symbol)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ticker_alerts_strategy ON ticker_alerts(symbol, strategy_id, event_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ticker_universe_gate ON ticker_universe(active, last_gate_status, last_confidence DESC)")
            conn.commit()
        _db_initialized = True


def _fallback_universe() -> list[dict]:
    return [
        {"symbol": symbol, "companyName": symbol, "exchange": "NSE", "assetType": "STOCK"}
        for symbol in sorted(NIFTY50_SYMBOLS)
    ]


def _seed_universe_rows() -> list[dict]:
    return _fallback_universe()


def _fetch_nifty50_equities() -> list[dict]:
    request = urllib.request.Request(_NIFTY50_EQUITY_URL, headers=_NSE_HEADERS)
    with urllib.request.urlopen(request, timeout=8) as response:
        payload = response.read().decode("utf-8", errors="replace")
    return parse_nifty50_constituents(payload)


_NON_EQUITY_UNIVERSE_KEYWORDS = {
    "ETF",
    "LIQUID",
    "GOLD",
    "SILVER",
    "BEES",
    "NIFTY",
    "SENSEX",
    "BANKEX",
    "CPSE",
    "PSU",
    "INDEX",
    "FUND",
    "REIT",
    "INVIT",
    "BOND",
    "GSEC",
    "SDL",
    "TREASURY",
    # "SECURITIES" removed — too broad (falsely excludes e.g. HDFC Securities, Motilal Securities).
    # GS-prefix government securities are now caught by the _GS_SECURITY_RE pattern below.
}


_GS_SECURITY_RE = None

def _is_excluded_non_equity_instrument(symbol: object, company_name: object) -> bool:
    import re as _re
    global _GS_SECURITY_RE
    if _GS_SECURITY_RE is None:
        # Government security symbols: GS06NOV61, GS07APR27, 6.79GS2034, etc.
        _GS_SECURITY_RE = _re.compile(r'^GS\d|\dGS\d|^\d+\.\d+GS')

    symbol_text = str(symbol or "").strip().upper()
    company_text = str(company_name or "").strip().upper()
    searchable = f"{symbol_text} {company_text}"

    # Common NAV pseudo-symbols and SME/BE series suffixes should never be scanned
    # as regular equities.
    if symbol_text.endswith("NAV"):
        return True
    if symbol_text.endswith("-BE") or symbol_text.endswith("-SM") or symbol_text.endswith("-ST"):
        return True

    # Government securities: GS06NOV61, GS07APR27, 6.79GS2034, etc.
    if _GS_SECURITY_RE.search(symbol_text):
        return True
    # Company name signals: GOI = Government of India bonds
    if " GOI " in company_text or company_text.startswith("GOI ") or company_text.endswith(" GOI"):
        return True

    return any(keyword in searchable for keyword in _NON_EQUITY_UNIVERSE_KEYWORDS)


def _fetch_nse_equities() -> list[dict]:
    req = urllib.request.Request(_NSE_EQUITY_URL, headers=_NSE_HEADERS)
    with urllib.request.urlopen(req, timeout=8) as response:
        text = response.read().decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(text))
    rows: list[dict] = []

    for row in reader:
        norm = {str(k).strip(): str(v).strip() for k, v in row.items() if k}

        symbol = norm.get("SYMBOL", "").upper()
        company = norm.get("NAME OF COMPANY", "")
        series = norm.get("SERIES", "").upper()

        if not symbol:
            continue

        # Only regular equity series
        if series != "EQ":
            continue

        if _is_excluded_non_equity_instrument(symbol, company):
            continue

        rows.append(
            {
                "symbol": symbol,
                "companyName": company or symbol,
                "exchange": "NSE",
                "assetType": "STOCK",
            }
        )

    return rows

def _fetch_bse_equities() -> list[dict]:
    """Fetch BSE active equity list. BSE API requires a browser session cookie â€” seed it first."""
    import json as _json
    import http.cookiejar

    bse_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.bseindia.com/",
    }
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    # Visit BSE home to seed session cookies â€” the data API rejects cookieless requests
    try:
        opener.open(urllib.request.Request("https://www.bseindia.com/", headers=bse_headers), timeout=10)
    except Exception:
        pass
    req = urllib.request.Request(_BSE_EQUITY_URL, headers=bse_headers)
    with opener.open(req, timeout=6) as response:
        raw = response.read()
    stripped = raw.strip()
    if not (stripped.startswith(b"{") or stripped.startswith(b"[")):
        raise ValueError(f"BSE API returned non-JSON ({len(raw)} bytes): {raw[:120]!r}")
    payload = _json.loads(raw.decode("utf-8", errors="replace"))
    # API can return {"Table": [...]} or a direct array [...]; field names vary by endpoint version
    table: list = payload if isinstance(payload, list) else (payload.get("Table") or payload.get("table") or [])
    rows = []
    for entry in table:
        code = str(entry.get("SCRIP_CD") or entry.get("Scrip_Cd") or entry.get("scripcode") or "").strip()
        name = str(entry.get("Scrip_Name") or entry.get("SCRIP_NAME") or entry.get("FinInstName") or entry.get("LONG_COMP_NAME") or code).strip()
        if not code or not code.isdigit():
            continue
        if _is_excluded_non_equity_instrument(code, name):
            continue
        rows.append({"symbol": code, "companyName": name, "exchange": "BSE"})
    return rows


def _load_universe_cache() -> list[dict] | None:
    if not _UNIVERSE_CACHE_PATH.exists():
        return None
    try:
        payload = json.loads(_UNIVERSE_CACHE_PATH.read_text(encoding="utf-8"))
        built_at = finite_or(payload.get("builtAt"), 0)
        max_age = int(os.environ.get("NSE_UNIVERSE_CACHE_TTL_SECONDS", str(24 * 60 * 60)))
        if time.time() - built_at > max_age:
            return None
        rows = payload.get("rows") or []
        if not isinstance(rows, list):
            return None
        valid_rows = [
            row for row in rows
            if isinstance(row, dict)
            and not _is_excluded_non_equity_instrument(row.get("symbol"), row.get("companyName"))
            and str(row.get("exchange") or "NSE").strip().upper() == "NSE"
        ]
        if payload.get("universe") != "NIFTY50":
            valid_rows = [
                row
                for row in valid_rows
                if str(row.get("symbol") or "").strip().upper() in NIFTY50_SYMBOLS
            ]
        return valid_rows[:50] or None
    except Exception:
        return None


def _save_universe_cache(rows: list[dict]) -> None:
    try:
        _UNIVERSE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {"builtAt": time.time(), "universe": "NIFTY50", "rows": rows}
        _UNIVERSE_CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
    except Exception:
        pass


def _fetch_kite_equities() -> list[dict]:
    """
    Build the ticker universe from Zerodha's instrument list, but include
    only normal equity stocks. ETFs, mutual funds, bonds, REITs, InvITs,
    indices and other non-stock instruments are excluded.
    """
    from src.services import offline_data_store as _ods

    rows: list[dict] = []

    # Process BSE first, NSE second: for cross-listed alpha symbols (same tradingsymbol
    # in both files), NSE wins the last-write and ticker_universe.exchange = 'NSE'.
    for exch in ("BSE", "NSE"):
        if not _ods.instruments_are_fresh(exch):
            _ods.download_instruments(exch)

        instruments = _ods.load_instruments(exch)

        for inst in instruments:
            symbol = str(inst.get("symbol", "")).strip().upper()
            company = str(inst.get("companyName", "")).strip().upper()

            if not symbol:
                continue

            if _is_excluded_non_equity_instrument(symbol, company):
                continue

            rows.append(inst)

    return rows


def sync_ticker_universe(force_refresh: bool = False) -> dict:
    _ensure_db()
    rows: list[dict] = []
    source = "nse_nifty50"
    allow_stale_deactivation = True

    if not force_refresh:
        cached = _load_universe_cache()
        if cached:
            rows = cached
            source = "nse_nifty50_cache"

    if not rows:
        try:
            rows = _fetch_nifty50_equities()
            source = "nse_nifty50"
            _save_universe_cache(rows)
        except Exception as exc:
            _LOGGER.warning("NSE NIFTY 50 constituents unavailable; using static fallback: %s", exc)
            rows = _seed_universe_rows()
            source = "static_nifty50_fallback"

    if not rows:
        rows = _seed_universe_rows()
        source = "static_nifty50_fallback"
    rows = [
        row
        for row in rows
        if str(row.get("symbol") or "").strip().upper()
        and str(row.get("exchange") or "NSE").strip().upper() == "NSE"
    ][:50]
    if not rows:
        raise RuntimeError("NIFTY 50 universe is empty; refusing to retain a broader scanner universe")

    now_iso = _now_iso()
    incoming_symbols_set = {row["symbol"] for row in rows}
    incoming_listing_set = {
        (str(row.get("symbol") or "").strip().upper(), str(row.get("exchange") or "NSE").strip().upper())
        for row in rows
        if str(row.get("symbol") or "").strip()
    }

    update_exchange_on_conflict = True

    with connect_db(_db_path(), timeout=30) as conn:
        if force_refresh:
            conn.execute("UPDATE ticker_universe SET active = 0, updated_at = ?", (now_iso,))
            conn.execute("UPDATE ticker_universe_listings SET active = 0")

        for row in rows:
            row_symbol = str(row.get("symbol") or "").strip().upper()
            row_company = str(row.get("companyName") or row_symbol)
            row_exchange = str(row.get("exchange") or "NSE").strip().upper()
            if not row_symbol:
                continue

            if update_exchange_on_conflict:
                conn.execute(
                    """
                    INSERT INTO ticker_universe
                    (symbol, company_name, exchange, active, updated_at)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(symbol) DO UPDATE SET
                        company_name = excluded.company_name,
                        exchange = excluded.exchange,
                        active = 1,
                        updated_at = excluded.updated_at
                    """,
                    (row_symbol, row_company, row_exchange, now_iso),
                )
            # Maintain a per-exchange listings table so cross-listed symbols
            # are counted in both exchanges instead of collapsing to one row.
            conn.execute(
                """
                INSERT INTO ticker_universe_listings
                (symbol, exchange, company_name, active, updated_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(symbol, exchange) DO UPDATE SET
                    company_name = excluded.company_name,
                    active = 1,
                    updated_at = excluded.updated_at
                """,
                (row_symbol, row_exchange, row_company, now_iso),
            )

        if allow_stale_deactivation:
            db_symbols = [r[0] for r in conn.execute("SELECT symbol FROM ticker_universe").fetchall()]
            stale = [(now_iso, sym) for sym in db_symbols if sym not in incoming_symbols_set]
            if stale:
                conn.executemany(
                    "UPDATE ticker_universe SET active = 0, updated_at = ? WHERE symbol = ?",
                    stale,
                )

            if not (force_refresh and update_exchange_on_conflict):
                db_listings = conn.execute(
                    "SELECT symbol, exchange FROM ticker_universe_listings WHERE active = 1"
                ).fetchall()
                stale_listings = [
                    (now_iso, sym, exch)
                    for sym, exch in db_listings
                    if (str(sym or "").upper(), str(exch or "").upper()) not in incoming_listing_set
                ]
                if stale_listings:
                    conn.executemany(
                        """
                        UPDATE ticker_universe_listings
                        SET active = 0, updated_at = ?
                        WHERE symbol = ? AND exchange = ?
                        """,
                        stale_listings,
                    )

        active_count = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1").fetchone()[0]
        if int(active_count or 0) <= 0:
            recovery_rows = _seed_universe_rows()
            for row in recovery_rows:
                conn.execute(
                    """
                    INSERT INTO ticker_universe
                    (symbol, company_name, exchange, active, updated_at)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(symbol) DO UPDATE SET
                        company_name = excluded.company_name,
                        active = 1,
                        updated_at = excluded.updated_at
                    """,
                    (row["symbol"], row["companyName"], row.get("exchange", "NSE"), now_iso),
                )
            active_count = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1").fetchone()[0]
            if source in {"fallback", "seed"}:
                source = "seed_recovery"
        nse_count = conn.execute(
            "SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'NSE'"
        ).fetchone()[0]
        bse_count = conn.execute(
            "SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'BSE'"
        ).fetchone()[0]
        sme_count = conn.execute(
            "SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'SME'"
        ).fetchone()[0]
        conn.commit()

    return {
        "active": int(active_count),
        "nse": int(nse_count),
        "bse": int(bse_count),
        "sme": int(sme_count),
        "total": len(rows),
        "source": source,
    }


# Only truly actionable signals generate alerts â€” informational/watch variants do not
_ALERT_SIGNALS = {"BUY", "SELL", "BREAKOUT", "BREAKDOWN", "HIGH RISK"}
_ACTIONABLE_CONFIDENCE_FLOOR = 0.80   # raised: requires strong multi-factor confluence
_INFORMATIONAL_CONFIDENCE_FLOOR = 0.72
_ACTIONABLE_CONFIDENCE_RELAX_MAX = 0.08
_ACTIONABLE_CONFIDENCE_TIGHTEN_MAX = 0.04
_BREAKOUT_VOLUME_FLOOR = 1.5
_BREAKOUT_VOLUME_RELAX_MAX = 0.30
_BREAKOUT_VOLUME_TIGHTEN_MAX = 0.30
_PARTIAL_CONFIDENCE_MARGIN = 0.04
_PARTIAL_VOLUME_MARGIN = 0.20


def _severity_for_signal(signal: str, confidence: float) -> str:
    s = signal.upper()
    if s in {"BREAKOUT", "BREAKDOWN"} and confidence >= 0.82:
        return "critical"
    if s in {"HIGH RISK", "BREAKDOWN", "BREAKOUT"}:
        return "high"
    if s in {"BUY", "SELL"} and confidence >= 0.75:
        return "high"
    if confidence >= 0.85:
        return "high"
    if confidence >= 0.65:
        return "medium"
    return "low"


def _build_evidence_snippet(tech: dict, signal: str, confidence: float) -> str:
    """Build a compact, data-rich evidence string for an alert message.

    Example output:
      "BREAKOUT (89%). Rs 482 (+2.1%). RSI 61. Vol x2.3. MACD+. SMA 20>50. S:470 R:500."
    Stays under 300 characters so the caller can append gate/downgrade notes.
    """
    price_info = tech.get("price") or {}
    indicators = tech.get("indicators") or {}
    levels = tech.get("levels") or {}

    conf_pct = round(confidence * 100)
    parts: list[str] = [f"{signal} ({conf_pct}%)."]

    # Price + day change
    price = price_info.get("current")
    pct_ch = price_info.get("pctChange")
    if price:
        sign = "+" if (pct_ch or 0) >= 0 else ""
        pct_str = f" ({sign}{pct_ch:.1f}%)" if pct_ch is not None else ""
        parts.append(f"Rs {price}{pct_str}.")

    live_quote = tech.get("liveQuote") or {}
    live_ltp = live_quote.get("ltp")
    if live_ltp:
        live_source = str(live_quote.get("source") or "live").replace("_", " ")
        diff_pct = live_quote.get("ltpDiffPct")
        snapshot_ltp = live_quote.get("snapshotLtp")
        if diff_pct is not None and snapshot_ltp not in (None, 0, 0.0):
            parts.append(f"Live Rs {live_ltp} ({diff_pct:+.1f}% vs snapshot).")
        else:
            parts.append(f"Live Rs {live_ltp} via {live_source}.")

    # Trend direction
    trend = tech.get("trend")
    if trend:
        parts.append(f"Trend: {trend}.")

    # RSI
    rsi = indicators.get("rsi")
    if rsi is not None:
        parts.append(f"RSI {round(rsi)}.")

    # Volume ratio
    vol = indicators.get("volumeRatio")
    if vol is not None and vol >= 0.1:
        parts.append(f"Vol x{vol:.1f}.")

    # MACD direction
    macd = indicators.get("macd") or {}
    hist = macd.get("histogram")
    if hist is not None:
        parts.append("MACD+." if hist > 0 else "MACD-.")

    # SMA alignment
    sma20 = indicators.get("sma20")
    sma50 = indicators.get("sma50")
    sma200 = indicators.get("sma200")
    cur = price_info.get("current")
    if cur and sma20 and sma50 and sma200:
        if sma20 > sma50 > sma200:
            parts.append("SMA 20>50>200.")
        elif sma20 > sma50:
            parts.append("SMA 20>50.")
    elif cur and sma200:
        if float(cur) > float(sma200):
            parts.append("Above SMA200.")

    # Support / Resistance
    sup = levels.get("support")
    res = levels.get("resistance")
    if sup and res:
        parts.append(f"S:{sup} R:{res}.")
    elif sup:
        parts.append(f"S:{sup}.")
    elif res:
        parts.append(f"R:{res}.")

    return " ".join(parts)[:300]


def _alert_confidence_floor(signal: str, params: dict | None = None) -> float:
    runtime_params = get_runtime_params() if params is None else get_runtime_params() | params
    return (
        float(runtime_params["actionable_confidence_floor"])
        if signal.upper() in _ALERT_SIGNALS
        else float(runtime_params["informational_confidence_floor"])
    )


def _atr_pct_from_tech(tech: dict) -> float:
    price = float((tech.get("price") or {}).get("current") or 0)
    atr = float((tech.get("indicators") or {}).get("atr") or 0)
    if price <= 0 or atr <= 0:
        return 0.0
    return atr / price


def _adaptive_confidence_floor(signal: str, tech: dict, params: dict | None = None) -> float:
    runtime_params = get_runtime_params() if params is None else get_runtime_params() | params
    base = _alert_confidence_floor(signal, params=runtime_params)
    if signal.upper() not in _ALERT_SIGNALS:
        return base
    atr_pct = _atr_pct_from_tech(tech)
    if atr_pct <= 0:
        return base
    adjustment = max(
        -float(runtime_params["actionable_confidence_relax_max"]),
        min(float(runtime_params["actionable_confidence_tighten_max"]), (0.03 - atr_pct) * 2.0),
    )
    return round(max(0.68, min(0.90, base + adjustment)), 4)


def _adaptive_volume_floor(signal: str, tech: dict, params: dict | None = None) -> float:
    if signal.upper() not in {"BREAKOUT", "BREAKDOWN"}:
        return 1.0
    runtime_params = get_runtime_params() if params is None else get_runtime_params() | params
    base_floor = float(runtime_params["breakout_volume_floor"])
    atr_pct = _atr_pct_from_tech(tech)
    if atr_pct <= 0:
        return base_floor
    adjustment = max(
        -float(runtime_params["breakout_volume_relax_max"]),
        min(float(runtime_params["breakout_volume_tighten_max"]), (0.03 - atr_pct) * 10.0),
    )
    return round(max(1.2, min(1.8, base_floor + adjustment)), 2)


def _watch_signal_for(signal: str) -> str:
    upper = signal.upper()
    if upper in {"BUY", "BREAKOUT"}:
        return "BUY WATCH"
    if upper in {"SELL", "BREAKDOWN", "HIGH RISK"}:
        return "BOOK PROFIT WATCH"
    return "WATCH"


def _partial_gate_watch_signal(
    signal: str,
    reasons: list[str],
    confidence: float,
    conf_floor: float,
    vol_ratio: float,
    volume_floor: float,
    trend_aligned: bool,
    signal_changed: bool,
    params: dict | None = None,
) -> str | None:
    runtime_params = get_runtime_params() if params is None else get_runtime_params() | params
    upper = signal.upper()
    if upper not in {"BUY", "SELL", "BREAKOUT", "BREAKDOWN"}:
        return None
    if not signal_changed or not trend_aligned or not reasons:
        return None
    if any(reason not in {"confidence_below_threshold", "volume_below_threshold"} for reason in reasons):
        return None
    confidence_near = "confidence_below_threshold" not in reasons or confidence >= (
        conf_floor - float(runtime_params["partial_confidence_margin"])
    )
    volume_near = "volume_below_threshold" not in reasons or vol_ratio >= (
        volume_floor - float(runtime_params["partial_volume_margin"])
    )
    if confidence_near and volume_near:
        return _watch_signal_for(upper)
    return None


def _gate_message_suffix(reasons: list[str], confidence: float, conf_floor: float, vol_ratio: float, volume_floor: float) -> str:
    parts: list[str] = []
    if "confidence_below_threshold" in reasons:
        parts.append(f"confidence {confidence:.2f} < adaptive floor {conf_floor:.2f}")
    if "volume_below_threshold" in reasons:
        parts.append(f"volume {vol_ratio:.2f}x < adaptive floor {volume_floor:.2f}x")
    if "trend_misaligned" in reasons:
        parts.append("trend misaligned")
    if "adverse_day_move" in reasons:
        parts.append("stock fell on entry day — downgraded to watch")
    if "fresh_sell_crossover" in reasons:
        parts.append("fresh sell crossover present")
    if "circuit_limit" in reasons:
        parts.append("at circuit limit — no tradeable intraday range (illiquid)")
    if "insufficient_history" in reasons:
        parts.append("insufficient price history for a reliable signal")
    return "; ".join(parts)


def _normalize_for_dedup(name: str) -> str:
    """Normalise a company name to a collision key for cross-symbol dedup."""
    text = re.sub(r"[^a-z0-9\s]", "", str(name or "").lower())
    # Remove legal suffixes as whole words only (avoids "corp" eating "corporation")
    text = re.sub(
        r"\b(limited|limite|corporation|corp|ltd|pvt|private|incorporated|inc|llp|llc|industries|industry)\b",
        "",
        text,
    )
    return " ".join(text.split())


def _dedup_keys_equivalent(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    # Handle truncated/full-name pairs such as:
    # "datiware" <-> "datiware maritime infra"
    if len(left) >= 5 and right.startswith(left):
        return True
    if len(right) >= 5 and left.startswith(right):
        return True
    return False


def _dedup_alerts_by_company(items: list[dict]) -> list[dict]:
    """Keep only the highest-quality alert per distinct company.

    Handles the common case where the same company has two DB rows —
    one from the NSE trading symbol and one from a BSE numeric scrip code —
    both appearing as separate alerts with the same company_name.
    """
    seen: dict[str, dict] = {}
    for item in items:
        key = _normalize_for_dedup(item.get("companyName") or item.get("symbol") or "")
        if not key:
            continue
        prev_key = None
        prev = None
        for candidate_key, candidate_item in seen.items():
            if _dedup_keys_equivalent(candidate_key, key):
                prev_key = candidate_key
                prev = candidate_item
                break
        if prev is None:
            seen[key] = item
        else:
            # Prefer the alert with higher confidence; break ties by recency
            if (float(item.get("confidence") or 0) > float(prev.get("confidence") or 0)) or (
                float(item.get("confidence") or 0) == float(prev.get("confidence") or 0)
                and str(item.get("createdAt") or "") > str(prev.get("createdAt") or "")
            ):
                seen[prev_key or key] = item
    return list(seen.values())


def _gate_number(value) -> float | None:
    """A finite number, or None when the input is missing / not numeric (the alert gate fails closed on None)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def _evaluate_alert_gate(
    signal: str,
    confidence: float,
    tech: dict,
    prev_signal: str,
    params: dict | None = None,
) -> dict:
    upper = str(signal or "").upper()
    runtime_params = get_runtime_params() if params is None else get_runtime_params() | params
    conf_floor = _adaptive_confidence_floor(upper, tech, params=params)
    volume_floor = _adaptive_volume_floor(upper, tech, params=params)
    tech = tech or {}
    tech_trend = str(tech.get("trend") or "").strip().upper()
    # C6 / X-red2: the gate fails CLOSED. A missing volumeRatio / trend / pctChange / price used to default to a
    # passing value (volumeRatio 1.0, empty trend = aligned, pctChange 0), so a BUY passed on no evidence.
    raw_vol_ratio = _gate_number((tech.get("indicators") or {}).get("volumeRatio"))
    raw_pct_change = _gate_number((tech.get("price") or {}).get("pctChange"))
    raw_price = _gate_number((tech.get("price") or {}).get("current"))
    missing_inputs = [
        name for name, missing in (
            ("volumeRatio", raw_vol_ratio is None),
            ("trend", tech_trend in ("", "UNKNOWN", "NONE")),
            ("pctChange", raw_pct_change is None),
            ("price", raw_price is None or raw_price <= 0.0),
        ) if missing
    ]
    vol_ratio = raw_vol_ratio if raw_vol_ratio is not None else 0.0
    pct_change = raw_pct_change if raw_pct_change is not None else 0.0


    # Derive intraday range and liquidity for circuit-limit detection
    price_info = (tech or {}).get("price") or {}
    day_high = float(price_info.get("dayHigh") or 0.0)
    day_low = float(price_info.get("dayLow") or 0.0)
    current_price = float(price_info.get("current") or 0.0)
    data_points = int((tech or {}).get("dataPoints") or 0)
    avg_vol_20d = float((tech or {}).get("avgVolume20d") or 0.0)
    adtv_cr = (avg_vol_20d * current_price / 1e7) if current_price > 0 else 0.0
    intraday_spread_pct = (
        (day_high - day_low) / current_price * 100.0
        if current_price > 0.0 and day_high > 0.0 and day_low > 0.0
        else 999.0
    )
    # Upper/lower circuit: essentially no tradeable range today AND illiquid stock
    at_circuit = intraday_spread_pct < 0.5 and adtv_cr < 1.0
    sell_crossovers = [
        crossover
        for crossover in ((tech or {}).get("freshCrossovers") or [])
        if str(crossover.get("signal") or "").upper() == "SELL"
    ]
    signal_changed = upper != str(prev_signal or "").upper()
    trend_aligned = not (
        (upper in ("BUY", "BREAKOUT") and tech_trend == "BEARISH") or
        (upper in ("SELL", "BREAKDOWN") and tech_trend == "BULLISH")
    )

    reasons: list[str] = []
    if upper in _ALERT_SIGNALS:
        if missing_inputs:
            reasons.append("inputs_missing")
        if confidence < conf_floor:
            reasons.append("confidence_below_threshold")
        if upper in {"BUY", "SELL", "BREAKOUT", "BREAKDOWN"} and adtv_cr < _MIN_ACTIONABLE_ADTV_CR:
            reasons.append("liquidity_below_minimum_adtv")
        if upper in {"BREAKOUT", "BREAKDOWN"} and vol_ratio < volume_floor:
            reasons.append("volume_below_threshold")
        if not trend_aligned:
            reasons.append("trend_misaligned")
        if upper in {"BUY", "BREAKOUT"} and pct_change <= float(runtime_params["entry_adverse_day_watch_pct"]):
            reasons.append("adverse_day_move")
        if upper in {"BUY", "BREAKOUT"} and sell_crossovers:
            reasons.append("fresh_sell_crossover")
        # Hard reject: upper/lower circuit — stock has no tradeable intraday range and is illiquid
        if upper in {"BUY", "BREAKOUT"} and at_circuit:
            reasons.append("circuit_limit")
        # Hard reject only when we have explicit short-history evidence.
        # Missing dataPoints from lightweight test doubles should not block alerts.
        if upper in {"BUY", "BREAKOUT", "SELL", "BREAKDOWN"} and 0 < data_points < 20:
            reasons.append("insufficient_history")

    downgraded_signal = _partial_gate_watch_signal(
        upper, reasons, confidence, conf_floor, vol_ratio, volume_floor, trend_aligned, signal_changed, params=params
    )
    if "inputs_missing" in reasons:
        downgraded_signal = None           # fail closed: no alert of any kind (not even a WATCH) on missing inputs

    # Adverse day with good confidence: downgrade to BUY WATCH rather than reject.
    # A -2% to -5% daily drop is a warning flag, not a full block, when everything else checks out.
    if (
        not downgraded_signal
        and upper in {"BUY", "BREAKOUT"}
        and "adverse_day_move" in reasons
        and pct_change > float(runtime_params.get("entry_adverse_day_block_pct", -5.0))
        and confidence >= conf_floor
        and set(reasons) == {"adverse_day_move"}
    ):
        downgraded_signal = _watch_signal_for(upper)

    if upper not in _ALERT_SIGNALS:
        gate_status = "skipped"
    elif not reasons:
        gate_status = "passed"
    elif downgraded_signal:
        gate_status = "downgraded"
    else:
        gate_status = "rejected"

    return {
        "gateStatus": gate_status,
        "reasons": reasons,
        "reasonText": ",".join(reasons),
        "confidenceFloor": conf_floor,
        "volumeFloor": volume_floor,
        "volumeRatio": vol_ratio,
        "trendAligned": trend_aligned,
        "signalChanged": signal_changed,
        "downgradedSignal": downgraded_signal,
        "messageSuffix": _gate_message_suffix(reasons, confidence, conf_floor, vol_ratio, volume_floor),
    }


def _latest_event_map(conn: sqlite3.Connection) -> dict[str, dict]:
    try:
        rows = conn.execute(
            """
            SELECT m.symbol, m.impact, m.confidence, m.captured_at, m.headline
            FROM market_events m
            JOIN (
                SELECT symbol, MAX(captured_at) AS max_captured_at
                FROM market_events
                GROUP BY symbol
            ) latest
            ON latest.symbol = m.symbol AND latest.max_captured_at = m.captured_at
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    out = {}
    for symbol, impact, confidence, captured_at, headline in rows:
        out[str(symbol)] = {
            "signal": str(impact or "").upper(),
            "confidence": float(confidence or 0),
            "capturedAt": str(captured_at or ""),
            "headline": str(headline or ""),
        }
    return out


def _latest_stock_object_map(conn: sqlite3.Connection) -> dict[str, dict]:
    try:
        rows = conn.execute(
            """
            SELECT symbol, latest_signal, event_count, last_seen_at
            FROM stock_objects
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    out = {}
    for symbol, latest_signal, event_count, last_seen_at in rows:
        out[str(symbol)] = {
            "signal": str(latest_signal or "").upper(),
            "eventCount": int(event_count or 0),
            "lastSeenAt": str(last_seen_at or ""),
        }
    return out


def _derive_signal(event: dict | None, stock: dict | None) -> tuple[str, float, str | None]:
    if event:
        signal = str(event.get("signal") or "WATCH").upper()
        confidence = float(event.get("confidence") or 0)
        return (signal or "WATCH", max(confidence, 0.35), event.get("capturedAt"))

    if stock:
        signal = str(stock.get("signal") or "WATCH").upper()
        base_conf = 0.3 + min(0.4, finite_or(stock.get("eventCount"), 0) * 0.02)
        return (signal or "WATCH", max(base_conf, 0.35), stock.get("lastSeenAt") or None)

    return ("WATCH", 0.2, None)


def _iso_to_epoch(value: str | None) -> float:
    if not value:
        return 0.0
    text = str(value).strip()
    if not text:
        return 0.0
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def _relevance_score(last_signal: str, confidence: float, last_event_at: str | None) -> float:
    signal_weight = float(_SIGNAL_PRIORITY.get(str(last_signal or "WATCH").upper(), 1))
    confidence_weight = max(0.0, min(1.0, float(confidence))) * 100.0
    event_ts = _iso_to_epoch(last_event_at)
    recency_weight = 0.0
    if event_ts > 0:
        age_hours = max(0.0, (time.time() - event_ts) / 3600.0)
        recency_weight = max(0.0, 40.0 - min(40.0, age_hours))
    return round(signal_weight * 10.0 + confidence_weight + recency_weight, 2)


def _load_portfolio_symbols() -> set[str]:
    symbols: set[str] = set()
    # Discover all portfolio snapshot files: the primary one + any per-portfolio ones.
    data_dir = _HOLDINGS_SNAPSHOT_PATH.parent
    snapshot_files = [_HOLDINGS_SNAPSHOT_PATH] + list(data_dir.glob("holdings_snapshot_*.json"))
    for snap_path in snapshot_files:
        try:
            payload = json.loads(snap_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        holdings = payload.get("holdings", payload) if isinstance(payload, dict) else payload
        if not isinstance(holdings, list):
            continue
        for holding in holdings:
            if not isinstance(holding, dict):
                continue
            quantity = holding.get("quantity")
            if quantity is not None:
                try:
                    if float(quantity) <= 0:
                        continue
                except (TypeError, ValueError):
                    continue
            symbol = str(holding.get("symbol") or holding.get("tradingsymbol") or "").strip().upper()
            if symbol:
                symbols.add(symbol)
    return symbols


def _load_watchlist_symbols(conn: sqlite3.Connection | None = None) -> set[str]:
    owns_conn = conn is None
    target_conn = conn or connect_db(_db_path(), timeout=30)
    try:
        rows = target_conn.execute("SELECT symbol FROM ticker_watchlist").fetchall()
    except sqlite3.OperationalError:
        return set()
    finally:
        if owns_conn:
            target_conn.close()
    symbols: set[str] = set()
    for row in rows:
        sym = str(row[0] or "").strip().upper()
        if sym:
            symbols.add(sym)
    return symbols


def _load_tracked_symbols(conn: sqlite3.Connection | None = None) -> set[str]:
    return _load_portfolio_symbols().union(_load_watchlist_symbols(conn))


def list_ticker_watchlist() -> dict:
    _ensure_db()
    portfolio_symbols = _load_portfolio_symbols()
    with connect_db(_db_path(), timeout=30) as conn:
        rows = conn.execute(
            """
            SELECT w.symbol, w.company_name, w.exchange, w.source, w.created_at, w.updated_at,
                   COALESCE(u.company_name, w.company_name, w.symbol) AS resolved_company_name,
                   COALESCE(u.exchange, w.exchange, '') AS resolved_exchange
            FROM ticker_watchlist w
            LEFT JOIN ticker_universe u
              ON UPPER(TRIM(u.symbol)) = UPPER(TRIM(w.symbol))
            ORDER BY w.updated_at DESC, w.symbol ASC
            """
        ).fetchall()
    items = []
    for row in rows:
        symbol = str(row[0] or "").strip().upper()
        if not symbol:
            continue
        items.append(
            {
                "symbol": symbol,
                "companyName": str(row[6] or row[1] or symbol),
                "exchange": str(row[7] or row[2] or ""),
                "source": str(row[3] or "manual"),
                "createdAt": str(row[4] or ""),
                "updatedAt": str(row[5] or ""),
                "trackedByPortfolio": symbol in portfolio_symbols,
            }
        )
    return {"items": items, "count": len(items)}


def add_ticker_watchlist(symbol: str, source: str = "manual") -> dict:
    _ensure_db()
    symbol_text = str(symbol or "").strip().upper()
    if not symbol_text:
        return {"error": "Symbol is required."}

    now_iso = _now_iso()
    with connect_db(_db_path(), timeout=30) as conn:
        universe_row = conn.execute(
            "SELECT company_name, exchange FROM ticker_universe WHERE UPPER(TRIM(symbol)) = ? LIMIT 1",
            (symbol_text,),
        ).fetchone()
        company_name = str((universe_row[0] if universe_row else symbol_text) or symbol_text)
        exchange = str((universe_row[1] if universe_row else "") or "")
        conn.execute(
            """
            INSERT INTO ticker_watchlist(symbol, company_name, exchange, source, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                company_name = excluded.company_name,
                exchange = excluded.exchange,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (symbol_text, company_name, exchange, str(source or "manual"), now_iso, now_iso),
        )
        conn.commit()

    payload = list_ticker_watchlist()
    return {"added": True, "symbol": symbol_text, **payload}


def remove_ticker_watchlist(symbol: str) -> dict:
    _ensure_db()
    symbol_text = str(symbol or "").strip().upper()
    if not symbol_text:
        return {"error": "Symbol is required."}
    with connect_db(_db_path(), timeout=30) as conn:
        conn.execute("DELETE FROM ticker_watchlist WHERE UPPER(TRIM(symbol)) = ?", (symbol_text,))
        removed = conn.total_changes > 0
        conn.commit()
    payload = list_ticker_watchlist()
    return {"removed": removed, "symbol": symbol_text, **payload}


def _scan_priority(row: tuple, portfolio_symbols: set[str]) -> tuple:
    symbol, _company_name, _exchange, _active, last_analyzed_at, last_signal, last_confidence, last_event_at = row
    is_portfolio = symbol in portfolio_symbols
    relevance = _relevance_score(last_signal or "WATCH", float(last_confidence or 0), last_event_at)
    analyzed_ts = _iso_to_epoch(last_analyzed_at)
    staleness_bonus = 0.0
    if analyzed_ts > 0:
        staleness_hours = max(0.0, (time.time() - analyzed_ts) / 3600.0)
        staleness_bonus = min(24.0, staleness_hours)
    else:
        staleness_bonus = 48.0
    return (
        0 if is_portfolio else 1,
        -(relevance + staleness_bonus),
        str(symbol),
    )


def _prioritize_scan_rows(rows: list[tuple]) -> list[tuple]:
    portfolio_symbols = _load_portfolio_symbols()
    return sorted(rows, key=lambda row: _scan_priority(row, portfolio_symbols))


def _is_protected_scan_row(row: tuple, portfolio_symbols: set[str]) -> bool:
    symbol, _company_name, _exchange, _active, _last_analyzed_at, last_signal, last_confidence, last_event_at = row
    signal_text = str(last_signal or "WATCH").upper()
    confidence_value = float(last_confidence or 0)
    if symbol in portfolio_symbols:
        return True
    if _relevance_score(signal_text, confidence_value, last_event_at) >= _SCAN_PROTECTED_RELEVANCE:
        return True
    event_ts = _iso_to_epoch(last_event_at)
    if event_ts <= 0:
        return False
    materially_relevant = _SIGNAL_PRIORITY.get(signal_text, 0) >= 4 or confidence_value >= 0.72
    if not materially_relevant:
        return False
    age_hours = max(0.0, (time.time() - event_ts) / 3600.0)
    return age_hours <= _SCAN_PROTECTED_EVENT_HOURS


def _scan_sequence(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM ticker_scan_runs").fetchone()
    return int((row[0] or 0)) + 1


def _rotating_slice(rows: list[tuple], count: int, sequence: int) -> list[tuple]:
    if count <= 0 or not rows:
        return []
    ordered = sorted(rows, key=lambda row: str(row[0]))
    if count >= len(ordered):
        return ordered
    offset = ((max(1, sequence) - 1) * count) % len(ordered)
    window = ordered[offset:offset + count]
    if len(window) < count:
        window += ordered[:count - len(window)]
    return window


def _select_scan_rows(rows: list[tuple], conn: sqlite3.Connection, max_symbols: int | None = None) -> list[tuple]:
    stock_rows = [row for row in rows if not _is_excluded_non_equity_instrument(row[0], row[1])]
    ordered_rows = _prioritize_scan_rows(stock_rows)
    effective_limit = int(max_symbols) if max_symbols is not None and max_symbols > 0 else _SCAN_SYMBOL_BUDGET
    if effective_limit <= 0 or len(ordered_rows) <= effective_limit:
        return ordered_rows if max_symbols is None or max_symbols <= 0 else ordered_rows[:int(max_symbols)]

    portfolio_symbols = _load_portfolio_symbols()
    protected_rows = [row for row in ordered_rows if _is_protected_scan_row(row, portfolio_symbols)]
    if len(protected_rows) >= effective_limit:
        return protected_rows[:effective_limit]

    protected_symbols = {row[0] for row in protected_rows}
    rotating_pool = [row for row in ordered_rows if row[0] not in protected_symbols]
    remaining_slots = effective_limit - len(protected_rows)
    selected_rotating = _rotating_slice(rotating_pool, remaining_slots, _scan_sequence(conn))
    return protected_rows + selected_rotating


def _read_scan_progress(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        """
        SELECT status, started_at, updated_at, source, total_symbols, next_index, symbols_json,
               last_error, algorithm_version
        FROM ticker_scan_progress
        WHERE run_id = ?
        """,
        (_SCAN_PROGRESS_RUN_ID,),
    ).fetchone()
    if not row:
        return None
    symbols_text = str(row[6] or "[]")
    try:
        symbols = json.loads(symbols_text)
    except json.JSONDecodeError:
        symbols = []
    if not isinstance(symbols, list):
        symbols = []
    symbols = [str(sym).strip().upper() for sym in symbols if str(sym or "").strip()]
    total_symbols = max(0, int(row[4] or 0))
    next_index = max(0, min(int(row[5] or 0), total_symbols))
    return {
        "status": str(row[0] or "").lower(),
        "startedAt": str(row[1] or ""),
        "updatedAt": str(row[2] or ""),
        "source": str(row[3] or ""),
        "totalSymbols": total_symbols,
        "nextIndex": next_index,
        "symbols": symbols,
        "lastError": str(row[7] or ""),
        "algorithmVersion": int(row[8] or 0),
    }


def _write_scan_progress(
    conn: sqlite3.Connection,
    *,
    status: str,
    started_at: str,
    updated_at: str,
    source: str,
    total_symbols: int,
    next_index: int,
    symbols: list[str],
    last_error: str = "",
) -> None:
    total = max(0, int(total_symbols))
    bounded_next = max(0, min(int(next_index), total))
    payload = json.dumps([str(sym).strip().upper() for sym in symbols], ensure_ascii=True)
    conn.execute(
        """
        INSERT INTO ticker_scan_progress
        (run_id, status, started_at, updated_at, source, total_symbols, next_index, symbols_json,
         last_error, algorithm_version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            status = excluded.status,
            started_at = excluded.started_at,
            updated_at = excluded.updated_at,
            source = excluded.source,
            total_symbols = excluded.total_symbols,
            next_index = excluded.next_index,
            symbols_json = excluded.symbols_json,
            last_error = excluded.last_error,
            algorithm_version = excluded.algorithm_version
        """,
        (
            _SCAN_PROGRESS_RUN_ID,
            str(status or "running"),
            str(started_at or _now_iso()),
            str(updated_at or _now_iso()),
            str(source or "unknown"),
            total,
            bounded_next,
            payload,
            str(last_error or "")[:400],
            _SCAN_ALGORITHM_VERSION,
        ),
    )


def _alert_candidate_score(candidate: dict) -> tuple:
    severity = str(candidate.get("severity", "low")).lower()
    signal = str(candidate.get("signal", "WATCH")).upper()
    confidence = float(candidate.get("confidence", 0.0) or 0.0)
    return (
        _ALERT_SEVERITY_RANK.get(severity, 0),
        confidence,
        float(_SIGNAL_PRIORITY.get(signal, 0)),
    )


_BACKTEST_SUPPORT_MIN_TRADES = int(os.environ.get("ALERT_BACKTEST_MIN_TRADES", "10"))
_BACKTEST_SUPPORT_MIN_WIN_RATE = float(os.environ.get("ALERT_BACKTEST_MIN_WIN_RATE", "0.5"))


def _load_strategy_performance_map(conn: sqlite3.Connection) -> dict[str, dict]:
    try:
        rows = conn.execute(
            """
            SELECT strategy_name, total_trades, win_rate, sharpe
            FROM strategy_performance
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return {}

    metrics: dict[str, dict] = {}
    for strategy_name, total_trades, win_rate, sharpe in rows:
        key = str(strategy_name or "").strip().upper()
        if not key:
            continue
        metrics[key] = {
            "totalTrades": int(total_trades or 0),
            "winRate": float(win_rate or 0.0),
            "sharpe": float(sharpe or 0.0),
        }
    return metrics


def _resolve_backtest_support(signal: str, perf_map: dict[str, dict]) -> dict:
    key = str(signal or "").strip().upper()
    row = perf_map.get(key)
    if not row:
        return {
            "status": "unknown",
            "supported": None,
            "minTrades": _BACKTEST_SUPPORT_MIN_TRADES,
            "minWinRate": _BACKTEST_SUPPORT_MIN_WIN_RATE,
            "totalTrades": 0,
            "winRate": 0.0,
            "sharpe": 0.0,
        }

    total_trades = int(row.get("totalTrades") or 0)
    win_rate = float(row.get("winRate") or 0.0)
    sharpe = float(row.get("sharpe") or 0.0)
    supported = total_trades >= _BACKTEST_SUPPORT_MIN_TRADES and win_rate >= _BACKTEST_SUPPORT_MIN_WIN_RATE
    return {
        "status": "supported" if supported else "unsupported",
        "supported": supported,
        "minTrades": _BACKTEST_SUPPORT_MIN_TRADES,
        "minWinRate": _BACKTEST_SUPPORT_MIN_WIN_RATE,
        "totalTrades": total_trades,
        "winRate": win_rate,
        "sharpe": sharpe,
    }


def _persist_alert_candidate(conn: sqlite3.Connection, candidate: dict) -> dict | None:
    symbol = str(candidate["symbol"])
    signal_text = str(candidate["signal"])
    event_at = str(candidate["eventAt"])
    strategy_id = str(candidate.get("strategyId", ""))
    if strategy_id:
        exists = conn.execute(
            "SELECT 1 FROM ticker_alerts WHERE symbol = ? AND strategy_id = ? AND event_at = ?",
            (symbol, strategy_id, event_at),
        ).fetchone()
    else:
        exists = conn.execute(
            "SELECT 1 FROM ticker_alerts WHERE symbol = ? AND signal = ? AND event_at = ?",
            (symbol, signal_text, event_at),
        ).fetchone()
    if exists:
        return None

    conn.execute(
        """
        INSERT INTO ticker_alerts
        (symbol, alert_type, severity, signal, confidence, message, event_at, created_at, strategy_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            symbol,
            candidate.get("alertType", "signal"),
            candidate.get("severity", "medium"),
            signal_text,
            float(candidate.get("confidence", 0.0) or 0.0),
            str(candidate.get("message", ""))[:400],
            event_at,
            candidate.get("createdAt", _now_iso()),
            strategy_id,
        ),
    )
    new_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    universe_row = conn.execute(
        """
        SELECT company_name, exchange, current_price, day_high, day_low, day_change_pct,
               high_52w, low_52w, support, resistance, last_analyzed_at,
               last_signal, last_confidence, last_gate_status
        FROM ticker_universe
        WHERE UPPER(TRIM(symbol)) = UPPER(TRIM(?))
        LIMIT 1
        """,
        (symbol,),
    ).fetchone()
    tracked_symbols = _load_tracked_symbols(conn)
    watchlist_symbols = _load_watchlist_symbols(conn)
    company_name = str((universe_row[0] if universe_row else None) or candidate.get("companyName") or symbol)
    current_signal = str((universe_row[11] if universe_row else None) or signal_text)
    current_confidence = float((universe_row[12] if universe_row else None) or candidate.get("confidence") or 0.0)
    current_gate_status = str((universe_row[13] if universe_row else None) or "")
    alert = {
        "id": new_id,
        "symbol": symbol,
        "companyName": company_name,
        "sector": get_sector(symbol, company_name),
        "exchange": str((universe_row[1] if universe_row else None) or candidate.get("exchange") or ""),
        "alertType": candidate.get("alertType", "signal"),
        "severity": candidate.get("severity", "medium"),
        "signal": signal_text,
        "strategyId": strategy_id,
        "confidence": round(float(candidate.get("confidence", 0.0) or 0.0), 4),
        "message": str(candidate.get("message", ""))[:400],
        "eventAt": event_at,
        "createdAt": candidate.get("createdAt", _now_iso()),
        "isTracked": symbol.upper() in tracked_symbols,
        "inWatchlist": symbol.upper() in watchlist_symbols,
        "currentPrice": float(universe_row[2]) if universe_row and universe_row[2] is not None else None,
        "dayHigh": float(universe_row[3]) if universe_row and universe_row[3] is not None else None,
        "dayLow": float(universe_row[4]) if universe_row and universe_row[4] is not None else None,
        "dayChangePct": float(universe_row[5]) if universe_row and universe_row[5] is not None else None,
        "high52w": float(universe_row[6]) if universe_row and universe_row[6] is not None else None,
        "low52w": float(universe_row[7]) if universe_row and universe_row[7] is not None else None,
        "support": float(universe_row[8]) if universe_row and universe_row[8] is not None else None,
        "resistance": float(universe_row[9]) if universe_row and universe_row[9] is not None else None,
        "lastAnalyzedAt": str(universe_row[10] or "") if universe_row else None,
        "currentSignal": current_signal,
        "currentConfidence": current_confidence,
        "currentGateStatus": current_gate_status,
        "isInvalidated": current_signal.upper() != signal_text.upper(),
    }
    conn.commit()
    push_sse_alert(alert)
    return alert


def _fetch_technical_worker(symbol: str, exchange: str = "NSE") -> dict:
    """Thread-pool worker: fetch yfinance OHLCV and compute technical analysis."""
    try:
        from src.services.market_data_service import analyze_ticker
        return analyze_ticker(symbol, exchange=exchange)
    except Exception as exc:
        return {"symbol": symbol, "error": str(exc)[:200]}


def _live_quote_for_symbol(symbol: str) -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    try:
        from src.services.kite_auth_service import get_status
        if not get_status().get("connected"):
            return {}
        from src.services.live_prices_service import get_live_prices
        payload = get_live_prices([symbol])
    except Exception:
        return {}

    if not isinstance(payload, dict):
        return {}
    prices = payload.get("prices") or []
    if not prices or not isinstance(prices[0], dict):
        return {}
    quote = dict(prices[0])
    quote["source"] = payload.get("source", "none")
    quote["fetchedAt"] = payload.get("fetchedAt")
    return quote


def run_ticker_scan(
    force_universe_refresh: bool = False,
    max_symbols: int | None = None,
    force_restart: bool = False,
) -> dict:
    if not _scan_execution_lock.acquire(blocking=False):
        return {
            "symbolsScanned": int(_scanner_state.get("symbolsTotal", 0)),
            "alertsCreated": 0,
            "durationMs": 0,
            "source": "in_progress",
            "completed": False,
        }

    started = time.time()
    scan_started_at = _now_iso()
    resume_index = 0
    sym_list: list[str] = []
    source = "unknown"
    resumed_run = False
    stalled_futures = 0
    alerts_created = 0
    pending_alert_candidates: list[dict] = []
    emitted_alert_symbols: set[str] = set()

    try:
        _scanner_state["phase"] = "initializing"
        _scanner_state["running"] = True
        _scanner_state["lastError"] = None
        _scanner_state["currentSymbol"] = None
        _scanner_state["blockedSymbols"] = []
        _scanner_state["symbolsProcessed"] = 0
        _scanner_state["symbolsTotal"] = 0
        _scanner_state["resumeFrom"] = 0
        _ensure_db()
        universe_meta = sync_ticker_universe(force_refresh=force_universe_refresh)

        with connect_db(_db_path(), timeout=30) as conn:
            _scanner_state["phase"] = "building_plan"
            # Prune alerts older than 7 days to keep DB small and endpoint fast
            cutoff_7d = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
            conn.execute("DELETE FROM ticker_alerts WHERE created_at < ?", (cutoff_7d,))
            # Release write lock before sync_ticker_universe() opens its own writer connection.
            conn.commit()

            progress = _read_scan_progress(conn)
            active_symbols = {
                str(row[0] or "").strip().upper()
                for row in conn.execute("SELECT symbol FROM ticker_universe WHERE active = 1").fetchall()
                if str(row[0] or "").strip()
            }
            progress_symbols = set(progress["symbols"]) if progress else set()
            if (
                not force_restart
                and progress
                and progress["status"] in {"running", "interrupted"}
                and progress["algorithmVersion"] == _SCAN_ALGORITHM_VERSION
                and progress["nextIndex"] < progress["totalSymbols"]
                and progress["symbols"]
                and len(progress_symbols) <= 50
                and progress_symbols.issubset(active_symbols)
            ):
                resumed_run = True
                resume_index = max(0, min(progress["nextIndex"], len(progress["symbols"])))
                sym_list = progress["symbols"]
                source = progress["source"] or "resume"
                scan_started_at = progress["startedAt"] or scan_started_at
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=resume_index,
                    symbols=sym_list,
                    last_error="",
                )
            else:
                source = universe_meta.get("source", "unknown")
                rows = conn.execute(
                    """
                    SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at
                    FROM ticker_universe
                    WHERE active = 1
                    """
                ).fetchall()
                ordered_rows = _select_scan_rows(list(rows), conn, max_symbols=max_symbols)
                sym_list = [row[0] for row in ordered_rows]
                resume_index = 0
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=scan_started_at,
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=0,
                    symbols=sym_list,
                    last_error="",
                )
            conn.commit()

        if not sym_list:
            # Hard guard: never execute a scan cycle with an empty symbol plan.
            with connect_db(_db_path(), timeout=30) as conn:
                universe_meta = sync_ticker_universe(force_refresh=True)
                source = universe_meta.get("source", source)
                rows = conn.execute(
                    """
                    SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at
                    FROM ticker_universe
                    WHERE active = 1
                    """
                ).fetchall()
                ordered_rows = _select_scan_rows(list(rows), conn, max_symbols=max_symbols)
                sym_list = [row[0] for row in ordered_rows]
                resume_index = 0
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=0,
                    symbols=sym_list,
                    last_error="",
                )
                conn.commit()
        if not sym_list:
            # Emergency recovery: reactivate an existing universe snapshot or seed a minimum universe.
            with connect_db(_db_path(), timeout=30) as conn:
                all_rows = conn.execute(
                    """
                    SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at
                    FROM ticker_universe
                    ORDER BY COALESCE(updated_at, '') DESC, symbol ASC
                    """
                ).fetchall()
                now_iso = _now_iso()
                if all_rows:
                    conn.executemany(
                        "UPDATE ticker_universe SET active = 1, updated_at = ? WHERE symbol = ?",
                        [(now_iso, row[0]) for row in all_rows],
                    )
                else:
                    for row in _seed_universe_rows():
                        conn.execute(
                            """
                            INSERT INTO ticker_universe
                            (symbol, company_name, exchange, active, updated_at)
                            VALUES (?, ?, ?, 1, ?)
                            ON CONFLICT(symbol) DO UPDATE SET
                                company_name = excluded.company_name,
                                exchange = excluded.exchange,
                                active = 1,
                                updated_at = excluded.updated_at
                            """,
                            (row["symbol"], row["companyName"], row.get("exchange", "NSE"), now_iso),
                        )
                rows = conn.execute(
                    """
                    SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at
                    FROM ticker_universe
                    WHERE active = 1
                    """
                ).fetchall()
                ordered_rows = _select_scan_rows(list(rows), conn, max_symbols=max_symbols)
                sym_list = [row[0] for row in ordered_rows]
                resume_index = 0
                source = "recovery"
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=0,
                    symbols=sym_list,
                    last_error="",
                )
                conn.commit()

        _scanner_state["symbolsTotal"] = len(sym_list)
        _scanner_state["symbolsProcessed"] = resume_index
        _scanner_state["resumeFrom"] = resume_index

        # Increment scan generation if this is a fresh scan (not resuming).
        if resume_index == 0:
            with _scan_generation_lock:
                global _scan_generation
                _scan_generation += 1
            # Mark all active stocks as pending rescan at the start of a fresh scan.
            # This ensures old signals persist on the UI during the rescan.
            with connect_db(_db_path(), timeout=30) as conn:
                conn.execute(
                    "UPDATE ticker_universe SET is_pending_rescan = 1 WHERE active = 1"
                )
                conn.commit()

        with connect_db(_db_path(), timeout=30) as conn:
            _scanner_state["phase"] = "loading_universe_rows"
            universe_rows = conn.execute(
                """
                SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at
                FROM ticker_universe
                WHERE active = 1
                """
            ).fetchall()
        row_map = {row[0]: row for row in universe_rows}
        filtered_symbols = [sym for sym in sym_list if sym in row_map]
        if len(filtered_symbols) != len(sym_list):
            dropped = len(sym_list) - len(filtered_symbols)
            resume_index = max(0, min(resume_index, len(filtered_symbols)))
            sym_list = filtered_symbols
            _scanner_state["symbolsTotal"] = len(sym_list)
            _scanner_state["symbolsProcessed"] = resume_index
            _scanner_state["resumeFrom"] = resume_index
            if dropped > 0:
                _scanner_state["lastError"] = f"{dropped} symbols removed from scan plan because they are inactive"
            with connect_db(_db_path(), timeout=30) as conn:
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=resume_index,
                    symbols=sym_list,
                    last_error=str(_scanner_state.get("lastError") or ""),
                )
                conn.commit()

        ordered_rows = [row_map[sym] for sym in sym_list]
        tracked_symbols = _load_tracked_symbols()
        name_map = {row[0]: row[1] for row in ordered_rows}
        prev_sig_map = {row[0]: (row[5] or "") for row in ordered_rows}
        symbols_to_scan = sym_list[resume_index:]
        tech_results: dict[str, dict] = {}
        commit_batch = max(1, _SCAN_WRITE_COMMIT_BATCH)

        # Build exchange map so BSE-listed stocks use .BO suffix in yfinance
        exchange_map = {row[0]: row[2] for row in ordered_rows}
        processed_count = resume_index

        with connect_db(_db_path(), timeout=30) as conn:
            _scanner_state["phase"] = "preloading_context"
            latest_events = _latest_event_map(conn)
            stock_objects = _latest_stock_object_map(conn)

            def _persist_scan_progress() -> None:
                _write_scan_progress(
                    conn,
                    status="running",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=processed_count,
                    symbols=sym_list,
                    last_error="",
                )

            def _process_symbol_result(symbol: str, tech: dict) -> None:
                nonlocal processed_count, alerts_created
                tech_results[symbol] = tech
                processed_count += 1
                _scanner_state["symbolsProcessed"] = processed_count

                snapshot_json = None
                # Only persist the full snapshot for actionable signals — WATCH/NO_DATA
                # blobs are never needed by the alert feed and their cumulative size
                # causes the WAL file to balloon, blocking all concurrent reads.
                _snapshot_worthy_signals = {"BUY", "BREAKOUT", "SELL", "BREAKDOWN", "HIGH RISK", "BUY WATCH", "BOOK PROFIT WATCH", "SUPPORT REACHED", "RESISTANCE REACHED"}
                if isinstance(tech, dict) and tech and not tech.get("error"):
                    tech_signal = str((tech or {}).get("signal") or "").upper()
                    if tech_signal in _snapshot_worthy_signals:
                        try:
                            snapshot_payload = {k: v for k, v in tech.items() if k != "candles"}
                            snapshot_json = json.dumps(snapshot_payload, default=str)
                        except Exception:
                            snapshot_json = None

                def _safe_float(value):
                    if value is None:
                        return None
                    try:
                        return float(value)
                    except (TypeError, ValueError):
                        return None

                # Auto-deactivate stocks with no yfinance data for 2 consecutive scans
                if (tech or {}).get("error") == "insufficient_data":
                    if prev_sig_map.get(symbol) == "NO_DATA":
                        conn.execute(
                            "UPDATE ticker_universe SET active = 0, updated_at = ? WHERE symbol = ?",
                            (_now_iso(), symbol),
                        )
                        if processed_count % commit_batch == 0:
                            _persist_scan_progress()
                            conn.commit()
                        return
                    # First failure: mark as NO_DATA; alert gates ignore this signal
                    signal, confidence, event_at = "NO_DATA", 0.0, _now_iso()[:10]
                elif tech and not tech.get("error") and tech.get("signal"):
                    signal = str(tech["signal"])
                    confidence = finite_or(tech.get("confidence"), 0)
                    event_at = _now_iso()[:10]
                else:
                    # Fallback: derive from market_events / stock_objects in DB
                    event = latest_events.get(symbol)
                    stock = stock_objects.get(symbol)
                    signal, confidence, event_at_raw = _derive_signal(event, stock)
                    event_at = (event_at_raw or _now_iso())[:10]

                gate_eval = _evaluate_alert_gate(signal, confidence, tech, prev_sig_map.get(symbol, ""))
                price_info = (tech or {}).get("price", {}) if isinstance(tech, dict) else {}
                levels_info = (tech or {}).get("levels", {}) if isinstance(tech, dict) else {}

                # Compute liquidity profile only when the snapshot is complete enough
                # to avoid downgrading partial fixtures into Penny / High Risk.
                liq: dict = {}
                if isinstance(tech, dict) and not tech.get("error"):
                    try:
                        from src.services.liquidity_service import compute_liquidity
                        price_info = tech.get("price") or {}
                        data_points = int(tech.get("dataPoints") or 0)
                        if _safe_float(price_info.get("current")) > 0 and data_points >= 20:
                            liq = compute_liquidity(tech)
                    except Exception:
                        liq = {}

                conn.execute(
                    """
                    UPDATE ticker_universe
                    SET last_analyzed_at = ?,
                        last_signal = ?,
                        last_confidence = ?,
                        last_event_at = ?,
                        last_gate_status = ?,
                        last_rejection_reason = ?,
                        last_snapshot = COALESCE(?, last_snapshot),
                        current_price = ?,
                        day_high = ?,
                        day_low = ?,
                        day_change_pct = ?,
                        high_52w = ?,
                        low_52w = ?,
                        support = ?,
                        resistance = ?,
                        is_pending_rescan = 0,
                        liquidity_score = ?,
                        tradability_class = ?,
                        investability_class = ?,
                        liquidity_stars = ?,
                        exit_risk = ?,
                        adtv_cr = ?,
                        updated_at = ?
                    WHERE symbol = ?
                    """,
                    (
                        _now_iso(),
                        signal,
                        confidence,
                        event_at,
                        gate_eval["gateStatus"],
                        gate_eval["reasonText"],
                        snapshot_json,
                        _safe_float(price_info.get("current")),
                        _safe_float(price_info.get("dayHigh")),
                        _safe_float(price_info.get("dayLow")),
                        _safe_float(price_info.get("pctChange")),
                        _safe_float(price_info.get("high52w")),
                        _safe_float(price_info.get("low52w")),
                        _safe_float(levels_info.get("support")),
                        _safe_float(levels_info.get("resistance")),
                        liq.get("liquidity_score"),
                        liq.get("tradability_class"),
                        liq.get("investability_class"),
                        liq.get("stars"),
                        liq.get("exit_risk"),
                        liq.get("adtv_cr"),
                        _now_iso(),
                        symbol,
                    ),
                )

                if signal in _ALERT_SIGNALS and gate_eval["gateStatus"] in {"passed", "downgraded"}:
                    alert_signal = signal if gate_eval["gateStatus"] == "passed" else gate_eval["downgradedSignal"]
                    exit_gated = signal.upper() in _TRACKED_EXIT_SIGNALS and symbol.upper() not in tracked_symbols
                    if not exit_gated:
                        severity = (
                            _severity_for_signal(signal, confidence)
                            if gate_eval["gateStatus"] == "passed"
                            else "medium"
                        )
                        sym_tech = tech_results.get(symbol) or {}
                        live_quote = _live_quote_for_symbol(symbol)
                        if live_quote:
                            sym_tech = dict(sym_tech)
                            sym_tech["liveQuote"] = live_quote
                        evidence = _build_evidence_snippet(sym_tech, alert_signal, confidence)
                        message = f"{symbol}: {evidence}"
                        if gate_eval["gateStatus"] == "downgraded" and gate_eval["messageSuffix"]:
                            message = f"{message} Partial gate: {gate_eval['messageSuffix']}".strip()
                        candidate = {
                            "symbol": symbol,
                            "companyName": name_map.get(symbol, symbol),
                            "alertType": "signal",
                            "severity": severity,
                            "signal": alert_signal,
                            "confidence": confidence,
                            "message": message[:400],
                            "eventAt": event_at,
                            "createdAt": _now_iso(),
                            "strategyId": "",
                        }
                        if (
                            alerts_created < max(1, _MAX_ALERT_STOCKS_PER_SCAN)
                            and symbol not in emitted_alert_symbols
                            and _persist_alert_candidate(conn, candidate)
                        ):
                            alerts_created += 1
                            emitted_alert_symbols.add(symbol)

                # â”€â”€ Strategy crossover alerts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
                for co in (tech_results.get(symbol, {}).get("freshCrossovers") or []):
                    co_signal = co.get("signal", "")
                    if co_signal not in ("BUY", "SELL"):
                        continue
                    if co_signal == "SELL" and symbol.upper() not in tracked_symbols:
                        continue
                    strat_id = co.get("strategyId", "")
                    co_date = co.get("date", _now_iso()[:10])
                    co_event = f"{co_date}:{strat_id}"  # unique per day per strategy

                    # Cross-verify: does the composite signal agree?
                    comp_dir = (
                        "BUY" if signal in ("BUY", "BREAKOUT", "BUY WATCH", "SUPPORT REACHED") else
                        "SELL" if signal in ("SELL", "BREAKDOWN", "BOOK PROFIT WATCH", "HIGH RISK") else
                        "NEUTRAL"
                    )
                    confirmed = comp_dir == co_signal
                    same_dir = sum(
                        1 for c in (tech_results.get(symbol, {}).get("freshCrossovers") or [])
                        if c.get("signal") == co_signal
                    )
                    co_conf = min(0.92, 0.55 + (0.15 if confirmed else 0.0) + (same_dir - 1) * 0.05)
                    # Skip if composite signal disagrees or combined confidence is too low
                    if not confirmed or co_conf < 0.70:
                        continue
                    # Graduated by same_dir (how many strategies confirm this direction
                    # today) now that `confirmed` is unconditionally True here â€” the
                    # `continue` above already filtered out anything unconfirmed, so
                    # branching on `confirmed` again was dead code that made every
                    # alert either "critical" or "high" and made "medium" unreachable.
                    co_sev = (
                        "critical" if same_dir >= 3 else
                        "high" if same_dir >= 2 else
                        "medium"
                    )
                    trend_note = f" Trend: {tech_results[symbol].get('trend', '')}" if tech_results.get(symbol, {}).get("trend") else ""
                    conf_note = f" [Composite: {comp_dir} {round(confidence * 100)}%]." if confirmed else ""
                    co_msg = (f"{symbol}: {co_signal} -> {co.get('strategy', '')} at Rs {co.get('price', '?')}. "
                              f"{co.get('note', '')}.{conf_note}{trend_note}").strip()[:400]
                    pending_alert_candidates.append(
                        {
                            "symbol": symbol,
                            "companyName": name_map.get(symbol, symbol),
                            "alertType": "crossover",
                            "severity": co_sev,
                            "signal": co_signal,
                            "confidence": co_conf,
                            "message": co_msg,
                            "eventAt": co_event,
                            "createdAt": _now_iso(),
                            "strategyId": strat_id,
                        }
                    )

                # Persist progress in batches, but release the write transaction
                # after every symbol so network-bound workers never hold SQLite.
                if processed_count % commit_batch == 0:
                    _persist_scan_progress()
                conn.commit()
                # Passive checkpoint: flush committed WAL pages to the main DB file
                # without blocking other connections.  Keeps the WAL file small so
                # concurrent readers don't have to scan a multi-hundred-MB WAL file.
                try:
                    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                except Exception:
                    pass

            worker_count = max(1, int(_MAX_SCAN_WORKERS or 1))
            _scanner_state["phase"] = f"scanning_workers_{worker_count}"
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                future_map = {
                    executor.submit(_fetch_technical_worker, sym, exchange_map.get(sym, "NSE")): sym
                    for sym in symbols_to_scan
                }
                pending = set(future_map.keys())
                last_completion_at = time.time()
                stall_timeout = max(6, min(_SCAN_FUTURE_STALL_TIMEOUT_SECONDS, 12))
                while pending:
                    done, pending = wait(pending, timeout=3, return_when=FIRST_COMPLETED)
                    if done:
                        last_completion_at = time.time()
                        for future in done:
                            symbol = future_map[future]
                            _scanner_state["currentSymbol"] = symbol
                            try:
                                tech = future.result()
                            except Exception as exc:
                                tech = {"symbol": symbol, "error": str(exc)[:200]}
                            _process_symbol_result(symbol, tech)
                        continue
                    if time.time() - last_completion_at >= stall_timeout:
                        stalled_futures = len(pending)
                        blocked_symbols = [future_map[future] for future in list(pending)[:5]]
                        _scanner_state["blockedSymbols"] = blocked_symbols
                        _scanner_state["currentSymbol"] = blocked_symbols[0] if blocked_symbols else None
                        for future in list(pending):
                            symbol = future_map[future]
                            future.cancel()
                            _process_symbol_result(symbol, {"symbol": symbol, "error": "fetch_timeout"})
                        pending.clear()

            # Keep only top alerts from the full analyzed set, one alert per stock.
            _scanner_state["phase"] = "finalizing_alerts"
            best_per_symbol: dict[str, dict] = {}
            for candidate in pending_alert_candidates:
                symbol = str(candidate.get("symbol", "")).upper()
                if not symbol or symbol in emitted_alert_symbols:
                    continue
                current = best_per_symbol.get(symbol)
                if current is None or _alert_candidate_score(candidate) > _alert_candidate_score(current):
                    best_per_symbol[symbol] = candidate

            remaining_alert_slots = max(0, max(1, _MAX_ALERT_STOCKS_PER_SCAN) - alerts_created)
            top_candidates = sorted(
                best_per_symbol.values(),
                key=_alert_candidate_score,
                reverse=True,
            )[:remaining_alert_slots]

            for candidate in top_candidates:
                if _persist_alert_candidate(conn, candidate):
                    alerts_created += 1

            finished_iso = _now_iso()
            _scanner_state["phase"] = "persisting_run"
            conn.execute(
                """
                INSERT INTO ticker_scan_runs
                (started_at, finished_at, symbols_scanned, alerts_created, source)
                VALUES (?, ?, ?, ?, ?)
                """,
                (scan_started_at, finished_iso, len(sym_list), alerts_created, source),
            )
            _write_scan_progress(
                conn,
                status="completed",
                started_at=scan_started_at,
                updated_at=finished_iso,
                source=source,
                total_symbols=len(sym_list),
                next_index=len(sym_list),
                symbols=sym_list,
                last_error="",
            )
            conn.commit()

        duration_ms = int((time.time() - started) * 1000)
        _scanner_state["running"] = False
        _scanner_state["lastRunAt"] = _now_iso()
        _scanner_state["lastDurationMs"] = duration_ms
        _scanner_state["symbolsProcessed"] = len(sym_list)
        _scanner_state["symbolsTotal"] = len(sym_list)
        _scanner_state["resumeFrom"] = 0
        _scanner_state["phase"] = "idle"
        _scanner_state["currentSymbol"] = None
        _scanner_state["blockedSymbols"] = []
        if stalled_futures > 0:
            _scanner_state["lastError"] = f"{stalled_futures} symbol fetch tasks timed out and were skipped"

        return {
            "symbolsScanned": len(sym_list),
            "alertsCreated": alerts_created,
            "durationMs": duration_ms,
            "source": source,
            "resumed": resumed_run,
            "completed": True,
        }
    except Exception as exc:
        _scanner_state["running"] = False
        _scanner_state["currentSymbol"] = None
        _scanner_state["blockedSymbols"] = []
        phase = str(_scanner_state.get("phase") or "unknown")
        _scanner_state["lastError"] = f"{phase}: {str(exc)[:180]}"
        _scanner_state["lastDurationMs"] = int((time.time() - started) * 1000)
        try:
            with connect_db(_db_path(), timeout=30) as conn:
                _write_scan_progress(
                    conn,
                    status="interrupted",
                    started_at=scan_started_at,
                    updated_at=_now_iso(),
                    source=source,
                    total_symbols=len(sym_list),
                    next_index=int(_scanner_state.get("symbolsProcessed", 0)),
                    symbols=sym_list,
                    last_error=f"{phase}: {str(exc)[:180]}",
                )
                conn.commit()
        except Exception:
            pass
        raise
    finally:
        if _scanner_state.get("phase") != "idle":
            _scanner_state["phase"] = "idle"
        _scan_execution_lock.release()


def _run_manual_scan_job(force_universe_refresh: bool = False, max_symbols: int | None = None) -> None:
    try:
        # Manual/API-triggered scans always restart from scratch â€” don't resume old interrupted runs.
        result = run_ticker_scan(
            force_universe_refresh=force_universe_refresh,
            max_symbols=max_symbols,
            force_restart=True,
        )
        if (result or {}).get("source") == "in_progress":
            # Another scan won the execution lock. Keep status consistent with
            # actual lock state so UI does not get stuck at queued 0%.
            _scanner_state["running"] = bool(_scan_execution_lock.locked())
            _scanner_state["phase"] = "idle"
            if not _scanner_state["running"]:
                _scanner_state["lastError"] = None
    except Exception as exc:
        _scanner_state["running"] = False
        _scanner_state["phase"] = "idle"
        _scanner_state["lastError"] = str(exc)[:200]


def trigger_ticker_scan(force_universe_refresh: bool = False, max_symbols: int | None = None) -> dict:
    if not _manual_scan_lock.acquire(blocking=False):
        return {
            "accepted": False,
            "running": bool(_scanner_state.get("running") or _scan_execution_lock.locked()),
            "message": "Ticker scan request is already being processed.",
            "symbolsScanned": int(_scanner_state.get("symbolsProcessed", 0)),
            "alertsCreated": 0,
            "durationMs": int(_scanner_state.get("lastDurationMs", 0)),
            "source": "in_progress",
        }
    try:
        if _scanner_state.get("running") or _scan_execution_lock.locked():
            return {
                "accepted": False,
                "running": True,
                "message": "Ticker scan already running.",
                "symbolsScanned": int(_scanner_state.get("symbolsProcessed", 0)),
                "alertsCreated": 0,
                "durationMs": int(_scanner_state.get("lastDurationMs", 0)),
                "source": "in_progress",
            }

        _scanner_state["running"] = True
        _scanner_state["phase"] = "queued"
        _scanner_state["symbolsProcessed"] = 0
        _scanner_state["symbolsTotal"] = 0
        _scanner_state["resumeFrom"] = 0
        _scanner_state["currentSymbol"] = None
        _scanner_state["blockedSymbols"] = []
        _scanner_state["lastError"] = None
        thread = threading.Thread(
            target=_run_manual_scan_job,
            kwargs={
                "force_universe_refresh": force_universe_refresh,
                "max_symbols": max_symbols,
            },
            daemon=True,
            name="ticker-intelligence-manual-scan",
        )
        try:
            thread.start()
        except Exception:
            _scanner_state["running"] = False
            _scanner_state["phase"] = "idle"
            _scanner_state["lastError"] = "manual_scan_thread_start_failed"
            raise
        return {
            "accepted": True,
            "running": True,
            "message": "Ticker scan started.",
            "symbolsScanned": 0,
            "alertsCreated": 0,
            "durationMs": 0,
            "source": "manual_trigger",
        }
    finally:
        _manual_scan_lock.release()


def scan_single_ticker(symbol: str, exchange_hint: str = "", force: bool = False) -> dict:
    """On-demand deep analysis for one symbol â€” updates DB and returns technical result.

    If a snapshot was persisted within the last 5 minutes and *force* is False,
    the stored snapshot is returned unchanged.  This guarantees that every UI
    surface (alert card, decision panel, watchlist) reads the same computed values
    rather than independently recalculating and diverging.
    """
    _ensure_db()
    now_iso = _now_iso()
    sym_up = symbol.upper()
    symbol_is_numeric = sym_up.isdigit()

    if not force:
        try:
            with connect_db(_db_path(), timeout=3) as conn:
                row = conn.execute(
                    "SELECT last_snapshot, last_analyzed_at, exchange FROM ticker_universe WHERE symbol = ?",
                    (sym_up,),
                ).fetchone()
            if row:
                snapshot_json, analyzed_at, db_exchange = row
                if snapshot_json and analyzed_at:
                    analyzed_dt = datetime.fromisoformat(analyzed_at.replace("Z", "+00:00"))
                    age_seconds = (datetime.now(timezone.utc) - analyzed_dt).total_seconds()
                    if age_seconds < 300:  # 5-minute snapshot TTL
                        try:
                            cached = json.loads(snapshot_json)
                            cached["_snapshotAge"] = round(age_seconds)
                            cached["_fromCache"] = True
                            return cached
                        except (json.JSONDecodeError, TypeError):
                            pass
        except Exception:
            pass  # snapshot read failed â€” fall through to fresh computation

    # Resolve preferred exchange from hint and universe metadata.
    preferred_exchange = str(exchange_hint or "").strip().upper()
    db_exchange = "NSE"
    with connect_db(_db_path(), timeout=5) as conn:
        row = conn.execute(
            "SELECT exchange FROM ticker_universe WHERE symbol = ?", (sym_up,)
        ).fetchone()
        if row:
            db_exchange = str(row[0] or "NSE").upper()

    if symbol_is_numeric:
        exchanges = ["BSE"]
    else:
        exchanges: list[str] = []
        for candidate in (preferred_exchange, db_exchange):
            if candidate and candidate not in exchanges:
                exchanges.append(candidate)
        for fallback in ("NSE", "BSE"):
            if fallback not in exchanges:
                exchanges.append(fallback)

    tech: dict = {}
    used_exchange = exchanges[0] if exchanges else "NSE"
    for candidate in exchanges:
        used_exchange = candidate
        tech = _fetch_technical_worker(sym_up, candidate)
        if tech and not tech.get("error"):
            break
        # For alpha symbols, try alternate exchange when one side is temporarily
        # unavailable (timeouts/503/no-data spikes) before giving up.
        if symbol_is_numeric:
            break

    if tech and not tech.get("error") and tech.get("signal"):
        position_intelligence: dict = {}
        try:
            from src.services.holding_analysis_service import get_holding_analysis
            from src.services.technical_decision_service import build_technical_decision_envelope

            research = get_holding_analysis(sym_up, exchange_hint=used_exchange)
            position_intelligence = research.get("positionIntelligence") or {}
            if position_intelligence:
                coverage = [
                    layer
                    for layer in (position_intelligence.get("evidenceCoverage") or [])
                    if layer.get("layer") != "Position context"
                ]
                evidence_contexts = dict(position_intelligence.get("evidenceContexts") or {})
                health_scores = position_intelligence.get("healthScores") or {}
                fundamental_scores = [
                    float(value)
                    for value in (health_scores.get("fundamental"), health_scores.get("valuation"))
                    if value is not None
                ]
                fundamental_checks = [
                    check
                    for check in (position_intelligence.get("checks") or [])
                    if check.get("category") in {"fundamental", "valuation"} and check.get("verdict") != "na"
                ]
                if fundamental_scores:
                    evidence_contexts["fundamentals"] = {
                        "score": round(sum(fundamental_scores) / len(fundamental_scores), 1),
                        "label": "Measured company fundamentals",
                        "note": "; ".join(
                            f"{check.get('label')}: {check.get('note')}"
                            for check in fundamental_checks[:5]
                        ),
                        "completion": next(
                            (
                                int(layer.get("completion") or 0)
                                for layer in coverage
                                if layer.get("layer") == "Fundamentals"
                            ),
                            0,
                        ),
                    }
                tech["decisionCoverage"] = coverage
                tech["decisionEvidence"] = evidence_contexts
                tech["researchHealthScores"] = health_scores
                tech["decisionEnvelope"] = build_technical_decision_envelope(tech)
                # Surface the position recommendation so the UI can disambiguate
                # when the portfolio decision (HOLD/TRIM) differs from the
                # technical trigger (BUY/BREAKOUT).
                tech["positionDecision"] = {
                    "recommendation": position_intelligence.get("recommendation"),
                    "recommendationLabel": position_intelligence.get("recommendationLabel"),
                    "suggestedAction": position_intelligence.get("suggestedAction"),
                    "confidence": position_intelligence.get("confidence"),
                    "confidenceModel": position_intelligence.get("confidenceModel"),
                    "hasActivePosition": bool(position_intelligence.get("hasActivePosition")),
                    "positionContext": position_intelligence.get("positionContext"),
                    "addMoreZone": position_intelligence.get("addMoreZone"),
                    "exitLevel": position_intelligence.get("exitLevel"),
                    "targets": position_intelligence.get("targets"),
                    "actionLevel": position_intelligence.get("actionLevel"),
                }
                tech["analystCoverage"] = position_intelligence.get("analystCoverage")
        except Exception:
            _LOGGER.exception(
                "ticker_intelligence: research evidence enrichment failed for %s on %s",
                sym_up,
                used_exchange,
            )

        # Compute and embed liquidity scores into the tech snapshot.
        try:
            from src.services.liquidity_service import compute_liquidity
            price_info = tech.get("price") or {}
            data_points = int(tech.get("dataPoints") or 0)
            try:
                current_price = float(price_info.get("current") or 0)
            except (TypeError, ValueError):
                current_price = 0.0
            if current_price > 0 and data_points >= 20:
                tech["liquidity"] = compute_liquidity(tech)
            else:
                tech["liquidity"] = {}
        except Exception:
            pass
        tech["decisionFusion"] = fuse_holding_decision(
            symbol=sym_up,
            technical_snapshot=tech,
            position_intelligence=position_intelligence,
            liquidity=tech.get("liquidity"),
        )

        signal = str(tech["signal"])
        confidence = finite_or(tech.get("confidence"), 0)
        event_at = str(tech.get("fetchedAt") or now_iso)
        gate_eval = _evaluate_alert_gate(signal, confidence, tech, "")

        # Build a snapshot of the full payload minus the heavy candles array.
        # This snapshot is the single source of truth for confidence and all
        # derived values across every UI surface.
        snapshot_payload = {k: v for k, v in tech.items() if k != "candles"}
        snapshot_json = json.dumps(snapshot_payload, default=str)

        try:
            with connect_db(_db_path(), timeout=2) as conn:
                conn.execute(
                    """
                    UPDATE ticker_universe
                    SET last_analyzed_at = ?,
                        last_signal = ?,
                        last_confidence = ?,
                        last_event_at = ?,
                        last_gate_status = ?,
                        last_rejection_reason = ?,
                        last_snapshot = ?,
                        updated_at = ?
                    WHERE symbol = ?
                    """,
                    (
                        now_iso,
                        signal,
                        confidence,
                        event_at,
                        gate_eval["gateStatus"],
                        gate_eval["reasonText"],
                        snapshot_json,
                        now_iso,
                        sym_up,
                    ),
                )
                conn.commit()
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            tech["dbWriteDeferred"] = True
            tech["dbWriteError"] = "database_locked"
        tech["exchange"] = used_exchange
    elif tech:
        tech["exchange"] = used_exchange
        tech["attemptedExchanges"] = exchanges

    return tech


def list_ticker_universe(
    query: str = "",
    signal: str = "",
    exchange: str = "",
    offset: int = 0,
    limit: int = 100,
    relevant_only: bool = True,
    tradability_class: str = "",
    stocks_only: bool = True,
) -> dict:
    _ensure_db()
    where = ["active = 1"]
    params: list = []
    
    exch_filter = (exchange or "").strip().upper()
    if exch_filter and exch_filter != "ALL":
        # Include symbols explicitly listed on the requested exchange, even if
        # the canonical scanner row currently carries the alternate exchange.
        where.append(
            """
            (
                exchange = ?
                OR symbol IN (
                    SELECT DISTINCT symbol
                    FROM ticker_universe_listings
                    WHERE active = 1 AND exchange = ?
                )
            )
            """
        )
        params.extend([exch_filter, exch_filter])

    q = (query or "").strip().upper()
    if q:
        where.append("(symbol LIKE ? OR UPPER(company_name) LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like])

    signal_filter = (signal or "").strip().upper()
    if signal_filter:
        where.append("last_signal = ?")
        params.append(signal_filter)

    tc_filter = (tradability_class or "").strip().lower()
    if tc_filter == "penny":
        # Include Penny class OR very low star rating (High Risk / Speculative)
        where.append("(tradability_class = 'Penny' OR (liquidity_stars IS NOT NULL AND liquidity_stars <= 1))")
    elif tc_filter == "tradable":
        # Stars >= 3 (Tradable / Retail Friendly / Institution Grade)
        where.append("liquidity_stars IS NOT NULL AND liquidity_stars >= 3")
    elif tc_filter == "high":
        # Stars >= 4 (Retail Friendly / Institution Grade)
        where.append("liquidity_stars IS NOT NULL AND liquidity_stars >= 4")

    if relevant_only:
        # Exclude NO_DATA and unscanned stocks from the universe view.
        # However, include stocks marked as pending rescan so previous signals persist during a rescan.
        where.append("(last_signal NOT IN ('NO_DATA', '') OR is_pending_rescan = 1) AND (last_event_at IS NOT NULL OR last_confidence >= ? OR last_signal IN ('BREAKOUT','BREAKDOWN','BUY','SELL','HIGH RISK','BUY WATCH','BOOK PROFIT WATCH','AVERAGE WATCH','RESULT ALERT','NEWS ALERT','SUPPORT REACHED','RESISTANCE REACHED'))")
        params.append(0.35)

    where_sql = " AND ".join(where)
    with connect_db(_db_path(), timeout=30) as conn:
        tracked_symbols = _load_tracked_symbols(conn)
        watchlist_symbols = _load_watchlist_symbols(conn)
        total = conn.execute(f"SELECT COUNT(1) FROM ticker_universe WHERE {where_sql}", tuple(params)).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT symbol, company_name, exchange, active, last_analyzed_at, last_signal, last_confidence, last_event_at, last_gate_status, last_rejection_reason, current_price, day_high, day_low, day_change_pct, high_52w, low_52w, support, resistance, updated_at, is_pending_rescan, liquidity_score, tradability_class, investability_class, liquidity_stars, exit_risk, adtv_cr, last_snapshot
            FROM ticker_universe
            WHERE {where_sql}
            ORDER BY
              CASE WHEN last_analyzed_at IS NULL OR last_analyzed_at = '' THEN 1 ELSE 0 END,
              CASE
                WHEN last_signal IN ('BUY','BREAKOUT') THEN 0
                WHEN last_signal IN ('BUY WATCH','SUPPORT REACHED','AVERAGE WATCH') THEN 1
                WHEN last_signal IN ('SELL','BREAKDOWN','HIGH RISK','BOOK PROFIT WATCH','RESISTANCE REACHED') THEN 2
                WHEN last_signal IN ('NEWS ALERT','RESULT ALERT') THEN 3
                WHEN last_signal = 'WATCH' THEN 4
                ELSE 5
              END,
              last_confidence DESC,
              last_analyzed_at DESC,
              last_event_at DESC,
              symbol ASC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [max(1, min(2000, limit)), max(0, offset)]),
        ).fetchall()

    items = []
    for row in rows:
        if stocks_only and _is_excluded_non_equity_instrument(row[0], row[1]):
            continue
        snapshot = {}
        try:
            snapshot = json.loads(row[26]) if row[26] else {}
        except (TypeError, json.JSONDecodeError):
            snapshot = {}
        fusion = snapshot.get("decisionFusion") or {}
        breakout_ctx = snapshot.get("breakoutContext") or {}
        approaching_breakout = bool(breakout_ctx.get("approachingBreakout", False))
        volume_acceleration = bool(breakout_ctx.get("volumeAcceleration", False))
        approaching_gap_pct = float(breakout_ctx.get("approachingResistanceGapPct") or 0.0)
        items.append(
            {
                "relevanceScore": _relevance_score(row[5] or "WATCH", float(row[6] or 0), row[7]),
                "symbol": row[0],
                "companyName": row[1],
                "sector": get_sector(row[0], row[1]),
                "exchange": exch_filter if exch_filter and exch_filter != "ALL" else row[2],
                "active": bool(row[3]),
                "inWatchlist": str(row[0] or "").upper() in watchlist_symbols,
                "isTracked": str(row[0] or "").upper() in tracked_symbols,
                "lastAnalyzedAt": row[4],
                "rawSignal": row[5] or "WATCH",
                "lastSignal": (
                    "BUY WATCH" if row[5] in ("BREAKOUT", "BUY") and (row[8] or "") in ("downgraded", "rejected")
                    else "BOOK PROFIT WATCH" if row[5] in ("SELL", "BREAKDOWN") and (row[8] or "") in ("downgraded", "rejected")
                    else row[5] or "WATCH"
                ),
                "lastConfidence": float(row[6] or 0),
                "lastEventAt": row[7],
                "lastGateStatus": row[8] or "",
                "lastRejectionReason": row[9] or "",
                "currentPrice": float(row[10]) if row[10] is not None else None,
                "dayHigh": float(row[11]) if row[11] is not None else None,
                "dayLow": float(row[12]) if row[12] is not None else None,
                "dayChangePct": float(row[13]) if row[13] is not None else None,
                "high52w": float(row[14]) if row[14] is not None else None,
                "low52w": float(row[15]) if row[15] is not None else None,
                "support": float(row[16]) if row[16] is not None else None,
                "resistance": float(row[17]) if row[17] is not None else None,
                "dataSource": "stored" if row[10] is not None else "missing",
                "updatedAt": row[18],
                "isPendingRescan": bool(row[19]),
                "liquidityScore": int(row[20]) if row[20] is not None else None,
                "tradabilityClass": row[21],
                "investabilityClass": row[22],
                "liquidityStars": int(row[23]) if row[23] is not None else None,
                "exitRisk": int(row[24]) if row[24] is not None else None,
                "adtvCr": float(row[25]) if row[25] is not None else None,
                "decisionFusion": fusion or None,
                "opportunityScore": fusion.get("opportunityScore"),
                "approachingBreakout": approaching_breakout,
                "volumeAcceleration": volume_acceleration,
                "approachingResistanceGapPct": approaching_gap_pct if approaching_gap_pct > 0 else None,
            }
        )
    return {
        "items": items,
        "total": int(total),
        "offset": max(0, offset),
        "limit": max(1, min(2000, limit)),
    }


def _load_alert_snapshot(payload: str | None) -> dict:
    try:
        return json.loads(payload) if payload else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _alert_sort_key(item: dict) -> tuple:
    severity = str(item.get("severity", "low")).lower()
    created_at = str(item.get("createdAt") or "")
    return (
        created_at,
        _ALERT_SEVERITY_RANK.get(severity, 0),
        float(item.get("confidence", 0.0) or 0.0),
        int(item.get("id", 0) or 0),
    )


def _build_live_alert_message(symbol: str, signal: str, confidence: float, snapshot: dict, gate_status: str) -> str:
    if isinstance(snapshot, dict) and snapshot and not snapshot.get("error"):
        try:
            message = f"{symbol}: {_build_evidence_snippet(snapshot, signal, confidence)}"
        except Exception:
            message = f"{symbol}: {signal} ({confidence * 100:.0f}%)."
    else:
        message = f"{symbol}: {signal} ({confidence * 100:.0f}%)."
    if gate_status == "downgraded":
        message = f"{message} Partial gate: downgraded to watch for confirmation."
    return message[:400]


def _append_live_universe_alerts(
    conn: sqlite3.Connection,
    items: list[dict],
    tracked_symbols: set[str],
    watchlist_symbols: set[str],
    effective_limit: int,
    strategy_performance: dict[str, dict],
) -> None:
    if len(items) >= effective_limit:
        return

    existing_symbols = {str(item.get("symbol") or "").upper() for item in items}
    # NOTE: last_snapshot is intentionally excluded — it can be 50-100 KB per row
    # and reading hundreds of blobs on every REST poll causes the endpoint to time out.
    # The message is constructed from already-selected scalar columns instead.
    rows = conn.execute(
        """
        SELECT
          symbol, company_name, exchange, current_price, day_high, day_low, day_change_pct,
          high_52w, low_52w, support, resistance, last_analyzed_at, last_signal, last_confidence,
          last_event_at, last_gate_status, liquidity_score, tradability_class,
          investability_class, liquidity_stars, exit_risk, adtv_cr
        FROM ticker_universe
        WHERE active = 1
          AND last_gate_status IN ('passed', 'downgraded')
          AND last_signal IN ('BUY', 'SELL', 'BREAKOUT', 'BREAKDOWN', 'HIGH RISK')
          AND last_event_at >= datetime('now', '-30 hours')
          AND NOT (liquidity_stars IS NOT NULL AND liquidity_stars = 1)
          AND (
            UPPER(COALESCE(last_signal, '')) NOT IN ('BUY', 'BREAKOUT', 'BUY WATCH')
            OR (
              (liquidity_stars IS NULL OR liquidity_stars >= 2)
              AND (adtv_cr IS NULL OR adtv_cr >= 1.0)
            )
          )
        ORDER BY
          CASE
            WHEN last_gate_status = 'passed' AND last_signal IN ('BREAKOUT', 'BREAKDOWN', 'HIGH RISK') THEN 0
            WHEN last_gate_status = 'passed' AND last_signal IN ('BUY', 'SELL') THEN 1
            ELSE 2
          END,
          last_confidence DESC,
          last_analyzed_at DESC,
          last_event_at DESC,
          symbol ASC
        LIMIT ?
        """,
        (max(effective_limit * 3, effective_limit),),
    ).fetchall()

    synthetic_id = -1
    for row in rows:
        symbol = str(row[0] or "").upper()
        company_name = str(row[1] or symbol)
        if not symbol or symbol in existing_symbols:
            continue
        if _is_excluded_non_equity_instrument(symbol, company_name):
            continue
        last_signal = str(row[12] or "").upper()
        if last_signal in _TRACKED_EXIT_SIGNALS and symbol not in tracked_symbols and items:
            continue
        gate_status = str(row[15] or "")
        display_signal = last_signal if gate_status == "passed" else _watch_signal_for(last_signal)
        confidence = float(row[13] or 0.0)
        backtest_support = _resolve_backtest_support(display_signal, strategy_performance)
        support = float(row[9]) if row[9] not in (None, 0, 0.0) else None
        resistance = float(row[10]) if row[10] not in (None, 0, 0.0) else None
        msg = f"{symbol}: {display_signal} ({confidence * 100:.0f}%)"
        if support and resistance:
            msg += f". S:{support:.0f} R:{resistance:.0f}"
        if gate_status == "downgraded":
            msg += ". Partial gate: downgraded to watch for confirmation."
        created_at = str(row[11] or row[14] or _now_iso())
        event_at = str(row[14] or created_at)
        items.append(
            {
                "id": synthetic_id,
                "symbol": symbol,
                "sector": get_sector(symbol, row[1]),
                "alertType": "signal",
                "severity": _severity_for_signal(last_signal, confidence) if gate_status == "passed" else "medium",
                "signal": display_signal,
                "confidence": confidence,
                "message": msg[:400],
                "eventAt": event_at,
                "createdAt": created_at,
                "firstTriggeredAt": None,
                "companyName": company_name,
                "exchange": row[2] or "",
                "isTracked": symbol in tracked_symbols,
                "inWatchlist": symbol in watchlist_symbols,
                "currentPrice": float(row[3]) if row[3] is not None else None,
                "dayHigh": float(row[4]) if row[4] is not None else None,
                "dayLow": float(row[5]) if row[5] is not None else None,
                "dayChangePct": float(row[6]) if row[6] is not None else None,
                "high52w": float(row[7]) if row[7] is not None else None,
                "low52w": float(row[8]) if row[8] is not None else None,
                "support": support,
                "resistance": resistance,
                "lastAnalyzedAt": row[11],
                "currentSignal": display_signal,
                "currentConfidence": confidence,
                "currentGateStatus": gate_status,
                "isInvalidated": False,
                "liquidityScore": int(row[16]) if row[16] is not None else None,
                "tradabilityClass": row[17],
                "investabilityClass": row[18],
                "liquidityStars": int(row[19]) if row[19] is not None else None,
                "exitRisk": int(row[20]) if row[20] is not None else None,
                "adtvCr": float(row[21]) if row[21] is not None else None,
                "decisionFusion": None,
                "opportunityScore": None,
                "backtestSupport": backtest_support,
            }
        )
        existing_symbols.add(symbol)
        synthetic_id -= 1
        if len(items) >= effective_limit:
            break


def list_ticker_alerts(limit: int = 50) -> dict:
    _ensure_db()
    feed_limit = max(1, min(500, _MAX_ALERT_STOCKS_FEED))
    requested_limit = max(1, min(500, limit))
    effective_limit = min(feed_limit, requested_limit)
    with connect_db(_db_path(), timeout=30) as conn:
        tracked_symbols = _load_tracked_symbols(conn)
        watchlist_symbols = _load_watchlist_symbols(conn)
        strategy_performance = _load_strategy_performance_map(conn)
        rows = conn.execute(
            """
            SELECT
              a.id, a.symbol, a.alert_type, a.severity, a.signal, a.confidence, a.message, a.event_at, a.created_at,
              COALESCE(u.company_name, a.symbol) AS company_name, COALESCE(u.exchange, '') AS exchange,
              u.current_price, u.day_high, u.day_low, u.day_change_pct, u.high_52w, u.low_52w,
              u.support, u.resistance, u.last_analyzed_at,
              u.last_signal, u.last_confidence, u.last_gate_status,
              u.liquidity_score, u.tradability_class, u.investability_class, u.liquidity_stars, u.exit_risk, u.adtv_cr,
              u.last_snapshot
            FROM ticker_alerts a
            LEFT JOIN ticker_universe u
              ON u.symbol = a.symbol
            INNER JOIN (
              SELECT symbol, MAX(id) AS latest_id
              FROM ticker_alerts
              GROUP BY symbol
            ) latest
              ON latest.symbol = a.symbol AND latest.latest_id = a.id
            WHERE a.created_at >= datetime('now', '-30 hours')
              AND NOT (u.liquidity_stars IS NOT NULL AND u.liquidity_stars = 1)
              AND (
                UPPER(COALESCE(a.signal, '')) NOT IN ('BUY', 'BREAKOUT', 'BUY WATCH')
                OR (
                  (u.liquidity_stars IS NULL OR u.liquidity_stars >= 2)
                  AND (u.adtv_cr IS NULL OR u.adtv_cr >= 1.0)
                )
              )
            ORDER BY
              COALESCE(u.last_analyzed_at, a.created_at) DESC,
              CASE LOWER(COALESCE(a.severity, ''))
                WHEN 'critical' THEN 0
                WHEN 'high' THEN 1
                WHEN 'medium' THEN 2
                ELSE 3
              END,
              a.confidence DESC,
              a.id DESC
            LIMIT ?
            """,
            (effective_limit,),
        ).fetchall()
        items = []
        for row in rows:
            symbol = str(row[1] or "").upper()
            company_name = str(row[9] or symbol)
            if _is_excluded_non_equity_instrument(symbol, company_name):
                continue
            current_signal = str(row[20] or row[4] or "")
            current_gate_status = str(row[22] or "")
            if current_gate_status != "passed":
                continue
            if current_signal.upper() != str(row[4] or "").upper():
                continue
            backtest_support = _resolve_backtest_support(current_signal, strategy_performance)
            snapshot = _load_alert_snapshot(row[29])
            if isinstance(snapshot, dict) and snapshot and not snapshot.get("error"):
                message = f"{symbol}: {_build_evidence_snippet(snapshot, current_signal, float(row[21] if row[21] is not None else row[5] or 0))}"
            else:
                support = float(row[17]) if row[17] not in (None, 0, 0.0) else None
                resistance = float(row[18]) if row[18] not in (None, 0, 0.0) else None
                confidence = float(row[21] if row[21] is not None else row[5] or 0)
                message = f"{symbol}: {current_signal} ({confidence * 100:.0f}%)"
                if support is not None and resistance is not None:
                    message += f". S:{support:.0f} R:{resistance:.0f}"
            fusion = snapshot.get("decisionFusion") or {}
            alert_breakout_ctx = snapshot.get("breakoutContext") or {}
            state_timestamp = str(row[19] or row[8] or "")
            items.append(
                {
                    "id": int(row[0]),
                    "symbol": symbol,
                    "sector": get_sector(symbol, company_name),
                    "alertType": row[2],
                    "severity": row[3],
                    "signal": row[4],
                    "confidence": float(row[5] or 0),
                    "message": message[:400],
                    "eventAt": row[7],
                    "createdAt": state_timestamp,
                    "firstTriggeredAt": row[8],
                    "companyName": company_name,
                    "exchange": row[10],
                    "isTracked": symbol in tracked_symbols,
                    "inWatchlist": symbol in watchlist_symbols,
                    "currentPrice": float(row[11]) if row[11] is not None else None,
                    "dayHigh": float(row[12]) if row[12] is not None else None,
                    "dayLow": float(row[13]) if row[13] is not None else None,
                    "dayChangePct": float(row[14]) if row[14] is not None else None,
                    "high52w": float(row[15]) if row[15] is not None else None,
                    "low52w": float(row[16]) if row[16] is not None else None,
                    "support": float(row[17]) if row[17] not in (None, 0, 0.0) else None,
                    "resistance": float(row[18]) if row[18] not in (None, 0, 0.0) else None,
                    "lastAnalyzedAt": row[19],
                    "currentSignal": current_signal,
                    "currentConfidence": float(row[21] if row[21] is not None else row[5] or 0),
                    "currentGateStatus": current_gate_status,
                    "isInvalidated": current_signal.upper() != str(row[4] or "").upper(),
                    "liquidityScore": int(row[23]) if row[23] is not None else None,
                    "tradabilityClass": row[24],
                    "investabilityClass": row[25],
                    "liquidityStars": int(row[26]) if row[26] is not None else None,
                    "exitRisk": int(row[27]) if row[27] is not None else None,
                    "adtvCr": float(row[28]) if row[28] is not None else None,
                    "decisionFusion": fusion or None,
                    "opportunityScore": fusion.get("opportunityScore"),
                    "backtestSupport": backtest_support,
                    "approachingBreakout": bool(alert_breakout_ctx.get("approachingBreakout", False)),
                    "volumeAcceleration": bool(alert_breakout_ctx.get("volumeAcceleration", False)),
                }
            )
        _append_live_universe_alerts(
            conn,
            items,
            tracked_symbols,
            watchlist_symbols,
            effective_limit,
            strategy_performance,
        )

    # Deduplicate by company name — removes BSE-code vs NSE-symbol duplicates for the same company
    items = _dedup_alerts_by_company(items)
    items.sort(key=_alert_sort_key, reverse=True)
    return {"items": items, "count": len(items)}


def list_ticker_opportunities(
    account_value: float = 200000.0,
    max_positions: int = 4,
    min_confidence: float = 60.0,
    exchange: str = "",
) -> dict:
    universe = list_ticker_universe(
        query="",
        signal="",
        exchange=exchange,
        relevant_only=True,
        offset=0,
        limit=500,
        tradability_class="",
    )
    candidates: list[dict] = []
    for row in universe.get("items", []):
        fusion = row.get("decisionFusion") or {}
        if not fusion:
            continue
        candidates.append(
            {
                "symbol": row.get("symbol"),
                "companyName": row.get("companyName"),
                "decisionFusion": fusion,
            }
        )
    ranked = rank_opportunities(
        candidates=candidates,
        account_value=float(account_value),
        max_positions=max_positions,
        min_confidence=float(min_confidence),
    )
    ranked["asOf"] = datetime.now(timezone.utc).isoformat()
    ranked["sourceUniverseCount"] = int(universe.get("total") or 0)
    ranked["candidateCount"] = len(candidates)
    return ranked


def list_crossover_alerts(limit: int = 200, hours: int = 72) -> dict:
    """Return recent strategy crossover alerts within the last `hours` hours."""
    _ensure_db()
    cutoff_iso = datetime.fromtimestamp(
        time.time() - hours * 3600, tz=timezone.utc
    ).isoformat()
    with connect_db(_db_path(), timeout=15) as conn:
        rows = conn.execute(
            """
            SELECT id, symbol, severity, signal, confidence, message, event_at, created_at, strategy_id
            FROM ticker_alerts
            WHERE alert_type = 'crossover' AND created_at >= ?
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (cutoff_iso, max(1, min(500, limit))),
        ).fetchall()
    items = [
        {
            "id":         int(row[0]),
            "symbol":     row[1],
            "sector":     get_sector(row[1]),
            "severity":   row[2],
            "signal":     row[3],
            "confidence": round(float(row[4] or 0), 4),
            "message":    row[5],
            "eventAt":    row[6],
            "createdAt":  row[7],
            "strategyId": row[8] or "",
        }
        for row in rows
    ]
    return {"items": items, "count": len(items), "hours": hours}


def get_ticker_scan_status() -> dict:
    _ensure_db()
    active = 0
    listing_active = 0
    nse_ct = 0
    bse_ct = 0
    sme_ct = 0
    gate_rows: list[tuple] = []
    rejected_ct = 0
    downgraded_ct = 0
    total_alerts = 0
    last_run = None
    db_busy = False
    progress_row = None
    try:
        with connect_db(_db_path(), timeout=1) as conn:
            progress_row = _read_scan_progress(conn)
            active = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1").fetchone()[0]
            listing_active = conn.execute("SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1").fetchone()[0]
            nse_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'NSE'").fetchone()[0]
            bse_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'BSE'").fetchone()[0]
            sme_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe_listings WHERE active = 1 AND exchange = 'SME'").fetchone()[0]
            gate_rows = conn.execute(
                """
                SELECT COALESCE(last_gate_status, ''), COUNT(1)
                FROM ticker_universe
                WHERE active = 1 AND COALESCE(last_gate_status, '') != ''
                GROUP BY COALESCE(last_gate_status, '')
                """
            ).fetchall()
            rejected_ct = conn.execute(
                "SELECT COUNT(1) FROM ticker_universe WHERE active = 1 AND last_gate_status = 'rejected'"
            ).fetchone()[0]
            downgraded_ct = conn.execute(
                "SELECT COUNT(1) FROM ticker_universe WHERE active = 1 AND last_gate_status = 'downgraded'"
            ).fetchone()[0]
            total_alerts = conn.execute("SELECT COUNT(1) FROM ticker_alerts").fetchone()[0]
            last_run = conn.execute(
                "SELECT started_at, finished_at, symbols_scanned, alerts_created, source FROM ticker_scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
    except sqlite3.OperationalError:
        db_busy = True

    running = bool(_scanner_state.get("running", False) or _scan_execution_lock.locked())
    syms_done = int(_scanner_state.get("symbolsProcessed", 0))
    syms_total = int(_scanner_state.get("symbolsTotal", 0))
    if progress_row:
        progress_total = int(progress_row.get("totalSymbols", 0))
        progress_next = int(progress_row.get("nextIndex", 0))
        # Only fall back to the DB progress record when in-memory has nothing
        # (e.g. after a server restart).  Using max() caused the stale count
        # from a previous larger scan to persist and confuse users.
        if (not running) and syms_total == 0:
            syms_total = progress_total
            syms_done = max(syms_done, min(progress_next, syms_total))
    if running and syms_total <= 0 and active > 0:
        syms_total = int(active)
        syms_done = max(0, min(syms_done, syms_total))

    if int(listing_active or 0) <= 0:
        # Backward compatibility for older DBs before listings table exists/populates.
        listing_active = int(active)
        # Fall back to the canonical universe exchange split when listings are unavailable.
        if listing_active > 0:
            try:
                with connect_db(_db_path(), timeout=1) as conn:
                    nse_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1 AND exchange = 'NSE'").fetchone()[0]
                    bse_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1 AND exchange = 'BSE'").fetchone()[0]
                    sme_ct = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active = 1 AND exchange = 'SME'").fetchone()[0]
            except sqlite3.OperationalError:
                pass
    gate_status_counts = {str(row[0]): int(row[1]) for row in gate_rows}
    last_error = _scanner_state.get("lastError")
    if not last_error and progress_row:
        progress_status = str(progress_row.get("status") or "")
        if progress_status == "interrupted":
            last_error = str(progress_row.get("lastError") or "scan_interrupted_resume_available")
    if db_busy and not last_error:
        last_error = "db_busy"

    return {
        "running": running,
        "scannerRunning": running,
        "symbolsProcessed": syms_done,
        "symbolsTotal": syms_total,
        "progressPct": round(syms_done / syms_total * 100, 1) if syms_total > 0 else 0.0,
        "resumeFrom": int(_scanner_state.get("resumeFrom", 0)),
        "lastRunAt": _scanner_state.get("lastRunAt"),
        "nextRunAt": _scanner_state.get("nextRunAt"),
        "lastDurationMs": int(_scanner_state.get("lastDurationMs", 0)),
        "lastError": last_error,
        "phase": str(_scanner_state.get("phase") or "idle"),
        "currentSymbol": _scanner_state.get("currentSymbol"),
        "blockedSymbols": list(_scanner_state.get("blockedSymbols") or []),
        "activeTickers": int(listing_active or active),
        "scanUniverseTickers": int(active),
        "exchangeCounts": {"NSE": int(nse_ct), "BSE": int(bse_ct), "SME": int(sme_ct)},
        "gateStatusCounts": gate_status_counts,
        "rejectedTickers": int(rejected_ct),
        "downgradedTickers": int(downgraded_ct),
        "totalAlerts": int(total_alerts),
        "lastRun": {
            "startedAt": last_run[0],
            "finishedAt": last_run[1],
            "symbolsScanned": int(last_run[2]),
            "alertsCreated": int(last_run[3]),
            "source": last_run[4],
        } if last_run else None,
        "intervalSeconds": int(_SCAN_INTERVAL_SECONDS),
    }


_SCAN_IDLE_SLEEP_SECONDS = 300


def _scanner_now() -> datetime:
    return datetime.now(timezone.utc)


def _scanner_should_run(now: datetime, first: bool, post_close_done: object) -> tuple[bool, object]:
    """Session-aware gate: run at startup, during trading-day sessions, and once after each close.
    Returns (run, post_close_done) where the marker is the IST date of the last post-close run."""
    from src.services.market_state_service import scan_phase
    phase = scan_phase(now)
    ist_day = (now.astimezone(timezone(timedelta(hours=5, minutes=30)))).date()
    if phase == "post_close":
        if post_close_done == ist_day:
            return False, post_close_done
        return True, ist_day
    return (first or phase == "session"), post_close_done


def _scanner_loop() -> None:
    """Background loop: deep scan at startup and in market sessions (every interval), once after the close,
    nothing on weekends, holidays, overnight or pre-open."""
    first = True
    post_close_done: object = None
    while True:
        run, post_close_done = _scanner_should_run(_scanner_now(), first, post_close_done)
        if not run:
            wait_seconds = _SCAN_IDLE_SLEEP_SECONDS
            _scanner_state["phase"] = "idle"
            _scanner_state["nextRunAt"] = datetime.fromtimestamp(time.time() + wait_seconds, tz=timezone.utc).isoformat()
            time.sleep(wait_seconds)
            continue
        first = False
        completed = False
        try:
            result = run_ticker_scan(force_universe_refresh=False)
            completed = bool((result or {}).get("completed", False))
        except Exception as exc:
            _scanner_state["running"] = False
            _scanner_state["lastError"] = str(exc)

        wait_seconds = max(30, _SCAN_INTERVAL_SECONDS) if completed else 15
        next_at = time.time() + wait_seconds
        _scanner_state["nextRunAt"] = datetime.fromtimestamp(next_at, tz=timezone.utc).isoformat()
        time.sleep(wait_seconds)


def start_background_scanner() -> bool:
    global _scanner_started
    with _scanner_lock:
        if _scanner_started:
            return False
        thread = threading.Thread(target=_scanner_loop, daemon=True, name="ticker-intelligence-scanner")
        thread.start()
        _scanner_started = True
        return True


def reset_ticker_history(clear_rag_snapshots: bool = True) -> dict:
    """Clear all persisted alerts, scan history, and (optionally) RAG snapshots.

    Returns a summary of deleted counts for each category.
    """
    _ensure_db()
    deleted_alerts = 0
    deleted_rag_docs = 0

    with connect_db(_db_path(), timeout=10) as conn:
        deleted_alerts = conn.execute("DELETE FROM ticker_alerts").rowcount
        conn.execute(
            """
            UPDATE ticker_universe
            SET last_signal      = '',
                last_confidence  = 0.0,
                last_event_at    = NULL,
                last_snapshot    = NULL,
                current_price    = NULL,
                day_high         = NULL,
                day_low          = NULL,
                day_change_pct   = NULL
            """
        )
        try:
            conn.execute("DELETE FROM ticker_scan_runs")
        except sqlite3.OperationalError:
            pass
        conn.commit()
    if clear_rag_snapshots:
        # Snapshot documents live in AIAD's knowledge store (revisions are kept there).
        from src.services.knowledge_client import purge_source_type
        deleted_rag_docs = int(purge_source_type("ticker_snapshot").get("documents") or 0)

    sse_count = 0
    with _sse_queue_lock:
        sse_count = len(_sse_alert_queue)
        _sse_alert_queue.clear()

    return {
        "reset": True,
        "deleted": {
            "alerts": deleted_alerts,
            "ragDocuments": deleted_rag_docs,
            "sseQueueItems": sse_count,
            "singleTickerCacheEntries": 0,
        },
    }
