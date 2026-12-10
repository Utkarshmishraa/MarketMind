"""The Desk's AI note (restored 9 Nov 2026, owner: "refactor, not change"): GET /api/ideas/desk/ai/explain?idea_id=..

The selected idea's short AI-written note - why it fired, what to check, data quality - from ai's grounded Q&A
(``market/answer_question``, every figure checked against the evidence). The old Desk's explain route, moved back from
git (desk_ai_router.py before the 8 Nov rebuild) without its ask and debrief routes (no page asks them now).

Cached per idea and per evidence fingerprint (``idea_fingerprint``: what the card shows), so a changed card explains
again and an event that changes nothing on the card does not. T-1790: answered at once from that cache, else ``pending``
while one background generation per key runs; the Desk asks again for that one card. The evidence is the idea alone,
never the owner's trades (T-2502), so one cached answer is safe for any viewer.

Rules (CLAUDE.md, D-006): AI never approves, sizes or executes a trade. ai's own output guard refuses trade
instructions, advice and predictions; this module adds a second guard for approve / sizing wording and withholds such
text. Every answer is labelled AI with its provider. Nothing here writes a decision or places, changes or cancels an
order. When ai is unavailable the route answers ``available: false`` with the reason (never a blank).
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

import ai_state

log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

from ideas.clock import IST
LABEL = "AI-written - please verify. Advisory only: AI never approves, sizes or executes a trade."
CACHE_SECONDS = 20 * 60
# T-2815: the AI runtime's answer when no local model is installed (generation unavailable: no installed local model ...)
NO_MODEL_PREFIX = "generation unavailable"


def is_ai_off(reason) -> bool:
    """The plain off state: the AI stopped, or no local model to generate with (never a raw runtime reason on the Desk)."""
    return reason == ai_state.AI_OFF_TEXT or str(reason or "").startswith(NO_MODEL_PREFIX)


CACHE_MAX = 300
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
    "'entered' is true, otherwise say it has not entered, for the reason card_state.entry gives); and whether the "
    "data is live or replay and what is missing. State the market view exactly as the evidence's 'direction' says. "
    "The idea's 'card_state' is what the card shows: never say the idea entered or is an active trade unless "
    "card_state.entered is true. For data quality use card_state.quote and quote_words and every field marked "
    "UNAVAILABLE: call the price live only when card_state.quote is 'live'; when it is 'missing' or 'stale' say so "
    "in those words (no live quote / stale quote); never say nothing is missing unless card_state.quote is 'live'. "
    "Name the option's price only as card_state.quote_prices gives it, with its time card_state.quote_as_of. "
    "Describe; no instructions. Under 120 words.")

# Second guard (core side). ai already refuses buy/sell/advice/predictions; the desk additionally never shows AI text
# that talks about approving or sizing a trade (the user decides; sizing is computed in code, never by AI).
_GUARD = [
    ("approve wording", re.compile(r"\b(approv(e|es|ing)|reject (it|this|the idea))\b", re.IGNORECASE)),
    ("sizing wording", re.compile(
        r"\b(position[- ]siz\w*|siz(e|ing) (the|your|this|a) (position|trade)|how many (lots|shares|units)|"
        r"(take|trade|use|add) \d+ lots?|lots? to (take|trade))\b", re.IGNORECASE)),
    ("execution wording", re.compile(r"\b(place (an? |the )?order|execute (it|this|the trade))\b", re.IGNORECASE)),
]


# Rehearsal 9 Oct 2026: the answer echoed evidence keys ("no user trades in personal_trades", "`focus`"). ai's desk
# task is told not to and post-filters its answer (aiad trade_desk.plain_field_names); this is the same safety net on
# the core side for every desk AI text (the decision explanation does not pass through ai's desk task). Snake_case
# keys anywhere; a single-word key only when written as a key (backticks or quotes).
PLAIN_KEYS = {"personal_trades": "your own trades",
              "your_trades": "your own trades", "open_legs": "open trades", "day_totals": "today's totals",
              "r_multiple_now": "trade R now", "ideas_by_status": "ideas by status", "initial_stop": "stop at entry",
              "current_stop": "current stop", "stop_at_entry": "stop at entry", "stop_moved_at": "when the stop last moved",
              "stop_ended_at": "when it ended", "closed_legs_latest": "latest closed trades",
              "day_ideas": "today's ideas", "ideas_list": "the idea list", "ideas_total": "ideas in total",
              "alert_events_by_type": "alerts by type", "data_mode": "data mode", "risk_today": "today's risk facts",
              "used_basis": "how used is counted", "is_today": "today", "ideas_listed_note": "listed ideas note"}
WORD_KEYS = {"focus": "the row you have open", "session": "the session"}
_QUOTED_KEY = re.compile(r"(?:\bthe )?[`'\"]([A-Za-z][A-Za-z0-9_]*)[`'\"]( row\b)?", re.IGNORECASE)
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


# live 10 Dec 2026: "This idea fired due to NEW IDEA event at 09:30:00 IST on 2026-12-10": event codes and machine dates
# are not words for a reader
_EVENT_CODES = ((re.compile(r"\b(?:an? |the )?NEW[ _]IDEA(?: event)?\b"), "a new alert"),
                (re.compile(r"\b(?:an? |the )?ACTIVATED(?: event)?\b"), "the entry alert"))
_ISO_DAY = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_ZERO_SECONDS = re.compile(r"\b(\d{2}:\d{2}):00(?= IST\b)")


def _day_words(m: re.Match) -> str:
    try:
        day = datetime.fromisoformat(m.group(1))
    except ValueError:
        return m.group(1)
    return f"{day.day} {day:%b %Y}"


def plain_words(text: str) -> str:
    for code, words in _EVENT_CODES:
        text = code.sub(words, text or "")
    text = _ZERO_SECONDS.sub(r"\1", _ISO_DAY.sub(_day_words, text or ""))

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
    from ideas.explain import idea_direction, idea_entered
    from ideas.ideas.level_check import stop_pair
    contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else {}
    card = {k: idea.get(k) for k in FINGERPRINT_FIELDS}
    card.update(entered=idea_entered(idea), initial_stop=stop_pair(idea)["stop_initial"], direction=idea_direction(idea),
                contract=contract.get("tradingsymbol"), realised=len(idea.get("realised_legs") or []))
    return hashlib.sha1(json.dumps(card, sort_keys=True, default=str).encode()).hexdigest()[:16]


def guard_hits(text: str) -> list[str]:
    return [f"{name}: {m.group(0).lower()}" for name, rx in _GUARD for m in rx.finditer(text or "")]


def withheld(hits: list[str]) -> dict[str, Any]:
    return {"available": False, "withheld": True,
            "reason": "AI text withheld: it mentioned " + hits[0].split(":")[0]
                      + ". The AI never approves, sizes or executes a trade; you decide."}


_TEST_WORDS = re.compile(r"\b(test data|test session|replay(ed)?|historical (test )?data|simulated data|demo data)\b",
                         re.IGNORECASE)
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


# T-3920 (live 10 Dec 2026: "The idea has entered" on a card reading "Not triggered yet"): whether the entry is reached
# moves with the price, while a note is kept for minutes; the card's Trade levels say it, the note does not.
_ENTRY_STATE = re.compile(
    r"\bentry (?:level|price) (?:was|has been|is) (?:not (?:yet )?)?(?:reached|triggered|crossed|hit)\b"
    r"|\b(?:idea|trade|it) (?:has|had|is|was) (?:not )?(?:yet )?(?:already |now |been )?(?:entered|activated|triggered)\b"
    r"|\b(?:idea|trade) (?:entered|activated)\b", re.IGNORECASE)
_SENTENCE_GAP = re.compile(r"((?<=[.!?])\s+|\n+)")
_PART_HEAD = re.compile(r"^\W*(?:why it fired|what to check|data quality)\W*:\**\s*", re.IGNORECASE)


def drop_entry_state(text: str) -> str:
    """The note without its sentences on whether the entry is reached; a part's heading stays."""
    pieces = _SENTENCE_GAP.split(text or "")
    for i in range(0, len(pieces), 2):
        if _ENTRY_STATE.search(pieces[i]):
            head = _PART_HEAD.match(pieces[i])
            pieces[i] = head.group(0) if head else ""
    return re.sub(r"[ \t]{2,}", " ", "".join(pieces)).strip()


