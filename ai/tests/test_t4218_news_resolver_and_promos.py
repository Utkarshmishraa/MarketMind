"""T-4218 (live 19 Nov 2026 after the release): the NSE announcement of "Mahindra & Mahindra Financial Services Limited" was
shown under M&M (a different listed company), and the newest SBIN story was a Hindi Zee Business promo.

Cause 1: Kite's instrument list abbreviates that company's name ("MAHINDRA & MAHINDRA FIN SERV"), so its full name
matched nothing and "mahindra & mahindra" (M&M, a prefix of it) took the story. Instrument rows are SIMULATED in Kite's
list shape; the headlines are the live ones. No network."""
import pytest

from aiad.news import collector, grouping, sources, universe

FILING = "Mahindra & Mahindra Financial Services Limited: Outcome of Board Meeting"
STORY = "Mahindra & Mahindra Financial Services Q2 profit rises 12%"


def _fut(name):
    return {"tradingsymbol": f"{name}26NOVFUT", "name": name, "segment": "NFO-FUT", "instrument_type": "FUT"}


def _names(traded):
    nfo = [_fut(n) for n in (*traded, "SBIN", "NIFTY")]
    nse = [{"tradingsymbol": s, "name": n, "segment": "NSE", "instrument_type": "EQ"} for s, n in (
        ("M&M", "MAHINDRA & MAHINDRA"), ("SBIN", "STATE BANK OF INDIA"), ("M&MFIN", "MAHINDRA & MAHINDRA FIN SERV"))]
    base = universe.build_keyword_map(nfo, nse)
    return base + sources.other_name_pairs(base, universe.other_names(nfo, nse))


@pytest.mark.parametrize("traded", [("M&M",), ("M&M", "M&MFIN")])
def test_the_finance_company_is_never_m_and_m(traded):
    names = _names(traded)
    filing = collector.story_tags(False, FILING, "", names, filing=True)
    story = collector.story_tags(False, STORY, "", names)
    assert "M&M" not in filing["symbols"] and "M&M" not in story["symbols"]   # old: ['M&M'] for both
    want = ["M&MFIN"] if "M&MFIN" in traded else []
    assert filing["symbols"] == want and story["symbols"] == want


def test_the_parent_company_keeps_its_own_stories():
    names = _names(("M&M", "M&MFIN"))
    assert collector.story_tags(False, "Mahindra & Mahindra Limited: Outcome of Board Meeting", "", names, filing=True)["symbols"] == ["M&M"]
    assert collector.story_tags(False, "M&M shares jump as SUV sales beat estimates", "", names)["symbols"] == ["M&M"]


@pytest.mark.parametrize("title", [
    "एसबीआई शेयर में तेजी, जानें टारगेट और स्टॉप लॉस | Zee Business",   # Hindi: the name rule reads Latin names
    "Subscribe to Zee Business for the latest SBI share price updates",
    "Download the Zee Business app to track SBI",
])
def test_a_promo_or_another_script_headline_is_not_news(title):
    assert grouping.is_not_news({"title": title, "symbols": ["SBIN"], "source_id": "x"}) is True   # old: False for a stock story


def test_real_headlines_stay():
    for title in ("SBI profit rises 8% on lower provisions", "PSU Bank index nears record high; SBI, PNB, BoI rally"):
        assert grouping.is_not_news({"title": title, "symbols": ["SBIN"], "source_id": "x"}) is False
