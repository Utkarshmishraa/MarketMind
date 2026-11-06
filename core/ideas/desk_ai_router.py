"""Desk AI assistant (9 Oct 2026 demo): short AIAD-written help on the Orchestrator desk v2.

Three read-only routes, all advisory and labelled "AI-written - please verify":

* ``GET  /api/ideas/desk/ai/explain?idea_id=..|decision_id=..`` - why this row fired, what to check, data
  quality. Ideas go to AIAD's grounded Q&A (``market/answer_question``, every figure checked against the evidence);
  decisions go to ``market/explain_decision`` (data quality computed in code, the model cannot upgrade it).
  Cached per subject and per evidence fingerprint (``idea_fingerprint``: what the card shows), so a changed card
  explains again and an event that changes nothing on the card does not. T-1790: answered at once from that cache, else
  ``pending`` while one background generation per key runs; the desk asks again for that one card. The evidence is
  the idea alone, never the owner's trades (T-2502), so one cached answer is safe for any viewer.
* ``POST /api/ideas/desk/ai/ask`` - a question about the selected row (focus) and today's session, answered
  by AIAD's trade-desk task (``market/answer_question``) from MIA's own evidence.
* ``GET  /api/ideas/desk/ai/debrief`` - after-close session debrief: today's ideas and the user's
  own trades (Trade Tracker summary, read-only), answered by the same grounded task.

Rules (CLAUDE.md, D-006): AI never approves, sizes or executes a trade. AIAD's own output guard refuses trade
instructions, advice and predictions; this module adds a second guard for approve / sizing wording and withholds
such text. Nothing here writes a decision, places, changes or cancels an order, or makes a sound. When AIAD is
unavailable the route answers ``available: false`` with the reason (never a blank).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

import ai_state

log = logging.getLogger(__name__)

from ideas.clock import IST
LABEL = "AI-written - please verify. Advisory only: AI never approves, sizes or executes a trade."
CACHE_SECONDS = 20 * 60
CACHE_MAX = 300
ASK_LOCK_WAIT_S = 25.0
# T-1790 (live 24 Oct: GET explain p95 17 s against its 500 ms budget, the request waited for the local model; live
# 26 Oct: still 460-696 ms in session because a miss waited 300 ms inline): an explanation not cached is generated in
# the background, one at a time, and the route answers "pending" AT ONCE (no inline wait: EXPLAIN_INLINE_WAIT_S = 0)
# so the desk asks again after PENDING_RETRY_S. T-2206: the first answer after 30 idle minutes is a cold model load,
# which now costs the reader nothing but a few polls.
EXPLAIN_INLINE_WAIT_S = 0.0
PENDING_RETRY_S = 5
GENERATION_QUEUE_MAX = 12       # queued explanations beyond this drop the oldest (the desk asks again for its own)
FAILED_HOLD_S = 60.0            # a failed generation's reason is answered once within this window
PREGEN_AI_FRESH_S = 900.0       # pre-generate only after the AI answered within this window (never wakes a stopped AI)
PREGEN_IDS_MAX = 8              # ideas per change hint pre-generated

EXPLAIN_IDEA_Q = (
    "In three short parts with these exact headings - 'Why it fired:', 'What to check:', 'Data quality:' - describe "
    "this idea from the evidence only: the rule reasons and events that opened it; the facts in the evidence worth "
    "verifying (entry, initial and current stop, targets, contract and expiry; time since entry only when "
    "'entered' is true, otherwise say it has not entered and has no entry yet); and whether the "
    "data is live or replay and what is missing. State the market view exactly as the evidence's 'direction' says. "
    "The idea's 'card_state' is what the card shows: never say the idea entered or is an active trade unless "
    "card_state.entered is true. For data quality use card_state.quote and quote_words and every field marked "
    "UNAVAILABLE: call the price live only when card_state.quote is 'live'; when it is 'missing' or 'stale' say so "
    "in those words (no live quote / stale quote); never say nothing is missing unless card_state.quote is 'live'. "
    "Name the option's price only as card_state.quote_prices gives it, with its time card_state.quote_as_of. "
    "Describe; no instructions. Under 120 words.")
DEBRIEF_Q = (
    "Debrief today's session from the evidence only, in four short parts with these headings - 'Session:', "
    "'Ideas:', 'Your trades:', 'Rule notes:'. Give counts and named examples (idea ids, times), the user's own "
    "trades as recorded by the Trade Tracker, and any advisory rules the evidence marks as broken. Say what is "
    "missing. Describe only; no instructions, no predictions. Under 180 words.")

# Second guard (MIA side). AIAD already refuses buy/sell/advice/predictions; the desk additionally never shows AI text
# that talks about approving or sizing a trade (the user decides; sizing is computed in code, never by AI).
_GUARD = [
    ("approve wording", re.compile(r"\b(approv(e|es|ing)|reject (it|this|the idea))\b", re.IGNORECASE)),
    ("sizing wording", re.compile(
        r"\b(position[- ]siz\w*|siz(e|ing) (the|your|this|a) (position|trade)|how many (lots|shares|units)|"
        r"(take|trade|use|add) \d+ lots?|lots? to (take|trade))\b", re.IGNORECASE)),
    ("execution wording", re.compile(r"\b(place (an? |the )?order|execute (it|this|the trade))\b", re.IGNORECASE)),
]


# Rehearsal 9 Oct 2026: the answer echoed evidence keys ("no user trades in personal_trades", "`focus`"). AIAD's desk
# task is told not to and post-filters its answer (aiad trade_desk.plain_field_names); this is the same safety net on
# the MIA side for every desk AI text (the decision explanation does not pass through AIAD's desk task). Snake_case
# keys anywhere; a single-word key only when written as a key (backticks or quotes).
PLAIN_KEYS = {"personal_trades": "your own trades",
              "your_trades": "your own trades", "open_legs": "open trades", "day_totals": "today's totals",
              "r_multiple_now": "trade R now", "ideas_by_status": "ideas by status", "initial_stop": "stop at entry",
              "current_stop": "current stop", "closed_legs_latest": "latest closed trades",
              "day_ideas": "today's ideas", "ideas_list": "the idea list", "ideas_total": "ideas in total",
              "alert_events_by_type": "alerts by type", "data_mode": "data mode", "risk_today": "today's risk facts",
              "used_basis": "how used is counted", "is_today": "today", "ideas_listed_note": "listed ideas note"}
WORD_KEYS = {"focus": "the row you have open", "session": "the session"}
_QUOTED_KEY = re.compile(r"(?:\bthe )?[`'\"]([A-Za-z][A-Za-z0-9_]*)[`'\"]( row\b)?", re.IGNORECASE)
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


def plain_words(text: str) -> str:
    def quoted(m: re.Match) -> str:
        key = m.group(1)
        words = PLAIN_KEYS.get(key) or WORD_KEYS.get(key) or (key.replace("_", " ") if "_" in key else None)
        if words is None:
            return m.group(0)
        return words[:1].upper() + words[1:] if m.group(0)[:1].isupper() else words
    return _SNAKE.sub(lambda m: PLAIN_KEYS.get(m.group(0), m.group(0).replace("_", " ")),
                      _QUOTED_KEY.sub(quoted, text or ""))


# T-1790: the fields of an idea that its explanation describes (what the card shows). A change to any of them is a new
# card, so a new explanation; a quote tick, the user's trades or an event that changes none of them is not.
FINGERPRINT_FIELDS = ("status", "kind", "side", "entry", "stop", "targets", "targets_hit", "horizon", "family")


def idea_fingerprint(idea: dict[str, Any]) -> str:
    from ideas.explain import idea_direction, idea_entered, initial_stop
    contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else {}
    card = {k: idea.get(k) for k in FINGERPRINT_FIELDS}
    card.update(entered=idea_entered(idea), initial_stop=initial_stop(idea), direction=idea_direction(idea),
                contract=contract.get("tradingsymbol"), realised=len(idea.get("realised_legs") or []))
    return hashlib.sha1(json.dumps(card, sort_keys=True, default=str).encode()).hexdigest()[:16]


def guard_hits(text: str) -> list[str]:
    return [f"{name}: {m.group(0).lower()}" for name, rx in _GUARD for m in rx.finditer(text or "")]


def withheld(hits: list[str]) -> dict[str, Any]:
    return {"available": False, "withheld": True,
            "reason": "AI text withheld: it mentioned " + hits[0].split(":")[0]
                      + ". The AI never approves, sizes or executes a trade; you decide."}


# T-2498: what a view-only screen's question carries instead of the owner's trades (T-1981: private to the owner)
OWNER_ONLY_PERSONAL = {"available": False, "reason": "the account owner's trades are private and not part of this answer"}


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    idea_id: str | None = Field(default=None, max_length=120)
    decision_id: str | None = Field(default=None, max_length=120)
    mode: str = Field(default="live", pattern="^live$")


def _today_ist() -> str:
    return datetime.now(IST).date().isoformat()


# T-613 (user 9 Oct ~19:30): asked "how was my trading day", the AI said "historical test data" and "no MIA ideas"
# while 127 ideas were live: the ask evidence carried only the Orchestrator decisions table (empty in a normal day:
# MIA's ideas live in the idea store) and no data-mode label at all, so the small model guessed. Both routes now carry
# the day's ideas as a compact list (symbol, setup, status, outcome so far) within the evidence budget, the alert
# counts, and an explicit data mode (LIVE; T-1851: mode=replay and the old TEST store are retired, 422).
LIVE_LABEL = "LIVE (decision support only: MarketMind never places orders)"   # same wording as AIAD trade_desk
DAY_IDEAS_MAX = 200
EVIDENCE_MAX_CHARS = 8600    # explain.MAX_CHARS (9000) less a margin; AIAD trims the whole prompt at 12000
_OUTCOME_EVENTS = {"STOP_HIT": "stopped out", "TRAILING_STOP_HIT": "trailing stop hit", "TIME_EXIT": "time exit",
                   "EXPIRY_EXIT": "expiry exit", "IDEA_EXPIRED": "expired before entry", "IDEA_CANCELLED": "cancelled"}
_TEST_WORDS = re.compile(r"\b(test data|test session|replay(ed)?|historical (test )?data|simulated data|demo data)\b",
                         re.IGNORECASE)


def idea_outcome(i: dict[str, Any]) -> str:
    """Outcome so far, from the idea's own events (no figure is invented): targets reached, then how it ended."""
    types = [str(e.get("type") or "").upper() for e in (i.get("events") or []) if isinstance(e, dict)]
    targets = sorted({t for t in types if re.fullmatch(r"TARGET(_\d)?_HIT", t)})
    parts = [("T" + t.split("_")[1] if t.count("_") == 2 else "target") + " reached" for t in targets]
    end = next((_OUTCOME_EVENTS[t] for t in reversed(types) if t in _OUTCOME_EVENTS), None)
    if end:
        parts.append(end)
    elif "ACTIVATED" in types:
        parts.append("entered, still open")
    else:
        parts.append("not entered")
    return ", then ".join(parts)


