from src.dto.finance_dto import ForecastDTO
from src.services import ollama_client


def run(payload: dict) -> dict:
    forecast = ForecastDTO(**payload)
    result = forecast.model_dump()

    existing = result.get("explanation") or ""
    # Regenerate when explanation is absent, empty, or caller explicitly requests refresh.
    if not existing.strip() or payload.get("forceRefresh"):
        result["explanation"] = ollama_client.explain_forecast(result)

    return result
