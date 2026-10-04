from src.dto.news_consolidated_dto import ConsolidatedNewsCardDTO
from src.services import ollama_client


def run(payload: dict) -> dict:
    card = ConsolidatedNewsCardDTO(**payload)
    result = card.model_dump()

    # Generate AI summary if not already present
    if not result.get("summary"):
        items = result.get("items", [])
        ticker = result.get("ticker", "")
        result["summary"] = ollama_client.summarise_news(items, ticker=ticker, task="news_consolidate")

    return result
