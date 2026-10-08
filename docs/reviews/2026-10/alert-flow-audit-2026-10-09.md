# Alert-flow audit: from a computed setup to the user's screen and sound (9 Oct 2026, before the live demo)

Written by Claude (agent) on 9 Oct 2026, about 01:30 to 03:30 IST. The lead reviews and commits it.

**The question (user):** nothing should be blocked or needlessly hidden by a gate or by our code. Alerts should reach the user as soon as the morning evaluations produce them, from about 09:30.

**Method:**
- Read the code end to end: the idea service, the policy, staged alerts, the risk, ban and backtest gates, the store and inbox, the monitor, the router, the desk model, desk v2 and alerts-fx.
- Replayed **8 Oct 2026** offline through the current code and config, and checked the result against what the live database recorded that day.
- Fixed the code-level problems with tests. Thresholds are proposals only and are **not changed**.

Status: **IN REVIEW** (agent review only; DONE needs the user on the live machine).

## 1. Every gate and filter, in order

Classification:
- **BLOCK**: never reaches the inbox.
- **HOLD**: reaches the inbox with a label.
- **SILENCE**: in the inbox or feed, but no sound.
- **HIDE**: not visible on the desk.

### A. Engine: is the event created at all?

| # | Gate | File | Config (value) | Class | Earliest time it allows | Trace left |
|---|---|---|---|---|---|---|
| A1 | Closed-bar rule. Only closed 1m / 5m / 15m bars count; each pass starts 5 s after a bar close. | service.py `next_bar_close`, `bar_settle_s` | 5 s settle (engineering margin) | delay, by design | bar close + 5 s + pass time | `detected_at` per event |
| A2 | Staged watchlist. The previous-day high or low must be broken and held. | staged.py `find_watch` | `staged.watch_hold_minutes: 15`, `staged.earliest: "09:45"`, `latest_watch: "14:30"` | not created before 09:45 | **09:45** (WATCHLIST; IDEA from 09:45; ACTIVATED from 09:46) | none (not a setup yet) |
| A3 | Staged immediate "at" entry: 5-minute bucket, volume ≥ 3× | staged.py `find_breakout_at` | `earliest 09:45`, `at_volume_ratio 3.0` | not created before 09:45 | 09:45 | none |
| A4 | APPROACHING notice: within 0.25 ATR, volume ≥ 1.5×, needs 10 bars | staged.py `find_approaching` | `entry_timing.approaching.*` (ON since 9 Oct) | notice only, never approvable | **09:25** (replay 8 Oct: first at 09:40) | inbox row |
| A5 | Equity flash / short-term trigger on the 15-minute close | simulate.py `simulate_equity` | `equity.*` | none | **09:30** (first 15m close) | n/a |
| A6 | Intraday option families: opening range, then a 5-minute signal | options.py | `options.opening_range_minutes: 30` | not created before 09:45 | 09:45 or later | notes only |
| A7 | NIFTY 09:30 index plan | service.py `_post_index_plan` | fixed 09:30 | n/a | 09:30 | inbox `INDEX_PLAN` (watch lane) |
| A8 | **F&O ban gate.** A stock is skipped when it is banned or the list is unknown; previous-day fallback, 3 trading days. | ban_gate.py, service.py | NSE list; index exempt | **BLOCK** (fail closed, correct) | n/a | `state.ban_list` only (no per-idea row) |
| A9 | Slow-pass work order: 458 watchlist symbols, budget-bound, behind the fast lane | service.py `slow_pass` | 150 s budget, 2 history requests/s | **delay (plumbing)** | see section 2 | `detected_at` |
| A10 | Fast-pass lanes: armed symbols first, then the quote screen | service.py `_fast_lanes` | 75 s budget, `hot_atr 0.25` | delay (plumbing) | see section 2 | `timeliness` |

### B. Save and route (store.py `save_ideas`)

