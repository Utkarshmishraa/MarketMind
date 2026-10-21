from src.services.ai_orchestrator.intents import AIIntent
from src.services.ai_orchestrator.skills import (
    finance_allocation_explain,
    finance_forecast_explain,
    news_consolidate,
    news_deep_dive,
    portfolio_analysis,
)


CAPABILITY_REGISTRY = {
    "news_consolidate": news_consolidate.run,
    "news_deep_dive": news_deep_dive.run,
    "finance_allocation_explain": finance_allocation_explain.run,
    "finance_forecast_explain": finance_forecast_explain.run,
    "portfolio_analysis": portfolio_analysis.run,
}


def dispatch(intent: AIIntent, payload: dict) -> dict:
    handler = CAPABILITY_REGISTRY.get(intent)
    if handler is None:
        raise ValueError(f"Unsupported AI intent: {intent}")
    return handler(payload)


def available_intents() -> tuple[str, ...]:
    return tuple(CAPABILITY_REGISTRY.keys())