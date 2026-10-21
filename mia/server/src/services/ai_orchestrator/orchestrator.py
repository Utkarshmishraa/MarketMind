from src.services.ai_orchestrator.intents import ALL_INTENTS, AIIntent
from src.services.ai_orchestrator.registry import available_intents, dispatch


class AIOrchestrator:
    @staticmethod
    def handle(intent: AIIntent, payload: dict) -> dict:
        if intent not in ALL_INTENTS:
            raise ValueError(f"Unsupported AI intent: {intent}")
        return dispatch(intent, payload)

    @staticmethod
    def capabilities() -> tuple[str, ...]:
        return available_intents()
