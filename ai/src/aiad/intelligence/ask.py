"""Ask MarketMind (T-2450, owner decisions 30 Oct D1-D5; design docs/reviews/2026-10-30-app-and-ai-review.md section 3).

A question about a share, an index or the market is answered from MarketMind's own facts (sent by core, computed with no
AI: price with time and source, levels, trend, the live idea and its checks, the family backtest line, the ban list,
newest stories) and from the knowledge library (``library.retrieve``: news and notes). The answer reuses the Desk's
``market/answer_question`` capability (same prompt budget, the one output guard, the figure check, the card-state
check); here it is then split into sentences and EACH sentence is checked again (wording guard + figure check) before it
is returned. The first sentence that fails stops the answer: the reader sees "the rest was withheld ..." and never the
text itself. Every answer names its provider and model. Advice questions ("should I buy ...") get a fixed plain line
first and the answer still only describes. Nothing here places, sizes or approves a trade.

T-3045 (owner 6 Nov: an answer that repeated "no X available" per gap): facts that could not be read are not sent as
rows; they are named in ``facts_not_available``, sentences that only restate a gap are dropped, and the answer ends with
one code-written line naming them. A question about a contract gets the contract's facts and is told to lay out both
paths the owner weighs as known facts and risks, choosing neither (trade_desk.ASK_CONTRACT_RULES).

The conversation is kept in ai's own database (``ask_messages``, append-only, deleted after the retention window,
T-2502: AIAD_ASK_MESSAGES_DAYS, 30 by default), never in the browser: a few earlier
turns are sent with a follow-up so "and its news?" knows the subject.

T-3808 (owner 17 Nov: "tell me about target and sl" answered about SBIN): a card about the owner's own open positions
and live ideas (``subject: own``) is explained in two to four sentences with no library search; every sentence is tidied
(ISO times in the app's words, no stray citation markers) and a clumsy one (a facts heading leaked into the prose) is
dropped. An answer about your own trades that fails a check or is clumsy is replaced whole by sentences MarketMind
writes in code from the same figures (ask_own.template_sentences), labelled as MarketMind's, never as AI.
"""
from __future__ import annotations

import re
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from aiad.intelligence import ask_own, grounding, library, read_ledger, trade_desk
from aiad.intelligence.contracts import IntelligenceRequest, IntelligenceResult
from aiad.intelligence.safety import check_context, forbidden_content
from aiad.storage import runtime_settings

HISTORY_TURNS = 3            # earlier turns of the same conversation sent with a follow-up
HISTORY_CHARS = 400          # characters of each earlier answer sent
LABEL_TAIL = "explanation only · not advice"
NOTE = ("Ask MarketMind: the facts below were computed by MarketMind with no AI (each with its source and time). "
        "MarketMind never places orders. Answer only from these facts and the library; what could not be read is named "
        "in facts_not_available and MarketMind adds one line for it, so do not write about it.")
ADVICE_LINE = ("MarketMind describes what its data shows and never tells you what to trade; "
               "here is what the evidence shows.")
WITHHELD_WORDS = "The rest of the answer was withheld: it used trade or advice words."
WITHHELD_FIGURES = "The rest of the answer was withheld: it used figures that are not in the evidence."
_ADVICE_Q = re.compile(r"\b(should\s+(i|we)|shall\s+(i|we)|buy|sell|short|go\s+long|go\s+short|enter|exit|"
                       r"how\s+many\s+(lots|shares|units)|position\s+size|recommend|tip)\b", re.IGNORECASE)
