"""
Live Prices Service.

Fetches current LTP (Last Traded Price) for portfolio symbols through the
Orchestrator's normalized Kite gateway and cross-verifies against the holdings
snapshot. Historical candle and snapshot fallbacks remain local to Athena.

Results include a diff vs the snapshot LTP so the UI can highlight stale data.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

_log = logging.getLogger(__name__)

_ORCHESTRATOR_BASE = (
    os.getenv(
        "ORCHESTRATOR_API_BASE_URL",
        "http://127.0.0.1:8001",
    )
    .strip()
    .rstrip("/")
)
_CANDLE_DIR = Path(__file__).resolve().parents[4] / "data" / "zerodha"
_HOLDINGS_SNAPSHOT = _CANDLE_DIR / "holdings_snapshot.json"


def _load_snapshot() -> list[dict]:
    if not _HOLDINGS_SNAPSHOT.exists():
        return []
    try:
        data = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        return data.get("holdings", data) if isinstance(data, dict) else data
    except Exception:
        return []


def _orchestrator_quote(instruments: list[str]) -> tuple[dict[str, Any], list[str]]:
    """
    Fetch normalized Kite quotes through the Orchestrator gateway.
    Returns {instrument_key: quote_dict} for fresh quotes and safe error codes.
    """
    results: dict[str, Any] = {}
    errors: list[str] = []
    for offset in range(0, len(instruments), 50):
        batch = instruments[offset : offset + 50]
        try:
            response = httpx.get(
                f"{_ORCHESTRATOR_BASE}/api/market/quotes",
                params=[("symbols", instrument) for instrument in batch],
                timeout=8,
            )
        except httpx.TimeoutException:
            errors.append("orchestrator_quote_timeout")
            continue
        except httpx.RequestError as exc:
            _log.debug("Orchestrator quote request failed: %s", exc)
            errors.append("orchestrator_quote_unavailable")
            continue

        if not response.is_success:
            errors.append(f"orchestrator_quote_http_{response.status_code}")
            continue
        try:
            payload = response.json()
        except ValueError:
            errors.append("orchestrator_quote_invalid_json")
            continue
        quotes = payload.get("quotes") if isinstance(payload, dict) else None
        if not isinstance(quotes, list):
            errors.append("orchestrator_quote_invalid_payload")
            continue
        for quote in quotes:
            if not isinstance(quote, dict):
                errors.append("orchestrator_quote_invalid_row")
                continue
            instrument = quote.get("instrument")
            if not isinstance(instrument, str):
                errors.append("orchestrator_quote_missing_instrument")
                continue
            if quote.get("status") != "VALID":
                quote_status = str(quote.get("status") or "invalid").lower()
                errors.append(
                    f"quote_{quote_status}_for_{quote.get('symbol', 'unknown')}"
                )
                continue
            results[instrument] = {
                "last_price": quote.get("last_price"),
                "ohlc": {
                    "open": quote.get("open"),
                    "high": quote.get("high"),
                    "low": quote.get("low"),
                    "close": quote.get("close"),
                },
                "volume": quote.get("volume"),
                "net_change": quote.get("net_change"),
                "change": quote.get("change"),
            }
    return results, errors


def _build_instrument_keys(holdings: list[dict]) -> dict[str, str]:
    """
    Build exchange:symbol keys for each holding.
    Returns {instrument_key: symbol} mapping.
    """
    keys: dict[str, str] = {}
    for h in holdings:
        sym = h.get("symbol", "").upper()
        if not sym:
            continue
        exchange = h.get("exchange", "NSE").upper()
        if exchange not in ("NSE", "BSE"):
            exchange = "NSE"
        keys[f"{exchange}:{sym}"] = sym
    return keys


def _normalize_symbol(raw: str) -> str:
    return str(raw or "").strip().upper()


def _parse_requested_symbol(raw: str) -> tuple[str, str | None]:
    """
    Parse requested symbol.
    Accepts either "SBIN" or "NSE:SBIN"/"BSE:SBIN".
    Returns (symbol, exchange_or_none).
    """
    s = _normalize_symbol(raw)
    if ":" in s:
        ex, sym = s.split(":", 1)
        ex = ex.strip().upper()
        sym = _normalize_symbol(sym)
        if ex in ("NSE", "BSE") and sym:
            return sym, ex
    return s, None


def get_live_prices(symbols: list[str] | None = None) -> dict[str, Any]:
    """
    Fetch live prices for all holdings (or the supplied symbol list).

    Returns:
    {
      "source": "kite_api" | "none",
      "fetchedAt": ISO timestamp,
      "prices": [
        {
          "symbol": "INFY",
          "exchange": "NSE",
          "ltp": 1540.5,
          "snapshotLtp": 1500.0,
          "ltpDiffPct": 2.70,       # (live - snapshot) / snapshot * 100
          "open": 1530.0,
          "high": 1545.0,
          "low": 1525.0,
          "close": 1540.5,
          "volume": 12345678,
          "ohlcFresh": true,
        },
        ...
      ],
      "errors": ["credentialsNotConfigured" | "apiCallFailed" | ...]
    }
    """
    snapshot_holdings = _load_snapshot()
    holdings = snapshot_holdings
    requested_specs: dict[str, str | None] = {}
    if symbols:
        for raw in symbols:
            sym, ex = _parse_requested_symbol(raw)
            if sym:
                requested_specs[sym] = ex

        # Keep snapshot rows that match requested symbols...
        holdings = [
            h
            for h in snapshot_holdings
            if _normalize_symbol(h.get("symbol", "")) in requested_specs
        ]
        # ...and add synthetic rows for symbols not present in snapshot.
        have = {_normalize_symbol(h.get("symbol", "")) for h in holdings}
        for sym, ex in requested_specs.items():
            if sym in have:
                continue
            holdings.append(
                {
                    "symbol": sym,
                    "exchange": ex or "NSE",
                    "ltp": 0,
                }
            )

    if not holdings:
        return {
            "source": "none",
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "prices": [],
            "errors": ["no_holdings_in_snapshot"],
        }

    snapshot_ltp: dict[str, float] = {
        h["symbol"].upper(): float(h.get("ltp", 0) or 0) for h in holdings
    }
    # Build quote keys. For explicit/snapshot exchange use one key; otherwise query both NSE+BSE.
    instruments: list[str] = []
    symbol_candidates: dict[str, list[str]] = {}
    for h in holdings:
        sym = _normalize_symbol(h.get("symbol", ""))
        if not sym:
            continue
        req_ex = requested_specs.get(sym)
        ex = _normalize_symbol(h.get("exchange", "NSE"))
        if req_ex in ("NSE", "BSE"):
            cands = [f"{req_ex}:{sym}"]
        elif ex in ("NSE", "BSE"):
            cands = [f"{ex}:{sym}"]
        else:
            cands = [f"NSE:{sym}", f"BSE:{sym}"]
        symbol_candidates[sym] = cands
        instruments.extend(cands)
    instruments = list(dict.fromkeys(instruments))

    from src.services import market_state_service

    data_mode = market_state_service.resolve_data_mode()

    errors: list[str] = []
    quotes: dict[str, Any] = {}
    source = "none"

    if data_mode["mode"] == "live":
        quotes, quote_errors = _orchestrator_quote(instruments)
        errors.extend(quote_errors)
        if quotes:
            source = "kite_api"
        else:
            errors.append("orchestrator_returned_no_fresh_quotes")
    else:
        # Market closed, or Kite not configured — skip live REST/MCP calls
        # entirely (avoids burning API credits on calls we know won't return
        # fresher data) and serve from the offline candle store / snapshot
        # instead. `source` stays "none" here; the per-symbol loop below fills
        # in "historical"/"offline" once it resolves an actual price.
        errors.append(f"data_mode_{data_mode['mode']}_{data_mode.get('reason', '')}")

    # Last-close prices from the offline per-ticker candle store — used when
    # the market is closed or Kite is unreachable, so the UI still shows a
    # real (if not live) price instead of falling all the way back to the
    # (potentially much older) snapshot LTP.
    offline_close: dict[str, float] = {}
    if data_mode["mode"] != "live":
        try:
            from src.services.offline_data_store import (
                load_candles as _load_offline_candles,
            )

            for sym in symbol_candidates:
                candles = _load_offline_candles(sym)
                if candles:
                    close = candles[-1].get("close")
                    if close:
                        offline_close[sym] = float(close)
        except Exception:
            pass

    prices: list[dict] = []
    for sym, candidates in symbol_candidates.items():
        chosen_key = candidates[0]
        q = {}
        for key in candidates:
            cand = quotes.get(key, {})
            if cand.get("last_price"):
                chosen_key = key
                q = cand
                break
            if not q and cand:
                q = cand
        ohlc = q.get("ohlc", {})
        last_price = float(q.get("last_price", 0) or 0)
        has_live = last_price > 0 and data_mode["mode"] == "live"
        snap_ltp = snapshot_ltp.get(sym, 0.0)
        hist_ltp = offline_close.get(sym, 0.0)
        ltp_diff_pct = (
            round((last_price - snap_ltp) / snap_ltp * 100, 2)
            if (snap_ltp and has_live)
            else 0.0
        )
        exchange = chosen_key.split(":")[0] if ":" in chosen_key else "NSE"
        if not has_live:
            errors.append(f"no_live_quote_for_{sym}")
        # Resolution order when live is unavailable: offline last-close (real
        # historical data) -> snapshot LTP (older cached value) -> 0.
        displayed_ltp = last_price if has_live else (hist_ltp or snap_ltp)
        is_historical = (not has_live) and bool(hist_ltp)
        prices.append(
            {
                "symbol": sym,
                "exchange": exchange,
                "ltp": displayed_ltp,
                "snapshotLtp": snap_ltp,
                "ltpDiffPct": ltp_diff_pct,
                "open": float(ohlc.get("open", 0) or 0),
                "high": float(ohlc.get("high", 0) or 0),
                "low": float(ohlc.get("low", 0) or 0),
                "close": float(ohlc.get("close", 0) or 0),
                "volume": int(q.get("volume", 0) or 0),
                "ohlcFresh": has_live,
                "isSnapshot": not has_live,
                "isHistorical": is_historical,
                "netChange": float(q.get("net_change", 0) or 0),
                "changePercent": float(q.get("change", 0) or 0),
            }
        )

    # Sort by snapshot position (preserve holdings order)
    sym_order = {
        _normalize_symbol(h.get("symbol", "")): i for i, h in enumerate(holdings)
    }
    prices.sort(key=lambda p: sym_order.get(p["symbol"].upper(), 999))

    if source == "none" and prices:
        # No live source was queried (market closed / no Kite) — report what
        # actually supplied the displayed prices so the UI can label it correctly.
        if any(p["isHistorical"] for p in prices):
            source = "historical" if data_mode["mode"] == "historical" else "offline"
        elif any(p["isSnapshot"] for p in prices):
            source = "snapshot"

    return {
        "source": source,
        "dataMode": data_mode["mode"],
        "marketOpen": data_mode["isOpen"],
        "fetchedAt": datetime.now(timezone.utc).isoformat(),
        "prices": prices,
        "errors": errors,
    }


def refresh_snapshot_ltp() -> dict[str, Any]:
    """
    Fetch live prices and update the holdings snapshot's LTP values in-place.
    Does NOT replace the full snapshot — only patches ltp and dayChangePct.
    Returns a summary of what was updated.
    """
    result = get_live_prices()
    if result["source"] == "none" or not result["prices"]:
        return {"updated": 0, "source": result["source"], "errors": result["errors"]}

    live_map = {p["symbol"].upper(): p for p in result["prices"] if p.get("ohlcFresh")}
    if not live_map:
        return {"updated": 0, "source": result["source"], "errors": ["no_fresh_prices"]}

    if not _HOLDINGS_SNAPSHOT.exists():
        return {
            "updated": 0,
            "source": result["source"],
            "errors": ["no_snapshot_file"],
        }

    try:
        snapshot = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
    except Exception:
        return {
            "updated": 0,
            "source": result["source"],
            "errors": ["snapshot_read_error"],
        }

    holdings = snapshot.get("holdings", []) if isinstance(snapshot, dict) else []
    updated = 0
    for h in holdings:
        sym = h.get("symbol", "").upper()
        p = live_map.get(sym)
        if p and p["ltp"]:
            h["ltp"] = p["ltp"]
            if p.get("changePercent"):
                h["dayChangePct"] = p["changePercent"]
            updated += 1

    if isinstance(snapshot, dict):
        snapshot["ltpRefreshedAt"] = datetime.now(timezone.utc).isoformat()
        snapshot["ltpSource"] = result["source"]

    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    _HOLDINGS_SNAPSHOT.write_text(
        json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    return {
        "updated": updated,
        "source": result["source"],
        "errors": result["errors"],
        "refreshedAt": datetime.now(timezone.utc).isoformat(),
    }
