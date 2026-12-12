"""T-4118: Drishti news as a source of the one news writer, next to the scraped feeds. A fake Drishti through the real
guarded client (httpx.MockTransport, no network, 0 credits) and fake feeds.

Off by default; one item linked to each company a multi-company story names; the provider's sentiment as given; our
first-seen time; one stored story when a site feed and Drishti carry the same article; 20 symbols a request, the `to`
date the day after; every group's check recorded; the cadence.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from aiad.news import drishti, job, official, sources, store, universe
from aiad.providers.drishti import client as dc

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=UTC)   # 15:30 IST, 19 Nov 2026
FEEDS = [{"id": "et-markets", "name": "Economic Times Markets", "url": "https://example.invalid/et", "region": "IN"}]
LINK = "https://economictimes.example/markets/banks-q2-asset-quality"
HEADLINE = "HDFC Bank and ICICI Bank report better asset quality in the September quarter"


def rss(title: str, link: str, at: datetime) -> bytes:
    item = (f"<item><title>{title}</title><link>{link}</link><description>{title}, the lenders said on Monday.</description>"
            f"<pubDate>{format_datetime(at)}</pubDate></item>")
    return f'<?xml version="1.0"?><rss><channel>{item}</channel></rss>'.encode()


def news_row(**over) -> dict:
    row = {"id": "n1", "title": HEADLINE, "specific_title": HEADLINE, "summary": "Gross bad loans fell for both banks.",
           "long_summary": "<p>x</p>", "company": "HDFC Bank:ICICI Bank:Suryoday", "symbol": "HDFCBANK:ICICIBANK:N/A:SURYODAY",
           "scrip_code": "500180:532174:None", "sector": "Bank", "sentiment": "positive", "source": "Economic Times",
           "article_type": "Equity", "link": LINK + "?utm_source=drishti", "date": "2026-11-18T18:03:15+00:00"}
    return {**row, **over}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    for name in ("AIAD_NEWS_DRISHTI", "AIAD_NEWS_DRISHTI_EVERY_DAYS", "AIAD_NEWS_DRISHTI_PAGES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(drishti, "_market_day", lambda day: day.weekday() < 5)   # the session calendar is core's; this folder tests alone
    monkeypatch.setattr(sources, "build_sources", lambda: list(FEEDS))
    monkeypatch.setattr(official, "enabled", lambda: [])
    monkeypatch.setattr(job, "_rotation", job.collector.Rotation(active=1))
    monkeypatch.setattr(universe, "stock_symbols", lambda: ["HDFCBANK", "ICICIBANK", "INFY"])
    state = {"seen": [], "rows": [news_row()], "balance": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["seen"].append(request)
        if request.url.path == dc.USAGE:
            return httpx.Response(200, json={"data": {"balance": state["balance"]}})
        if request.url.path == "/v1/account/ledger":
            return httpx.Response(200, json={"data": []})
        asked = set(request.url.params.get_list("symbols"))
        rows = [r for r in state["rows"] if asked & set(r["symbol"].split(":"))]
        return httpx.Response(200, json={"data": rows, "has_next": False})

    def make_client():
        budget = dc.Budget(run_credits=float(drishti.run_credits()), daily_credits=300, reserve_floor=700,
                           ticket="T-4118")
        http = httpx.Client(base_url=dc.BASE, transport=httpx.MockTransport(handler))
        return dc.DrishtiClient(budget, http=http, db=tmp_path / "drishti.sqlite3", clock=lambda: NOW)

    monkeypatch.setattr(drishti, "_client", make_client)
    state["feed"] = {"et-markets": rss("RBI keeps repo rate unchanged in policy review", "https://et.example/rbi",
                                       NOW - timedelta(hours=1))}
    state["fetch"] = lambda source, _timeout: state["feed"][source["id"]]
    return state


def news_calls(state) -> list[httpx.Request]:
    return [r for r in state["seen"] if r.url.path == drishti.ROUTE]


def stored() -> list[dict]:
    conn = store.connect()
    try:
        return [json.loads(r[0]) for r in conn.execute("SELECT payload_json FROM news_items").fetchall()]
    finally:
        conn.close()


def linked(story: dict) -> set[str]:
    """The companies the provider linked a stored story to (its evidence rows, what the Drishti view reads)."""
    return {e["symbol"] for e in story["symbol_evidence"] if e["where"] == "provider"}


def test_the_switch_is_off_by_default_and_nothing_is_asked(env, monkeypatch):
    monkeypatch.setattr(drishti, "_client", lambda: pytest.fail("no Drishti client may be made while the switch is off"))
    assert drishti.enabled() is False
    out = job.run_once(fetch=env["fetch"], now=NOW)
    assert out["status"] == "OK" and out["drishti"] == {"status": "OFF", "checks": 0, "items": 0}
    assert env["seen"] == [] and [s["source_id"] for s in stored()] == ["et-markets"]


def test_a_multi_company_story_is_one_item_linked_to_each_company_with_the_provider_sentiment(env, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    out = job.run_once(fetch=env["fetch"], now=NOW)
    assert out["drishti"] == {"status": "RAN", "checks": 1, "items": 1}
    [story] = [s for s in stored() if s["source_id"] == drishti.SOURCE_ID]
    assert linked(story) == {"HDFCBANK", "ICICIBANK"}               # each company of our universe it names
    assert story["mentions"] == ["SURYODAY"]                        # named, outside the universe ("N/A" dropped)
    # T-3738: the links are evidence; the story's symbols are the resolver's answer (two companies: about neither alone)
    assert story["symbols"] == [] and story["entity"]["status"] == "MULTIPLE"
    assert story["provider_sentiment"] == "positive"                # as the provider gave it
    assert story["published_at"] == "2026-11-18T18:03:15+00:00"     # Drishti's publish time
    assert story["ingested_at"] == NOW.isoformat()                  # our first-seen time
    conn = store.connect()
    try:
        [served] = [i for i in store.page(conn, now=NOW, window_hours=72)["items"] if i["title"] == HEADLINE]
        assert served["symbols"] == []                              # T-3738: a link is never a chip on a read
        assert served["mentions"] == ["HDFCBANK", "ICICIBANK"]      # the read keeps the provider's links, as mentions
        first = conn.execute("SELECT first_seen_at FROM news_observations WHERE source_id = ?",
                             (drishti.SOURCE_ID,)).fetchone()[0]
    finally:
        conn.close()
    assert datetime.fromisoformat(first) == NOW


def test_the_same_story_from_a_site_feed_and_drishti_is_stored_once(env, monkeypatch):
    env["feed"]["et-markets"] = rss(HEADLINE, LINK, NOW - timedelta(hours=10))
    job.run_once(fetch=env["fetch"], now=NOW - timedelta(hours=1))          # the feed first, Drishti off
    [before] = stored()
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    out = job.run_once(fetch=env["fetch"], now=NOW)                         # then Drishti with the same article
    assert out["drishti"]["items"] == 1 and out["new"] == 0
    [after] = stored()
    assert after["dedup_key"] == before["dedup_key"] and after["ingested_at"] == before["ingested_at"]
    assert set(after["provenance"]["feed_ids"]) == {"et-markets", drishti.SOURCE_ID}
    assert linked(after) == {"HDFCBANK", "ICICIBANK"} and after["provider_sentiment"] == "positive"
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "0")
    job.run_once(fetch=env["fetch"], now=NOW + timedelta(minutes=15))       # the feed again: the links stay
    [again] = stored()
    assert linked(again) == {"HDFCBANK", "ICICIBANK"} and again["provider_sentiment"] == "positive"
    assert again["symbols"] == []                                           # T-3738: the links never become symbols


def test_groups_of_20_one_page_each_and_the_to_date_is_the_day_after(env, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    symbols = [f"S{i:02d}" for i in range(45)] + ["HDFCBANK"]
    conn = store.connect()
    try:
        out = drishti.run_if_due(conn, NOW, symbols=symbols)
    finally:
        conn.close()
    calls = news_calls(env)
    assert [len(r.url.params.get_list("symbols")) for r in calls] == [20, 20, 6]
    assert {r.url.params["to"] for r in calls} == {"2026-11-20"}        # 19 Nov IST wanted: the day after is sent
    assert {r.url.params["from"] for r in calls} == {"2026-11-16"}      # the 3-day cadence
    assert {r.url.params["page"] for r in calls} == {"1"} and {r.url.params["limit"] for r in calls} == {"50"}
    assert [c["status"] for c in out["checks"]] == ["NO_NEWS", "NO_NEWS", "CHECKED"]
    assert out["credits"]["estimated"] == 3.0                           # 1 credit per page (upper bound)
    assert [r.url.path for r in env["seen"]][0] == dc.USAGE             # the live balance is read first


def test_every_check_is_recorded_and_refused_groups_say_not_checked(env, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    env["balance"] = 700.0                                              # at the reserve: nothing may be spent
    conn = store.connect()
    try:
        out = drishti.run_if_due(conn, NOW)
        rows = conn.execute("SELECT status, note FROM news_drishti_checks").fetchall()
    finally:
        conn.close()
    assert news_calls(env) == [] and [c["status"] for c in out["checks"]] == ["NOT_CHECKED"]
    assert rows[0][0] == "NOT_CHECKED" and "below the reserve of 700" in rows[0][1]


def test_the_cadence_waits_three_days(env, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    conn = store.connect()
    try:
        assert drishti.run_if_due(conn, NOW)["status"] == "RAN"
        assert drishti.run_if_due(conn, NOW + timedelta(days=2, hours=8))["status"] == "NOT_DUE"   # 21 Nov 23:30 IST: 2 IST days later
        assert drishti.run_if_due(conn, NOW + timedelta(days=4))["status"] == "RAN"   # Monday 23 Nov (22 Nov is a Sunday)
    finally:
        conn.close()
    assert len(news_calls(env)) == 2


def test_a_daily_run_waits_for_the_morning_before_the_session(env, monkeypatch):
    """Owner 12 Dec 2026: once a day at 07:30 IST, so the news is current when the session opens at 09:15."""
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    monkeypatch.setenv("AIAD_NEWS_DRISHTI_EVERY_DAYS", "1")
    conn = store.connect()
    try:
        assert drishti.run_if_due(conn, NOW)["status"] == "RAN"                                  # 15:30 IST, 19 Nov
        assert drishti.run_if_due(conn, NOW + timedelta(hours=8))["status"] == "NOT_DUE"          # 23:30 IST, same evening
        assert drishti.run_if_due(conn, NOW + timedelta(hours=15))["status"] == "NOT_DUE"         # 06:30 IST, 20 Nov: not yet
        assert drishti.run_if_due(conn, NOW + timedelta(hours=16, minutes=30))["status"] == "RAN"  # 08:00 IST, 20 Nov
        assert drishti.run_if_due(conn, NOW + timedelta(hours=17))["status"] == "NOT_DUE"         # once that morning
    finally:
        conn.close()
    assert len(news_calls(env)) == 2


def test_a_daily_run_skips_weekends_and_asks_monday_for_the_days_since(env, monkeypatch):
    """Owner 12 Dec 2026: fetch only on market days; Monday's window starts at Friday's run."""
    monkeypatch.setenv("AIAD_NEWS_DRISHTI", "1")
    monkeypatch.setenv("AIAD_NEWS_DRISHTI_EVERY_DAYS", "1")
    friday = datetime(2026, 12, 11, 3, 0, tzinfo=UTC)   # 08:30 IST Friday 11 Dec
    conn = store.connect()
    try:
        assert drishti.run_if_due(conn, friday)["status"] == "RAN"
        assert drishti.run_if_due(conn, friday + timedelta(days=1, hours=1))["status"] == "NOT_DUE"   # Saturday 09:30
        assert drishti.run_if_due(conn, friday + timedelta(days=2, hours=1))["status"] == "NOT_DUE"   # Sunday 09:30
        assert drishti.run_if_due(conn, friday + timedelta(days=3, hours=1))["status"] == "RAN"       # Monday 09:30
    finally:
        conn.close()
    monday = [r for r in news_calls(env)][-1]
    assert monday.url.params["from"] == "2026-12-11"
