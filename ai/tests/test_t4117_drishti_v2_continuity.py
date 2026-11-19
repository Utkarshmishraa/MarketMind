"""T-4117 (owner 19 Nov 2026 night, v2 removed after tonight): credit continuity and the paid raw answers kept.

v2's ledger, reservations and answer cache are imported once (idempotent), so the first-phase cap counts what v2 spent
and an answer v2 paid for is answered from our cache at 0 credits; a saved discovery run's news loads into the news
store with no request. A fake v2 database in v2's own schema and a fake run folder: no real data is read.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import httpx

from aiad.news import drishti, store as news_store
from aiad.providers.drishti import client as dc
from aiad.providers.drishti import v2_import

V2_SCHEMA = """
CREATE TABLE credit_ledger (id INTEGER PRIMARY KEY, at_utc TEXT NOT NULL, at_ist TEXT NOT NULL, product TEXT NOT NULL,
  endpoint TEXT NOT NULL, purpose TEXT NOT NULL, module TEXT NOT NULL, request_id TEXT NOT NULL, params TEXT NOT NULL,
  http_status INTEGER, estimated_credits REAL NOT NULL, actual_credits REAL, balance_before REAL, balance_after REAL,
  ticket TEXT NOT NULL, approval TEXT NOT NULL, environment TEXT NOT NULL, duration_ms INTEGER, error TEXT,
  from_cache INTEGER NOT NULL DEFAULT 0, provider_request_id TEXT, outcome TEXT);
CREATE TABLE answers (key TEXT PRIMARY KEY, endpoint TEXT NOT NULL, params TEXT NOT NULL, fetched_at TEXT NOT NULL,
  body TEXT NOT NULL);
CREATE TABLE credit_reservations (request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, endpoint TEXT NOT NULL,
  params TEXT NOT NULL, estimated_credits REAL NOT NULL, status TEXT NOT NULL, reserved_at TEXT NOT NULL, sent_at TEXT,
  closed_at TEXT, actual_credits REAL, provider_request_id TEXT, note TEXT);
