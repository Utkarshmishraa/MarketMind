"""Orchestrator's on-demand AI text (idea-review narratives, decision explanations) via AIAD.

The Orchestrator never talks to a model runtime: it asks AIAD for a capability and gets validated,
advisory text back (AIAD refuses trade instructions). Unavailable AIAD raises AiadUnavailable with a
short reason; deterministic Orchestrator output never depends on it.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time
from typing import Any
from uuid import uuid4

import httpx

import ai_state


class AiadUnavailable(RuntimeError):
    pass


def _token() -> str:
    """The AIAD client token (shared.contracts.aiad_client: the one reader)."""
    from shared.contracts.aiad_client import client_token
    return client_token()


def _cfg() -> tuple[str, str]:
    return (os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), _token())


# T-2451, one timeout chain: the time budget of each kind of answer, in this one place. AIAD receives it
# (`constraints.budget_seconds`) and fits its whole run (queue wait and every attempt) inside it, answering "timed out"
# at worst; the HTTP deadline here adds only NETWORK_MARGIN_S, so an answer AIAD finishes is never thrown away.
GENERATE_BUDGET_S = 90
EXPLAIN_BUDGET_S = 110
ANSWER_BUDGET_S = 150
NETWORK_MARGIN_S = 15


# T-3040 (live 5 Nov: Ollama stopped all session, 2,157 AI requests in the day against about 500, nearly all failing at
# once): a failed answer takes no time, so every open Desk re-asked its whole queue of six rows every two minutes. Once
# an answer says the model runtime is down no further request is sent; the model's own read (GET /v1/model: read-only,
# no request record, no model run) is looked at every OFF_RECHECK_S and the first answer there ends the off state. This
# follows what the runtime answers, not the time of day: Ollama can run outside the session and stop inside it.
OFF_RECHECK_S = 30.0
OFF_PROBE_TIMEOUT_S = 3.0
_off_lock = threading.Lock()
_off_checked_at: float | None = None   # when the runtime was last found down (monotonic); None: not known to be off


def note_runtime(result: dict[str, Any]) -> None:
    """Every AIAD answer says whether its model runtime answered (T-2883 data_quality.runtime)."""
    global _off_checked_at
    with _off_lock:
        _off_checked_at = time.monotonic() if ai_state.runtime_down(result) else None


def _runtime_answers() -> bool:
    """False only for a clear "Ollama does not answer" or no AI service at all; anything else is for a real call to say."""
    base, token = _cfg()
    try:
        r = httpx.get(f"{base}/v1/model", headers={"Authorization": f"Bearer {token}"}, timeout=OFF_PROBE_TIMEOUT_S)
    except httpx.HTTPError:
        return False
    return not (r.status_code == 200 and (r.json() or {}).get("state") == "unavailable")


def runtime_off() -> bool:
    """True while the model runtime is known to be down, so no AI request is sent. Answers at once unless a recheck is
    due, and that one read is bounded by OFF_PROBE_TIMEOUT_S: call it off the event loop."""
    global _off_checked_at
    with _off_lock:
        checked = _off_checked_at
        if checked is None:
            return False
        if time.monotonic() - checked < OFF_RECHECK_S:
            return True
        _off_checked_at = time.monotonic()   # one recheck per window, also when several readers arrive together
    if not _runtime_answers():
        return True
    with _off_lock:
        _off_checked_at = None
    return False


async def _analyze(body: dict[str, Any], budget: int = GENERATE_BUDGET_S) -> dict[str, Any]:
    base, token = _cfg()
    if not token:
        raise AiadUnavailable("AI service not configured (AIAD_CLIENT_TOKEN)")
    from ideas import ai_demand

    # T-3495: the AI is used now: the host watchdog starts ai and Ollama when they rest, and keeps them while used
    await asyncio.to_thread(ai_demand.note)
    if await asyncio.to_thread(runtime_off):
        raise AiadUnavailable(ai_state.AI_OFF_TEXT)
    from ideas.loopback_url import service_client, within

    body = {**body, "constraints": {**(body.get("constraints") or {}), "budget_seconds": budget}}
    headers = {"Authorization": f"Bearer {token}"}

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(budget + NETWORK_MARGIN_S) as client:
            r = await client.post(f"{base}/v1/intelligence/analyze", params={"wait": budget}, json=body,
                                  headers=headers)
            if r.status_code == 202:   # an AIAD without the budget rule: stop the job nobody will collect
                job_id = (r.json() or {}).get("job_id")
                if job_id:
                    await client.delete(f"{base}/v1/intelligence/jobs/{job_id}", headers=headers)
            return r
    try:
        r = await within(call(), budget + NETWORK_MARGIN_S)
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        raise AiadUnavailable(ai_state.unreachable_reason(exc)) from exc   # T-1195: a stopped AI is "off", not an error
    if r.status_code == 202:
        raise AiadUnavailable(f"AI service timed out: no answer within {budget} s; the request was stopped")
    if r.status_code != 200:
        raise AiadUnavailable(f"AI service HTTP {r.status_code}")
    job = r.json()
    if job.get("status") in ("timed_out", "expired", "cancelled", "error"):
        raise AiadUnavailable(f"AI service timed out: no answer within {budget} s" if job.get("status") in ("timed_out", "expired")
                              else f"AI service {job.get('status')}: {str(job.get('error') or '')[:160]}")
    result = job.get("result") or {}
    note_runtime(result)
    if result.get("status") != "ok":
        if ai_state.runtime_down(result):   # T-2883: Ollama stopped is "AI is off: start it on System" (ai_off)
            raise AiadUnavailable(ai_state.AI_OFF_TEXT)
        raise AiadUnavailable("; ".join(result.get("warnings") or [])[:200] or f"AI service status {result.get('status')}")
    return result


def _model(result: dict[str, Any]) -> str | None:
    models = [p.get("model_id") for p in result.get("model_path") or [] if p.get("model_id")]
    return models[-1] if models else None


def provider(result: dict[str, Any]) -> dict[str, Any]:
    """Who actually answered (review S8): the last model AIAD ran and where it ran (`local` = this machine's model,
    `cloud` = a Claude/Codex CLI on a machine that opted in via AIAD_ANALYSIS_PROVIDERS). Never hard-coded."""
    path = [p for p in result.get("model_path") or [] if isinstance(p, dict) and p.get("model_id")]
    last = path[-1] if path else {}
    location = last.get("location") if last.get("location") in ("local", "cloud") else "unknown"
    model = last.get("model_id")
    where = {"local": "local model", "cloud": "cloud CLI (opted in on this machine)"}.get(location, "location unknown")
    return {"model": model, "location": location,
            "label": f"{model or 'unknown model'} ({where})"}


async def generate(prompt: str, purpose: str, max_tokens: int = 600) -> tuple[str, str | None]:
    result = await _analyze({"request_id": f"orch-{purpose}-{uuid4().hex[:12]}", "domain": "text", "task": "generate",
                             "context": {"purpose": purpose, "prompt": prompt[:12000], "max_tokens": max_tokens},
                             "constraints": {"priority": "normal"}})
    return (result.get("result") or {}).get("text") or "", _model(result)


async def explain_decision(decision: dict[str, Any]) -> dict[str, Any]:
    from ideas.aiad_validation import build_request

    result = await _analyze(build_request(decision), budget=EXPLAIN_BUDGET_S)
    return {"analysis": result.get("result"), "model": _model(result), "provider": provider(result),
            "data_quality": result.get("data_quality"),
            "warnings": result.get("warnings") or [], "disclaimer": result.get("disclaimer")}


async def answer(question: str, evidence: dict[str, Any], purpose: str = "dashboard") -> dict[str, Any]:
    """T-178: AIAD's grounded Q&A (`market/answer_question`): the answer may use only the evidence sent, every
    figure is checked against it and trade instructions are refused. Advisory; Orchestrator output never depends on it."""
    result = await _analyze({"request_id": f"orch-ask-{purpose}-{uuid4().hex[:12]}", "domain": "market",
                             "task": "answer_question", "context": {"question": question[:500], "evidence": evidence},
                             "constraints": {"priority": "normal"}}, budget=ANSWER_BUDGET_S)
    return {"answer": (result.get("result") or {}).get("text") or "", "model": _model(result),
            "provider": provider(result),
            "checks": (result.get("validation") or {}).get("checks") or [], "warnings": result.get("warnings") or [],
            "seconds": (result.get("usage") or {}).get("seconds"), "disclaimer": result.get("disclaimer"),
            # T-2143: the knowledge-library documents AIAD sent with the question (title, date, source) and why not
            "sources": [s for s in result.get("sources") or [] if isinstance(s, dict)][:5],
            "retrieval": result.get("retrieval") if isinstance(result.get("retrieval"), dict) else None}
