"""News source configuration (T-1159: moved with the collector from MIA's server `market_feed.py` / `market_config.py`).

The publisher list, Google RSS queries, keyword -> NSE symbol map and topic rules are the server's, copied verbatim so
the AIAD collector tags stories exactly as the server did. The server built a larger Nifty-500 keyword map from NSE
public CSVs; AIAD reads the same JSON cache when AIAD_NEWS_UNIVERSE_FILE names it (keys `keyword_ticker_map`,
`india_feed_queries`), otherwise it uses the static lists below (the server's own fallback).
"""
from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path


def google_rss_url(query: str, hl: str, gl: str, ceid: str) -> str:
    encoded = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={encoded}&hl={hl}&gl={gl}&ceid={ceid}"


# Direct RSS feeds from major Indian financial news publishers (India-first coverage)
INDIAN_DIRECT_RSS: list[dict] = [
    {"id": "et-markets",     "name": "Economic Times Markets",     "url": "https://economictimes.indiatimes.com/markets/rss.cms",                       "region": "IN"},
    {"id": "et-stocks",      "name": "Economic Times Stocks",      "url": "https://economictimes.indiatimes.com/markets/stocks/rss.cms",                 "region": "IN"},
    {"id": "et-biz",         "name": "Economic Times Business",    "url": "https://economictimes.indiatimes.com/news/economy/rss.cms",                   "region": "IN"},
    {"id": "mc-markets",     "name": "Moneycontrol Markets",       "url": "https://www.moneycontrol.com/rss/marketsnews.xml",                           "region": "IN"},
    {"id": "mc-biz",         "name": "Moneycontrol Business",      "url": "https://www.moneycontrol.com/rss/business.xml",                              "region": "IN"},
    {"id": "bs-markets",     "name": "Business Standard Markets",  "url": "https://www.business-standard.com/rss/markets-106.rss",                      "region": "IN"},
    {"id": "bs-companies",   "name": "Business Standard Companies","url": "https://www.business-standard.com/rss/companies-101.rss",                    "region": "IN"},
    {"id": "mint-markets",   "name": "Mint Markets",               "url": "https://www.livemint.com/rss/markets",                                       "region": "IN"},
    {"id": "mint-companies", "name": "Mint Companies",             "url": "https://www.livemint.com/rss/companies",                                     "region": "IN"},
    {"id": "fe-markets",     "name": "Financial Express Markets",  "url": "https://www.financialexpress.com/market/feed/",                              "region": "IN"},
    {"id": "bl-markets",     "name": "Business Line Markets",      "url": "https://www.thehindubusinessline.com/markets/feeder/default.rss",             "region": "IN"},
    {"id": "bl-stocks",      "name": "Business Line Stocks",       "url": "https://www.thehindubusinessline.com/markets/stock-markets/feeder/default.rss","region": "IN"},
    {"id": "zeebiz-market",  "name": "Zee Business Markets",       "url": "https://zeebiz.com/markets/rss",                                            "region": "IN"},
    {"id": "ndtv-profit",    "name": "NDTV Profit",                "url": "https://feeds.feedburner.com/ndtvprofit-latest",                             "region": "IN"},
]

# Keyword -> NSE symbol fallback (server market_config._STATIC_KEYWORD_MAP)
STATIC_KEYWORD_MAP: list[tuple[str, str]] = [
    ("reliance industries", "RELIANCE"), ("reliance", "RELIANCE"),
    ("hdfc bank", "HDFCBANK"), ("icici bank", "ICICIBANK"),
    ("axis bank", "AXISBANK"), ("kotak bank", "KOTAKBANK"),
    ("indusind bank", "INDUSINDBK"), ("bank of baroda", "BANKBARODA"),
    ("state bank of india", "SBIN"), ("sbi", "SBIN"),
    ("infosys", "INFY"), ("tcs", "TCS"), ("wipro", "WIPRO"),
    ("hcltech", "HCLTECH"), ("ltimindtree", "LTIM"),
    ("tech mahindra", "TECHM"), ("l&t", "LT"), ("lt", "LT"),
    ("bharti airtel", "BHARTIARTL"), ("adani enterprises", "ADANIENT"),
    ("adani ports", "ADANIPORTS"), ("adani power", "ADANIPOWER"),
    ("power grid", "POWERGRID"), ("ntpc", "NTPC"), ("ongc", "ONGC"),
    ("coal india", "COALINDIA"), ("tata motors", "TATAMOTORS"),
    ("maruti", "MARUTI"), ("mahindra", "M&M"), ("m&m", "M&M"),
    ("bajaj auto", "BAJAJ-AUTO"), ("bajaj finance", "BAJFINANCE"),
    ("sun pharma", "SUNPHARMA"), ("dr reddy", "DRREDDY"),
    ("cipla", "CIPLA"), ("ultratech", "ULTRACEMCO"),
    ("asian paints", "ASIANPAINT"), ("hindustan unilever", "HINDUNILVR"),
    ("itc", "ITC"), ("nestle india", "NESTLEIND"), ("titan", "TITAN"),
    ("jsw steel", "JSWSTEEL"), ("tata steel", "TATASTEEL"),
    ("hindalco", "HINDALCO"), ("grasim", "GRASIM"),
    ("eicher motors", "EICHERMOT"), ("hero motocorp", "HEROMOTOCO"),
    ("britannia", "BRITANNIA"), ("divis labs", "DIVISLAB"),
    ("apollo hospitals", "APOLLOHOSP"), ("pidilite", "PIDILITIND"),
    ("dlf", "DLF"), ("godrej properties", "GODREJPROP"),
    ("dmart", "DMART"), ("avenue supermarts", "DMART"),
    ("zomato", "ZOMATO"), ("nykaa", "FSN"), ("paytm", "PAYTM"),
    ("irfc", "IRFC"), ("irctc", "IRCTC"),
    # Indices & global
    ("nifty 50", "NIFTY50"), ("nifty", "NIFTY50"),
    ("bank nifty", "NIFTYBANK"), ("sensex", "SENSEX"),
    ("india vix", "INDIAVIX"), ("nifty midcap", "NIFTYMID"),
    ("dow jones", "DJI"), ("s&p 500", "SPX"),
    ("nasdaq", "NDX"), ("vix", "VIX"),
    ("brent", "BRENT"), ("wti", "WTI"),
    ("gold", "XAUUSD"), ("silver", "XAGUSD"),
    ("copper", "COPPER"), ("dollar index", "DXY"), ("fed", "DXY"),
]

