"""T-3749 (slice): the measured past effect of each kind of official filing (aiad.news.event_classes), from stored filings
and recorded closes (a fake market-data read), the session owner for the alignment, and a seeded placebo. Fixed numbers.
Filings and prices are SIMULATED; nothing reaches a network. Fails on the old code: no such module."""
from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from aiad.news import contracts, drishti_intel as di, event_classes as ec, sources, store
from aiad.news.contracts import dedup_key
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)

IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2] / "core"
UNIVERSE = ["HDFCBANK", "ICICIBANK", "INFY", "ITC", "SBIN", "TCS"]
NOW = datetime(2026, 11, 20, 10, 0, tzinfo=IST)          # Fri 20 Nov: the sessions of 16-19 Nov are closed


@pytest.fixture
def cal(monkeypatch):
    try:
        import shared.session  # noqa: F401
    except ImportError:
        monkeypatch.syspath_prepend(str(CORE))
        sys.modules.pop("shared", None)
    return di.SessionCalendar.load()


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.setattr(sources, "_universe", lambda: (list(sources.STATIC_KEYWORD_MAP), [], []))
    store._WINDOWS.clear()
    store._VISIBLE.clear()
    db = store.connect()
    template = contracts.NewsEvidence(
        dedup_key="0" * 32, source_id="nse-announcements", url="https://x.test/0", title="t", publisher="NSE",
        published_at=NOW.isoformat(), ingested_at=NOW.isoformat(), last_seen_at=NOW.isoformat(), region="IN",
        provenance={"feed_ids": ["nse-announcements"], "sources": ["NSE"], "display_sources": ["NSE"], "source_count": 1},
    ).model_dump(mode="json")

    def put(i, source_id, title, at):
        story = {**template, "dedup_key": dedup_key(f"https://x.test/{i}", title, source_id), "source_id": source_id,
                 "url": f"https://x.test/{i}", "title": title, "published_at": at.isoformat(), "ingested_at": at.isoformat(),
                 "last_seen_at": at.isoformat(), "symbols": []}
        with db:
            db.execute("INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
                       "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, 'IN', 1, 'LARGE', ?)",
                       (story["dedup_key"], at.isoformat(), at.isoformat(), at.isoformat(), json.dumps(story)))
    monday = datetime(2026, 11, 16, 11, 0, tzinfo=IST)
    put(1, "nse-announcements", "Infosys Limited: Bagging/Receiving of orders/contracts", monday)
    put(2, "nse-announcements", "ITC Limited: Financial Results", monday + timedelta(minutes=30))
    put(3, "bse-announcements", "Infosys Limited: Bagging/Receiving of orders/contracts", monday + timedelta(minutes=5))   # the owner's feed
    put(4, "nse-announcements", "SBI Mutual Fund: Declaration of NAV", monday)                                              # routine
    put(5, "nse-announcements", "Reliance Industries Limited: Financial Results", monday)                                   # not in this universe
    yield db
    db.close()
    store._WINDOWS.clear()
    store._VISIBLE.clear()


def closes() -> di.Closes:
    days = [date(2026, 11, d) for d in (13, 16, 17, 18, 19)]
    flat = {d: 100.0 for d in days}
    return {**{s: dict(flat) for s in UNIVERSE if s != "INFY"},
            "INFY": {days[0]: 100.0, days[1]: 110.0, days[2]: 110.0, days[3]: 110.0, days[4]: 110.0}}


def read_prices(symbols, start, end):
    return {s: c for s, c in closes().items() if s in symbols}, None


def test_each_kind_gets_its_filings_scored_against_the_universe_and_the_owners_feed_is_not_counted(conn, cal):
    body = ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=cal, read_prices=read_prices)
    assert body["status"] == "OK" and body["credits"] == 0 and body["uncalibrated"] is True
    assert body["filings"] == 3                           # INFY order, ITC results, Reliance results: not BSE's, not the NAV
    rows = {r["kind"]: r for r in body["by_kind"]}
    assert set(rows) == {"ORDER_WIN", "RESULTS"}
    order = rows["ORDER_WIN"]
    assert order["words"] == "Order win" and order["filings"] == 1
    assert order["next_1"]["n"] == 1 and order["next_1"]["mean"] == pytest.approx(0.10 - 0.10 / 6)
    assert order["next_1"]["verdict"] == "TOO_FEW"        # one scored filing: no verdict is given under 30
    assert rows["RESULTS"]["filings"] == 2 and rows["RESULTS"]["next_1"]["n"] == 1           # Reliance is outside the universe
    assert rows["RESULTS"]["next_1"]["mean"] == pytest.approx(0.0 - 0.10 / 6)
    assert body["label"].endswith("not a forecast") and "owner" not in json.dumps(body).lower()


