"""T-3952 (reopened 19 Nov 2026): the News page now asks for the stories on ALL your names in one `about` read
(positions, holdings and today's ideas: 60 and more) and takes every page of the window. The `about` rule searched the
headline once per name per story; it is one pattern for the read now. Same answers as the per-name rule: a stock by its
tags, an index by a word of the headline, "NSE/BSE" the exchange, a longer name not cut short by a shorter one."""
import re

from aiad.news import collector, store


def per_name(story: dict, terms: list[str]) -> bool:
    """The rule as it was: one search per name."""
    title = collector.mask_exchange_mentions(str(story.get("title") or "")).upper()
    return any(t in (story.get("symbols") or []) or re.search(rf"(?<![A-Z0-9&]){re.escape(t)}(?![A-Z0-9&])", title)
               for t in terms)


STORIES = [
    {"title": "Nifty Bank jumps 3%, Financials 4%", "symbols": []},
    {"title": "Opening Bell: Sensex surges, Nifty 50 jumps 395 points", "symbols": ["NIFTY50"]},
    {"title": "ICICI Bank Share Price Today: Live NSE/BSE Updates", "symbols": ["ICICIBANK"]},
    {"title": "BSE shares jump 8% after record Q2 profit", "symbols": []},
    {"title": "M&M shares surge 5% after Q2 results", "symbols": ["M&M"]},
    {"title": "SBI Holdings forms alliance with Japan's Ceres", "symbols": []},
    {"title": "Crude oil slips below 60 dollars", "symbols": []},
    {"title": "ITC Q2 profit rises 6%", "symbols": ["ITC"]},
]
NAMES = ["SBIN", "ITC", "M&M", "BSE", "NIFTY", "NIFTY BANK", "BANKNIFTY", "RELIANCE", "M", "NIFTY 50"]


def test_one_pattern_for_all_names_answers_as_one_search_per_name_did():
    for size in (1, 2, 5, len(NAMES)):
        for start in range(len(NAMES)):
            terms = (NAMES + NAMES)[start:start + size]
            for story in STORIES:
                assert store._about(story, terms) == bool(per_name(story, terms)), (story["title"], terms)
    assert store._about(STORIES[0], []) is False


def test_sixty_names_are_one_search_per_story():
    names = [f"NAME{i}" for i in range(60)] + ["BSE"]
    pattern = store._headline_words(tuple(names))
    assert store._headline_words(tuple(names)) is pattern          # compiled once for the read's every story and page
    assert store._about({"title": "BSE shares jump 8%", "symbols": []}, names)
    assert not store._about({"title": "Live NSE/BSE updates", "symbols": []}, names)
    # T-4174: a stored tag the resolver no longer gives is not an answer of today
    assert not store._about({"title": "Results today", "symbols": ["NAME59"]}, names)
