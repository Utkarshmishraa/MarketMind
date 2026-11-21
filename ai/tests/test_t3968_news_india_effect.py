"""T-3968 (click audit 17 Nov 2026): News > India tagged "Australia sells A$6 billion of new 2057 Treasury bond" and
"JGB yields climb ..." as "India effect"; on 19 Nov the live read also carried "Japanese Yen gathers strength amid
intervention risk, traders await US Retail Sales data" under "Exports / technology".
Root cause: sources.india_channels searched each channel's words as letters anywhere in the text ("trade" inside
"traders") and counted any country's bond or yield as the rates channel. Headlines are the live ones; no network.
T-4289: since the channel words are in nearly every global story, a channel is claimed only when the story states an Indian
link (test_t4289_news_india_link); these cases name India (or the rupee, an index, a company) so the word rules stay tested."""
from aiad.news import grouping
from aiad.news.sources import india_channels


def channels(title, text=""):
    return [c["channel"] for c in india_channels(title, text)]


RATES = "Rates / currency / capital flows"


def test_a_foreign_sovereign_bond_story_has_no_india_effect():
    assert channels("Australia sells A$6 billion of new 2057 Treasury bond") == []            # old: [RATES]
    assert channels("JGB yields climb to 17-year high as BOJ hike bets build") == []          # old: [RATES]
    assert channels("Australian dollar slips after jobs data") == []                          # old: [RATES]
    # the United States' rates and the dollar itself stay a channel into Indian markets
    assert channels("U.S. Treasury Yields Decline but Fed Rate-Hike Prospects in Focus; rupee firm") == [RATES]
    assert channels("Euro yields hold near 1-month peaks on relentless U.S. Treasury pull, Sensex flat") == [RATES]
    assert channels("US 10-year yield tops 5% after strong jobs data, Nifty slips") == [RATES]
    assert channels("Copper Extends Fall to Near Five-Month Low as Dollar Strengthens; Indian metal stocks slip") == [
        RATES, "Metals / global demand"]
    assert channels("ECB holds interest rates; India watches") == [RATES]


def test_channel_words_are_whole_words():
    assert channels("Japanese Yen gathers strength amid intervention risk, traders await US Retail Sales data") == []
    assert channels("India: markets in turmoil as boiler maker offered a discount") == []     # old: Energy, Rates
    assert channels("Brent slips as OPEC+ weighs output; oil tankers rerouted; rupee gains") == ["Energy / transport"]
    assert channels("Trump threatens new tariffs on semiconductors, Indian exporters watch") == ["Exports / technology"]
    assert channels("India CPI inflation eases; RBI seen on hold") == ["Inflation / monetary policy"]


def test_a_stored_channel_of_the_old_search_is_not_served_again():
    old = [{"channel": RATES, "interpretation": "x", "evidence_type": "POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION"}]
    story = {"dedup_key": "a" * 32, "source_id": "google-global-005", "publisher": "Reuters",
             "url": "https://news.google.com/rss/articles/x", "title": "Australia sells A$6 billion of new 2057 Treasury bond",
             "summary": "", "published_at": "2026-11-17T03:00:00+00:00", "ingested_at": "2026-11-17T03:05:00+00:00",
             "region": "GLOBAL", "symbols": [], "india_impact": old, "provenance": {"feed_ids": ["google-global-005"]}}
    assert grouping.merged_story([story])["india_impact"] == []                               # old: the stored channel
    fed = {**story, "dedup_key": "b" * 32, "title": "Fed signals two more hikes; Treasury yields jump, rupee slips"}
    assert [c["channel"] for c in grouping.merged_story([fed])["india_impact"]] == [RATES]