| # | Gate | Config | Class | Trace (after this audit) |
|---|---|---|---|---|
| B1 | Contract EXPIRED or not in today's Kite list | none | BLOCK | **was a log line only; now counted under `/monitor silenced` with reason `contract_expired` / `contract_invalid_contract` (fix F4)** |
| B2 | Equity budget | `equity_per_side_per_session: 5`, `min_equity_score: 60` | BLOCK | `idea_notify_log`; **now listed one by one (fix F6)** |
| B3 | F&O count limits | `fno_count_limits: false` → caps off | none today | n/a |
| B4 | Duplicate option: same underlying, CE/PE and session, another family | none | BLOCK | notify log; **owner rule fixed (F3)** |
| B5 | Incoherent levels (T-335) | none | BLOCK | notify log `levels_invalid` |
| B6 | Past-session or late-replayed event (T-365) | live_session | BLOCK (correct) | `REPLAYED_INTO_LIVE` on the event |
| B7 | Stored idea already finished / conflict / behind | none | BLOCK new events (correct) | counters |
| B8 | Backtest gate | `risk.yaml backtest_gate.mode: shadow` | **none in shadow** (verdict shown only); enforce would HOLD as `HELD_BACKTEST` | payload `backtest_gate` |
| B9 | IDEA_CANCELLED or IDEA_WITHDRAWN | none | HOLD (`ALERT_ONLY` notice); earlier rows LAPSE | yes |

### C. Approval queue (router.py `annotate_gate`, monitor.py; recomputed on every read with the clock "now")

| # | Gate | Config | Class | Earliest / effect |
|---|---|---|---|---|
| C1 | `opening_window` | `opening_session_no_trade_minutes 15` from 09:15 | HOLD (card under Blocked, overridable) | PASS from **09:30**. No staged or equity entry exists before 09:30, so in practice this blocks nothing. |
| C2 | `last_entry_time` | options `14:45`; stocks 15:00 | HOLD (Blocked) | replay 8 Oct: 4 stock NEW_IDEA after 15:00 |
| C3 | `market_session`, `expiry`, `fo_ban`, `quote_vs_levels` | non-overridable | HOLD (Blocked, never approvable) | fail closed (correct) |
| C4 | Liquidity / quote age at approval | `approval_quote.max_quote_age_seconds 60`, spread / volume / OI | refused at approval | fail closed (correct) |
| C5 | Not-approvable notices | `not_approvable_events: [APPROACHING]` | HOLD | **desk v2 showed DECIDE + Approve (server 409): fixed (F1)** |
| C6 | Lapse sweep | ACTIVATED / NEW_IDEA: bar time + 30 min; IDEA: 15:00; stock: 15:30 | HIDE from the queue (moved to Done with the reason) | Done lane shows LAPSED + note (newest 200 inbox rows) |

### D. Desk presentation and sound (alerts.yaml, desk-model.js, desk-v2.js, alerts-fx.js)

| # | Rule | Config | Class | Notes |
|---|---|---|---|---|
| D1 | Opening quiet window | 09:15–09:30 (`opening_quiet.minutes: null` → risk 15) | SILENCE (no chime, no highlight) | Ideas from 09:30 on are not affected. An APPROACHING notice at 09:25 is never chimed later. |
| D2 | New-idea sound policy | `new_idea_sound: top_ranked`, until `14:45` | SILENCE | Only index ideas and top-6 scan stocks chime; the row says "no sound: …". |
| D3 | Flood mode | `load.flood_threshold 10` per 10 min (held critical + action only) | SILENCE new-idea chime + highlight | Counts are shown; entry ideas don't count toward it. |
| D4 | Sound budget / coalescing | non-critical: 8 s gap, 6 per 5 min, same key 300 s; 5 s coalescing | SILENCE | **A second CRITICAL inside 5 s never repeated: fixed (F2).** |
| D5 | Approve lane `queue.visible_max` | 7 | HIDE (with "+N more (older)") | 8 Oct replay: ~200 entry rows in the 09:45 quarter. |
| D6 | User cap | `user_cap.default: null` | none | "+N more today (cap reached)" when set |
| D7 | Alerts feed size | `alerts_feed_size: 30` | **HIDE without trace:** a held STOP_HIT was pushed out by idea notices. **Fixed (F5).** | |
| D8 | Status chips: 2 per row | code | **HIDE:** two flags cut the BLOCKED / HELD chip. **Fixed (F7).** | |
| D9 | Held-position flash | alerts-fx `rowsFor` | **flash never reached v2 rows: fixed (F8)** | |
| D10 | Segment chip (F&O / Stocks) | default ALL | HIDE (no count for waiting / closed rows) | not fixed (minor); see section 4 |
| D11 | Done lane | newest 200 inbox rows, first 3 shown + "Show all" | HIDE beyond 200 (no count) | not fixed (minor) |
| D12 | First page load | primes "seen" | SILENCE for rows already present | by design (a reload never chimes) |
| D13 | Kept-out entries (B1/B2/B4/B5) | n/a | were counts only | **now listed with their reason under "why?" (F6)** |

