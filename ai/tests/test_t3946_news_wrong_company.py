"""T-3946 (click audit 17 Nov 2026, checked again on the live News read 19 Nov): more stories under a company they are
not about. The live cases and their causes:
  * BANKINDIA: "Indian economic growth seen at annual 7.6% ..." and "India's investments in US Treasuries jump ...":
    the lede says "The Reserve Bank of India ...", and "bank of india" inside that name was Bank of India;
  * BSE: "Shares of NSE surge to all-time high ..." took BSE from the end of its lede, although the headline is about
    another (unlisted) exchange; a Sensex close report whose lede says "the 30-share BSE benchmark";
  * M&M: "Mahindra Logistics shares plunge ..." (still live with a current name list), and "SML Mahindra Rights Issue
    Details ..." through an M&M in the lede;
  * SBIN: "SBI arrests two men in email scam" (North Carolina's State Bureau of Investigation), the bank's recruitment
    exam results; and per-stock automatic price pages joined across companies on a read.
Headlines are the live ones; the instrument rows are SIMULATED in Kite's list shape. No network."""
from aiad.news import collector, entities, grouping, sources, universe


def _fut(name):
    return {"tradingsymbol": f"{name}26NOVFUT", "name": name, "segment": "NFO-FUT", "instrument_type": "FUT"}


NFO = [_fut(n) for n in ("M&M", "SBIN", "BSE", "BANKINDIA", "UNIONBANK", "WIPRO", "DIVISLAB", "NIFTY")]
NSE = [{"tradingsymbol": s, "name": n, "segment": "NSE", "instrument_type": "EQ"} for s, n in (
    ("M&M", "MAHINDRA & MAHINDRA"), ("SBIN", "STATE BANK OF INDIA"), ("BSE", "BSE"), ("BANKINDIA", "BANK OF INDIA"),
    ("UNIONBANK", "UNION BANK OF INDIA"), ("WIPRO", "WIPRO"), ("DIVISLAB", "DIVI'S LABORATORIES"),
    ("SMLMAH", "SML MAHINDRA"))]   # no row names Mahindra Logistics: the built-in list must block it by itself
BASE = universe.build_keyword_map(NFO, NSE)
NAMES = BASE + sources.other_name_pairs(BASE, universe.other_names(NFO, NSE))

GROWTH = "Indian economic growth seen at annual 7.6% in July-September quarter, economists say"
GROWTH_LEDE = ("India's economy is predicted to grow by 7.6% in the July-September quarter according to economists. "
               "The Reserve Bank of India may raise rates as economic conditions evolve.")
NSE_HIGH = "Shares of NSE surge to all-time high, market capitalisation crosses ₹5 trn"
NSE_HIGH_LEDE = ("NSE shares hit a record high, while Sebi's disgorgement order against Avadhut Sathe faces a tribunal "
                 "challenge and BSE gets US approval for Bankex futures")


def tags(headline, lede="", google=False):
    return collector.story_tags(google, headline, lede, NAMES)


def test_the_central_bank_in_a_lede_is_not_bank_of_india():
    assert tags(GROWTH, GROWTH_LEDE)["symbols"] == []                       # old: ['BANKINDIA']
    assert tags("India's investments in US Treasuries jump USD 38.4 bn in Jun-Aug amid FCNR flows",
                "The Reserve Bank of India introduced a special facility to encourage these foreign currency "
                "deposits.")["symbols"] == []                              # old: ['BANKINDIA']
    assert tags("Wholesale inflation faces a triple squeeze from fuel, food and metals in FY27: Report",
                "Economists expect the Reserve Bank of India to stay on hold.")["symbols"] == []
    assert tags("Exim Bank of India raises $1 billion in dollar bonds")["symbols"] == []
    # the bank itself, and the traded banks whose names also end in it, keep their stories
    assert tags("Bank of India Q2 profit rises 21% on lower provisions")["symbols"] == ["BANKINDIA"]
    assert tags("Union Bank of India cuts lending rate by 10 bps")["symbols"] == ["UNIONBANK"]
    assert tags("State Bank of India rises 2.38% in Wednesday's session")["symbols"] == ["SBIN"]


def test_a_headline_about_another_entity_does_not_take_the_company_of_its_lede():
    got = tags(NSE_HIGH, NSE_HIGH_LEDE)
    # old: symbols ['BSE'] (RESOLVED, summary). T-4084: the lede names the Bankex index, tagged as any index the lede names
    assert got["symbols"] == ["BANKEX"] and got["mentions"] == ["BSE"]
    assert got["entity"]["status"] == "MULTIPLE" and got["entity"]["symbol"] is None
    sml = tags("SML Mahindra Rights Issue Details: ₹1,450 crore offer opens on 24 November",
               "Mahindra & Mahindra, the promoter, will subscribe to its full entitlement.")
    assert sml["symbols"] == [] and sml["mentions"] == ["M&M"]             # old: ['M&M'] from the lede
    # a headline that names no other entity still takes the one company of a publisher's lede
    kept = entities.resolve("Lender raises $500 mn through overseas bonds", "Bank of India said on Monday.", NAMES)
    assert (kept["status"], kept["symbol"], kept["where"]) == ("RESOLVED", "BANKINDIA", "summary")


def test_the_sensex_as_the_bse_benchmark_is_the_index_not_bse_ltd():
    got = tags("Sensex, Nifty gain over 0.5% as banks, FMCG shine",
               "The 30-share BSE benchmark rose 420 points; the BSE barometer had slipped on Monday.")
    assert "BSE" not in got["symbols"] and "BSE" not in got["mentions"]    # old: mentions ['BSE'], and BSE's story
    assert tags("Markets close higher", "The 30-share BSE benchmark rose 420 points.")["symbols"] == []   # old: ['BSE']
    assert tags("BSE gets US regulator's approval to offer BANKEX futures")["symbols"] == ["BSE", "BANKEX"]   # T-4084: the index too


