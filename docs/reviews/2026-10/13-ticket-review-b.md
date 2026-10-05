# Independent ticket review

Reviewer: Claude Sonnet 4.6 (independent review agent, did not build these changes)
Committed HEAD reviewed: `3725a2f` (branch `product-review-2026-10`)
Base for diff: `4d9fc90`
Review date: 2026-10-06

Safety checklist passed unless noted. No broker order calls (place_order / modify_order / cancel_order) in any reviewed production file confirmed by grep. No hardcoded credentials. collector.py reads Athena .env.local by file path (intentional design with env-var override; not a Python import boundary violation per T-240 design doc section 1.2).

---

## Verdict table

| Ticket | Verdict | Evidence (one line) | Notes / open items |
|---|---|---|---|
| T-240 | APPROVED WITH NOTES | Design at docs/designs/T-240-signal-engine.md; audit table complete; conflicts resolved | T-305 gap: 44 EMA+big-candle trigger in master spec but not in the draft; user confirmation needed. Acceptance met. |
| T-241 | APPROVED WITH NOTES | 458 signal_engine tests pass (31 s); fake-tick harness covers reconnect, spool replay after crash, no duplicate bars | WAITING LIVE: real Kite reconnect (FakeTicker is synthetic) needs one live session. |
| T-242 | APPROVED WITH NOTES | 173 indicator+rules tests pass (5.7 s); streaming vs batch agreement verified | Numba JIT path not exercised in CI (packages optional). Acceptance met for Python path. |
| T-243 | APPROVED | 173 tests pass; every condition boundary, window edge, cooldown, restart recovery covered | WAL+busy_timeout confirmed state.py:189-194. No finding. |
| T-244 | APPROVED | 21 gateway+service tests pass; loopback guard, rate limiter, observe-mode (no inbox item created), safety grep clean | signal_router.py uses live.connect() -> Repository.connect() with WAL+busy_timeout. |
| T-245 | APPROVED | 9 CPU-guard tests pass; GpuImportRefused, thread caps, CUDA_VISIBLE_DEVICES enforced | Install never rolls back for missing optional packages. |
| T-246 | APPROVED WITH NOTES | 14 replay-report tests pass; report at docs/reviews/2026-10/08-signal-engine-replay.md; CE 24.4%/PE 30.3% to 1R, mean -0.07 to -0.11R gross underlying | Underlying-only, no costs, no slippage; Wilson intervals optimistic. T-301 cost-aware walk-forward is the critical follow-up. Family UNPROVEN. |
| T-247 | WAITING LIVE | Board: TODO (tonight); code gate-ready | Acceptance "develop==main; checklist before 08:00" requires live machine install confirmation. |
| T-310 | WAITING LIVE | 87 scanner/prefilter + 10 scanner-service + 11 proxy tests pass; scanner.py display-only confirmed in module docstring | Acceptance "values match hand calculation" requires a real session with live ticks. |
| T-311 | WAITING LIVE | Scanner service tests cover /indicators/{symbol} contract; unknown-value dash verified in tests | "Selecting a row shows indicators beside chart dock" requires browser plus real data. |
| T-312 | APPROVED WITH NOTES | Prefilter replay report at docs/reviews/2026-10/10-prefilter-replay.md; 87 tests pass | Wilson intervals for off vs on overlap (properly disclosed). Thresholds UNCALIBRATED. No edge claimed. Acceptance met. |
| T-313 | APPROVED WITH NOTES | Live GETs: /api/confluence/NIFTY 200 (PCR/OI/walls/max-pain); /api/signals/decision/NIFTY 200 (buildup data); /api/signals/smart-money/NIFTY 200 (flow/bias) | Market closed at review; data stale ~7.8 h from recorded snapshots (KITE_CLOSED) -- correct behaviour. BANKNIFTY not tested live. |
| T-314 | APPROVED WITH NOTES | /api/orchestrator/market-context?symbol=NIFTY returns 200 with PCR band, OI walls, max pain, writer pressure, stale flag | atr null outside session (expected); live:false stale:true correctly flagged. WAITING LIVE for in-session ATR. |
| T-315 | APPROVED WITH NOTES | CSS .openTable td {height:34px} confirmed; personal-blotter.test.jsx reviewed by source (correct assertions, no order calls); PersonalTrades.jsx comments no order execution | Vitest not runnable from WSL (Windows-native node_modules). 8+ rows at 34 px within 64 vh satisfies 1366x768. |
| T-307 | APPROVED WITH NOTES | Library table in docs/reviews/2026-10/09-draft-alignment.md line 14-15: polars 1.44.2, duckdb 1.5.6, pyarrow 25.0.1, numba 0.68.0, kiteconnect 5.2.2 with licences | Board says copy to OPERATIONS.md; only a brief mention exists there (lines 354-361). Acceptance partially met. |
| T-216 | WAITING LIVE | Ops tests pass 142/142 in 35.6 s; board notes batch visibility DONE | Acceptance "failed batch raises incident on Batch page" needs a real failed batch run. NSE User-Agent decision (D-07) pending. |
| T-225 | APPROVED WITH NOTES | Design 8a22174; batches 1+2 deployed SHADOW; enforce path built and OFF pending user decisions D1-D4 | Enforce mode blocked by D1-D4 via T-187. Family UNPROVEN. IN PROGRESS status correct. |
| T-217 | APPROVED | Board: DONE; decision recorded 5 Oct (levels from Liquide, 1.5R minimum stays, BLOCK is the risk rule working) | No finding. |

