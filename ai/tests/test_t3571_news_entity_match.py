"""T-3571 (review 14 Nov 2026, seen live): news tied unrelated stories to held stocks. "SBI Holdings Chairman Says He
Still Trusts XRP" (SBI Holdings, a Japanese group) was tagged SBIN, and "ICICI Bank Share Price Today ... Live NSE/BSE
Updates" was put under BSE (BSE Ltd) because the exchange's name was read as the company's. The two headlines are the
live ones; the true positives are SIMULATED in the shape the feeds deliver them. Each wrong case failed on the old code."""
from aiad.news import collector, sources, store

# The traded universe names BSE Ltd "bse" (universe.company_names("BSE Limited")); the static list does not know it.
NAMES = sources.STATIC_KEYWORD_MAP + [("bse", "BSE")]
ICICI = "ICICI Bank Share Price Today Live Updates: ICICI Bank Stock Price Live NSE/BSE Updates"


def tags(text: str) -> list[str]:
    return collector.symbols_named(text, NAMES)


def test_a_different_company_that_starts_with_sbi_is_not_state_bank_of_india():
    assert tags("SBI Holdings Chairman Says He Still Trusts XRP") == []
    assert collector.story_tags(False, "SBI Holdings Chairman Says He Still Trusts XRP", "", NAMES)["symbols"] == []


def test_state_bank_of_india_by_its_name_or_alias_still_tags_sbin():
    assert tags("SBI raises lending rates by 10 basis points") == ["SBIN"]
    assert tags("State Bank of India Q2 profit jumps 10%") == ["SBIN"]
    assert tags("SBI Holdings and SBI both in focus") == ["SBIN"]


def test_the_exchange_named_bse_is_not_bse_ltd():
    assert tags(ICICI) == ["ICICIBANK"]
    assert tags("Stocks to watch: shares listed on BSE gain") == []
    assert tags("BSE Sensex ends 300 points higher") == ["SENSEX"]
    assert tags("BSE-listed firms raise record funds; NSE, BSE see volumes rise") == []
    assert tags("BSE Midcap index outperforms") == []


def test_bse_ltd_the_company_still_tags_bse():
    assert tags("BSE shares jump 8% after record Q2 profit") == ["BSE"]
    assert tags("BSE Ltd Q2 results: net profit doubles") == ["BSE"]
    assert collector.story_tags(False, "BSE shares jump 8% after record Q2 profit", "", NAMES)["symbols"] == ["BSE"]


def test_the_headline_word_about_search_skips_the_exchange_name():
    assert not store._about({"title": ICICI, "symbols": ["ICICIBANK"]}, ["BSE"])
    assert store._about({"title": ICICI, "symbols": ["ICICIBANK"]}, ["ICICIBANK"])
    assert store._about({"title": "BSE shares jump 8% after record Q2 profit", "symbols": []}, ["BSE"])


def test_masking_keeps_text_length_and_other_words():
    assert collector.mask_exchange_mentions("Live NSE/BSE Updates") == "Live NSE/    Updates"
    assert collector.mask_exchange_mentions("BSE shares jump") == "BSE shares jump"
