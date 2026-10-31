"""
market_config.py — Dynamic market constants built from NSE public data.

Fetches (and caches to disk) NSE's official instrument lists to auto-build:
  - KEYWORD_TICKER_MAP   — company keyword → NSE symbol
  - INDIA_FEED_QUERIES   — Google RSS search queries covering all Nifty 500 stocks
  - SECTOR_BENCHMARKS    — sector → top benchmark stocks

Cache: data/config/market_config.json  (refreshed when >24 h old)

NSE public sources (no auth, no API key):
  Nifty 500 list (500 stocks + industry):
    https://archives.nseindia.com/content/indices/ind_nifty500list.csv
  Full equity list (symbol + company name):
    https://archives.nseindia.com/content/equities/EQUITY_L.csv
"""

from __future__ import annotations

import csv
import io
import json
import logging
import threading
import time
import urllib.request
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)
from typing import NamedTuple
from src.core.numbers import finite_or

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths & config
# ---------------------------------------------------------------------------

_CONFIG_DIR  = BROKER_DATA_DIR / "config"
_CACHE_FILE  = _CONFIG_DIR / "market_config.json"
_CACHE_TTL   = 24 * 60 * 60          # 24 hours
_NIFTY500_URL = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
_EQUITY_URL   = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"

_NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept":          "text/html,application/xhtml+xml,text/csv,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer":         "https://www.nseindia.com/",
}

# ---------------------------------------------------------------------------
# Hard-coded fallbacks (activated when NSE is unreachable)
# ---------------------------------------------------------------------------

_STATIC_KEYWORD_MAP: list[tuple[str, str]] = [
    ("reliance industries", "RELIANCE"), ("reliance", "RELIANCE"),
    ("hdfc bank", "HDFCBANK"), ("icici bank", "ICICIBANK"),
    ("axis bank", "AXISBANK"), ("kotak bank", "KOTAKBANK"),
    ("indusind bank", "INDUSINDBK"), ("bank of baroda", "BANKBARODA"),
    ("state bank of india", "SBIN"), ("sbi", "SBIN"),
    ("infosys", "INFY"), ("tcs", "TCS"), ("wipro", "WIPRO"),
    ("hcltech", "HCLTECH"), ("ltimindtree", "LTIM"),
    ("tech mahindra", "TECHM"), ("l&t", "LT"), ("lt", "LT"),
    ("bharti airtel", "BHARTIARTL"), ("adani enterprises", "ADANIENT"),
    ("adani ports", "ADANIPORTS"), ("adani power", "ADANIPOWER"),
    ("power grid", "POWERGRID"), ("ntpc", "NTPC"), ("ongc", "ONGC"),
    ("coal india", "COALINDIA"), ("tata motors", "TATAMOTORS"),
    ("maruti", "MARUTI"), ("mahindra", "M&M"), ("m&m", "M&M"),
    ("bajaj auto", "BAJAJ-AUTO"), ("bajaj finance", "BAJFINANCE"),
    ("sun pharma", "SUNPHARMA"), ("dr reddy", "DRREDDY"),
    ("cipla", "CIPLA"), ("ultratech", "ULTRACEMCO"),
    ("asian paints", "ASIANPAINT"), ("hindustan unilever", "HINDUNILVR"),
    ("itc", "ITC"), ("nestle india", "NESTLEIND"), ("titan", "TITAN"),
    ("jsw steel", "JSWSTEEL"), ("tata steel", "TATASTEEL"),
    ("hindalco", "HINDALCO"), ("grasim", "GRASIM"),
    ("eicher motors", "EICHERMOT"), ("hero motocorp", "HEROMOTOCO"),
    ("britannia", "BRITANNIA"), ("divis labs", "DIVISLAB"),
    ("apollo hospitals", "APOLLOHOSP"), ("pidilite", "PIDILITIND"),
    ("dlf", "DLF"), ("godrej properties", "GODREJPROP"),
    ("dmart", "DMART"), ("avenue supermarts", "DMART"),
    ("zomato", "ZOMATO"), ("nykaa", "FSN"), ("paytm", "PAYTM"),
    ("irfc", "IRFC"), ("irctc", "IRCTC"),
    # Indices & global
    ("nifty 50", "NIFTY50"), ("nifty", "NIFTY50"),
    ("bank nifty", "NIFTYBANK"), ("sensex", "SENSEX"),
    ("india vix", "INDIAVIX"), ("nifty midcap", "NIFTYMID"),
    ("dow jones", "DJI"), ("s&p 500", "SPX"),
    ("nasdaq", "NDX"), ("vix", "VIX"),
    ("brent", "BRENT"), ("wti", "WTI"),
    ("gold", "XAUUSD"), ("silver", "XAGUSD"),
    ("copper", "COPPER"), ("dollar index", "DXY"), ("fed", "DXY"),
]

