"""The server's one router aggregator (structure A3, 29 Oct 2026; was the tail of controllers/news_controller.py).
The order is the old one: the controller routers first, then the routes news_controller defines itself."""
from fastapi import APIRouter

from src.controllers.broker_controller import router as broker_router
from src.controllers.finance_controller import router as finance_router
from src.controllers.holdings_controller import router as holdings_router
from src.controllers.knowledge_controller import router as knowledge_router
from src.controllers.news_controller import router as news_router
from src.controllers.prices_controller import router as prices_router
from src.controllers.research_controller import router as research_router
from src.controllers.system_controller import router as system_router
from src.controllers.ticker_controller import router as ticker_router

router = APIRouter()
router.include_router(system_router)
router.include_router(knowledge_router)
router.include_router(ticker_router)
router.include_router(finance_router)
router.include_router(holdings_router)
router.include_router(broker_router)
router.include_router(prices_router)
router.include_router(research_router)
router.include_router(news_router)
