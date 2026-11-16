"""The knowledge library behind desk answers (T-2143, owner 29 Oct: "RAG is not visible and not used to give better
analysis").

Root cause: ai's knowledge store (news, core decision evidence and reviews, ~26 k documents) was filled every few
minutes, but no answer task read it: ``market/answer_question`` (Desk explain, ask and debrief) and
``market/explain_decision`` sent the model only core's evidence, and only the server's research chat searched the
store. Now a desk question about one stock or index retrieves up to LIBRARY_DOCS related library documents (news and
notes; core's own records are already in the evidence) and sends them as a labelled ``library`` section, and the
result names every document sent (title, date, source) so the Desk shows them. The library is background, never core's
evidence or advice; every figure in the answer is still checked against what was sent. Nothing here reads a
credential, and a failed search is stated in the result, never hidden.

T-2493 (Desk answers 29 Oct: ITC got "ITC Hotels" stories, CGPOWER got budget stories, one title twice, a 9-year-old
story): a document is a source for a stock only when its headline or excerpt NAMES that company (``about``), one story
is sent once (``store.same_story``), and stories older than LIBRARY_MAX_AGE_DAYS are left out unless the question asks
for history. The library is explanation only: no core decision, gate, sizing or alert path reads it
(tests/ops/architecture/test_t2493_rag_never_decides.py).

T-2453 (owner D5, 30 Oct): an Ask question may name several stocks or indices ("Compare TATAMOTORS and Maruti"):
each named one gets library stories (``retrieve_for``: up to LIBRARY_SYMBOLS, taken in turn so each has a slot, one
story once), and a question naming none reads the market's own stories (the NIFTY 50's) instead of none. The library
stays keyword-based: nomic-embed-text is on the PC since 6 Nov (T-3109, news stories only, docs/OPERATIONS.md 8a), but a question
embedded just before Qwen answers would evict Qwen while this PC's Ollama holds one model, so this waits for that setting.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from aiad.knowledge.store import RETIRED_SOURCE_TYPES, same_story
from aiad.news import collector, sources

LIBRARY_DOCS = 3          # documents sent with one question (prompt budget: ~3 x 300 characters)
# T-2453: stocks or indices one question draws stories for. Reason: LIBRARY_DOCS stories are sent in all, so three
# names get one slot each; a fourth name would get none. MARKET_SYMBOL: a question naming none reads the index's stories.
LIBRARY_SYMBOLS = 3
MARKET_SYMBOL = "NIFTY"
EXCERPT_CHARS = 220       # characters of each document's best passage
# core's own records: the desk evidence already carries them, so the library adds news and notes only; the retired
# NIFTY engine's records (T-2144) are never a source
SKIP_TYPES = frozenset({"orchestrator_review", *RETIRED_SOURCE_TYPES})
# T-2493 news age limit for Desk / Ask sources. Reason: measured 29 Oct on 187 Desk answers, sources had a median age of
# 10.9 days and p90 15 days, with one story 3,390 days old; 30 days keeps the p90 with room and drops stale and
# misdated feed items (docs/reviews/2026-10-31-rag-research.md E.3, J-2). UNCALIBRATED: no answer-quality study yet.
# AIAD_LIBRARY_MAX_AGE_DAYS overrides it on a machine; a question that asks for history ignores it.
LIBRARY_MAX_AGE_DAYS = max(1, int(os.environ.get("AIAD_LIBRARY_MAX_AGE_DAYS", "30") or 30))
NOTE = ("Related stored news and notes from the knowledge library (background only: not the ideas service's evidence, not advice). "
        "When you use one, name its title and date.")
_HISTORY_WORDS = re.compile(r"\b(history|historical|historically|past (?:year|years|months)|last year|years ago|"
                            r"in (?:19|20)\d\d|since (?:19|20)\d\d|long[- ]term)\b", re.I)

Search = Callable[..., dict]


def subject_symbol(evidence: Any) -> str | None:
    """The stock or index the question is about: the explained idea, else the row the user has open."""
    if not isinstance(evidence, dict):
        return None
    focus = evidence.get("focus") if isinstance(evidence.get("focus"), dict) else {}
    for holder in (evidence.get("idea"), focus.get("idea"), focus, focus.get("decision")):
        if isinstance(holder, dict):
            value = holder.get("symbol") or holder.get("instrument")
            if isinstance(value, str) and value.strip():
                return value.strip().upper()
    return None


def asks_for_history(question: str | None) -> bool:
    """True when a question asks about the past (then older stories may be sources)."""
    return bool(_HISTORY_WORDS.search(str(question or "")))


def _when(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def library_item(item: dict, now: datetime, *, history: bool = False) -> bool:
    """The ONE library rule (T-2478, T-2493): news and notes only, never core's own records or the retired engine's,
    never a future-dated story, and no story older than LIBRARY_MAX_AGE_DAYS unless `history`. The desk (``retrieve``)
    and the client search's ``news_only`` switch (Ask MarketMind's facts card) both use it."""
    published = _when(item.get("publishedAt"))
    if item.get("sourceType") in SKIP_TYPES or (published and published > now):
        return False
    return history or not published or published >= now - timedelta(days=LIBRARY_MAX_AGE_DAYS)


# The news collector tags an index story NIFTY50 / NIFTYBANK, while a question names NIFTY or BANKNIFTY (T-2485).
_TAG_ALIASES = {"NIFTY": ("NIFTY50",), "NIFTY 50": ("NIFTY50",), "BANKNIFTY": ("NIFTYBANK",),
                "BANK NIFTY": ("NIFTYBANK",), "NIFTY BANK": ("NIFTYBANK",)}
_TEXT_ALIASES = {"NIFTY50": ("NIFTY 50",), "NIFTYBANK": ("BANK NIFTY",), "BANKNIFTY": ("BANK NIFTY",)}


def _names(symbol: str) -> list[tuple[str, str]]:
    """The instrument list's names (the news universe file, else the static list) plus the symbol itself."""
    return [*sources.keyword_ticker_map(), (symbol.lower(), symbol)]


