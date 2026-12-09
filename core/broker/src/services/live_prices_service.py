"""
Live Prices Service.

Fetches current LTP (Last Traded Price) for portfolio symbols through the
Orchestrator's normalized Kite gateway and cross-verifies against the holdings
snapshot. Historical candle and snapshot fallbacks remain local to the server.

Results include a diff vs the snapshot LTP so the UI can highlight stale data.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)
from typing import Any

import httpx
from shared.contracts import market_data_client

from src.core import http_clients
from src.services import kite_auth_service, market_state_service

_log = logging.getLogger(__name__)

_ORCHESTRATOR_BASE = (
    os.getenv(
        "ORCHESTRATOR_API_BASE_URL",
        "http://127.0.0.1:8001",
    )
    .strip()
    .rstrip("/")
)
_QUOTE_TIMEOUT_S = 8.0
_CANDLE_DIR = BROKER_DATA_DIR / "zerodha"
_HOLDINGS_SNAPSHOT = _CANDLE_DIR / "holdings_snapshot.json"

# G1 (time-awareness audit #23, 24 Oct 2026). Off-market the portfolio socket used to re-parse every holding's 5-year
# candle file on every tick and showed the offline store's last close (often the day before). Now:
# * the last close of a candle file is memoised by the file's (mtime, size): parsed again only when the file changes;
# * once the day's bars are final (shared.session.bars_final_at(day_bars=True)) ONE Kite quote read per quiet spell
#   gives the session's own close ("DAY_CLOSE", labelled with its time); it is memoised by that bars_final_at value
#   (one per quiet spell), and a failed read is remembered per credentials (FailureMemory), never repeated each tick.
_CANDLE_CLOSE_MEMO: dict[str, tuple[tuple[int, int], tuple[float, str | None]]] = {}
_DAY_CLOSE: dict = {"final": None, "quotes": {}}
_DAY_CLOSE_FAILURES = kite_auth_service.FailureMemory()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _candle_close(symbol: str) -> tuple[float, str | None] | None:
    """(close, date) of the last offline day candle of ``symbol``; the file is parsed only when it changed."""
    from src.services.offline_data_store import candle_path, load_candles
    path = candle_path(symbol)
    try:
        st = path.stat()
    except OSError:
        _CANDLE_CLOSE_MEMO.pop(symbol, None)
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _CANDLE_CLOSE_MEMO.get(symbol)
    if hit and hit[0] == stamp:
        return hit[1]
    candles = load_candles(symbol)
    close = candles[-1].get("close") if candles else None
    value = (float(close), str(candles[-1].get("date") or "")[:10] or None) if close else None
    _CANDLE_CLOSE_MEMO[symbol] = (stamp, value)
    return value


def _day_close_quotes(instruments: list[str], final: datetime) -> tuple[dict[str, Any], list[str]]:
    """The session's own close for ``instruments``: one quote read per quiet spell (``final`` = bars_final_at with
    day bars), memoised; only instruments not read yet in this spell are asked, and a failed read waits for its
    back-off (a rejected Kite session: the next login)."""
    if _DAY_CLOSE["final"] != final:
        _DAY_CLOSE.update(final=final, quotes={}, asked=set(), recorded={})
    asked: set = _DAY_CLOSE.setdefault("asked", set())
    missing = [i for i in instruments if i not in asked]
    errors: list[str] = []
    key = kite_auth_service.current_fingerprint() + "|dayclose"
    if missing:
        if not kite_auth_service.verify_token():   # logged out (remembered until the next login): no read that Kite would refuse
            errors.append("day_close_read_needs_kite_login")
        elif _DAY_CLOSE_FAILURES.retry_in(key) > 0:
            errors.append("day_close_read_backing_off")
        else:
            quotes, quote_errors = _orchestrator_quote(missing, session_end=final)
            errors.extend(quote_errors)
            _DAY_CLOSE["quotes"].update(quotes)
            asked.update(quotes)
            if any(e.startswith("orchestrator_quote_") for e in quote_errors):   # the read itself failed
                _DAY_CLOSE_FAILURES.failed(key)
            else:            # Kite answered: a quote without this session's close stays unanswered for the spell
                asked.update(missing)
                _DAY_CLOSE_FAILURES.succeeded(key)
    return {i: q for i, q in _DAY_CLOSE["quotes"].items() if i in instruments}, errors


# Owner, 7 Nov 2026 (News rows said "move n/a" for HDFCBANK with the market closed): the quote read answers INVALID for a
# stock whose stored quote has a crossed book at the close ("bid must not exceed ask"), so it had no close at all. Such a
# stock's close and the close before it come from market-data's recorded day bars: no Kite call, once per quiet spell.
_RECORDED_TIMEOUT_S = 2.0
_RECORDED_LOOKBACK_DAYS = 10    # a long weekend or a holiday before the session
# T-4287 (live 20 Nov 04:05: liquid stocks "move n/a · no close stored"): the News page asks once off-market, so a stock
# past the old limit of 25 was never looked up yet read as having no stored close. The limit now covers a whole page's
# stocks (web ai/news/priority OWN_PRICED + OTHER_PRICED); a failed read still stops the loop and backs off.
_RECORDED_MAX_PER_READ = 100


def _recorded_day_quote(symbol: str, final: datetime) -> dict[str, Any] | None:
    """``symbol``'s quote for the session of ``final`` from its recorded day bars, or None when that day is not held."""
    start = (final - timedelta(days=_RECORDED_LOOKBACK_DAYS)).strftime("%Y-%m-%d 00:00:00")
    # T-3209 (perf probe: the News page's live-prices read 0.2-0.75 s): this read used ``httpx.get``, a new client per
    # symbol (a CA-bundle load, ~35 ms of CPU holding the GIL, T-2996) for up to _RECORDED_MAX_PER_READ symbols in a row.
    response = http_clients.shared("market-data-recorded", _RECORDED_TIMEOUT_S).get(
        market_data_client.recorded_url(), timeout=_RECORDED_TIMEOUT_S,
        params={"symbol": symbol, "from": start, "to": final.strftime("%Y-%m-%d 23:59:59")},
        headers={"X-MarketMind-Caller": "live-prices"})
    response.raise_for_status()
    body = response.json()
    if body.get("provider") != "RECORDED":
        raise ValueError("not a recorded answer")
    bars = body.get("bars") or {}
    days = bars.get("day") or []
    day = final.strftime("%Y-%m-%d")
    if len(days) >= 2 and str(days[-1][0])[:10] == day:
        last, before = days[-1], days[-2]
        return {"last_price": float(last[4]), "ohlc": {"open": last[1], "high": last[2], "low": last[3], "close": float(before[4])},
                "volume": last[5] if len(last) > 5 else 0, "net_change": 0, "change": 0, "as_of": final.isoformat()}
    return _day_quote_from_minutes(bars.get("minute") or [], day, final)


