"""
Offline data store — keeps copies of Kite instrument data and candle data
on local disk so the app can function without a live Kite connection.

Responsibilities:
  1. ISIN → (tradingsymbol, exchange) lookup (populated from live holdings + instrument CSV)
  2. Instrument list cache: NSE + BSE EQ instruments from Kite
  3. Per-symbol daily candle cache (for offline resilience)
  4. Bulk "snapshot everything" sync function

Data is stored under  data/tickers/  (separate from data/zerodha/ candle files).
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

_log = logging.getLogger(__name__)

_DATA_DIR   = BROKER_DATA_DIR / "tickers"
_ISIN_MAP   = _DATA_DIR / "isin_to_symbol.json"
_INST_NSE   = _DATA_DIR / "instruments_nse.json"
_INST_BSE   = _DATA_DIR / "instruments_bse.json"
# T-963: the offline copy follows the one instrument-list policy (broker_positions.instrument_catalogue): it is
# "fresh" only when saved on today's IST day, every file carries savedAt / asOf, and an older copy is labelled
# with its date (instrument_cache_label) and never presented as today's list.
# Bump this when the download_instruments schema changes so old cached files
# are automatically treated as stale and re-downloaded on the next run.
_INST_SCHEMA_VERSION = 2  # v2: added segment-based exchange tagging + ETF/SME filtering

# Kite tags several non-equity instruments as instrument_type="EQ" too: State
# Development Loans / G-Secs / T-Bills (name contains a coupon "%" and/or one
# of these keywords). These are real Kite instrument rows, just not stocks —
# excluded so the ticker-scan universe only contains genuine tradeable equities.
_BOND_NAME_KEYWORDS = ("SDL", "GOI", "G-SEC", "GSEC", "T-BILL", "TBILL", "FRB", "STRIPS", "GS CL", "GILT")

import re as _re
_GS_SECURITY_SYM_RE = _re.compile(r'^GS\d{2}[A-Z]{3}\d{2}|^\d+\.\d+GS\d{4}', _re.IGNORECASE)

# Add near the top of the file
_NON_STOCK_KEYWORDS = (
    "ETF",
    "EXCHANGE TRADED FUND",
    "LIQUID",
    "BEES",
    "GOLD",
    "SILVER",
    "NIFTY",
    "SENSEX",
    "BANKEX",
    "BANK ETF",
    "FUND",
    "MUTUAL FUND",
    "REIT",
    "INVIT",
    "BOND",
    "SDL",
    "GSEC",
    "G-SEC",
    "TREASURY",
    "TBILL",
    "T-BILL",
    "CPSE",
)

def _looks_like_bond(name: str) -> bool:
    name_u = (name or "").upper()
    if "%" in name_u:
        return True
    return any(keyword in name_u for keyword in _BOND_NAME_KEYWORDS)


def _looks_like_govt_security_symbol(sym: str) -> bool:
    """Return True for government security trading symbols like GS06NOV61, 6.79GS2034."""
    return bool(_GS_SECURITY_SYM_RE.match(sym or ""))

_lock = threading.Lock()


def _dir() -> Path:
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    return _DATA_DIR


# ---------------------------------------------------------------------------
# ISIN map
# ---------------------------------------------------------------------------

def _load_isin_map() -> dict[str, dict]:
    if not _ISIN_MAP.exists():
        return {}
    try:
        return json.loads(_ISIN_MAP.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_isin_map(new_entries: dict[str, dict]) -> None:
    """Merge new_entries into the persisted map (never deletes existing entries)."""
    _dir()
    with _lock:
        existing = _load_isin_map()
        existing.update(new_entries)
        _ISIN_MAP.write_text(
            json.dumps(existing, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


def isin_to_symbol(isin: str) -> tuple[str, str] | None:
    """
    Return (tradingsymbol, exchange) for the given ISIN, or None if not found.
    Checks the ISIN map (built from live holdings syncs) first, then the
    instrument cache (built from Kite's instrument CSV download).
    """
    isin = isin.strip().upper()
    if not isin:
        return None

    m = _load_isin_map()
    entry = m.get(isin)
    if entry:
        return entry.get("symbol", ""), entry.get("exchange", "NSE")

    # Fallback: search the instrument cache (Kite instruments CSV doesn't carry ISIN,
    # so this only finds entries we added manually from holdings responses)
    return None


def update_isin_map_from_holdings(holdings: list[dict]) -> None:
    """
    Extract ISIN → symbol mappings from a Kite holdings list and persist them.
    Called every time live Kite holdings are synced.
    """
    new_entries: dict[str, dict] = {}
    for h in holdings:
        isin   = str(h.get("isin")   or "").strip().upper()
        symbol = str(h.get("tradingsymbol") or h.get("symbol") or "").strip().upper()
        exch   = str(h.get("exchange") or "NSE").strip().upper()
        if isin and len(isin) == 12 and symbol:
            new_entries[isin] = {"symbol": symbol, "exchange": exch}
    if new_entries:
        _save_isin_map(new_entries)
        _log.info("offline_data_store: updated ISIN map with %d entries", len(new_entries))


# ---------------------------------------------------------------------------
# Company-name → ticker resolution (for CSV/XLSX imports without a usable ISIN,
# e.g. Groww exports). Kite's instrument dump has no ISIN column, so ISIN
# lookups only ever work for symbols already seen via a live holdings sync.
# Matching on the company name against the full local instrument cache works
# for ANY broker's CSV/XLSX export and needs no live Kite connection.
# ---------------------------------------------------------------------------

_NAME_STOPWORDS = {
    "LTD", "LIMITED", "LFSTL", "LIFESTYLE", "CO", "COMPANY", "PVT", "PRIVATE",
    "IND", "INDIA", "THE", "AND", "CORP", "CORPORATION", "INC", "INDUSTRIES",
    "INDUSTRY", "GROUP",
}
_name_index_cache: dict[str, list[tuple[str, str, frozenset]]] | None = None


def _normalize_name_tokens(name: str) -> frozenset:
    cleaned = re.sub(r"[^A-Z0-9 ]", " ", name.upper())
    tokens = {t for t in cleaned.split() if t and t not in _NAME_STOPWORDS}
    return frozenset(tokens)


def _build_name_index() -> list[tuple[str, str, frozenset]]:
    index: list[tuple[str, str, frozenset]] = []
    for exch in ("NSE", "BSE"):
        for row in load_instruments(exch):
            name = str(row.get("companyName") or "").strip()
            symbol = str(row.get("symbol") or "").strip()
            if not name or not symbol:
                continue
            tokens = _normalize_name_tokens(name)
            if tokens:
                index.append((symbol, row.get("exchange", exch), tokens))
    return index


def resolve_symbol_by_name(company_name: str) -> tuple[str, str] | None:
    """
    Best-effort company-name → (tradingsymbol, exchange) resolution against the
    locally cached NSE+BSE instrument list, using token-overlap (Jaccard-like)
    scoring so abbreviations/suffixes ("LTD", "LFSTL", etc.) don't block a match.
    Returns None if no candidate clears a reasonable similarity threshold.
    """
    global _name_index_cache
    query_tokens = _normalize_name_tokens(company_name)
    if not query_tokens:
        return None

    if _name_index_cache is None:
        _name_index_cache = _build_name_index()

    best: tuple[str, str] | None = None
    best_score = 0.0
    for symbol, exch, tokens in _name_index_cache:
        if not tokens:
            continue
        overlap = query_tokens & tokens
        if not overlap:
            continue
        score = len(overlap) / len(query_tokens | tokens)
        if score > best_score:
            best_score = score
            best = (symbol, exch)

    # Require at least a moderate overlap to avoid false-positive matches.
    if best and best_score >= 0.5:
        return best
    return None



# ---------------------------------------------------------------------------
# Instrument list cache (NSE / BSE EQ instruments from Kite)
# ---------------------------------------------------------------------------

def _inst_path(exchange: str) -> Path:
    return _INST_NSE if exchange.upper() == "NSE" else _INST_BSE


def _ist_today() -> str:
    from src.services.broker_positions import _ist_day
    return _ist_day()


def instrument_cache_label(exchange: str = "NSE") -> dict:
    """Date label of the offline copy: {exchange, savedAt (IST day), asOf, count, isToday, label}."""
    p = _inst_path(exchange)
    out = {"exchange": exchange.upper(), "savedAt": None, "asOf": None, "count": 0, "isToday": False,
           "label": "no offline instrument copy"}
    if not p.exists():
        return out
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {**out, "label": "offline instrument copy unreadable"}
    saved = str(d.get("savedAt") or "")[:10] or None
    is_today = bool(saved) and saved == _ist_today() and d.get("schemaVersion", 1) >= _INST_SCHEMA_VERSION
    out.update({"savedAt": saved, "asOf": d.get("asOf"), "count": int(d.get("count", 0) or 0), "isToday": is_today,
                "label": "today's Kite list" if is_today else f"offline copy from {saved or 'an unknown date'}, "
                                                                "not today's list"})
    return out


def _inst_fresh(exchange: str) -> bool:
    label = instrument_cache_label(exchange)
    return label["isToday"] and label["count"] > 0


def download_instruments(exchange: str = "NSE") -> bool:
    """
    Download the shared Kite instrument catalogue for *exchange* and cache locally.
    Returns True on success.
    """
    try:
        from src.services import broker_positions
        listing = broker_positions.instrument_catalogue(exchange)   # T-963: the one per-IST-day list
        reader = listing["rows"]
        instruments: list[dict] = []
        for row in reader:
            if row.get("instrument_type") != "EQ":
                continue
            name = (row.get("name") or "").strip()
            segment = (row.get("segment") or "").strip().upper()

            # Only accept genuine equity and SME segments.
            # Kite's instrument CSV includes F&O, currency, commodity, and debt
            # instruments — all with valid instrument_type values but wrong segment.
            # An empty segment means an old/missing column — allow it through.
            exch_upper = exchange.strip().upper()
            _VALID_EQUITY_SEGMENTS = {
                "NSE", "BSE",
                "NSE_EQ", "BSE_EQ",
                "NSE_SME", "BSE_SME",
                "SME",
                "",   # allow rows where segment column is absent/empty
            }
            if segment and segment not in _VALID_EQUITY_SEGMENTS and not segment.startswith(exch_upper):
                continue

            try:
                tick_size = float(row.get("tick_size") or 0)
            except (ValueError, TypeError):
                tick_size = 0.0
            try:
                lot_size = int(row.get("lot_size") or 0)
            except (ValueError, TypeError):
                lot_size = 0
            # Kite's per-exchange dump tags several non-equity rows with
            # instrument_type=EQ too: index placeholders (NIFTY 50, etc.),
            # BSE debt/NCD/SDL/mutual-fund-scheme instruments, and Bharat
            # Bond-style ETFs. These always have an empty `name` and/or a
            # zero tick_size/lot_size — real tradeable equities never do.
            # Skipping them keeps the scan universe to genuine stocks only
            # (was inflating the universe from ~7.3K to ~20K+ symbols and
            # making a full scan cycle take 10+ hours).
            if not name or tick_size <= 0 or lot_size <= 0 or _looks_like_bond(name):
                continue
            try:
                token = int(row.get("instrument_token", 0) or 0)
            except (ValueError, TypeError):
                token = 0
            sym  = (row.get("tradingsymbol") or "").strip().upper()

            # Derive exchange from the segment column — more reliable than
            # the `exchange` column which always shows "NSE" or "BSE" even
            # for SME instruments (NSE SME and BSE SME have their own segments).
            if "SME" in segment:
                exch = "SME"
            elif segment.startswith("NSE"):
                exch = "NSE"
            elif segment.startswith("BSE"):
                exch = "BSE"
            else:
                exch = (row.get("exchange") or exchange).strip().upper()

            searchable = f"{sym} {name}".upper()

            if any(word in searchable for word in _NON_STOCK_KEYWORDS):
                continue

            # Exclude government security symbols (GS06NOV61, 6.79GS2034, etc.)
            # that Kite tags as EQ but are actually dated debt instruments.
            if _looks_like_govt_security_symbol(sym):
                continue

            if sym:
                instruments.append({
                    "instrument_token": token,
                    "tradingsymbol": sym,
                    "name": name,
                    "exchange": exch,
                    "tick_size": tick_size,
                    "lot_size": lot_size,
                })

        _dir()
        _inst_path(exchange).write_text(
            json.dumps({
                "exchange":      exchange,
                "savedAt":       listing["ist_day"],
                "asOf":          listing["as_of"],
                "source":        listing["source"],
                "schemaVersion": _INST_SCHEMA_VERSION,
                "count":         len(instruments),
                "data":          instruments,
            }, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        _log.info("offline_data_store: cached %d %s EQ instruments (schema v%d)", len(instruments), exchange, _INST_SCHEMA_VERSION)
        return True
    except Exception as exc:
        _log.error("offline_data_store: instrument download error for %s: %s", exchange, exc)
        return False


def get_instrument_token(symbol: str, exchange: str = "NSE") -> int | None:
    """Look up instrument_token from the local (dated) instrument copy. Callers prefer today's list
    (broker_positions.symbol_index) and use this only as a labelled fallback (T-963)."""
    p = _inst_path(exchange)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        for inst in data.get("data", []):
            if inst.get("tradingsymbol", "").upper() == symbol.upper():
                return int(inst.get("instrument_token") or 0) or None
    except Exception:
        pass
    return None


def load_instruments(exchange: str = "NSE") -> list[dict]:
    """
    Return the cached Kite EQ instrument list for *exchange* as
    [{"symbol", "companyName", "exchange"}, ...] — the shape the ticker
    universe/scanner expects. Empty list if not cached (call
    download_instruments() first, e.g. via /zerodha/offline-data/sync).
    """
    p = _inst_path(exchange)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return [
            {
                "symbol": inst.get("tradingsymbol", "").upper(),
                "companyName": inst.get("name") or inst.get("tradingsymbol", ""),
                "exchange": inst.get("exchange", exchange).upper(),
            }
            for inst in data.get("data", [])
            if inst.get("tradingsymbol")
        ]
    except Exception:
        return []


def instruments_are_fresh(exchange: str = "NSE") -> bool:
    """True only when the offline copy for *exchange* was saved on today's IST day with the current schema (T-963)."""
    return _inst_fresh(exchange)


# ---------------------------------------------------------------------------
# Per-ticker candle store (offline resilience)
# ---------------------------------------------------------------------------

def candle_path(symbol: str, interval: str = "day") -> Path:
    return _dir() / f"{symbol.upper()}_{interval}.json"


def save_candles(symbol: str, candles: list[dict], interval: str = "day") -> None:
    """Merge *candles* into the offline store for *symbol* (deduplicated by date)."""
    if not candles:
        return
    path = candle_path(symbol, interval)
    existing: list[dict] = []
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8")).get("candles", [])
        except Exception:
            existing = []

    merged: dict[str, dict] = {c["date"][:10]: c for c in existing}
    for c in candles:
        d = (c.get("date") or "")[:10]
        if d:
            merged[d] = {**c, "date": d}

    sorted_candles = sorted(merged.values(), key=lambda x: x["date"])
    path.write_text(
        json.dumps({
            "symbol":    symbol.upper(),
            "interval":  interval,
            "updatedAt": datetime.now(timezone.utc).isoformat(),
            "count":     len(sorted_candles),
            "candles":   sorted_candles,
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def load_candles(symbol: str, interval: str = "day") -> list[dict]:
    """Load cached offline candles for *symbol*. Returns [] if not found."""
    path = candle_path(symbol, interval)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("candles", [])
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Offline store status
# ---------------------------------------------------------------------------

def offline_status() -> dict:
    """Return summary of what's cached locally."""
    _dir()
    symbols: list[dict] = []
    for f in sorted(_DATA_DIR.glob("*_day.json")):
        name = f.stem.replace("_day", "")
        if name in ("instruments_nse", "instruments_bse", "isin_to_symbol"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            cl = d.get("candles", [])
            symbols.append({
                "symbol":    name,
                "bars":      len(cl),
                "firstDate": cl[0]["date"] if cl else None,
                "lastDate":  cl[-1]["date"] if cl else None,
                "updatedAt": d.get("updatedAt"),
            })
        except Exception:
            continue

    isin_count = len(_load_isin_map())
    nse_count = 0
    bse_count = 0
    if _INST_NSE.exists():
        try:
            nse_count = json.loads(_INST_NSE.read_text(encoding="utf-8")).get("count", 0)
        except Exception:
            pass
    if _INST_BSE.exists():
        try:
            bse_count = json.loads(_INST_BSE.read_text(encoding="utf-8")).get("count", 0)
        except Exception:
            pass

    nse_fresh = _inst_fresh("NSE")
    bse_fresh = _inst_fresh("BSE")

    return {
        "generatedAt":   datetime.now(timezone.utc).isoformat(),
        "totalSymbols":  len(symbols),
        "isins":         isin_count,
        "instruments":   {
            "NSE": nse_count,
            "BSE": bse_count,
            "NSEfresh": nse_fresh,
            "BSEfresh": bse_fresh,
            # T-963: each copy's date; a copy that is not today's says so.
            "NSElabel": instrument_cache_label("NSE"),
            "BSElabel": instrument_cache_label("BSE"),
        },
        "offline": False,
        "symbols":       symbols,
    }


# ---------------------------------------------------------------------------
# Bulk sync
# ---------------------------------------------------------------------------

def sync_all_offline(symbols: list[str] | None = None) -> dict:
    """
    Download historical candles for all tracked symbols and save to the offline store.
    Also refreshes the Kite instrument cache when stale.
    """
    from src.services.data_fetcher import fetch_candles  # lazy import

    if symbols is None:
        tracked: set[str] = set()
        snap = BROKER_DATA_DIR / "zerodha" / "holdings_snapshot.json"
        if snap.exists():
            try:
                d = json.loads(snap.read_text(encoding="utf-8"))
                hs = d.get("holdings", []) if isinstance(d, dict) else d
                for h in hs:
                    s = str(h.get("symbol") or "").upper().strip()
                    if s:
                        tracked.add(s)
            except Exception:
                pass
        for f in _DATA_DIR.glob("*_day.json"):
            n = f.stem.replace("_day", "")
            if n not in ("instruments_nse", "instruments_bse", "isin_to_symbol"):
                tracked.add(n.upper())
        symbols = sorted(tracked)

    results: list[dict] = []
    for sym in symbols:
        try:
            candles = fetch_candles(sym, force_refresh=False)
            if candles:
                save_candles(sym, candles, interval="day")
                results.append({"symbol": sym, "bars": len(candles), "status": "ok"})
            else:
                results.append({"symbol": sym, "bars": 0, "status": "no_data"})
        except Exception as exc:
            results.append({"symbol": sym, "bars": 0, "status": "error", "error": str(exc)[:120]})

    # Refresh instrument cache when stale
    for exch in ("NSE", "BSE"):
        if not _inst_fresh(exch):
            download_instruments(exch)

    return {
        "synced":  sum(1 for r in results if r["status"] == "ok"),
        "errors":  sum(1 for r in results if r["status"] != "ok"),
        "symbols": results,
    }
