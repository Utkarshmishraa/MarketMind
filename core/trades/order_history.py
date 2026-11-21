"""T-977: the owner's own Kite orders (placed, changed, cancelled, filled), recorded read-only, and plain execution facts.

Why (docs/reviews/2026-10/exit-fills-2026-10-16.md): the Tracker kept fills only, so a cancelled exit attempt left no
trace and "placed" times were inferred from order ids. Now, in session, every ORDER_HISTORY_POLL_SECONDS:

* the order book is read through the server's ``GET /kite/orders`` (Kite GET /orders) and, for an order whose state
  changed since the last read, its history through ``GET /kite/orders/history?order_id=`` (Kite GET /orders/:id).
  The server holds the Kite session and the shared kite_limiter; the Tracker handles no credential. Never outside the
  session, and never any other Kite endpoint: nothing here places, modifies or cancels an order (guard:
  tests/test_t977_order_history.py).
* for a newly seen placement, the recorded best bid / ask at that moment comes from the Orchestrator's read-only
  ``GET /api/ideas/quote-tape/book`` (its quote tape); after the session close one more tape read stores the
  contract's whole-day volume. No other database is opened.

The execution facts of a closed leg (time from placement to fill, the limit against the best bid / ask at placement,
price changes, cancelled attempts) and the lesson line are facts about how the order met the book: never "buy / sell
this". The order id is stored as Kite gives it (fills carry it and join on it) and is never logged.

T-3976 (17 Nov 2026: only Account A's order book was read, so the main Account B had no execution facts or lessons):
every registered Kite account's order book is read on its own (``?account=`` on the server's read, that account's own
key; kite_session.key_order: the main book first), each order and history stored with its ``account_id`` (migration
17). One account's failed read leaves only that account out of the pass and the state says which account in plain words.
A leg's execution facts use ITS OWN account's orders only (cancelled attempts are matched by contract and side, so a
symbol join across accounts would mix two people's orders). Kite order ids are unique on Zerodha's order system, so the
order id stays the row's key; the account is a column beside it."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import statistics
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from shared.contracts.kite_session import PRIMARY_ACCOUNT, account_meta, account_of_key, key_order
from shared.contracts.session_date import IST   # the one IST (was a second copy here)
from shared.observability.incidents import IncidentLog
from shared.observability.packed_read import packed_dicts
from trades.account_reads import sleep_or_wake

log = logging.getLogger(__name__)

FINAL = {"COMPLETE", "CANCELLED", "REJECTED"}
WAKE_MIN_SECONDS = 2.0   # T-1556: an order update's book read waits this long (a load control, not a market number)
# The only upstream paths this module may request (all GET). The guard test greps this module for any other.
ORDERS_PATH = "/kite/orders"
# the id goes in the query string: request logs record the path only, so the order id never reaches a log line
ORDER_HISTORY_PATH = "/kite/orders/history?order_id={order_id}"
TAPE_BOOK = "/api/ideas/quote-tape/book"
# Owner 17 Oct 2026 (T-977): the pattern summary counts exits that waited more than 30 s. A display cut named by the
# owner, not a market rule and not a gate.
WAIT_CUT_S = 30
WAIT_CUT_BASIS = "more than 30 s from placement to fill (the owner's cut, T-977; a display count, not a rule)"
_RISK_YAML = Path(__file__).resolve().parents[1] / "config" / "risk.yaml"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)).strip())
    except ValueError:
        return default


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _parse(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=IST)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


# ── order history -> state changes ──────────────────────────────────────────────────────────────────────────────

def _row_time(row: dict) -> str | None:
    return row.get("exchange_update_timestamp") or row.get("exchange_timestamp") or row.get("order_timestamp")


def classify(history: list[dict]) -> list[dict]:
    """Kite's history rows (one per state change, oldest first) -> events PLACED, MODIFIED, PARTIAL_FILL, COMPLETE,
    CANCELLED, REJECTED or PENDING (an intermediate state: validation, modify / cancel pending), each with its time,
    price, trigger, quantity and filled quantity. A later OPEN / TRIGGER PENDING row whose price, trigger or quantity
    differs from the last resting one is a MODIFIED (Kite's own MODIFIED status counts too)."""
    events, resting, filled = [], None, 0.0
    for seq, row in enumerate(history):
        status = str(row.get("status") or "").upper()
        terms = (_num(row.get("price")), _num(row.get("trigger_price")), _num(row.get("quantity")))
        done = _num(row.get("filled_quantity")) or 0.0
        if status in FINAL:
            event = status
        elif status == "MODIFIED":
            event = "MODIFIED"
        elif status in ("OPEN", "TRIGGER PENDING"):
            if resting is None:
                event = "PLACED"
            elif terms != resting:
                event = "MODIFIED"
            elif done > filled:
                event = "PARTIAL_FILL"
            else:
                event = "PENDING"
            resting = terms
        else:
            event = "PENDING"
        filled = max(filled, done)
        events.append({"seq": seq, "status": status, "event": event, "at": _row_time(row), "price": terms[0],
                       "trigger_price": terms[1], "quantity": terms[2], "filled_quantity": _num(row.get("filled_quantity")),
                       "average_price": _num(row.get("average_price"))})
    return events


def signature(order: dict) -> str:
    return json.dumps([order.get(k) for k in ("status", "filled_quantity", "price", "trigger_price", "quantity",
                                              "order_timestamp", "exchange_update_timestamp")], default=str)


# ── the recorder (worker) ───────────────────────────────────────────────────────────────────────────────────────

class OrderRecorder:
    """Reads the order book in session and stores each order and its state changes (Tracker DB, numbered migration 1).
    ``market_open`` / ``quiet_since`` / ``positions_final_at`` are the Tracker's one session answer (personal_trades)."""

    def __init__(self, repo, personal_cfg, transport: httpx.AsyncBaseTransport | None = None):
        self.repo, self.pcfg, self.transport = repo, personal_cfg, transport
        # "every few minutes" (owner, T-977). One GET /orders per pass plus one history read per changed order, spaced
        # by the server's shared kite_limiter (10 req/s "other" family, https://kite.trade/docs/connect/v3/exceptions/).
        self.poll_seconds = max(30.0, _env_float("ORDER_HISTORY_POLL_SECONDS", 120))
        self.state: dict[str, Any] = {"last_poll_at": None, "last_status": None, "last_error": None}
        self._incident = IncidentLog(log, "order_history_poll_failed")   # T-1467: one WARN per outage, then recovery
        self.beat: Any = lambda: None
        # T-1002: the supervisor's pass report (error or None); only a raised error counts, not a DEGRADED read.
        self.report: Any = lambda error=None: None
        # T-1556: a Kite order update (mode events) reads the book now instead of up to poll_seconds later
        self._wake = asyncio.Event()
        # T-4081: told when the set of accounts whose book was not read changes (the Trades view rebuilds its sync line)
        self.on_books_changed: Any = lambda: None
        self._unread: tuple[str, ...] = ()

    def _note_books(self, failed: dict) -> None:
        unread = tuple(sorted(failed))
        if unread != self._unread:
            self._unread = unread
            self.on_books_changed()

    def wake(self) -> None:
        self._wake.set()

    def books_not_read(self, now: datetime) -> dict[str, str]:
        """T-4081 part 2: the accounts whose order book the last in-session pass could not read, {account id: plain reason},
        for the Trades sync line. Empty when every account was read, when no pass has run, or when the last pass is older
        than three poll intervals (a newer read replaces it; an old failure is never shown as current)."""
        at = self.state.get("last_poll_at")
        failed = (self.state.get("accounts") or {}).get("failed") or {}
        if not failed or not at:
            return {}
        try:
            age = (now - datetime.fromisoformat(at)).total_seconds()
        except (TypeError, ValueError):
            return {}
        return dict(failed) if 0 <= age <= 3 * self.poll_seconds else {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.pcfg.http_timeout, transport=self.transport)

    async def poll_once(self, now: datetime | None = None) -> dict:
        """One pass. In session: book + changed histories + tape book of new placements. After the close of a trading
        day: only the tape's whole-day volume for that day's orders (no Kite read); it is stored as final only once
        the day's volume can no longer change (time-awareness audit G5 #3: shared.session.bars_final_at with day
        bars = the CM post-close end 16:00 + settle, ~16:05; it was the end of the trading window, 15:40, so the
        post-close session's volume was missing from the "final" figure). Otherwise nothing."""
        from trades.personal_config import _local, market_open, positions_final_at, quiet_since
        now = now or datetime.now(timezone.utc)
        is_open, reason = market_open(now, self.pcfg)
        local = now.astimezone(IST)
        if not is_open:
            since = quiet_since(now, self.pcfg) if reason == "OUTSIDE_SESSION_HOURS" else None
            if since is not None and since.date() == local.date():   # after today's close (not before the open)
                final_at = positions_final_at(now, self.pcfg)
                async with self._client() as client:
                    done = await self._day_liquidity(client, local.date().isoformat(),
                                                     final=final_at is not None and now >= final_at)
                return {"status": "AFTER_CLOSE", "day_liquidity_updated": done}
            return {"status": "SKIPPED", "reason": reason}
        session = local.date().isoformat()
        read, failed, orders, changed = [], {}, 0, 0
        async with self._client() as client:
            _local(self.pcfg.server_base)
            for account in key_order():   # T-3976: each account's own book, the main book first
                got = await self._account_book(client, account, session, now)
                if isinstance(got, str):
                    failed[account] = got
                    continue
                read.append(account)
                orders, changed = orders + got[0], changed + got[1]
            if read:
                await self._day_liquidity(client, session, final=False)
        accounts = {"read": read, "failed": failed}
        self._note_books(failed)
        if not read:
            reason = "; ".join(failed.values())
            self.state.update(last_poll_at=_iso(now), last_status="DEGRADED", last_error=reason, accounts=accounts)
            return {"status": "DEGRADED", "reason": reason, "accounts": accounts}
        error = "; ".join(failed.values()) or None
        self.state.update(last_poll_at=_iso(now), last_status="PARTIAL" if failed else "OK", last_error=error,
                          accounts=accounts)
        return {"status": "PARTIAL" if failed else "OK", "orders": orders, "changed": changed, "accounts": accounts,
                **({"reason": error} if error else {})}

    async def _account_book(self, client, account: str, session: str, now: datetime) -> tuple[int, int] | str:
        """One account's order book of ``session`` recorded: (orders read, orders stored), or the plain reason the
        account's book was not read ("Account A: orders HTTP 503")."""
        label = account_meta(account)["label"]
        params = None if account == PRIMARY_ACCOUNT else {"account": account}
        response = await client.get(self.pcfg.server_base + ORDERS_PATH, params=params)
        if response.status_code != 200:
            return f"{label}: orders HTTP {response.status_code}"
        try:
            body = response.json()
        except ValueError:
            body = None
        items = body.get("items") if isinstance(body, dict) and body.get("status") == "AVAILABLE" else None
        if not isinstance(items, list):
            return f"{label}: orders body incomplete"
        with self.repo.connect() as conn:
            known = {r["order_id"]: r["signature"] for r in packed_dicts(
                conn, "SELECT order_id, signature FROM broker_orders WHERE session=? AND account_id=?",
                (session, account))}
        changed = 0
        for order in items:
            oid = str(order.get("order_id") or "")
            if not oid.isdigit() or not order.get("tradingsymbol"):
                continue
            sig = signature(order)
            if known.get(oid) == sig:
                continue
            history = await self._history(client, oid, account)
            book = None
            if oid not in known:
                placed = (history[0].get("order_timestamp") if history else None) or order.get("order_timestamp")
                book = await self._tape(client, session, order["tradingsymbol"], placed)
            self._store(order, history, sig, session, now, book, account)
            changed += 1
        return len(items), changed

    async def _history(self, client, order_id: str, account: str = PRIMARY_ACCOUNT) -> list[dict] | None:
        # T-3976: on that account's key (in the same query string: httpx ``params`` would replace the order id)
        path = ORDER_HISTORY_PATH.format(order_id=order_id)
        if account != PRIMARY_ACCOUNT:
            path += f"&account={quote(account, safe='')}"
        try:
            response = await client.get(self.pcfg.server_base + path)
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        items = body.get("items") if isinstance(body, dict) and body.get("status") == "AVAILABLE" else None
        return items if isinstance(items, list) else None

    async def _tape(self, client, session: str, symbol: str, at: str | None) -> dict | None:
        if not at:
            return None
        from trades.personal_config import _local
        try:
            _local(self.pcfg.orchestrator_base)
            response = await client.get(f"{self.pcfg.orchestrator_base}{TAPE_BOOK}?session={session}"
                                        f"&symbol={quote(symbol, safe='')}&at={quote(at, safe='')}")
            if response.status_code != 200:
                return {"status": "UNAVAILABLE", "reason": f"quote tape HTTP {response.status_code}"}
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reason": f"quote tape unreachable ({type(exc).__name__})"}
        return {k: body.get(k) for k in ("status", "reason", "quote", "day")} if isinstance(body, dict) else None

    async def _day_liquidity(self, client, session: str, final: bool) -> int:
        """Store the tape's day volume per order of ``session``: after the close once (final), in session as 'so far'."""
        with self.repo.connect() as conn:
            rows = packed_dicts(conn, "SELECT order_id, tradingsymbol, placed_at, day_liquidity FROM broker_orders "
                                "WHERE session=?", (session,))
        todo = [r for r in rows if not (json.loads(r["day_liquidity"] or "null") or {}).get("final")]
        if not todo:
            return 0
        if not final:   # in session: one tape read per contract and pass is enough for "so far"
            seen, keep = set(), []
            for r in todo:
                if r["tradingsymbol"] not in seen:
                    seen.add(r["tradingsymbol"])
                    keep.append(r)
            todo_symbols = {r["tradingsymbol"]: r for r in keep}
        else:
            todo_symbols = {r["tradingsymbol"]: r for r in todo}
        updated = 0
        for symbol, row in todo_symbols.items():
            body = await self._tape(client, session, symbol, row["placed_at"])
            day = (body or {}).get("day")
            if not day:
                continue
            value = json.dumps({**day, "final": final}, sort_keys=True)
            with self.repo.connect() as conn:
                updated += conn.execute("UPDATE broker_orders SET day_liquidity=? WHERE session=? AND tradingsymbol=?",
                                        (value, session, symbol)).rowcount
        return updated

    def _store(self, order: dict, history: list[dict] | None, sig: str, session: str, now: datetime,
               book: dict | None, account: str = PRIMARY_ACCOUNT) -> None:
        oid = str(order["order_id"])
        events = classify(history) if history else []
        placed = (history[0].get("order_timestamp") if history else None) or order.get("order_timestamp")
        with self.repo.connect() as conn:
            prior = conn.execute("SELECT first_seen, book_at_placement, history_at FROM broker_orders WHERE order_id=?",
                                 (oid,)).fetchone()
            conn.execute(
                "INSERT OR REPLACE INTO broker_orders (order_id, session, tradingsymbol, exchange, transaction_type, "
                "order_type, product, variety, validity, quantity, filled_quantity, price, trigger_price, average_price, "
                "status, placed_at, exchange_placed_at, last_update_at, modified, signature, history_at, "
                "book_at_placement, day_liquidity, first_seen, updated_at, account_id) VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,"
                "(SELECT day_liquidity FROM broker_orders WHERE order_id=?),?,?,?)",
                (oid, session, order["tradingsymbol"], order.get("exchange"), order.get("transaction_type"),
                 order.get("order_type"), order.get("product"), order.get("variety"), order.get("validity"),
                 _num(order.get("quantity")), _num(order.get("filled_quantity")), _num(order.get("price")),
                 _num(order.get("trigger_price")), _num(order.get("average_price")),
                 str(order.get("status") or "UNKNOWN").upper(), placed, order.get("exchange_timestamp"),
                 _row_time(order), 1 if order.get("modified") else 0 if order.get("modified") is not None else None,
                 # a missing history read keeps the old signature empty, so the next pass retries it
                 sig if history is not None else "", _iso(now) if history is not None else (prior["history_at"] if prior else None),
                 json.dumps(book, sort_keys=True) if book is not None else (prior["book_at_placement"] if prior else None),
                 oid, prior["first_seen"] if prior else _iso(now), _iso(now), account))
            if history is not None:
                conn.execute("DELETE FROM broker_order_events WHERE order_id=?", (oid,))
                conn.executemany(
                    "INSERT INTO broker_order_events (order_id, seq, status, event, at, price, trigger_price, quantity, "
                    "filled_quantity, average_price) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [(oid, e["seq"], e["status"], e["event"], e["at"], e["price"], e["trigger_price"], e["quantity"],
                      e["filled_quantity"], e["average_price"]) for e in events])

    async def worker(self) -> None:
        while True:
            self.beat()
            try:
                await self.poll_once()
                self._incident.recovered("")
                self.report(None)
            except Exception as exc:   # noqa: BLE001 - reported (class only), the loop goes on
                self.state.update(last_status="DEGRADED", last_error=type(exc).__name__)
                self._incident.failed("", type(exc).__name__, next_try_s=f"{self.poll_seconds:g}")
                self.report(exc)
            if await sleep_or_wake(self._wake, self.poll_seconds):   # T-1556: an order update reads the book now
                await asyncio.sleep(WAKE_MIN_SECONDS)   # updates of one burst share one book read


