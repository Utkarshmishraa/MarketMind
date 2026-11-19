"""T-3418 (owner 12 Nov 2026 22:40): the owner's Kite API list (core/config/kite_api_catalogue.yaml, read by
shared.contracts.kite_api_catalogue; served by ideas.system_view.kite_api; switches in ideas.runtime_switches).

Fails on the old code: no catalogue, no /api/ideas/system/kite-api route (404) and no kite.<id> switch (KeyError).
Checks: every Kite path the Kite callers name is listed and marked used; every row has a primary source and a status;
order / GTT / alert / position changes are future rows with no switch, no test and the locked line; the list is owner
only (a read without the owner mark and a test without the owner's write mark are refused); a switch is recorded with
who, when and the old value. Temp SQLite store, the real config; SIMULATED market-data (httpx MockTransport)."""
from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ask_contract, runtime_switches
from ideas.system_view import kite_api
from shared.contracts import kite_api_catalogue
from shared.observability.service_token import LOOPBACK_WRITE_HEADER

ROOT = Path(__file__).resolve().parents[3]
# the files that call Kite's REST API (the market-data gateway and readers, the broker's remaining direct readers)
CALLERS = ["core/market_data/kite.py", "core/market_data/account_api.py", "core/market_data/kite_calculations.py",
           "core/market_data/kite_charges.py", "core/shared/contracts/gateway_reads.py",
           "core/broker/src/services/broker_positions.py", "core/broker/src/services/holdings_sync_service.py",
           "core/broker/src/services/margins_service.py", "core/broker/src/services/trade_journal.py",
           "core/broker/src/services/kite_auth_service.py", "core/broker/src/controllers/broker_controller.py"]
ROOTS = "user|portfolio|orders|trades|gtt|alerts|quote|instruments|margins|charges|mf|session"
LITERAL = re.compile(r"""["'](?:https://api\.kite\.trade)?(/(?:%s)(?:/[^"'\s?]*)?)""" % ROOTS)
# literals in a caller that are not a Kite call (each with its reason)
NOT_A_CALL = {("core/market_data/kite.py", "/instruments"): "a prefix test of the account-key rule, not a call"}
OWNER_READ = {ask_contract.OWNER_READ_HEADER: "1"}
OWNER_WRITE = {LOOPBACK_WRITE_HEADER: "1"}


def _row_pattern(path: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(path.split("?", 1)[0])) + "$")


def _code_paths() -> set[tuple[str, str]]:
    found = set()
    for rel in CALLERS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for literal in LITERAL.findall(text):
            if (rel, literal) not in NOT_A_CALL:
                found.add((rel, literal))
    return found


def test_every_kite_path_the_code_calls_is_listed_and_marked_used():
    rows = kite_api_catalogue.load()["endpoints"]
    found = _code_paths()
    assert len(found) >= 15   # the scan sees the callers (the gateway, the account reads, the broker readers)
    missing = [f"{rel}: {path}" for rel, path in sorted(found)
               if not any(r["status"] == "used" and r.get("path") and _row_pattern(r["path"]).match(path) for r in rows)]
    assert not missing, "a Kite path the code calls is not a USED row of core/config/kite_api_catalogue.yaml:\n" + \
        "\n".join(missing)


def test_every_row_has_a_status_a_source_and_existing_where_files():
    cfg = kite_api_catalogue.load()
    assert len(cfg["endpoints"]) == 50 and cfg["retrieved"] == "2026-11-12"
    assert all(g["source"].startswith("https://kite.trade/docs/connect/v3/") for g in cfg["groups"])
    for row in cfg["endpoints"]:
        assert row["status"] in kite_api_catalogue.STATUSES and row.get("returns"), row["id"]
        assert (row["status"] == "used") == bool(row.get("where")), row["id"]
        for rel in row.get("where") or []:
            assert (ROOT / rel).is_file(), (row["id"], rel)


