"""Personal trades (source PERSONAL): the user's own Kite positions and fill history, read-only.

Kite calls here are GET only (/portfolio/positions, /instruments/{exchange}, /user/profile). Raw broker bodies
are never logged or stored: positions are normalised to the fields below and fills are stored through
``trade_journal``'s ``broker_fills`` table (the same store the daily fill capture uses).

Unknown numbers stay ``None`` (T-154), never 0. A Kite 403 means this machine's session is not valid today
(T-207): callers turn it into HTTP 503 with that message.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from src.services import kite_auth_service, trade_journal

IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger(__name__)

SESSION_INVALID = "Kite session not valid on this machine today (T-207)"
DERIVATIVE_EXCHANGES = {"NFO", "BFO", "MCX", "CDS", "BCD"}
CSV_REQUIRED = ("symbol", "trade_date", "exchange", "trade_type", "quantity", "price", "trade_id", "order_id",
                "order_execution_time")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _base() -> str:
    return os.getenv("KITE_API_BASE_URL", "https://api.kite.trade").rstrip("/")


def _timeout() -> float:
    return _env_float("BROKER_POSITIONS_TIMEOUT_SECONDS", 8.0)


class KiteUnconfigured(Exception):
    pass


class KiteSessionInvalid(Exception):
    pass


class KiteUnavailable(Exception):
    pass


def _known(value) -> float | None:
    """A finite number, or None when missing/invalid (never a silent 0)."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value) -> int | None:
    number = _known(value)
    return int(number) if number is not None and number == int(number) else None


def _headers() -> dict:
    key = (kite_auth_service._read_env("ZERODHA_API_KEY") or kite_auth_service._read_env("KITE_API_KEY")).strip()
    token = (kite_auth_service._read_env("ZERODHA_ACCESS_TOKEN")
             or kite_auth_service._read_env("KITE_ACCESS_TOKEN")).strip()
    if not key or not token:
        raise KiteUnconfigured("Kite API key/access token not configured")
    return {"Authorization": f"token {key}:{token}", "X-Kite-Version": "3"}


def _get(client: httpx.Client, path: str, headers: dict) -> httpx.Response:
    """Read-only GET. 403 -> KiteSessionInvalid; any other failure -> KiteUnavailable (class name only)."""
    try:
        response = client.get(f"{_base()}{path}", headers=headers)
    except httpx.HTTPError as exc:
        raise KiteUnavailable(f"Kite unreachable ({type(exc).__name__})") from exc
    if response.status_code == 403:
        raise KiteSessionInvalid(SESSION_INVALID)
    if response.status_code != 200:
        raise KiteUnavailable(f"Kite returned HTTP {response.status_code}")
    return response


def _get_json(client: httpx.Client, path: str, headers: dict) -> dict:
    response = _get(client, path, headers)
    try:
        body = response.json()
    except ValueError as exc:
        raise KiteUnavailable("Kite returned a non-JSON body") from exc
    if body.get("status") != "success":
        raise KiteUnavailable("Kite rejected the read")
    return body.get("data") or {}


# ── instruments (lot size, expiry, strike) ───────────────────────────────────────────────────────────────────

_instrument_lock = threading.Lock()
_instrument_cache: dict[tuple[str, str], dict[int, dict]] = {}