def _day_quote_from_minutes(minutes: list, day: str, final: datetime) -> dict[str, Any] | None:
    """T-3881 (live 19 Nov 2026 16:2x: RELIANCE, ITC, M&M and most ideas' stocks said "move n/a" while Home showed their
    move): a stock whose day bar was never held (day bars are held only where something asked for them) still has the
    session's minute bars. Its close is the last minute bar of the session, the close before it the last minute bar of
    the session before; the quote says it was made from minute bars (``close_from``) so it is never shown as the
    exchange's own closing price. None when either session has no minute bars held."""
    by_day: dict[str, list] = {}
    for row in minutes:
        by_day.setdefault(str(row[0])[:10], []).append(row)
    earlier = sorted(d for d in by_day if d < day)
    if day not in by_day or not earlier:
        return None
    today, before = by_day[day], by_day[earlier[-1]][-1]
    return {"last_price": float(today[-1][4]),
            "ohlc": {"open": today[0][1], "high": max(r[2] for r in today), "low": min(r[3] for r in today),
                     "close": float(before[4])},
            "volume": sum(r[5] for r in today if len(r) > 5), "net_change": 0, "change": 0,
            "as_of": final.isoformat(), "close_from": "MINUTE_BARS"}


def _recorded_quotes(candidates: dict[str, list[str]], quotes: dict[str, Any], final: datetime) -> tuple[dict[str, Any], list[str]]:
    """The recorded close of each NSE symbol the quote read left without one, memoised for the quiet spell; a failed read
    waits for its back-off."""
    held: dict = _DAY_CLOSE.setdefault("recorded", {})
    missing = [sym for sym, keys in candidates.items() if f"NSE:{sym}" in keys and not any((quotes.get(k) or {}).get("last_price") for k in keys)]
    errors: list[str] = []
    if _DAY_CLOSE_FAILURES.retry_in("recorded") > 0:
        errors.append("recorded_close_backing_off")
    else:
        for sym in [s for s in missing if s not in held][:_RECORDED_MAX_PER_READ]:
            try:
                held[sym] = _recorded_day_quote(sym, final)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
                _DAY_CLOSE_FAILURES.failed("recorded")
                errors.append(f"recorded_close_unavailable_{type(exc).__name__}")
                break
        else:
            _DAY_CLOSE_FAILURES.succeeded("recorded")
    return {f"NSE:{sym}": held[sym] for sym in missing if held.get(sym)}, errors


def _load_snapshot() -> list[dict]:
    if not _HOLDINGS_SNAPSHOT.exists():
        return []
    try:
        data = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        return data.get("holdings", data) if isinstance(data, dict) else data
    except Exception:
        return []