def test_changes_are_future_rows_with_no_switch_no_test_and_the_locked_line():
    cfg = kite_api_catalogue.load()
    changes = [r for r in cfg["endpoints"] if r["method"] in ("PUT", "DELETE")
               or (r["method"] == "POST" and r["group"] in ("orders", "gtt", "alerts", "portfolio"))]
    assert {r["id"] for r in changes} >= {"order_place", "order_modify", "order_cancel", "gtt_create", "gtt_modify",
                                         "gtt_delete", "alert_create", "alert_modify", "alert_delete",
                                         "position_convert", "holdings_authorise"}
    assert all(r["status"] in ("future", "never") and not r.get("switch") and not r.get("test") for r in changes)
    body = kite_api.view(cfg, {})
    future = [r for g in body["groups"] for r in g["rows"] if r["status"] == "future"]
    assert future and all(r["switch"] is None and r["test"] is False and r["note"] == LOCKED_LINE for r in future)


LOCKED_LINE = ("Not used: MarketMind never places, changes or cancels an order. Locked until the owner decides on an "
               "order service")


def test_t3967_an_order_row_says_it_is_read_only_or_not_used():
    """Click audit 17 Nov 2026: 'Orders and trades' and 'Publisher (offsite orders)' under Future read like planned order
    use. Every row of the order groups now says what it is in its own line: a read of the owner's own orders says
    read-only, a call that would place or change an order says first that it is not used (old line: 'Future: needs the
    owner decision (order service)'; the three order reads had no line at all)."""
    body = kite_api.view(kite_api_catalogue.load(), {})
    rows = [r for g in body["groups"] if g["id"] in ("orders", "publisher") for r in g["rows"]]
    assert len(rows) >= 8
    for r in rows:
        if r["method"] == "GET":
            assert r["status"] in ("used", "helpful") and r["note"].startswith("Read-only"), r["id"]
        else:
            assert r["status"] == "future" and r["note"].startswith("Not used: MarketMind never places"), r["id"]


CRITICAL = {"session_token", "user_profile", "user_margins_segment", "user_margins", "holdings", "positions", "orders",
            "order_history", "trades", "gtt_list", "quote", "quote_ltp", "instruments_exchange", "historical", "ws_full",
            "ws_order", "margin_orders"}


def test_the_apis_the_app_needs_are_always_on_with_no_switch():
    """Owner 12 Nov 23:20: login, profile, margins, holdings, positions, order / trade reads, GTT list, quotes,
    instruments, history, the live stream and the margin calculation show "Always on" and can never be switched off."""
    cfg = kite_api_catalogue.load()
    assert {r["id"] for r in cfg["endpoints"] if r.get("always_on")} == CRITICAL
    assert set(kite_api_catalogue.switch_ids(cfg)) == {"charges", "basket_margin", "auctions", "alerts", "continuous"}
    rows = {r["id"]: r for g in kite_api.view(cfg, {f"kite.{c}": {"value": True} for c in CRITICAL})["groups"]
            for r in g["rows"]}
    for rid in CRITICAL:
        assert rows[rid]["always_on"] is True and rows[rid]["switch"] is None, rid
        assert rows[rid]["always_on_line"] == "Always on — the app needs it"
    assert not {f"kite.{c}" for c in CRITICAL} & set(runtime_switches.kite_names())


def test_every_row_opens_its_documentation():
    """Owner 12 Nov 23:15: what the call does, its inputs, the fields it returns, its rate limit, the official page with
    its retrieved date and how MarketMind uses it."""
    rows = [r for g in kite_api.view(kite_api_catalogue.load(), {})["groups"] for r in g["rows"]]
    for r in rows:
        doc = r["doc"]
        assert doc["does"] and doc["inputs"] and doc["fields"], r["id"]
        assert doc["url"].startswith("https://kite.trade/docs/connect/v3/") and doc["retrieved"] == "2026-11-12"
    by_id = {r["id"]: r["doc"] for r in rows}
    assert "transaction_tax" in by_id["charges"]["fields"] and by_id["charges"]["rate_limit"] == "10 requests a second"
    assert "continuous" in by_id["continuous"]["inputs"] and by_id["quote"]["rate_limit"] == "1 request a second"
    assert "core/market_data/kite_charges.py" in by_id["charges"]["use"] and by_id["order_trades"]["use"]


