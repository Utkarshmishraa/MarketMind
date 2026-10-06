# MarketMinds forensic audit: final verdict (lead, 6 Oct 2026)

Question: DOES THIS SYSTEM DESERVE TRUST? Evidence wins. 20 specialist agents + 5 independent cross-examiners (reports in this folder). Basis: committed state c2a4309 (plus the working-tree UI changes where stated). Everything about the live 5070 Ti machine is UNVERIFIED (not reachable): all measured evidence comes from the dev machine, its stores and the cached 66-session history.

## 1. Verdict

**PREVIEW ONLY** (overall).

- The recommendation engines (NIFTY pipeline, staged/equity/intraday option ideas, signal engine, picks, Insight analytics) may be SHOWN as unvalidated observations with honest labels. They must NOT be presented as signals with confidence, conviction or edge.
- Signal engine / observed signals: **shadow observation permitted, NOT YET EVALUABLE** (the quant cross-examiner's correction): decisions are not stamped with code/config version, the live path evaluates a forming bar, the live store mixes replayed and live items. Not "SHADOW MODE READY" until those are fixed.
- Option idea families: measured **T5-NEGATIVE**: net negative in 11 of 11 years of a clean 10-year stock test; gross is about zero-to-slightly-positive under the live exit policy (+0.005 to +0.051R); the loss is **costs** (break-even needs slippage at or below about 0.0-0.24 percent of premium per side). Index options are untested over 10 years: the key open test.
- Personal trade tracking and analytics (task 2 of the product): NOT audited in depth (see meta-audit): provisional PREVIEW ONLY.
- Eligibility for SUPERVISED DECISION-SUPPORT requires: (a) the foundational defects (section 3) fixed and verified by replay, (b) every decision stamped with code+config version, (c) a clean out-of-sample test showing a positive after-cost expectancy for at least one family with the interval above zero after multiple-testing adjustment, (d) fail-closed alert-quality gates, (e) honest wording.

## 2. What is trustworthy (verified)
- Indicator math (signal engine, orchestrator, Insight: EMA/RSI/ATR/Bollinger/ADX/OTT/AlphaTrend/VWAP/RVOL/PDH-PDL) matches independent oracles to 1e-9, except the items in section 3; live == replay inside the signal engine (bit-identical).
- Black-Scholes copies match an independent oracle (3e-12); lot sizes, Tuesday weekly expiry, options cost rates and 2026 holidays match NSE/SEBI sources; the outcome-walk matched 20,000 of 20,000 random paths; equity/intraday-option replay is deterministic and shows no look-ahead; the NIFTY decisions replay identically from stored candles (5 of 5).
- No LLM output reaches trading state (AIAD explains only; one correction: AIAD can apply model-proposed edits after a human click).
- No live secrets in git history; no SQL injection; no path traversal in session import; the R-004 credential path is fixed in the working tree (45 bypass attempts, 0 leaks).

## 3. Foundational / critical defects (each verified by at least two independent passes unless marked)
1. **Session timing wrong since 3 Aug 2026** (E-001, F-004): closing auction 15:15-15:35 for F&O stocks, derivatives to 15:40, non-F&O to 15:30 (NSE CMTR/74466, FAOP/74467); about 25 places hard-code 15:30/375 minutes; 213 of 235 stock history files lost the last 15 minutes; previous-close from the last 1m bar was already wrong before (15.1 percent of days off >0.3 percent), 38.9 percent after.
2. **Live staged ideas evaluate the forming 5-minute bar** and stamp events with a future time (F-002/H-001): false entries reach the inbox, are never cancelled, and block the real one (H-002).
3. **Replay is not point-in-time for staged families** (F-013/K-011: 47 of 405 cases differ; effect on expectancy at most 0.015R but all staged replay tables/gate cells/scoreboard rows are invalid until fixed).
4. **The LIVE idea store contains replayed past-dated items** (K-003/K-004: 249 items, 1.1-6.9 hours pending), events carry no detection time or code version.
5. **Published backtest stats are stale and in-sample** (J-001); approval cards show them as primary evidence; 'gate eligible 0 of 7,995' is meaningless (J-005).
6. **NIFTY index volume is zero** so index VWAP is always None while staged cards print the close as VWAP (A-001/C-002/H-005); Kite's live index tick has no volume field.
7. **Orchestrator live EMA200 is re-seeded every bar** (C-001/K-010: up to 25.9 points; flips close>EMA200 on 1.57 percent of bars).
8. **Approval fails open** when a check cannot run (I-001/Q-001, verified through the real endpoint), a malformed contract skips the live-quote check, the quote is fetched but never compared with the card (Q-002), premium-chase enforced nowhere (B-004); the Rs 2,500 daily limit reads a table the user's own trades never reach (I-002/Q-004). User decision D-006 removes personal limits as gates; alert-quality gates must fail closed.
9. **No decision is stamped with code/config version** (P-001/P-002); four unlinked config identifiers; intraday inputs not stored.
10. **UI overstates**: unenforced limits shown as protections, 'Enter the trade now', 'STRONG BUY', 'certainty %', 'PROVEN', hard-coded win rates in Kelly sizing, coach green-passes a losing backtest (S, red team 2).
11. **Insight confluence/certainty/smart-money are arbitrary, direction-circular weighted sums**; 'high call OI = resistance' and 'max pain pulls price' are unsupported (D).
12. **Regime layer has no decision value** (G-003; the opposite-sign claim G-004 is NOT robust).

## 4. Component trust levels (T0-T7)
| Component | Trust | Why |
|---|---|---|
| Indicator math (SE, orch core, Insight) | T3-T4 | oracle-verified; except C-001 (live EMA200), C-003 (Athena RSI/ATR/ADX are not Wilder) T2 |
| Black-Scholes / costs / lot sizes / holidays | T3 | independent oracle and primary sources |
| Market data pipeline (bars, session, previous close) | T1-T2, FOUNDATIONAL DEFECTS | E-001, E-003, E-005, E-008 |
| Signal engine (44-EMA) | T4 for mechanics; T5-NEGATIVE for edge | closed-candle logic verified; engine no edge |
| NIFTY decision pipeline | T2 | alert path unreachable (L-001/H-008); EMA200/VWAP defects |
| Staged / equity / intraday option ideas | T3 mechanics, T5-NEGATIVE edge | contaminated replay; live forming-bar defect |
| Backtest / certification gate | T1 | stale in-sample stats; gate never evaluated a cell |
| Risk / approval gates | T2 | fail-open, unreachable limits |
| Regime layer | T0 as decision input | no evidence of value |
| Insight analytics (confluence, buildup, max pain) | T1-T2 | arbitrary weights; circular; Athena max pain payoffs swapped |
| Replay (equity/intraday option) | T5 for decisions only | deterministic, no look-ahead |
| Replay (staged, Day replay, backtest engine) | INVALID / T1 | F-013, K-010, K-003 |
| Alerts/effects/early-exit/picks/observed | T3-T4 mechanics, MEDIUM false-actionable risks | stale-price and old-alert cases (red team 2) |
| AI / LLM | T2, no authority | O verdict |
| Security | T3 local; live machine UNVERIFIED | R-001/R-002 local forgery; R-004 fixed |
| Observability / explainability | T3 for NIFTY and equity ideas, T1 elsewhere | P |
| Test suite | T2 (68 of 148 injected bugs survive) | N |
| Personal trade tracking and analytics | T2, NOT AUDITED in depth | meta-audit |

## 5. Meta-audit: what the audit itself may have missed or got wrong
- **Not audited in depth: task 2 of the product, tracking the user's own trades** (fills-based P&L, charges, reconciliation, alert timing for taken trades). Only touched through Q-008/Q-009/M-013. Needs its own audit before the analytics page is trusted.
- **The live machine was never examined**: configuration (providers, overrides), real latency, real ticks, real spreads (no bid/ask history is archived: all spread figures are modelled), memory/GPU behaviour (the two crashes), Windows/WSL environment.
- **Shared assumptions**: A, J and the quant reviewer all depend on MODELLED option prices (stock options priced about 8 percent high, index options 10-30 percent low, OTM index puts about 3x low) and on the existing cost model; the sign of the result survived 80-84 percent R-agreement with real option candles, but magnitudes carry that uncertainty. Several 're-runs' used the production harness (A-006): reproductions, not independent rebuilds.
- **Errors the cross-examination caught in our own work**: the 'loss is mostly gross' claim (wrong: it is costs), Agent B's 'theta is 2-13x the model' (refuted: 0.9-1.9x), the closing-auction circular citations (mock timetables), several counts (41 vs 47, 245 vs 249), 'index option expiry 15:40' (wrong: keep 15:30), 'the regime alignment is inverted' (not robust), 'the daily limit never binds' (it binds for tracked_setups, never for the user's own trades).
- **Anchoring**: agents audited the committed code at c2a4309 as architecture truth; 12 parsers of the calendar, five engines and the unreachable alert path show intent and reality differ: later agents (L, H) mitigated this.
- **Areas not covered**: Athena/AIAD internals beyond routes and wording; the Insight frontend code; Telegram notifier behaviour (no approval check, unauthenticated route); dependency CVEs (no network); Windows launcher scripts beyond the committee review; index options over 10 years (key open test); the 5070 Ti performance under real market load.
- **What an external challenger would say**: a quant: hold-out/sample sizes are small for index options and the 10-year test used 28 stocks; a derivatives professional: no real bid/ask data, theta evidence from two expiries; an SRE: no load test on the live machine and the crashes are unexplained; a hostile auditor: unauthenticated local mutating routes and AIAD's ability to apply model-proposed edits.

