"""T-977: the owner's own orders recorded read-only (fake the server / Orchestrator; SIMULATED orders shaped like the
IEX OCT 107 PE exit of 16 Oct 2026, docs/reviews/2026-10/exit-fills-2026-10-16.md), the execution facts and lesson line
of the closed leg, the period pattern, the Tracker migration, the read-only GET guard and the no-order guard.

Every test fails on the code before T-977: there was no order recorder, no broker_orders table, no `execution` on a
closed leg and no `execution_summary` on the closed-trades body."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from shared.observability.sqlite_migrations import MigrationError
from shared.observability.sqlite_pool import close_thread
from trades import fills_basis as fb
from trades import order_history as oh
from trades.migrations import MIGRATIONS
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

DAY = date(2026, 10, 16)
SYM = "IEX26OCT107PE"
LOT = 4350


def ist(hms: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hms, "%H:%M:%S").time(), IST)


def kite_time(hms: str) -> str:   # the server's normalised order time (IST ISO)
    return ist(hms).isoformat()


def order(oid, side, status, price, placed, update, filled=0, avg=0.0, modified=False):
    return {"order_id": oid, "exchange_order_id": None, "parent_order_id": None, "status": status, "exchange": "NFO",
            "tradingsymbol": SYM, "instrument_token": 1, "transaction_type": side, "order_type": "LIMIT",
            "product": "NRML", "variety": "regular", "validity": "DAY", "quantity": LOT, "filled_quantity": filled,
            "pending_quantity": LOT - filled if status == "OPEN" else 0, "cancelled_quantity": LOT if status == "CANCELLED" else 0,
            "price": price, "trigger_price": 0.0, "average_price": avg, "order_timestamp": kite_time(placed),
            "exchange_timestamp": kite_time(placed), "exchange_update_timestamp": kite_time(update), "modified": modified}


# SIMULATED: the entry buy, a first exit attempt (price changed once, then cancelled) and the re-placed exit that filled
BOOK = [order("1001", "BUY", "COMPLETE", 2.31, "11:18:57", "11:22:34", LOT, 2.31),
        order("1002", "SELL", "CANCELLED", 2.08, "12:04:10", "12:06:50", modified=True),
        order("1003", "SELL", "COMPLETE", 2.05, "12:06:58", "12:07:56", LOT, 2.05)]
HISTORY = {
    "1001": [dict(BOOK[0], status="OPEN PENDING", filled_quantity=0, exchange_update_timestamp=kite_time("11:18:57")),
             dict(BOOK[0], status="OPEN", filled_quantity=0, exchange_update_timestamp=kite_time("11:18:57")),
             BOOK[0]],
    "1002": [dict(BOOK[1], status="OPEN", price=2.10, exchange_update_timestamp=kite_time("12:04:10")),
             dict(BOOK[1], status="MODIFY VALIDATION PENDING", price=2.08, exchange_update_timestamp=kite_time("12:05:20")),
             dict(BOOK[1], status="OPEN", price=2.08, exchange_update_timestamp=kite_time("12:05:20")),
             dict(BOOK[1], status="CANCEL PENDING", exchange_update_timestamp=kite_time("12:06:49")),
             BOOK[1]],
    "1003": [dict(BOOK[2], status="OPEN", filled_quantity=0, exchange_update_timestamp=kite_time("12:06:58")),
             BOOK[2]],
}
# SIMULATED quote tape answers (bid, ask, recorded): the 16 Oct tape at those moments
TAPE = {"11:18:57": (2.39, 2.45, "11:18:40"), "12:04:10": (2.00, 2.07, "12:04:00"), "12:06:58": (1.99, 2.05, "12:06:30")}
DAY_UNITS_SO_FAR, DAY_UNITS_FINAL = 21750, 56550   # 5 lots by midday, 13 lots all day
ALLOWED = {("GET", "/kite/orders"), ("GET", "/kite/orders/history"),
           ("GET", "/api/ideas/quote-tape/book")}


class Fake:
    """The server (orders, history) + Orchestrator (quote tape). Records every request; anything else is a 404."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.after_close = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        path = request.url.path
        if path == "/kite/orders":
            return httpx.Response(200, json={"status": "AVAILABLE", "items": BOOK})
        if path == "/kite/orders/history":
            oid = parse_qs(request.url.query.decode())["order_id"][0]
            return httpx.Response(200, json={"status": "AVAILABLE", "items": HISTORY[oid]})
        if path == "/api/ideas/quote-tape/book":
            q = parse_qs(request.url.query.decode())
            at = datetime.fromisoformat(q["at"][0]).astimezone(IST).strftime("%H:%M:%S")
            bid, ask, rec = TAPE[at]
            units = DAY_UNITS_FINAL if self.after_close else DAY_UNITS_SO_FAR
            return httpx.Response(200, json={"status": "OK", "reason": None,
                                             "quote": {"bid": bid, "ask": ask, "ltp": 2.05, "recorded_at": kite_time(rec),
                                                       "gap_s": (ist(at) - ist(rec)).total_seconds(), "source": "KITE_LIVE"},
                                             "day": {"volume": units, "last_recorded_at": kite_time("15:29:50" if self.after_close else at)}})
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def _close_pool():
    yield
    close_thread()