def _row(i: dict[str, Any]) -> dict[str, Any]:
    from ideas.explain import idea_direction
    return {"id": i.get("idea_id"), "symbol": i.get("symbol"), "setup": i.get("family") or i.get("setup"),
            "kind": i.get("kind"),
            # words the AIAD answer guard accepts when echoed (it rejects bare buy / sell / short, even as labels)
            "direction": idea_direction(i),   # T-1292: BUY PE is bearish; never the bare side
            "status": i.get("status"), "outcome": idea_outcome(i)}


def _entered(i: dict[str, Any]) -> bool:
    from ideas.explain import idea_entered
    return idea_entered(i)


def day_ideas(ideas: list[dict[str, Any]]) -> dict[str, Any]:
    """The day's ideas for the AI: counts over ALL ideas, a compact list (entered ideas first, then newest)."""
    status: dict[str, int] = {}
    alerts: dict[str, int] = {}
    for i in ideas:
        status[str(i.get("status"))] = status.get(str(i.get("status")), 0) + 1
        for e in i.get("events") or []:
            if isinstance(e, dict) and e.get("type"):
                alerts[str(e["type"])] = alerts.get(str(e["type"]), 0) + 1
    ordered = [i for i in ideas if _entered(i)] + [i for i in ideas if not _entered(i)]
    return {"ideas_total": len(ideas), "ideas_by_status": status, "alert_events_by_type": alerts,
            "ideas_list": [_row(i) for i in ordered]}


