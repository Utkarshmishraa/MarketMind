from __future__ import annotations

from typing import Any

from core.contracts.athena_module import AthenaModule


class KnowledgeModule(AthenaModule):
    name = "knowledge"

    async def initialize(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    def routes(self) -> list[Any]:
        return []

    def jobs(self) -> list[Any]:
        return []

    def events(self) -> list[str]:
        return ["MarketIngested", "RecommendationPublished"]

    def permissions(self) -> list[str]:
        return ["read:market", "read:recommendations"]

    def configuration(self) -> dict[str, Any]:
        return {"enabled": True}

    def healthcheck(self) -> dict[str, Any]:
        return {"module": self.name, "status": "ok"}

    def dashboard(self) -> dict[str, Any]:
        return {"title": "Knowledge", "status": "ready"}

    def tools(self) -> list[str]:
        return ["market_news", "knowledge_search"]
