"""Synthetic, original headlines for the T-503 market-news ticker audit."""

from __future__ import annotations

from src.services import market_config, market_feed


HEADLINES = [
    ("Reliance Industries outlines a new clean-energy investment plan", {"RELIANCE"}),
    ("HDFC Bank expands small-business lending across three states", {"HDFCBANK"}),
    ("ICICI Bank adds a digital approval step for card applications", {"ICICIBANK"}),
    ("Axis Bank opens a new service centre in Pune", {"AXISBANK"}),
    ("State Bank of India reviews its branch technology rollout", {"SBIN"}),
    ("Infosys signs a multi-year cloud migration agreement", {"INFY"}),
    ("TCS adds engineering capacity for a European client", {"TCS"}),
    ("Wipro expands its cybersecurity delivery team", {"WIPRO"}),
    ("HCLTech reports stronger demand for infrastructure services", {"HCLTECH"}),
    ("L&T wins a new metro construction package", {"LT"}),
    ("Bharti Airtel adds rural network coverage in two districts", {"BHARTIARTL"}),
    ("Adani Enterprises advances a new logistics hub", {"ADANIENT"}),
    ("Adani Ports adds container capacity at a western terminal", {"ADANIPORTS"}),
    ("Tata Motors prepares a refreshed electric SUV range", {"TATAMOTORS"}),
    ("Maruti Suzuki increases output after a supply recovery", {"MARUTI"}),
    ("Mahindra outlines a fresh product schedule for next year", {"M&M"}),
    ("Bajaj Finance widens its merchant loan programme", {"BAJFINANCE"}),
    ("Sun Pharma begins a new dermatology study", {"SUNPHARMA"}),
    ("Dr Reddy's Laboratories expands a generic medicine launch", {"DRREDDY"}),
    ("Cipla receives a new manufacturing inspection date", {"CIPLA"}),
    ("Titan adds stores in smaller cities ahead of the festive season", {"TITAN"}),
    ("Zomato changes delivery partner support across selected cities", {"ZOMATO"}),
    ("Paytm introduces a revised merchant settlement dashboard", {"PAYTM"}),
    ("IRCTC tests a faster payment flow for online reservations", {"IRCTC"}),
    ("Nifty 50 holds a narrow range as trading volumes ease", {"NIFTY50"}),
    ("Market results show a broad rise in mid-cap participation", set()),
    ("The exchange reports a halt in one trading segment after a systems check", set()),
    ("A software fault delays the morning market data refresh", set()),
    ("Newly built warehouses lift capacity across the region", set()),
    ("An adult-learning platform plans a public listing next year", set()),
    ("Consultants expect a gradual recovery in domestic demand", set()),
    ("A golden anniversary issue reviews four decades of market history", set()),
    ("Silver prices and currency moves feature in a weekly metals note", {"XAGUSD"}),
    ("A federal policy update leaves local rate expectations unchanged", set()),
    ("The broader market closes higher after a quiet opening", set()),
    ("Investors await a company-wide disclosure on Monday morning", set()),
    ("A regional lender reviews its branch network and deposit mix", set()),
    ("Manufacturers report a stable order book for the current quarter", set()),
    ("A new fund rule changes the way retail subscriptions are processed", set()),
    ("The transport index rises as freight activity improves", set()),
    ("A consumer survey points to steady demand for household goods", set()),
    ("Analysts expect more volatility before the monthly contract expiry", set()),
    ("A data centre operator completes a routine power backup test", set()),
    ("The regulator publishes a consultation paper on disclosure timelines", set()),
    ("Dealers report lower turnover during the afternoon session", set()),
    ("A new export route shortens delivery time for industrial suppliers", set()),
    ("The treasury desk tracks changes in bond yields and liquidity", set()),
    ("An exchange circular clarifies the settlement calendar for investors", set()),
    ("The technology sector sees mixed hiring plans this quarter", set()),
    ("The market closes with a modest gain after a flat session", set()),
]


def test_market_news_ticker_tags_match_original_fixture_headlines(monkeypatch):
    # Keep the audit deterministic and offline: this is the production fallback map.
    monkeypatch.setattr(market_feed, "KEYWORD_TICKER_MAP", market_config._STATIC_KEYWORD_MAP)
    assert len(HEADLINES) == 50

    mismatches = []
    true_positive = false_positive = false_negative = 0
    for headline, expected in HEADLINES:
        actual = set(market_feed._infer_tickers(headline))
        true_positive += len(actual & expected)
        false_positive += len(actual - expected)
        false_negative += len(expected - actual)
        if actual != expected:
            mismatches.append({"headline": headline, "expected": sorted(expected), "actual": sorted(actual)})

    precision = true_positive / (true_positive + false_positive)
    recall = true_positive / (true_positive + false_negative)
    assert not mismatches, f"fixture precision={precision:.1%}, recall={recall:.1%}; mismatches={mismatches}"
