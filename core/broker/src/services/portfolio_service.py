"""
Multi-portfolio management service.

Portfolios:
  - "utkarsh"  : primary — backed by Kite API live sync (+ snapshot fallback)
  - <any name> : CSV-imported — stored in per-portfolio snapshot JSON files

All market data (candles, live prices) always uses Utkarsh's Kite credentials,
regardless of which portfolio is being analysed.  Portfolio snapshots only store
holdings lists — they do NOT store credentials.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Storage helpers
# ---------------------------------------------------------------------------

_DATA_DIR = BROKER_DATA_DIR / "zerodha"

PRIMARY_PORTFOLIO_ID = "utkarsh"
PRIMARY_PORTFOLIO_NAME = "Utkarsh"


def _data_dir() -> Path:
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    return _DATA_DIR


def _meta_path() -> Path:
    return _data_dir() / "portfolios.json"


def _snapshot_path(portfolio_id: str) -> Path:
    if portfolio_id == PRIMARY_PORTFOLIO_ID:
        return _data_dir() / "holdings_snapshot.json"
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", portfolio_id.lower())
    return _data_dir() / f"holdings_snapshot_{safe}.json"


# ---------------------------------------------------------------------------
# Portfolio metadata
# ---------------------------------------------------------------------------

def _load_meta() -> list[dict]:
    p = _meta_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw
        except Exception as exc:   # R11-22: said, not swallowed; an unreadable list reads as no portfolios
            logger.warning("portfolio list unreadable: %s", type(exc).__name__)
    return []


def _save_meta(portfolios: list[dict]) -> None:
    _meta_path().write_text(json.dumps(portfolios, indent=2, ensure_ascii=False), encoding="utf-8")


def _ensure_primary_exists(portfolios: list[dict]) -> list[dict]:
    ids = {p["id"] for p in portfolios}
    if PRIMARY_PORTFOLIO_ID not in ids:
        portfolios.insert(0, {
            "id": PRIMARY_PORTFOLIO_ID,
            "name": PRIMARY_PORTFOLIO_NAME,
            "source": "kite_api",
            "createdAt": datetime.now(timezone.utc).isoformat(),
        })
    return portfolios


def list_portfolios() -> list[dict]:
    """Return all configured portfolios, always including the primary."""
    meta = _load_meta()
    meta = _ensure_primary_exists(meta)
    # Attach holding count from each snapshot
    result = []
    for p in meta:
        holdings = _load_holdings_snapshot(p["id"])
        result.append({
            **p,
            "holdingCount": len(holdings),
            "isPrimary": p["id"] == PRIMARY_PORTFOLIO_ID,
        })
    return result


def upsert_portfolio(portfolio_id: str, name: str, source: str = "csv") -> dict:
    meta = _load_meta()
    meta = _ensure_primary_exists(meta)
    for p in meta:
        if p["id"] == portfolio_id:
            p["name"] = name
            _save_meta(meta)
            return p
    new_p = {
        "id": portfolio_id,
        "name": name,
        "source": source,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    meta.append(new_p)
    _save_meta(meta)
    return new_p


def delete_portfolio(portfolio_id: str) -> bool:
    if portfolio_id == PRIMARY_PORTFOLIO_ID:
        raise ValueError("Cannot delete the primary portfolio")
    meta = _load_meta()
    before = len(meta)
    meta = [p for p in meta if p["id"] != portfolio_id]
    if len(meta) == before:
        return False
    _save_meta(meta)
    snap = _snapshot_path(portfolio_id)
    if snap.exists():
        snap.unlink(missing_ok=True)
    return True


# ---------------------------------------------------------------------------
# Holdings snapshots
# ---------------------------------------------------------------------------

def _load_holdings_snapshot(portfolio_id: str) -> list[dict]:
    path = _snapshot_path(portfolio_id)
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        holdings = payload.get("holdings", []) if isinstance(payload, dict) else payload
        return holdings if isinstance(holdings, list) else []
    except Exception:
        return []


def get_portfolio_holdings(portfolio_id: str) -> list[dict]:
    """
    Load holdings for a given portfolio.
    For the primary portfolio this is called by zerodha_service which may
    try the live Kite API first — here we just return the snapshot.
    """
    return _load_holdings_snapshot(portfolio_id)


def save_portfolio_holdings(portfolio_id: str, holdings: list[dict], source: str = "csv") -> None:
    path = _snapshot_path(portfolio_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "holdings": holdings,
        "source": source,
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# CSV import
# ---------------------------------------------------------------------------

# Column name aliases → canonical field
_COL_MAP: dict[str, str] = {
# Symbol / ticker
    "symbol": "symbol", "scrip": "symbol", "ticker": "symbol", "tradingsymbol": "symbol",
"stock": "symbol", "security": "symbol",
"instrument": "symbol",
"scrip name": "symbol",
# Company name (Zerodha XLSX uses "STOCK NAME" for full company name)
"name": "companyName", "company": "companyName", "company name": "companyName",
"issuer": "companyName", "issuer name": "companyName",
"stock name": "companyName",   # Zerodha XLSX header — full company name, NOT ticker
# Quantity
"qty": "quantity", "qty.": "quantity", "quantity": "quantity", "shares": "quantity",
"no of shares": "quantity",
# Average price / cost
"avg. cost": "avgPrice", "avg cost": "avgPrice", "average price": "avgPrice",
"average cost": "avgPrice", "avgprice": "avgPrice", "avg price": "avgPrice",
"buy price": "avgPrice", "purchase price": "avgPrice", "cost price": "avgPrice",
# LTP / current price
"ltp": "ltp", "last price": "ltp", "current price": "ltp", "market price": "ltp",
"close price": "ltp",
# Current/invested values
"cur. val": "currentValue", "cur val": "currentValue", "current value": "currentValue",
"cur. val.": "currentValue",   # Zerodha XLSX trailing-dot variant
"invested": "invested", "invested value": "invested",
# PnL
"p&l": "pnl", "pnl": "pnl", "profit/loss": "pnl", "profit & loss": "pnl",
"unrealised p&l": "pnl", "net p&l": "pnl",
# Net change % (overall return from cost)
"net chg.": "netChangePct", "net chg": "netChangePct", "net change": "netChangePct",
"net change %": "netChangePct",
# Day change %
"day chg.": "dayChangePct", "day chg": "dayChangePct", "day change": "dayChangePct",
"day change %": "dayChangePct", "1d chg": "dayChangePct",
# Exchange
"exchange": "exchange", "exch": "exchange",
# ISIN
"isin": "isin",
}


# Fallback keyword classifier — used whenever a column header isn't an exact
# match in _COL_MAP. Broker exports (Zerodha/Groww/Upstox/Smallcase/…) phrase
# the same concept differently ("Average buying price" vs "Avg. cost" vs
# "Buy Avg"), so exact-alias matching alone is brittle. Rules are ordered
# most-specific-first — the first rule whose *all* keywords are present wins.
_FUZZY_COL_RULES: list[tuple[tuple[str, ...], str]] = [
    (("isin",), "isin"),
    (("net", "chg"), "netChangePct"),
    (("net", "change"), "netChangePct"),
    (("day", "chg"), "dayChangePct"),
    (("day", "change"), "dayChangePct"),
    (("1d", "chg"), "dayChangePct"),
    (("cur", "val"), "currentValue"),
    (("current", "value"), "currentValue"),
    (("market", "value"), "currentValue"),
    (("closing", "value"), "currentValue"),
    (("invested",), "invested"),
    (("buy", "value"), "invested"),
    (("cost", "value"), "invested"),
    (("p&l",), "pnl"),
    (("pnl",), "pnl"),
    (("profit",), "pnl"),
    (("ltp",), "ltp"),
    (("last", "price"), "ltp"),
    (("current", "price"), "ltp"),
    (("market", "price"), "ltp"),
    (("closing", "price"), "ltp"),
    (("close", "price"), "ltp"),
    (("cmp",), "ltp"),
    (("avg", "price"), "avgPrice"),
    (("average", "price"), "avgPrice"),
    (("avg", "cost"), "avgPrice"),
    (("average", "cost"), "avgPrice"),
    (("avg", "buy"), "avgPrice"),
    (("average", "buy"), "avgPrice"),
    (("buying", "price"), "avgPrice"),
    (("buy", "price"), "avgPrice"),
    (("purchase", "price"), "avgPrice"),
    (("cost", "price"), "avgPrice"),
    (("qty",), "quantity"),
    (("quantity",), "quantity"),
    (("shares",), "quantity"),
    (("units",), "quantity"),
    (("stock", "name"), "companyName"),
    (("company",), "companyName"),
    (("issuer",), "companyName"),
    (("security", "name"), "companyName"),
    (("scrip", "name"), "companyName"),
    (("symbol",), "symbol"),
    (("ticker",), "symbol"),
    (("trading", "symbol"), "symbol"),
    (("instrument",), "symbol"),
    (("scrip",), "symbol"),
    (("exchange",), "exchange"),
]


def _fuzzy_classify_col(col_lower: str) -> str:
    """Best-effort keyword classification for a header cell not found verbatim
    in _COL_MAP. Returns the canonical field name, or the original lowercase
    text if nothing matches (kept as an opaque/ignored column)."""
    for keywords, target in _FUZZY_COL_RULES:
        if all(kw in col_lower for kw in keywords):
            return target
    return col_lower


def _normalise_col(col: str) -> str:
    col_lower = col.strip().lower()
    if col_lower in _COL_MAP:
        return _COL_MAP[col_lower]
    return _fuzzy_classify_col(col_lower)


def _is_valid_isin(isin: str) -> bool:
    """Return True if the string looks like a valid 12-char Indian ISIN (INxxxxxxxxxx)."""
    return bool(isin and len(isin) == 12 and isin[:2].upper() in ("IN",))


_METADATA_SYMBOLS = frozenset({
    "UNIQUE CLIENT CODE", "HOLDINGS STATEMENT", "SUMMARY", "INVESTED VALUE",
    "CLOSING VALUE", "UNREALISED P&L", "UNREALIZED P&L", "NET P&L", "TOTAL",
    "GRAND TOTAL", "STOCK NAME", "ISSUER NAME", "SYMBOL", "INSTRUMENT",
    "COMPANY NAME", "SCRIP NAME", "SR. NO.", "SR NO", "SNO",
})


def _is_metadata_row(symbol: str, quantity: float, avg_price: float, ltp: float, isin: str) -> bool:
    """Return True if this row is a header / metadata row, not a real holding."""
    # Any known metadata keyword
    sym_up = symbol.upper()
    if sym_up in _METADATA_SYMBOLS:
        return True
    # Rows that start with metadata keywords (e.g. "HOLDINGS STATEMENT FOR STOCKS AS ON …")
    for kw in ("HOLDINGS STATEMENT", "UNIQUE CLIENT", "AS ON ", "CLIENT CODE", "ACCOUNT"):
        if kw in sym_up:
            return True
    # Rows with no numeric data AND no valid ISIN are metadata/section headers
    if quantity <= 0 and avg_price <= 0 and ltp <= 0 and not _is_valid_isin(isin):
        return True
    return False


_CANONICAL_FIELDS = frozenset(_COL_MAP.values()) | {target for _, target in _FUZZY_COL_RULES}


def _find_header_row(rows: list[list[str]]) -> int:
    """
    Locate the real column-header row inside a broker XLSX/CSV export.

    Zerodha/Groww/Upstox statement exports commonly prepend several
    title/summary rows ("HOLDINGS STATEMENT FOR STOCKS AS ON …",
    "UNIQUE CLIENT CODE", "SUMMARY", "INVESTED VALUE …") before the actual
    column-header row. Naively treating row 0 as the header (as csv.DictReader
    does) makes every column mapping wrong for the whole file. Instead, scan
    the first ~25 rows and pick the one whose cells match the most known
    header aliases (symbol/isin/qty/avg price/ltp/etc.) — that's almost
    certainly the real header row, regardless of broker/export quirks.
    Both exact aliases and the fuzzy keyword classifier are used so headers
    phrased differently (e.g. "Average buying price") still count.
    Falls back to row 0 if nothing scores above the minimum threshold.
    """
    best_idx = 0
    best_score = 0
    for idx, row in enumerate(rows[:25]):
        score = sum(
            1 for cell in row
            if cell and _normalise_col(cell.strip().strip('"')) in _CANONICAL_FIELDS
        )
        if score > best_score:
            best_score = score
            best_idx = idx
    # Require at least 2 recognised header cells to trust the detected row;
    # otherwise assume the file already starts with a clean header (row 0).
    return best_idx if best_score >= 2 else 0


def parse_csv_holdings(csv_text: str) -> list[dict]:
    """
    Parse a CSV string into a list of normalised holding dicts.
    Supports Zerodha XLSX/CSV export format and generic broker exports.
    Returns only rows where a non-empty symbol is resolved.

    Zerodha-specific behaviour:
    - The "STOCK NAME" column contains the full company name (e.g. "BLUESTONE JEWEL LFSTL LTD").
    - Metadata rows at the top (UNIQUE CLIENT CODE, HOLDINGS STATEMENT…) are silently skipped.
    - When ISIN is available the trading symbol is resolved from our local ISIN→symbol cache.
    - The real column-header row is auto-detected (see `_find_header_row`) since
      broker exports often prepend several title/summary rows before it.
    """
    # Strip BOM and normalise line endings
    csv_text = csv_text.lstrip("\ufeff").strip()

    all_rows = list(csv.reader(io.StringIO(csv_text)))
    if not all_rows:
        raise ValueError("CSV has no rows")

    header_idx = _find_header_row(all_rows)
    raw_fieldnames = all_rows[header_idx]
    data_rows = all_rows[header_idx + 1:]

    if not raw_fieldnames or not any(raw_fieldnames):
        raise ValueError("CSV has no headers")

    reader = (dict(zip(raw_fieldnames, r)) for r in data_rows)

    # Strip quotes and whitespace from fieldnames, skip blank columns
    clean_fields = [f.strip().strip('"').strip() for f in raw_fieldnames]
    col_map = {orig: _normalise_col(clean) for orig, clean in zip(raw_fieldnames, clean_fields)}
    out: list[dict] = []

    for row in reader:
        norm: dict[str, str] = {}
        for k, v in row.items():
            if v is None:
                continue
            clean_v = str(v).strip().strip('"').strip()
            mapped_key = col_map.get(k, _normalise_col(str(k).strip('"').strip()))
            if mapped_key:
                norm[mapped_key] = clean_v

        # Primary symbol: explicit ticker columns
        symbol = (
            norm.get("symbol") or
            norm.get("tradingsymbol") or
            norm.get("scrip") or
            ""
        ).strip().strip('"').upper()

        company_name = norm.get("companyName", "").strip()
        isin = norm.get("isin", "").strip().upper()

        def _f(key: str, default: float = 0.0) -> float:
            try:
                v = norm.get(key, "").replace(",", "").replace("%", "").replace("₹", "").strip()
                return float(v) if v else default
            except (ValueError, AttributeError):
                return default

        quantity  = _f("quantity")
        avg_price = _f("avgPrice")
        ltp       = _f("ltp") or _f("currentprice")

        # Derive LTP from currentValue / quantity if LTP is missing
        if ltp <= 0 and quantity > 0:
            cv = _f("currentValue")
            ltp = cv / quantity if cv > 0 else 0.0

        # Skip metadata / header rows
        candidate = symbol or company_name
        if not candidate:
            continue
        if _is_metadata_row(candidate, quantity, avg_price, ltp, isin):
            continue

        # If no direct ticker symbol, try to resolve via ISIN (Zerodha XLSX format)
        exchange_hint = ""
        if not symbol and _is_valid_isin(isin):
            try:
                from src.services.offline_data_store import isin_to_symbol as _isin_lookup
                result = _isin_lookup(isin)
                if result:
                    symbol, exchange_hint = result
            except Exception as exc:   # R11-22: said, not swallowed; the name lookup below is tried next
                logger.warning("holdings import: ISIN lookup failed: %s", type(exc).__name__)

        # Still no symbol — resolve by fuzzy-matching the company name against
        # the local NSE/BSE instrument cache (works for any broker's CSV/XLSX
        # export, e.g. Groww, since it doesn't depend on ISIN or a live Kite sync).
        if not symbol and company_name:
            try:
                from src.services.offline_data_store import resolve_symbol_by_name as _name_lookup
                result = _name_lookup(company_name)
                if result:
                    symbol, exchange_hint = result
            except Exception as exc:   # R11-22: said, not swallowed; the company name is used as the identifier
                logger.warning("holdings import: company-name lookup failed: %s", type(exc).__name__)

        # Still nothing resolved — use company name as the best available identifier.
        # data_fetcher.fetch_candles handles company-name → NSE ticker resolution.
        if not symbol:
            symbol = company_name.upper()

        if not symbol or symbol in ("", "SYMBOL", "INSTRUMENT", "STOCK NAME"):
            continue

        pnl = _f("pnl")
        if pnl == 0.0 and avg_price > 0 and ltp > 0:
            pnl = (ltp - avg_price) * quantity

        day_change_pct = _f("dayChangePct")
        exchange = norm.get("exchange", "").strip().upper() or exchange_hint

        out.append({
            "symbol":       symbol,
            "quantity":     quantity,
            "avgPrice":     avg_price,
            "ltp":          ltp,
            "pnl":          pnl,
            "dayChangePct": day_change_pct,
            "exchange":     exchange,
            "isin":         isin,
            "companyName":  company_name,
            "sector":       "Unknown",
        })

    return out


def import_csv_holdings(portfolio_id: str, csv_text: str, portfolio_name: str | None = None) -> dict:
    """
    Parse CSV, save holdings snapshot, and upsert portfolio metadata.
    Returns summary dict.
    """
    if portfolio_id == PRIMARY_PORTFOLIO_ID:
        raise ValueError("Primary portfolio cannot be managed via CSV import")

    holdings = parse_csv_holdings(csv_text)
    if not holdings:
        raise ValueError("No valid holdings found in CSV. Ensure the file has a Symbol/Scrip column.")

    save_portfolio_holdings(portfolio_id, holdings, source="csv")
    name = portfolio_name or portfolio_id.capitalize()
    upsert_portfolio(portfolio_id, name, source="csv")

    return {
        "portfolio_id": portfolio_id,
        "name": name,
        "imported": len(holdings),
        "symbols": [h["symbol"] for h in holdings],
    }
