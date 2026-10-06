# X: second red team, final adversarial convergence (6 Oct 2026)

Agent: red team 2 (Claude, independent of Agent Q; Q's report read only after attacks X1-X6 were designed and run).
Target: commit 93f2df0 (product-review-2026-10), code added in the last 24 hours, plus a challenge of C4, C9 and C11.
No FOUNDATIONAL finding (no data/time/candle/instrument defect found in the new code; X1b/X2b are freshness defects in consumers, not in the data).

## 0 Scope and method
Read-only on production code. Throwaway harnesses under `tools/X-red2/` (pure in-process calls, one temp SQLite, fake fetchers). No service on 8000-8005/3000/4173 was touched, no Kite call, no personal data table read. Outputs saved beside each harness (`x*.out.txt`).

## 1 Reference expectations (first principles, written before reading the code)
- R1 A quote used to raise an alert or move a state must carry its own observation time; an unknown age is treated as stale (fail closed). Stamping a price with the reader's clock is not a freshness proof.
- R2 An urgent stop/exit signal must refer to a position that is open now, and a stale event must not re-escalate after an acknowledgement expires.
- R3 A tracking board built from sparse samples must say so for every gap, not only the first one; a "target hit" claim requires that the stop was not touched first.
- R4 A "pass" mark on evidence means the evidence supports the action (positive expectancy with a lower confidence bound above break-even), not merely that evidence exists.
- R5 Any control that displays "sound on" must actually be able to make sound.
- R6 Gates that protect alert quality fail closed when an input is missing (AUDIT C4 / D-006), on every path that produces an actionable label, not only the approve endpoint.
- R7 Server text reaches the DOM through textContent; any innerHTML sink with non-constant data is a latent XSS.

## 2 Inspected / unverified
Inspected: `orchestrator/dashboard/alerts-fx.js`, `alerts-fx.css`, `coach.js`, `coach-content.json`, `ideas-view.js` (row keys, alert grouping), `dashboard.js` (innerHTML), `ideas/early_exit.py`, `observed_signals.py`, `ideas/picks.py`, `risk_budget.py`, `option_guide.py` + router, `ideas/liquidity.py`, `tracker_quotes.py`, `alert_acks.py`, `session_mode.py`, `ideas/monitor.py` (build_monitor, _alert), `ideas/router.py` approve, `batch_scheduler/runner.py` live-window guard, `scripts/Update-MarketMind.ps1`, `scripts/Set-RemoteAccess.ps1`, `telegram_bot/api.py`, `orchestrator/api.py` forwarder, Athena `ticker_intelligence_service._evaluate_alert_gate`, `fno_risk_gate.py`, `broker_config_service.py`, `mcp_sse_client.py`, every Athena call that attaches the Kite Authorization header, Insight `source/components` wording, `signal_engine/service.py` indicators_view.
UNVERIFIED: browser rendering (pure layers only; the banner scroll issue is from CSS), `Set-PhoneAccess.ps1` internals (skimmed), premarket_plan.py logic, whether Kite REST quotes in `equity-quote` are naive (would 503, fail closed), live frequency of the X4a feed condition on the 5070 Ti.

## 3 Attack table (part A: new code)

| ID | Target | Input | Expected | Observed | Sev | Reproduction |
|---|---|---|---|---|---|---|
| X1a | early_exit.py `_annotate_one`/`trade_from` | /monitor row `quote_stale: true` (Tracker sync 900 s old), ltp 91 vs stop 90, falling bars | no warning on a stale quote (alerts-fx itself says "a stale quote is never trusted") | NEAR_STOP_ADVERSE_MOMENTUM, severity high, filed once as ACTION alert and persisted; `quote_stale` is never read in early_exit.py | MEDIUM | `cd mia && python ../docs/audit/2026-10/tools/X-red2/x1_early_exit_stale.py` |
| X1b | early_exit.py `closed_session_bars` | bar cache frozen at 09:55, now 14:00 | cause skipped: last bar too old | VWAP_EMA_RECLAIM_AGAINST fires at 14:00 from the 09:55 bar (`at`=now); no max bar age anywhere | MEDIUM | same script |
| X2a | observed_signals.py `track` | samples 10:01 and 10:40 only; true path hit the stop 10:20 then +1.2R | STOP, or "gap: unknown" | `R1_HIT`, `stopped: false`, `partial: false` (only a late FIRST sample is flagged) | MEDIUM | `python ../docs/audit/2026-10/tools/X-red2/x2_observed_signals.py` |
| X2b | observed_signals.py `_engine_ltp` + engine `/indicators` | engine feed frozen at 100.5 for 2.7 h | `stale` / no tracking | RUNNING, `price_at` = Orchestrator clock (12:41), no stale flag. `/indicators` returns `price.ltp` without tick age (`signal_engine/service.py:831`), sample stamped `now` (`observed_signals.py:307`) | MEDIUM | same script |
| X3 | picks.py `_lookups` + `refresh_row` | same frozen quote (ltp 1003 > trigger 1001, closed5 1002.5) via scanner row (tick_age 900) vs via `/indicators` lookup | both refused | scanner path: STALE_QUOTE, no change; lookup path: **TRIGGERED at 1003** because picks.py:903 hard-codes `"tick_age_s": None` and picks.py:346 treats None as fresh. Confirms I-007 sub-claim with a reproduction and names the exact path | MEDIUM | `python ../docs/audit/2026-10/tools/X-red2/x3_picks_tick_age.py` |
| X4a | alerts-fx.js `classify`/`plan` + alerts feed + ack store | Friday 10:00 STOP_HIT for P77, Monday 09:20, no open positions; ack row older than the 36 h lookback (`alert_acks.py` DEFAULT_LOOKBACK_HOURS), local ack lived in sessionStorage | no effect for a closed, acknowledged, 71 h old stop | **URGENT banner "TATAMOTORS 26OCT 700 CE: Stop level reached: your plan says exit"**, static critical highlight. Feed has no date filter (`monitor.py:692`, 30 rows), classify does not require the position to be open, critical alerts "hold until acknowledged" regardless of age | MEDIUM | `node docs/audit/2026-10/tools/X-red2/x4_alerts_fx.js` |
| X4b | alerts-fx.js `isLong` | long, avg 100, stop trailed to 110, row without `side` | STOP_APPROACHING at 112 | none (inferred SHORT from stop > avg). Latent: the Tracker sets `side` today (`personal_trades.py:499`) | LOW | same script |
| X4c | alerts-fx.js prefs | volume slider at 0, muted=false | button reflects silence | button reads **"Sound on"** (alerts-fx.js:362 uses `prefs.muted` only) while every stop siren is dropped (`maybePlay` returns false at volume 0, plan() why=["muted"]) | LOW | same script |
| X4d | alerts-fx.css | critical banner while the page is scrolled | banner stays in view | `.fx-banner` is in normal flow under a `position:sticky` topbar (`dashboard.css:449`, `alerts-fx.css:24`): it scrolls out of view; tab-title blink only when the tab is hidden | LOW (CSS read, not browser-verified) | read the two CSS rules |
| X6a | coach.js `backtestFacts` | backtest n 120, T1-first 22 %, expectancy -0.4R | warn | checklist **"pass"** ("n 120, Target 1 first 22%"): only `n > 0` is tested; contradicts coach-content's own "bad" text (range includes break-even) | MEDIUM | `node docs/audit/2026-10/tools/X-red2/x6_coach.js` |
| X6b | coach.js `stageFor('pick')` | pick ACTIVE (board following an untaken pick) | WATCHING/observe | stage ENTERED, "Entered: track the open trade"; TRIGGERED pick -> READY_TO_DECIDE "...then Approve or Reject" (with X3, a falsely triggered pick is coached as ready to decide) | LOW | same script |
| X7 | XSS: alerts-fx, coach, picks-panel, observed-panel, plan-panel, ideas-view, Athena client | grep for innerHTML / insertAdjacentHTML / dangerouslySetInnerHTML / href from data | none | **claims verified**: no HTML sink in the new panels or Athena client. Only sink with data: `dashboard.js:338` (decision `reasons`, `ver`, `conf` into innerHTML); reasons are internal strings today (no external text found), so latent | OBS/LOW | `grep -n innerHTML mia/orchestrator/dashboard/*.js` |
| X8 | risk_budget.py / option_guide.py lots | negative, NaN, inverted stops, realised loss above limit | no negative/absurd lots | no negative lots reachable: `budget()` clamps remaining at 0, `_lots_fit` floors; router validates `side` and `stop>0`; NaN entry only yields `fit None`. option_guide returns `available: true` on a non-live chain (`live: false` flag only, no timestamp gate) and ignores realised loss unless the caller passes it (no UI caller found) | LOW | code read |
| X9 | liquidity.py / tracker_quotes.py | future chain timestamp, illiquid leg on a fresh chain | refuse | future timestamp accepted (already I-008); chain age = freshest strike, leg's own last trade not checked (bid/ask are REST-fresh, ltp may be old, unused in verdict). `tracker-quote` enforces `0 <= age <= 60` per leg (correct) | LOW | code read |
| X10 | Update-MarketMind.ps1 branch logic | (a) `git fetch` fails (offline) (b) stash fails on a locked file | stop | (a) fetch exit code unchecked: stale `origin/<branch>` -> "Already up to date with GitHub." and deploys local code; (b) `stash push -u` exit code unchecked before `reset --hard` (line 80-82): tracked edits lost if the stash failed (only the commit is backed up) | LOW (ops; code read) | read lines 25, 54, 71-85 |
| X11 | batch live-window guard | job started 09:14 (boot catch-up), retries | deferred inside 09:15-15:30 | guard evaluated once at start (`runner.py:193`); a long job or its retries run through the session | LOW | code read |
| X12 | Set-RemoteAccess.ps1 parsing | hostile `tailscale` output, portproxy lines | only own tailnet rules touched | no defect found: strict IPv4 + 100.64/10 check, DNS regex, own-proxy selector requires 127.0.0.1:gateway and tailnet listen address. `Test-OwnServe` regex lacks a port boundary (`:3001` matches `:30010`), cosmetic | OBS | code read |
| X13 | session_mode.py | calendar unverified | UNKNOWN | UNKNOWN shown, never guessed (correct) | none | code read |

## 4 Part B: verdicts on the challenged conclusions

**C4 (gates fail open): AGREE WITH CORRECTION (incomplete in scope).**
Evidence that would refute it: a fail-closed check on the approve path that catches UNAVAILABLE. Found partial counter-evidence: approve re-computes liquidity and INVALID_LEVELS and refuses (409, no override) when the quote block is present but bad; lapse, INFO_ONLY and monitoring-config errors also fail closed (`ideas/router.py:504-550`). These do not cover risk-gate UNAVAILABLE or an absent quote block, so I-001/Q-001 stand. Corrections:
1. The backtest gate is `mode: shadow` (`risk.yaml:120`): HELD_BACKTEST never happens, so a CERTIFICATION_FAILED card is approvable with no override; C4's list should name it (C2 makes it the most relevant quality gate).
2. Fail-open on missing inputs also exists on a path the audit did not review: Athena's `_evaluate_alert_gate` passes a BUY at confidence 90 when history, trend and volume ratio are absent (`passed`, no reasons) but rejects it when they are present and bad (X5, `python ../../../../docs/audit/2026-10/tools/X-red2/x5_athena_alert_gate.py` from `mia/athena/app/ai`; code comment ticker_intelligence_service.py:1076-1077 says missing dataPoints "should not block alerts"). Athena `fno_risk_gate.py:55-63` skips the spread rule when no leg has bid/ask (PASS, `actionable: true`).
3. Freshness gates fail open off the approval path: X1 (early exit), X2 (observed board), X3 (picks TRIGGERED). C4 should say "alert-quality and freshness gates", not only approval.
4. The Notifier has no approval check of its own (`telegram_bot/api.py:186-201` accepts any ALERT/PAPER body, forwards `message` raw); it relies entirely on the Orchestrator forwarder (`orchestrator/api.py:160-186`) plus `TELEGRAM_DELIVERY_ENABLED=false`. Safe today only because it is uninstalled/disabled.
Daily-loss part: corroborated (option_guide budget subtracts realised loss only if the caller passes it; no caller does).

**C9 (security): AGREE WITH CORRECTION.**
R-004 is now committed in 93f2df0 (not only the working tree): `mcp_url_problem` allow-list (https, no IP, no userinfo, host allow-list from env only), check repeated on the SSE `endpoint` event, `follow_redirects=False`; `pytest tests/test_mcp_credential_allowlist.py` = 18 passed; every other Authorization-bearing call (candle_sync, holdings_sync, data_fetcher, kite_auth, offline_data_store, broker_controller) uses a hard-coded `https://api.kite.trade` base. I found no bypass (userinfo, trailing dot, fullwidth dot, relative `//host` endpoint all refused or stay on mcp.kite.trade). Additions: Notifier `POST /api/telegram/alert` is a further unauthenticated mutating route (same class as R-001; impact LOW while uninstalled); `dashboard.js:338` latent innerHTML sink. C9 should state R-004 status as "fixed in 93f2df0 (local, not pushed), not yet deployed".

**C11 (UI overstates): AGREE, INCOMPLETE.** I looked for evidence of correct labelling that would refute it and found only local exceptions (alerts-fx and coach phrase exits as "your plan says", CardGuide says news are "not proven causes"). Additional overstatements the S report does not list:
- Insight `signal_radar.js:112,116` "AI TOP PICK: HIGH-PROBABILITY SELLER DECAY" / "MOMENTUM BUYER EXPLOSION" and `atm_signals_table.js:222,685` "AI TOP PICKS", "TOP PICK": rule-based output labelled AI and high-probability (also contradicts C8's "AI explains only" in the user's eyes). Insight is read-only: the remedy is a MIA-side caveat or not linking it as decision support.
- Coach green "pass" on a losing backtest (X6a) and "Entered" coaching for an untaken pick (X6b).
- Telegram template "Confidence: {data_confidence}" (`telegram_bot/api.py:49`) reads as signal confidence although it is data confidence.
- X4a: "URGENT ... your plan says exit" for a position closed days ago.

## 5 Cross-examination questions
- Lead/Agent M: how many alerts does the live feed hold over a weekend (30-row window)? Fewer than 30 since Friday's STOP_HIT makes X4a certain on Monday morning.
- Agent K: do any published observed-signal or picks statistics come from the live board (`tracking`) rather than the post-close T-300 outcome? If yes, X2a biases them toward wins.
- Agent E: does the engine mark a per-symbol stale tick anywhere reachable by `/indicators`? One would downgrade X2b/X3.

## 6 Component trust table

| component | purpose | implementation | reference principle | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Urgent effects | stop/target sound + banner | dashboard/alerts-fx.js | R2, R5 | x4 | node tests (designed cases) | n/a | stale stop re-escalates, silent at volume 0, banner scrolls away | MEDIUM | T4 designed / fails X4a | date-bound the feed for effects; require open position; label volume 0 as muted |
| Early-exit warnings | warn before stop | ideas/early_exit.py | R1 | x1 | yes | study 14 | stale quote and stale bars accepted | MEDIUM | T4 designed / fails X1 | honour `quote_stale`; max bar age |
| Observed-signals board | watch UNPROVEN signals | observed_signals.py | R1, R3 | x2 | parity tests | n/a | gaps hide stops; frozen price looks live | MEDIUM | T3 walk / T2 sampling | flag every gap > N min; require tick age from engine |
| Picks lifecycle | breakout watch | ideas/picks.py | R1 | x3 | yes | n/a | TRIGGERED on ageless quote | MEDIUM | T4 / fails X3 | unknown age = stale |
| Trade coach | education checklist | dashboard/coach.js | R4 | x6 | node tests | n/a | losing backtest = pass; untaken pick = entered | MEDIUM | T4 designed / fails X6 | pass only on lower bound above break-even |
| Risk budget / option guide sizing | display lots | risk_budget.py, option_guide.py | no negative/absurd lots | code read | yes | n/a | non-live chain sized; realised loss ignored | LOW | T3 | gate `live` |
| Athena alert gate | BUY/SELL alert filter | ticker_intelligence_service.py | R6 | x5 | repo tests | n/a | missing inputs pass | MEDIUM | T2-T4 | missing = block |
| Athena MCP credential path | Kite credential destination | broker_config_service.py, mcp_sse_client.py | CWE-918 | code + 18 tests | yes | n/a | none found | - | T4 | deploy |
| Update script | branch/deploy | scripts/Update-MarketMind.ps1 | fail closed on git errors | code read | none run | n/a | offline "up to date"; reset after failed stash | LOW | T2 | check exit codes |