"""
NEWS_PARAMS = {"symbols": ["INFY"], "page": 1, "limit": 50}


def v2_db(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript(V2_SCHEMA)
    rows = [("2026-11-18T19:15:45+00:00", "/v1/news", "discover", 1.0), ("2026-11-18T19:16:00+00:00", "/v1/alerts",
            "discover", 5.0), ("2026-11-18T19:17:00+00:00", "/v1/block-deals", "discover", 172.0)]
    for i, (at, route, purpose, est) in enumerate(rows, 1):
        con.execute("INSERT INTO credit_ledger (at_utc, at_ist, product, endpoint, purpose, module, request_id, params,"
                    " http_status, estimated_credits, ticket, approval, environment, outcome)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (at, at, "drishti", route, purpose, "discover", f"r{i}", json.dumps({"page": 1}), 200, est, "#39",
                     "owner", "dev", "answered"))
    con.execute("INSERT INTO credit_ledger (at_utc, at_ist, product, endpoint, purpose, module, request_id, params,"
                " estimated_credits, actual_credits, ticket, approval, environment, outcome)"
                " VALUES ('2026-11-18T20:48:13+00:00', 'x', 'drishti', '/v1/account/usage', 'reconcile', 'discover',"
                " 'rc', '{}', 0, 171, '#39', 'owner', 'dev', 'reconciled')")
    con.execute("INSERT INTO credit_reservations VALUES ('r1', 'run', '/v1/news', '{}', 1, 'settled',"
                " '2026-11-18T19:15:45+00:00', '2026-11-18T19:15:45+00:00', '2026-11-18T19:15:46+00:00', NULL, NULL, NULL)")
    key = __import__("hashlib").sha256(json.dumps(["/v1/news", NEWS_PARAMS], sort_keys=True).encode()).hexdigest()
    body = {"data": [{"id": "n1", "title": "Infosys wins a deal"}], "account": {"api_key": "[hidden]", "token": "t0k"}}
    con.execute("INSERT INTO answers VALUES (?, '/v1/news', ?, '2026-11-18T19:15:45+00:00', ?)",
                (key, json.dumps(NEWS_PARAMS, sort_keys=True), json.dumps(body)))
    con.commit()
    con.close()
    return path


def test_v2_spend_is_counted_once_and_paid_answers_cost_0(tmp_path):
    source, target = v2_db(tmp_path / "v2.sqlite3"), tmp_path / "drishti.sqlite3"
    first = v2_import.run(source, target)
    assert first["imported"] == {"credit_ledger": 4, "credit_reservations": 1, "answers": 1}
    assert first["spent_estimated"] == 178.0 and first["v2_real"] == 171.0
    again = v2_import.run(source, target)
    assert again["imported"] == {"credit_ledger": 0, "credit_reservations": 0, "answers": 0}
    assert again["spent_estimated"] == 178.0                            # idempotent: never counted twice
    seen: list = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"data": {"balance": 829.0}})

    c = dc.DrishtiClient(dc.Budget(100, 300, 700, "T-4117"), db=target, clock=lambda: datetime(2026, 11, 19, tzinfo=UTC),
                         http=httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(handler)))
    assert c.open_balance() == 822.0                                    # the lower: 1,000 - 178 by our ledger
    assert c.spendable() == 122.0                                       # what is left of the 300-credit phase
    body = c.get("/v1/news", dict(NEWS_PARAMS), purpose="t")            # v2 paid for it: from the cache
    assert body["data"][0]["title"] == "Infosys wins a deal" and seen == [dc.USAGE]
    assert body["account"] == {"api_key": dc.HIDDEN, "token": dc.HIDDEN}
    stored = c.con.execute("SELECT body FROM answers").fetchone()[0]
    assert "t0k" not in stored


def test_a_saved_discovery_run_loads_its_news_with_no_request(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    folder = tmp_path / "20261118T191545Z"
    folder.mkdir()
    (folder / "report.json").write_text(json.dumps({
        "news.g1.p1": {"route": "/v1/news", "params": {"symbols": ["HDFCBANK", "ICICIBANK"]}},
        "alerts.market": {"route": "/v1/alerts", "params": {}}}), encoding="utf-8")
    row = {"id": "n1", "title": "HDFC Bank and ICICI Bank cut lending rates", "summary": "Both lenders cut rates.",
           "symbol": "HDFCBANK:ICICIBANK", "sentiment": "neutral", "source": "Mint",
           "link": "https://mint.example/banks-cut-rates", "date": "2026-11-18T10:00:00+00:00"}
    (folder / "news.g1.p1.json").write_text(json.dumps({"data": [row]}), encoding="utf-8")
    (folder / "alerts.market.json").write_text(json.dumps({"data": [{"id": "a"}]}), encoding="utf-8")
    monkeypatch.setattr(dc.DrishtiClient, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request")))
    conn = news_store.connect()
    try:
        out = drishti.load_saved(conn, folder)
        assert out["status"] == "LOADED" and out["reports"] == 1 and out["new"] == 1 and out["credits"] == 0
        assert drishti.load_saved(conn, folder)["new"] == 0              # idempotent
        [payload] = conn.execute("SELECT payload_json FROM news_items").fetchall()
        first = conn.execute("SELECT first_seen_at FROM news_observations").fetchone()[0]
    finally:
        conn.close()
    story = json.loads(payload[0])
    # T-3738: the provider's links are kept as evidence; the symbols are the resolver's answer (two companies: none)
    links = [e["symbol"] for e in story["symbol_evidence"] if e["where"] == "provider"]
    assert links == ["HDFCBANK", "ICICIBANK"] and story["symbols"] == [] and story["provider_sentiment"] == "neutral"
    assert datetime.fromisoformat(story["ingested_at"]) == drishti.received_at(folder)
    assert datetime.fromisoformat(first) == datetime(2026, 11, 18, 19, 15, 45, tzinfo=UTC)
