# 04 — Ideas, staged alerts & approval inbox (T-097, committee agent 4)

- Run: Mon 5 Oct 2026, 06:20–06:35 IST (before the 09:15 SHADOW session). Market session CLOSED.
- Target: the running WSL install. Orchestrator `http://localhost:8001`. The deployed `/opt/marketmind` is at `2ffc434`, the same as the checkout HEAD.
- Mode: read-only. I approved and rejected nothing, restarted nothing, edited no code and ran no replay. I used only GET requests. The only clicks were tab and mode toggles on the dashboard, and the dashboard was left in Replay mode as I found it.
- Uncommitted change seen (not mine): `mia/orchestrator/ideas/router.py` +22 lines (T-198 enforce-mode override reason on approve) in the D: checkout. It is not deployed.
- Replay store: `/opt/marketmind/mia/replay_lab/data/replay.sqlite3`. It is a separate database from live. Sessions are 29 Sep–1 Oct, with warm-up sessions 22–28 Sep. The report was generated at 2026-10-04T23:35Z.

## Counts (replay store, `limit=500`)

| Item | Count |
|---|---|
| Ideas, total (STOCK 238 + FNO 442) | 680. The default `limit=100` and even `limit=500` truncate the list. |
| Ideas FNO by status | CLOSED 289 · EXPIRED 65 · ACTIVE 36 · WATCH_ONLY 15 (some of these are in other filters) |
| Ideas STOCK by status | ACTIVE 62 · CLOSED 33 |
| Option ideas by side | BUY PE 348 · BUY CE 94 · SELL 0 |
| Replay inbox items | 172, all PENDING_APPROVAL: STOCK 84 (STOCK_IDEA) · FNO 88 (OPTION_IDEA 67, WATCHLIST 19, INDEX_PLAN 2) |
| Risk-gate verdicts in the replay inbox | BLOCK 85 · PASS 10 (all WATCHLIST) · N/A 77 (exit/update events, index plans) · UNAVAILABLE 0 |
| Entry cards (NEW_IDEA / IDEA / ACTIVATED) | 76, all BLOCK (76/76) |
| Backtest block | OK 82 (options/watchlists) · UNAVAILABLE 86 (84 stock: "only option idea families are backtested (T-190)"; 2 LTF update events: "idea has no symbol, family or option side") · absent 2 (index plans) |
| Live inbox | 1 item: PERSONAL_TRADE (FNO, source TRACKER, test=false, PENDING_APPROVAL) · live ideas 0 |
| Area test files (10 files, deployed checkout) | 82 passed, 0 failed |

## Checks

| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |
|---|---|---|---|---|---|
| 4.01 | Replay ideas endpoint labelled | `mode=REPLAY`, `test=true`, label shown | `{"mode":"REPLAY","test":true,"label":"TEST / HISTORICAL REPLAY"}` | PASS | `GET /api/orchestrator/ideas?mode=replay` |
| 4.02 | Idea lifecycle (equity) | NEW_IDEA → TARGET/STOP/CONVERTED/TIME_EXIT | Lifecycle present. In the report: NEW_IDEA, TARGET_HIT, STOP_HIT, CONVERTED (FLASH_STOP_BREACHED) → SHORT_TERM. Events are ordered in time and nothing follows a terminal event. | PASS | ideas_STOCK, `/replay/ideas/report` event_counts |
| 4.03 | Staged lifecycle (F&O) | WATCHLIST → IDEA → ACTIVATED → T1/T2/T3 / STOP / TRAILING_STOP / IDEA_EXPIRED | Present. 41× `WATCHLIST,IDEA,ACTIVATED,T1,TRAILING_STOP_HIT` and 38× with T2. IDEA_EXPIRED and WATCH_ONLY also appear. | PASS | ideas_FNO events |
| 4.04 | Segment separation | STOCK = cash equity only; FNO = options/watch/index | `segment=STOCK` filter returns 84/84 STOCK_IDEA and 238/238 EQUITY ideas. FNO returns 88 option/watch/index items and 442/442 OPTION ideas. 0 segment/kind mismatches. The Stocks tab shows 0 "CE"/"PE" strings. | PASS | API filters, dashboard Stocks tab |
| 4.05 | Bought CE/PE only | No option SELL ideas | 442 option ideas are all `side=BUY` (PE 348 / CE 94) | PASS | ideas_FNO |
| 4.06 | Risk gate on every inbox item | Verdict PASS/BLOCK/UNAVAILABLE/N/A with reasons | Every one of the 172 items has `risk_gate` with verdict, checks[] and reasons[]. BLOCK reasons are specific, e.g. "Reward : risk (T1): 0.50 to T1 is below the minimum 1.5". | PASS | inbox_replay |
| 4.07 | Gate limits come from risk.yaml | Values match `config/risk.yaml` | Every value matches: min_risk_reward 1.5, per-trade ₹1,500, daily loss ₹2,500, 2 trades/day, cooldown 30 min, last entry 14:45, opening 09:30, spread 2 %, volume 100, OI 500, backtest min 30 trades. The source is shown as `config/risk.yaml` v`5cde2bee4725` with mode `annotate`. | PASS | risk_gate.checks vs risk.yaml |
| 4.08 | Live-quote checks never PASS without a quote | UNAVAILABLE "needs a live quote at approval" | 240 UNAVAILABLE checks (spread, volume, OI, premium chase, expectancy). Under `advisory_checks` they do not set the verdict, as configured. | PASS | inbox_replay |
| 4.09 | Gate verdict distribution is meaningful | Some entry ideas PASS | **0 of 76 entry cards PASS.** Equity R:R ranges 0.50–1.02 (median 0.56). Option R:R ranges 0.63–1.14 (median 0.74). The idea generator's own levels can never reach the gate's 1.5. | FAIL | see F4-1 |
| 4.10 | Backtest block on items | Present on option items; explicit reason when unavailable | Present on 168/172 items: OK 82, UNAVAILABLE 86, each with a reason. Index plans have none. | PASS (notes F4-6, F4-7) | inbox_replay `.backtest` |
| 4.11 | Replay/test items labelled TEST | title/message/test flag | All 172 items have `test=true`, source REPLAY and a `[TEST / HISTORICAL REPLAY]` title. Every message starts "🧪 TEST / HISTORICAL REPLAY — not a live recommendation" and ends "no orders placed". All idea event messages carry TEST (0 missing). | PASS | inbox_replay, ideas_replay |
| 4.12 | Replay items never forwarded | forward_status never FORWARDED | `forwarded_at`/`forward_status` are null on all 172 items. In code, `Inbox.decide` sets `TEST_NEVER_FORWARDED` on approval in the test store. The forwarder only reads the live store (`pending_forward` … `test=0`). The UI says "TEST items can be approved for review but are never forwarded to Telegram." | PASS | `orchestrator/inbox.py:126-147`, `api.py:142-166` |
| 4.13 | Forwarding OFF | `forwarding_enabled=false` | The live inbox returns `forwarding_enabled:false` (env `NOTIFICATION_FORWARDING_ENABLED` is unset or false). The replay response is false by construction. The live UI shows "Telegram forwarding OFF · approval recorded only". `/etc/mia` is not readable by the operator user, so I could not read the env file directly. | PASS | live inbox JSON, dashboard |
| 4.14 | Approve/reject recorded only (code) | Status and decision note only; no broker call | `decide()` updates only status, decided_at, note and forward_status. There is no order path. Side effect: approving a **live** STOCK_IDEA queues an EquityIdea hand-off to Trade Tracker for monitoring, by design. The forwarder posts to the notifier only while forwarding is ON. | PASS | `ideas/router.py:323-360`, grep for place/modify/cancel_order in orchestrator: 0 hits |
| 4.15 | BLOCK card wording | BLOCK cards read "Approve anyway" | F&O replay: 38 "Approve anyway" = 38 BLOCK chips; 50 "Approve". Stocks: 47 "Approve anyway" = 47 BLOCK. The counts match the API. | PASS | dashboard DOM, `04-screens/*.jpg` |
| 4.16 | PERSONAL_TRADE labelled personal, not mixed with MIA ideas | Personal category, "(personal)" title, absent from ideas | Category PERSONAL_TRADE, mode PERSONAL, title "(personal)", risk N/A "not an idea event". It does not appear in `/ideas` (live ideas = 0). The "Personal trades 1" filter chip works. The F&O card, however, labels the option **"BUY · stock"** and shows ENTRY = current price, not the average. | FAIL (labelling) | see F4-2 |
| 4.17 | STOP_TRAILED consistent with the engine | previous_stop = stop in force; new stop ratchets up; locked % correct; message = detail | 114 STOP_TRAILED events. 0 previous-stop mismatches, 0 non-ratcheting trails and 0 locked_pct errors (±0.02). The message stop matches detail.new_stop in all of them. Every TRAILING_STOP_HIT / STOP_HIT price equals the stop in force, after following CONVERTED and T1/T2 stop moves. TRAILING_STOP_HIT is used only after a trail or a target. | PASS | scripted check on ideas_FNO+STOCK |
| 4.18 | Ambiguous bar = stop | `ambiguous_bar_rule: stop_first`; target suppressed | Config is `stop_first` (ideas.yaml:90, validation.yaml:35). `lifecycle.step_equity/step_option` clears the target on a two-sided bar. The test `test_ambiguous_bar_assumes_stop_first` passes. Replay: `ambiguous_bars=0` across 680 ideas and no same-timestamp target+stop pair. | PASS (note F4-5) | `ideas/lifecycle.py:86-180` |
| 4.19 | Test mode off during market hours | Replay inactive while the session is live | `test_mode.status` sets active=false when the market is live unless `allow_during_market_hours` is set. At 06:24 IST it reported active=true, reason ENABLED, market CLOSED. | PASS (code + pre-open state) | `/api/orchestrator/test-mode` |
| 4.20 | Replay inbox ↔ ideas integrity | No orphans; message = event message; only notified ideas | 0 orphan idea_ids. 170/170 inbox messages equal their idea-event messages. 0 inbox items from notify=false ideas. 1,342 silent events were kept silent. | PASS | scripted |
| 4.21 | Mode isolation on the API | `mode=replay` respected | `/ideas/top?mode=replay` ignores the parameter and returns `mode: LIVE`. This is harmless (live daily scan) but inconsistent. | PASS (note F4-8) | `/ideas/top?mode=replay` |
| 4.22 | Visual check 1366×768 | Replay banner, TEST, segment counts | The banner "TEST / HISTORICAL REPLAY — … never forwarded" is visible. F&O inbox shows "88 pending", Stocks "84 pending", which matches the API. Tab labels read "27 live · 88 to approve" while in Replay mode. | PASS (note F4-4) | `04-screens/fno-replay-inbox.jpg` (sha256 98faafa4f651dd8a), `stocks-replay-inbox.jpg` (204022f3905308f6) |
| 4.23 | Area unit tests | Pass | `test_approval_inbox_flow, test_exits_timing, test_idea_risk_gate, test_ideas_engine, test_ideas_session_filter, test_notification_inbox, test_personal_levels, test_segments, test_staged_alerts, test_unentered_idea_review`: **82 passed**. Run in `/opt/marketmind/mia` with no bytecode and no cache, so the tree stayed clean. | PASS | pytest output |

