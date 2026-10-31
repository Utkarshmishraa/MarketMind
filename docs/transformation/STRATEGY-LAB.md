# Strategy lab (T-776): research strategies, product policies and the research ledger

Implements master prompt Parts 6-9 as a research layer. Nothing here is evidence of profitability, and nothing here can
create an approvable alert: every strategy is in stage SHADOW and delivered observe-only.

## Layout

| Piece | File | Role |
|---|---|---|
| Specs | `core/config/research_strategies.yaml`, `core/strategy_lab/spec.py` | Each strategy declares eligibility, horizon, required data and features, regime eligibility, setup, trigger, invalidation, exits, contract selection, risk, rejection and version. A missing field refuses the whole file. Lifecycle stage PROPOSED → IMPLEMENTED → TESTED → RESEARCH → SHADOW → APPROVED; APPROVED needs an owner approval reference and is the only stage that could ever leave observe mode. |
| Evaluators | `core/strategy_lab/strategies.py` | S01 opening-range breakout, S02 trend-pullback continuation, S03 volatility-compression breakout. Pure functions over today's **closed** 5-minute bars and indicator values as of that close (causal; a later bar never changes an earlier decision). |
| Product policies | `core/strategy_lab/products.py` | The same underlying signal is judged separately for STOCK, OPTION_BUYING (LONG → CE, SHORT → PE; contract chosen separately) and OPTION_SELLING (not enabled). |
| Ledger | `core/strategy_lab/ledger.py` | Table `research_ledger` in the signal engine's `engine.sqlite3`: every CANDIDATE and REJECTED decision with version, spec fingerprint, features, levels, product views and data quality; one row per strategy/symbol/direction/bar. |
| Engine hook | `core/signal_engine/research.py`, `service.py` `_on_5m` | Runs on every closed 5-minute bar, independently of the EMA44 family (`rules.enabled`). `GET :8005/research` returns the day's decisions. |
| Delivery | `signal_engine/gateway.py`, `orchestrator/signal_router.py`, `orchestrator/observed_signals.py` | The first CANDIDATE per strategy/symbol/direction/day goes to the Orchestrator's observed board labelled `RESEARCH · SHADOW · observe-only · not approvable`. Research families are observed even when `gateway.mode` is `submit`; the Orchestrator computes the contract it would pick (`would_be`) without creating an idea. |

## Not yet done (next steps)

- Replay and walk-forward evaluation of S01-S03 over stored minute history (underlying-level results reported
  separately from option-level results; option-level needs real option bars, which are partial).
- Outcome attachment to ledger rows (target-before-stop, time exit) and per-strategy statistics with uncertainty.
- Regime recording on each decision (the regime engine of Part 6.3).
- A Desk view of REJECTED decisions (today only through `GET :8005/research`).
- Evidence review of each strategy (primary sources and the repo's own backtests) before any stage beyond SHADOW.