# ── read side: execution facts of a leg (pure, never writes) ────────────────────────────────────────────────────

def load_orders(conn, symbols: set[str]) -> dict[str, dict]:
    """Every stored order of these contracts with its events (read only)."""
    if not symbols:
        return {}
    marks = ",".join("?" * len(symbols))
    try:
        # T-4303: each read in ONE SQLite step (the events are thousands of rows; a row at a time waits for a turn each)
        rows = packed_dicts(conn, f"SELECT * FROM broker_orders WHERE tradingsymbol IN ({marks})", tuple(symbols))
        events = packed_dicts(conn, f"SELECT e.* FROM broker_order_events e JOIN broker_orders o ON o.order_id=e.order_id "
                                    f"WHERE o.tradingsymbol IN ({marks}) ORDER BY e.order_id, e.seq", tuple(symbols))
    except Exception:   # noqa: BLE001 - a database before migration 1 has no orders: facts stay unavailable
        return {}
    out = {r["order_id"]: {**dict(r), "events": []} for r in rows}
    for e in events:
        if e["order_id"] in out:
            out[e["order_id"]]["events"].append(dict(e))
    for o in out.values():
        o["book_at_placement"] = json.loads(o["book_at_placement"]) if o.get("book_at_placement") else None
        o["day_liquidity"] = json.loads(o["day_liquidity"]) if o.get("day_liquidity") else None
    return out