I did not save a screenshot of the live personal card because it shows a real personal position. It is described in 4.16 instead.

## Findings

### P0 — none
Nothing found blocks the SHADOW session. Forwarding is OFF, replay/TEST items cannot be forwarded, there is no order path, and approval only records a decision.

### P1 — fix this week

**F4-1 Risk gate blocks every entry idea by construction (R:R).** 76/76 replay entry cards are BLOCK. 72 of them fail `risk_reward`. Equity flash levels are `target_atr 0.75 / stop_atr 1.5`, which gives R:R 0.5 (ideas.yaml `equity.flash`). Staged option levels are `target_atr [0.28…] / stop_atr 0.44`, which gives about 0.64 to T1. risk.yaml `entry.min_risk_reward: 1.5` (UNVALIDATED). In `annotate` mode every card still reaches approval with "Approve anyway", so the gate carries no signal. Once the uncommitted T-198 `enforce` path is deployed, every approval will need an override. One of the following needs a user decision: align the idea levels with the gate, measure R:R to the final target, or calibrate `min_risk_reward` from replay outcomes. Do not silently retune it.
- Repro: `GET /api/orchestrator/inbox?mode=replay&limit=500`, then filter `payload.event_type in {NEW_IDEA,IDEA,ACTIVATED}`. All verdicts are BLOCK.
- Files: `mia/config/ideas.yaml`, `mia/config/risk.yaml`, `mia/orchestrator/ideas/risk_gate.py`.