def test_a_switch_or_test_on_a_change_is_refused_by_the_reader(tmp_path):
    bad = tmp_path / "c.yaml"
    bad.write_text("groups: [{id: orders, name: O, source: x}]\nendpoints:\n"
                   "  - {id: x, group: orders, method: POST, path: '/orders/{variety}', status: future, switch: true,"
                   " inputs: a, fields: b}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        kite_api_catalogue.load(bad)
    bad.write_text("groups: [{id: quotes, name: Q, source: x}]\nendpoints:\n"
                   "  - {id: quote, group: quotes, method: GET, path: /quote, status: used, always_on: true,"
                   " switch: true, inputs: a, fields: b}\n", encoding="utf-8")
    with pytest.raises(ValueError):                                  # an API the app needs never gets a switch
        kite_api_catalogue.load(bad)


@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    from ideas.storage import Repository
    r = Repository(tmp_path / "s.sqlite3")
    ensure_persistence_schema(r.database_path)
    runtime_switches.bind(r)
    yield r
    runtime_switches.bind(None)


def _app(repo, answer=None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path.startswith("/api/kite/test/")
        return httpx.Response(200, json=answer or {"row_id": "alerts", "status": "ok", "ms": 41,
                                                   "summary": "3 alerts", "tested_at": "2026-11-12T23:00:00+05:30"})
    app = FastAPI()
    app.include_router(runtime_switches.build_router(repo))
    app.include_router(kite_api.build_router(transport=httpx.MockTransport(handler)))
    client = TestClient(app)
    client.headers.pop(LOOPBACK_WRITE_HEADER, None)   # a viewer by default; the owner's writes add OWNER_WRITE
    return client


def test_the_list_is_owner_only(repo):
    http = _app(repo)
    assert http.get(kite_api.ROUTE).status_code == 403                      # a tester / viewer: no owner mark
    assert http.post(kite_api.ROUTE + "/test/alerts", headers=OWNER_READ).status_code == 403   # a read mark is no write
    assert http.post("/api/ideas/ui-prefs/switches/kite.alerts", json={"value": False}).status_code == 403
    body = http.get(kite_api.ROUTE, headers=OWNER_READ).json()
    assert body["total"] == 50 and sum(body["counts"].values()) == 50
    rows = {r["id"]: r for g in body["groups"] for r in g["rows"]}
    assert rows["charges"]["switch"]["on"] is True and rows["charges"]["test"] is True
    assert rows["alert_history"]["switch"]["own"] is False        # switched with the alerts read
    assert rows["order_place"]["switch"] is None and rows["order_place"]["test"] is False


def test_a_switch_is_recorded_and_the_list_shows_it_off(repo):
    http = _app(repo)
    r = http.post("/api/ideas/ui-prefs/switches/kite.charges", json={"value": False}, headers=OWNER_WRITE)
    assert r.status_code == 200 and r.json()["value"] is False and r.json()["previous"] is True
    assert r.json()["set_by"] == "owner on this PC" and r.json()["set_at"]
    rows = {x["id"]: x for g in http.get(kite_api.ROUTE, headers=OWNER_READ).json()["groups"] for x in g["rows"]}
    assert rows["charges"]["switch"]["on"] is False
    assert http.post("/api/ideas/ui-prefs/switches/kite.order_place", json={"value": True},
                     headers=OWNER_WRITE).status_code == 404               # no switch exists for a change
    assert "kite.charges" not in runtime_switches.apply({})               # never a decisions parameter


def test_the_test_call_answer_has_status_time_and_summary_only(repo):
    http = _app(repo)
    body = http.post(kite_api.ROUTE + "/test/alerts", headers=OWNER_WRITE).json()
    assert set(body) == {"row_id", "status", "ms", "summary", "tested_at"} and body["status"] == "ok"
    assert http.post(kite_api.ROUTE + "/test/order_place", headers=OWNER_WRITE).status_code == 404
    bad = _app(repo, answer={"data": [{"secret": "x"}]})                   # anything else is not passed on
    body = bad.post(kite_api.ROUTE + "/test/alerts", headers=OWNER_WRITE).json()
    assert body == {"row_id": "alerts", "status": "UNREACHABLE", "ms": None, "summary": "market-data did not answer"}