**Earliest possible alert today with the current config:**
- 09:25: APPROACHING (silent until 09:30).
- 09:30: NIFTY index plan and equity NEW_IDEA.
- **09:45**: staged WATCHLIST / IDEA. ACTIVATED from 09:46.
- 09:45 or later: intraday option families.

## 2. Replay of 8 Oct 2026 through the current code (offline)

Data:
- Copies of the recorded data: 1-minute bars for 235 symbols, daily bars, the option catalogue, and 1-minute option bars of 8 Oct (148 of 181 contracts present).
- Ban list of 8 Oct.
- Script: in the agent scratchpad (`replay_0810.py`); it writes only to a temp SQLite store. No Kite, no network.

What was not covered:
- Equity ideas: only the 235 F&O stocks were replayed, not the full 458-symbol watchlist.
- Intraday option families (no 5m option bars). They produced no live ideas on 8 Oct.

**Validation:** with the 8 Oct config (count limits ON, APPROACHING OFF), the replay reproduces the live day:
- 156 / 168 WATCHLIST, 144 / 147 IDEA, 134 / 134 ACTIVATED (live / replay).
- About 8 WATCHLIST rows and about 18–24 option rows reached the inbox, both live and in the replay.

| Gate | 8 Oct with the 8 Oct config | 8 Oct with **today's** config |
|---|---|---|
| Ban gate (A8) | 4 stocks blocked (AMBUJACEM, BANDHANBNK, LICHSGFIN, SAIL) | same |
| Staged count limits (B3) | **WATCHLIST 162 kept out** (window 112, session 50), **IDEA 143 kept out** (window 93, session 50), ACTIVATED 130 (follow a kept-out idea) | **0** (limits off) |
| Equity budget (B2) | 12 of 18 kept out (min_score 8, per-side cap 4) | same 12 |
| Duplicate option (B4) | 0 | 0 |
| Contract refused (B1) | 0 | 0 |
| Levels invalid (B5) | 0 | 0 |
| Backtest gate (B8) | shadow: 0 held | shadow: 0 held |
| Risk gate time checks (C1/C2) | 4 NEW_IDEA after 15:00 (last_entry_time) | same |
| Inbox rows | ~8 WATCHLIST + 18 option + 7 stock | **162 WATCHLIST, 815 option rows** (147 IDEA, 134 ACTIVATED, 49 APPROACHING, rest lifecycle), 7 stock, 7 cancellation notices |
| First alert | stock 09:30, staged 09:45 | stock **09:30**, APPROACHING **09:40**, WATCHLIST / IDEA **09:45**, ACTIVATED **09:46** |
| 09:45–10:00 quarter | — | 107 WATCHLIST + 78 IDEA + 23 ACTIVATED + 5 APPROACHING |

**Live latency on 8 Oct** (live DB, `detected_at − bar close`, before the T-267 latency work deployed that evening):

