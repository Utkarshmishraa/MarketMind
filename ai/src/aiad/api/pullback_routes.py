"""The pullback read's service routes (intelligence/pullback.py): the host posts facts, the read runs as one job and is
stored when it ends, the host reads it back by position. Same client guard, capability and job queue as every analysis.
Never blocks the caller: POST answers at once, with the verdict (T-3623: numeric model or base rate, never the language
model) and the records; the AI's explanation follows. No route here can reach an order, a gate or an idea's approval."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aiad.intelligence import pullback, pullback_eval, pullback_model, pullback_prompts, pullback_store as store
from aiad.intelligence.contracts import IntelligenceRequest, IntelligenceResult
from aiad.intelligence.safety import ContextRejected, check_context

LATE = f"{pullback.AI_NOT_AVAILABLE}: no answer inside the time limit"


class ReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    read_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    position_id: str = Field(min_length=1, max_length=120)
    tradingsymbol: str | None = Field(default=None, max_length=60)
    underlying: str | None = Field(default=None, max_length=40)
    timeframe: str = Field(pattern="^(5m|15m)$")
    candle_at: str = Field(min_length=10, max_length=40)
    trigger_at: str = Field(min_length=10, max_length=40)
    limit_seconds: float = Field(gt=0, le=300)
    context: pullback.PullbackContext
    scoring: dict[str, Any] = Field(default_factory=dict)   # what the scoring job needs; stored, never sent to a model


class Outcome(BaseModel):
    model_config = ConfigDict(extra="forbid")
    read_id: str = Field(min_length=8, max_length=64)
    outcome: dict[str, Any]


class OutcomesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcomes: list[Outcome] = Field(max_length=1000)


class EvalRequest(BaseModel):
    """T-3623: the nightly test-set run. The caller (core jobs.pullback_prompt_eval) asked shared.session first and states it."""
    model_config = ConfigDict(extra="forbid")
    off_market: bool
    split: str = Field(default="validation", pattern="^validation$")   # promotion never reads held_back
    limit: int | None = Field(default=None, ge=1, le=500)


def _now() -> datetime:
    return datetime.now(UTC)


def lines(rec: dict[str, Any]) -> dict[str, str]:
    """The record lines every answer carries: the AI's, the verdict's and the hallucination count."""
    return {"record_line": store.record_line(rec), "verdict_record_line": store.verdict_record_line(rec),
            "hallucination_line": store.hallucination_line(rec)}


def _view(row: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    facts = row.get("facts") or {}
    model_read = facts.get("model_read")
    return {**row, "label": "AI", **lines(rec), "record_line": store.record_line(rec, row.get("provider")),
            **({"verdict": facts["verdict"]} if facts.get("verdict") else {}),
            **({"model_read": model_read, "model_record_line": store.model_record_line(rec)} if model_read else {})}


def register(app: FastAPI, *, client_guard: Callable[..., str], require_capability: Callable[[str, str], None],
             open_db: Callable[[], Any], submit_job: Callable[..., str], eval_runner: Callable[..., Any] | None = None) -> None:
    """Mount the routes. ``submit_job`` is the app's one job path; ``on_result`` stores the run when it ends. ``eval_runner``:
    the read path the test-set run uses (run_intelligence when None)."""

    @app.post("/v1/pullback/reads", status_code=202)
    def create_read(body: ReadRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        try:
            check_context({"context": body.context.model_dump(mode="json"), "scoring": body.scoring})
        except ContextRejected as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        context = body.context if body.context.underlying else body.context.model_copy(update={"underlying": body.underlying})
        model_facts = context.model_facts
        model_read = pullback_model.read(model_facts.model_dump() if model_facts else None)   # numbers at once, beside the AI read
        verdict = pullback.verdict_of(context)   # T-3623: the read's verdict, by numbers, before any AI word
        conn = open_db()
        try:
            created = store.create(conn, body.read_id, {
                "position_id": body.position_id, "tradingsymbol": body.tradingsymbol, "underlying": body.underlying,
                "timeframe": body.timeframe, "candle_at": body.candle_at, "trigger_at": body.trigger_at,
                "facts": {**body.context.facts, **({"scoring": body.scoring} if body.scoring else {}),
                          **({"model_read": model_read} if model_read else {}), "verdict": verdict},
                "limit_seconds": body.limit_seconds}, _now())
            rec = store.record(conn)
        finally:
            conn.close()
        extra = {"verdict": verdict, **lines(rec),
                 **({"model_read": model_read, "model_record_line": store.model_record_line(rec)} if model_read else {})}
        if not created:
            return {"read_id": body.read_id, "state": "EXISTS", **extra}

        def on_result(conn, result: dict[str, Any]) -> None:
            store.finish(conn, body.read_id,
                         pullback.outcome_of(IntelligenceResult.model_validate(result), context), _now())

        job = IntelligenceRequest(domain=pullback.DOMAIN, task=pullback.TASK, context=context.model_dump(mode="json"),
                                  constraints={"budget_seconds": body.limit_seconds, "priority": "high"})
        try:
            submit_job(job, client, on_result=on_result)
        except HTTPException:
            conn = open_db()
            try:
                store.finish(conn, body.read_id, {"state": "NOT_AVAILABLE", "reason": pullback.AI_NOT_AVAILABLE}, _now())
            finally:
                conn.close()
            raise
        return {"read_id": body.read_id, "state": store.PENDING, "limit_seconds": body.limit_seconds, **extra}

    @app.get("/v1/pullback/reads")
    def list_reads(position_id: str, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        conn = open_db()
        try:
            rows = store.reads_for(conn, position_id, _now(), LATE)
            rec = store.record(conn)
        finally:
            conn.close()
        return {"reads": [_view(r, rec) for r in rows], **lines(rec)}

    @app.get("/v1/pullback/record")
    def read_record(client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        conn = open_db()
        try:
            rec = store.record(conn)
        finally:
            conn.close()
        return {**rec, **lines(rec)}

    @app.get("/v1/pullback/due")
    def due_reads(before: str, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        try:
            when = datetime.fromisoformat(before)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="before must be an ISO time") from exc
        if when.tzinfo is None:
            raise HTTPException(status_code=422, detail="before needs its offset")
        conn = open_db()
        try:
            return {"reads": store.due(conn, when)}
        finally:
            conn.close()

    @app.post("/v1/pullback/outcomes")
    def save_outcomes(body: OutcomesRequest, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        conn = open_db()
        try:
            saved = sum(store.set_outcome(conn, o.read_id, o.outcome, _now()) for o in body.outcomes)
        finally:
            conn.close()
        return {"saved": saved}

    @app.post("/v1/pullback/eval")
    def run_eval(body: EvalRequest, client: str = Depends(client_guard)) -> dict:
        """Score every prompt version on the fixed test set and promote one only when it beats the version in use. Off-market
        only: refused unless the caller states it, since it runs the local model the live reads use."""
        require_capability(client, "market/pullback_read")
        if not body.off_market:
            raise HTTPException(status_code=409, detail="the test-set run is off-market only")
        if eval_runner is None:
            from aiad.intelligence.runner import run_intelligence as runner
        else:
            runner = eval_runner
        conn = open_db()
        try:
            out = pullback_eval.nightly(conn, run=runner, now=_now(), split=body.split, limit=body.limit)
        finally:
            conn.close()
        return {"label": "AI", **out}

    @app.get("/v1/pullback/prompts")
    def prompt_versions(client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/pullback_read")
        conn = open_db()
        try:
            return {"in_use": pullback_prompts.current(conn), "versions": pullback_prompts.latest(conn)}
        finally:
            conn.close()