def fit_ideas(evidence: dict[str, Any], limit: int = EVIDENCE_MAX_CHARS) -> dict[str, Any]:
    """Trim the compact idea list (never the counts) until the evidence fits; say how many are listed."""
    block = evidence.get("day_ideas")
    if not isinstance(block, dict) or not isinstance(block.get("ideas_list"), list):
        return evidence
    rows, total = block["ideas_list"], block.get("ideas_total", len(block["ideas_list"]))

    def size(n: int) -> int:
        block["ideas_list"] = rows[:n]
        block["ideas_listed_note"] = (f"{n} of {total} ideas listed (entered ideas first); whole-day counts are in "
                                      "ideas_total, ideas_by_status and alert_events_by_type")
        return len(json.dumps(evidence, default=str, separators=(",", ":")))
    lo, hi = 0, len(rows)
    while lo < hi:                       # the largest n that fits
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if size(mid) <= limit else (lo, mid - 1)
    size(lo)
    return evidence


IDEAS_NOTE = ("The system's ideas of the day are in 'day_ideas': whole-day counts plus a compact list with the outcome so far. "
              "Ideas are what the system offers; the user's own trades are separate.")


def with_day_ideas(evidence: dict[str, Any], ideas: list[dict[str, Any]]) -> dict[str, Any]:
    """explain.fit (which cuts every list to 15 items) on the rest, then the day's ideas trimmed to the budget."""
    from ideas.explain import fit
    out = fit(evidence)
    out["day_ideas"] = day_ideas(ideas)
    return fit_ideas(out)