---

## Safety checklist summary

- No place_order / modify_order / cancel_order in production code: PASS
- No hardcoded credentials: PASS
- Live data does not flow into demo/mock paths: PASS
- Orchestrator does not import Athena Python packages: PASS
- Signal engine does not import Orchestrator/Athena Python packages: PASS (file-path read only)
- Dashboard JS does not call broker APIs: PASS
- Telegram/notifier not touched by signal engine: PASS
- SQLite WAL+busy_timeout: PASS (state.py connect_db; signal_router uses Repository.connect)
- Engine gateway mode observe by default: PASS
- Family status UNPROVEN on every signal pathway: PASS

---

## Findings by severity

```
[MINOR] docs/OPERATIONS.md:354 -- T-307 acceptance partially unmet: formal dated library/licence table is in 09-draft-alignment.md but was not copied to OPERATIONS.md as the board requires.

[NOTE] mia/signal_engine/collector.py:55 -- reads Athena .env.local by relative default path; env-var override ATHENA_KITE_ENV_FILE exists. Not a safety violation; physical path dependency on Athena layout.

[NOTE] mia/signal_engine/tests/ -- Numba/Polars/DuckDB not installed in CI venv; Numba JIT path not tested end-to-end; test_scanner_service.py skips via pytest.importorskip.

[NOTE] mia/athena/app/client/tests/ -- Vitest tests not runnable from WSL (Windows-native node_modules symlinks); reviewed by source inspection.

[NOTE] docs/reviews/2026-10/08-signal-engine-replay.md -- hit rates underlying-only, no option costs, no slippage; Wilson intervals optimistic. Limitations correctly disclosed. T-301 is the mandatory follow-up.

[NOTE] docs/reviews/2026-10/10-prefilter-replay.md -- removed signals have slightly higher 1R hit rate (29.9% vs 26.7%) but Wilson intervals fully overlap; no conclusion stated correctly.
```

---

## Open items before DONE

1. T-247: live machine deploy checklist must be recorded.
2. T-307: copy library/licence table to docs/OPERATIONS.md with a date stamp.
3. T-301 (next release): cost-aware walk-forward for INTRADAY_44EMA_PULLBACK required before any live-alert mode.
4. T-300 (next release): observed-signal outcome tracking so shadow mode produces scored evidence.
5. T-310/T-311: hand-calculation verification of scanner/indicator values in a real session.
6. T-305: user confirmation of intended rule set (RSI-only vs RSI+44 EMA candle; run as two variants on the same data).
