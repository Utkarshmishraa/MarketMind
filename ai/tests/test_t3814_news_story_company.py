"""T-3814 (owner 17 Nov 2026: "verify content on ui ... data seems incorrect"). The lead's live pass found stories shown
under a company they are not about:
  * M&M: "What makes Advanced Materials an emerging ... Fund Manager, Kotak Mahindra Asset Managem" (a Google item,
    its headline cut by the feed) matched on the word "Mahindra"; also "Mahindra Logistics shares plunge 14% ...",
    "SML Mahindra Limited: Rights Issue" (another listed company's filing) and "Anand Mahindra On Microsoft Outlook ...";
  * BSE: "Invesco MF launches BSE Top 10 Banks ETF, Nifty Metal Index Fund" (an index name, not the BSE share);
  * SBIN: "Sensex today | Stock Market Live Updates: Stock to buy today: CAMS", joined on a read with Moneycontrol's
    "Sensex Today | Stock Market Live: Nifty around 25,200, ... Kaynes Tech, Belrise Industries, SBI most active".
Root cause: the one name rule (collector._matches) matched a stock's short alias ("mahindra", "sbi", "bse") inside the
name of another company, person or fund, and a market live blog's headline counted as one company's story.
Headlines are the live ones (17 Nov); the instrument rows are SIMULATED in Kite's list shape. No network."""
import json
from datetime import UTC, datetime

from aiad.news import collector, grouping, sources, universe


def _fut(name):
    return {"tradingsymbol": f"{name}26NOVFUT", "name": name, "segment": "NFO-FUT", "instrument_type": "FUT"}


NFO = [_fut(n) for n in ("M&M", "SBIN", "BSE", "BAJFINANCE", "KOTAKBANK", "NIFTY")]
NSE = [{"tradingsymbol": s, "name": n, "segment": "NSE", "instrument_type": "EQ"} for s, n in (
    ("M&M", "MAHINDRA & MAHINDRA"), ("SBIN", "STATE BANK OF INDIA"), ("BSE", "BSE"), ("BAJFINANCE", "BAJAJ FINANCE"),
    ("KOTAKBANK", "KOTAK MAHINDRA BANK"), ("MAHLOG", "MAHINDRA LOGISTICS"), ("SMLMAH", "SML MAHINDRA"),
    ("MHRIL", "MAHINDRA HOLIDAYS & RESORTS INDIA"), ("CAMS", "COMPUTER AGE MANAGEMENT SERVICES"))]
BASE = universe.build_keyword_map(NFO, NSE)
NAMES = BASE + sources.other_name_pairs(BASE, universe.other_names(NFO, NSE))


def main(headline, lede="", google=False):
    return collector.story_tags(google, headline, lede, NAMES)["symbols"]


ADVANCED = ("What makes Advanced Materials an emerging long-term growth opportunity for India? Explore the opportunities, "
            "growth drivers and long-term investment outlook of this emerging sector with Dhananjay Tikariha, Fund "
            "Manager, Kotak Mahindra Asset Managem")
CAMS = "Sensex today | Stock Market Live Updates: Stock to buy today: CAMS"
CAMS_LEDE = ("Sensex, Nifty, Share Prices Live: The stock of CAMS (Computer Age Management Services) has gained nearly 11 "
             "per cent so far this month.")
MONEYCONTROL = ("Sensex Today | Stock Market Live: Nifty around 25,200, Sensex up 240 pts; Kaynes Tech, Belrise "
                "Industries, SBI most active")


def test_the_three_wrong_matches_of_the_live_pass_name_no_company():
    assert "M&M" not in main(ADVANCED, google=True)                       # old: ['M&M'] (the word "Mahindra")
    assert "BSE" not in main("Invesco MF launches BSE Top 10 Banks ETF, Nifty Metal Index Fund", google=True)  # old: BSE
    assert "SBIN" not in main(MONEYCONTROL, google=True)                 # old: ['SBIN']
    assert [s for s in main(CAMS, CAMS_LEDE) if s not in {"SENSEX", "NIFTY50"}] == []   # the index's, no share's


def test_a_market_live_blog_joined_with_another_outlet_belongs_to_the_index():
    def row(key, title, summary, source_id):
        tags = collector.story_tags(collector.is_google_item(source_id), title, summary, NAMES)
        return {"dedup_key": key * 32, "source_id": source_id, "title": title, "summary": summary,
                "published_at": "2026-11-17T03:00:00+00:00", "ingested_at": "2026-11-17T03:01:00+00:00",
                "symbols": tags["symbols"], "symbol_evidence": tags["symbol_evidence"], "mentions": tags["mentions"]}

    story = grouping.merged_story([row("a", CAMS, CAMS_LEDE, "businessline-stocks"),
                                   row("b", MONEYCONTROL, "", "google-in-001")])
    assert "SBIN" not in story["symbols"]                                # old: SBIN from the Moneycontrol report
    assert "SBIN" in story["mentions"]                                   # still listed as a mention, never a tag