def test_a_kind_with_enough_filings_says_how_it_sits_against_the_placebo():
    own = {"n": 40, "mean": 0.01, "median": 0.01, "up_share": 0.6}
    assert ec.verdict(own, {"n": 40, "mean": 0.0}) == "ABOVE_PLACEBO"
    assert ec.verdict({**own, "mean": -0.02}, {"n": 40, "mean": 0.0}) == "BELOW_PLACEBO"
    assert ec.verdict({**own, "mean": 0.001}, {"n": 40, "mean": 0.0}) == "NOT_DIFFERENT"      # inside the noise band
    assert ec.verdict(own, {"n": 0, "mean": None}) == "NO_PLACEBO"
    assert ec.verdict({**own, "n": 29}, {"n": 40, "mean": 0.0}) == "TOO_FEW"


def test_the_same_inputs_give_the_same_answer(conn, cal):
    first = ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=cal, read_prices=read_prices)
    assert ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=cal, read_prices=read_prices) == first


def test_a_missing_calendar_or_price_source_is_said_not_raised(conn, cal, monkeypatch):
    def no_calendar():
        raise di.CalendarUnavailable("the trading calendar (shared.session) is not available to the AI service")
    monkeypatch.setattr(di.SessionCalendar, "load", staticmethod(no_calendar))
    body = ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=None, read_prices=read_prices)
    assert body["status"] == "PARTIAL" and "trading calendar" in body["reasons"][0]
    assert body["filings"] == 3 and all(r["next_1"]["n"] == 0 for r in body["by_kind"])       # counted, not scored
    body = ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=cal,
                   read_prices=lambda *a: ({}, "market-data did not answer the recorded price reads"))
    assert "market-data did not answer" in body["reasons"][0] and all(r["next_1"]["n"] == 0 for r in body["by_kind"])


def test_news_on_a_name_today_lists_its_resolved_public_filings_with_the_kinds_measured_effect(conn, cal):
    effects = ec.view(conn, NOW, days=30, universe=UNIVERSE, calendar=cal, read_prices=read_prices)
    today = datetime(2026, 11, 16, 20, 0, tzinfo=IST)
    got = ec.today_for(conn, "infy", today, effects)
    assert [i["words"] for i in got["items"]] == ["Order win"]          # not BSE's twin of it, not another name's
    assert got["items"][0]["measured"]["n"] == 1 and got["items"][0]["measured"]["verdict"] == "TOO_FEW"
    assert ec.today_for(conn, "INFY", today + timedelta(days=2), effects)["items"] == []     # older than 24 hours
    assert ec.today_for(conn, "TCS", today)["items"] == []


def test_the_endpoint_needs_news_read_and_answers_the_view_and_a_names_filings(api, news_env):   # noqa: F811 (fixtures)
    client, tokens = api
    ec._MEMO.clear()
    assert client.get("/v1/news/event_classes").status_code == 401
    assert client.get("/v1/news/event_classes", headers=auth(tokens["search_only"])).status_code == 403
    assert client.get("/v1/news/event_classes?days=0", headers=auth(tokens["news_only"])).status_code == 422
    assert client.get("/v1/news/event_classes?symbol=a%20b", headers=auth(tokens["news_only"])).status_code == 422
    body = client.get("/v1/news/event_classes?days=30", headers=auth(tokens["news_only"])).json()
    assert body["store_status"] == "OK" and body["status"] == "EMPTY" and body["credits"] == 0 and body["by_kind"] == []
    named = client.get("/v1/news/event_classes?symbol=infy", headers=auth(tokens["news_only"])).json()
    assert named["symbol"] == "INFY" and named["items"] == [] and named["label"] == ec.LABEL
    ec._MEMO.clear()


def test_the_view_is_kept_for_ten_minutes_per_window(conn, cal, monkeypatch):
    calls = []
    real = ec.view
    monkeypatch.setattr(ec, "view", lambda *a, **k: calls.append(k["days"]) or real(*a, **k))
    ec._MEMO.clear()
    ec.cached_view(conn, NOW, days=30)
    ec.cached_view(conn, NOW, days=30)
    ec.cached_view(conn, NOW, days=7)
    assert calls == [30, 7]
    ec._MEMO.clear()