def thin_lots_limit(path: Path | None = None) -> float | None:
    """risk.yaml option_quality.min_option_volume (the liquidity gate's day-volume floor, in lots; UNVALIDATED there)."""
    source = path or _RISK_YAML

    def read_limit() -> float | None:
        try:
            import yaml
            cfg = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
            return _num((cfg.get("option_quality") or {}).get("min_option_volume"))
        except Exception:   # noqa: BLE001 - no limit known: the band is UNKNOWN, never guessed
            return None

    from config_cache import memo_by_stat
    return memo_by_stat(("trades.order_history.thin_lots_limit", str(source)), [source], read_limit)


def fmt_wait(seconds: float | None) -> str:
    if seconds is None:
        return "an unknown time"
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m} min {s} s" if s else f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m} min"


def _rs(value: float) -> str:
    return f"₹{value:,.2f}"


def _hm(value: str | None) -> str:
    dt = _parse(value)
    return dt.astimezone(IST).strftime("%H:%M:%S") if dt else "?"


def _liquidity(order: dict, lot: float | None, limit: float | None) -> dict:
    day = order.get("day_liquidity") or (order.get("book_at_placement") or {}).get("day") or None
    volume = _num((day or {}).get("volume"))
    lots = round(volume / lot, 1) if volume is not None and lot else None
    band = "UNKNOWN" if lots is None or limit is None else "THIN" if lots < limit else "LIQUID"
    return {"day_lots": lots, "day_units": volume, "lot_size": lot, "final": bool((day or {}).get("final")), "band": band,
            "thin_below_lots": limit,
            "band_basis": "day volume in lots against risk.yaml option_quality.min_option_volume (UNVALIDATED there)"
            if limit is not None else "risk.yaml option_quality.min_option_volume not readable",
            "as_of": (day or {}).get("last_recorded_at")}