_SYMBOL = re.compile(r"^[A-Z0-9&_.-]{1,30}$")
_ABBREV = re.compile(r"(?:\b(?:Rs|No|vs|approx|e\.g|i\.e|Mr|Ms|Dr|Ltd|Inc|Co)\.)$", re.IGNORECASE)
_CONVERSATION = re.compile(r"^[a-f0-9]{32}$")
# T-3045: a sentence that only says something could not be read (with no figure of its own)
_GAP = re.compile(r"\b(?:not\s+available|unavailable|not\s+read(?:\s+yet)?|not\s+(?:provided|included|present|given|stated)|"
                  r"(?:is|are)\s+missing|no\s+(?:[\w&-]+\s+){0,4}(?:available|data|information)|"
                  r"(?:does|do)\s+not\s+(?:contain|include|show|say|state|provide)|cannot\s+be\s+(?:determined|assessed|read))\b",
                  re.IGNORECASE)
# the plain name of each facts part in the one line of gaps
_PART_WORDS = {"price": "the price", "levels": "option levels", "trend": "this share's trend", "idea": "a live idea",
               "backtest": "a backtest", "ban_list": "the ban list", "news": "stored stories", "position": "your position",
               "contract": "the contract's figures", "events": "events", "arithmetic": "the arithmetic",
               "paths": "the costs of each path", "market_trend": "the market trend"}

Run = Callable[[IntelligenceRequest], IntelligenceResult]


def asks_for_advice(question: str) -> bool:
    return bool(_ADVICE_Q.search(question or ""))


def split_sentences(text: str) -> list[str]:
    """Sentences of the answer, in order. A full stop after 'Rs', 'e.g' and similar, or inside a number, is not an end."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n|\n(?=\s*[-*•]\s)", (text or "").strip()):
        start = 0
        para = para.strip()
        for m in re.finditer(r"[.!?](?=\s+)", para):
            head = para[start:m.end()]
            if _ABBREV.search(head):
                continue
            if head.strip():
                out.append(head.strip())
            start = m.end()
        if para[start:].strip():
            out.append(para[start:].strip())
    return [s for s in out if s]


def sentence_problem(sentence: str, evidence: Any) -> str | None:
    """None when the sentence passes the one output guard and the figure check against the evidence sent."""
    if forbidden_content(sentence):
        return WITHHELD_WORDS
    if grounding.ungrounded([sentence], evidence):
        return WITHHELD_FIGURES
    return None


CLUMSY = "a sentence read like a facts heading"


def model_sentences(text: str) -> list[str]:
    """The model's sentences, plain field names, tidied (T-3808), empty ones left out."""
    return [t for t in (ask_own.tidy(s) for s in split_sentences(trade_desk.plain_field_names(text))) if t]


def checked_sentences(text: str, evidence: Any) -> tuple[list[str], str | None]:
    """(sentences that passed, in order; the withheld line when one failed). Nothing after a failed sentence is kept.
    T-3808: a clumsy sentence is dropped (about your own trades it fails the answer: ``CLUMSY``)."""
    passed: list[str] = []
    for sentence in model_sentences(text):
        if is_gap_sentence(sentence):   # T-3045: the one gaps line says it
            continue
        if ask_own.clumsy(sentence):
            if evidence.get("own_question"):
                return passed, CLUMSY
            continue
        problem = sentence_problem(sentence, evidence)
        if problem:
            return passed, problem
        passed.append(sentence)
    return passed, None


def own_answer(sentences: list[str], withheld: str | None, evidence: dict[str, Any]) -> tuple[list[str], bool]:
    """T-3808: (the sentences of an answer about your own trades, written by code?). The model's when two to four clean
    sentences passed every check; otherwise MarketMind's own sentences from the figures (each still checked)."""
    rows = sum(len((part or {}).get("rows") or []) for part in (evidence.get("facts") or {}).values() if isinstance(part, dict))
    if not withheld and 1 <= len(sentences) <= max(OWN_MAX_SENTENCES, min(rows, OWN_MAX_ROWS)):   # one sentence per open position
        return sentences, False
    built = [s for s in ask_own.template_sentences(evidence.get("facts") or {}) if not sentence_problem(s, evidence)]
    return built, True


