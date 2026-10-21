from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class CalculationContext:
    """Immutable inputs that make an analytics result reproducible."""

    input_snapshot_id: str
    as_of: datetime
    engine_version: str
    methodology_version: str
    configuration_hash: str = ""

    def __post_init__(self) -> None:
        if not self.input_snapshot_id.strip():
            raise ValueError("input_snapshot_id is required")
        if not self.engine_version.strip():
            raise ValueError("engine_version is required")
        if not self.methodology_version.strip():
            raise ValueError("methodology_version is required")


OutputT = TypeVar("OutputT", bound=BaseModel)
InputT = TypeVar("InputT")


class EngineResult(BaseModel, Generic[OutputT]):
    output: OutputT
    input_snapshot_id: str = Field(..., min_length=1)
    engine_name: str = Field(..., min_length=1)
    engine_version: str = Field(..., min_length=1)
    methodology_version: str = Field(..., min_length=1)
    output_hash: str = Field(..., min_length=64, max_length=64)
    latency_ms: float = Field(..., ge=0)

    @classmethod
    def from_output(
        cls,
        *,
        output: OutputT,
        context: CalculationContext,
        engine_name: str,
        latency_ms: float,
    ) -> "EngineResult[OutputT]":
        payload = json.dumps(
            output.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return cls(
            output=output,
            input_snapshot_id=context.input_snapshot_id,
            engine_name=engine_name,
            engine_version=context.engine_version,
            methodology_version=context.methodology_version,
            output_hash=hashlib.sha256(payload).hexdigest(),
            latency_ms=latency_ms,
        )


class AnalyticsEngine(Protocol[InputT, OutputT]):
    engine_name: str
    engine_version: str
    methodology_version: str

    def run(
        self,
        input_data: InputT,
        *,
        context: CalculationContext,
    ) -> EngineResult[OutputT]:
        ...