**F4-2 Personal option trade rendered as "BUY · stock" with the wrong entry.** The live F&O inbox card for the PERSONAL_OPENED NIFTY CE shows "BUY · stock". It also shows ENTRY = `payload.price` (the current premium) instead of the average price in the message. The cause is that `approvalBody` takes the "· stock" branch whenever `payload.contract` lacks `option_type`. Personal and Tracker TRADE payloads carry `kind: OPTION` / `tradingsymbol` but no `contract`. This will affect every personal or Tracker option card on Monday.
- Repro: Dashboard → Triggered → F&O → Live → approval inbox card.
- File: `mia/orchestrator/dashboard/ideas-view.js:591-595`. Use `pay.kind === 'OPTION'` / option type from `tradingsymbol`, and the average price for entry.

### P2 — later

**F4-3 Personal card says "MIA rule levels" but all levels are null.** In `levels`, stop, targets and method are all null. The message repeats "MIA rule levels — decision support" twice, and the card shows "—" for stop, targets and R:R. The text should say that levels are pending or unavailable. Area: Tracker personal events (`test_personal_levels`).

**F4-4 Segment tab text says "live" in Replay mode.** It reads "F&O 27 live · 88 to approve" while the TEST banner is shown. Suggest "27 open" or "27 replay". File: `ideas-view.js`.

**F4-5 Exit fills are optimistic in two edge cases (replay statistics only).**
- (a) STOP_HIT, TRAILING_STOP_HIT and CONVERTED always record the exit at the stop level, even when the bar opens beyond it. Examples: BLUESTONE 29 Sep 09:30 at −19.0 % and GLENMARK 29 Sep 09:45, both first bars of a session. The message admits "a gap through the stop can fill worse", but `realised_legs` and returns use the stop price.
- (b) In `step_option`, after T1/T2 move the stop up within a bar, that same bar's low is not tested against the new stop.

  Neither affects the labelling or forwarding safety. Both bias the outcome statistics upward. File: `ideas/lifecycle.py:92-180`.

**F4-6 Backtest look-ahead in replay.** The `historical_expectancy` and backtest layers on replay cards for 29 Sep–1 Oct use a backtest whose development and hold-out window (28 Sep–1 Oct) includes the replayed sessions themselves. The check is non-blocking, but the numbers shown are look-ahead for replay. File: backtest annotation in `ideas/router.py`/`risk_gate.py`.

**F4-7 Two LTF update events have backtest UNAVAILABLE "idea has no symbol, family or option side".** These are STOP_TRAILED and TRAILING_STOP_HIT on idea `4a26b4c942b5ee0b`, so the payload lacks family. This is harmless on exit events, but the block could be skipped for them.

**F4-8 Minor API/UX items.**
- `/ideas/top` ignores `mode=replay`.
- The ideas list default `limit=100` (max 500) truncates the 680 replay ideas.
- 19 inbox items come from warm-up sessions (22–28 Sep) although the replay window is 29 Sep–1 Oct. They are TEST-labelled.
- WATCHLIST events carry `price: 0.0`, and chart markers use `e.price` (`router.py` chart projection), so a 0-price marker could distort the axis.
- The daily-loss check puts the *remaining* amount (−1,865) in the `limit` field.
- Watch-only items get verdict PASS while 5 checks are UNAVAILABLE. This is correct by config, but the chip "Risk gate PASS" on a watch could read as approval. Consider "PASS (watch)".