_STATIC_SECTOR_BENCHMARKS: dict[str, list[dict]] = {
    "FINANCIAL SERVICES": [
        {"symbol": "HDFCBANK",  "name": "HDFC Bank",   "sector": "FINANCIAL SERVICES"},
        {"symbol": "ICICIBANK", "name": "ICICI Bank",  "sector": "FINANCIAL SERVICES"},
        {"symbol": "SBIN",      "name": "SBI",         "sector": "FINANCIAL SERVICES"},
    ],
    "INFORMATION TECHNOLOGY": [
        {"symbol": "TCS",  "name": "TCS",     "sector": "INFORMATION TECHNOLOGY"},
        {"symbol": "INFY", "name": "Infosys", "sector": "INFORMATION TECHNOLOGY"},
    ],
    "OIL GAS & CONSUMABLE FUELS": [
        {"symbol": "RELIANCE", "name": "Reliance Industries", "sector": "OIL GAS & CONSUMABLE FUELS"},
        {"symbol": "ONGC",     "name": "ONGC",                "sector": "OIL GAS & CONSUMABLE FUELS"},
    ],
    "FAST MOVING CONSUMER GOODS": [
        {"symbol": "HINDUNILVR", "name": "Hindustan Unilever", "sector": "FAST MOVING CONSUMER GOODS"},
        {"symbol": "ITC",        "name": "ITC",                "sector": "FAST MOVING CONSUMER GOODS"},
    ],
    "AUTOMOBILE AND AUTO COMPONENTS": [
        {"symbol": "MARUTI",     "name": "Maruti Suzuki", "sector": "AUTOMOBILE AND AUTO COMPONENTS"},
        {"symbol": "TATAMOTORS", "name": "Tata Motors",   "sector": "AUTOMOBILE AND AUTO COMPONENTS"},
    ],
    "PHARMA": [
        {"symbol": "SUNPHARMA", "name": "Sun Pharma", "sector": "PHARMA"},
        {"symbol": "DRREDDY",   "name": "Dr Reddy's", "sector": "PHARMA"},
    ],
    "METALS & MINING": [
        {"symbol": "TATASTEEL", "name": "Tata Steel", "sector": "METALS & MINING"},
        {"symbol": "HINDALCO",  "name": "Hindalco",   "sector": "METALS & MINING"},
    ],
    "CAPITAL GOODS": [
        {"symbol": "LT",        "name": "L&T",         "sector": "CAPITAL GOODS"},
        {"symbol": "SIEMENS",   "name": "Siemens India","sector": "CAPITAL GOODS"},
    ],
    "POWER": [
        {"symbol": "NTPC",       "name": "NTPC",         "sector": "POWER"},
        {"symbol": "POWERGRID",  "name": "Power Grid",   "sector": "POWER"},
        {"symbol": "ADANIPOWER", "name": "Adani Power",  "sector": "POWER"},
    ],
    "CONSUMER SERVICES": [
        {"symbol": "IRCTC",    "name": "IRCTC",    "sector": "CONSUMER SERVICES"},
        {"symbol": "INFOEDGE", "name": "Info Edge", "sector": "CONSUMER SERVICES"},
    ],
}

_DEFAULT_INDIA_QUERIES: list[str] = [
    "india stock market", "nse india", "bse sensex", "nifty 50", "bank nifty",
    "rbi monetary policy", "india cpi inflation", "india gdp", "india budget",
    "fii flows india", "dii flows india", "india earnings season",
    "reliance industries news", "hdfc bank news", "icici bank news", "sbi news",
    "infosys news", "tcs news", "bharti airtel news", "adani enterprises news",
    "tata motors news", "bajaj finance news", "sun pharma news",
    "it sector india stocks", "pharma sector india stocks", "auto sector india stocks",
    "banking sector india stocks", "defence stocks india", "railway stocks india",
    "india ipo market", "india results today",
]