# Google India queries fallback (server market_config._DEFAULT_INDIA_QUERIES)
DEFAULT_INDIA_QUERIES: list[str] = [
    "india stock market", "nse india", "bse sensex", "nifty 50", "bank nifty",
    "rbi monetary policy", "india cpi inflation", "india gdp", "india budget",
    "fii flows india", "dii flows india", "india earnings season",
    "reliance industries news", "hdfc bank news", "icici bank news", "sbi news",
    "infosys news", "tcs news", "bharti airtel news", "adani enterprises news",
    "tata motors news", "bajaj finance news", "sun pharma news",
    "it sector india stocks", "pharma sector india stocks", "auto sector india stocks",
    "banking sector india stocks", "defence stocks india", "railway stocks india",
    "india ipo market", "india results today",
]

GLOBAL_IMPACT_QUERIES: list[str] = [
    "us federal reserve rates", "us inflation cpi pce", "us non farm payrolls",
    "us gdp", "us treasury yield", "dollar index dxy", "us recession risk",
    "brent crude oil", "opec production", "gold prices", "copper prices",
    "china gdp", "china pmi", "yuan exchange rate", "bank of japan policy",
    "yen usd", "ecb interest rates", "eurozone inflation", "uk inflation",
    "middle east oil risk", "russia ukraine commodity impact",
    "us china tariff war", "semiconductor supply chain",
    "shipping freight rates", "global risk sentiment",
]

# Topic rules: (factor_id, trigger_keywords)
FACTOR_RULES: list[tuple[str, list[str]]] = [
    ("tariff-relaxation",    ["tariff", "trade deal", "import duty", "duty cut"]),
    ("risk-aversion",        ["risk-off", "selloff", "flight to safety"]),
    ("market-swing",         ["volatility", "swing", "whipsaw", "sharp move"]),
    ("fed-path",             ["fed", "federal reserve", "rate cut", "rate hike"]),
    ("rate-cycle",           ["rbi", "policy rate", "repo", "yield"]),
    ("currency-move",        ["rupee", "dollar index", "forex", "fx"]),
    ("oil-price-swing",      ["crude", "brent", "wti", "oil"]),
    ("inflation-shock",      ["cpi", "inflation", "price pressure", "sticky inflation"]),
    ("growth-surprise",      ["gdp", "pmi", "iip", "industrial output"]),
    ("liquidity-shift",      ["liquidity", "open market operation", "omo", "cash reserve ratio"]),
    ("fii-flow",             ["fii", "foreign inflows", "foreign outflows", "institutional flows"]),
    ("dii-flow",             ["dii", "domestic inflows", "domestic funds"]),
    ("earnings-momentum",    ["earnings beat", "profit growth", "guidance upgrade", "margin expansion"]),
    ("earnings-risk",        ["earnings miss", "profit warning", "guidance cut", "margin pressure"]),
    ("credit-risk",          ["npa", "slippage", "credit cost", "default"]),
    ("policy-risk",          ["regulation", "compliance", "ban", "restriction", "policy uncertainty"]),
    ("geopolitical-risk",    ["geopolitical", "conflict", "war", "sanctions"]),
    ("commodity-cost",       ["input cost", "raw material", "commodity prices"]),
    ("supply-chain",         ["shipment delay", "logistics", "freight", "container rates"]),
    ("ipo-sentiment",        ["ipo", "listing", "anchor book", "subscription"]),
    ("capex-cycle",          ["capex", "order inflow", "project pipeline", "infra spend"]),
    ("consumption-trend",    ["demand recovery", "consumption", "urban demand", "rural demand"]),
    ("banking-liquidity",    ["deposit growth", "credit growth", "loan growth", "net interest margin"]),
    ("defensive-rotation",   ["defensive", "safe haven", "quality rotation"]),
    ("risk-on-rotation",     ["risk-on", "cyclical rally", "beta trade"]),
    ("global-yield-shock",   ["treasury yield", "bond selloff", "yield spike"]),
    ("currency-intervention",["forex intervention", "currency support", "reserve bank intervention"]),
]


