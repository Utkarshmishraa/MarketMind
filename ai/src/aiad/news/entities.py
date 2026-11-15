"""T-3611 step 3: the one entity resolver of the news store: which listed company (or market) an article is about.

Names come from the instrument master and its aliases (aiad.news.universe: Kite's NSE/NFO lists + the curated aliases,
the same keyword map the tagger uses) and are matched by the one name rule (aiad.news.collector: whole words, longest
name first, "SBI Holdings"/"SBI Securities" another company, "NSE/BSE" the exchange; T-1485/T-1882/T-3571). A story is
tied to a stock only through this resolver's answer, never through a headline word search (T-3583).

Answers, never a guess:
  RESOLVED    one company named (in the headline; or, with no company in the headline, one in a publisher's lede)
  MULTIPLE    two or more companies named: the article is about several, so it is tied to none of them
  AMBIGUOUS   no company named, but a name two traded companies share is (universe.ambiguous_names): left unresolved
  MARKET      only an index or asset (Nifty, Sensex, gold) is named
  UNRESOLVED  nothing named
A filing names its company before the subject ("Reliance Industries Limited: Outcome of Board Meeting"), so a filing is
resolved from that part only.
"""
from __future__ import annotations

import re

from aiad.news import collector

STATUSES = ("RESOLVED", "MULTIPLE", "AMBIGUOUS", "MARKET", "UNRESOLVED")


def _asset_symbols() -> frozenset[str]:
    from aiad.news import universe
    return frozenset(symbol for _, symbol in universe._asset_names())


def _named(text: str, keyword_map: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """(companies, markets) named in `text`, in reading order."""
    assets = _asset_symbols()
    symbols = collector.symbols_named(text, keyword_map)
    return [s for s in symbols if s not in assets], [s for s in symbols if s in assets]


def _shared(text: str, ambiguous: list[str] | None) -> list[str]:
    low = collector._normalize(collector.mask_exchange_mentions(text))
    return [n for n in ambiguous or [] if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low)]


def resolve(headline: str, lede: str, keyword_map: list[tuple[str, str]], *, ambiguous: list[str] | None = None,
            filing: bool = False, google: bool = False) -> dict:
    """{status, symbol, candidates, where, confidence} for one article version. Deterministic."""
    if filing:
        headline, lede = (headline.split(":", 1)[0] if ":" in headline else headline), ""
    texts = [("headline", headline, "high")]
    if not google and lede:   # a Google item's description is other outlets' headlines (T-1882), never its lede
        texts.append(("summary", lede, "medium"))
    markets: list[str] = []
    for where, text, confidence in texts:
        companies, named_markets = _named(text, keyword_map)
        markets += [m for m in named_markets if m not in markets]
        if len(companies) == 1:
            return {"status": "RESOLVED", "symbol": companies[0], "candidates": companies, "where": where,
                    "confidence": confidence}
        if len(companies) > 1:
            return {"status": "MULTIPLE", "symbol": None, "candidates": companies, "where": where, "confidence": None}
    shared = [n for _, text, _ in texts for n in _shared(text, ambiguous)]
    if shared:
        return {"status": "AMBIGUOUS", "symbol": None, "candidates": list(dict.fromkeys(shared)), "where": None,
                "confidence": None}
    if markets:
        return {"status": "MARKET", "symbol": None, "candidates": markets, "where": None, "confidence": None}
    return {"status": "UNRESOLVED", "symbol": None, "candidates": [], "where": None, "confidence": None}
