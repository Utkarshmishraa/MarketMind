"""T-3611 (market intelligence step 2): the source registry carries every field (classification, attribution,
retention, redistribution, polling, last attempt / success, error history); the Fed, ECB and EIA feeds are read; PIB,
MoSPI and GDELT stay held and are never fetched; GDELT's reader keeps metadata and link only (tone unknown != neutral);
a scheduled release's own announcement is recorded once with its actual time and served to core. Fixtures only."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import collector, health, job, official, releases, sources, store
from aiad.news.source_list import CLASSIFICATIONS, OFFICIAL_SOURCES
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)

T0 = datetime(2026, 12, 9, 19, 5, tzinfo=UTC)   # 00:35 IST 10 Dec, just after an FOMC statement
BY_ID = {s["id"]: s for s in OFFICIAL_SOURCES}
FED, ECB, EIA, GDELT = BY_ID["fed-press-all"], BY_ID["ecb-press"], BY_ID["eia-press"], BY_ID["gdelt-doc"]


def _rss(*items: tuple[str, str, str]) -> bytes:
    body = "".join(f"<item><title>{t}</title><link><![CDATA[{link}]]></link><pubDate>{p}</pubDate></item>"
                   for t, link, p in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


FOMC = ("Federal Reserve issues FOMC statement", "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm",
        "Wed, 09 Dec 2026 19:00:00 GMT")
OTHER = ("Agencies extend comment period", "https://www.federalreserve.gov/newsevents/pressreleases/bcreg20261113a.htm",
         "Fri, 13 Nov 2026 21:15:00 GMT")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    c = store.connect()
    yield c
    c.close()


def test_every_registry_source_has_the_registry_fields():
    for s in OFFICIAL_SOURCES:
        assert s["classification"] in CLASSIFICATIONS and s["licence"]["attribution"]
        assert s["retention"]["days"] > 0 and s["redistribution"].startswith("NONE") and s["max_items"] > 0


def test_enabled_versus_held_after_the_one_confirming_read():
    on = {s["id"] for s in official.enabled()}
    assert {"fed-press-all", "ecb-press", "eia-press"} <= on
    assert not on & {"pib-press", "mospi-press", "gdelt-doc"}   # Hindi / no dates, script-only page, HTTP 429
    assert (BY_ID["pib-press"]["state"], BY_ID["mospi-press"]["state"], GDELT["state"]) == ("VERIFIED", "DISCOVERED", "DISCOVERED")
    assert {s["id"] for s in official.due({}, T0)} == on   # a held source is never fetched
    assert GDELT["classification"] == "AGGREGATOR" and not official.is_official("gdelt-doc")


def test_t4067_bse_is_its_official_rss_link_read_on_the_owners_decision_of_19_nov():
    # BSE's own RSS page (https://www.bseindia.com/rss-feed, read 19 Nov 2026) links the feed; its Terms of Use forbid
    # automated collection without written consent. Held in LICENSING_REVIEW until the owner decided, the evening of
    # 19 Nov 2026: read it as a personal feed reader (owner-only, metadata and link only), so ENABLED on that decision
    # (the registry entry and test_t4067_bse_announcements keep its terms)
    bse = BY_ID["bse-announcements"]
    assert bse["url"] == "https://www.bseindia.com/data/xml/announcements.aspx"
    assert bse["verified"]["index"] == "https://www.bseindia.com/rss-feed"
    assert bse["state"] == "ENABLED" and bse["licence"]["status"] == "OWNER_DECISION"
    assert bse["owner_decision"]["date"] == "2026-11-19"
    assert "bse-announcements" in {s["id"] for s in official.due({}, T0)}


def test_fed_items_have_exact_times_and_the_fomc_statement_names_its_release():
    items = official.parse_feed(FED, _rss(FOMC, OTHER), [])
    assert [i["release"] for i in items] == ["US_FOMC", None]
    assert items[0]["publishedAt"] == "2026-12-09T19:00:00+00:00" and items[0]["timePrecision"] == "EXACT"
    assert items[0]["description"] == "No summary provided by source." and items[0]["region"] == "US"


def test_ecb_offset_time_and_eia_relative_links():
    ecb = official.parse_feed(ECB, _rss(("Monetary policy decisions", "https://www.ecb.europa.eu/press/pr/x.en.html",
                                         "Thu, 17 Dec 2026 14:15:00 +0100")), [])
    assert (ecb[0]["publishedAt"], ecb[0]["release"]) == ("2026-12-17T13:15:00+00:00", "EU_ECB_POLICY")
    eia = official.parse_feed(EIA, _rss(("EIA raises storage forecast", "/pressroom/releases/press594.php",
                                         "Tue, 10 Nov 2026 12:00:00 EST")), [])
    assert eia[0]["link"] == "https://www.eia.gov/pressroom/releases/press594.php"
    assert eia[0]["publishedAt"] == "2026-11-10T17:00:00+00:00"


def test_gdelt_keeps_metadata_and_link_and_tone_is_unknown_when_absent():
    body = json.dumps({"articles": [
        {"url": "https://news.example.in/rbi-holds", "title": "RBI holds rates", "seendate": "20261204T050000Z",
         "domain": "news.example.in", "language": "English", "sourcecountry": "India"},
        {"url": "https://wire.example.com/a", "title": "Markets rally", "seendate": "bad", "domain": "wire.example.com",
         "tone": -2.5, "themes": ["ECON_STOCKMARKET"]},
        {"title": "no link"}]}).encode()
    dropped: dict = {}
    items = official.reader_for(GDELT)(GDELT, body, [], dropped)
    assert [i["publisher"] for i in items] == ["news.example.in", "wire.example.com"] and dropped == {"no_link": 1}
    assert items[0]["official"] is False and items[0]["timePrecision"] == "SEEN"
    assert items[0]["publishedAt"] == "2026-12-04T05:00:00+00:00" and items[0]["description"] == "No summary provided by source."
    assert (items[0]["tone"], items[0]["themes"]) == (None, None)   # unknown, never neutral 0
    assert (items[1]["tone"], items[1]["themes"], items[1]["timePrecision"]) == (-2.5, ["ECON_STOCKMARKET"], "MISSING")
    with pytest.raises(ValueError):
        official.parse_gdelt(GDELT, b"<html>Too Many Requests</html>", [])


def test_health_rows_carry_the_registry_fields_and_the_error_history(conn):
    for minute in range(3):
        health.record(conn, [{"source_id": "ecb-press", "name": ECB["name"], "ok": False, "error": f"HTTP 50{minute}"}],
                      T0 + timedelta(minutes=minute))
    health.record(conn, [{"source_id": "fed-press-all", "name": FED["name"], "ok": True, "fetched": 2}], T0)
    rows = {r["source_id"]: r for r in health.view(conn, T0 + timedelta(minutes=5))}
    ecb, fed = rows["ecb-press"], rows["fed-press-all"]
    assert [e["error"] for e in ecb["error_history"]] == ["HTTP 502", "HTTP 501", "HTTP 500"] and ecb["health"] == "FAILING"
    assert (fed["classification"], fed["polling_seconds"], fed["retention_days"]) == ("OFFICIAL", 1800, 90)
    assert fed["last_fetch_at"] and fed["last_ok_at"] and fed["redistribution"].startswith("NONE")
    assert fed["attribution"].startswith("Source: Board of Governors")
    assert rows["gdelt-doc"]["health"] == "DISCOVERED" and rows["gdelt-doc"]["tier"] == "AGGREGATOR"
    assert rows["et-markets"]["classification"] == "SECONDARY"
    for minute in range(health.ERROR_HISTORY + 5):
        health.record(conn, [{"source_id": "ecb-press", "name": "x", "ok": False, "error": "e"}], T0 + timedelta(hours=1, minutes=minute))
    assert conn.execute("SELECT COUNT(*) FROM news_source_errors WHERE source_id = 'ecb-press'").fetchone()[0] == health.ERROR_HISTORY


def test_one_feed_down_never_stops_the_others(conn):
    def fetch(source, _timeout):
        if source["id"] == "ecb-press":
            raise OSError("HTTP Error 503")
        return _rss(FOMC)
    got = collector.collect([FED, ECB], fetch=fetch, workers=2, timeout=2)
    assert [r["sourceId"] for r in got["reports"]] == ["fed-press-all"]
    assert {s["source_id"]: s["ok"] for s in got["stats"]} == {"fed-press-all": True, "ecb-press": False}


def test_a_release_sighting_keeps_its_first_sight(conn):
    items = official.parse_feed(FED, _rss(FOMC, OTHER), [])
    assert releases.record(conn, items, T0) == 1
    assert releases.record(conn, items, T0 + timedelta(hours=1)) == 0   # a re-fetch never moves it
    [row] = releases.since(conn, T0 - timedelta(days=1))
    assert (row["release"], row["published_at"], row["first_seen_at"]) == ("US_FOMC", "2026-12-09T19:00:00+00:00", T0.isoformat())
    assert releases.since(conn, T0 + timedelta(minutes=1)) == []


def test_the_job_records_release_sightings(conn, monkeypatch):
    monkeypatch.setattr(sources, "build_sources", lambda: [])
    monkeypatch.setattr(job.universe, "refresh", lambda now: {})
    monkeypatch.setattr(job, "_index_into_knowledge", lambda c: (0, None))
    monkeypatch.setattr(official, "enabled", lambda: [FED])
    result = job.run_once(fetch=lambda s, t: _rss(FOMC), now=T0, holder="test")
    assert result["history"]["releases"] == 1


def test_the_releases_read_is_served_with_the_news_read_grant(api, news_env):
    client, tokens = api
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    body = client.get("/v1/news/releases", params={"since": since}, headers=auth(tokens["news_only"])).json()
    assert body["status"] == "OK" and body["items"] == []
    assert client.get("/v1/news/releases", params={"since": "soon"}, headers=auth(tokens["news_only"])).status_code == 422
    assert client.get("/v1/news/releases", params={"since": since}, headers=auth(tokens["search_only"])).status_code == 403