# ---------------------------------------------------------------------------
# Internal state
# ---------------------------------------------------------------------------

class _Config(NamedTuple):
    keyword_ticker_map: list[tuple[str, str]]
    india_feed_queries: list[str]
    sector_benchmarks:  dict[str, list[dict]]
    built_at: float


_lock   = threading.Lock()
_config: _Config | None = None       # module-level cache


# ---------------------------------------------------------------------------
# NSE fetch helpers
# ---------------------------------------------------------------------------

def _fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=_NSE_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _fetch_nifty500() -> list[dict]:
    """Return [{symbol, name, industry}, ...] for Nifty 500 stocks."""
    text = _fetch_text(_NIFTY500_URL)
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for row in reader:
        symbol = (row.get("Symbol") or row.get("SYMBOL") or "").strip().upper()
        name   = (row.get("Company Name") or row.get("NAME OF COMPANY") or "").strip()
        industry = (row.get("Industry") or row.get("INDUSTRY") or "").strip().upper()
        if symbol and name:
            rows.append({"symbol": symbol, "name": name, "industry": industry})
    return rows


def _fetch_equity_list() -> list[dict]:
    """Return [{symbol, name}, ...] for all NSE-listed equities."""
    text = _fetch_text(_EQUITY_URL)
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for row in reader:
        symbol = (row.get("SYMBOL") or "").strip().upper()
        name   = (row.get("NAME OF COMPANY") or "").strip()
        if symbol and name:
            rows.append({"symbol": symbol, "name": name})
    return rows


# ---------------------------------------------------------------------------
# Build helpers
# ---------------------------------------------------------------------------

def _name_to_keywords(name: str, symbol: str = "") -> list[str]:
    """Searchable keywords from a company name: the full name and the name without filler words ("bata india limited",
    "bata"). T-1631: no first-word shorthand ("indian" from Indian Bank, "bank" from Bank of Baroda tagged the wrong
    stock in news) unless it is a hand-made alias of this symbol in _STATIC_KEYWORD_MAP ("maruti")."""
    stop = {"limited", "ltd", "india", "industries", "corporation", "company",
            "enterprises", "holdings", "group", "and", "the", "of", "private",
            "public", "pvt", "co", "inc", "plc"}
    full = name.lower().strip()
    # Remove common suffixes like "limited", "ltd."
    clean = full.replace(".", "").replace(",", "")
    words = [w for w in clean.split() if w not in stop]
    candidates: list[str] = []
    if full: candidates.append(full)
    if words: candidates.append(" ".join(words))
    if len(words) >= 2 and (words[0], symbol) in _STATIC_KEYWORD_MAP:
        candidates.append(words[0])  # curated first-word alias only
    # Deduplicate preserving order
    seen: set[str] = set()
    result: list[str] = []
    for c in candidates:
        if c and c not in seen and len(c) >= 2:
            seen.add(c)
            result.append(c)
    return result


