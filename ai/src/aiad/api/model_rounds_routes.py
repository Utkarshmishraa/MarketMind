"""The AI page's training rounds route (T-3650): GET /v1/model/rounds reads the host's round results folder (read-only,
``AIAD_MODEL_EVAL_DIR``) through ``aiad.intelligence.model_rounds``. Read-only; no route here trains, loads or serves a model."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import Depends, FastAPI

from aiad.intelligence import model_rounds


def register(app: FastAPI, *, client_guard: Callable[..., str], folder: Callable[[], Path | None] = model_rounds.eval_dir) -> None:
    @app.get("/v1/model/rounds")
    def rounds(client: str = Depends(client_guard)) -> dict:
        """Every round's data, settings, time, scorecard per setup with intervals, hallucinations, and the trend."""
        return model_rounds.view(folder())