def order_fact(order: dict, fills: list[dict], attempts: list[dict], lot: float | None, limit: float | None) -> dict:
    """One filled order of a leg: placement, fill, wait, limit vs the touch at placement, changes, cancelled attempts."""
    events = order.get("events") or []
    side = str(order.get("transaction_type") or "").upper()
    placed_at = order.get("placed_at") or next((e["at"] for e in events if e["event"] == "PLACED"), None)
    fill_times = [t for t in (_parse(f.get("time")) for f in fills) if t]
    filled = max(fill_times) if fill_times else _parse(next((e["at"] for e in reversed(events)
                                                            if e["event"] == "COMPLETE"), None))
    placed = _parse(placed_at)
    wait = round((filled - placed).total_seconds(), 1) if filled and placed else None
    first_price = next((e["price"] for e in events if e["event"] == "PLACED"), None)
    first_price = first_price if first_price is not None else _num(order.get("price"))
    book = order.get("book_at_placement") or {}
    quote_ = book.get("quote") if book.get("status") in ("OK", "STALE") else None
    touch = None
    if quote_ and first_price is not None and str(order.get("order_type")).upper() == "LIMIT":
        if side == "SELL" and _num(quote_.get("bid")) is not None:
            gap = round(first_price - quote_["bid"], 2)
            touch = {"against": "best bid", "best": quote_["bid"], "gap": gap,
                     "resting": gap > 0, "words": "above the best buyer" if gap > 0 else "at or below the best buyer"}
        elif side == "BUY" and _num(quote_.get("ask")) is not None:
            gap = round(quote_["ask"] - first_price, 2)
            touch = {"against": "best ask", "best": quote_["ask"], "gap": gap,
                     "resting": gap > 0, "words": "below the best seller" if gap > 0 else "at or above the best seller"}
    first_attempt = min([_parse(a.get("placed_at")) for a in attempts if _parse(a.get("placed_at"))] + ([placed] if placed else []),
                        default=None)
    return {"side": side, "order_type": order.get("order_type"), "product": order.get("product"),
            "quantity": _num(order.get("quantity")), "status": order.get("status"),
            "placed_at": placed_at, "filled_at": _iso(filled), "wait_s": wait,
            "limit_price": first_price, "final_price": _num(order.get("price")),
            "modifications": sum(1 for e in events if e["event"] == "MODIFIED"),
            "events": [{k: e.get(k) for k in ("event", "status", "at", "price", "filled_quantity")} for e in events],
            "book_at_placement": quote_, "book_status": book.get("status") or "NOT_RECORDED",
            "book_reason": book.get("reason") if book else "no recorded quote was read for this placement",
            "vs_touch": touch,
            "cancelled_attempts": attempts,
            "wait_from_first_attempt_s": round((filled - first_attempt).total_seconds(), 1)
            if filled and first_attempt and attempts else None,
            "liquidity": _liquidity(order, lot, limit)}


