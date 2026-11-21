"""T-4289 (review 20 Nov 2026, News > World): 'India effect - 86 stories' of 120, among them 'Greene Blames Loose BOE Policy',
'British Pound to Euro Forecast' and 'US Dollar Hits 19-Month High as Vietnam's Central Rate Rises'; on the India tab a US IPO
carried it too. Root cause: sources._CHANNELS words (trade, steel, fed, technology, dollar, inflation) are in nearly every
global story, so a channel match alone said nothing. A channel is claimed only when the headline or lede states an Indian link
(an Indian name, the rupee, an index, the central bank, the regulator, a traded Indian company), as a whole word."""
import pytest

from aiad.news.sources import india_channels


def channels(title, text=""):
    return [c["channel"] for c in india_channels(title, text)]


@pytest.mark.parametrize("title", [
    "US Dollar Hits 19-Month High as Vietnam's Central Rate Rises",          # old: Rates / currency
    "ECB holds interest rates as Euro zone inflation cools",                 # old: Rates, Inflation
    "Pound slides after BOE governor signals monetary policy path",          # old: Inflation / monetary policy
    "Trump threatens new tariffs on semiconductors and technology exports",  # old: Exports / technology
    "Steel and copper slump as China PMI disappoints",                       # old: Metals
    "Brent slips as OPEC+ weighs output",                                    # old: Energy
    "Anthropic debut: the biggest technology IPO of the year",               # old: Exports / technology
])
def test_a_global_story_that_names_no_indian_link_has_no_india_effect(title):
    assert channels(title) == []


@pytest.mark.parametrize("title, text, expected", [
    ("Brent slips as OPEC+ weighs output", "India imports most of its crude, so the rupee may gain.", ["Energy / transport"]),
    ("Brent slips as OPEC+ weighs output; Nifty Oil & Gas up", "", ["Energy / transport"]),
    ("Fed holds rates; foreign investors (FPIs) sell Indian equities", "", ["Rates / currency / capital flows"]),
    ("US technology stocks fall; Infosys and TCS slip in Mumbai", "", ["Exports / technology"]),
    ("RBI keeps repo unchanged as inflation eases", "", ["Inflation / monetary policy"]),
    ("SEBI tightens rules as dollar index surges", "", ["Rates / currency / capital flows"]),
])
def test_a_stated_indian_link_keeps_the_channel(title, text, expected):
    assert channels(title, text) == expected


def test_the_link_is_a_whole_word_not_letters_inside_another_word():
    assert channels("Oil rises as Indiana refinery halts; Nsegment data unclear") == []      # 'indiana', 'nsegment'
    assert channels("Oil rises as Bsee regulators inspect rigs") == []                       # 'bsee' is not BSE
    assert channels("Oil rises; BSE and NSE open higher") == ["Energy / transport"]
