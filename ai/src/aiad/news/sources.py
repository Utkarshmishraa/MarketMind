"""News source configuration (T-1159: moved with the collector from core's server `market_feed.py` / `market_config.py`).

The publisher list, Google RSS queries, keyword -> NSE symbol map and topic rules are the server's, copied verbatim so
the ai collector tags stories exactly as the server did. T-2775: the stock names now come from the traded universe
(`aiad.news.universe`: every Kite F&O stock by its company name, written to news_universe.json, keys
`keyword_ticker_map`, `india_feed_queries`); without that file the static lists below are used, and the static map's
stock entries are the curated aliases the universe keeps for traded symbols.
"""
from __future__ import annotations

import json
import re
import urllib.parse


def google_rss_url(query: str, hl: str, gl: str, ceid: str) -> str:
    encoded = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={encoded}&hl={hl}&gl={gl}&ceid={ceid}"


# Direct RSS feeds from major Indian financial news publishers (India-first coverage).
# T-3108 (checked 12 Nov 2026 ~01:45 IST from the dev machine, a plain RSS reader, no bypass of any refusal):
# - Economic Times: the old .../rss.cms section URLs answer an HTML page (no feed). The URLs below are the ones ET lists
#   on https://economictimes.indiatimes.com/rss.cms (Markets, Stocks, Economy; 50 items each, valid XML). That page:
#   "ET grants you permission to only access and make personal use of its RSS feeds"; MarketMind is the owner's
#   personal decision support (no public distribution, owner 30 Oct), each story links back to ET.
# - Moneycontrol (www.moneycontrol.com) and Zee Business (zeebiz.com): HTTP 403 to the feed AND to robots.txt for a
#   plain reader: a refusal, so they are not read (no other user agent, no proxy).
# - Financial Express: https://www.financialexpress.com/feed/ answers 410 Gone and the section .../feed/ URLs an HTML
#   page that is not XML: FE no longer publishes RSS, so it is not read.
INDIAN_DIRECT_RSS: list[dict] = [
    {"id": "et-markets",     "name": "Economic Times Markets",     "url": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",      "region": "IN"},
    {"id": "et-stocks",      "name": "Economic Times Stocks",      "url": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",  "region": "IN"},
    {"id": "et-biz",         "name": "Economic Times Business",    "url": "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms", "region": "IN"},
    {"id": "bs-markets",     "name": "Business Standard Markets",  "url": "https://www.business-standard.com/rss/markets-106.rss",                      "region": "IN"},
    {"id": "bs-companies",   "name": "Business Standard Companies","url": "https://www.business-standard.com/rss/companies-101.rss",                    "region": "IN"},
    {"id": "mint-markets",   "name": "Mint Markets",               "url": "https://www.livemint.com/rss/markets",                                       "region": "IN"},
    {"id": "mint-companies", "name": "Mint Companies",             "url": "https://www.livemint.com/rss/companies",                                     "region": "IN"},
    {"id": "bl-markets",     "name": "Business Line Markets",      "url": "https://www.thehindubusinessline.com/markets/feeder/default.rss",             "region": "IN"},
    {"id": "bl-stocks",      "name": "Business Line Stocks",       "url": "https://www.thehindubusinessline.com/markets/stock-markets/feeder/default.rss","region": "IN"},
    {"id": "ndtv-profit",    "name": "NDTV Profit",                "url": "https://feeds.feedburner.com/ndtvprofit-latest",                             "region": "IN"},
]

# T-3099: feeds of a whole news site, not of a markets section: their stories count as market news only with a market
# subject (aiad.news.grouping.is_not_news; measured 6 Nov: NDTV Profit's "latest" also carries film and sport).
GENERAL_FEEDS = frozenset({"ndtv-profit"})

# Keyword -> NSE symbol fallback (server market_config._STATIC_KEYWORD_MAP)
STATIC_KEYWORD_MAP: list[tuple[str, str]] = [
    ("reliance industries", "RELIANCE"), ("reliance", "RELIANCE"),
    ("hdfc bank", "HDFCBANK"), ("icici bank", "ICICIBANK"),
    ("axis bank", "AXISBANK"), ("kotak bank", "KOTAKBANK"), ("kotak mahindra bank", "KOTAKBANK"),
    ("indusind bank", "INDUSINDBK"), ("bank of baroda", "BANKBARODA"),
    ("state bank of india", "SBIN"), ("sbi", "SBIN"),
    ("infosys", "INFY"), ("tcs", "TCS"), ("wipro", "WIPRO"),
    ("hcltech", "HCLTECH"), ("ltimindtree", "LTIM"),
    ("tech mahindra", "TECHM"), ("l&t", "LT"), ("lt", "LT"),
    ("bharti airtel", "BHARTIARTL"), ("adani enterprises", "ADANIENT"),
    ("adani ports", "ADANIPORTS"), ("adani power", "ADANIPOWER"),
    ("power grid", "POWERGRID"), ("ntpc", "NTPC"), ("ongc", "ONGC"),
    ("coal india", "COALINDIA"),
    ("maruti", "MARUTI"), ("mahindra", "M&M"), ("m&m", "M&M"),
    # T-4218 (live 19 Nov 2026: the NSE filing of "Mahindra & Mahindra Financial Services Limited" shown under M&M): the
    # instrument list abbreviates that company's name ("MAHINDRA & MAHINDRA FIN SERV"), so its full name did not match
    # and "mahindra & mahindra" (M&M) took the story. Its names, for M&MFIN while it is traded; OTHER_NAMES blocks them
    # when it is not.
    ("mahindra & mahindra financial services", "M&MFIN"), ("mahindra finance", "M&MFIN"),
    ("m&m financial services", "M&MFIN"), ("m&m finance", "M&MFIN"),
    # T-4149 (19 Nov news batch): Kite abbreviates Max Healthcare Institute's name, so its stories matched nothing
    ("max healthcare", "MAXHEALTH"),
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
    # T-2775: Zomato Ltd is now Eternal Ltd (NSE symbol ETERNAL); "zomato" stays its brand alias, used by the traded
    # universe only while ETERNAL is on the Kite F&O list. TATAMOTORS no longer trades (demerged): its names come
    # from the Kite list's company names now, never a hand-made alias.
    ("zomato", "ETERNAL"), ("nykaa", "FSN"), ("paytm", "PAYTM"),
    ("irfc", "IRFC"), ("irctc", "IRCTC"),
    # Indices & global
    ("nifty 50", "NIFTY50"), ("nifty", "NIFTY50"),
    ("bank nifty", "NIFTYBANK"), ("nifty bank", "NIFTYBANK"), ("banknifty", "NIFTYBANK"), ("sensex", "SENSEX"),
    ("india vix", "INDIAVIX"), ("nifty midcap", "NIFTYMID"),
    # T-4084: the other indices MarketMind follows, tagged by their F&O root (shared.contracts.kite_names.INDEX_LABELS in
    # core) so a story about them is found by that name; the longest name wins its words ("nifty midcap select" is not
    # also "nifty midcap" or "nifty").
    ("finnifty", "FINNIFTY"), ("fin nifty", "FINNIFTY"), ("nifty financial services", "FINNIFTY"),
    ("nifty fin service", "FINNIFTY"), ("midcpnifty", "MIDCPNIFTY"), ("nifty midcap select", "MIDCPNIFTY"),
    ("midcap nifty", "MIDCPNIFTY"), ("nifty next 50", "NIFTYNXT50"), ("nifty next fifty", "NIFTYNXT50"),
    ("bankex", "BANKEX"),
    ("dow jones", "DJI"), ("s&p 500", "SPX"),
    ("nasdaq", "NDX"), ("vix", "VIX"),
    ("brent", "BRENT"), ("wti", "WTI"),
    ("gold", "XAUUSD"), ("silver", "XAGUSD"),
    ("copper", "COPPER"), ("dollar index", "DXY"), ("fed", "DXY"),
]

# T-3814 (owner 17 Nov 2026: "Kotak Mahindra Asset Management" shown under M&M, "SBI Clerk result" under SBIN): names of
# OTHER people, groups and things that contain a stock's short name. Matched by the one name rule like any name (whole
# words, longest first), they take their words and tag nothing. Listed companies outside the traded universe come from
# the instrument list itself (aiad.news.universe.other_names: "Mahindra Logistics", "SML Mahindra"); this list holds only
# what no instrument list names.
# T-3946 (live 19 Nov): "The Reserve Bank of India may raise rates" in a growth story's lede tagged BANKINDIA ("bank of
# india" inside the central bank's name; the same for the other "... Bank of India" names no F&O list holds); "Shares
# of NSE surge" took BSE from its lede (the unlisted exchange is the headline's subject); "SBI arrests two men in email
# scam" is North Carolina's State Bureau of Investigation; "Mahindra Logistics shares plunge" was still under M&M with
# a current name list (the instrument list's own name of that company did not block it), so it is named here too.
OTHER_NAMES: list[str] = ["anand mahindra", "kotak mahindra", "sbi clerk", "sbi po",
                          "reserve bank of india", "central bank of india", "exim bank of india",
                          "export-import bank of india", "export import bank of india",
                          "small industries development bank of india",
                          "nse", "national stock exchange",
                          "state bureau of investigation", "sbi arrests", "sbi agents", "sbi investigation",
                          "sbi investigating", "sbi investigates", "north carolina sbi",
                          "japan's sbi", "japan’s sbi", "sbi shinsei", "sbi vc trade", "sbi remit", "sbi sumishin",
                          "sbi digital asset",
                          "mahindra logistics",
                          "mahindra & mahindra financial services", "mahindra finance", "m&m financial services",
                          "m&m finance", "mahindra & mahindra financial", "mahindra & mahindra fin"]

# T-3814 reopened (live 19 Nov 2026: SBIN led with "South Korea's Samsung SDI to Roll Out AI Diagnostics 'SBI' Across
# SBB ESS Line" and held "SBI headquarters expansion in Raleigh"): a stock's short name that another body elsewhere
# also goes by, with the words that say a story is about that other body (Samsung SDI's battery diagnostics product;
# North Carolina's State Bureau of Investigation, seated in Raleigh). With one of them in the text the short name tags
# nothing; the company's full name still does. Japan's SBI group is named by its own phrases in OTHER_NAMES instead,
# because the bank's own stories name Japan too.
NAME_ELSEWHERE: dict[str, list[str]] = {"sbi": ["samsung sdi", "north carolina", "raleigh",
                                                 # T-4149 ("SBI to Test Stablecoin": Japan's SBI Holdings, a crypto and
                                                 # fintech group; the bank's own stories name none of these)
                                                 "stablecoin", "xrp", "ripple"]}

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


_cache: dict[str, tuple] = {}


def _universe() -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """The keyword map, India queries and the names traded companies share (T-3611): the traded-universe file (T-2775, aiad.news.universe: AIAD_NEWS_UNIVERSE_FILE,
    else <ai data dir>/news_universe.json) when present and valid, else the static lists. Re-read only when the file
    changes (every news read re-checks its tags). T-3814: the map ends with the other entities' names (name, ""), which
    tag nothing (collector._matches)."""
    from aiad.news import universe
    path = universe.path()
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_mtime_ns, stat.st_size)
        if _cache.get("stamp") == stamp:
            return _cache["value"]
        data = json.loads(path.read_text(encoding="utf-8"))
        # T-1631: the builders write no first-word shorthands ("indian", "bank"); the list is trusted.
        keywords = [(str(k).strip().lower(), str(v).strip()) for k, v in data["keyword_ticker_map"]
                    if str(k).strip() and str(v).strip()]
        queries = [str(q) for q in data["india_feed_queries"] if str(q).strip()]
        shared = [str(k).strip().lower() for k in data.get("ambiguous_names") or [] if str(k).strip()]
        if keywords and queries:
            value = (keywords + other_name_pairs(keywords, data.get("other_names") or []), queries, shared)
            _cache.update(stamp=stamp, value=value)
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return list(STATIC_KEYWORD_MAP) + other_name_pairs(STATIC_KEYWORD_MAP, []), list(DEFAULT_INDIA_QUERIES), []


def other_name_pairs(keywords: list[tuple[str, str]], listed: list) -> list[tuple[str, str]]:
    """T-3814: (name, "") for every other entity's name (the instrument list's, then OTHER_NAMES) that is not itself a
    stock's name: a blocker of the one name rule."""
    taken = {k for k, _ in keywords}
    names = [str(n).strip().lower() for n in [*listed, *OTHER_NAMES] if str(n).strip()]
    return [(n, "") for n in dict.fromkeys(names) if n not in taken]


def keyword_ticker_map() -> list[tuple[str, str]]:
    return _universe()[0]


def ambiguous_names() -> list[str]:
    """T-3611: names two or more traded companies share (the universe file); none with the static list."""
    return _universe()[2]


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


def _words(pattern: str) -> re.Pattern:
    return re.compile(rf"(?<![a-z0-9])(?:{pattern})(?![a-z0-9])")


# T-3968 (News > India, 17 Nov: "Australia sells A$6 billion of new 2057 Treasury bond" and "JGB yields climb ..." under
# "India effect"): the channel words were searched as letters anywhere in the text ("trade" in "traders", "oil" in
# "turmoil"), and any country's bond or yield counted as the rates channel. They are whole words now; a treasury or a
# yield is the channel only when the story names the United States, and a dollar only when it is not another country's.
_US_NAMED = _words(r"us|u\.s\.?|united states|america|american")
_US_DEBT = _words(r"treasury|treasuries|yields?")
_DOLLAR = re.compile(r"(?<![a-z0-9])(?<!australian )(?<!canadian )(?<!new zealand )(?<!singapore )(?<!hong kong )"
                     r"(?<!taiwan )dollars?(?![a-z0-9])")
_CHANNELS = [
    (_words(r"oil|oils|brent|opec|shipping|middle east"), 'Energy / transport',
     'Oil and freight changes may affect India’s import bill, inflation, airlines and energy margins.'),
    (_words(r"fed|federal reserve|fomc|ecb|interest rates?|dollar index|dxy"), 'Rates / currency / capital flows',
     'Global rates and the dollar may affect the rupee, foreign flows and valuation pressure.'),
    (_words(r"china|pmi|copper|steel"), 'Metals / global demand',
     'Changes in global demand may affect Indian metal producers and commodity input costs.'),
    (_words(r"tariffs?|trade|semiconductors?|technology|nasdaq"), 'Exports / technology',
     'Trade and technology developments may affect Indian exporters and IT demand.'),
    (_words(r"inflation|cpi|rbi|monetary"), 'Inflation / monetary policy',
     'Inflation developments may change rate expectations and interest-sensitive sector conditions.'),
]


# T-4289 (News > World, 20 Nov: "India effect - 86 stories" of 120, among them "Greene Blames Loose BOE Policy", "British
# Pound to Euro Forecast" and a US IPO): a channel word such as trade, steel, fed or technology is in nearly every global
# story, so the tag told nothing. A channel is now claimed only when the story's own headline or lede STATES the link: an
# Indian name (the country, the rupee, an index, the central bank, the market regulator, a traded Indian company).
_INDIA_TERMS = (r"india|indian|indians|rupee|inr|nifty|sensex|bse|nse|rbi|sebi|irdai|pfrda|mumbai|delhi|new delhi|"
                r"dalal street|gift city|union budget|sitharaman|modi|niti aayog|fiis?|fpis?|dii|diis")
# the keyword map also tags global benchmarks and commodities ("brent", "copper", "nasdaq", "fed"): not Indian names
_GLOBAL_TICKERS = frozenset({"DJI", "SPX", "NDX", "VIX", "BRENT", "WTI", "XAUUSD", "XAGUSD", "COPPER", "DXY"})
_INDIA_NAME_MIN = 5          # shorter company aliases ("lt", "sbi") are too common as words to count as a stated link
_india_link_cache: dict = {}


def _india_link() -> re.Pattern:
    """The whole-word pattern of an Indian reference: the fixed terms plus the traded Indian companies' names (the
    universe's keyword map; the other entities' names it carries have no ticker and are left out)."""
    keywords = _universe()[0]
    ambiguous = set(_universe()[2])
    names = tuple(sorted({k for k, ticker in keywords if ticker and ticker not in _GLOBAL_TICKERS
                          and len(k) >= _INDIA_NAME_MIN and k not in ambiguous}))
    cached = _india_link_cache.get("value")
    if cached is None or cached[0] != names:
        pattern = _words(_INDIA_TERMS + ("|" + "|".join(re.escape(n) for n in names) if names else ""))
        _india_link_cache["value"] = cached = (names, pattern)
    return cached[1]


# Conditional transmission channels, not claimed causes or trade signals (moved from server news_context.py).
def india_channels(title, description=''):
    text = re.sub(r"\s+", " ", f"{title} {description}".lower())
    if not _india_link().search(text):
        return []   # T-4289: no stated Indian link, no India effect

    def named(pattern: re.Pattern, channel: str) -> bool:
        if pattern.search(text):
            return True
        return channel.startswith('Rates') and bool(_DOLLAR.search(text) or (_US_DEBT.search(text) and _US_NAMED.search(text)))

    return [{'channel': channel, 'interpretation': explanation,
             'evidence_type': 'POSSIBLE_TRANSMISSION_NOT_PROVEN_CAUSATION'}
            for pattern, channel, explanation in _CHANNELS if named(pattern, channel)]