def volume_line(liq: dict) -> str:
    """Owner 21 Nov 2026 (BANKNIFTY 63200 CE: "traded 316499 lots all day" on the entry and again on the exit): the
    contract's day volume said once, in the unit the quote gives it (units, as Kite's volume is) and in lots of the
    contract's own lot size."""
    units, lots, lot = liq.get("day_units"), liq.get("day_lots"), liq.get("lot_size")
    if units is None or lots is None:
        return "The contract's day volume was not recorded."
    when = "all day" if liq.get("final") else f"by {_hm(liq.get('as_of'))[:5]}"
    thin = f" That is thin (under {liq['thin_below_lots']:g} lots)." if liq.get("band") == "THIN" else ""
    return f"The contract traded {units:,.0f} units ({lots:,.0f} lots of {lot:,.0f}) {when}.{thin}"


def lesson(fact: dict) -> str:
    """The plain lesson line of one order: what the order did against the book, in facts (never advice)."""
    who = "sell" if fact["side"] == "SELL" else "buy"
    wait = fmt_wait(fact["wait_s"])
    touch = fact["vs_touch"]
    if touch and touch["resting"]:
        text = f"Your {who} sat {_rs(touch['gap'])} {touch['words']}; it waited {wait}."
    elif touch:
        text = f"Your {who} was priced {touch['words']} ({touch['against']} {_rs(touch['best'])}); it filled in {wait}."
    else:
        text = f"Your {who} waited {wait} from placement to fill; the best bid / ask at placement was not recorded."
    if fact["modifications"]:
        text += f" Its price was changed {fact['modifications']} time{'s' if fact['modifications'] != 1 else ''}."
    n = len(fact["cancelled_attempts"])
    if n:
        text += (f" It followed {n} cancelled attempt{'s' if n != 1 else ''}; "
                 f"{fmt_wait(fact['wait_from_first_attempt_s'])} from the first placement to the fill.")
    return text


