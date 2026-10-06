# Forensic audit 6 Oct 2026: index (revisit from here)

Start with **FINAL-VERDICT.md** (verdict PREVIEW ONLY, 12 foundational defects, trust levels per component, remediation plan P0/P1/P2, meta-audit).
Then **MASTER-LEDGER.md** (every finding, deduplicated, with second-pass status), **DECISION-LEDGER.md** (D-001..D-010: your answers and the lead's technical decisions), **INVALIDATION-MAP.md** (which published results are affected by each foundational defect), **RULES-VERIFICATION.md** (66 market-rule rows with NSE/SEBI/Zerodha sources).

| Area | Report |
|---|---|
| Quant strategy | W1-A-quant-strategy.md |
| Options / derivatives | W1-B-derivatives.md |
| Indicators (oracle-certified) | W1-C-indicators.md |
| OI / microstructure | W1-D-oi-microstructure.md |
| Market data | W1-E-market-data.md |
| Temporal integrity | W1-F-temporal.md |
| Architecture + maps | W1-L-architecture.md, MAP-architecture.md, MAP-decision-lineage.md, MAP-llm-touchpoints.md |
| AI / LLM control | W1-O-ai-control.md |
| Regime | W2-G-regime.md |
| Signal pathways | W2-H-signal-forensics.md |
| Risk gates | W2-I-risk-gates.md |
| Reliability | W2-M-reliability.md |
| Test suite (mutation test) | W2-N-test-suite.md |
| Observability | W2-P-observability.md |
| Backtest forensics | W3-J-backtest-forensics.md |
| Historical replay | W3-K-replay.md |
| Red team | W3-Q-red-team.md |
| Security | W3-R-security.md |
| Human factors | W3-S-human-factors.md |
| Market expert decisions | W4-EXPERT-decisions.md |
| Analytics data sources / design | W5-analytics-data-sources.md, docs/designs/T-353-personal-analytics.md |
| Cross-examination (independent) | X-quant-crossexam.md, X-risk-crossexam.md, X-data-temporal-crossexam.md, X-derivatives-crossexam.md, X-redteam2-crossexam.md |
| Dashboard / remediation rules | MASTER-DASHBOARD.md, REMEDIATION-RULES.md |

Throwaway oracles and reproductions live in tools/<agent>/ (large raw outputs are gitignored). Tickets: docs/BOARD.md R-103, R-104, T-360..T-377.