| Kind | Median delay | 90th percentile | Slowest |
|---|---|---|---|
| Staged WATCHLIST | 134 s | 17 min | — |
| Staged IDEA | 194 s | 19 min | — |
| Staged ACTIVATED | 145 s | 8 min | — |
| **Equity NEW_IDEA** | **2.0 h** | — | **5.7 h** (09:30 bar seen at 15:12) |

Causes:
- Staged rows were slow because of fast-pass budget overrun (T-267).
- Equity rows were slow because the slow pass visits the least recently seen of 458 symbols first, in the time the fast lane leaves free (fix F9).

## 3. Code fixes made (tests fail on the old behaviour)

| # | Problem | Fix | Files | Test |
|---|---|---|---|---|
| F1 | An APPROACHING notice showed as **DECIDE with an Approve button** in desk v2; the server refuses it with 409. | Shown as a notice: chip APPROACHING, no approve, not in the decide tier. Uses `risk.yaml not_approvable_events` or the server's REFUSED reason. | desk-model.js | mia/tests/test_alert_flow_audit.js |
| F2 | A second CRITICAL (e.g. two STOP_HITs inside 5 s): its siren was coalesced away, `plays` stayed 0, and **its repeats never started**. | `armRepeats`: a critical event that did not play still gets its bounded repeats. | alerts-fx.js | test_alert_flow_audit.js |
| F3 | Duplicate-option owner was the first event of any type. An APPROACHING / WATCHLIST notice, or an idea whose own entry was kept out, **silenced a real entry of another family for the whole session**, including notices already shown. | The owner is the first **notified entry** (IDEA / NEW_IDEA / ACTIVATED). Only the duplicate's events at or after that entry are silenced. The reason names the owner. The rule itself is unchanged. | ideas/policy.py | test_silenced_visibility.py (3 tests) |
| F4 | Contract-screen refusals (EXPIRED / not in the Kite list) left **only a log line**. | Recorded in `idea_notify_log` (reasons `contract_expired` / `contract_invalid_contract`), shown on the desk line. | ideas/store.py, desk-model.js | test_contract_validity.py |
| F5 | Alerts feed = newest 30 of everything. With no F&O count limit, hundreds of lifecycle notices of ideas nobody holds **pushed a STOP_HIT on the user's own position off the desk** (chip, banner, count gone). | The size applies separately to held-position rows and to other rows. Every CRITICAL alert of today on a held position is always kept. | ideas/monitor.py | orchestrator/tests/test_alert_flow_audit.py (3 tests) |
| F6 | Kept-out entries were counts only ("N held back"). | `/monitor silenced.items`: newest 50 kept-out entries with time, type, contract and rule. The desk lists them under "why?" as "Kept for review (not sent to you)", with the remainder counted. | ideas/store.py, desk-model.js, desk-v2.js, desk-v2.css | both test files |
| F7 | Two flags (CHASE + EXPIRES TODAY) cut the row's **BLOCKED / HELD / DECIDE** chip. | The status chip always takes the second slot when it would be cut. | desk-v2.js | test_alert_flow_audit.js |
| F8 | alerts-fx flashes targeted v1 markup only: **held-position flashes never reached desk v2 rows**, nor the approve-lane row of a notice. | v2 position rows carry `data-pos`; `rowsFor` also selects `.dv-row[data-pos]` and `.dv-row[data-key="q:<event>"]`. | alerts-fx.js, desk-v2.js | test_alert_flow_audit.js |
| F9 | Equity slow pass: least recently seen first → **NEW_IDEA hours late**. | One batch quote per slow pass (≤450 symbols per request). Symbols at, beyond or within `hot_atr` of a setup trigger go right after the active ones. Order only; every symbol is still visited. If the quote fails, the old order applies. | ideas/service.py | test_alert_flow_audit.py (2 tests) |
| F10 | Staged pass dropped a stock with an **ACTIVE** staged idea when the ban status turned unknown or the stock entered the list. Its stop / target / exit events stopped. The slow pass already exempted active ideas. | A stock with an ACTIVE staged idea of today is still simulated. Any idea of a blocked stock that is not already stored is dropped, so no new entry is made (still fail closed). | ideas/service.py | test_ban_list_fail_closed.py |