def _attempts(orders: dict[str, dict], symbol: str, side: str, before: datetime | None,
              after: datetime | None) -> list[dict]:
    """Cancelled or rejected orders of this contract and side placed in (after, before]."""
    out = []
    for o in orders.values():
        if o.get("tradingsymbol") != symbol or str(o.get("transaction_type")).upper() != side \
                or o.get("status") not in ("CANCELLED", "REJECTED"):
            continue
        placed = _parse(o.get("placed_at"))
        if placed is None or (before and placed > before) or (after and placed <= after):
            continue
        end = next((e["at"] for e in reversed(o.get("events") or []) if e["event"] in ("CANCELLED", "REJECTED")),
                   o.get("last_update_at"))
        out.append({"status": o["status"], "placed_at": o.get("placed_at"), "ended_at": end,
                    "price": _num(o.get("price")), "quantity": _num(o.get("quantity"))})
    return sorted(out, key=lambda a: a["placed_at"] or "")


def leg_orders(leg: dict, orders: dict[str, dict]) -> dict[str, dict]:
    """T-3976: the stored orders of the leg's own Kite account (its position key, else its ``account_id``); a row
    recorded before the account column is the primary account's (the column's default)."""
    account = account_of_key(leg["position_key"]) if leg.get("position_key") else leg.get("account_id") or PRIMARY_ACCOUNT
    return {oid: o for oid, o in orders.items() if (o.get("account_id") or PRIMARY_ACCOUNT) == account}