def about(item: dict, symbol: str, names: list[tuple[str, str]] | None = None) -> bool:
    """T-2493: the story NAMES the company (or index): its headline or best passages name the symbol or one of its
    names as whole words, and not as part of another company's name ("ITC Hotels" is not ITC). A stored tag alone
    is not enough (CGPOWER got budget stories through a wrong tag)."""
    text = " ".join([str(item.get("title") or "")] + [str(c.get("excerpt") or "") for c in item.get("citations") or []])
    named = set(collector.symbols_named(text, names if names is not None else _names(symbol)))
    return bool(named & {symbol, *_TAG_ALIASES.get(symbol, ())})


def find_documents(search: Search, symbol: str, now: datetime, want: int, per: int = 8, *,
                   history: bool = False) -> list[dict]:
    """The ONE library matching rule (T-2485, T-2493): documents tagged with the symbol (or its tag alias) first, then
    ones that merely mention it in their text (a story naming 'Nifty' but tagged otherwise). Every one must pass the
    library rule, name the company, and be a different story from those already found."""
    found: list[dict] = []
    names = _names(symbol)
    tags = (symbol, *_TAG_ALIASES.get(symbol, ()))
    texts = (symbol, *_TEXT_ALIASES.get(symbol, ()))
    for text, kwargs in [(t, {"symbol": t}) for t in tags] + [(t, {}) for t in texts]:
        for item in (search(text, limit=per, **kwargs).get("results") or []):
            if not library_item(item, now, history=history) or not about(item, symbol, names):
                continue
            if any(f["documentId"] == item.get("documentId") or same_story(f, item) for f in found):
                continue
            found.append(item)
        if len(found) >= want:
            break
    return found


_CAPS_WORD = re.compile(r"\b[A-Z][A-Z0-9&-]{1,29}\b")


def named_symbols(text: str | None) -> list[str]:
    """T-2453: the stocks and indices a question names, in reading order: by company or index name (the one
    name-matching rule, collector.symbols_named) or by an exact symbol written in capitals ("TATAMOTORS"). A bare symbol
    in lower case is a plain word ("tatamotors" is not read); it counts only where it is also a company's name ("itc")."""
    text = str(text or "")
    names = sources.keyword_ticker_map()
    tickers = {t for _, t in names} | set(_TAG_ALIASES)
    in_caps = [(w.lower(), w) for w in _CAPS_WORD.findall(text) if w in tickers]
    found = collector.symbols_named(text, names) + [s for _, s in in_caps]
    by_place = sorted(dict.fromkeys(found), key=lambda s: _first_place(text, s, names))
    return list(dict.fromkeys(_ONE_NAME.get(s, s) for s in by_place))   # "Nifty 50" and NIFTY are one index