def build_router(live_store, *, answer_fn: Callable[..., Awaitable[dict]] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 inline_wait_s: float = EXPLAIN_INLINE_WAIT_S,
                 explain_fn: Callable[[dict, dict | None], dict | None] | None = None) -> APIRouter:
    router = APIRouter()
    if explain_fn is None:
        from ideas.alerts.second_opinion import fetch_explanation as explain_fn
    cache: dict[tuple, tuple[float, dict]] = {}
    lock = asyncio.Lock()   # one AI request at a time from the desk (the local GPU runs one model request at a time)

    async def _answer(question: str, evidence: dict, purpose: str) -> dict:
        if answer_fn is not None:
            return await answer_fn(question, evidence, purpose)
        from ideas.ai_text import answer
        return await answer(question, evidence, purpose)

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
        # T-2815: no local model to generate with is the same plain off state, never a raw runtime reason
        off = {"ai_off": True} if is_ai_off(reason) else {}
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
        # checked by ai against the answer). T-2502: never the owner's trades - an explanation is about the idea, and
        # it is cached per idea and shown to every viewer (the owner's trades are private, T-1981).
        quote = await quote_now(idea)
        ev = idea_evidence(idea, {"mode": mode.upper(), "note": "no computed review requested for this short explanation"},
                           quote)
        out = await _answer(EXPLAIN_IDEA_Q, ev, "desk_explain")
        if contradicts_direction(out.get("answer", ""), ev["idea"].get("direction")):
            return unavailable("the AI answer named the opposite market view of this card, so it is not shown")
        # T-2671: the quote this answer was written from, so a cached read can tell when the card moved on
        return finish(drop_entry_state(out.get("answer", "")), out, {"subject": {"idea_id": idea["idea_id"]},
                                                   "quote_basis": quote_basis(ev["idea"]["card_state"])})

    # T-3790 (live 17 and 19 Nov 2026: the code-template note never reached the reader): the template is written by code
    # in ai, with no language model, so it is read apart from the model-written note - never inside its generation, never
    # behind the one-model-request lock - and rides on every answer of the route (ready, pending, off, unavailable).
    # cards: (alert, score) -> (clock, card or None); a card that came is kept CACHE_SECONDS, a failed read FAILED_HOLD_S.
    cards: dict[tuple, tuple[float, dict | None]] = {}

    async def explainer_for(idea_id: str) -> dict:
        """T-3656: {"explainer": block} of the idea's newest alert snapshot ({} while the explainer is off or the idea
        has no snapshot). The verdict is the numeric score's; ai's code template only adds words (or "explanation
        unavailable")."""
        from ideas.alerts import second_opinion as so
        if so.settings().get("explainer", "owner") == "off":
            return {}

        def read() -> dict | None:
            with live_store.connect() as conn:
                return so.idea_snapshot(conn, idea_id)
        snap = await asyncio.to_thread(read)
        if snap is None:
            return {}
        card = None
        if so.numeric_verdict(snap["score"]):   # review C F-6: no measured skill, no words asked for
            key = (snap["alert_id"], json.dumps(snap["score"], sort_keys=True, default=str))
            hit = cards.get(key)
            if hit and clock() - hit[0] < (CACHE_SECONDS if hit[1] is not None else FAILED_HOLD_S):
                card = hit[1]
            else:
                card = await asyncio.to_thread(explain_fn, snap["facts"], snap["score"])
                if len(cards) >= CACHE_MAX:
                    cards.clear()
                cards[key] = (clock(), card)
        return {"explainer": so.explainer_block(snap, card)}

    async def generate(make: Callable[[], Awaitable[dict | None]]) -> dict | None:
        """One explanation (None: a pre-generation found nothing to do). ai unavailable is an answer, not an error."""
        from ideas.ai_text import AiadUnavailable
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
    async def desk_ai_explain(request: Request, idea_id: str = Query(min_length=1, max_length=120),
                              mode: str = Query(default="live", pattern="^live$")):
        """The note, with the T-3656 explainer block (the code-template note, T-3790) only for a viewer the owner-only
        flag lets see it (the web server marks the owner's read: ask_contract.OWNER_READ_HEADER)."""
        from ideas.alerts import second_opinion as so
        from ideas.ask_contract import OWNER_READ_HEADER
        body = await explain_answer(idea_id, mode)
        if isinstance(body, dict) and so.explainer_shown(so.settings(), request.headers.get(OWNER_READ_HEADER) == "1"):
            body = {**body, **await explainer_for(idea_id)}   # T-3790: on every answer, the model's note ready or not
        return body

    async def explain_answer(idea_id: str, mode: str):
        """The cached explanation, else ``pending`` at once while ONE background generation per key runs (T-1790: the
        route never waits for the model; the desk asks again after ``retry_after_s``). ``inline_wait_s`` (default 0)
        exists only for tests whose fake provider answers in the same loop turn."""
        state["loop"] = asyncio.get_running_loop()
        idea = await asyncio.to_thread(live_store.idea, idea_id)
        if idea is None:
            raise HTTPException(404, "Idea not found")
        key = idea_key(mode, idea)
        pre = jobs.pop(("pregen", idea_id), None)   # the reader's own job replaces a queued pre-generation
        if pre is not None and not pre[0].done():
            pre[0].set_result(None)
        make = lambda: explain_idea(idea, mode)   # noqa: E731
        hit = cached(key)
        if hit and isinstance(hit.get("quote_basis"), dict):
            # T-2671 (live 2 Nov): the cached answer was written from an earlier quote; once the card's quote state or
            # a premium figure it states changed, it is written again (an answer naming no price stays cached)
            # T-3920: or the card's entry state moved (the price went back under, or again past, the entry level)
            from ideas.explain import card_state, explanation_outdated
            why = explanation_outdated(hit.get("text") or "", hit["quote_basis"], card_state(idea, await quote_now(idea)))
            if why:
                log.info("desk_ai_explain_outdated idea=%s why=%s", idea_id, why)
                cache.pop(key, None)
                hit = None
        if hit:
            return hit
        failed = failures.pop(key, None)
        if failed and clock() - failed[0] < FAILED_HOLD_S:
            return failed[1]
        from ideas.ai_text import runtime_off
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
    def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
        """T-1812: the service's event loop, captured at startup (api.py lifespan), so a new idea is pre-generated
        before anyone opens Explain (the change bus calls on_change from a writer thread, which has no loop)."""
        state["loop"] = loop

    router.bind_loop = bind_loop
    return router