def execution(leg: dict, orders: dict[str, dict], limit: float | None) -> dict:
    """Execution facts of one leg view (fills with order ids) from the stored orders of the leg's own account
    (T-3976: never another account's orders of the same contract); UNAVAILABLE + reason otherwise."""
    orders = leg_orders(leg, orders)
    fills = leg.get("fills") or leg.get("fill_list")
    if not isinstance(fills, list) or not fills:
        return {"status": "UNAVAILABLE", "reason": "no fills stored for this leg", "entries": [], "exits": [],
                "lesson": None, "entry_lesson": None}
    lot = _num(leg.get("lot_size"))
    symbol = leg.get("tradingsymbol")
    by_order: dict[str, list[dict]] = {}
    for f in fills:
        if f.get("order_id"):
            by_order.setdefault(str(f["order_id"]), []).append(f)
    known = [oid for oid in by_order if oid in orders]
    if not known:
        return {"status": "UNAVAILABLE", "reason": "no order record for this leg's fills (orders are recorded from "
                "T-977 on, in session only)", "entries": [], "exits": [], "lesson": None, "entry_lesson": None}
    # the window for cancelled attempts: after the previous filled order of this contract
    filled_times = sorted(t for t in (_parse(o.get("placed_at")) for o in orders.values()
                                      if o.get("tradingsymbol") == symbol and o.get("status") == "COMPLETE") if t)
    entries, exits = [], []
    for oid in known:
        order = orders[oid]
        placed = _parse(order.get("placed_at"))
        prev = max((t for t in filled_times if placed and t < placed), default=None)
        attempts = _attempts(orders, symbol, str(order.get("transaction_type")).upper(), placed, prev)
        fact = order_fact(order, by_order[oid], attempts, lot, limit)
        fact["lesson"] = lesson(fact)
        (exits if any(f.get("effect") == "CLOSE" for f in by_order[oid]) else entries).append(fact)
    entries.sort(key=lambda f: f["placed_at"] or "")
    exits.sort(key=lambda f: f["placed_at"] or "")
    return {"status": "AVAILABLE", "reason": None, "entries": entries, "exits": exits,
            "volume": volume_line((exits or entries)[-1]["liquidity"]),
            "lesson": exits[-1]["lesson"] if exits else None,
            "entry_lesson": entries[0]["lesson"] if entries else None,
            "basis": "Kite order history (read-only) + the ideas service's recorded quote tape at placement; no depth "
                     "is recorded, so the size at the best bid / ask is unknown. Facts about execution, not advice."}


