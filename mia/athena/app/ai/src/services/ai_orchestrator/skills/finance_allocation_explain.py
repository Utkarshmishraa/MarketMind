from src.dto.finance_dto import AllocationRecommendationDTO
from src.services import ollama_client


def run(payload: dict) -> dict:
    recommendation = AllocationRecommendationDTO(**payload)
    result = recommendation.model_dump()

    # Generate plain-language explanation if not already present
    if not result.get("explanation"):
        result["explanation"] = ollama_client.explain_allocation(result)

    return result
