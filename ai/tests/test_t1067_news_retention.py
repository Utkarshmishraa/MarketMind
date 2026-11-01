"""T-1067 news as evidence, not an archive: the AI news store keeps 90 days of headlines (AIAD_NEWS_RETENTION_DAYS, the
store's existing setting) and a named company's results and corporate actions past that window; every prune is
counted (rows before and after, removed, events kept) and stored, never silent. Old code: a 30-day window, every old
story pruned (company events too) and only the removed count returned. SIMULATED stories, fixed clock."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import contracts, retention, store

NOW = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)


def story(key: str, title: str, symbols: list[str], seen: datetime) -> tuple:
    stamp = seen.isoformat()
    payload = {"dedup_key": key, "title": title, "summary": "", "symbols": symbols, "source_id": "sim",
               "ingested_at": stamp, "last_seen_at": stamp}
    return (key, stamp, stamp, stamp, "IN", 1, "LARGE", json.dumps(payload))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.delenv("AIAD_NEWS_RETENTION_DAYS", raising=False)
    c = store.connect()
    old, recent = NOW - timedelta(days=120), NOW - timedelta(days=60)
    rows = [story("a" * 32, "Infosys Q2 results: net profit up 8%", ["INFY"], old),
            story("b" * 32, "TCS declares dividend, record date set", ["TCS"], old),
            story("c" * 32, "Markets end flat on global cues", [], old),                 # market-wide: pruned
            story("d" * 32, "Analyst sees Infosys in a range", ["INFY"], old),          # no event words: pruned
            story("e" * 32, "Rupee steadies against the dollar", [], recent)]           # inside 90 days: kept
    with c:
        c.executemany("INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count,"
                      " market_cap_bucket, payload_json) VALUES (?,?,?,?,?,?,?,?)", rows)
    yield c
    c.close()


def test_the_window_is_90_days_by_default_through_the_existing_setting(monkeypatch):
    monkeypatch.delenv("AIAD_NEWS_RETENTION_DAYS", raising=False)
    assert contracts.RETENTION_DAYS_DEFAULT == 90 and store.retention_days() == 90
    monkeypatch.setenv("AIAD_NEWS_RETENTION_DAYS", "45")
    assert store.retention_days() == 45


def test_prune_keeps_recent_headlines_and_company_events_and_reports_the_counts(conn):
    out = store.prune(conn, NOW)
    kept = {r[0][0] for r in conn.execute("SELECT dedup_key FROM news_items")}
    assert kept == {"a", "b", "e"}
    assert out == {"window_days": 90, "rows_before": 5, "rows_after": 3, "pruned": 2, "kept_company_events": 2}
    row = conn.execute("SELECT window_days, rows_before, rows_after, pruned, kept_company_events FROM news_retention_runs").fetchone()
    assert tuple(row) == (90, 5, 3, 2, 2)                                         # stored, not silent


@pytest.mark.parametrize(("title", "symbols", "kind"), [
    ("Infosys Q2 results: net profit up 8%", ["INFY"], retention.RESULTS),
    ("HDFC Bank quarterly earnings beat estimates", ["HDFCBANK"], retention.RESULTS),
    ("TCS declares dividend, record date set", ["TCS"], retention.CORPORATE_ACTION),
    ("Wipro board meeting to consider buyback", ["WIPRO"], retention.CORPORATE_ACTION),
    ("Tata Motors demerger effective today", ["TATAMOTORS"], retention.CORPORATE_ACTION),
    ("Nifty earnings season begins", [], None),                                  # no company named
    ("Opinion split on the rate path", ["INFY"], None),                         # 'split' alone is not an action
    ("Infosys shares in a range", ["INFY"], None),
])
def test_a_company_event_is_results_or_a_corporate_action_of_a_named_company(title, symbols, kind):
    assert retention.company_event({"title": title, "symbols": symbols}) == kind