## 6. Remediation plan (single build, then single push; ordered)
P0 (before the next live session): session-timing schedule (D-003); closed-bar-only for the live staged pass and cancellation of false entries; approval gate fail-closed for alert-quality checks and removal of personal limits as gates (D-006) in the order the risk cross-examiner specified; honest wording and chips (S list, Rules page ENFORCED/ADVISORY/NOT ENFORCED, coach green-pass, remove 'Enter the trade now'/'STRONG BUY'/Kelly win rates); remove index VWAP and the always-passing filter; date-filter and freshness checks for alerts/early-exit/observed/picks; quarantine past-dated live items and add provenance (detected_at, code commit, effective-config id) to every decision; MCP tool-name allowlist (W5-1) and local API token for mutating routes.
P1: rebuild backtest stats with a clean chronological split and an honest evidence line; fix live EMA200 (no sliding re-seed) and label Athena indicators; fix the NIFTY pipeline alert path or remove it; remove dead config and dead code (D-007); remove the regime layer from decisions (D-005); Insight wording/definitions (D-001/D-007/D-011); server-side early-exit evaluation; telemetry NaN wedge; Kite limiter; options: intraday-only outcome labelling, underlying-bar-close stop with a premium backstop, break-even/cost display; temporal-invariance and mutation-tested guards in the gate.
P2: personal trade tracking audit and the analytics page (T-353); index options 10-year test; real bid/ask capture; futures-VWAP proxy with prior-day rollover rule; corporate-action adjustment checks; load/crash diagnostics on the live machine.

