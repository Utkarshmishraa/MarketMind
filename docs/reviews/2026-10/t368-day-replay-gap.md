# T-368 Day replay evidence gap

Checked 13 Oct 2026 against the current `develop` tree. This is a code-path review; no live service or database was queried.

## What is already captured

`DecisionEngine.create_decision()` writes the complete `analysis` object into the immutable `decision-evidence-v1` bundle. `pipeline.run_analysis()` includes the latest closed 300-bar 5m and 15m candle windows under `analysis.underlying_candles`, plus derived technical, regime, direction, forecast, risk, data-integrity, option-evidence and broader-context values. The outer bundle records decision time, provider observations/source state/conflicts, freshness and disagreement thresholds, `code_commit`, `config_id`, and the configuration version. The configuration registry retains the effective configuration files and non-secret behavior environment for each `config_id`.

So the old blanket description that live decisions have no recorded inputs is inaccurate for current records. Records from before those evidence fields were introduced may still be incomplete.

## Why Day replay still cannot reproduce decisions

`orchestrator.replay.replay_day()` accepts caller-supplied candles and a list of already-recorded decisions. It recomputes only indicator/regime diagnostics and matches decisions by timestamp; it does not run the live direction/forecast/risk pipeline or compare a replayed decision token with the recorded token. Its output correctly remains `trade_eligibility: UNVERIFIED`.

The replay endpoint now loads each matched decision's immutable evidence bundle and shows a compact reference beside the recorded decision: bundle ID, schema/methodology versions, code commit, config ID, and whether the bundle captured analysis. Missing bundles are named. The status is deliberately `BUNDLE_LINKED_NOT_REPLAYED`; this establishes traceability without implying that the replay executed the frozen inputs or historical code. Two regression tests cover available and missing bundles; the focused Day replay suite passes 6 tests.

The frozen analysis is not yet a complete deterministic input contract:

- Breadth is fetched from constituent quotes. The evidence keeps the derived breadth signal and summary metrics, not the constituent quotes and their observation timestamps needed to recompute them.
- Option evidence stores computed ATM metrics, not the exact source chain payload and all contract-facts inputs used to derive those metrics.
- The analysis path reads mutable `LevelTracker` state and Tracker's advisory daily state; the evidence stores resulting levels/risk findings but not all pre-evaluation state.
- A commit SHA and config snapshot identify code/config, but a replay runtime does not resolve and execute that historical code version. The `methodology_version` field is only a broad label (`pipeline-v1`), not a complete version of every decision dependency.
- Current Day replay uses a supplied historical candle series. The audit already found real-day candle differences versus the exact Kite bars consumed live, so caller-provided history cannot stand in for the captured decision-time windows.

These are different gaps from the already-fixed catalogue selection defect. Timestamped NFO and Total Market snapshots now prevent a replay from silently substituting a later catalogue, but historical catalogue coverage is not backfilled and decision evidence does not yet link every decision to the exact snapshot identity.

## Safe next implementation boundary

Keep Day replay explicitly diagnostic until the evidence contract is complete. A parity implementation should first version and freeze the exact raw decision inputs (including quote/candle timestamps, breadth inputs, option chain and contract facts, and stateful level/risk inputs), link catalogue snapshot identities, and provide an execution environment for the referenced rule version. Then add an offline replay that consumes only those immutable bundles and asserts token plus intermediate-output parity. Missing fields or unavailable historical code must produce an explicit `UNREPRODUCIBLE` result with named reasons; it must never fall back to current data or current rules.

Existing focused replay/backtest validation for T-368 is recorded in the board row: 160 passed, 2 dependency warnings. This review does not upgrade T-368 acceptance or its status.