def own_code_provider(text: str | None) -> dict[str, Any]:
    """T-4254: the provider of MarketMind's own sentences, saying why they stand in for the AI's: no text came back (a cold
    model that passed the deadline) or text came back and did not pass; never the old 'no AI' line for an AI that failed."""
    return ask_own.code_provider(ask_own.FAILED_CHECKS if isinstance(text, str) and text.strip() else ask_own.NO_ANSWER)


OWN_MAX_SENTENCES = 4
OWN_MAX_ROWS = 8   # a display cap: the most sentences an answer about many positions may run to


# T-2458: the words a sentence must share with a library row (besides a figure) for that row to be cited; a few
# common words of every answer never count.
_CITE_WORD = re.compile(r"[a-z][a-z0-9&-]{3,}")
_CITE_STOP = frozenset({"this", "that", "with", "from", "have", "been", "were", "which", "their", "about", "there",
                        "after", "than", "into", "over", "under", "more", "less", "also", "only", "what", "when",
                        "where", "while", "said", "says", "will", "would", "could", "shows", "show", "data", "today",
                        "market", "marketmind", "facts", "evidence", "available", "share", "shares", "stock", "index"})
CITE_SHARED_WORDS = 2


def _cite_words(text: str) -> set[str]:
    return set(_CITE_WORD.findall(str(text or "").lower())) - _CITE_STOP


def is_gap_sentence(sentence: str) -> bool:
    """T-3045: the sentence only restates that something is missing: the one gaps line says that instead."""
    return bool(_GAP.search(sentence or "")) and not grounding.figures_in(sentence)


