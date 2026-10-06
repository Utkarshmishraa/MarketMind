# MarketMinds audit: master dashboard (live; updated by the lead)

Started 6 Oct 2026 ~16:00 IST. Rules: AUDIT-RULES.md. Verdict scale: NOT VALIDATABLE / RESEARCH ONLY / PREVIEW ONLY / SHADOW MODE READY / SUPERVISED DECISION-SUPPORT READY / CONTROLLED PRODUCTION DECISION-SUPPORT READY.

| Wave | Agent | Domain | Report | Status | BLOCKER | CRITICAL | HIGH |
|---|---|---|---|---|---|---|---|
| 1 | A | Quantitative strategy (opus) | W1-A-quant-strategy.md | DONE (2 FOUNDATIONAL: A-001, A-014) | 0 | 2 | 10 HIGH, 9 MEDIUM |
| 1 | B | NIFTY options / derivatives (opus) | W1-B-derivatives.md | DONE | 0 | 0 | 1 HIGH, 4 MEDIUM |
| 1 | C | Indicator certification | W1-C-indicators.md | DONE (1 FOUNDATIONAL: C-001) | 0 | 0 | 3 HIGH, 4 MEDIUM |
| 1 | D | OI / microstructure | W1-D-oi-microstructure.md | DONE | 0 | 0 | 3 HIGH, 8 MEDIUM |
| 1 | E | Market data forensics | W1-E-market-data.md | DONE (1 FOUNDATIONAL CRITICAL: E-001) | 0 | 1 | 6 HIGH, 7 MEDIUM |
| 1 | F | Temporal integrity (opus) | W1-F-temporal.md | DONE (3 FOUNDATIONAL: F-013, F-002, F-004) | 0 | 0 | 5 HIGH, 5 MEDIUM |
| 1 | L | Architecture + MAP-*.md | W1-L-architecture.md | DONE | 0 | 0 | 3 HIGH, 9 MEDIUM |
| 1 | O | AI / LLM control | W1-O-ai-control.md | DONE (verdict: no LLM output reaches trading state) | 0 | 0 | 0 (3 MEDIUM, 5 LOW) |
| 2 | G | Regime | W2-G-regime.md | DONE | 0 | 0 | 5 HIGH, 4 MEDIUM |
| 2 | H | Signal-engine forensics (opus) | W2-H-signal-forensics.md | DONE (F-002 independently VERIFIED) | 1 candidate | 0 | 6 HIGH, 4 MEDIUM |
| 2 | I | Risk gates (opus) | W2-I-risk-gates.md | DONE | 0 | 0 | 2 HIGH, 4 MEDIUM |
| 2 | M | Reliability | W2-M-reliability.md | DONE | 0 | 0 | 3 HIGH, 5 MEDIUM |
| 2 | N | Test suite (mutation evaluation) | W2-N-test-suite.md | DONE | 0 | 0 | 4 HIGH |
| 2 | P | Observability / explainability | W2-P-observability.md | DONE | 0 | 0 | 2 HIGH, 7 MEDIUM |
| 3 (started early) | J Backtest forensics (second-pass of A-011/A-006) | W3-J-backtest-forensics.md | RUNNING | | | |
| 3 | K Replay, K Replay, Q Red team, R Security, S Human factors | after data/temporal findings | | QUEUED | | | |

Dependency rule: any [FOUNDATIONAL] finding from E or F is propagated by the lead to C, H, I, J, K and recorded in INVALIDATION-MAP.md.