def _build_from_nifty500(rows: list[dict]) -> _Config:
    """Build all dynamic constants from Nifty 500 stock list."""
    keyword_map: list[tuple[str, str]] = []
    sector_map: dict[str, list[dict]] = {}
    seen_kw: set[str] = set()

    for r in rows:
        symbol   = r["symbol"]
        name     = r["name"]
        industry = r.get("industry", "")

        # Keyword → ticker mapping
        for kw in _name_to_keywords(name, symbol):
            if kw not in seen_kw:
                seen_kw.add(kw)
                keyword_map.append((kw, symbol))

        # Sector benchmarks (keep first 3 per sector)
        if industry:
            sector_map.setdefault(industry, [])
            if len(sector_map[industry]) < 3:
                sector_map[industry].append({"symbol": symbol, "name": name, "sector": industry})

    # Merge static entries (add known aliases not present in Nifty 500)
    static_kw_syms = {v for _, v in keyword_map}
    for kw, sym in _STATIC_KEYWORD_MAP:
        if kw not in seen_kw and sym not in static_kw_syms:
            keyword_map.append((kw, sym))
            seen_kw.add(kw)

    # Sort by keyword length desc so longer/more-specific keywords match first
    keyword_map.sort(key=lambda x: len(x[0]), reverse=True)

    # Build feed queries from company names (top 500)
    query_set: set[str] = set(_DEFAULT_INDIA_QUERIES)
    for r in rows[:200]:  # top 200 stocks get individual news queries
        name_clean = r["name"].lower()
        query_set.add(f"{name_clean} news")
        query_set.add(f"{name_clean} stock nse")
    india_queries = sorted(query_set)

    # Merge sector benchmarks
    for sector, benchmarks in _STATIC_SECTOR_BENCHMARKS.items():
        sector_map.setdefault(sector, benchmarks[:3])

    return _Config(
        keyword_ticker_map=keyword_map,
        india_feed_queries=india_queries,
        sector_benchmarks=sector_map,
        built_at=time.time(),
    )


# ---------------------------------------------------------------------------
# Disk cache
# ---------------------------------------------------------------------------

def _save_cache(cfg: _Config) -> None:
    try:
        _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "keyword_ticker_map": list(cfg.keyword_ticker_map),
            "india_feed_queries": cfg.india_feed_queries,
            "sector_benchmarks":  cfg.sector_benchmarks,
            "built_at":           cfg.built_at,
        }
        _CACHE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        log.info("market_config: saved cache (%d keywords, %d queries, %d sectors)",
                 len(cfg.keyword_ticker_map), len(cfg.india_feed_queries), len(cfg.sector_benchmarks))
    except Exception as exc:
        log.warning("market_config: failed to save cache: %s", exc)


def _load_cache() -> _Config | None:
    if not _CACHE_FILE.exists():
        return None
    try:
        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        return _Config(
            keyword_ticker_map=[tuple(p) for p in data["keyword_ticker_map"]],
            india_feed_queries=data["india_feed_queries"],
            sector_benchmarks=data["sector_benchmarks"],
            built_at=finite_or(data.get("built_at"), 0),
        )
    except Exception as exc:
        log.warning("market_config: failed to load cache: %s", exc)
        return None


def _static_fallback() -> _Config:
    static_queries = list(_DEFAULT_INDIA_QUERIES)
    return _Config(
        keyword_ticker_map=_STATIC_KEYWORD_MAP,
        india_feed_queries=static_queries,
        sector_benchmarks=_STATIC_SECTOR_BENCHMARKS,
        built_at=0.0,   # mark as immediately stale so next run re-fetches
    )


# ---------------------------------------------------------------------------
# Background refresh
# ---------------------------------------------------------------------------

def _refresh_in_background() -> None:
    def _worker() -> None:
        try:
            log.info("market_config: fetching Nifty 500 list from NSE…")
            rows = _fetch_nifty500()
            if not rows:
                log.warning("market_config: Nifty 500 returned empty — trying equity list")
                equity = _fetch_equity_list()
                rows = [{"symbol": r["symbol"], "name": r["name"], "industry": ""} for r in equity]
            cfg = _build_from_nifty500(rows)
            _save_cache(cfg)
            global _config
            with _lock:
                _config = cfg
            log.info("market_config: dynamic constants refreshed (%d tickers)", len(cfg.keyword_ticker_map))
        except Exception as exc:
            log.warning("market_config: background refresh failed: %s", exc)

    t = threading.Thread(target=_worker, daemon=True, name="market-config-refresh")
    t.start()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _get_config() -> _Config:
    """Return config, loading from cache or falling back to static defaults."""
    global _config
    with _lock:
        if _config is not None:
            return _config
        cached = _load_cache()
        if cached is not None:
            _config = cached
            # Verify cache has content (issue #1 fix: cache showing 0 symbols)
            if len(_config.keyword_ticker_map) > 0:
                # Kick off background refresh if stale
                if time.time() - cached.built_at > _CACHE_TTL:
                    _refresh_in_background()
                return _config
            # Cache exists but is empty — treat as missing
        # No valid cache — use static defaults and fetch in background
        _config = _static_fallback()
        _refresh_in_background()
        return _config


