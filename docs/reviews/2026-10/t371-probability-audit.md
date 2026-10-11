# T-371: Athena probability and sizing audit, 11 Oct 2026

## Findings and repair

The old `recommendation_service` fabricated strategy defaults and Kelly output
were already removed. Missing rows produce `NO_DATA`; measured rows are labelled
`IN_SAMPLE_BACKTEST_UNVALIDATED`. Its caller explicitly passes a sizing score of
1.0, so this repair does not change that caller's fixed-risk quantity.

Two residual paths violated D-008:

- `position_intelligence._technical_checks` replaced missing **and zero** win
  rates with 50%, then weighted strategy votes with the resulting number. Even
  unvalidated in-sample rates changed the reading. Null or malformed backtest
  metadata could also raise. Consensus now counts only the latest BUY/SELL
  signals, ignores backtest statistics entirely, and calls the output signal
  counts, not a probability. HOLD/unknown signals are not directional votes.
- `position_sizing.calculate_position_size` still multiplied the supplied risk
  budget by a clamped alert score. Its compatibility argument remains accepted
  but is ignored. Quantity comes from the explicit risk fraction and stop
  distance. The separate capital-constrained whole-share helper is unchanged.

## Remaining uses inspected

| Service | Use and disposition |
|---|---|
| recommendation_service | Measured DB statistics only; no default probability or Kelly; existing no-invented-stats tests retained |
| position_intelligence | Invented 50% and win-rate weighting removed; market regime already excluded from health score (`market = None`) |
| position_sizing | Confidence scaling removed; stale Kelly description corrected; no Kelly implementation remains |
| backtest_service | Calculates win frequency from recorded outcomes; zero-trade summary is not a sizing probability |
| holding_analysis_service | Descriptive closed-trade counts and expectancy from recorded outcomes |
| decision_evidence_service | Descriptive closed-trade win frequency; not a strategy prior |
| signal_feedback_service | Persists measured outcomes and strategy statistics |
| signal_calibration_service | Offline fold statistics and measured feedback bonus; no fabricated strategy row. Regime-conditioned calibration still needs the broader D-005 review |
| ticker_intelligence_service | Configured 0.5 minimum win-rate gate is a threshold, not an invented measured rate; validation/promotion standards remain T-297 |
| grounded_research | States that decision counts cannot establish win rate or financial accuracy |

This is the probability/sizing slice, not completion of every D-005 regime path
in Athena or Orchestrator. Existing market context remains available; no
Orchestrator gate, approval threshold, promotion, broker call or production
service was changed. T-371 remains open for that broader scope.

## Evidence

`test_t371_no_probability_defaults.py` exercises signal-count independence from
zero/high/missing win rates, null/malformed metadata, non-directional signals,
score-independent risk quantities, stop distances and explicit budgets.
Before changes: **10 failed, 1 passed**. After changes: **26 passed** across the
new regression plus recommendation, readiness, evidence and technical sizing
suites. Exact-commit validation is recorded in the durable release report.

Review checks: no broker mutation, credentials, network calls, cross-service
imports or new logging in the diff. Fixtures only; no live trading validation is
claimed. Independent owner review remains in the next consolidated PR.
