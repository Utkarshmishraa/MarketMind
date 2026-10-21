"""Strategy lab (cloud transformation, master prompt Parts 6-9): declared research strategies, causal evaluators over
closed bars, separate product policies (stock, CE/PE buying, option selling) and a research ledger that records every
candidate and every rejection.

Pure Python: no broker, no Orchestrator or the server import, no network. The signal engine calls ``evaluate_bar`` on each
closed 5-minute bar; delivery of a candidate is always observe-only until a strategy is APPROVED (none is).
"""
from strategy_lab.spec import STAGES, StrategySpec, load_specs
from strategy_lab.strategies import BarView, Decision, evaluate_bar

__all__ = ["STAGES", "StrategySpec", "load_specs", "BarView", "Decision", "evaluate_bar"]
