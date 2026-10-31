from __future__ import annotations

from typing import Any

from .contracts import AnalyticsEngine


class EngineRegistry:
    """Explicit registry preventing accidental engine replacement."""

    def __init__(self) -> None:
        self._engines: dict[str, AnalyticsEngine[Any, Any]] = {}

    def register(self, engine: AnalyticsEngine[Any, Any]) -> None:
        if engine.engine_name in self._engines:
            raise ValueError(f"engine already registered: {engine.engine_name}")
        self._engines[engine.engine_name] = engine

    def get(self, engine_name: str) -> AnalyticsEngine[Any, Any]:
        try:
            return self._engines[engine_name]
        except KeyError as exc:
            raise KeyError(f"engine not registered: {engine_name}") from exc

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._engines))
