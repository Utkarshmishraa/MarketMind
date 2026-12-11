"""The rule reader of order and results filings and the stored-facts routes: unknown stays null. No network."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import extract as ex
from aiad.news import store
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)

NOW = datetime(2026, 11, 16, 13, 0, tzinfo=UTC)
ORDER = ("Bharat Electronics Limited (BEL) has received orders worth Rs. 569 crore from the Ministry of Defence for "
         "radar upgrades, to be executed over 18 months. With these orders, the order book stands strong.")
TITLE = "Bagging/Receiving of orders/contracts"
RESULTS = ("Statement of audited consolidated financial results for the quarter ended 30 September 2026 "
           "(Rs. in crore). Revenue from operations 5,764.11. EBITDA 1,712.40. Net profit 1,286.32. "
           "Earnings per share: Basic 1.76 Diluted 1.75.")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setenv("AIAD_NEWS_EXTRACT_DAILY_CAP", "40")
    c = store.connect()
    yield c
    c.close()


def test_rule_reader_order_facts_and_unknown_stays_null():
    out = ex.rule_extract(ORDER, TITLE)
    o = out.order
    assert out.kind == "ORDER" and (o.order_value, o.currency, o.unit) == (569.0, "INR", "CRORE")
    assert o.status == "CONFIRMED_AWARD" and o.customer == "Ministry of Defence" and o.duration_months == 18
    assert o.segment is None                                  # the text names no segment: null, never guessed
    loi = ex.rule_extract("The company has received a Letter of Intent for USD 12.5 million from Acme Corp.", "Update")
    assert (loi.order.status, loi.order.currency, loi.order.unit) == ("LOI", "USD", "MILLION")
    l1 = ex.rule_extract("The company emerged as L1 bidder in a tender of Rs 1,250 crore from NHAI.", "Order")
    assert l1.order.status == "PROVISIONAL" and l1.order.order_value == 1250.0
    res = ex.rule_extract(RESULTS, "Financial Results")
    r = res.results
    assert res.kind == "RESULTS" and (r.basis, r.period_type, r.unit) == ("CONSOLIDATED", "Q", "CRORE")
    assert (r.revenue, r.ebitda, r.pat, r.eps_diluted) == (5764.11, 1712.40, 1286.32, 1.75)   # diluted, not basic 1.76
    assert r.period_end == "2026-09-30"
    assert ex.rule_extract(RESULTS.replace("for the quarter ended 30 September 2026", "for the quarter"),
                           "Financial Results").results.period_end is None   # not stated: null


def _filing(conn, title, summary, symbols, source_id="nse-announcements", at=None):
    at = (at or datetime.now(UTC)).isoformat()
    key = ex.hashlib.sha256(f"{title}|{summary}".encode()).hexdigest()[:32]
    payload = {"schema_version": "aiad.news.v1", "dedup_key": key, "source_id": source_id,
               "url": f"https://nsearchives.nseindia.com/corporate/{key}.pdf", "title": title, "publisher": "NSE",
               "published_at": at, "ingested_at": at, "last_seen_at": at, "region": "IN", "symbols": symbols,
               "summary": summary, "topic": "ORDER_WIN"}
    with conn:
        conn.execute("INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
                     "market_cap_bucket, payload_json) VALUES (?,?,?,?,?,?,?,?)",
                     (key, at, at, at, "IN", 1, "LARGE", json.dumps(payload)))


def test_filings_for_a_symbol_and_the_routes(api, conn):  # noqa: F811
    _filing(conn, "Reliance Industries Limited", "Reliance Industries Limited |SUBJECT: Bagging of orders", ["RELIANCE"])
    _filing(conn, "Reliance Industries Limited", "an old one |SUBJECT: x", ["RELIANCE"],
            at=datetime.now(UTC) - timedelta(days=90))
    _filing(conn, "Reliance Industries shares rise", "a publisher story", ["RELIANCE"], source_id="et-markets")
    out = ex.filings_for(conn, "reliance", days=30)
    assert [i["source_id"] for i in out["items"]] == ["nse-announcements"] and out["items"][0]["url"].endswith(".pdf")
    client, tokens = api
    body = client.get("/v1/news/filings", params={"symbol": "RELIANCE"}, headers=auth(tokens["news_only"])).json()
    assert body["status"] == "OK" and len(body["items"]) == 1
    assert client.post("/v1/news/extract", json={"text": ORDER}, headers=auth(tokens["news_only"])).status_code == 403
    monkey_runner = client.post("/v1/news/extract", json={"text": ORDER, "title": TITLE, "symbol": "BEL", "kind": "BUY"},
                                headers=auth(tokens["all"]))
    assert monkey_runner.status_code == 422                     # an unknown kind is refused by the request schema


def test_a_names_stored_facts_are_served_to_the_news_read_grant(api, conn):  # noqa: F811
    """T-4050 (News › Insights said "Extracted filings: not available" for every name since 16 Nov 2026): the route
    cleanup of that day deleted GET /v1/news/extractions as a retired web-app route while core's mood service
    (ideas/mood/service.py) still asked for it, so each read was a 404 and every name read as not available."""
    ex.extract_document(conn, text=ORDER, title=TITLE, url="https://nsearchives.test/bel.pdf", symbol="BEL",
                        now=NOW)
    ex.extract_document(conn, text=RESULTS, title="Financial Results", symbol="NTPC", now=NOW)
    client, tokens = api
    since = (NOW - timedelta(days=7)).date().isoformat()
    answer = client.get("/v1/news/extractions", params={"symbol": "BEL", "since": since, "limit": 10},
                        headers=auth(tokens["news_only"]))
    assert answer.status_code == 200                              # old: 404
    body = answer.json()
    assert body["status"] == "OK" and [i["symbol"] for i in body["items"]] == ["BEL"]
    assert body["items"][0]["record"]["order"]["order_value"] == 569.0 and body["items"][0]["label"] == "RULES"
    later = (NOW + timedelta(days=1)).date().isoformat()
    assert client.get("/v1/news/extractions", params={"symbol": "BEL", "since": later},
                      headers=auth(tokens["news_only"])).json()["items"] == []
    assert client.get("/v1/news/extractions", params={"symbol": "BEL"}, headers=auth(tokens["search_only"])).status_code == 403


def test_a_filing_is_read_by_the_rules_and_stored_once(conn):
    first = ex.extract_document(conn, text=ORDER, title=TITLE, symbol="bel", now=NOW)
    assert first["method"] == "RULE" and first["label"] == "RULES" and first["state"] == "ACCEPTED"
    assert first["symbol"] == "BEL"
    assert ex.extract_document(conn, text=ORDER, title=TITLE, now=NOW)["extraction_id"] == first["extraction_id"]
