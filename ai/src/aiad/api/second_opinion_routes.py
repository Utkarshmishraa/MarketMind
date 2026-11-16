"""T-3651: the second opinion's service routes (intelligence/second_opinion.py). core ideas posts one sent alert's
known-before-T facts and gets the model's score back in milliseconds (no job queue, no language model); the weekly
retrain (core ideas/second_opinion_job.py, off-market only) posts the labelled fact log and the new versioned model
becomes active. No route here can reach an order, a gate or an idea's approval: the score is a badge beside an alert."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aiad.intelligence import alert_explainer, second_opinion as model

MAX_TRAIN_BYTES = 16 * 1024 * 1024   # the whole fact log of a few months (the app's 256 KB limit is for one request's facts)
MAX_SCORE_BYTES = 64 * 1024


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facts: dict[str, Any]


class ExplainRequest(BaseModel):
    """T-3656: one alert's entry-time FACTS body and the numeric score stored with it (the verdict the explainer explains)."""
    model_config = ConfigDict(extra="forbid")
    facts: dict[str, Any]
    score: dict[str, Any] | None = None


class TrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    examples: list[dict[str, Any]] = Field(max_length=200_000)
    off_market: bool = False


def _declared(request: Request) -> int:
    try:
        return int(request.headers.get("content-length", "0"))
    except ValueError:
        return 0


def register(app: FastAPI, *, client_guard: Callable[..., str], require_capability: Callable[[str, str], None],
             state_dir: Callable[[], Any] = model.state_dir,
             explain_fn: Callable[..., dict] = alert_explainer.explain) -> None:

    @app.post("/v1/second_opinion/score")
    def score(body: ScoreRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/second_opinion")
        if _declared(request) > MAX_SCORE_BYTES:
            raise HTTPException(status_code=413, detail="request too large")
        return model.score(body.facts, model.load(state_dir()))

    @app.post("/v1/second_opinion/explain")
    def explain(body: ExplainRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        """T-3656 card 1: the Round 3 explainer's words on the numeric verdict (AI, EXPERIMENTAL). The verdict is the
        numeric one, always; any failure answers status unavailable with the verdict kept."""
        require_capability(client, "market/second_opinion")
        if _declared(request) > MAX_SCORE_BYTES:
            raise HTTPException(status_code=413, detail="request too large")
        return explain_fn(body.facts, body.score)

    @app.get("/v1/second_opinion/model")
    def read_model(client: str = Depends(client_guard)) -> dict:
        require_capability(client, "market/second_opinion")
        return model.summary(model.load(state_dir()))

    @app.post("/v1/second_opinion/train")
    def train(body: TrainRequest, request: Request, client: str = Depends(client_guard)) -> dict:
        """Fit on the labelled fact log and make the new version active (a model that is not ready never replaces the
        active one). Off-market only: refused unless the caller states it (the caller checks shared.session)."""
        require_capability(client, "market/second_opinion")
        if _declared(request) > MAX_TRAIN_BYTES:
            raise HTTPException(status_code=413, detail="request too large")
        if not body.off_market:
            raise HTTPException(status_code=409, detail="the retrain is off-market only")
        fitted = model.train(body.examples)
        if fitted.get("ready"):
            model.save(fitted, state_dir())
        return {"activated": bool(fitted.get("ready")), **model.summary(fitted)}