def test_other_bodies_called_sbi_and_mahindra_logistics_tag_nothing():
    assert tags("SBI arrests two men in email scam", google=True)["symbols"] == []          # old: ['SBIN']
    assert tags("NC State Bureau of Investigation: SBI agents charge former deputy", google=True)["symbols"] == []
    assert tags("Mahindra Logistics shares plunge 14% after MD and CEO Hemant Sikka resigns")["symbols"] == []
    assert tags("SBI shares rise as ETF inflows pick up")["symbols"] == ["SBIN"]


def test_a_mutual_fund_scheme_filing_is_not_the_fund_houses_parent_company():
    """Live 19 Nov 2026, BSE's announcements feed: 190 "SBI ... Fund - Direct Plan: SBIMF FORTNIGHTLY PORTFOLIO" filings
    stood under State Bank of India ("sbi" is the bank's short name). The filer is the scheme."""
    for title in ("SBI Dividend Yield Fund - Direct Plan - Growth: SBIMF FORTNIGHTLY PORTFOLIO 15/11/2026",
                  "SBI Nifty 50 Equal Weight ETF: SBIMF FORTNIGHTLY PORTFOLIO 15/11/2026",
                  "SBI Fixed Maturity Plan (FMP) - Series 41 (1498 Days) Reg Growth: SBIMF FORTNIGHTLY PORTFOLIO"):
        got = collector.story_tags(False, title, "", NAMES, filing=True)
        assert got["symbols"] == [] and got["entity"]["status"] == "UNRESOLVED", title    # old: ['SBIN'] / ['NIFTY50']
    # the bank's own filings keep their company
    assert collector.story_tags(False, "State Bank Of India: Confirmation of Redemption/Payment of Interest and "
                                "Principal", "", NAMES, filing=True)["symbols"] == ["SBIN"]


def test_about_does_not_count_a_stored_tag_the_resolver_no_longer_gives():
    """T-4174: about=M&M listed 'Mahindra & Mahindra Financial Services Limited: ...' through its stored M&M tag."""
    from aiad.news import store
    old = {"title": "Mahindra & Mahindra Financial Services Limited: Analyst/Investor Meet Para A-XBRL",
           "summary": "", "source_id": "bse-announcements", "symbols": ["M&M"]}
    assert not store._about(old, ["M&M"])
    assert store._about({**old, "title": "Mahindra & Mahindra Limited: Analyst/Investor Meet"}, ["M&M"])
    # a story joined from several reports is about the company ANY of them names today (its tags are their union)
    lead = {"title": "Banks rally on rate cut hopes", "summary": "", "source_id": "mint-markets", "symbols": ["SBIN"]}
    other = {"title": "State Bank of India Q2 profit rises 12%", "summary": "", "source_id": "et-markets", "symbols": ["SBIN"]}
    assert not store._about(lead, ["SBIN"])                           # alone, the lead names nothing
    assert store._about(lead, ["SBIN"], reports=[lead, other])        # joined: the page serves SBIN, so about= finds it


def _row(key, title, at):
    return {"dedup_key": key * 32, "source_id": "et-stocks", "title": title, "summary": "", "published_at": at,
            "ingested_at": at, "symbols": [], "provenance": {"feed_ids": ["et-stocks"]}}


def test_price_pages_and_recruitment_exams_are_not_news():
    pages = [_row("a", "M&M Share Price Live Updates: M&M Shows Strong Market Performance", "2026-11-17T02:55:57+00:00"),
             _row("b", "Wipro Share Price Live Updates: Wipro's Stock Shows Weakness Below EMA", "2026-11-17T02:48:22+00:00"),
             _row("c", "Divis Labs Share Price Live Updates: Divis Labs Shows Slight Improvement", "2026-11-17T02:34:26+00:00")]
    assert all(grouping.is_not_news(p) for p in pages)                     # old: news, joined into one story
    for title in ("SBI Clerk Prelims Result 2026: Will SBI Announce the Result Today? Check Latest Updates",
                  "[LIVE] SBI Clerk Result 2026 (Link Out) Today at sbi.bank.in? Know How to Check Scorecard PDF Here",
                  "SBI Clerk Mains Exam Date 2026 announced; exam on November 26 and 27, check admit card"):
        assert grouping.is_not_news({**_row("d", title, "2026-11-18T05:00:00+00:00"), "symbols": ["SBIN"]}), title
    for title in ("SBI MF aims to be every Indian's fund manager, in talks with multiple banks",
                  "Mahindra Last Mile Mobility wins Earthshot Prize 2026 for clean mobility",
                  "IPO-bound firm appoints former SBI chairman to its board"):
        assert not grouping.is_not_news({**_row("e", title, "2026-11-18T05:00:00+00:00"), "symbols": ["SBIN"]}), title


def test_an_etf_with_a_ratio_in_its_name_is_not_the_exchange_company():
    """Live 10 Dec: "Edelweiss BSE LargeMid (60:40) ... ETF: NAV as on ..." under BSE Ltd: the ratio's colon cut the
    filer's name before "ETF", and "BSE LargeMid" is the exchange's index."""
    title = "Edelweiss BSE LargeMid (60:40) Stable Dividend 50 ETF: NAV as on 09.12.2026"
    for filing in (True, False):
        assert collector.story_tags(False, title, "", NAMES, filing=filing)["symbols"] == []