def split_facts(items: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """(the facts that were read, the plain names of those that were not). A part private to the owner is left out
    without a word: an asker who is not the owner is not told there is anything to see."""
    present: dict[str, Any] = {}
    gaps: list[str] = []
    for name, item in (items or {}).items():
        if isinstance(item, dict) and item.get("private"):
            continue
        if isinstance(item, dict) and item.get("available") is False:
            gaps.append(_PART_WORDS.get(name, name.replace("_", " ")))
            continue
        if isinstance(item, dict):
            gaps.extend(str(g) for g in item.get("not_read") or [])
            item = {k: v for k, v in item.items() if k not in ("not_read", "quote_reason")}
        present[name] = item
    return present, list(dict.fromkeys(gaps))


def gaps_line(evidence: dict[str, Any]) -> str | None:
    """The one short line for everything missing, written by code (T-3808: about your own trades, what the card could
    not answer)."""
    if evidence.get("own_question"):
        return evidence.get("not_answered") or None
    gaps = evidence.get("facts_not_available") or []
    return f"Not available right now: {', '.join(gaps)}." if gaps else None


def citations_for(sentence: str, facts_items: dict[str, Any], library_rows: list[dict]) -> dict[str, list]:
    """T-2458: what one checked sentence rests on. ``sources``: the 1-based numbers of the library rows it cites (the
    answer's ``sources`` list, same order); a row is cited when it holds a figure of the sentence or shares at least
    CITE_SHARED_WORDS words with it. ``facts``: the names of MarketMind's facts (price, levels, trend, ...) that hold a
    figure of the sentence or whose name the sentence uses. Deterministic: never the model's own claim."""
    words = _cite_words(sentence)
    sources = [k for k, row in enumerate(library_rows, 1)
               if grounding.supported_figures(sentence, [row.get("title"), row.get("excerpt")])
               or len(words & _cite_words(f"{row.get('title') or ''} {row.get('excerpt') or ''}")) >= CITE_SHARED_WORDS]
    facts = [name for name, item in (facts_items or {}).items()
             if isinstance(item, dict) and item.get("available") is not False
             and (grounding.supported_figures(sentence, item) or set(name.lower().split("_")) & words)]
    return {"sources": sources, "facts": facts}


def subject_of(symbol: Any, facts: dict[str, Any]) -> str | None:
    raw = symbol if isinstance(symbol, str) and symbol.strip() else facts.get("symbol")
    value = str(raw or "").strip().upper()
    return value if _SYMBOL.match(value) else None


def history(conn: sqlite3.Connection, conversation_id: str, client: str, turns: int = HISTORY_TURNS) -> list[dict]:
    rows = conn.execute(
        "SELECT question, answer, symbol, created_at FROM ask_messages WHERE conversation_id=? AND client=? "
        "ORDER BY id DESC LIMIT ?", (conversation_id, client, turns)).fetchall()
    return [{"question": q, "answer": a[:HISTORY_CHARS], "subject": s, "at": at} for q, a, s, at in reversed(rows)]


def prune(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """T-2502: delete turns older than the retention window (runtime_settings.ask_messages_days, 30 days by default).
    Returns the number of rows deleted; the caller commits."""
    days = runtime_settings.ask_messages_days()["value"]
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).isoformat()
    return conn.execute("DELETE FROM ask_messages WHERE created_at < ?", (cutoff,)).rowcount


def remember(conn: sqlite3.Connection, conversation_id: str, client: str, symbol: str | None, question: str,
             sentences: list[str], withheld: str | None, provider: str | None, model: str | None,
             now: datetime | None = None, ai_read: dict[str, Any] | None = None) -> None:
    """Append one turn (never an update): only the sentences that passed are stored. Turns past the retention window
    are deleted in the same step. T-3716: the turn also leaves one row in the AI read record (read_ledger), which no
    retention job deletes: ``ai_read`` is the AI's OWN answer ({provider, model, sentences, reason}) when what was shown
    is MarketMind's sentences instead (an own-trades answer the checks replaced); else the turn's own fields."""
    at = now or datetime.now(UTC)
    mine = ai_read or {"provider": provider, "model": model, "sentences": len(sentences), "reason": withheld}
    read_ledger.record(conn, "ask", provider=mine["provider"], model=mine["model"], subject=symbol,
                       sentences=mine["sentences"], reason=mine["reason"], shown_by_code=provider == ask_own.CODE_PROVIDER["name"],
                       now=at)
    conn.execute(
        "INSERT INTO ask_messages (conversation_id, created_at, client, symbol, question, answer, withheld, provider, model)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (conversation_id, at.isoformat(), client, symbol, question, " ".join(sentences), withheld, provider, model))
    prune(conn, at)
    conn.commit()


def provider_of(result: IntelligenceResult) -> dict[str, Any]:
    """The provider label every answer carries, e.g. 'Local AI (qwen3:8b) · explanation only · not advice'."""
    passed = [m for m in result.model_path if m.outcome == "pass"] or result.model_path
    last = passed[-1] if passed else None
    model = last.model_id if last else None
    location = last.location if last else (result.provider or "local")
    name = result.provider or ("local" if location == "local" else model)
    if location == "cloud" and model:
        who = {"claude-cli": "Claude CLI", "codex-cli": "Codex CLI"}.get(model, model)
    else:
        who = f"Local AI ({model})" if model else "Local AI"
    return {"name": name, "model": model, "location": location, "label": f"{who} · {LABEL_TAIL}"}


def evidence_for(question: str, subject: str | None, facts: dict[str, Any], earlier: list[dict],
                 library_rows: list[dict]) -> dict[str, Any]:
    items = facts.get("items") if isinstance(facts.get("items"), dict) else {k: v for k, v in facts.items()
                                                                              if k not in ("symbol",)}
    present, gaps = split_facts(items)
    if ask_own.is_own(facts):   # T-3808: only the facts that answer; what cannot be answered is said once, by code
        evidence = {"purpose": trade_desk.ASK_PURPOSE, "note": NOTE, "own_question": True,
                    "data_mode": facts.get("data_mode") or trade_desk.LIVE_LABEL, "session": facts.get("session"),
                    "subject": ask_own.OWN_SUBJECT,
                    "facts_as_of": ask_own.app_time(facts.get("as_of")), "facts": ask_own.own_evidence(facts, present)}
        if ask_own.is_record(facts):   # T-3778: the figures are the trades service's record read; the model only words them
            idea_record = "idea_record" in present
            evidence["subject"] = ask_own.IDEA_RECORD_SUBJECT if idea_record else ask_own.RECORD_SUBJECT
            evidence["idea_record_question" if idea_record else "record_question"] = True
        if facts.get("not_answered"):
            evidence["not_answered"] = str(facts["not_answered"])
        if earlier:
            evidence["earlier_in_this_conversation"] = earlier
        return evidence
    contract = facts.get("contract")
    evidence: dict[str, Any] = {
        "purpose": trade_desk.ASK_PURPOSE,   # T-2458: the runner answers with Ask's own prompt (trade_desk.ASK_SYSTEM)
        "note": NOTE, "data_mode": facts.get("data_mode") or trade_desk.LIVE_LABEL,
        "session": facts.get("session"), "subject": subject or "the market (no single share or index named)",
        "facts_as_of": facts.get("as_of"), "facts": present,
    }
    if gaps:
        evidence["facts_not_available"] = gaps
    if contract:   # T-3045: the subject is the contract; its underlying's facts are beside its own
        evidence["contract_question"] = True
        evidence["subject"] = f"{contract} ({facts.get('contract_name') or 'a contract'} on {subject})"
    if earlier:
        evidence["earlier_in_this_conversation"] = earlier
    if library_rows:
        evidence["library_note"] = library.NOTE
        evidence["library"] = library_rows
    return evidence


def _prepare(conn: sqlite3.Connection, client: str, question: str, facts: Any, conversation_id: str | None,
             symbol: str | None, search: library.Search | None, now: datetime | None) -> dict[str, Any]:
    """The setup of one Ask turn, the same for the whole answer and the streamed one: the conversation, the subject (a
    follow-up keeps the conversation's), the library rows, the evidence and the request. ``rejected`` holds the reason
    when the facts are refused (then nothing else is set)."""
    from aiad.intelligence.safety import ContextRejected

    question = (question or "").strip()
    if conversation_id is not None and not _CONVERSATION.match(conversation_id):
        raise ValueError("conversation_id must be 32 lowercase hex characters")
    turn: dict[str, Any] = {"question": question, "conversation_id": conversation_id or uuid.uuid4().hex}
    facts = facts if isinstance(facts, dict) else {}
    turn["subject"] = subject_of(symbol, facts)
    try:
        check_context(facts)
    except ContextRejected as exc:
        return {**turn, "rejected": str(exc)}
    earlier = history(conn, turn["conversation_id"], client)
    own = ask_own.is_own(facts)
    if turn["subject"] is None and not own:   # T-3808: a question about your own trades never takes an earlier subject
        turn["subject"] = next((t["subject"] for t in reversed(earlier) if t.get("subject")), None)
    rows, sources, retrieval = [], [], {"used": False, "reason": "no library search on this machine"}
    if own:
        retrieval = {"used": False, "reason": "a question about your own trades: no library search"}
    elif search is not None:   # T-2453: every share or index the question names, else the market's own stories
        symbols, market = library.ask_symbols(turn["subject"], question)
        rows, sources, retrieval = library.retrieve_for(symbols, search, now or datetime.now(UTC), market=market,
                                                        history=library.asks_for_history(question))
    evidence = evidence_for(question, turn["subject"], facts, earlier, rows)
    req = IntelligenceRequest(domain=trade_desk.DOMAIN, task=trade_desk.TASK_ANSWER,
                              context={"question": question[:500], "evidence": evidence},
                              constraints={"priority": "high"})
    return {**turn, "rejected": None, "library_rows": rows, "sources": sources, "retrieval": retrieval,
            "evidence": evidence, "req": req}


def answer(conn: sqlite3.Connection, client: str, question: str, facts: dict[str, Any], *, run: Run,
           conversation_id: str | None = None, symbol: str | None = None,
           search: library.Search | None = None, now: datetime | None = None) -> dict[str, Any]:
    """One Ask turn: evidence in, checked sentences out (with sources and the provider label); the turn is stored."""
    turn = _prepare(conn, client, question, facts, conversation_id, symbol, search, now)
    question, conversation_id, subject = turn["question"], turn["conversation_id"], turn["subject"]
    base: dict[str, Any] = {"conversation_id": conversation_id, "question": question, "subject": subject,
                            "advisory": True, "sentences": [], "citations": [], "sources": [], "withheld": None}
    if turn["rejected"]:
        return {**base, "available": False, "reason": turn["rejected"]}
    library_rows, sources, retrieval, evidence = turn["library_rows"], turn["sources"], turn["retrieval"], turn["evidence"]
    result = run(turn["req"])
    provider = provider_of(result)
    base.update(sources=sources, retrieval=retrieval, provider=provider, seconds=result.usage.seconds)
    lead = [ADVICE_LINE] if asks_for_advice(question) else []
    text = (result.result or {}).get("text") if result.status == "ok" and isinstance(result.result, dict) else None
    if (not isinstance(text, str) or not text.strip()) and evidence.get("own_question"):
        text = ""   # T-3808: no model answer about your own trades: MarketMind's own sentences from the figures
    elif not isinstance(text, str) or not text.strip():
        reason = (result.withheld or {}).get("reason") or "; ".join(result.warnings[:2]) or "the AI gave no answer"
        remember(conn, conversation_id, client, subject, question, [], reason, provider["name"], provider["model"])
        return {**base, "available": False, "reason": reason, "sentences": lead,
                "citations": [{"sources": [], "facts": []} for _ in lead]}
    sentences, withheld = checked_sentences(text, evidence)
    ai_read = {"provider": provider["name"], "model": provider["model"], "sentences": len(sentences), "reason": withheld}
    if evidence.get("own_question"):
        sentences, by_code = own_answer(sentences, withheld, evidence)
        if by_code:
            withheld, provider = None, own_code_provider(text)
            base["provider"] = provider
    line = gaps_line(evidence) if not withheld else None   # a withheld answer ends with its own line
    written = len(sentences)
    if line:
        sentences = [*sentences, line]
    remember(conn, conversation_id, client, subject, question, sentences, withheld, provider["name"], provider["model"],
             ai_read=ai_read)
    # T-2458: each sentence names what it rests on (library row numbers, fact names); the fixed advice line rests on none
    citations = [{"sources": [], "facts": []} for _ in lead] + [citations_for(s, evidence["facts"], library_rows)
                                                                for s in sentences[:written]]
    citations += [{"sources": [], "facts": []}] * (len(sentences) - written)   # the gaps line rests on no fact
    return {**base, "available": bool(sentences), "sentences": lead + sentences, "citations": citations,
            "withheld": withheld, **({} if sentences else {"reason": withheld})}


# ---- T-2458: the answer streamed sentence by sentence ----------------------------------------------------------------

WITHHELD_CHECK = "The rest of the answer was withheld: it did not match the evidence."
StreamRun = Callable[[IntelligenceRequest], Iterator[tuple[str, Any]]]


def _local_provider(model_id: str | None) -> dict[str, Any]:
    from aiad.intelligence.contracts import ModelExecution
    result = IntelligenceResult(request_id="label", domain=trade_desk.DOMAIN, task=trade_desk.TASK_ANSWER, status="ok",
                                provider="local", model_path=[ModelExecution(model_id=model_id or "local",
                                                                             mode="fast", outcome="pass")])
    return provider_of(result)


def answer_stream(conn: sqlite3.Connection, client: str, question: str, facts: dict[str, Any], *, stream: StreamRun,
                  run: Run, conversation_id: str | None = None, symbol: str | None = None,
                  search: library.Search | None = None, now: datetime | None = None) -> Iterator[dict[str, Any]]:
    """One Ask turn with the local model's reply streamed (POST /v1/ask/stream). Events, in order:
        start     the conversation, subject, library sources and retrieval (before any model output)
        sentence  {index, text, citation}: a sentence sent only once it is complete and has passed the per-sentence
                  checks (the wording guard and figure check of sentence_problem, and every answer check of the desk
                  task: runner.desk_problems); its citation is code-derived (citations_for). The fixed advice line
                  comes first when the question asks for advice.
        done      provider label, availability, reason, seconds, and ``withheld``: the plain line for the first
                  sentence that failed (the model request was closed there; nothing after it was sent or kept). The
                  turn is stored with only the sentences sent.
    A machine whose provider order is not local first, or a request the stream path cannot run, is answered through
    ``run`` (the job path of POST /v1/ask) and its checked sentences are sent the same way."""
    from aiad.intelligence import runner

    turn = _prepare(conn, client, question, facts, conversation_id, symbol, search, now)
    question, conversation_id, subject = turn["question"], turn["conversation_id"], turn["subject"]
    if turn["rejected"]:
        yield {"type": "done", "conversation_id": conversation_id, "available": False, "reason": turn["rejected"],
               "provider": None, "withheld": None}
        return
    library_rows, sources, retrieval, evidence, req = (turn["library_rows"], turn["sources"], turn["retrieval"],
                                                       turn["evidence"], turn["req"])
    yield {"type": "start", "conversation_id": conversation_id, "question": question, "subject": subject,
           "sources": sources, "retrieval": retrieval, "advisory": True}
    sent: list[str] = []
    index = 0
    if evidence.get("own_question"):   # T-3808: judged whole (a clumsy answer is replaced whole), then sent
        yield from _own_stream(conn, client, turn, stream, run)
        return
    if asks_for_advice(question):
        yield {"type": "sentence", "index": index, "text": ADVICE_LINE, "citation": {"sources": [], "facts": []}}
        index += 1

    def problem_of(sentence: str, inputs) -> str | None:
        line = sentence_problem(sentence, evidence)
        if line:
            return line
        if inputs is not None and runner.desk_problems(sentence, *inputs, whole=False):
            return WITHHELD_CHECK
        return None

    withheld, provider, result, inputs, seconds = None, None, None, None, None
    gen = stream(req)
    buffer, wrote, seen = "", False, 0   # seen: sentences of the model's text already judged (a dropped gap counts)
    try:
        for kind, value in gen:
            if kind == "inputs":
                inputs = value
            elif kind == "model":
                provider = _local_provider(value)
            elif kind == "token":
                buffer, wrote = buffer + value, True
                parts = split_sentences(trade_desk.plain_field_names(buffer))
                for sentence in parts[seen:-1]:               # every complete sentence not yet judged
                    seen += 1
                    sentence = ask_own.tidy(sentence)
                    if not sentence or is_gap_sentence(sentence) or ask_own.clumsy(sentence):   # T-3045 / T-3808
                        continue
                    withheld = problem_of(sentence, inputs)
                    if withheld:
                        break
                    sent.append(sentence)
                    yield {"type": "sentence", "index": index, "text": sentence,
                           "citation": citations_for(sentence, evidence["facts"], library_rows)}
                    index += 1
                if withheld:
                    break                                       # closes the model request (finally)
            elif kind == "result":
                result = value
    finally:
        gen.close()
    refused = inputs is None and result is not None   # the request itself was refused (bad context): no model at all
    if withheld is None and not wrote and not refused:
        # nothing streamed: no stream on this machine (cloud first), no local model now, or the local run wrote nothing
        # (a refusal or an error before any text). The job path answers (its retries and any cloud after local), and
        # its checked sentences are sent the same way.
        result = run(req)
        provider = provider_of(result)
        text = (result.result or {}).get("text") if result.status == "ok" and isinstance(result.result, dict) else None
        if isinstance(text, str) and text.strip():
            buffer = text + " "
    if withheld is None:
        tail = split_sentences(trade_desk.plain_field_names(buffer))[seen:]
        for sentence in tail:
            sentence = ask_own.tidy(sentence)
            if not sentence or is_gap_sentence(sentence) or ask_own.clumsy(sentence):
                continue
            withheld = problem_of(sentence, inputs)
            if withheld:
                break
            sent.append(sentence)
            yield {"type": "sentence", "index": index, "text": sentence,
                   "citation": citations_for(sentence, evidence["facts"], library_rows)}
            index += 1
    line = gaps_line(evidence) if not withheld else None   # a withheld answer ends with its own line
    if line and not refused:
        sent.append(line)
        yield {"type": "sentence", "index": index, "text": line, "citation": {"sources": [], "facts": []}}
        index += 1
    if result is not None:
        provider = provider or provider_of(result)
        seconds = result.usage.seconds
    reason = None
    if not sent:
        reason = withheld or ((result.withheld or {}).get("reason") if result is not None else None) \
            or ("; ".join(result.warnings[:2]) if result is not None else None) or "the AI gave no answer"
    remember(conn, conversation_id, client, subject, question, sent, withheld or (reason if not sent else None),
             (provider or {}).get("name"), (provider or {}).get("model"))
    yield {"type": "done", "conversation_id": conversation_id, "available": bool(sent), "reason": reason,
           "withheld": withheld, "provider": provider, "seconds": seconds}


def _own_stream(conn: sqlite3.Connection, client: str, turn: dict[str, Any], stream: StreamRun,
                run: Run) -> Iterator[dict[str, Any]]:
    """T-3808: an answer about your own trades, streamed as whole checked sentences: the model's text is read to its
    end (it is short), judged whole, and either its two to four clean sentences or MarketMind's own sentences from the
    figures are sent, then ``done`` with the provider that wrote them."""
    from aiad.intelligence import runner

    question, conversation_id, subject, evidence, req = (turn["question"], turn["conversation_id"], turn["subject"],
                                                         turn["evidence"], turn["req"])
    text, provider, result, inputs, wrote = "", None, None, None, False
    gen = stream(req)
    try:
        for kind, value in gen:
            if kind == "inputs":
                inputs = value
            elif kind == "model":
                provider = _local_provider(value)
            elif kind == "token":
                text, wrote = text + value, True
            elif kind == "result":
                result = value
    finally:
        gen.close()
    if not wrote and not (inputs is None and result is not None):   # nothing streamed: the job path answers
        result = run(req)
        provider = provider_of(result)
        got = (result.result or {}).get("text") if result.status == "ok" and isinstance(result.result, dict) else None
        text = got if isinstance(got, str) else ""
    sentences, withheld = checked_sentences(text, evidence)
    if not withheld and inputs is not None:
        bad = next((s for s in sentences if runner.desk_problems(s, *inputs, whole=False)), None)
        withheld = WITHHELD_CHECK if bad else None
    ai_read = {"provider": (provider or {}).get("name"), "model": (provider or {}).get("model"), "sentences": len(sentences),
               "reason": withheld}   # T-3716: the AI's own answer, before MarketMind's sentences may replace it
    sentences, by_code = own_answer(sentences, withheld, evidence)
    if by_code:
        provider = own_code_provider(text)
    elif result is not None:
        provider = provider or provider_of(result)
    line = gaps_line(evidence)
    out = [*sentences, *([line] if line else [])]
    for index, sentence in enumerate(out):
        cite = (citations_for(sentence, evidence["facts"], []) if index < len(sentences)
                else {"sources": [], "facts": []})
        yield {"type": "sentence", "index": index, "text": sentence, "citation": cite}
    reason = None if out else "no open position or live idea could be described"
    remember(conn, conversation_id, client, subject, question, out, reason, (provider or {}).get("name"),
             (provider or {}).get("model"), ai_read=ai_read)
    yield {"type": "done", "conversation_id": conversation_id, "available": bool(out), "reason": reason,
           "withheld": None, "provider": provider,
           "seconds": result.usage.seconds if result is not None and not by_code else None}
