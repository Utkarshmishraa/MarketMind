# Committee Review 14 - Trading Logic, Risk and Numbers
**Scope**: commit d272289  **Date**: 2026-10-06  **Verdict**: APPROVED WITH NOTES

## Safety checklist - all pass
No order execution, no credentials, live data labelled MODELLED, Orchestrator boundary clean.

## Arithmetic
Weights: 25+20+20+10+15+5+5=100. 1R=equity*pct/100. Capital cap 4%=equity*0.04.
Break-even after costs=(1+c)/(1+rr). Wilson lower bound: standard formula verified.
Daily ceilings: 2500/1500=1.67 losses max, ceilings bind before the count of 5.
BS delta=N(d1), theta=annual/365. All correct.

## Findings

[MAJOR] picks.py:199-206 - Unknown components contribute 0 silently. When momentum
(weight 25) is unknown the score is deflated 25 pts with no indicator in the why
list. Failure: wrong pick at slot 1 on thin-data days. Fix: add score_is_partial
flag to public_row() and surface it in the board view.

[MAJOR] risk_budget.yaml:28 vs risk_budget.py:227 vs picks.py:257 - Wilson z
inconsistency. risk_budget.yaml uses z=1.645 (labelled one-sided 95%); picks.py and
baseline.py use z=1.96 (two-sided 95%). In the two-sided Wilson formula z=1.645 is
a 90% lower bound.
Calculation at p=0.60, n=30:
  z=1.645: p_lb=0.451, RR_required=1/0.451-1=1.217
  z=1.96:  p_lb=0.424, RR_required=1/0.424-1=1.359
A trade with rr=1.28 passes idea_sizing but is rejected at picks/baseline confidence.
idea_sizing is systematically more permissive. Fix: standardise on z=1.96 or document
the 90% intent and update the label.

[MINOR] option_guide.py:309 - _lots_fit uses math.floor(x + 1e-9). Can over-count by
1 lot at exact-integer boundaries. Output is INFORMATION ONLY. Fix: remove epsilon,
use strict floor.

[MINOR] picks.py:397-398 vs risk.yaml:6 - max_triggered_per_day (picks.yaml, 5) and
max_trades_per_day (risk.yaml, 5) are unlinked counters. Picks CAP_REACHED fires on
underlying breaks; risk gate fires on approved activations. Divergence: 6 breaks + 3
approvals => board shows extras as CAP_REACHED while gate permits 2 more entries.
Fix: note in the board rules block distinguishing evidence tracking from gate enforcement.

[MINOR] option_guide.py:432-433 - Debit spread appears when hold_trading_days > 0
with no DTE guard. A 1-DTE spread with a static two-IV model is unreliable. Fix: return
{available: False, reason: DTE_TOO_LOW} when dte_trading <= 1.

[MINOR] picks.py:463-490 - CAP_REACHED rows stay in phase=OPEN and display status
CAP_REACHED even after a stop fires. Evening reviewers see status=CAP_REACHED with a
STOP event in the log. Fix: record outcome.result=STOP/T1 for capped rows while keeping
status=CAP_REACHED.

[NOTE] regime_vocab.py - BREAKOUT*, BREAKDOWN*, HIGH/LOW_VOLATILITY, UNCERTAIN,
EVENT_RISK all map to UNMAPPED -> gate treats as UNAVAILABLE -> HOLD. Correct by design
but makes regime evidence unhelpful on the idea card for roughly half of live signals.

[NOTE] signal_engine/outcomes.py:38 - TARGETS_R=(1.0,1.5) in the shadow study vs
actual T1/T2/T3 price levels in picks.py. Two separate systems; hit rates diverge by
design. Add a note to OPERATIONS.md for evening reviewers.

[NOTE] alert_budget.py - 5 trades x ~5 lifecycle events = ~25 action alerts/day.
If flood_threshold <= 25 load detector fires on normal busy days. Document expected
daily load in alerts.yaml.

## OPERATIONS.md claims vs code - all consistent
Daily loss Rs 2,500, per-trade Rs 1,500, mode SHADOW, forwarding OFF, max_open_trades 1,
last_entry 14:45, max_trades 5 - all confirmed in risk.yaml.

## Tests
Not run (read-only pass). Recommend running test_ideas_engine, test_stock_risk,
test_staged_alerts, test_outcomes_scoreboard before merge.

*Reviewed by Claude Sonnet 4.6, read-only, committed HEAD d272289 only.*
