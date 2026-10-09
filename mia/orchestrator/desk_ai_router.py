"""Desk AI assistant (9 Oct 2026 demo): short AIAD-written help on the Orchestrator desk v2.

Three read-only routes, all advisory and labelled "AI-written - please verify":

* ``GET  /api/orchestrator/desk/ai/explain?idea_id=..|decision_id=..`` - why this row fired, what to check, data
  quality. Ideas go to AIAD's grounded Q&A (``market/answer_question``, every figure checked against the evidence);
  decisions go to ``market/explain_decision`` (data quality computed in code, the model cannot upgrade it).
  Cached per subject and per state (an idea's status and event count), so a new event explains again.
* ``POST /api/orchestrator/desk/ai/ask`` - a question about the selected row (focus) and today's session, answered
  by AIAD's trade-desk task (``market/answer_question``) from MIA's own evidence.
* ``GET  /api/orchestrator/desk/ai/debrief`` - after-close session debrief: today's ideas, decisions and the user's
  own trades (Trade Tracker summary, read-only), answered by the same grounded task.

Rules (CLAUDE.md, D-006): AI never approves, sizes or executes a trade. AIAD's own output guard refuses trade
instructions, advice and predictions; this module adds a second guard for approve / sizing wording and withholds
such text. Nothing here writes a decision, places, changes or cancels an order, or makes a sound. When AIAD is
unavailable the route answers ``available: false`` with the reason (never a blank).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
LABEL = "AI-written - please verify. Advisory only: AI never approves, sizes or executes a trade."
CACHE_SECONDS = 20 * 60
CACHE_MAX = 300
ASK_LOCK_WAIT_S = 25.0

EXPLAIN_IDEA_Q = (
    "In three short parts with these exact headings - 'Why it fired:', 'What to check:', 'Data quality:' - describe "
    "this idea from the evidence only: the rule reasons and events that opened it; the facts in the evidence worth "
    "verifying (entry, initial and current stop, targets, contract and expiry, time since entry); and whether the "
    "data is live or replay and what is missing. Describe; no instructions. Under 120 words.")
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


# Rehearsal 9 Oct 2026: the answer echoed evidence keys ("no user trades in decisions_today", "`focus`"). AIAD's desk
# task is told not to and post-filters its answer (aiad trade_desk.plain_field_names); this is the same safety net on
# the MIA side for every desk AI text (the decision explanation does not pass through AIAD's desk task). Snake_case
# keys anywhere; a single-word key only when written as a key (backticks or quotes).
PLAIN_KEYS = {"decisions_today": "today's decisions", "no_trade_cycles_today": "no-trade cycles today",
              "no_trade_cycles": "no-trade cycles", "personal_trades": "your own trades",
              "your_trades": "your own trades", "open_legs": "open trades", "day_totals": "today's totals",
              "r_multiple_now": "trade R now", "ideas_by_status": "ideas by status", "initial_stop": "stop at entry",
              "current_stop": "current stop", "closed_legs_latest": "latest closed trades"}
WORD_KEYS = {"focus": "the row you have open", "session": "the session", "decisions": "the decisions"}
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


def guard_hits(text: str) -> list[str]:
    return [f"{name}: {m.group(0).lower()}" for name, rx in _GUARD for m in rx.finditer(text or "")]


def withheld(hits: list[str]) -> dict[str, Any]:
    return {"available": False, "withheld": True,
            "reason": "AI text withheld: it mentioned " + hits[0].split(":")[0]
                      + ". The AI never approves, sizes or executes a trade; you decide."}


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    idea_id: str | None = Field(default=None, max_length=120)
    decision_id: str | None = Field(default=None, max_length=120)
    mode: str = Field(default="live", pattern="^(live|replay)$")


def _today_ist() -> str:
    return datetime.now(IST).date().isoformat()


def _slim_idea(i: dict[str, Any]) -> dict[str, Any]:
    events = i.get("events") or []
    return {"idea_id": i.get("idea_id"), "symbol": i.get("symbol"), "kind": i.get("kind"),
            # words the AIAD answer guard accepts when echoed (it rejects bare buy / sell / short, even as labels)
            "side": {"BUY": "long-side", "SELL": "bearish-side"}.get(str(i.get("side") or "").upper(), i.get("side")),
            "status": i.get("status"), "entry": i.get("entry"), "stop": i.get("stop"),
            "targets": (i.get("targets") or [])[:2], "events": [e.get("type") for e in events[-4:]],
            "opened_at": (events[0].get("at") if events else None) or i.get("entry_at")}


def build_router(repo, live_store, tracker_url: str | None = None, *,
                 answer_fn: Callable[..., Awaitable[dict]] | None = None,
                 explain_fn: Callable[[dict], Awaitable[dict]] | None = None,
                 personal_fn: Callable[[str | None], Awaitable[dict]] | None = None,
                 replay_store_fn: Callable[[], Any] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> APIRouter:
    router = APIRouter()
    cache: dict[tuple, tuple[float, dict]] = {}
    lock = asyncio.Lock()   # one AI request at a time from the desk (the local GPU runs one model request at a time)

    async def _answer(question: str, evidence: dict, purpose: str) -> dict:
        if answer_fn is not None:
            return await answer_fn(question, evidence, purpose)
        from orchestrator.aiad_text import answer
        return await answer(question, evidence, purpose)

    async def _explain(decision: dict) -> dict:
        if explain_fn is not None:
            return await explain_fn(decision)
        from orchestrator.aiad_text import explain_decision
        return await explain_decision(decision)

    def store_for(mode: str):
        if mode == "live":
            return live_store
        if replay_store_fn is not None:
            return replay_store_fn()
        from orchestrator import test_mode
        from orchestrator.ideas.store import IdeaStore
        gate = test_mode.status()
        if not gate["active"]:   # 8 Oct: never replay/TEST data while the market session is live
            raise HTTPException(403, f"Test mode unavailable: {gate['reason']}")
        store = IdeaStore(Path(gate["database"]), "REPLAY")
        store.initialize()
        return store

    def cached(key: tuple) -> dict | None:
        hit = cache.get(key)
        if hit and clock() - hit[0] < CACHE_SECONDS:
            return {**hit[1], "cached": True}
        return None

    def remember(key: tuple, body: dict) -> None:
        if len(cache) >= CACHE_MAX:
            for k in sorted(cache, key=lambda k: cache[k][0])[: CACHE_MAX // 4]:
                cache.pop(k, None)
        cache[key] = (clock(), body)

    def unavailable(reason: str) -> dict:
        return {"available": False, "reason": reason, "label": LABEL}

    def provider_label(out: dict) -> str:
        p = out.get("provider")
        return p.get("label") if isinstance(p, dict) and p.get("label") else (out.get("model") or "AIAD")

    def finish(text: str, out: dict, extra: dict | None = None) -> dict:
        text = plain_words((text or "").strip())
        if not text:
            return unavailable("AIAD returned an empty answer")
        hits = guard_hits(text)
        if hits:
            log.warning("desk_ai_withheld hits=%s", hits[:3])
            return {**withheld(hits), "label": LABEL}
        return {"available": True, "text": text, "provider": provider_label(out), "label": LABEL, "ai": True,
                "checks": out.get("checks") or [], "warnings": (out.get("warnings") or [])[:4],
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

    @router.get("/api/orchestrator/desk/ai/explain")
    async def desk_ai_explain(idea_id: str | None = Query(default=None, max_length=120),
                              decision_id: str | None = Query(default=None, max_length=120),
                              mode: str = Query(default="live", pattern="^(live|replay)$")):
        if not idea_id and not decision_id:
            raise HTTPException(422, "idea_id or decision_id is required")
        from orchestrator.aiad_text import AiadUnavailable
        if idea_id:
            idea = await asyncio.to_thread(store_for(mode).idea, idea_id)
            if idea is None:
                raise HTTPException(404, "Idea not found")
            key = ("idea", mode, idea_id, idea.get("status"), len(idea.get("events") or []))
        else:
            decision = await asyncio.to_thread(repo.decision, decision_id)
            if decision is None:
                raise HTTPException(404, "Decision not found")
            key = ("decision", decision_id)
        hit = cached(key)
        if hit:
            return hit
        if lock.locked():
            return unavailable("busy with another AI request; it will be asked again shortly")
        async with lock:
            try:
                if idea_id:
                    from orchestrator.explain import idea_evidence
                    ev = idea_evidence(idea, {"mode": mode.upper(),
                                              "note": "no computed review requested for this short explanation"})
                    ev["personal_trades"] = await personal_safe()   # rehearsal 9 Oct: the user's own trades too
                    out = await _answer(EXPLAIN_IDEA_Q, ev, "desk_explain")
                    body = finish(out.get("answer", ""), out, {"subject": {"idea_id": idea_id}})
                else:
                    out = await _explain(decision)
                    text, extra = decision_text(out)
                    body = finish(text, out, {"subject": {"decision_id": decision_id}, **extra})
            except AiadUnavailable as exc:
                return unavailable(str(exc))
        if body.get("available") or body.get("withheld"):
            remember(key, body)
        return body

    @router.post("/api/orchestrator/desk/ai/ask")
    async def desk_ai_ask(body: AskBody):
        from orchestrator.aiad_text import AiadUnavailable
        from orchestrator.explain import compact_decision, fit, idea_evidence
        focus: dict[str, Any] | None = None
        if body.idea_id:
            idea = await asyncio.to_thread(store_for(body.mode).idea, body.idea_id)
            if idea is None:
                raise HTTPException(404, "Idea not found")
            focus = idea_evidence(idea, {"mode": body.mode.upper()})
        elif body.decision_id:
            d = await asyncio.to_thread(repo.decision, body.decision_id)
            if d is None:
                raise HTTPException(404, "Decision not found")
            focus = {"decision": compact_decision(d)}
        decisions = await asyncio.to_thread(repo.decisions_for_date, _today_ist())
        traded = [compact_decision(d) for d in decisions if d.get("decision") not in ("NO_TRADE", "CONTEXT")][:8]
        # Rehearsal 9 Oct: the answer said "no user trades" while one was open. MIA's decisions are not the user's
        # trades; the user's own trades come from the Trade Tracker summary (personal_summary_router), read-only.
        personal = await personal_safe()
        evidence = fit({"note": "MIA Orchestrator evidence (SHADOW: MIA's ideas are not traded by the system). "
                                "'focus' is the row the user has open on the desk. 'decisions_today' are MIA's own "
                                "decisions, not the user's trades; the user's own trades (open and closed today) are "
                                "in 'personal_trades' from the Trade Tracker. Answer in plain words, never field names.",
                        "focus": focus, "session": _today_ist(), "decisions_today": traded,
                        "no_trade_cycles_today": sum(1 for d in decisions if d.get("decision") == "NO_TRADE"),
                        "personal_trades": personal})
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
        return finish(out.get("answer", ""), out, {"question": body.question, "focus": bool(focus)})

    async def _personal(day: str | None = None) -> dict:
        if personal_fn is not None:
            return await personal_fn(day)
        if day and day != _today_ist():
            from orchestrator.personal_summary_router import fetch_past_day, summarise_past_day
            raw, reason = await fetch_past_day(tracker_url, day)
            return summarise_past_day(raw, day) if raw is not None else {"available": False, "date": day, "reason": reason}
        try:
            from orchestrator.personal_closed_router import fetch_tracker
            from orchestrator.personal_summary_router import _risk_block, summarise
        except ImportError as exc:   # the summary route is optional; the debrief says what is missing
            return {"available": False, "reason": f"personal summary unavailable ({type(exc).__name__})"}
        raw, reason = await fetch_tracker(tracker_url)
        if raw is None:
            return {"available": False, "reason": reason}
        block, risk_reason = await _risk_block(raw)
        return summarise(raw, block, risk_reason)

    async def personal_safe(day: str | None = None) -> dict:
        try:
            return await _personal(day)
        except Exception as exc:   # noqa: BLE001 - the answer still runs; the gap is stated in the evidence
            return {"available": False, "reason": f"Trade Tracker read failed ({type(exc).__name__})"}

    @router.get("/api/orchestrator/desk/ai/debrief")
    async def desk_ai_debrief(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        from orchestrator.aiad_text import AiadUnavailable
        from orchestrator.explain import compact_decision, fit
        day = date or _today_ist()
        key = ("debrief", day)
        hit = cached(key)
        if hit and clock() - cache[key][0] < 600:
            return hit
        ideas = await asyncio.to_thread(live_store.ideas, None, 60, day)
        decisions = await asyncio.to_thread(repo.decisions_for_date, day)
        traded = [compact_decision(d) for d in decisions if d.get("decision") not in ("NO_TRADE", "CONTEXT")][:10]
        status_counts: dict[str, int] = {}
        for i in ideas:
            status_counts[str(i.get("status"))] = status_counts.get(str(i.get("status")), 0) + 1
        try:
            personal = await _personal(day)
        except Exception as exc:   # noqa: BLE001 - the debrief still runs; the gap is stated in the evidence
            personal = {"available": False, "date": day, "reason": f"Trade Tracker read failed ({type(exc).__name__})"}
        evidence = fit({"note": "One session of MIA (SHADOW: MIA's ideas are not traded by the system) plus the "
                                "user's own trades from the Trade Tracker (advisory, read-only).",
                        "session": day, "ideas_by_status": status_counts, "ideas": [_slim_idea(i) for i in ideas[:15]],
                        "decisions": traded,
                        "no_trade_cycles": sum(1 for d in decisions if d.get("decision") == "NO_TRADE"),
                        "your_trades": personal})
        if lock.locked():
            return unavailable("busy with another AI request; try again in a moment")
        async with lock:
            try:
                out = await _answer(DEBRIEF_Q, evidence, "desk_debrief")
            except AiadUnavailable as exc:
                return unavailable(str(exc))
        body = finish(out.get("answer", ""), out, {"session": day})
        if body.get("available"):
            remember(key, body)
        return body

    return router