_BULL = re.compile(r"\b(bullish|long[- ]side|upside (view|idea))\b", re.IGNORECASE)
_BEAR = re.compile(r"\b(bearish|short[- ]side|downside (view|idea))\b", re.IGNORECASE)


def contradicts_direction(text: str, direction: str | None) -> bool:
    """T-1292: an answer that names the opposite market view of the card is not shown."""
    if not direction or not text:
        return False
    wrong = _BULL if direction.startswith("bearish") else _BEAR if direction.startswith("bullish") else None
    return bool(wrong and wrong.search(text))


def drop_test_wording(text: str) -> tuple[str, bool]:
    """Live data is never called test / replay data: such a sentence is removed (T-613)."""
    sentences = re.split(r"(?<=[.!?])\s+", text or "")
    kept = [x for x in sentences if not _TEST_WORDS.search(x)]
    return " ".join(kept).strip(), len(kept) != len(sentences)


def build_router(repo, live_store, tracker_url: str | None = None, *,
                 answer_fn: Callable[..., Awaitable[dict]] | None = None,
                 explain_fn: Callable[[dict], Awaitable[dict]] | None = None,
                 personal_fn: Callable[[str | None], Awaitable[dict]] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 inline_wait_s: float = EXPLAIN_INLINE_WAIT_S) -> APIRouter:
    router = APIRouter()
    cache: dict[tuple, tuple[float, dict]] = {}
    lock = asyncio.Lock()   # one AI request at a time from the desk (the local GPU runs one model request at a time)

    async def _answer(question: str, evidence: dict, purpose: str) -> dict:
        if answer_fn is not None:
            return await answer_fn(question, evidence, purpose)
        from ideas.aiad_text import answer
        return await answer(question, evidence, purpose)

    async def _explain(decision: dict) -> dict:
        if explain_fn is not None:
            return await explain_fn(decision)
        from ideas.aiad_text import explain_decision
        return await explain_decision(decision)

    def load_day_ideas(store, day: str) -> list[dict]:
        try:
            return store.ideas(None, DAY_IDEAS_MAX, day, events="compact")
        except TypeError:   # a store without the compact event view
            return store.ideas(None, DAY_IDEAS_MAX, day)

    def cached(key: tuple) -> dict | None:
        """The cached answer, checked by the wording guard again on every read (T-2227 style: the one guard on
        every read, so a rule added later also covers answers written before it)."""
        hit = cache.get(key)
        if hit and clock() - hit[0] < CACHE_SECONDS:
            hits = guard_hits(hit[1].get("text") or "") if hit[1].get("available") else []
            if hits:
                log.warning("desk_ai_withheld_cached hits=%s", hits[:3])
                return {**withheld(hits), "label": LABEL, "cached": True}
            return {**hit[1], "cached": True}
        return None

    def remember(key: tuple, body: dict) -> None:
        if len(cache) >= CACHE_MAX:
            for k in sorted(cache, key=lambda k: cache[k][0])[: CACHE_MAX // 4]:
                cache.pop(k, None)
        cache[key] = (clock(), body)

    def unavailable(reason: str) -> dict:
        # T-1195: the AI stopped (on-demand host) is the plain off state, which the desk shows as it is
        off = {"ai_off": True} if reason == ai_state.AI_OFF_TEXT else {}
        return {"available": False, "reason": reason, "label": LABEL, **off}

    def provider_label(out: dict) -> str:
        p = out.get("provider")
        return p.get("label") if isinstance(p, dict) and p.get("label") else (out.get("model") or "local AI")

    def finish(text: str, out: dict, extra: dict | None = None, live: bool = False) -> dict:
        text = plain_words((text or "").strip())
        removed = False
        if live:
            text, removed = drop_test_wording(text)
        if not text:
            return unavailable("AI service returned an empty answer")
        hits = guard_hits(text)
        if hits:
            log.warning("desk_ai_withheld hits=%s", hits[:3])
            return {**withheld(hits), "label": LABEL}
        return {"available": True, "text": text, "provider": provider_label(out), "label": LABEL, "ai": True,
                "checks": out.get("checks") or [],
                # T-2143: what the AI read from the knowledge library (title, date, source), shown under the answer
                "sources": [{k: s.get(k) for k in ("title", "published_at", "source_type", "source_name", "url")}
                            for s in (out.get("sources") or []) if isinstance(s, dict)][:5],
                "retrieval": out.get("retrieval"),
                "warnings": ((["removed a sentence that called live data test data"] if removed else [])
                             + (out.get("warnings") or []))[:4],
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **(extra or {})}

    def decision_text(out: dict) -> tuple[str, dict]:
        a = out.get("analysis") or {}
        parts = []
        if a.get("summary"):
            parts.append(f"Why it fired: {a['summary']}")
        checks = [str(x) for x in (a.get("risk_flags") or []) + (a.get("missing_information") or []) + (a.get("contradictions") or [])
                  if x][:4]
        if checks:
            parts.append("What to check: " + "; ".join(checks))
        dq = out.get("data_quality")
        quality = dq.get("label") or dq.get("status") if isinstance(dq, dict) else dq
        return "\n".join(parts), {"data_quality": quality}

    # T-1790: explanations are generated by ONE background worker (the local GPU runs one model request at a time);
    # jobs: key -> (future, make, asked by a reader), oldest first; failures: key -> (clock, body) answered once.
    jobs: dict[tuple, tuple[asyncio.Future, Callable[[], Awaitable[dict | None]], bool]] = {}
    running: dict[tuple, asyncio.Future] = {}   # the job being generated now
    failures: dict[tuple, tuple[float, dict]] = {}
    state: dict[str, Any] = {"loop": None, "worker": None, "ai_ok_at": None, "ai_tried": False}

    def idea_key(mode: str, idea: dict) -> tuple:
        return ("idea", mode, idea["idea_id"], idea_fingerprint(idea))   # T-1790: a changed card, a new explanation

    async def explain_idea(idea: dict, mode: str) -> dict:
        from ideas.explain import idea_evidence, quote_basis
        # T-1292: the option's price state now, which goes into the idea's card_state (29 Oct: plain quote state + age,
        # checked by AIAD against the answer). T-2502: never the owner's trades - an explanation is about the idea, and
        # it is cached per idea and shown to every viewer (the owner's trades are private, T-1981).
        quote = await quote_now(idea)
        ev = idea_evidence(idea, {"mode": mode.upper(), "note": "no computed review requested for this short explanation"},
                           quote)
        out = await _answer(EXPLAIN_IDEA_Q, ev, "desk_explain")
        if contradicts_direction(out.get("answer", ""), ev["idea"].get("direction")):
            return unavailable("the AI answer named the opposite market view of this card, so it is not shown")
        # T-2671: the quote this answer was written from, so a cached read can tell when the card moved on
        return finish(out.get("answer", ""), out, {"subject": {"idea_id": idea["idea_id"]},
                                                   "quote_basis": quote_basis(ev["idea"]["card_state"])})

    async def explain_decision(decision: dict) -> dict:
        out = await _explain(decision)
        text, extra = decision_text(out)
        return finish(text, out, {"subject": {"decision_id": decision["decision_id"]}, **extra})

    async def generate(make: Callable[[], Awaitable[dict | None]]) -> dict | None:
        """One explanation (None: a pre-generation found nothing to do). AIAD unavailable is an answer, not an error."""
        from ideas.aiad_text import AiadUnavailable
        try:
            async with lock:
                body = await make()
        except AiadUnavailable as exc:
            state["ai_tried"] = True
            state["ai_ok_at"] = None
            return unavailable(str(exc))
        if body is not None:
            state["ai_tried"] = True
        if body is not None and body.get("available"):
            state["ai_ok_at"] = clock()
        return body

    async def drain() -> None:
        while jobs:
            key = next((k for k, job in jobs.items() if job[2]), next(iter(jobs)))   # a reader's ask first
            fut, make, _ = jobs.pop(key)
            running[key] = fut
            body = cached(key)
            if body is None:
                try:
                    body = await generate(make)
                except Exception as exc:  # noqa: BLE001 - reported as this subject's answer, the worker goes on
                    log.warning("desk_ai_generate_failed key=%s error=%s", key[0], type(exc).__name__, exc_info=True)
                    body = unavailable(f"the AI explanation failed ({type(exc).__name__})")
                if body is not None and (body.get("available") or body.get("withheld")):
                    remember(key, body)
                elif body is not None:
                    for old in [k for k, (at, _) in failures.items() if clock() - at >= FAILED_HOLD_S]:
                        failures.pop(old, None)
                    failures[key] = (clock(), body)
            running.pop(key, None)
            if not fut.done():
                fut.set_result(body)

    def submit(key: tuple, make: Callable[[], Awaitable[dict | None]], asked: bool) -> asyncio.Future:
        """The running, queued or new job of ``key``; bounded: the oldest queued job is dropped (its reader asks
        again)."""
        if key in running:
            return running[key]
        if key in jobs:
            fut, old_make, was_asked = jobs[key]
            jobs[key] = (fut, old_make, was_asked or asked)
        else:
            fut = asyncio.get_running_loop().create_future()
            jobs[key] = (fut, make, asked)
            while len(jobs) > GENERATION_QUEUE_MAX:
                dropped, (old, _, _) = next(iter(jobs.items()))
                jobs.pop(dropped)
                if not old.done():
                    old.set_result(None)
        worker = state["worker"]
        if worker is None or worker.done():
            state["worker"] = asyncio.ensure_future(drain())
        return fut

    def pending() -> dict:
        return {"available": False, "pending": True, "retry_after_s": PENDING_RETRY_S,
                "reason": "the AI is writing this explanation", "label": LABEL}

    def pregenerate(idea_ids: list[str]) -> None:
        """T-1790 (b), on the loop: new live ideas are explained before anyone opens them, only while the AI answered
        within PREGEN_AI_FRESH_S (a stopped AI is never asked again) and the market is in session; one job per idea.
        T-1812: before any explanation was generated since the start the AI's state is unknown, so the first new idea
        is tried once (the loop is bound at startup): an AI that is off fails that one call and is not asked again."""
        ok_at = state["ai_ok_at"]
        unknown = not state["ai_tried"]
        if not unknown and (ok_at is None or clock() - ok_at > PREGEN_AI_FRESH_S):
            return
        from ideas.market_context import in_session
        if not in_session():
            return
        state["ai_tried"] = True   # the unknown state is probed by ONE job, never by every idea of a burst
        for idea_id in idea_ids[:1 if unknown else PREGEN_IDS_MAX]:
            async def make(idea_id=idea_id) -> dict | None:
                idea = await asyncio.to_thread(live_store.idea, idea_id)
                if idea is None or cached(idea_key("live", idea)):
                    return None
                body = await explain_idea(idea, "live")
                if body.get("available") or body.get("withheld"):
                    remember(idea_key("live", idea), body)
                if body.get("available"):
                    state["ai_ok_at"] = clock()   # T-1812: the startup probe (or any pre-generation) found the AI up
                return None
            submit(("pregen", idea_id), make, asked=False)

    def on_change(body: dict) -> None:
        """Change-bus listener (writer thread): a new live idea is handed to the loop for pre-generation."""
        loop = state["loop"]
        if body.get("type") != "new_idea" or loop is None or loop.is_closed():
            return
        ids = [str(i) for i in (body.get("ids") or ())]
        if ids:
            loop.call_soon_threadsafe(pregenerate, ids)

    bus = getattr(live_store, "change_bus", None)
    if bus is not None and hasattr(bus, "add_listener"):
        bus.add_listener(on_change)

    @router.get("/api/ideas/desk/ai/explain")
    async def desk_ai_explain(idea_id: str | None = Query(default=None, max_length=120),
                              decision_id: str | None = Query(default=None, max_length=120),
                              mode: str = Query(default="live", pattern="^live$")):
        """The cached explanation, else ``pending`` at once while ONE background generation per key runs (T-1790: the
        route never waits for the model; the desk asks again after ``retry_after_s``). ``inline_wait_s`` (default 0)
        exists only for tests whose fake provider answers in the same loop turn."""
        if not idea_id and not decision_id:
            raise HTTPException(422, "idea_id or decision_id is required")
        state["loop"] = asyncio.get_running_loop()
        if idea_id:
            idea = await asyncio.to_thread(live_store.idea, idea_id)
            if idea is None:
                raise HTTPException(404, "Idea not found")
            key = idea_key(mode, idea)
            pre = jobs.pop(("pregen", idea_id), None)   # the reader's own job replaces a queued pre-generation
            if pre is not None and not pre[0].done():
                pre[0].set_result(None)
            make = lambda: explain_idea(idea, mode)   # noqa: E731
        else:
            decision = await asyncio.to_thread(repo.decision, decision_id)
            if decision is None:
                raise HTTPException(404, "Decision not found")
            key = ("decision", decision_id)
            make = lambda: explain_decision(decision)   # noqa: E731
        hit = cached(key)
        if hit and idea_id and isinstance(hit.get("quote_basis"), dict):
            # T-2671 (live 2 Nov): the cached answer was written from an earlier quote; once the card's quote state or
            # a premium figure it states changed, it is written again (an answer naming no price stays cached)
            from ideas.explain import explanation_outdated, quote_state
            why = explanation_outdated(hit.get("text") or "", hit["quote_basis"], quote_state(await quote_now(idea)))
            if why:
                log.info("desk_ai_explain_outdated idea=%s why=%s", idea_id, why)
                cache.pop(key, None)
                hit = None
        if hit:
            return hit
        failed = failures.pop(key, None)
        if failed and clock() - failed[0] < FAILED_HOLD_S:
            return failed[1]
        from ideas.aiad_text import runtime_off
        if await asyncio.to_thread(runtime_off):   # T-3040: known off: said at once, no generation job for this card
            return unavailable(ai_state.AI_OFF_TEXT)
        fut = submit(key, make, asked=True)
        if fut.done():
            body = fut.result()
        elif inline_wait_s <= 0:
            return pending()   # T-1790: never wait for the model; the generation runs on after this answer
        else:
            try:
                body = await asyncio.wait_for(asyncio.shield(fut), inline_wait_s)
            except asyncio.TimeoutError:
                return pending()
        if body is None:
            return pending()
        failures.pop(key, None)   # answered here: not again
        return body

    @router.post("/api/ideas/desk/ai/ask")
    async def desk_ai_ask(body: AskBody, request: Request):
        from shared.observability.service_token import from_this_pc
        from ideas.aiad_text import AiadUnavailable
        from ideas.explain import compact_decision, idea_evidence
        focus: dict[str, Any] | None = None
        if body.idea_id:
            idea = await asyncio.to_thread(live_store.idea, body.idea_id)
            if idea is None:
                raise HTTPException(404, "Idea not found")
            focus = idea_evidence(idea, {"mode": body.mode.upper()}, await quote_now(idea))
        elif body.decision_id:
            d = await asyncio.to_thread(repo.decision, body.decision_id)
            if d is None:
                raise HTTPException(404, "Decision not found")
            focus = {"decision": compact_decision(d)}
        today = _today_ist()
        ideas = await asyncio.to_thread(load_day_ideas, live_store, today)
        # Rehearsal 9 Oct: the answer said "no user trades" while one was open. MIA's decisions are not the user's
        # trades; the user's own trades come from the Trade Tracker summary (personal_summary_router), read-only.
        # T-2498: asking is allowed from a view-only screen (T-1768), but the owner's trades go into the evidence only
        # for the owner: the web write proxy marks the owner's writes (from_this_pc), nobody else can set the marker.
        personal = await personal_safe() if from_this_pc(request.headers) else OWNER_ONLY_PERSONAL
        evidence = with_day_ideas({
            "note": "ideas service evidence (MarketMind never places orders: its ideas are not traded by the system). "
                    "The system's ideas are not the user's trades; the user's own trades are in 'personal_trades'.",
            "focus_note": "'focus' is the row the user has open on the desk (none when that row has no idea or "
                          "decision). Answer in plain words, never field names.",
            "ideas_note": IDEAS_NOTE, "data_mode": LIVE_LABEL, "session": today,
            "is_today": True, "focus": focus,
            "personal_trades": personal}, ideas)
        try:
            await asyncio.wait_for(lock.acquire(), ASK_LOCK_WAIT_S)
        except asyncio.TimeoutError:
            return unavailable("busy with another AI request; try again in a moment")
        try:
            out = await _answer(body.question, evidence, "desk_ask")
        except AiadUnavailable as exc:
            return unavailable(str(exc))
        finally:
            lock.release()
        return finish(out.get("answer", ""), out, {"question": body.question, "focus": bool(focus)}, live=True)

    async def _personal(day: str | None = None) -> dict:
        if personal_fn is not None:
            return await personal_fn(day)
        if day and day != _today_ist():
            from ideas.personal_summary_router import fetch_past_day, summarise_past_day
            raw, reason = await fetch_past_day(tracker_url, day)
            return summarise_past_day(raw, day) if raw is not None else {"available": False, "date": day, "reason": reason}
        try:
            from ideas.personal_closed_router import fetch_tracker
            from ideas.personal_summary_router import _risk_block, summarise, tracker_has_budget
        except ImportError as exc:   # the summary route is optional; the debrief says what is missing
            return {"available": False, "reason": f"personal summary unavailable ({type(exc).__name__})"}
        raw, reason = await fetch_tracker(tracker_url)
        if raw is None:
            return {"available": False, "reason": reason}
        block, risk_reason = (None, None) if tracker_has_budget(raw) else await _risk_block(raw)
        return summarise(raw, block, risk_reason)

    async def quote_now(idea: dict) -> dict:
        """T-1292: the option's price state now, for the AI's data-quality part (no-wait read, never waits for Kite)."""
        contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else None
        ts = str((contract or {}).get("tradingsymbol") or "").upper()
        if not ts:
            return {"state": "NOT_AN_OPTION", "note": "stock idea: no option quote applies"}
        try:
            from datetime import datetime as _dt, timezone as _tz
            from ideas.ideas import liquidity
            answers = await liquidity.prefetch_contract_quotes([contract], wait=False)
            block = liquidity.display_quote((answers or {}).get(ts) or (None, "no quote read"), _dt.now(_tz.utc))
            return {k: block.get(k) for k in ("state", "bid", "ask", "ltp", "as_of", "age_s", "reason")}
        except Exception as exc:   # noqa: BLE001 - the gap is stated, never hidden
            return {"state": "UNAVAILABLE", "reason": f"quote read failed ({type(exc).__name__})"}

    async def personal_safe(day: str | None = None) -> dict:
        try:
            return await _personal(day)
        except Exception as exc:   # noqa: BLE001 - the answer still runs; the gap is stated in the evidence
            return {"available": False, "reason": f"Trade Tracker read failed ({type(exc).__name__})"}

    @router.get("/api/ideas/desk/ai/debrief")
    async def desk_ai_debrief(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        from ideas.aiad_text import AiadUnavailable
        day = date or _today_ist()
        key = ("debrief", day)
        hit = cached(key)
        if hit and clock() - cache[key][0] < 600:
            return hit
        ideas = await asyncio.to_thread(load_day_ideas, live_store, day)
        try:
            personal = await _personal(day)
        except Exception as exc:   # noqa: BLE001 - the debrief still runs; the gap is stated in the evidence
            personal = {"available": False, "date": day, "reason": f"Trade Tracker read failed ({type(exc).__name__})"}
        evidence = with_day_ideas({
            "note": "One session of the ideas service (MarketMind never places orders: its ideas are not traded by the system) "
                    "plus the user's own trades "
                    "from the Trade Tracker (advisory, read-only).",
            "ideas_note": IDEAS_NOTE, "data_mode": LIVE_LABEL, "session": day, "is_today": day == _today_ist(),
            "your_trades": personal}, ideas)
        if lock.locked():
            return unavailable("busy with another AI request; try again in a moment")
        async with lock:
            try:
                out = await _answer(DEBRIEF_Q, evidence, "desk_debrief")
            except AiadUnavailable as exc:
                return unavailable(str(exc))
        body = finish(out.get("answer", ""), out, {"session": day}, live=True)
        if body.get("available"):
            remember(key, body)
        return body

    def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
        """T-1812: the service's event loop, captured at startup (api.py lifespan), so a new idea is pre-generated
        before anyone opens Explain (the change bus calls on_change from a writer thread, which has no loop)."""
        state["loop"] = loop

    router.bind_loop = bind_loop
    return router