## 7. Deliverables map (the 25 requested)
1 Reference architecture: W1-L-architecture.md section 'reference'; 2 Actual architecture: MAP-architecture.md; 3 Decision lineage: MAP-decision-lineage.md, W2-H; 4 Data integrity: W1-E; 5 Temporal integrity: W1-F, X-data-temporal-crossexam; 6 Indicator certification: W1-C; 7 Regime review: W2-G; 8 Options review: W1-B, X-derivatives-crossexam; 9 OI/microstructure: W1-D; 10 Signal engine: W2-H, W1-A; 11 Risk gates: W2-I, X-risk-crossexam; 12 AI authority: W1-O, MAP-llm-touchpoints; 13 Backtest certification: W3-J; 14 Statistical validation: W3-J, X-quant-crossexam; 15 Replay: W3-K; 16 Reliability: W2-M; 17 Security: W3-R; 18 Red team: W3-Q, X-redteam2-crossexam; 19 Human factors: W3-S; 20 Product assurance matrix: component table above + each report's trust table; 21 Invalidation map: INVALIDATION-MAP.md; 22 Decision ledger: DECISION-LEDGER.md; 23 Remaining unknowns: section 5; 24 Component trust levels: section 4; 25 Verdict: section 1. Rules verification: RULES-VERIFICATION.md; expert decisions: W4-EXPERT-decisions.md; analytics design: W5 + docs/designs/T-353.