def leg_band(execution: dict | None) -> str:
    """T-993 part 3: a leg's liquidity band (THIN | LIQUID | UNKNOWN), the band its entry order's contract had (the
    first entry fact with a known band; a leg with no entry fact, its exit's). UNKNOWN when no order record has one."""
    ex = execution or {}
    if ex.get("status") != "AVAILABLE":
        return "UNKNOWN"
    for facts in (ex.get("entries") or [], ex.get("exits") or []):
        for fact in facts:
            band = (fact.get("liquidity") or {}).get("band")
            if band in ("THIN", "LIQUID"):
                return band
    return "UNKNOWN"


def summary(items: list[dict]) -> dict:
    """Pattern over the period: how often exits waited more than WAIT_CUT_S, by the contract's liquidity band."""
    bands: dict[str, list[float]] = {}
    no_record = 0
    for item in items:
        ex = item.get("execution") or {}
        if ex.get("status") != "AVAILABLE":
            no_record += 1
            continue
        for fact in ex.get("exits") or []:
            if fact.get("wait_s") is not None:
                bands.setdefault(fact["liquidity"]["band"], []).append(fact["wait_s"])
    rows = []
    for band in ("THIN", "LIQUID", "UNKNOWN"):
        waits = bands.get(band)
        if waits:
            rows.append({"band": band, "exits": len(waits), "waited_over_cut": sum(1 for w in waits if w > WAIT_CUT_S),
                         "median_wait_s": round(statistics.median(waits), 1)})
    total = sum(r["exits"] for r in rows)
    over = sum(r["waited_over_cut"] for r in rows)
    words = {"THIN": "thin contracts", "LIQUID": "liquid contracts", "UNKNOWN": "contracts with no recorded volume"}
    text = (f"Exits that waited more than {WAIT_CUT_S} s: {over} of {total}"
            + (" (" + "; ".join(f"{words[r['band']]} {r['waited_over_cut']} of {r['exits']}, median {fmt_wait(r['median_wait_s'])}"
                                for r in rows) + ")" if rows else "") + "."
            if total else "No exit in this period has an order record yet (orders are recorded from T-977 on).")
    return {"cut_s": WAIT_CUT_S, "cut_basis": WAIT_CUT_BASIS, "exits": total, "waited_over_cut": over, "bands": rows,
            "legs_without_order_record": no_record, "text": text}