def test_another_listed_company_person_or_group_is_not_the_traded_stock():
    assert main("Mahindra Logistics shares plunge 14% after MD and CEO Hemant Sikka resigns") == []
    assert main("SML Mahindra Limited: Rights Issue") == []
    assert main("Mahindra Holidays & Resorts India Limited: Record Date") == []
    assert main("Anand Mahindra On Microsoft Outlook Outage: 'I Felt Almost Weightless Without Emails'") == []
    assert main("SBI Clerk Mains Exam Date 2026 announced; exam on November 26 and 27") == []
    assert main("SBI Defence FOF NFO opens today: HAL to BEL, 5 stocks make up over 50% of underlying ETF") == []


def test_another_body_called_sbi_elsewhere_is_not_state_bank_of_india():
    """T-3814 reopened (live 19 Nov 2026, 08:26: SBIN led with a Samsung SDI story and held North Carolina's State
    Bureau of Investigation and Japan's SBI group among its 30 stories)."""
    for headline in ("South Korea's Samsung SDI to Roll Out AI Diagnostics 'SBI' Across SBB ESS Line",
                     "North Carolina SBI arrests two men in hospital scam",
                     "SBI headquarters expansion in Raleigh",
                     "SBI investigating Kravchenko's recording",
                     "Japan's SBI to list crypto unit as trading volumes climb",
                     "Japan’s SBI and Ripple widen their payments venture",
                     "SBI Holdings Forms Capital and Business Alliance with Japan's Ceres",
                     "SBI Shinsei Bank prices Tokyo IPO at top of range",
                     "SBI VC Trade adds a new stablecoin for Japanese clients"):
        assert main(headline, google=True) == [], headline               # old: ['SBIN'] for the first, third and fifth
    # the bank's own stories that name those places keep their tag
    assert main("SBI raises $1 billion loan from Japan Bank for International Cooperation") == ["SBIN"]
    assert main("SBI opens its first branch in Tokyo for Indian exporters") == ["SBIN"]
    assert main("State Bank of India says 'SBI' card users will get new limits") == ["SBIN"]


def test_stories_about_the_company_keep_their_tag():
    assert main("Bajaj Finance raises 11,700cr via QIP") == ["BAJFINANCE"]
    assert main("Mahindra & Mahindra Limited: Analysts/Institutional Investor Meet/Con. Call Updates") == ["M&M"]
    assert main("Mahindra’s electric three-wheeler business eyes IPO in 18 months") == ["M&M"]
    assert main("Kotak Mahindra Bank Q2 profit rises 12%") == ["KOTAKBANK"]
    # T-4084: BANKEX is an index the app follows and is tagged now; the company stays BSE (the exchange's own news)
    assert main("BSE gets US regulator's approval to offer BANKEX futures") == ["BSE", "BANKEX"]
    assert main("SBI Share Price Live Updates: SBI Stock Details") == ["SBIN"]
    assert main("SBI shares rise as ETF inflows pick up") == ["SBIN"]
    assert main("State Bank of India: Outcome of Board Meeting") == ["SBIN"]


def test_other_names_come_from_the_instrument_list_and_reach_the_tagger(tmp_path, monkeypatch):
    others = universe.other_names(NFO, NSE)
    assert "mahindra logistics" in others and "sml mahindra" in others
    assert "kotak mahindra bank" not in others and "mahindra & mahindra" not in others   # traded names never block
    target = tmp_path / "news_universe.json"
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(target))
    now = datetime(2026, 11, 17, 2, 0, tzinfo=UTC)
    # a file written before other_names existed is rebuilt at once, not a day later
    target.write_text(json.dumps({"schema": universe.SCHEMA, "built_at": now.isoformat(), "keyword_ticker_map": [],
                                  "india_feed_queries": ["x"]}), encoding="utf-8")
    assert universe.refresh(now, fetch=lambda ex: NFO if ex == "NFO" else NSE)["status"] == "OK"
    pairs = sources.keyword_ticker_map()
    assert ("mahindra logistics", "") in pairs and ("anand mahindra", "") in pairs
    assert collector.symbols_named("Mahindra Logistics shares plunge", pairs) == []