@pytest.fixture
def world(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    fake = Fake()
    cfg = PersonalConfig()
    recorder = oh.OrderRecorder(repo, cfg, transport=httpx.MockTransport(fake.handler))
    tracker = PersonalTracker(repo, cfg)
    tracker.initialize()
    return repo, fake, recorder, tracker


def _fill(tid, oid, side, price, hms):
    return {"trade_id": tid, "order_id": oid, "exchange": "NFO", "symbol": SYM, "product": "NRML", "side": side,
            "quantity": LOT, "price": price, "at": ist(hms).astimezone(timezone.utc).isoformat()}


def _store_leg(tracker):
    leg = fb.build_legs([_fill("t1", "1001", "BUY", 2.31, "11:22:34"),
                         _fill("t2", "1003", "SELL", 2.05, "12:07:56")])[f"NFO|{SYM}|NRML"][0]
    pos = {"id": "iex", "position_key": f"NFO|{SYM}|NRML", "status": "CLOSED", "first_seen": ist("11:23:00").isoformat(),
           "tradingsymbol": SYM, "exchange": "NFO", "product": "NRML", "kind": "OPTION", "side": "BUY",
           "lot_size": LOT, "levels": None, "levels_at_entry": None, "levels_requested_at": None}
    PersonalTracker._close_fields(pos, leg, ist("12:08:00"))
    with tracker.repo.connect() as conn:
        tracker._save(conn, pos, ist("12:08:00"))


def test_order_book_with_a_cancelled_and_replaced_exit_is_recorded_with_every_state_change(world):
    repo, fake, recorder, _ = world
    out = asyncio.run(recorder.poll_once(ist("12:10:00")))
    assert out == {"status": "OK", "orders": 3, "changed": 3,   # T-3976: the accounts read (one-account registry)
                   "accounts": {"read": ["primary"], "failed": {}}}
    with repo.connect() as conn:
        rows = {r["order_id"]: dict(r) for r in conn.execute("SELECT * FROM broker_orders")}
        events = {}
        for e in conn.execute("SELECT order_id, event, at, price FROM broker_order_events ORDER BY order_id, seq"):
            events.setdefault(e["order_id"], []).append((e["event"], e["price"]))
    assert {k: (v["status"], v["placed_at"]) for k, v in rows.items()} == {
        "1001": ("COMPLETE", kite_time("11:18:57")), "1002": ("CANCELLED", kite_time("12:04:10")),
        "1003": ("COMPLETE", kite_time("12:06:58"))}
    assert events["1002"] == [("PLACED", 2.10), ("PENDING", 2.08), ("MODIFIED", 2.08), ("PENDING", 2.08),
                              ("CANCELLED", 2.08)]
    assert [e for e, _ in events["1001"]] == ["PENDING", "PLACED", "COMPLETE"]
    assert json.loads(rows["1003"]["book_at_placement"])["quote"]["bid"] == 1.99
    # a second pass with nothing changed reads the book only (no history, no tape for a known placement)
    fake.calls.clear()
    asyncio.run(recorder.poll_once(ist("12:12:00")))
    assert [c for c in fake.calls if "history" in c[1]] == []
    assert set(fake.calls) <= ALLOWED


def test_no_kite_read_outside_the_session_and_after_the_close_only_the_tape(world):
    _, fake, recorder, _ = world
    assert asyncio.run(recorder.poll_once(ist("08:30:00")))["status"] == "SKIPPED"
    assert asyncio.run(recorder.poll_once(datetime(2026, 10, 17, 11, 0, tzinfo=IST)))["status"] == "SKIPPED"  # Saturday
    assert fake.calls == []
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    fake.calls.clear()
    fake.after_close = True
    out = asyncio.run(recorder.poll_once(ist("16:05:00")))
    assert out["status"] == "AFTER_CLOSE" and out["day_liquidity_updated"] == 3
    assert fake.calls and all(path == oh.TAPE_BOOK for _, path in fake.calls)   # no Kite read after the close


def test_day_volume_is_final_only_after_the_cm_post_close_session(world):
    """Time-awareness audit G5 #3: at 15:45 (after the 15:40 F&O close, inside the CM post-close session to 16:00) the
    tape volume is stored as "so far"; it becomes final only at bars_final_at (16:00 + settle = 16:05). Before: final
    from 15:41, so the post-close session's volume never reached the stored figure."""
    repo, fake, recorder, _ = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    out = asyncio.run(recorder.poll_once(ist("15:45:00")))
    assert out["status"] == "AFTER_CLOSE"
    with repo.connect() as conn:
        rows = [json.loads(r[0] or "null") or {} for r in conn.execute("SELECT day_liquidity FROM broker_orders")]
    assert rows and not any(r.get("final") for r in rows)
    fake.after_close = True
    out = asyncio.run(recorder.poll_once(ist("16:05:00")))
    assert out["day_liquidity_updated"] == 3
    with repo.connect() as conn:
        rows = [json.loads(r[0]) for r in conn.execute("SELECT day_liquidity FROM broker_orders")]
    assert all(r.get("final") for r in rows)


def test_execution_facts_and_lesson_of_the_iex_like_exit(world):
    repo, fake, recorder, tracker = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    fake.after_close = True
    asyncio.run(recorder.poll_once(ist("16:05:00")))
    _store_leg(tracker)
    body = tracker.closed_trades(DAY, DAY)
    ex = body["items"][0]["execution"]
    assert ex["status"] == "AVAILABLE"
    exit_ = ex["exits"][0]
    assert exit_["wait_s"] == 58.0 and exit_["limit_price"] == 2.05
    assert exit_["vs_touch"] == {"against": "best bid", "best": 1.99, "gap": 0.06, "resting": True,
                                 "words": "above the best buyer"}
    assert exit_["liquidity"]["day_lots"] == 13 and exit_["liquidity"]["band"] == "THIN"
    assert [(a["status"], a["placed_at"], a["price"]) for a in exit_["cancelled_attempts"]] == [
        ("CANCELLED", kite_time("12:04:10"), 2.08)]
    assert ex["lesson"] == ("Your sell sat ₹0.06 above the best buyer; "
                            "it waited 58 s. It followed 1 cancelled attempt; 3 min 46 s from the first placement "
                            "to the fill.")
    assert ex["entry_lesson"] == ("Your buy sat ₹0.14 below the best seller; "
                                  "it waited 3 min 37 s.")
    # owner 21 Nov 2026: the contract's volume is said once, in units and in lots of its own lot size
    assert ex["volume"] == "The contract traded 56,550 units (13 lots of 4,350) all day. That is thin (under 100 lots)."
    for word in ("should", "recommend", "buy this", "sell this", "must "):
        assert word not in (ex["lesson"] + ex["entry_lesson"]).lower()
    summary = body["execution_summary"]
    assert summary["exits"] == 1 and summary["waited_over_cut"] == 1
    assert summary["bands"] == [{"band": "THIN", "exits": 1, "waited_over_cut": 1, "median_wait_s": 58.0}]
    assert summary["text"] == "Exits that waited more than 30 s: 1 of 1 (thin contracts 1 of 1, median 58 s)."


def test_a_leg_without_order_records_says_why(world):
    _, _, _, tracker = world
    _store_leg(tracker)
    body = tracker.closed_trades(DAY, DAY)
    ex = body["items"][0]["execution"]
    assert ex["status"] == "UNAVAILABLE" and "no order record" in ex["reason"] and ex["lesson"] is None
    assert body["execution_summary"]["exits"] == 0 and body["execution_summary"]["legs_without_order_record"] == 1


# ── the Tracker never places, modifies or cancels an order ──────────────────────────────────────────────────────

TRACKER = Path(__file__).resolve().parents[1]
SERVER_ORDERS_SRC = TRACKER.parents[0] / "broker" / "src" / "services" / "broker_positions.py"


def test_grep_guard_no_order_writes_anywhere_in_the_tracker_or_the_server_order_reader():
    pattern = re.compile(r"place_order|modify_order|cancel_order|/orders/[^\"']*/(cancel|modify)|"
                         r"\.(post|put|patch|delete)\(\s*[^)]*orders", re.I)
    for path in sorted(TRACKER.glob("*.py")) + [SERVER_ORDERS_SRC]:
        text = path.read_text(encoding="utf-8")
        assert not pattern.search(text), f"{path.name} names an order write"
    recorder = (TRACKER / "order_history.py").read_text(encoding="utf-8")
    assert not re.search(r"client\.(post|put|patch|delete|request|send)\(", recorder), "the recorder only GETs"
    server = SERVER_ORDERS_SRC.read_text(encoding="utf-8")
    block = server[server.index("def orders("):server.index("def positions(")]
    assert not re.search(r"client\.(post|put|patch|delete|request|send)\(", block)


def test_runtime_guard_every_request_is_a_get_to_an_allowed_path(world):
    _, fake, recorder, _ = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    fake.after_close = True
    asyncio.run(recorder.poll_once(ist("16:05:00")))
    assert fake.calls and set(fake.calls) <= ALLOWED, sorted(set(fake.calls) - ALLOWED)
    # an order id in a request PATH would reach the request log (RequestTelemetry records paths): query only
    assert ("GET", "/kite/orders/history") in fake.calls
    assert not any(oid in path for _, path in fake.calls for oid in HISTORY)


# ── migration ───────────────────────────────────────────────────────────────────────────────────────────────────

NEWEST = MIGRATIONS[-1].version   # the Tracker chain's newest


def _version(path) -> int:
    with sqlite3.connect(path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def test_migration_on_an_empty_database(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    assert _version(repo.database_path) == NEWEST
    with sqlite3.connect(repo.database_path) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"broker_orders", "broker_order_events", "paper_trades", "personal_positions",
            "personal_carry_outcomes", "personal_idea_link_events"} <= names
    assert not (tmp_path / "backups").exists()


def test_migration_on_a_copy_shaped_database_backs_up_first_and_keeps_rows(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    with sqlite3.connect(path) as conn:   # what the pre-T-977 Tracker left on disk: its tables, user_version 0
        conn.executescript(
            "CREATE TABLE personal_positions (id TEXT PRIMARY KEY, position_key TEXT NOT NULL, status TEXT NOT NULL,"
            " opened_at TEXT, first_seen TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL, payload TEXT NOT NULL);"
            "CREATE TABLE paper_trades (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, instrument TEXT NOT NULL,"
            " direction TEXT NOT NULL, state TEXT NOT NULL, entry_price REAL, exit_price REAL, pnl_points REAL,"
            " lot_size INTEGER NOT NULL DEFAULT 25, payload_json TEXT NOT NULL);"
            "INSERT INTO personal_positions VALUES ('p1','k','CLOSED',NULL,'2026-10-16',NULL,'2026-10-16','{}');")
    repo = TradeRepository(path)
    repo.initialize()
    assert _version(path) == NEWEST
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id FROM personal_positions").fetchall() == [("p1",)]
        assert conn.execute("SELECT COUNT(*) FROM broker_orders").fetchone()[0] == 0
    backups = list((tmp_path / "backups").iterdir())
    assert len(backups) == 1 and backups[0].name.startswith("tracker.sqlite3.v0.")
    repo.initialize()   # restart: nothing re-applied, no second backup
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_a_tracker_database_from_newer_code_is_refused(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE x (a TEXT)")
        conn.execute(f"PRAGMA user_version = {NEWEST + 1}")
    with pytest.raises(MigrationError, match="refusing to downgrade"):
        TradeRepository(path).initialize()


# ── every Tracker GET leaves the database unchanged ─────────────────────────────────────────────────────────────

FIRST_USE_TABLES = ("/api/trades/manual-trades",)


def database_state(path: Path, rows_only: bool = False) -> str:
    """One hash of the schema and every row (``rows_only``: the rows of every non-empty table only)."""
    digest = hashlib.sha256()
    with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as conn:
        for kind, name, sql in conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall():
            if not rows_only:
                digest.update(json.dumps((kind, name, sql)).encode())
            if kind == "table":
                rows = conn.execute(f'SELECT * FROM "{name}"').fetchall()
                if rows or not rows_only:
                    digest.update(json.dumps([name, rows], sort_keys=True, default=repr).encode())
        digest.update(str(conn.execute("PRAGMA user_version").fetchone()[0]).encode())
    return digest.hexdigest()


def test_every_tracker_get_route_leaves_the_database_unchanged(world, monkeypatch):
    repo, _, recorder, tracker = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    _store_leg(tracker)
    # no upstream service in this test: every outbound call fails fast (a GET that needs one shows its reason)
    monkeypatch.setenv("SERVER_API_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:9")
    from fastapi.routing import iter_route_contexts
    from trades.api import create_app
    app = create_app(repo)
    client = TestClient(app)   # no lifespan: the workers (the only writers besides POST routes) do not start
    tracker_app_paths = sorted({r.path for r in iter_route_contexts(app.routes)
                                if r.path and "GET" in (r.methods or set())})
    assert "/api/trades/personal/closed" in tracker_app_paths and len(tracker_app_paths) >= 15
    queries = {"/api/trades/personal/closed": "?from=2026-10-16&to=2026-10-16"}
    # Known before T-977 (reported as a follow-up, not changed here): GET /api/trades/manual-trades makes its own empty
    # table on first use (ManualTradeStore._ensure). Its first call may add that empty table and nothing else.
    for url in FIRST_USE_TABLES:
        start = database_state(repo.database_path, rows_only=True)
        assert client.get(url).status_code == 200, url
        assert database_state(repo.database_path, rows_only=True) == start, f"GET {url} wrote rows on first use"
    before = database_state(repo.database_path)
    for path in tracker_app_paths:
        url = re.sub(r"\{[^}]+\}", "x", path) + queries.get(path, "")
        client.get(url)
        assert database_state(repo.database_path) == before, f"GET {url} changed the Tracker database"
    trades = client.get("/api/trades/personal/closed?from=2026-10-16&to=2026-10-16").json()
    assert trades["items"][0]["execution"]["status"] == "AVAILABLE"
