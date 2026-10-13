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

## D-005 live decision follow-up

The owner chose to remove regime dependence from live direction, forecast, and
risk decisions while retaining regime-stratified historical backtest evidence.
Accordingly, the Orchestrator no longer uses the regime label or classifier
confidence to select CE/PE direction, create or invalidate a forecast, set
data confidence, or block/warn a risk result. Indicator evidence (EMA,
Supertrend, RSI, breadth, VWAP and source usability) still drives those
decisions; the current regime remains descriptive context in the output. The
15-minute regime remains available as context, but is no longer an input to
direction scoring.

Historical regime cells and `eligible_regimes` in the backtest/certification
gate remain intact and descriptive, per the owner's scope choice. This change
does not pool historical results. The Athena calibration service already
resolves implicit runtime parameter selection to `GLOBAL`; regime-specific
profiles are therefore not auto-selected for live scoring. Explicit regime
selection remains available to calibration and profile inspection. Its
regression test (`test_runtime_params_ignore_market_regime_profile`) passed in
the 12-test calibration-service suite.

The focused regression checks compare direction, risk verdicts, forecast
creation, and watch persistence across regime labels/confidence. The original
implementation failed the first three checks; the regime-change persistence
case also directly covers the removed invalidation branch. The updated
focused suite passed **105 tests** across direction, forecasting, risk,
reliability, index VWAP, NIFTY context, and forecast restart behavior.

T-371 is ready for independent review. The broader D-005 decision record stays
open pending owner review of the agreed live-only scope. No broker call or live
service was changed.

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