def parse_instruments(text: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for row in csv.DictReader(io.StringIO(text)):
        token = _int_or_none(row.get("instrument_token"))
        if token is None:
            continue
        out[token] = {"tradingsymbol": row.get("tradingsymbol") or None, "name": (row.get("name") or "").strip() or None,
                      "expiry": (row.get("expiry") or "").strip() or None, "strike": _known(row.get("strike")),
                      "lot_size": _int_or_none(row.get("lot_size")),
                      "instrument_type": (row.get("instrument_type") or "").strip() or None,
                      "segment": (row.get("segment") or "").strip() or None}
    return out


def instruments_for(client: httpx.Client, exchange: str, headers: dict) -> dict[int, dict]:
    """Kite instrument dump for one exchange, cached per IST day. Failure -> {} (fields then stay null)."""
    key = (exchange, datetime.now(IST).date().isoformat())
    with _instrument_lock:
        if key in _instrument_cache:
            return _instrument_cache[key]
    try:
        rows = parse_instruments(_get(client, f"/instruments/{exchange}", headers).text)
    except KiteSessionInvalid:
        raise
    except KiteUnavailable as exc:
        log.warning("personal_positions_instruments_unavailable exchange=%s reason=%s", exchange, exc)
        return {}
    with _instrument_lock:
        if len(_instrument_cache) > 16:
            _instrument_cache.clear()
        _instrument_cache[key] = rows
    return rows


_OPTION_RE = re.compile(r"^(?P<root>[A-Z0-9&\-]+?)\d{2}(?:[A-Z]{3}|[1-9OND]\d{2})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$")
_FUTURE_RE = re.compile(r"^(?P<root>[A-Z0-9&\-]+?)\d{2}[A-Z]{3}FUT$")


def derive(row: dict, instrument: dict | None) -> dict:
    """kind / underlying / expiry / strike / option_type / lot_size from the instrument (else symbol pattern)."""
    exchange, symbol = str(row.get("exchange") or ""), str(row.get("tradingsymbol") or "")
    out = {"kind": None, "underlying": None, "expiry": None, "strike": None, "option_type": None, "lot_size": None,
           "instrument_resolved": instrument is not None}
    if instrument:
        itype = instrument.get("instrument_type")
        out.update(expiry=instrument.get("expiry"), lot_size=instrument.get("lot_size"),
                   underlying=instrument.get("name"))
        if itype in {"CE", "PE"}:
            out.update(kind="OPTION", option_type=itype, strike=instrument.get("strike"))
        elif itype == "FUT":
            out["kind"] = "FUTURE"
        elif itype == "EQ":
            out.update(kind="EQUITY", underlying=symbol, expiry=None)
        return out
    if exchange in DERIVATIVE_EXCHANGES:
        option, future = _OPTION_RE.match(symbol), _FUTURE_RE.match(symbol)
        if option:  # strike/expiry from the symbol are ambiguous for weekly contracts: underlying + type only
            out.update(kind="OPTION", underlying=option.group("root"), option_type=option.group("type"))
        elif future:
            out.update(kind="FUTURE", underlying=future.group("root"))
        return out
    if exchange in {"NSE", "BSE"}:
        out.update(kind="EQUITY", underlying=symbol, lot_size=1)
    return out


def normalise_position(row: dict, instrument: dict | None) -> dict:
    """Only the fields MIA needs. Missing numbers stay None."""
    quantity = _int_or_none(row.get("quantity"))
    out = {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
           "instrument_token": _int_or_none(row.get("instrument_token")), "product": row.get("product"),
           "quantity": quantity, "overnight_quantity": _int_or_none(row.get("overnight_quantity")),
           "buy_quantity": _int_or_none(row.get("buy_quantity")), "sell_quantity": _int_or_none(row.get("sell_quantity")),
           "average_price": _known(row.get("average_price")), "buy_price": _known(row.get("buy_price")),
           "sell_price": _known(row.get("sell_price")), "last_price": _known(row.get("last_price")),
           "pnl": _known(row.get("pnl")), "unrealised": _known(row.get("unrealised")),
           "realised": _known(row.get("realised")), "multiplier": _known(row.get("multiplier"))}
    if out["average_price"] == 0 and quantity:  # Kite sends 0 when the basis is unknown; never a real price
        out["average_price"] = None
    if out["last_price"] == 0:
        out["last_price"] = None
    out.update(derive(row, instrument))
    out["side"] = None if not quantity else ("BUY" if quantity > 0 else "SELL")
    out["lots"] = (abs(quantity) // out["lot_size"]
                   if quantity and out["lot_size"] and abs(quantity) % out["lot_size"] == 0 else None)
    return out


def positions(client: httpx.Client | None = None) -> dict:
    """Normalised net and day positions. Raises KiteUnconfigured / KiteSessionInvalid / KiteUnavailable."""
    headers = _headers()
    owned = client is None
    client = client or httpx.Client(timeout=_timeout())
    try:
        data = _get_json(client, "/portfolio/positions", headers)
        net, day = data.get("net") or [], data.get("day") or []
        if not isinstance(net, list) or not isinstance(day, list):
            raise KiteUnavailable("Kite positions body has an unexpected shape")
        catalogue: dict[int, dict] = {}
        for exchange in sorted({str(r.get("exchange")) for r in net + day} & DERIVATIVE_EXCHANGES):
            catalogue.update(instruments_for(client, exchange, headers))
        to_row = lambda r: normalise_position(r, catalogue.get(_int_or_none(r.get("instrument_token"))))  # noqa: E731
        net_rows, day_rows = [to_row(r) for r in net], [to_row(r) for r in day]
        return {"status": "AVAILABLE", "source": "KITE", "personal": True,
                "as_of": datetime.now(timezone.utc).isoformat(),
                "open": [r for r in net_rows if r["quantity"]], "net": net_rows, "day": day_rows,
                "limitations": ["Kite positions carry no opening time; opened_at is unknown here.",
                                "average_price for carried positions is Kite's net average, not a verified entry.",
                                "Unknown numbers are null, never 0."]}
    finally:
        if owned:
            client.close()


# ── history: broker_fills store (shared with trade_journal) ───────────────────────────────────────────────────

def _account_from_profile(client: httpx.Client, headers: dict) -> str:
    import hashlib
    profile = _get_json(client, "/user/profile", headers)
    user_id = profile.get("user_id")
    if not user_id:
        raise KiteUnavailable("Kite profile has no account identity")
    return hashlib.sha256(str(user_id).encode()).hexdigest()


def resolve_account(client: httpx.Client | None = None) -> str:
    """Hashed account id: from the Kite profile when the session is valid, else the single account already in
    broker_fills. Several stored accounts and no valid session -> KiteSessionInvalid (never a guess)."""
    owned = client is None
    client = client or httpx.Client(timeout=_timeout())
    try:
        try:
            return _account_from_profile(client, _headers())
        except (KiteUnconfigured, KiteSessionInvalid, KiteUnavailable) as exc:
            conn = trade_journal.connection()
            try:
                accounts = [r[0] for r in conn.execute("SELECT DISTINCT account FROM broker_fills").fetchall()]
            finally:
                conn.close()
            if len(accounts) == 1:
                return accounts[0]
            raise KiteSessionInvalid(SESSION_INVALID) if isinstance(exc, KiteSessionInvalid) else exc
    finally:
        if owned:
            client.close()


def history(start: date, end: date, account: str) -> dict:
    """Stored fills between two IST session dates, with same-day FIFO closed pairs (trade_journal.closed_pairs)."""
    max_days = int(_env_float("PERSONAL_HISTORY_MAX_DAYS", 400))
    if end < start:
        raise ValueError("'to' is before 'from'")
    if (end - start).days > max_days:
        raise ValueError(f"range longer than {max_days} days (PERSONAL_HISTORY_MAX_DAYS)")
    conn = trade_journal.connection()
    try:
        rows = conn.execute("SELECT session_date, payload FROM broker_fills WHERE account=? AND session_date BETWEEN ? AND ?"
                            " ORDER BY session_date", (account, start.isoformat(), end.isoformat())).fetchall()
    finally:
        conn.close()
    by_day: dict[str, list[dict]] = {}
    for session, payload in rows:
        by_day.setdefault(session, []).append(json.loads(payload))
    pairs, unmatched = [], 0
    for session, fills in sorted(by_day.items()):
        day_pairs = trade_journal.closed_pairs(fills)
        for pair in day_pairs:
            pair["session_date"] = session
        pairs.extend(day_pairs)
        matched = sum(p["quantity"] for p in day_pairs) * 2
        unmatched += sum(f["quantity"] for f in fills) - matched
    fills = [f for day in sorted(by_day) for f in by_day[day]]
    return {"status": "AVAILABLE", "source": "PERSONAL", "from": start.isoformat(), "to": end.isoformat(),
            "methodology_version": "same-day-fifo-v1", "fills": fills, "pairs": pairs,
            "sessions": sorted(by_day), "unmatched_quantity": unmatched,
            "gross_pnl": round(sum(p["gross_pnl"] for p in pairs), 2),
            "limitations": ["Kite's API returns only today's trades; earlier days come from local capture or a "
                            "Console tradebook import.",
                            "Pairs are same-day FIFO matches; overnight positions are not reconstructed (unmatched).",
                            "Gross P&L before brokerage, taxes and fees."]}


def _parse_csv_time(raw: str) -> datetime:
    value = raw.strip().replace("Z", "+00:00").replace(" ", "T", 1)
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt


def parse_tradebook(content: bytes) -> tuple[list[dict], list[str]]:
    """Zerodha Console tradebook CSV -> fills in the broker_fills shape. Bad rows are reported, never guessed."""
    max_rows = int(_env_float("TRADEBOOK_IMPORT_MAX_ROWS", 50000))
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("tradebook must be UTF-8 CSV") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = {(h or "").strip().lower() for h in reader.fieldnames or []}
    missing = [c for c in CSV_REQUIRED if c not in headers]
    if missing:
        raise ValueError(f"not a Console tradebook: missing columns {', '.join(missing)}")
    fills, errors = [], []
    now = datetime.now(timezone.utc)
    for number, raw in enumerate(reader, start=2):
        if number - 1 > max_rows:
            raise ValueError(f"more than {max_rows} rows (TRADEBOOK_IMPORT_MAX_ROWS)")
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        try:
            side = row["trade_type"].upper()
            quantity, price = _known(row["quantity"]), _known(row["price"])
            if side not in {"BUY", "SELL"}:
                raise ValueError("trade_type must be buy or sell")
            if quantity is None or quantity <= 0 or quantity != int(quantity):
                raise ValueError("quantity must be a positive whole number")
            if price is None or price <= 0:
                raise ValueError("price must be positive")
            if not row["trade_id"] or not row["symbol"] or not row["exchange"]:
                raise ValueError("trade_id, symbol and exchange are required")
            at = _parse_csv_time(row["order_execution_time"])
            if at > now + timedelta(minutes=5):
                raise ValueError("execution time is in the future")
            if at.astimezone(IST).date().isoformat() != date.fromisoformat(row["trade_date"]).isoformat():
                raise ValueError("trade_date differs from order_execution_time")
            fills.append({"trade_id": row["trade_id"], "order_id": row["order_id"], "symbol": row["symbol"],
                          "exchange": row["exchange"].upper(), "product": row.get("product", ""), "side": side,
                          "quantity": int(quantity), "price": price, "at": at.astimezone(timezone.utc).isoformat(),
                          "source": "CONSOLE_CSV"})
        except (ValueError, KeyError) as exc:
            errors.append(f"row {number}: {exc}")
    return fills, errors


def import_tradebook(content: bytes, account: str) -> dict:
    """Store Console tradebook fills in broker_fills, deduplicated by trade_id (across sessions)."""
    max_bytes = int(_env_float("TRADEBOOK_IMPORT_MAX_BYTES", 5 * 1024 * 1024))
    if not content:
        raise ValueError("empty file")
    if len(content) > max_bytes:
        raise ValueError(f"file larger than {max_bytes} bytes (TRADEBOOK_IMPORT_MAX_BYTES)")
    fills, errors = parse_tradebook(content)
    if errors and not fills:
        raise ValueError("no valid rows: " + "; ".join(errors[:5]))
    inserted = duplicates = 0
    with trade_journal._lock:
        conn = trade_journal.connection()
        try:
            with conn:
                known = {r[0] for r in conn.execute("SELECT trade_id FROM broker_fills WHERE account=?", (account,))}
                for fill in fills:
                    if fill["trade_id"] in known:
                        duplicates += 1
                        continue
                    session = datetime.fromisoformat(fill["at"]).astimezone(IST).date().isoformat()
                    conn.execute("INSERT OR IGNORE INTO broker_fills VALUES (?,?,?,?)",
                                 (account, fill["trade_id"], session, json.dumps(fill)))
                    known.add(fill["trade_id"])
                    inserted += 1
        finally:
            conn.close()
    trade_journal._snapshots.clear()
    sessions = sorted({datetime.fromisoformat(f["at"]).astimezone(IST).date().isoformat() for f in fills})
    return {"status": "IMPORTED", "rows": len(fills) + len(errors), "inserted": inserted, "duplicates": duplicates,
            "rejected": len(errors), "errors": errors[:50], "sessions": sessions,
            "from": sessions[0] if sessions else None, "to": sessions[-1] if sessions else None}