def get_keyword_ticker_map() -> list[tuple[str, str]]:
    """Return the keyword → NSE symbol map (auto-built from Nifty 500)."""
    return _get_config().keyword_ticker_map


def get_india_feed_queries() -> list[str]:
    """Return Google RSS search queries for Indian stocks."""
    return _get_config().india_feed_queries


def get_sector_benchmarks() -> dict[str, list[dict]]:
    """Return sector → benchmark stock list, keyed by NSE industry name."""
    return _get_config().sector_benchmarks


def force_refresh() -> None:
    """Trigger an immediate async refresh of all dynamic constants."""
    _refresh_in_background()


# Trigger a refresh at import time if cache is missing or stale
_get_config()

# ---------------------------------------------------------------------------
# Static constants (linguistic rules — cannot be auto-generated from market data)
# ---------------------------------------------------------------------------

# Global macro search queries used to build RSS feeds
GLOBAL_IMPACT_QUERIES: list[str] = [
    "us federal reserve rates", "us inflation cpi pce", "us non farm payrolls",
    "us gdp", "us treasury yield", "dollar index dxy", "us recession risk",
    "brent crude oil", "opec production", "gold prices", "copper prices",
    "china gdp", "china pmi", "yuan exchange rate", "bank of japan policy",
    "yen usd", "ecb interest rates", "eurozone inflation", "uk inflation",
    "middle east oil risk", "russia ukraine commodity impact",
    "us china tariff war", "semiconductor supply chain",
    "shipping freight rates", "global risk sentiment",
]

# Sentiment factor rules: (factor_id, trigger_keywords)
FACTOR_RULES: list[tuple[str, list[str]]] = [
    ("tariff-relaxation",    ["tariff", "trade deal", "import duty", "duty cut"]),
    ("risk-aversion",        ["risk-off", "selloff", "flight to safety"]),
    ("market-swing",         ["volatility", "swing", "whipsaw", "sharp move"]),
    ("fed-path",             ["fed", "federal reserve", "rate cut", "rate hike"]),
    ("rate-cycle",           ["rbi", "policy rate", "repo", "yield"]),
    ("currency-move",        ["rupee", "dollar index", "forex", "fx"]),
    ("oil-price-swing",      ["crude", "brent", "wti", "oil"]),
    ("inflation-shock",      ["cpi", "inflation", "price pressure", "sticky inflation"]),
    ("growth-surprise",      ["gdp", "pmi", "iip", "industrial output"]),
    ("liquidity-shift",      ["liquidity", "open market operation", "omo", "cash reserve ratio"]),
    ("fii-flow",             ["fii", "foreign inflows", "foreign outflows", "institutional flows"]),
    ("dii-flow",             ["dii", "domestic inflows", "domestic funds"]),
    ("earnings-momentum",    ["earnings beat", "profit growth", "guidance upgrade", "margin expansion"]),
    ("earnings-risk",        ["earnings miss", "profit warning", "guidance cut", "margin pressure"]),
    ("credit-risk",          ["npa", "slippage", "credit cost", "default"]),
    ("policy-risk",          ["regulation", "compliance", "ban", "restriction", "policy uncertainty"]),
    ("geopolitical-risk",    ["geopolitical", "conflict", "war", "sanctions"]),
    ("commodity-cost",       ["input cost", "raw material", "commodity prices"]),
    ("supply-chain",         ["shipment delay", "logistics", "freight", "container rates"]),
    ("ipo-sentiment",        ["ipo", "listing", "anchor book", "subscription"]),
    ("capex-cycle",          ["capex", "order inflow", "project pipeline", "infra spend"]),
    ("consumption-trend",    ["demand recovery", "consumption", "urban demand", "rural demand"]),
    ("banking-liquidity",    ["deposit growth", "credit growth", "loan growth", "net interest margin"]),
    ("defensive-rotation",   ["defensive", "safe haven", "quality rotation"]),
    ("risk-on-rotation",     ["risk-on", "cyclical rally", "beta trade"]),
    ("global-yield-shock",   ["treasury yield", "bond selloff", "yield spike"]),
    ("currency-intervention",["forex intervention", "currency support", "reserve bank intervention"]),
]

