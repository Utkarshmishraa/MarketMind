"""T-3611 step 3: the one entity resolver of the news store: which listed company (or market) an article is about.

Names come from the instrument master and its aliases (aiad.news.universe: Kite's NSE/NFO lists + the curated aliases,
the same keyword map the tagger uses) and are matched by the one name rule (aiad.news.collector: whole words, longest
name first, "SBI Holdings"/"SBI Securities" another company, "NSE/BSE" the exchange; T-1485/T-1882/T-3571). A story is
tied to a stock only through this resolver's answer, never through a headline word search (T-3583).

T-3738 (one symbol rule): this is also the tagger. collector.story_tags, every stored story's ``symbols`` and the
served ``entity`` all come from ``resolve``; there is no second rule. Owner 16 Nov 2026 (list articles): a list or
roundup headline ("PNB among 4 stocks", "Stocks to watch") is about the company it starts with, or about none.

Answers, never a guess:
  RESOLVED    one company named (in the headline; or, with no company in the headline, one in a publisher's lede);
              a list headline only when it starts with that company
  MULTIPLE    two or more companies named, or a list article that does not start with one: tied to none of them.
              T-3946 ("Shares of NSE surge to all-time high", its lede ending "... and BSE gets US approval", shown
              under BSE): a headline that names another entity (sources.OTHER_NAMES, the instrument list's other
              companies) and no traded company is that entity's story, so the company of its lede is a mention
  AMBIGUOUS   no company named, but a name two traded companies share is (universe.ambiguous_names): left unresolved
  MARKET      only an index or asset (Nifty, Sensex, gold) is named
  UNRESOLVED  nothing named
A filing names its company before the subject ("Reliance Industries Limited: Outcome of Board Meeting"), so a filing is
resolved from that part only. Besides the answer: ``markets`` (the index and asset tags with their evidence),
``mentions`` (every other company named, "also mentioned in") and ``list_article``.
"""
from __future__ import annotations

import re

from aiad.news import collector

STATUSES = ("RESOLVED", "MULTIPLE", "AMBIGUOUS", "MARKET", "UNRESOLVED")
MENTIONS_MAX = 8


def _asset_symbols() -> frozenset[str]:
    from aiad.news import universe
    return frozenset(symbol for _, symbol in universe._asset_names())


def _first_each(found: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]:
    """The name rule's matches (collector._scan) with each symbol once, at its first position, in reading order."""
    return sorted({t: (pos, t, name) for pos, t, name in reversed(found)}.values())


def _shared(text: str, ambiguous: list[str] | None) -> list[str]:
    low = collector._normalize(collector.mask_exchange_mentions(text))
    return [n for n in ambiguous or [] if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low)]


def _answer(status: str, symbol: str | None, candidates: list[str], where: str | None, confidence: str | None) -> dict:
    return {"status": status, "symbol": symbol, "candidates": candidates, "where": where, "confidence": confidence}


# T-3946 (live 19 Nov 2026, BSE's announcements feed: 190 "SBI ... Fund - Direct Plan - IDCW Payout: SBIMF FORTNIGHTLY
# PORTFOLIO" rows under State Bank of India): a filing whose filer is a mutual fund scheme or an ETF is the fund's, not
# its fund house's parent company or the index's it follows.
_FUND_SCHEME = re.compile(r"(?<![a-z0-9])(funds?|etfs?|fof|nfo|idcw|plans?|schemes?)(?![a-z0-9])", re.IGNORECASE)


def resolve(headline: str, lede: str, keyword_map: list[tuple[str, str]], *, ambiguous: list[str] | None = None,
            filing: bool = False, google: bool = False) -> dict:
    """{status, symbol, candidates, where, confidence, markets, mentions, list_article} for one article version.
    Deterministic."""
    if filing:
        # the filer is what stands before the subject's colon; a ratio's colon ("(60:40) ... ETF") is part of the name
        headline, lede = re.split(r":(?!\d)", headline, maxsplit=1)[0], ""
        if _FUND_SCHEME.search(headline):
            return {**_answer("UNRESOLVED", None, [], None, None), "markets": [], "mentions": [], "list_article": False}
    if google:   # a Google item's description is other outlets' headlines (T-1882), never its lede
        lede = ""
    assets = _asset_symbols()
    head_found, head_others = collector._scan(headline, keyword_map)
    head = _first_each(head_found)
    rest = ([m for m in _first_each(collector._matches(lede, keyword_map)) if m[1] not in {h[1] for h in head}]
            if lede else [])
    markets = ([{"symbol": t, "name": n, "where": "headline", "confidence": "high"} for _, t, n in head if t in assets]
               + [{"symbol": t, "name": n, "where": "summary", "confidence": "medium"} for _, t, n in rest if t in assets])
    head, rest = [h for h in head if h[1] not in assets], [m for m in rest if m[1] not in assets]
    is_list = bool(collector._LIST_HEADLINE.search(collector._normalize(headline)))
    named = [t for _, t, _ in head + rest]
    if len(head) == 1 and (not is_list or head[0][0] <= collector.SUBJECT_AT_MAX):
        answer = _answer("RESOLVED", head[0][1], [head[0][1]], "headline", "high")
    elif head:
        answer = _answer("MULTIPLE", None, [t for _, t, _ in head], "headline", None)
    elif len(rest) == 1 and not is_list and not head_others:
        answer = _answer("RESOLVED", rest[0][1], [rest[0][1]], "summary", "medium")
    elif rest:
        answer = _answer("MULTIPLE", None, [t for _, t, _ in rest], "summary", None)
    else:
        shared = list(dict.fromkeys(n for text in (headline, lede) if text for n in _shared(text, ambiguous)))
        if shared:
            answer = _answer("AMBIGUOUS", None, shared, None, None)
        elif markets:
            answer = _answer("MARKET", None, [m["symbol"] for m in markets], None, None)
        else:
            answer = _answer("UNRESOLVED", None, [], None, None)
    answer["markets"] = markets
    answer["mentions"] = [t for t in named if t != answer["symbol"]][:MENTIONS_MAX]
    answer["list_article"] = is_list or len(named) > 1
    return answer


def served(answer: dict) -> dict:
    """The resolver's answer as a story carries it (contracts.StoryEntity): status, symbol and how many companies it
    names (MULTIPLE: every company named, the list's size up to MENTIONS_MAX)."""
    status = answer["status"]
    count = 1 if status == "RESOLVED" else len(answer["mentions"]) if status == "MULTIPLE" else 0
    return {"status": status, "symbol": answer["symbol"], "companies": count,
            "list_article": bool(answer["list_article"])}
