"""Orchestrator's on-demand AI text (idea-review narratives, decision explanations) via AIAD.

The Orchestrator never talks to a model runtime: it asks AIAD for a capability and gets validated,
advisory text back (AIAD refuses trade instructions). Unavailable AIAD raises AiadUnavailable with a
short reason; deterministic Orchestrator output never depends on it.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any
from uuid import uuid4

import httpx

import ai_state


class AiadUnavailable(RuntimeError):
    pass


def _token(file_env: str = "AIAD_CLIENT_TOKEN_FILE") -> str:
    """The AIAD client token: AIAD_CLIENT_TOKEN, else the file named by ``file_env`` (T-795: Docker mounts a
    machine-only file read-only, so the token is never in the image, the compose file or `docker inspect`). T-1206: the
    jobs loop names its file SCHEDULER_AIAD_TOKEN_FILE, so the idea validation in jobs stays off (T-1540)."""
    token = os.getenv("AIAD_CLIENT_TOKEN", "").strip()
    path = os.getenv(file_env, "").strip()
    if token or not path:
        return token
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _cfg() -> tuple[str, str]:
    return (os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), _token())


async def _analyze(body: dict[str, Any], wait: int = 90) -> dict[str, Any]:
    base, token = _cfg()
    if not token:
        raise AiadUnavailable("AIAD not configured (AIAD_CLIENT_TOKEN)")
    from orchestrator.loopback_url import service_client, within

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(wait + 15) as client:
            return await client.post(f"{base}/v1/intelligence/analyze", params={"wait": wait}, json=body,
                                     headers={"Authorization": f"Bearer {token}"})
    try:
        r = await within(call(), wait + 15)
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        raise AiadUnavailable(ai_state.unreachable_reason(exc)) from exc   # T-1195: a stopped AI is "off", not an error
    if r.status_code == 202:
        raise AiadUnavailable("AIAD still working (timeout); try again shortly")
    if r.status_code != 200:
        raise AiadUnavailable(f"AIAD HTTP {r.status_code}")
    result = r.json().get("result") or {}
    if result.get("status") != "ok":
        raise AiadUnavailable("; ".join(result.get("warnings") or [])[:200] or f"AIAD status {result.get('status')}")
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
            "label": f"{model or 'unknown model'} via AIAD ({where})"}


async def generate(prompt: str, purpose: str, max_tokens: int = 600) -> tuple[str, str | None]:
    result = await _analyze({"request_id": f"orch-{purpose}-{uuid4().hex[:12]}", "domain": "text", "task": "generate",
                             "context": {"purpose": purpose, "prompt": prompt[:12000], "max_tokens": max_tokens},
                             "constraints": {"priority": "normal"}})
    return (result.get("result") or {}).get("text") or "", _model(result)


async def explain_decision(decision: dict[str, Any]) -> dict[str, Any]:
    from orchestrator.aiad_validation import build_request

    result = await _analyze(build_request(decision), wait=110)
    return {"analysis": result.get("result"), "model": _model(result), "provider": provider(result),
            "data_quality": result.get("data_quality"),
            "warnings": result.get("warnings") or [], "disclaimer": result.get("disclaimer")}


async def answer(question: str, evidence: dict[str, Any], purpose: str = "dashboard") -> dict[str, Any]:
    """T-178: AIAD's grounded Q&A (`market/answer_question`): the answer may use only the evidence sent, every
    figure is checked against it and trade instructions are refused. Advisory; Orchestrator output never depends on it."""
    result = await _analyze({"request_id": f"orch-ask-{purpose}-{uuid4().hex[:12]}", "domain": "market",
                             "task": "answer_question", "context": {"question": question[:500], "evidence": evidence},
                             "constraints": {"priority": "normal"}}, wait=150)
    return {"answer": (result.get("result") or {}).get("text") or "", "model": _model(result),
            "provider": provider(result),
            "checks": (result.get("validation") or {}).get("checks") or [], "warnings": result.get("warnings") or [],
            "seconds": (result.get("usage") or {}).get("seconds"), "disclaimer": result.get("disclaimer")}
