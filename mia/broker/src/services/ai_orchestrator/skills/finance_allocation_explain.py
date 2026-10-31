from src.dto.finance_dto import AllocationRecommendationDTO
from src.services import ai_gateway


def run(payload: dict) -> dict:
    recommendation = AllocationRecommendationDTO(**payload)
    result = recommendation.model_dump()

    # Generate plain-language explanation if not already present
    if not result.get("explanation"):
        result["explanation"] = ai_gateway.explain_allocation(result)

    return result
