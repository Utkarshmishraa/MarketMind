"""The knowledge library behind desk answers (T-2143, owner 29 Oct: "RAG is not visible and not used to give better
analysis").

Root cause: AIAD's knowledge store (news, MIA decision evidence and reviews, ~26 k documents) was filled every few
minutes, but no answer task read it: ``market/answer_question`` (Desk explain, ask and debrief) and
``market/explain_decision`` sent the model only MIA's evidence, and only the server's research chat searched the
store. Now a desk question about one stock or index retrieves up to LIBRARY_DOCS related library documents (news and
notes; MIA's own records are already in the evidence) and sends them as a labelled ``library`` section, and the
result names every document sent (title, date, source) so the Desk shows them. The library is background, never MIA's
evidence or advice; every figure in the answer is still checked against what was sent. Nothing here reads a
credential, and a failed search is stated in the result, never hidden.

T-2493 (Desk answers 29 Oct: ITC got "ITC Hotels" stories, CGPOWER got budget stories, one title twice, a 9-year-old
story): a document is a source for a stock only when its headline or excerpt NAMES that company (``about``), one story
is sent once (``store.same_story``), and stories older than LIBRARY_MAX_AGE_DAYS are left out unless the question asks
for history. The library is explanation only: no MIA decision, gate, sizing or alert path reads it
(tests/ops/architecture/test_t2493_rag_never_decides.py).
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
EXCERPT_CHARS = 220       # characters of each document's best passage
# MIA's own records: the desk evidence already carries them, so the library adds news and notes only; the retired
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
    """The ONE library rule (T-2478, T-2493): news and notes only, never MIA's own records or the retired engine's,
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


def retrieve(evidence: Any, search: Search, now: datetime, *, history: bool = False) -> tuple[list[dict], list[dict], dict]:
    """(library section for the prompt, sources for the result, retrieval facts). Never raises."""
    symbol = subject_symbol(evidence)
    if not symbol:
        return [], [], {"used": False, "count": 0, "reason": "the question names no stock or index"}
    try:
        found = find_documents(search, symbol, now, LIBRARY_DOCS, history=history)
    except Exception as exc:  # noqa: BLE001 - a locked or missing store is a stated gap, never a failed answer
        return [], [], {"used": False, "count": 0, "symbol": symbol, "reason": f"library search failed ({type(exc).__name__})"}
    # the most relevant LIBRARY_DOCS, shown newest first (a trader reads the latest news first)
    found = sorted(found[:LIBRARY_DOCS], key=lambda i: _when(i.get("publishedAt")) or datetime.min.replace(tzinfo=UTC),
                   reverse=True)
    if not found:
        window = "" if history else f" from the last {LIBRARY_MAX_AGE_DAYS} days"
        return [], [], {"used": False, "count": 0, "symbol": symbol, "reason": f"no library document about {symbol}{window}"}
    library, sources_out = [], []
    for item in found:
        cite = (item.get("citations") or [{}])[0]
        library.append({"title": str(item.get("title") or "")[:160], "published": item.get("publishedAt") or None,
                        "source": item.get("sourceName") or item.get("sourceType"),
                        "excerpt": str(cite.get("excerpt") or "")[:EXCERPT_CHARS]})
        sources_out.append({"title": str(item.get("title") or "")[:200], "published_at": item.get("publishedAt") or None,
                            "source_type": item.get("sourceType"), "source_name": item.get("sourceName") or None,
                            "url": item.get("url") or None, "document_id": item.get("documentId")})
    return library, sources_out, {"used": True, "count": len(sources_out), "symbol": symbol}