# The words the server's builder drops from a company name (market_config._name_to_keywords `stop`): a name whose other
# words are all of these ("bata india limited") is a one-word company name, not a first-word shorthand.
NAME_FILLER_WORDS = frozenset({"limited", "ltd", "india", "industries", "corporation", "company", "enterprises", "holdings",
                               "group", "and", "the", "of", "private", "public", "pvt", "co", "inc", "plc"})


def safe_keywords(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """T-1485 (design review 23 Oct: a Bata India story tagged INDIANB, "Bank of Maharashtra" tagged BANKBARODA): the
    server's Nifty-500 map adds each company's first word as a shorthand ("indian" -> INDIANB from "Indian Bank",
    "bank" -> BANKBARODA from "Bank of Baroda"), so one common word tagged the wrong stock. A single-word keyword is
    dropped when a longer name of the same symbol starts with it and has another real word after it, unless it is a
    curated alias in STATIC_KEYWORD_MAP ("maruti"). A tag needs the whole name or a curated alias."""
    curated = set(STATIC_KEYWORD_MAP)
    names: dict[str, list[str]] = {}
    for keyword, symbol in pairs:
        names.setdefault(symbol, []).append(keyword)

    def shorthand(keyword: str, symbol: str) -> bool:
        if " " in keyword:
            return False
        rests = (k[len(keyword) + 1:].replace(".", "").replace(",", "").split() for k in names[symbol]
                 if k.startswith(keyword + " "))
        return any(any(w not in NAME_FILLER_WORDS for w in rest) for rest in rests)

    return [(k, s) for k, s in pairs if (k, s) in curated or not shorthand(k, s)]


def _universe() -> tuple[list[tuple[str, str]], list[str]]:
    """The keyword map and India queries: the server's NSE cache file when configured and valid, else the static lists."""
    path = os.environ.get("AIAD_NEWS_UNIVERSE_FILE", "").strip()
    if path:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            keywords = safe_keywords([(str(k).strip().lower(), str(v).strip()) for k, v in data["keyword_ticker_map"]
                                      if str(k).strip() and str(v).strip()])
            queries = [str(q) for q in data["india_feed_queries"] if str(q).strip()]
            if keywords and queries:
                return keywords, queries
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return list(STATIC_KEYWORD_MAP), list(DEFAULT_INDIA_QUERIES)


def keyword_ticker_map() -> list[tuple[str, str]]:
    return _universe()[0]


def build_sources() -> list[dict]:
    """The RSS source list: Indian direct feeds first, then Google India, then a small set of global macro feeds."""
    sources: list[dict] = list(INDIAN_DIRECT_RSS)
    for i, q in enumerate(_universe()[1], start=1):
        sources.append({"id": f"google-in-{i:03d}", "name": f"Google India Feed {i:03d}",
                        "url": google_rss_url(q, hl="en-IN", gl="IN", ceid="IN:en"), "region": "IN"})
    for i, q in enumerate(GLOBAL_IMPACT_QUERIES, start=1):
        sources.append({"id": f"google-global-{i:03d}", "name": f"Google Global Feed {i:03d}",
                        "url": google_rss_url(q, hl="en-US", gl="US", ceid="US:en"), "region": "GLOBAL"})
    return sources


# Conditional transmission channels, not claimed causes or trade signals (moved from server news_context.py).
def india_channels(title, description=''):
    text = (title + ' ' + description).lower()
    rules = [
        (('oil', 'brent', 'opec', 'shipping', 'middle east'), 'Energy / transport',
         'Oil and freight changes may affect India’s import bill, inflation, airlines and energy margins.'),
        (('fed', 'treasury', 'yield', 'dollar', 'interest rate', 'ecb'), 'Rates / currency / capital flows',
         'Global rates and the dollar may affect the rupee, foreign flows and valuation pressure.'),
        (('china', 'pmi', 'copper', 'steel'), 'Metals / global demand',
         'Changes in global demand may affect Indian metal producers and commodity input costs.'),
        (('tariff', 'trade', 'semiconductor', 'technology', 'nasdaq'), 'Exports / technology',
         'Trade and technology developments may affect Indian exporters and IT demand.'),
        (('inflation', 'cpi', 'rbi', 'monetary'), 'Inflation / monetary policy',
         'Inflation developments may change rate expectations and interest-sensitive sector conditions.'),
    ]
    return [{'channel': channel, 'interpretation': explanation,
             'evidence_type': 'POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION'}
            for words, channel, explanation in rules if any(word in text for word in words)]
