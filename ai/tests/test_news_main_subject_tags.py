"""Owner 16 Nov 2026 (UI review: stories under the wrong stock on News and Home). Root cause: collector.tag_story tagged
EVERY company a headline and lede named, and every read (store.verified_tags) kept each stored tag that was still named,
so a list or roundup article showed as the main story of each stock in it. Three cases:
  1. live 16 Nov: "PNB among 4 stocks ..." carried PNB, FEDERALBNK and KOTAKBANK and showed under FEDERALBNK and
     KOTAKBANK on Today's ideas (headline wording kept, the lede SIMULATED in the shape the feed gives);
  2. live 29 Oct (T-1882): "3 Defense Stocks to Watch After India's 2.12 Trillion Rupee Military Upgrade", here from a
     direct publisher feed whose lede names the companies (SIMULATED lede);
  3. SIMULATED: a two-company headline ("HDFC Bank, ICICI Bank shares rise ...").
Now (collector.TAG_VERSION 2) a story's ``symbols`` is its main stock only: the one company its headline names (a list
headline only when it starts with it), else the one company its lede names; every other company is a ``mention``. The
stored row is never rewritten: a read serves the corrected tags with ``tags_corrected``. Each case failed on the old
code (every named company was a tag). No network."""
from aiad.news import collector, grouping, sources, store

NAMES = sources.STATIC_KEYWORD_MAP + [("pnb", "PNB"), ("punjab national bank", "PNB"), ("federal bank", "FEDERALBNK"),
                                      ("hindustan aeronautics", "HAL"), ("bharat electronics", "BEL"),
                                      ("bharat dynamics", "BDL")]
PNB_HEAD = "PNB among 4 stocks to buy as bank shares rally"
PNB_LEDE = "Analysts also like Federal Bank and Kotak Bank after their results."
DEFENSE = "3 Defense Stocks to Watch After India's 2.12 Trillion Rupee Military Upgrade"
DEFENSE_LEDE = "Hindustan Aeronautics, Bharat Electronics and Bharat Dynamics could gain from the orders."


def tags(headline: str, lede: str = "", google: bool = False) -> dict:
    return collector.story_tags(google, headline, lede, NAMES)


def test_a_list_article_is_the_main_story_of_its_headline_subject_only():
    got = tags(PNB_HEAD, PNB_LEDE)
    assert got["symbols"] == ["PNB"]                                   # old code: PNB, FEDERALBNK, KOTAKBANK
    assert got["mentions"] == ["FEDERALBNK", "KOTAKBANK"] and got["list_article"] is True
    assert got["symbol_evidence"][0]["where"] == "headline"


def test_a_roundup_with_no_headline_company_is_no_stocks_main_story():
    got = tags(DEFENSE, DEFENSE_LEDE)
    assert got["symbols"] == []                                        # old code: HAL, BEL, BDL
    assert got["mentions"] == ["HAL", "BEL", "BDL"]


def test_two_companies_in_the_headline_are_mentions_not_tags():
    got = tags("HDFC Bank, ICICI Bank shares rise after rate cut")
    assert got["symbols"] == [] and got["mentions"] == ["HDFCBANK", "ICICIBANK"]


def test_a_single_company_story_keeps_its_tag_and_its_lede_names_are_mentions():
    got = tags("Infosys wins a large deal", "The deal was earlier bid for by TCS.")
    assert got["symbols"] == ["INFY"] and got["mentions"] == ["TCS"]
    assert tags("", "Infosys signed a deal.")["symbols"] == ["INFY"]   # the lede's one company, medium confidence
    assert tags("Stocks to watch", "Infosys signed a deal.")["symbols"] == []   # a list headline: the lede is not it


def test_a_list_headline_not_led_by_the_company_is_not_its_story():
    assert tags("Brokerages pick 4 stocks to buy including PNB")["symbols"] == []


def _stored(symbols: list[str]) -> dict:
    return {"dedup_key": "k" * 32, "source_id": "moneycontrol", "url": "https://example.test/a", "title": PNB_HEAD,
            "summary": PNB_LEDE, "symbols": symbols, "ingested_at": "2026-11-16T04:00:00+00:00"}


def test_a_stored_v1_row_is_served_corrected_and_marked_never_rewritten(monkeypatch):
    monkeypatch.setattr(sources, "keyword_ticker_map", lambda: NAMES)
    old = _stored(["PNB", "FEDERALBNK", "KOTAKBANK"])                  # tagged by the v1 tagger
    [served] = store.verified_tags([old])
    assert served["symbols"] == ["PNB"] and served["mentions"] == ["FEDERALBNK", "KOTAKBANK"]
    assert served["tags_corrected"] is True
    assert old["symbols"] == ["PNB", "FEDERALBNK", "KOTAKBANK"]        # the stored row itself is untouched
    assert store._about(served, ["KOTAKBANK"]) is False                 # Kotak's page no longer lists it
    merged = grouping.merged_story([{**served, "provenance": {}}])
    assert merged["mentions"] == ["FEDERALBNK", "KOTAKBANK"] and merged["tags_corrected"] is True


def test_a_new_story_is_stored_with_its_tag_version_and_mentions():
    raw = {"sourceId": "moneycontrol", "title": PNB_HEAD, "link": "https://example.test/a", "publisher": "MC",
           "tickers": ["PNB"], "symbolEvidence": tags(PNB_HEAD, PNB_LEDE)["symbol_evidence"],
           "mentions": ["FEDERALBNK", "KOTAKBANK"], "description": PNB_LEDE, "sourceEvidence": ["MC"]}
    story = collector.build_story([raw])
    assert story["tag_version"] == collector.TAG_VERSION == 3
    assert story["symbols"] == ["PNB"] and story["mentions"] == ["FEDERALBNK", "KOTAKBANK"]
