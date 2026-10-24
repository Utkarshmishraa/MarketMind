"""T-442: a GET never changes data. Expired rows are projected as LAPSED at read time and stored by the background sweep.

Started by Codex (codex/queue-17oct e3247334 / bf2e6ea4, WIP: database_state() and the inbox / monitor read checks);
taken over and extended by Claude on 17 Oct 2026 (every GET route, waiting links, auto-link, contract memory, /decision).

Excluded on purpose: the two SSE streams (they never end) and the observability log store (operational log records are
logs, written through market_observability, not trading data).

T-948 (17 Oct): no exclusions or warm-up left. /picks and /premarket-plan no longer save the picks board (the worker
does), the six routes that made their own empty tables on first use find them made at startup, GET /risk-budget no
longer stores the day's first capital reading (the capital-snapshot worker does) and /inbox?status=LAPSED lists the
due-but-unswept items (monitor.project_lapses).

T-953 (17 Oct): GET /observed-signals after a session's time exit shows the bar outcomes but no longer stores them (the
observed-outcome worker does); the fixture seeds a closed session's observed signal so the old write would show.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator import capital_snapshot, contract_validity, risk_budget_router
from orchestrator.api import create_app
from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings
from orchestrator.watch_market import WatchMarket

SESSION = date(2026, 10, 15)
FRESH = {"tradingsymbol": "NIFTY26O2125000CE", "instrument_token": 111, "exchange": "NFO", "expiry": "2026-10-21"}
HELD = {"tradingsymbol": "NIFTY26O2124900PE", "instrument_token": 222, "exchange": "NFO", "expiry": "2026-10-21"}
STREAMS = {"/api/orchestrator/events", "/api/operations/events"}
EXCLUDED = STREAMS
# T-948: these made their own (empty) bookkeeping tables on first use; startup makes them now, so a first GET finds them.
FIRST_USE_TABLES = ("/api/orchestrator/ai-validations", "/api/orchestrator/alerts/acks",
                    "/api/orchestrator/alerts/history", "/api/orchestrator/ideas/config",
                    "/api/orchestrator/observed-signals", "/api/orchestrator/signal-engine",
                    "/api/orchestrator/picks", "/api/orchestrator/premarket-plan", "/api/orchestrator/risk-budget")
MARGINS = {"opening_balance": 300000.0, "live_balance": 286000.0, "collateral": 0.0,
           "fetched_at": "2026-10-15T09:05:00+05:30"}


def ist(hm: str) -> datetime:
    return datetime.combine(SESSION, time.fromisoformat(hm), IST)


def database_state(folder: Path) -> tuple[dict[str, int], dict[str, str], str]:
    """Every data table's row count, each table's content hash and one hash of the complete logical contents (schema +
    rows) of every SQLite file in the folder except the observability log store."""
    counts: dict[str, int] = {}
    tables: dict[str, str] = {}
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*.sqlite3")):
        if "observability" in path.name:
            continue
        with sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True) as conn:
            schema = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
            for kind, name, sql in schema:
                digest.update(json.dumps((path.name, kind, name, sql), sort_keys=True).encode())
                if kind != "table":
                    continue
                rows = conn.execute(f'SELECT * FROM "{name}"').fetchall()
                counts[f"{path.name}:{name}"] = len(rows)
                table = hashlib.sha256(json.dumps(rows, sort_keys=True, default=repr).encode()).hexdigest()
                tables[f"{path.name}:{name}"] = table
                digest.update(table.encode())
    return counts, tables, digest.hexdigest()


def get_routes(app) -> list[str]:
    # FastAPI >= 0.137 keeps included routers as a tree: app.routes alone sees only part of the GET routes (T-823).
    from fastapi.routing import iter_route_contexts
    paths = sorted({r.path for r in iter_route_contexts(app.routes) if r.path and "GET" in (r.methods or set())})
    assert len(paths) >= 100, f"only {len(paths)} GET routes walked: an empty or partial route walk must not pass"
    return [p for p in paths if p not in EXCLUDED]


def url_for(path: str) -> str:
    url = path.replace("{event_id}", "expired-idea").replace("{idea_id}", "idea-1").replace("{name}", "dashboard")
    return re.sub(r"\{[^}]+\}", "x", url)


def seed(store: IdeaStore) -> None:
    accept = store.inbox.accept
    accept(event_id="expired-idea", source="IDEAS", category="OPTION_IDEA", title="SIMULATED option idea",
           message="SIMULATED fixture", event_at=ist("10:00").isoformat(),
           payload={"idea_id": "idea-1", "event_type": "ACTIVATED", "kind": "OPTION"})
    accept(event_id="fresh-idea", source="IDEAS", category="OPTION_IDEA", title="SIMULATED option idea",
           message="SIMULATED fixture", event_at=ist("11:50").isoformat(),
           payload={"idea_id": "idea-2", "event_type": "ACTIVATED", "kind": "OPTION", "contract": FRESH})
    for event_id, idea_id, contract, approved, lapse_at in (
            ("approved-old", "idea-3", FRESH, "09:30", "11:00"),       # its waiting link is past lapse_at
            ("approved-held", "idea-4", HELD, "11:00", "15:30")):      # the user bought this contract at 11:30
        item = {"event_id": event_id, "category": "OPTION_IDEA", "segment": "FNO",
                "payload": {"idea_id": idea_id, "contract": contract, "symbol": "NIFTY"}}
        store.create_link(item, None, ist(approved).astimezone(timezone.utc).isoformat(),
                          ist(lapse_at).astimezone(timezone.utc).isoformat(), SESSION.isoformat())


OBSERVED_DAY = "2026-10-14"


def seed_observed(store: IdeaStore, ideas_service, monkeypatch) -> None:
    """T-953: one observed engine signal of a closed session, and SIMULATED flat 1m bars of its underlying served by
    the app's ideas service (the Kite history read the board's bar walk uses)."""
    from orchestrator.ideas.series import Bar
    day = date.fromisoformat(OBSERVED_DAY)
    bar_open = datetime.combine(day, time(10, 20), IST)
    payload = {"trigger_close": 100.0, "invalidation": 99.0, "token": 256265, "underlying_label": "NIFTY 50",
               "trigger_bar": {"tf": "5m", "ts_open": bar_open.isoformat()}, "conditions": []}
    with store.connect() as conn:
        conn.execute("INSERT INTO engine_signals (signal_id, session, symbol, side, bar_open, received_at, status, reason,"
                     " idea_id, would_be_json, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     ("obs00001", OBSERVED_DAY, "NIFTY", "CE", bar_open.isoformat(), bar_open.isoformat(), "observed",
                      "SIMULATED fixture", None, None, json.dumps(payload)))
    open_at = datetime.combine(day, time(9, 15), IST)
    flat = [Bar(open_at + timedelta(minutes=m), 100.0, 100.1, 99.9, 100.0, 0) for m in range(375)]

    async def history(token, interval, start, end, urgent=True, deadline=None):
        return [b for b in flat if b.ts < end] if (token, interval) == (256265, "1m") else []
    monkeypatch.setattr(ideas_service, "_history", history)


def test_every_get_route_leaves_the_database_unchanged_and_projects_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: ist("12:00").astimezone(timezone.utc))
    catalogue = [{"instrument_token": c["instrument_token"], "symbol": c["tradingsymbol"],
                  "tradingsymbol": c["tradingsymbol"], "exchange": "NFO"} for c in (FRESH, HELD)]
    monkeypatch.setattr(WatchMarket, "snapshot", lambda self: (catalogue, ist("08:40").isoformat()))
    position = {"id": "pos-1", "status": "OPEN", "side": "BUY", "tradingsymbol": HELD["tradingsymbol"], "exchange": "NFO",
                "underlying": "NIFTY", "kind": "OPTION", "quantity": 75, "avg_price": 100.0, "ltp": 101.0,
                "opened_at": ist("11:30").isoformat(), "levels": {}, "events": []}

    async def tracker(url, timeout):
        return {"items": [position], "sync": {"last_sync_at": ist("11:59").isoformat()}, "day": {}}, None
    monkeypatch.setattr(monitor, "tracker_positions", tracker)

    # T-948: a usable Kite margins read after the pre-open: the read that used to store the day's first capital row.
    async def margins(cfg):
        return dict(MARGINS), None
    monkeypatch.setattr(risk_budget_router, "fetch_margins", margins)
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: time(0, 0))
    monkeypatch.setattr(capital_snapshot, "trading_day", lambda day: True)   # G6 #7: reads only on a trading day

    db = tmp_path / "orchestrator.sqlite3"
    app = create_app(make_settings(db, insight=False))
    with TestClient(app) as client:
        made = database_state(tmp_path)   # after startup: its migrations made every table
        for url in FIRST_USE_TABLES:
            assert client.get(url).status_code == 200, url
            assert database_state(tmp_path) == made, f"GET {url} created or changed a table on first use"
        budget = client.get("/api/orchestrator/risk-budget").json()
        assert budget["equity"] == 300000.0 and budget["equity_source"] == "KITE_MARGINS"   # shown, not stored
        assert database_state(tmp_path) == made

        store = IdeaStore(db, "LIVE")
        seed(store)
        seed_observed(store, app.state.ideas_service, monkeypatch)
        start = database_state(tmp_path)

        # T-953: a read after the session's time exit shows the bar outcome (old code stored it right here).
        observed = client.get(f"/api/orchestrator/observed-signals?date={OBSERVED_DAY}").json()
        assert observed["signals"][0]["outcome"]["first_event"] == "TIME"
        assert database_state(tmp_path) == start, "GET /observed-signals stored a bar outcome"

        # Reads that show the projected lapse, before anything else could have stored it.
        queue = client.get("/api/orchestrator/inbox?view=all").json()
        rows = {row["event_id"]: row for row in queue["items"]}
        assert rows["expired-idea"]["status"] == "LAPSED"
        assert rows["expired-idea"]["decision_note"].startswith("lapsed: age (30 min after activated)")
        assert rows["fresh-idea"]["status"] == "PENDING_APPROVAL"
        assert queue["counts"] == {"PENDING_APPROVAL": 1, "LAPSED": 1}
        assert queue["pending_by_segment"]["FNO"] == 1
        assert database_state(tmp_path) == start, "GET /inbox wrote (the read-time lapse sweep or the contract memory)"
        assert [i["event_id"] for i in client.get("/api/orchestrator/inbox?view=queue").json()["items"]] == ["fresh-idea"]
        lapsed = client.get("/api/orchestrator/inbox?status=LAPSED").json()["items"]   # T-948: due, not yet swept
        assert [(i["event_id"], i["status"]) for i in lapsed] == [("expired-idea", "LAPSED")]
        assert client.get("/api/orchestrator/inbox?status=LAPSED&segment=STOCK").json()["items"] == []
        pending = client.get("/api/orchestrator/inbox?status=PENDING_APPROVAL").json()["items"]
        assert [i["event_id"] for i in pending] == ["fresh-idea"]
        assert client.get("/api/orchestrator/inbox/expired-idea").json()["item"]["status"] == "LAPSED"
        body = client.get("/api/orchestrator/monitor").json()
        assert database_state(tmp_path) == start, "GET /monitor wrote (sweep, link lapse, auto-link or contract memory)"
        assert [i["event_id"] for i in body["queue"]["items"]] == ["fresh-idea"]
        assert [w["idea_id"] for w in body["waiting"]] == ["idea-4"]   # the past-lapse_at link is shown lapsed
        assert database_state(tmp_path) == start, "a projected read changed the fixture database"

        for path in get_routes(app):
            url = url_for(path)
            before = database_state(tmp_path)
            client.get(url)
            after = database_state(tmp_path)
            changed = sorted(k for k in set(before[1]) | set(after[1]) if before[1].get(k) != after[1].get(k))
            assert after == before, f"GET {url} changed the fixture database: {changed}"
        assert database_state(tmp_path) == start

        assert store.inbox.get("expired-idea")["status"] == "PENDING_APPROVAL"   # stored only by the sweep
        assert {link["idea_id"]: link["state"] for link in store.links()} == {"idea-3": "WAITING_ENTRY",
                                                                              "idea-4": "WAITING_ENTRY"}

        # Approving the expired, not-yet-swept item is refused; the approval check (a write path) records the lapse.
        refused = client.post("/api/orchestrator/inbox/expired-idea/approve", json={})
        assert refused.status_code == 409, refused.text
        assert store.inbox.get("expired-idea")["status"] == "LAPSED"

        # T-948: the capital-snapshot worker is the writer of the day's first capital reading.
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM capital_snapshots").fetchone()[0] == 0
        assert asyncio.run(risk_budget_router.snapshot_once()) is True
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM capital_snapshots").fetchone()[0] == 1
        # T-953: the observed-outcome worker pass is the writer of the bar outcome the read showed.
        assert asyncio.run(app.state.observed_signals.record_outcomes()) == 1
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT status, first_event FROM observed_signal_outcomes").fetchall() == [("COMPLETE", "TIME")]
    # T-948: the picks board worker's pass (evaluate) is the writer of the board; the reads above saved nothing.
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM picks_sessions").fetchone()[0] == 0
    asyncio.run(app.state.picks_service.evaluate(force=True))
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM picks_sessions").fetchone()[0] == 1

    # The background passes are the writers: the sweep stores the lapses, the worker pass links the held position.
    monitor.sweep(store, None, catalogue)
    monitor.lapse_waiting(store, monitor.clock(), monitor.load_monitoring(), catalogue)
    assert {link["idea_id"]: link["state"] for link in store.links()}["idea-3"] == "LAPSED"


def test_monitor_worker_pass_still_writes_its_bookkeeping(tmp_path, monkeypatch):
    """The server-side worker pass (persist_early_exit=True) keeps doing the sweep, link lapses and auto-link."""
    import asyncio
    monkeypatch.setattr(monitor, "clock", lambda: ist("12:00").astimezone(timezone.utc))
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    seed(store)
    position = {"id": "pos-1", "status": "OPEN", "side": "BUY", "tradingsymbol": HELD["tradingsymbol"], "exchange": "NFO",
                "opened_at": ist("11:30").isoformat()}

    async def tracker(url, timeout):
        return {"items": [position]}, None
    monkeypatch.setattr(monitor, "tracker_positions", tracker)

    async def no_annotation(items):
        return None
    asyncio.run(monitor.build_monitor(store, None, (None, None), no_annotation, persist_early_exit=True))
    assert store.inbox.get("expired-idea")["status"] == "LAPSED"
    assert {link["idea_id"]: link["state"] for link in store.links()} == {"idea-3": "LAPSED", "idea-4": "ENTERED"}


def test_contract_memory_is_read_but_never_written_during_a_read_request(tmp_path):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    contract_validity.set_memory(store)
    rows = [{"instrument_token": 111, "symbol": FRESH["tradingsymbol"]}]
    flag = contract_validity.read_only_requests()
    token = flag.set(True)
    try:
        assert contract_validity.contract_check(FRESH, rows, SESSION)["state"] == "VALID"
        assert store.last_valid_contract(FRESH["tradingsymbol"], 111, SESSION) is None
    finally:
        flag.reset(token)
    contract_validity.contract_check(FRESH, rows, SESSION)   # a write path / the sweep keeps it
    assert store.last_valid_contract(FRESH["tradingsymbol"], 111, SESSION) is not None


def test_get_decision_on_an_empty_database_builds_the_initial_decision_without_saving_it(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    Repository(db).initialize()
    IdeaStore(db, "LIVE").initialize()
    client = TestClient(create_app(make_settings(db, insight=False)))   # no lifespan: startup's first decision is skipped
    before = database_state(tmp_path)
    body = client.get("/api/orchestrator/decision").json()
    assert body["decision"] in {"NO_TRADE", "CONTEXT"} and body["decision_id"]
    assert database_state(tmp_path) == before
    assert Repository(db).latest_decision() is None


def test_recorded_days_cache_is_safe_right_after_a_restart(monkeypatch):
    # 20 Oct gate: with the monotonic clock under 600 s an empty cache passed the age test and raised KeyError 'days'
    from orchestrator import replay_check
    monkeypatch.setattr(replay_check, "_SESSIONS", {})
    monkeypatch.setattr(replay_check._time, "monotonic", lambda: 120.0)
    import replay_lab.alert_check as alert_check
    monkeypatch.setattr(alert_check, "available_sessions", lambda root: ["2026-10-16", "2026-10-19"])
    assert replay_check.recorded_days() == ["2026-10-19", "2026-10-16"]
