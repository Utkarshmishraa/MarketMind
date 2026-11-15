"""T-3611 step 8 (market intelligence UI): the News page's read carries each story's marks (category, severity, the
official / reported mark, sentiment, classified or pending, its event and corrections), filters by them before the page
is cut, and two reads give the event view (articles grouped under the event, a correction a row of its own, published vs
first-seen) and an instrument's exposure links (DIRECT drivers, its sector's drivers INDIRECT). Each case failed before
step 8: a page item had no marks, the filters did not exist and neither read existed. Fixtures only; no network."""
from __future__ import annotations

from datetime import timedelta

import pytest

from aiad.news import exposure, job, marks, store
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)
from tests.test_t3609_news_history_official import FILING, NSE, T0, WIRE, _nse, _run, conn  # noqa: F401

REPORT = "Reliance Industries board meeting today approves fund raising plan"
OTHER = "Monsoon arrives over Kerala, weather office says"
FIX = ("Reliance Industries Limited", "https://nsearchives.nseindia.com/corporate/RELIANCE_2.pdf",
       "Corrigendum |SUBJECT: Corrigendum to Outcome of Board Meeting", "14-Nov-2026 22:00:00")


@pytest.fixture(autouse=True)
def _static_names(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(tmp_path / "no-universe.json"))


def _seed(c):
    item = lambda t, d, link: (f"<item><title>{t}</title><description>{d}</description><link>{link}</link>"   # noqa: E731
                               "<pubDate>Sat, 14 Nov 2026 15:50:00 GMT</pubDate></item>")
    feed = ("<rss><channel>" + item(REPORT, "Reliance board met.", "https://wire.test/ril")
            + item(OTHER, "", "https://wire.test/rain") + "</channel></rss>").encode()
    _run(c, {"direct-test": feed}, [WIRE], T0)
    _run(c, {"nse-announcements": _nse(FILING)}, [NSE], T0 + timedelta(minutes=10))
    return T0 + timedelta(minutes=20)


def _page(c, now, **kw):
    return {i["title"]: i for i in store.page(c, region="ALL", now=now, **kw)["items"]}


def test_every_story_on_the_page_carries_its_marks_and_unknown_is_never_neutral(conn):
    now = _seed(conn)
    items = _page(conn, now)
    filing = items["Reliance Industries Limited: Outcome of Board Meeting"]["marks"]
    wire = items[REPORT]["marks"]
    rain = items[OTHER]["marks"]
    assert filing["official"] is True and filing["credibility"] == "OFFICIAL" and filing["classified"] == "CLASSIFIED"
    assert filing["event_id"] == wire["event_id"] and filing["event_status"] == "CONFIRMED"
    assert wire["official"] is False and wire["credibility"] in ("REPORTED", "UNVERIFIED")
    assert filing["category"] != "UNKNOWN" and filing["severity"] in ("HIGH", "MEDIUM", "LOW")
    assert rain["event_id"] is None and rain["category"] == "UNKNOWN" and rain["sentiment"] != "NEUTRAL"


def test_the_filters_run_before_the_page_is_cut(conn):
    now = _seed(conn)
    assert set(_page(conn, now, official_only=True)) == {"Reliance Industries Limited: Outcome of Board Meeting"}
    category = _page(conn, now)[REPORT]["marks"]["category"]
    assert OTHER not in _page(conn, now, category=category) and REPORT in _page(conn, now, category=category)
    assert set(_page(conn, now, source="direct-test")) == {REPORT, OTHER}
    assert REPORT in _page(conn, now, sector="oil gas") and OTHER not in _page(conn, now, sector="oil gas")
    body = store.page(conn, region="ALL", now=now, official_only=True, limit=1)
    assert body["total"] == 1 and body["page"]["hasMore"] is False


def test_the_event_view_groups_its_articles_and_a_correction_is_a_row_of_its_own(conn):
    _seed(conn)
    _run(conn, {"nse-announcements": _nse(FILING, FIX)}, [NSE], T0 + timedelta(hours=1))
    now = T0 + timedelta(hours=1, minutes=5)
    event_id = _page(conn, now)[REPORT]["marks"]["event_id"]
    view = marks.event_view(conn, event_id, now)
    assert view["status"] == "CORRECTED"
    assert [a["role"] for a in view["articles"]] == ["PRIMARY", "REPORT", "CORRECTION"]
    assert all(a["first_seen_at"] and a["title"] for a in view["articles"])
    assert [a["official"] for a in view["articles"]] == [False, True, True]
    assert view["exposure"]["links"][0] == {**view["exposure"]["links"][0], "entity": "SYM:RELIANCE", "path": "DIRECT"}
    assert _page(conn, now)[REPORT]["marks"]["corrections"] == 1
    assert marks.event_view(conn, "ev_" + "0" * 24, now) is None


def test_an_instruments_exposure_is_direct_for_its_drivers_and_indirect_through_its_sector(conn):
    exposure.sync(conn, T0)
    ongc = marks.exposure_of(conn, "ongc", T0)
    direct = [x for x in ongc["links"] if x["path"] == "DIRECT"]
    assert ongc["symbol"] == "ONGC" and direct and direct[0]["driver"] == "COMMODITY:CRUDE_OIL"
    assert all(x["calibration"] == "UNCALIBRATED" for x in ongc["links"])
    for x in ongc["links"]:
        if x["via"].startswith("SECTOR:"):
            assert x["path"] == "INDIRECT" and x["sign"] == "UNKNOWN"   # the sector's sign is not the company's
    assert marks.exposure_of(conn, "NOSUCH", T0)["links"] == []


def test_the_api_serves_the_marks_the_event_and_the_exposure_with_the_news_read_grant(api, news_env):
    client, tokens = api
    assert job.run_once(fetch=news_env["fetch"])["status"] == "OK"
    head = auth(tokens["news_only"])
    page = client.get("/v1/news", params={"region": "ALL"}, headers=head).json()
    assert page["items"] and all("marks" in i and i["marks"]["classified"] in ("CLASSIFIED", "PENDING") for i in page["items"])
    assert client.get("/v1/news", params={"region": "ALL", "official_only": "true"}, headers=head).json()["items"] == []
    with_event = next((i["marks"]["event_id"] for i in page["items"] if i["marks"]["event_id"]), None)
    if with_event:
        body = client.get(f"/v1/news/events/{with_event}", headers=head).json()
        assert body["store_status"] == "OK" and body["status"] in ("DEVELOPING", "CONFIRMED") and body["articles"]
    assert client.get("/v1/news/events/ev_" + "0" * 24, headers=head).status_code == 404
    assert client.get("/v1/news/events/not-an-id", headers=head).status_code == 404
    ongc = client.get("/v1/news/exposure", params={"symbol": "ONGC"}, headers=head).json()
    assert ongc["store_status"] == "OK" and ongc["symbol"] == "ONGC"
    assert client.get("/v1/news/exposure", params={"symbol": "ON GC;"}, headers=head).status_code == 422
    assert client.get("/v1/news/exposure", params={"symbol": "ONGC"}, headers=auth(tokens["search_only"])).status_code == 403
