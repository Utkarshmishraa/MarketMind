"""T-4117: a saved discovery run's news loads into the news store with no request. A fake run folder: no real data."""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path


from aiad.news import drishti, store as news_store
from aiad.providers.drishti import client as dc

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