def _client() -> httpx.Client:
    """T-2996: the process's one client for the ideas quote read (was ``httpx.get``: a new client per batch)."""
    return http_clients.shared("ideas-quotes", _QUOTE_TIMEOUT_S)


def _orchestrator_quote(instruments: list[str], session_end: datetime | None = None) -> tuple[dict[str, Any], list[str]]:
    """
    Fetch normalized Kite quotes through the Orchestrator gateway.
    Returns {instrument_key: quote_dict} for fresh quotes and safe error codes.
    ``session_end`` (the day-close read, G1: bars_final_at, IST): off-market every quote is older than the freshness
    limit (STALE), so a STALE quote whose own exchange time falls on that session's day is the session's close and is
    accepted, carrying its time as ``as_of``; anything older stays an error.
    """
    results: dict[str, Any] = {}
    errors: list[str] = []
    for offset in range(0, len(instruments), 50):
        batch = instruments[offset : offset + 50]
        try:
            response = _client().get(
                f"{_ORCHESTRATOR_BASE}/api/ideas/market/quotes",
                params=[("symbols", instrument) for instrument in batch],
            )
        except httpx.TimeoutException:
            errors.append("orchestrator_quote_timeout")
            continue
        except httpx.RequestError as exc:
            _log.debug("ideas quote request failed: %s", exc)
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
            if quote.get("status") != "VALID" and not _same_session(quote, session_end):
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
                "as_of": quote.get("timestamp"),
            }
    return results, errors


def _same_session(quote: dict, session_end: datetime | None) -> bool:
    if session_end is None or quote.get("status") != "STALE":
        return False
    try:
        stamp = datetime.fromisoformat(str(quote.get("timestamp")))
    except ValueError:
        return False
    return (stamp.tzinfo is not None and stamp <= session_end
            and stamp.astimezone(session_end.tzinfo).date() == session_end.date())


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

    data_mode = market_state_service.resolve_data_mode()

    errors: list[str] = []
    quotes: dict[str, Any] = {}
    source = "none"

    day_close = False
    if data_mode["mode"] == "live":
        quotes, quote_errors = _orchestrator_quote(instruments)
        errors.extend(quote_errors)
        if quotes:
            source = "kite_api"
        else:
            errors.append("orchestrator_returned_no_fresh_quotes")
    else:
        final = market_state_service.settled_since(_now(), day_bars=True)
        if data_mode["mode"] == "historical" and final is not None:
            quotes, close_errors = _day_close_quotes(instruments, final)
            errors.extend(close_errors)
            recorded, recorded_errors = _recorded_quotes(symbol_candidates, quotes, final)
            errors.extend(recorded_errors)
            quotes = {**quotes, **recorded}
            day_close = bool(quotes)   # source stays "historical" (set below); each row says DAY_CLOSE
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
    offline_date: dict[str, str | None] = {}
    if data_mode["mode"] != "live":
        for sym in symbol_candidates:
            try:
                found = _candle_close(sym)
            except Exception as exc:   # an unreadable store entry is that symbol's gap, reported, never silent
                errors.append(f"offline_close_unreadable_for_{sym}_{type(exc).__name__}")
                continue
            if found:
                offline_close[sym], offline_date[sym] = found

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
        has_close = last_price > 0 and day_close
        snap_ltp = snapshot_ltp.get(sym, 0.0)
        hist_ltp = offline_close.get(sym, 0.0)
        ltp_diff_pct = (
            round((last_price - snap_ltp) / snap_ltp * 100, 2)
            if (snap_ltp and has_live)
            else 0.0
        )
        exchange = chosen_key.split(":")[0] if ":" in chosen_key else "NSE"
        if not has_live and not has_close:
            errors.append(f"no_live_quote_for_{sym}")
        # Resolution order when live is unavailable: the session's own close (day-close read) -> offline last-close
        # (real historical data) -> snapshot LTP (older cached value) -> 0.
        displayed_ltp = last_price if (has_live or has_close) else (hist_ltp or snap_ltp)
        is_historical = (not has_live) and (has_close or bool(hist_ltp))
        if has_live:
            basis, as_of = "LIVE", q.get("as_of")
        elif has_close:
            basis, as_of = "DAY_CLOSE", q.get("as_of")
        elif hist_ltp:
            basis, as_of = "CANDLE_CLOSE", offline_date.get(sym)
        else:
            basis, as_of = ("SNAPSHOT", None) if snap_ltp else ("NONE", None)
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
                # G1: which price this is and when it was made (labelled last good data, never shown as live)
                "priceBasis": basis,
                "priceAsOf": as_of,
                # T-3881: "MINUTE_BARS" when the close is the session's last recorded minute bar, not a day bar or quote
                "closeFrom": q.get("close_from") if basis == "DAY_CLOSE" else None,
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
