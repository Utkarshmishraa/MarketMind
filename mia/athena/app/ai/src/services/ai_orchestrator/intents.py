from typing import Literal

AIIntent = Literal[
    "news_consolidate",
    "news_deep_dive",
    "finance_allocation_explain",
    "finance_forecast_explain",
    "portfolio_analysis",
]

ALL_INTENTS = {
    "news_consolidate",
    "news_deep_dive",
    "finance_allocation_explain",
    "finance_forecast_explain",
    "portfolio_analysis",
}
