from src.dto.news_consolidated_dto import StockDeepDiveDTO
from src.services import ai_gateway


def run(payload: dict) -> dict:
    deep_dive = StockDeepDiveDTO(**payload)
    result = deep_dive.model_dump()

    # Generate deep-dive AI commentary if not already present
    if not result.get("aiSummary"):
        ticker = result.get("ticker", "")
        items = result.get("items", [])
        result["aiSummary"] = ai_gateway.summarise_news(items, ticker=ticker, task="news_deep_dive")

    return result
