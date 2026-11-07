from typing import Literal

AIIntent = Literal[
    "finance_allocation_explain",
    "finance_forecast_explain",
    "portfolio_analysis",
]

ALL_INTENTS = {
    "finance_allocation_explain",
    "finance_forecast_explain",
    "portfolio_analysis",
}
