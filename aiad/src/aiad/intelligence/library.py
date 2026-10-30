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
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

LIBRARY_DOCS = 3          # documents sent with one question (prompt budget: ~3 x 300 characters)
EXCERPT_CHARS = 220       # characters of each document's best passage
# MIA's own records: the desk evidence already carries them, so the library adds news and notes only
SKIP_TYPES = frozenset({"orchestrator_decision", "orchestrator_review", "orchestrator_daily_report"})
NOTE = ("Related stored news and notes from the knowledge library (background only: not MIA's evidence, not advice). "
        "When you use one, name its title and date.")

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


def _when(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def library_item(item: dict, now: datetime) -> bool:
    """The ONE library rule (T-2478): news and notes only, never MIA's own records, never a future-dated story. The
    desk (``retrieve``) and the client search's ``news_only`` switch (Ask MarketMind's facts card) both use it."""
    published = _when(item.get("publishedAt"))
    return item.get("sourceType") not in SKIP_TYPES and not (published and published > now)


# The news collector tags an index story NIFTY50 / NIFTYBANK, while a question names NIFTY or BANKNIFTY (T-2485).
_TAG_ALIASES = {"NIFTY": ("NIFTY50",), "NIFTY 50": ("NIFTY50",), "BANKNIFTY": ("NIFTYBANK",),
                "BANK NIFTY": ("NIFTYBANK",), "NIFTY BANK": ("NIFTYBANK",)}
_TEXT_ALIASES = {"NIFTY50": ("NIFTY 50",), "NIFTYBANK": ("BANK NIFTY",), "BANKNIFTY": ("BANK NIFTY",)}


def find_documents(search: Search, symbol: str, now: datetime, want: int, per: int = 8) -> list[dict]:
    """The ONE library matching rule (T-2485): documents tagged with the symbol (or its tag alias) first, then ones
    that merely mention it in their text (a story naming 'Nifty' but tagged otherwise). Library rule applied."""
    found: list[dict] = []
    tags = (symbol, *_TAG_ALIASES.get(symbol, ()))
    texts = (symbol, *_TEXT_ALIASES.get(symbol, ()))
    for text, kwargs in [(t, {"symbol": t}) for t in tags] + [(t, {}) for t in texts]:
        for item in (search(text, limit=per, **kwargs).get("results") or []):
            if not library_item(item, now) or any(f["documentId"] == item.get("documentId") for f in found):
                continue
            found.append(item)
        if len(found) >= want:
            break
    return found


def retrieve(evidence: Any, search: Search, now: datetime) -> tuple[list[dict], list[dict], dict]:
    """(library section for the prompt, sources for the result, retrieval facts). Never raises."""
    symbol = subject_symbol(evidence)
    if not symbol:
        return [], [], {"used": False, "count": 0, "reason": "the question names no stock or index"}
    try:
        found = find_documents(search, symbol, now, LIBRARY_DOCS)
    except Exception as exc:  # noqa: BLE001 - a locked or missing store is a stated gap, never a failed answer
        return [], [], {"used": False, "count": 0, "symbol": symbol, "reason": f"library search failed ({type(exc).__name__})"}
    # the most relevant LIBRARY_DOCS, shown newest first (a trader reads the latest news first)
    found = sorted(found[:LIBRARY_DOCS], key=lambda i: _when(i.get("publishedAt")) or datetime.min.replace(tzinfo=UTC),
                   reverse=True)
    if not found:
        return [], [], {"used": False, "count": 0, "symbol": symbol, "reason": f"no library document about {symbol}"}
    library, sources = [], []
    for item in found:
        cite = (item.get("citations") or [{}])[0]
        library.append({"title": str(item.get("title") or "")[:160], "published": item.get("publishedAt") or None,
                        "source": item.get("sourceName") or item.get("sourceType"),
                        "excerpt": str(cite.get("excerpt") or "")[:EXCERPT_CHARS]})
        sources.append({"title": str(item.get("title") or "")[:200], "published_at": item.get("publishedAt") or None,
                        "source_type": item.get("sourceType"), "source_name": item.get("sourceName") or None,
                        "url": item.get("url") or None, "document_id": item.get("documentId")})
    return library, sources, {"used": True, "count": len(sources), "symbol": symbol}