# the news tags of an index and the name a question uses for it are one subject (inverse of _TAG_ALIASES)
_ONE_NAME = {"NIFTY50": "NIFTY", "NIFTYBANK": "BANKNIFTY"}


def _first_place(text: str, symbol: str, names: list[tuple[str, str]]) -> int:
    lower = text.lower()
    places = [lower.find(n) for n, t in names if t == symbol] + [text.find(symbol)]
    return min((p for p in places if p >= 0), default=len(text))


def ask_symbols(subject: str | None, question: str | None) -> tuple[list[str], bool]:
    """T-2453: (the symbols an Ask question draws library stories for, market-wide): the subject first, then the
    others the question names, at most LIBRARY_SYMBOLS; none named = the market's own stories (MARKET_SYMBOL)."""
    picked = list(dict.fromkeys([*([subject] if subject else []), *named_symbols(question)]))[:LIBRARY_SYMBOLS]
    return (picked, False) if picked else ([MARKET_SYMBOL], True)


def retrieve(evidence: Any, search: Search, now: datetime, *, history: bool = False) -> tuple[list[dict], list[dict], dict]:
    """(library section for the prompt, sources for the result, retrieval facts) for the Desk's one subject."""
    symbol = subject_symbol(evidence)
    if not symbol:
        return [], [], {"used": False, "count": 0, "reason": "the question names no stock or index"}
    return retrieve_for([symbol], search, now, history=history)


def retrieve_for(symbols: list[str], search: Search, now: datetime, *, history: bool = False,
                 market: bool = False) -> tuple[list[dict], list[dict], dict]:
    """(library section, sources, retrieval facts) for one or more stocks or indices (T-2453). Each symbol's stories
    are found by the one matching rule (find_documents); they are taken in turn (each symbol's best first, so every
    named one has a slot), one story once, LIBRARY_DOCS in all, shown newest first. ``market``: the symbols stand
    for the whole market (a question naming none). Never raises."""
    facts: dict[str, Any] = {"symbol": symbols[0] if symbols else None,   # the Desk's one subject keeps its shape
                             **({"symbols": list(symbols)} if len(symbols) > 1 else {}),
                             **({"scope": "market"} if market else {})}
    try:
        per = [find_documents(search, s, now, LIBRARY_DOCS, history=history) for s in symbols]
    except Exception as exc:  # noqa: BLE001 - a locked or missing store is a stated gap, never a failed answer
        return [], [], {"used": False, "count": 0, **facts, "reason": f"library search failed ({type(exc).__name__})"}
    found: list[dict] = []
    for rank in range(LIBRARY_DOCS):
        for docs in per:
            if rank < len(docs) and len(found) < LIBRARY_DOCS and not any(
                    f["documentId"] == docs[rank].get("documentId") or same_story(f, docs[rank]) for f in found):
                found.append(docs[rank])
    # the most relevant LIBRARY_DOCS, shown newest first (a trader reads the latest news first)
    found = sorted(found, key=lambda i: _when(i.get("publishedAt")) or datetime.min.replace(tzinfo=UTC), reverse=True)
    if not found:
        window = "" if history else f" from the last {LIBRARY_MAX_AGE_DAYS} days"
        what = "the market" if market else " or ".join(symbols)
        return [], [], {"used": False, "count": 0, **facts, "reason": f"no library document about {what}{window}"}
    library, sources_out = [], []
    for item in found:
        cite = (item.get("citations") or [{}])[0]
        library.append({"title": str(item.get("title") or "")[:160], "published": item.get("publishedAt") or None,
                        "source": item.get("sourceName") or item.get("sourceType"),
                        "excerpt": str(cite.get("excerpt") or "")[:EXCERPT_CHARS]})
        sources_out.append({"title": str(item.get("title") or "")[:200], "published_at": item.get("publishedAt") or None,
                            "source_type": item.get("sourceType"), "source_name": item.get("sourceName") or None,
                            "url": item.get("url") or None, "document_id": item.get("documentId")})
    return library, sources_out, {"used": True, "count": len(sources_out), **facts}