Not changed (all verified correct):
- Every gate still fails closed.
- No threshold, level or config value was edited.

## 4. Thresholds that delay or hold: proposals for the user's decision (NOT changed)

| Setting | Now | Effect seen in the replay / code | Option for the user | Trade-off |
|---|---|---|---|---|
| `ideas.yaml staged.earliest` | 09:45 | First staged alert 09:45 (107 WATCHLIST + 78 IDEA in the first quarter) | 09:30 → first WATCHLIST / IDEA at 09:30 (replay: 78 WATCHLIST + 44 IDEA + 22 ACTIVATED in 09:30–09:45) | Calibrated on 15 reference events; the earlier entries are untested and fall in the opening volatility. |
| `staged.watch_hold_minutes` | 15 | With earliest 09:45 it has no extra effect after 09:30 | Keep; review only with `earliest` | Shorter holds catch more false breaks. |
| `risk.yaml opening_session_no_trade_minutes` (also the quiet window) | 15 | Blocks nothing in practice: no entry exists before 09:30 | Keep | — |
| `notifications.equity_per_side_per_session` / `min_equity_score` | 5 / 60 | 12 of 18 stock NEW_IDEA kept out on 8 Oct (now listed with their reason, F6) | No cap / lower score (replay: 21 instead of 7 reach the inbox) | Uncalibrated score; more stock alerts. |
| `alerts.yaml queue.visible_max` | 7 | ~200 entry rows at 09:45–10:00 → the newest 7 shown, "+N more (older)" | 15–20, or show all for the first 30 minutes | Screen load (ISA-18.2 flood guidance). |
| `alerts.yaml new_idea_sound` | top_ranked until 14:45 | Most stock ideas chime silently ("no sound: not top-ranked") | `all` for the demo | Burst of chimes at 09:45 (rate cap 6 per 5 min still applies). |
| Flood mode | new-idea chime and highlight off while held alerts > 10 per 10 min | Only with many held alerts | Keep | Protects attention when holding positions. |
| `monitoring.approval_lapse.after_activation_minutes` | 30 from **bar time** | A late detection shortens the approval window | Measure from `detected_at`, or 30 from whichever is later | Code change needs the user's OK (it is a rule). |
| `risk.yaml backtest_gate.mode` | shadow | No hold today | **Keep shadow for the demo**; enforce would hold most ideas (UNPROVEN families) | — |
| `entry.last_new_entry_time_ist` / stock 15:00 | 14:45 / 15:00 | 4 stock NEW_IDEA after 15:00 held | Keep | Late entries. |
| `alerts_feed_size` | 30 | Now per group (held / other), F5 | Keep | — |

Further code items:
- **Code follow-ups (not done, low risk to leave for the demo):**
  - Segment chip hides waiting and closed rows without a count (D10).
  - The Done lane drops rows beyond 200 without a count (D11).
  - `ideaSoundNote` says "top-ranked" even when the chime was then dropped by flood, the rate cap or coalescing.
  - The ban gate keeps no per-symbol record of blocked setups (only `state.ban_list`).
  - The budget is recomputed across passes, so an earlier-timed idea found late can take a slot from one already routed. This is rare with F&O limits off.
- **Plumbing to watch live today:**
  - Staged latency after T-267: target p50 within 90 s.
  - Equity latency with F9.
  - Read `/api/orchestrator/ideas/status` `timeliness` and `detected_at` in the evening.

## 5. Test runs (9 Oct, about 03:30 IST)

| Suite | Result |
|---|---|
| `node --test mia/tests/*.js` | 181 passed |
| `tests/e2e/desk-v2-ui.cjs` (WSL Playwright) | all assertions passed |
| Orchestrator pytest (`orchestrator/tests`) | 2584 passed, 25 skipped |
