"""T-3738 (committee N-1): one symbol rule. Before, two rules decided which company a story is about: the tagger
(collector.story_tags / tag_story, which fed every chip on News, Home and Holdings) and the resolver
(aiad.news.entities.resolve, used only for the history labels). They disagreed: "Stocks to watch today" with an Infosys
lede was RESOLVED INFY in the history and untagged on screen, and an exchange filing ("Infosys Limited: ... mentions
TCS") was resolved from its company part in the history but tagged from its whole title on screen (two companies:
untagged). Now the tags ARE the resolver's answer, and a read serves that answer as the story's ``entity`` so a story
with no main stock says why in words. Fixtures only (SIMULATED headlines in the shapes the feeds give). No network."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import collector, contracts, entities, health, job, official, sources, store
from tests.test_news_contract_and_job import api, auth, news_env  # noqa: F401 (fixtures)

NAMES = sources.STATIC_KEYWORD_MAP + [("pnb", "PNB"), ("punjab national bank", "PNB"), ("federal bank", "FEDERALBNK"),
                                      ("hindustan aeronautics", "HAL"), ("bharat electronics", "BEL"),
                                      ("bharat dynamics", "BDL")]
PNB_HEAD = "PNB among 4 stocks to buy as bank shares rally"
PNB_LEDE = "Analysts also like Federal Bank and Kotak Bank after their results."
DEFENSE = "3 Defense Stocks to Watch After India's 2.12 Trillion Rupee Military Upgrade"
DEFENSE_LEDE = "Hindustan Aeronautics, Bharat Electronics and Bharat Dynamics could gain from the orders."
CASES = [(PNB_HEAD, PNB_LEDE), (DEFENSE, DEFENSE_LEDE), ("Stocks to watch today", "Infosys signed a deal."),
         ("HDFC Bank, ICICI Bank shares rise after rate cut", ""), ("Infosys wins a large deal", "TCS also bid."),
         ("Sensex ends 300 points higher", ""), ("Nothing named here", ""), ("", "Infosys signed a deal.")]


def test_the_pnb_headline_carries_pnb_only_and_says_so():
    tags = collector.story_tags(False, PNB_HEAD, PNB_LEDE, NAMES)
    assert tags["symbols"] == ["PNB"]
    assert "FEDERALBNK" not in tags["symbols"] and "KOTAKBANK" not in tags["symbols"]
    assert tags["entity"] == {"status": "RESOLVED", "symbol": "PNB", "companies": 1, "list_article": True}


@pytest.mark.parametrize("headline,lede", CASES)
def test_the_tags_are_the_resolvers_answer(headline, lede):
    tags = collector.story_tags(False, headline, lede, NAMES)
    answer = entities.resolve(headline, lede, NAMES)
    companies = [s for s in tags["symbols"] if s not in entities._asset_symbols()]
    assert companies == ([answer["symbol"]] if answer["status"] == "RESOLVED" else [])
    assert tags["entity"]["status"] == answer["status"] and tags["mentions"] == answer["mentions"]


def test_a_list_headline_is_a_list_for_the_history_too():
    # old code: the resolver said RESOLVED INFY while the screen showed no stock
    assert entities.resolve("Stocks to watch today", "Infosys signed a deal.", NAMES)["status"] == "MULTIPLE"


def test_an_exchange_filing_is_tagged_from_its_company_part():
    title = "Infosys Limited: Analysts/Institutional Investor Meet mentions TCS"
    assert collector.story_tags(False, title, "", NAMES, filing=True)["symbols"] == ["INFY"]   # old: [] (two names)
    raw = official.parse_feed({"id": "nse-announcements", "name": "NSE corporate announcements", "kind": "EXCHANGE_FILING",
                          "region": "IN"},
                         b"<rss><channel><item><title>Infosys Limited</title><link>https://example.test/f.pdf</link>"
                         b"<description>x |SUBJECT: Analysts/Institutional Investor Meet mentions TCS</description>"
                         b"<pubDate>14-Nov-2026 21:42:43</pubDate></item></channel></rss>", NAMES)
    assert raw[0]["tickers"] == ["INFY"] and raw[0]["entity"]["status"] == "RESOLVED"


def _stored(title: str, summary: str, symbols: list[str]) -> dict:
    return {"dedup_key": "k" * 32, "source_id": "moneycontrol", "url": "https://example.test/a", "title": title,
            "summary": summary, "symbols": symbols, "ingested_at": "2026-11-16T04:00:00+00:00",
            "last_seen_at": "2026-11-16T04:00:00+00:00"}


def test_a_read_serves_the_answer_so_an_untagged_story_says_why(monkeypatch):
    monkeypatch.setattr(sources, "keyword_ticker_map", lambda: NAMES)
    monkeypatch.setattr(sources, "ambiguous_names", lambda: ["tata"])
    roundup, shared, pnb = store.verified_tags([_stored(DEFENSE, DEFENSE_LEDE, ["HAL", "BEL", "BDL"]),
                                                _stored("Tata shares in focus", "", []),
                                                _stored(PNB_HEAD, PNB_LEDE, ["PNB", "FEDERALBNK", "KOTAKBANK"])])
    assert roundup["symbols"] == [] and roundup["entity"] == {"status": "MULTIPLE", "symbol": None, "companies": 3,
                                                              "list_article": True}
    assert shared["entity"]["status"] == "AMBIGUOUS"
    assert pnb["symbols"] == ["PNB"] and pnb["entity"]["symbol"] == "PNB"
    contracts.NewsEvidence.model_validate(roundup)   # the served shape is the contract's


def test_a_new_story_is_stored_with_the_answer():
    raw = collector.parse_feed({"id": "moneycontrol", "name": "MC", "url": "https://example.test/rss", "region": "IN"},
                               f"<rss><channel><item><title>{DEFENSE}</title><link>https://example.test/a</link>"
                               f"<description>{DEFENSE_LEDE}</description></item></channel></rss>".encode(), NAMES)
    story = collector.build_story(raw)
    assert story["symbols"] == [] and story["entity"]["status"] == "MULTIPLE" and story["tag_version"] == 3


def test_an_empty_answer_is_not_a_good_read():
    conn = sqlite3.connect(":memory:")
    health.ensure(conn)
    t0 = datetime(2026, 11, 18, 4, 0, tzinfo=UTC)
    health.record(conn, [{"source_id": "sebi-updates", "name": "SEBI updates", "ok": True, "fetched": 12}], t0)
    health.record(conn, [{"source_id": "sebi-updates", "name": "SEBI updates", "ok": True, "fetched": 0}],
                  t0 + timedelta(hours=2))
    row = next(r for r in health.view(conn, t0 + timedelta(hours=2)) if r["source_id"] == "sebi-updates")
    assert row["health"] == "EMPTY" and row["last_items_at"] == t0.isoformat()


def test_an_older_store_gains_the_column():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE news_source_health (source_id TEXT PRIMARY KEY, name TEXT NOT NULL, last_fetch_at TEXT, "
                 "last_ok_at TEXT, last_item_at TEXT, last_error TEXT, last_error_at TEXT, consecutive_errors INTEGER "
                 "NOT NULL DEFAULT 0, items_last INTEGER NOT NULL DEFAULT 0)")
    health.ensure(conn)
    assert "last_items_at" in {r[1] for r in conn.execute("PRAGMA table_info(news_source_health)")}


def test_the_sources_read_serves_each_feeds_last_good_read(api, news_env):   # noqa: F811 (fixtures)
    assert job.run_once(fetch=news_env["fetch"])["status"] == "OK"
    client, tokens = api
    assert client.get("/v1/news/sources").status_code == 401
    assert client.get("/v1/news/sources", headers=auth(tokens["search_only"])).status_code == 403
    body = client.get("/v1/news/sources", headers=auth(tokens["news_only"])).json()
    assert body["status"] == "OK" and body["as_of"]
    rows = {r["source_id"]: r for r in body["sources"]}
    assert rows["sebi-updates"]["tier"] == "OFFICIAL" and "last_items_at" in rows["sebi-updates"]
