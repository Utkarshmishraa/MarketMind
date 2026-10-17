# Single source of truth audit (T-904, R-109): 17 Oct 2026

**Scope:** read-only audit of the repo at `develop` `ef110f4b`. It looks for every fact (value, threshold, name map, schedule,
formula, data store or record) defined in more than one place where the copies could drift. Nothing was edited.
**Method:** literal and pattern greps over `mia/`, `aiad/`, `scripts/`, `deploy/` and the docs, plus reads of each copy.
The highest-risk items were re-checked by direct read; they are marked **(verified)**.
Paths are relative to `mia/` unless they start with `docs/`, `scripts/`, `deploy/`, `tests/`, `aiad/` or a root file.
Line numbers are as of `ef110f4b`.

**Counts:**
- 56 entries in total: 55 duplicated facts, plus D-56, which is noted only as not a duplicate to fix.
- 32 have copies that DISAGREE today (D-01 to D-32).
- 17 have some guard test:
  - 6 are fully guarded (D-50 to D-55).
  - 11 are only partly guarded: the test pins one family of copies, or pins a literal rather than the home.
- 13 agree but have no guard at all.

**Legend:**
- **AGREE / DISAGREE:** whether the copies hold the same value today.
- **Guard:** an existing test that pins the copies together.
- **Proposed guard:** the test to add when the fact is consolidated.
- **Home:** the one place the fact should live. Every other copy reads it, through an import, a config key or an API field.

Ranking puts disagreeing copies that affect trading data or what the trader sees first. Then come disagreeing process and
records, then agreeing copies that have no guard.

---

## Part 1: Ranked list

| # | Fact | Copies | State | Trading impact | Guard today |
|---|---|---|---|---|---|
| D-01 | Index name / alias maps (FINNIFTY missing) | about 20 | DISAGREE | FINNIFTY signals routed to the wrong root | none for parity |
| D-02 | Last new entry time (risk.yaml `INDEX.close` vs the parser in risk.py) | 4 | DISAGREE | PAST_ENTRY_CUTOFF never fires in RiskEngine | none |
| D-03 | Alert tiers / alert types (alerts.yaml vs alerts-fx, fallbacks, retired lists) | 8 | DISAGREE | TIME_EXIT / EXPIRY_EXIT get no sound or banner | partial |
| D-04 | PCR band 1.2/0.8 inclusive vs 1.2/0.7 strict | 6 | DISAGREE | Desk and Market Insight label the same PCR differently | per family only |
| D-05 | Session close / length after the CAS change (15:30 / 375 min literals) | about 20 | DISAGREE | F&O exits 15:31-15:39 rejected; the watchdog may restart services before the 15:40 F&O close; volume pace off by 4 % | partial (services only) |
| D-06 | Strike step (100-point rule hard-coded; fallback 50) | 4 | DISAGREE | Wrong first ITM/OTM for NIFTY (step 50) | none |
| D-07 | Supertrend on the desk chart overlay | 5 | DISAGREE | Desk line differs from the server signal | client v2 only |
| D-08 | Stale / freshness limits (labels.js 120 vs shared 180; 45; 60) | 10+ | DISAGREE | Fresh data shown as stale, or the reverse | partial |
| D-09 | Option / futures charges formula (7 copies) | 7 | DISAGREE | Net P&L / budget differ by rounding, IPFT, BSE, slippage | partial |
| D-10 | NIFTY 50 constituents and sector map | 6 | DISAGREE | Stale symbols (TATAMOTORS, WIPRO…) in fallbacks and sectors | none |
| D-11 | Expiry weekday fallback (Tuesday for all history) | 3 | DISAGREE | Backtests before Sep 2025 use the wrong expiry if the key is lost | config path only |
| D-12 | Trading-day logic (market_calendar.json parsed in 11+ places) | 11+ | DISAGREE (semantics) | Unverified year / pending special session not fail-closed | partial |
| D-13 | Sessions-to-expiry convention (client counts both ends) | 4 | DISAGREE | DTE off by one between client and server | pins each convention |
| D-14 | Max pain (4 implementations) | 4 | DISAGREE | Different strike on missing OI / ties | none for parity |
| D-15 | Implied volatility / theta solvers | 3 + 2 | DISAGREE | IV percent vs fraction; theta sign | bs_price partly |
| D-16 | RSI on a flat window / EMA seed in athena market_data_service | 9 | DISAGREE | 100 vs NaN; EMA up to 32 pts off | partial (t369) |
| D-17 | R multiple / reward-risk | 8 | DISAGREE | Rounding, basis and signed risk differ | Tracker only |
| D-18 | Client P&L recompute (kiteBreakdown) | 2 | DISAGREE | Unrealised P&L from avg_price, not FIFO | none |
| D-19 | Time fallbacks (14:30 last option signal; 15 min opening; LAST_15 / 30) | 6 | DISAGREE | Stale fallbacks if config keys go missing | none |
| D-20 | Insight buildup_materiality mode fallback | 2 | DISAGREE | Different buildup votes if the yaml is unreadable | none |
| D-21 | Index display names | 4 | DISAGREE | "Fin NIFTY" / "NIFTY FINANCIAL SERVICES" / "NIFTY FIN SERVICE" | none |
| D-22 | Index-underlying membership sets | 17 | DISAGREE | BANKEX / spot names missing in some gates | none |
| D-23 | Idea entry-event sets | 6 | DISAGREE | WATCHLIST counted in one place only | none |
| D-24 | Daily bars stored in 7 places; the Athena day JSON has 3 writers | 7 | DISAGREE (unreconciled) | Charts vs engine vs backtest bars can differ | none |
| D-25 | Holidays-per-year approximation | 1 vs calendar | DISAGREE (15 vs 16) | Wrong fetch window estimate | none |
| D-26 | Change-freeze window (ops.conf vs defaults and text) | 10 | DISAGREE (defaults / text) | Fallback 08:30 if ops.conf lacks the key | partial |
| D-27 | Agent / process records (task store, branches, trackers, nested rules) | 9 docs | DISAGREE | Agents follow contradicting rules | none |
| D-28 | Lot-count math (qty / lot without a multiple check) | 4 | DISAGREE | Fractional lots shown | none |
| D-29 | BSE root sets (SENSEX50 treated three ways) | 3 | DISAGREE | BFO routing / charges for SENSEX50 | none |
| D-30 | Age text formatting (9 formatters) | 9 | DISAGREE (format) | "Ns" vs "N s", 90 vs 120 s cut-offs | none |
| D-31 | VWAP reset scope | 6 | DISAGREE (scope) | Multi-session input gives a different VWAP | none |
| D-32 | Exchange-set names (DERIVATIVE_EXCHANGES differ by design) | 4 | DISAGREE (same name) | Confusion only | none |
| D-33 | Opening-range end 09:45 hard-coded vs `opening_range_minutes` | 4 | AGREE | Silent drift if the yaml changes | none |
| D-34 | Option tick 0.05 | 8 | AGREE | Silent drift | none |
| D-35 | Approval quote age / freshness 60 s | 7 | AGREE | Silent drift; tracker_quotes is hard-coded | none |
| D-36 | Signal window / time exit 14:30 | 5 | AGREE | Silent drift | none |
| D-37 | Risk-free rate 0.052 | 7 | AGREE (one 0.0 fallback) | — | literal-pinned |
| D-38 | Wilson z 1.96 | 6 | AGREE | — | none |
| D-39 | Volume ratio 1.5x / 3.0x keys and athena literals | 9 | AGREE | — | registry only |
| D-40 | Alert grouping 300 s / monitor poll 15 s JS fallbacks | 8 | AGREE | — | none |
| D-41 | desk_watch DEFAULTS vs alerts.yaml desk_watch | 2 | AGREE | — | none |
| D-42 | market_context / insight_signals DEFAULTS vs yaml | 2+2 | AGREE (except D-04, D-20) | — | partial |
| D-43 | Kite spot-name full maps | 9 | AGREE | — | symbol-format only |
| D-44 | Scanner tag text maps | 2 | AGREE | — | none |
| D-45 | Research / staged family lists | 7 | AGREE | — | none |
| D-46 | Black-Scholes price (4 copies) | 4 | AGREE | — | 2 of 3 pairs |
| D-47 | Service URLs / ports and env-var names | 25+ | AGREE (names differ) | — | none |
| D-48 | Charges wording in client teaching text | 2 | AGREE | — | none |
| D-49 | Session open 09:15 literals | 25+ | AGREE | — | ratchet (services) |
| D-50 | Expiry-day holiday shift (engine vs validation) | 2 | AGREE | — | **guarded** |
| D-51 | Expiry weekday config vs settings registry | 2 | AGREE | — | **guarded** |
| D-52 | settings_registry defaults vs yaml values | ~220 | AGREE | — | **guarded** (working example) |
| D-53 | Supertrend server vs client chart-v2 | 2 | AGREE | — | **guarded** (working example) |
| D-54 | Insight PCR band service vs yaml vs page | 3 | AGREE | — | **guarded** |
| D-55 | Equity costs / option unit costs (validation vs backtest) | 2 | AGREE | — | **guarded** |
| D-56 | Docker build contexts (`deploy/docker/.docker-context/<sha>/`) | 2 snapshots | n/a | none (gitignored build artefacts) | n/a, not a duplicate to fix |

---

## Part 2: Detail (disagreeing, trading data first)

### D-01 Index name / alias maps: FINNIFTY missing in the alias maps (verified)
The live engine trades FINNIFTY since T-896. Its home list and full maps include it:
- `config/signal_engine.yaml:13` `indices: ["NIFTY 50","NIFTY BANK","NIFTY FIN SERVICE"]`
- `signal_engine/collector.py:90` `_INDEX_FUT_NAME` (same 3)

Partial alias maps know only NIFTY and BANKNIFTY:

| Location | Value |
|---|---|
| `orchestrator/signal_router.py:53-54` `INDEX_ROOTS` | NIFTY / "NIFTY 50" / NIFTY_50, BANKNIFTY / "NIFTY BANK" / NIFTY_BANK. **`root_for("NIFTY FIN SERVICE")` (:169-174) returns "NIFTY FIN SERVICE", not FINNIFTY**, so the catalogue lookup at :313 misses |
| `orchestrator/signal_router.py:55` `INDEX_LABELS` | NIFTY, BANKNIFTY |
| `orchestrator/premarket_plan.py:26` `SCANNER_INDEX_NAMES` | NIFTY, BANKNIFTY |
| `orchestrator/premarket_plan.py:28` `DAILY_SYMBOLS` | NIFTY→NIFTY_50, BANKNIFTY→BANKNIFTY (store keys) |
| `config/selection.yaml:17` `symbol_aliases` | NIFTY, BANKNIFTY |
| `orchestrator/dashboard/desk-model.js:700` `UNDERLYING_ALIAS` | 'NIFTY 50', 'NIFTY BANK', 'NIFTY_50' (no FIN SERVICE, MID SELECT or NIFTY_BANK) |
| `orchestrator/ideas/levels.py:217` `INDEX_DAILY_KEYS` | {"NIFTY 50":"NIFTY_50"} only. "NIFTY BANK" falls through, but the store key is "BANKNIFTY" |
| `orchestrator/ideas/card_risk.py:20`, `ideas/backtest_gate.py:41` `INDEX_DAILY` | NIFTY only |
| Inline NIFTY-only ternaries | `replay_lab/backtest/engine.py:273`; `ideas/service.py:513,955,998`; `ideas/staged.py:510`; `replay_lab/staged_replay.py:44,48,100`; `nifty_context.py:103`; `desk_watch_router.py:166`; `dashboard/related-charts.js:73` |

Full maps that AGREE with each other (see D-43): `market_contracts/kite_names.py:32-34` `INDEX_SPOT_NAMES`, whose
comment at :30 admits it duplicates `config/backtest.yaml:71-72`.
- **Impact:** FINNIFTY signals and legs get the wrong root, label and daily key. Each new index has to be added in about 20 places.
- **Home:** `market_contracts/kite_names.py`. It should hold one table per underlying: spot name, Kite token, daily store
  key, provider key (`NSE:`), exchange, display name, and is_index. Python imports it. `backtest.yaml` `fetch.index_symbols`,
  `selection.yaml` `symbol_aliases` and `instruments.yaml` `zerodha_symbol` / `insight_symbol` are deleted or generated from it.
  JS gets it from an API field, `/api/orchestrator/config` → `index_names`. The desk reads the payload, and the client
  reads it via `server-config.js`.
- **Guard:**
  1. A parity test that every alias map used in code equals a projection of `INDEX_SPOT_NAMES`.
  2. A literal grep test: `"NIFTY FIN SERVICE"`, `"NIFTY BANK"`, `"NIFTY_50"` and `"NSE:NIFTY 50"` may appear only in
     `kite_names.py`, the yaml it documents, and tests.
  3. A regression test: `root_for("NIFTY FIN SERVICE") == "FINNIFTY"`.

### D-02 Last new entry time: config anchor not parsed by RiskEngine (verified)
- `config/risk.yaml:27` `last_new_entry_time_ist: "INDEX.close"` (an anchor resolved per day).
- `orchestrator/risk.py:241-250`: `entry.get(..., "14:45")`, then `map(int, cutoff_str.split(":"))`. The value
  "INDEX.close" raises ValueError, and that error is swallowed by `except ValueError: pass`. **PAST_ENTRY_CUTOFF never fires in
  `RiskEngine`** (used by `pipeline.py`).
- `orchestrator/ideas/risk_gate.py:238-245` resolves the anchor correctly (ideas path). So there are two readers with two
  behaviours.
- `replay_lab/tools/target_exit_study.py:66` `CUTOFF_RISK = "14:45"` (stale copy); `trade_tracker/analytics.py:36` late_day "14:45".
- **Impact:** a fail-open entry cutoff in the signal pipeline. This silent catch is the anti-pattern CLAUDE.md forbids.
- **Home:** `market_schedule.resolve_time(spec, day)`. risk.py should call it, the same way risk_gate.py does, and fail CLOSED on an
  unresolvable value.
- **Guard:**
  1. A test that runs RiskEngine at 15:20 IST on a CAS-era day and asserts PAST_ENTRY_CUTOFF.
  2. A grep test: no `"14:45"` literal outside tests.

### D-03 Alert tiers and alert types (verified for fx and alert_acks)
- **Home today:** `config/alerts.yaml:22`
  - critical = STOP_HIT, TRAILING_STOP_HIT, PLAN_EXIT_REACHED, TIME_EXIT, EXPIRY_EXIT
  - action = :24-28
- `orchestrator/dashboard/alerts-fx.js:65-73` `alert_types`: **TIME_EXIT and EXPIRY_EXIT have no mapping**, so the lookup at
  :125 finds nothing and there is no sound or banner. STOP_TO_COST and LIMIT_STOP_ADVISED (action tier) are also unmapped.
  This needs a browser check to confirm the effect, but the lookup path shows no fallback.
- `orchestrator/alert_acks.py:54`: when the tier config is unreadable it falls back to {STOP_HIT, LIMIT_LOSS_EXIT, EXIT,
  DAILY_LIMIT_HIT}. That list holds retired types and is missing TRAILING_STOP_HIT, PLAN_EXIT_REACHED, TIME_EXIT and EXPIRY_EXIT.
- Regex fallback tiers `desk-model.js:73-82` `tierOfAlert` and `alerts-panel.js:25-26` `CRITICAL_RE` / `ACTION_RE` (two
  identical copies):
  - EARLY_EXIT_WARNING and PLAN_EXIT_NEAR come out critical (yaml: action).
  - WATCH_LOST and STOP_TO_COST come out info (yaml: action).
- Retired lists:
  - `desk-model.js:88-89` `RETIRED_ALERT_TYPES` (6 types)
  - `trade_tracker/personal_trades.py:51-52` `LEGACY_EVENT_TYPES` + `RETIRED_EVENT_TYPES`
  - client `lib/personal-trades.js:469`
  - They differ: DAILY_LIMIT_NEAR and DAILY_LIMIT_HIT are only on the desk. LIMIT_STOP_ADVISED is retired in the Tracker but
    still in the alerts.yaml action tier.
  - `alerts-fx.js:129` still treats `/^DAILY_(LIMIT|BUDGET)/` as held.
- Exit-event regexes: `desk-model.js:1252` `EXIT_RE`, `desk-review.js:107` `EXIT_EVENTS` and `desk-model.js:1870` `CARRY_ENDED`
  agree.
- **Existing guards:**
  - `tests/test_t341_alerts_fx.js:210-237` checks only 5 types against the yaml.
  - `tests/test_t890_retired_alerts.js:10-14` pins a literal list, not the Tracker's list.
- **Impact:** a CRITICAL exit on a held idea can be silent. Tiers on the desk differ from the server whenever the regex
  fallback runs.
- **Home:** `config/alerts.yaml` for tiers and the retired list. Add a `retired:` key there, and the Tracker reads it. The
  desk receives the tiers in the alerts payload (`tier` per alert), so it needs no regex fallback. The fallback of alert_acks
  becomes "every type is critical" (fail closed).
- **Guard:**
  1. A JS test: every type in each yaml tier has an `alert_types` entry, or is listed in a yaml `silent:` key.
  2. A Python test: the alert_acks fallback is a superset of the yaml critical tier.
  3. A test: desk RETIRED equals the Tracker retired list equals the yaml `retired`.

### D-04 PCR band (verified)

| Location | Bullish | Bearish | Comparison |
|---|---|---|---|
| `insight_data/signals.py:61` `PCR_BAND` (+ :75 DEFAULTS) | 1.2 | 0.8 | inclusive `>=` / `<=` (:742-743) |
| `config/insight_signals.yaml:45-46` | 1.2 | 0.8 | — |
| client `components/market-insight/lib/labels.js:53` `PCR_BAND` | 1.2 | 0.8 | inclusive (:59-60) |
| `config/market_context.yaml:23-25` | 1.2 | **0.7** | — |
| `orchestrator/market_context.py:41` DEFAULTS; `pcr_band` :81-91 | 1.2 | **0.7** | **strict `>` / `<`** |
| `orchestrator/dashboard/context-panel.js:103` | prints the payload | | — |

A third, unrelated per-strike band: `writer_ratio` 1.15 (`insight_signals.yaml:60`, `signals.py:83`, `atm_api.py:112,128`).
- **Impact:** a PCR of 0.75 is BALANCED on the Desk / pre-market plan and "Call OI heavier" on Market Insight. A PCR of exactly
  1.2 is bullish on one and balanced on the other. Both are labelled UNCALIBRATED, but they disagree with each other.
- **Guard today:** `insight_data/tests/test_t898_insight_truth.py:85-93` and `client/tests/t898-insight-truth.test.jsx:75` pin
  the Insight family (D-54). `orchestrator/tests/test_market_context.py:297/301` pins 1.2/0.7 as literals. Nothing reconciles
  the two families.
- **Home:** one `pcr_band` block, with an inclusive or strict rule chosen by the lead. Put it in `config/insight_signals.yaml`;
  market_context.yaml then drops its `pcr:` and market_context.py reads `insight_signals.load()["votes"]`. Better still,
  market_context takes the band from the Insight payload (`signals_api.py:220` already sends it).
- **Guard:** a test that `market_context.pcr_band(x)` and `signals.vote_band(x)` give the same side for x in
  {0.69, 0.7, 0.75, 0.8, 1.2, 1.21}. Also a grep test: no `pcr:` block in market_context.yaml.

### D-05 Session close / length after the CAS change (3 Aug 2026)
The home is `config/session_schedule.yaml:58-104` (CAS era):
- CM_CAS continuous 09:15-15:15
- INDEX continuous 09:15-15:15
- **FO continuous 09:15-15:40**
- official close 15:35 / 15:40

Copies still on 09:15-15:30 / 375 minutes:

| Location | Value | Effect |
|---|---|---|
| `orchestrator/ideas/equity.py:266` `SESSION_MINUTES = 375` (verified) | 375 | Volume-pace share for equity triggers; CM_CAS is 360 min. Allowlisted in `test_t360_session_schedule.py:216` "for the lead" |
| `scripts/watchdog-lib.sh:52-56` `in_market_session` (verified) | 915-1530 | The watchdog no longer protects services 15:31-15:40 while F&O still trades. Pinned to the old value by `tests/ops/test_watchdog_lib.sh:61-64` |
| client `components/ManualTradeJournal.jsx:134,175,179,210,251,292,294` | 09:15-15:30 | **Rejects a real F&O exit at 15:31-15:39** |
| client `components/personal-v2/PersonalTradesV2.jsx:97,147-148` | afterClose >= 15:30 | Shows "closed" while F&O trades. Pinned by `personal-trades-v2.test.jsx:377` and the e2e test `personal-trades-v2-layout.spec.ts:215` |
| client `shell-v2/model.js:164`, `market-insight/lib/labels.js:146` | "closed · last 15:30" | Wrong label. Pinned by `shell-v2.test.jsx:281`, `market-insight-lib.test.js:122` and e2e `t628-…spec.ts:44` |
| client `HeaderStatus.jsx:25-26` | 555..930 min | Clock fallback |
| client `portfolio/PortfolioPage.jsx:41-47` | 9.25..15.5 h, no holidays | Open / closed badge |
| client fallbacks `market-insight/v2/ContextBand.jsx:17`, `StrikeLabTab.jsx:130` | '15:30' | Used only when config is missing |
| `scripts/session_report.py:732,1277,1295` | slots to 15:30, 375, ≤15:29 | Session report misses 15:30-15:39 F&O snapshots. Pinned by `tests/ops/test_session_report_leading.py:27,51` |
| `scripts/crash_report_wsl.sh:10`, `scripts/Collect-CrashReport.ps1:9,91,120` | 09:15-15:30 | Diagnostic window. Pinned by `tests/ops/test_crash_report.py:59` |
| `replay_lab/backtest/engine.py:55` `SESSION_CLOSE` | 15:30 | Unused (dead) |
| "day": 375 placeholders: `orchestrator/candles.py:43`, `ideas/router.py:505,512`, athena `chart_history_service.py:60,625` | 375 | Interval size |
| `config/signal_engine.yaml:31` `idle_after: "15:40"` | 15:40 | Agrees with FO but is not an anchor |
| `orchestrator/dashboard/replay-view.js:69` | comment only, "15:30 close" | — |

AGREE but not era-aware:
- `nifty_context.py:30` (15:15)
- `OiAnalyticsTab.jsx:14,46,92` (axis to 15:40)
- the 15:35 recorder stop (`batch_scheduler/loop.py:42`, `live_session_recorder.py:186`, athena `session_controller.py:80,84`)

**Existing guards:**
- `orchestrator/tests/test_t360_session_schedule.py:209-241` (no new 15:30 / 375 in mia Python)
- `orchestrator/tests/test_t492_session_time_literals.py:18-40` (count ratchet over services)
- `client/tests/dashboard-v2.test.jsx:56-62` (dashboard-v2 only)

These exclude the client outside dashboard-v2, `scripts/`, `replay_lab/` and yaml.
Several tests pin the **old** value: watchdog, session_report, crash report, PersonalTradesV2, the labels. They must change with
the fix; they are not a reason to keep the value.

- **Home:** `session_schedule.yaml` via `market_schedule.py`. Shell reads it through `scripts/mm_policy.py` (it already reads the
  calendar). The client reads it through `server-config.js` → `schedule.js`, as dashboard-v2 already does.
- **Guard:** extend the t360 guard to `scripts/`, `replay_lab/` and `athena/app/client/components/**`: no `15:30`, `1530`,
  `930` (min), `15.5` or `375` outside an allowlist with reasons. Each ticket also updates the old-value tests in its own commit.

### D-06 Strike step
- **Home:** `config/instruments.yaml:19,34,49,64,84` (NIFTY 50, BANKNIFTY 100, FINNIFTY 50, MIDCPNIFTY 25, SENSEX 100), overridden
  live by the Kite contract facts.
- `orchestrator/ideas/staged.py:238` `c.strike % 100 == 0` and :183 "100-point". This rule is hard-coded for the index first
  ITM/OTM choice. It is documented only in comments at `config/ideas.yaml:119,124`, and NIFTY's 50 step is ignored.
- `insight_data/chain.py:260` fallback `or 50`. This is wrong for BANKNIFTY / SENSEX when Kite returns fewer than 2 strikes.
- `replay_lab/tools/user_conditions_study.py:650` `or 50.0`.
- **Impact:** the contract chosen for a staged index idea.
- **Home:** a `staged.strike_round` key in ideas.yaml (if the 100-point rule is intended, cite its source per D-004). The step comes
  from contract facts, with no numeric fallback: if it is missing, fail closed.
- **Guard:** a test that staged picks for NIFTY use `instruments.yaml` / contract facts. Also a grep test: no `% 100` or `or 50` on
  strikes outside the home.

### D-07 Supertrend on the desk overlay

| Location | Status |
|---|---|
| `orchestrator/indicators.py:171` `supertrend_series` | **home** (Wilder ATR, SMA seed incl. TR0, flip on current band, values from 2n) |
| client `components/chart-v2/indicators.js:118` | AGREE, guarded by `client/tests/chart-v2-supertrend.test.js` (D-53) |
| `orchestrator/dashboard/dashboard.js:574` `MIA_OVERLAYS.supertrend` (verified) | **DISAGREE:** ATR seeded on TR[1..n], the trend starts UP with no close test, output from index n. Live desk chart (`ideas-view.js:387,696`) |
| client `lib/chartIndicators.js:31` | DISAGREE, **dead**. Only `istTickFormatter` is imported. Its comment falsely claims parity |
| athena `services/holding_analysis_service.py:283` `_supertrend` | DISAGREE: period 10, ratchets unconditionally, `_atr` crashes when n < period |
| `replay_lab/tools/user_conditions_study.py:172` | TradingView reference; direction compared by `orchestrator/tests/test_t875_supertrend.py` |

- **Impact:** the desk draws a Supertrend whose early values and first direction differ from the server field on the same card.
- **Home:** the server series. The desk should draw `option_charts.py`'s series from the payload, or the desk overlay is
  replaced with a port pinned by the chart-v2 fixture.
- **Guard:** run the existing chart-v2 parity fixture against the desk overlay too. Delete `lib/chartIndicators.js` `supertrend` /
  `ema` / `OVERLAYS`.

### D-08 Stale / freshness limits
- `config/market_context.yaml:18` `stale_after_seconds: 180` is "the ONE shared limit" for Market Insight. It is read by
  `market_context.py:309,329,444` and client `market-insight/lib/context-config.js:45`.
- Client `market-insight/lib/labels.js:16` `STALE_AFTER_SECONDS = 120` is the default of `dataState()` (:133) and of
  `StaleAfterContext` (`ui.jsx:10`). **DISAGREE.** It is partly guarded: `market-insight-v2.test.jsx:216` only bans the import in v2 files.
- `orchestrator/dashboard/scanner-panel.js:16`, `picks-panel.js:18` `STALE_AFTER_S = 45`. These are JS-only, while
  `signal_engine.yaml:64` scanner `max_tick_age_s` is 120.
- `orchestrator/tracker_quotes.py:26,58`: hard-coded `> 60` / `<= 60` (D-35).
- Separate, agreeing pairs: `insight_signals.yaml:15` / `signals.py:67` 120; `aiad/src/aiad/intelligence/market.py:25` 120;
  `ideas.yaml:236` monitoring 120 / `desk_watch_router.py:120,125` (client side guarded by `chart-v2.test.jsx:28,249`,
  `dashboard-v2.test.jsx:29`).
- **Impact:** the UX acceptance check "can tell fresh from stale" gives different answers on different panels for the same quote age.
- **Home:** one `freshness:` block per data kind (quote, chain, scanner tick) in its service yaml, sent in the payload. The client
  reads the payload value, with no literal default.
- **Guard:** a grep test: no `STALE_AFTER` numeric literal in client or desk JS. Also a parity test that labels.js reads context-config.

### D-09 Charges formula (7 implementations)
The home of the rates is `config/costs.yaml`: brokerage 20 x 2 (:30-31), STT 0.15 (:36), txn 0.03553 (:45), GST 18 on
[brokerage, exchange, sebi, ipft] (:57-58), futures IPFT (:113).

| Implementation | Reads `gst.applies_to` | BSE | Slippage | Rounding |
|---|---|---|---|---|
| `replay_lab/outcomes.py:45` `costs_for` | yes | **no** | yes | rounded total of unrounded parts |
| `trade_tracker/fills_basis.py:341` `charges` | **hard-coded (:368)** | yes | no | sum of rounded parts, DP included |
| `orchestrator/option_guide.py:176,192-199` | **hard-coded** | yes | no | unrounded |
| `orchestrator/daily_budget.py:56,68-74` | **hard-coded** | yes | no | rounded |
| `orchestrator/risk_budget.py:142-148,154` | **hard-coded** | via daily_budget | no | — |
| `signal_engine/validation.py:190` `option_costs`, :69 `equity_costs` | yes | — | — | not rounded |
| `replay_lab/backtest/engine.py:583-604` futures / equity | — | — | — | **drops IPFT**; GST on brokerage + exchange + sebi only |

Silent `0.0` fallbacks for every rate (a missing key means free trading):
- `fills_basis.py:319-337`
- `outcomes.py:55-63`
- `validation.py:195-205`
- `engine.py:592-604`

**Guard today:** `signal_engine/tests/test_validation.py:21,24,98` and `test_variants.py:126` (validation vs outcomes /
backtest; see D-55). The other 4 copies have no guard.
- **Home:** one `costs.py` module (`charges(legs, segment, exchange)`) with a missing key = error. Replay adds its slippage on top.
- **Guard:** a parity test over a fixture trade set, NSE and BSE, option and future. All callers must equal `costs.charges` to the
  paisa. Also a grep test: no `0.18`, `18 /` or `applies_to`-free GST sum outside the home.

### D-10 NIFTY 50 constituents and sector map
- **Home:** `config/nifty50_constituents.json` (official NSE list, read through `index_constituents.py:25`).

| Copy | State |
|---|---|
| `orchestrator/instruments.py:25-39` `_NIFTY50_FALLBACK` | AGREE 50/50 |
| `config/instruments.yaml:145+` `nifty50_constituents` | **stale**: has BPCL, BRITANNIA, DIVISLAB, HEROMOTOCO, INDUSINDBK, LTIM, TATAMOTORS, WIPRO; lacks BEL, BSE, ETERNAL, INDIGO, JIOFIN, MAXHEALTH, TMPV, TRENT. **Still used** as the fallback in `insight_data/chain.py:33` |
| `config/instruments.yaml:91-141` `nifty50_sector_map` | stale symbols, and a different sector vocabulary ("Capital Goods" for NTPC / POWERGRID / ADANIPORTS; "Energy" vs "Oil Gas & Consumable Fuels") |
| athena `services/nifty50_universe.py:6` `NIFTY50_SYMBOLS` (verified) | stale: has HEROMOTOCO, INDUSINDBK, WIPRO; lacks BSE, INDIGO, TMPV |
| athena `ticker_intelligence_service.py:25-48` `_NSE_SECTOR_MAP` | own vocabulary; TATAMOTORS, ZOMATO, LTIM |
| athena `market_config.py:97-140` `_STATIC_SECTOR_BENCHMARKS` | own vocabulary |
| client `dashboard-v2/parts.jsx:362-366` `SECTOR_LABELS` | JSON vocabulary, missing Power / Services / Consumer Services / Capital Goods |

- **Impact:** when the JSON is unreadable, the fallbacks show a constituent list that is two rebalances old. Sector groupings differ
  between the dashboard and Athena.
- **Home:** the JSON. Delete both yaml blocks. Athena imports from `index_constituents` (or the Insight API).
- **Guard:** a test that every in-code constituent or sector list equals the JSON, or does not exist. The existing
  settings-registry test will flag the deleted yaml keys.

### D-11 Expiry weekday fallback
- **Home:** `config/backtest.yaml:109` `expiry_weekday: [{2000-01-01: 3 (Thu)}, {2025-09-01: 1 (Tue)}]`. It agrees with
  `settings_registry.yaml:3407-3411` (guarded, D-51).
- `replay_lab/backtest/engine.py:103` and `signal_engine/validation.py:117` fall back to `[{"from":"2000-01-01","weekday":1}]`,
  which is Tuesday for all history. **DISAGREE** before Sep 2025.
- Client `market-insight/v2/model.js:118-124` detects only a one-day holiday shift (pinned `market-insight-v2.test.jsx:230`).
- **Home:** the yaml. Remove the code fallback: a missing key is an error.
- **Guard:** a test that the loader raises when the key is absent, and a grep test for `"weekday": 1` literals.

### D-12 Trading-day logic (calendar parsed in 11+ places)
- **Home:** `market_schedule.py:562` (+ :378-380: an unverified year or a pending special session gives UNVERIFIED, fail closed).
- Independent parsers of `config/market_calendar.json`:
  - `orchestrator/option_guide.py:68-70,97`, `desk_day.py:93-108`, `ideas/event_check.py:63`, `premarket_plan.py:196-207`,
    `settings_overview.py:298-306`: no year check, ignore the pending special session.
  - `ideas/monitor.py:155-160`: a special session counts as a non-trading day.
  - athena `market_state_service.py:63-75`: returns True on a year mismatch (documented polling gate; pinned
    `test_ticker_scanner_session_gate.py:25`).
  - `insight_data/chain.py:36-38`, `session.py:80-105`, `signal_engine/service.py:58-63`, `trade_tracker/personal_trades.py:152,174`,
    `market_observability/archive.py:237,299`, `replay_lab/tools/vix_history.py:42,107`, `batch_scheduler/jobs.py:141`,
    `scripts/mm_policy.py:59-94`, `scripts/watchdog-lib.sh:58-66`, `scripts/MarketMind-Policy.ps1:31`, client `app/chart/layout.jsx:5`.
- **Impact:** on 1 Jan 2027, before the 2027 list is loaded, the copies without a year check treat every weekday as a trading day.
  The home says UNVERIFIED.
- **Home:** `market_schedule.is_trading_day(date) -> TRUE | FALSE | UNVERIFIED`. Shell and PowerShell go through `mm_policy.py`.
- **Guard:** a grep test: `market_calendar.json` may be opened only in `market_schedule.py`, `mm_policy.py` and tests.

### D-13 Sessions-to-expiry convention
- Home `market_schedule.py:501-524` and `option_guide.py:101` count after today, up to and including expiry.
- Client `market-insight/v2/model.js:106-111` and `session-v2/model.js:225-233` count both ends ("incl. today"): +1.
  Each is pinned to its own convention (`market-insight-v2.test.jsx:236`).
- **Home:** the server sends `sessions_to_expiry` in the payload. The client prints it without recomputing.
- **Guard:** a test that the client uses the payload field (no `tradingSessions` / `tradingDaysTo` function).

### D-14 Max pain (4 implementations)
| Implementation | Missing OI | Ties |
|---|---|---|
| `insight_data/options.py:143` | strike dropped | first in row order |
| `insight_data/signals.py:299` | strike dropped | lowest strike |
| `orchestrator/market_context.py:143` (fallback when Insight sends none, :347) | OI = 0, strike kept; needs ≥ 3 rows | lowest strike |
| athena `engines/max_pain.py:25` | per option | lowest strike |

- **Home:** `insight_data/options.max_pain`, with an explicit tie rule. market_context uses the Insight field only; with no field it
  shows "unavailable" rather than recomputing.
- **Guard:** a parity fixture with missing OI and a tie, run against all remaining implementations.

### D-15 IV and theta
- IV: `insight_data/options.py:54` returns a percent at 2 dp, bracket [0.005, 5]. `orchestrator/ideas/options.py:37` returns a
  fraction, unrounded, bracket [0.01, 3] (also `replay_lab/selection/features.py:118`).
- Theta: `option_guide.py:150` is analytic and negative per day. `insight_data/signals.py:509` is a one-day finite difference and positive.
- `bs_price` agrees across 4 copies (D-46). `insight_data/options.py:46` has no `years <= 0` guard.
- **Home:** one `option_math.py` (bs_price, implied_vol, delta, theta) with the unit stated in the name (`iv_frac`).
- **Guard:** a parity test over an (S, K, T, price) grid. Any other `def implied_vol` / `def bs_price` fails a grep test.

### D-16 RSI flat window, EMA seed
- Flat RSI window:
  - returns 100: `orchestrator/indicators.py:267`, `signal_engine/indicators.py:69`, `ideas/series.py:75`
  - returns NaN: athena `wilder_indicators.py:38`, `holding_analysis_service.py:203`, client `chart-v2/indicators.js:59`
  - mixed: `insight_data/signals.py:158`
- EMA: athena `market_data_service.py:92,122` use pandas `ewm(adjust=False)` (first-value seed, up to 32 NIFTY pts off per T-369).
  The MACD signal seed differs between `ideas/series.py:102` and `holding_analysis_service.py:225`.
- **Guard today:** `orchestrator/tests/test_t369_indicators.py` (3 Python copies), athena `test_wilder_indicators.py`.
- **Home:** `orchestrator/indicators.py`. JS ports are pinned by fixtures generated from it, as the Supertrend test does.
- **Guard:** extend the t369 fixtures to a flat window and to the athena / insight copies.

### D-17 R multiple / reward-risk
- **Home (planned R:R):** `orchestrator/reward_risk.py:19,32` (basis t1 | t2 | blended, 2 dp).
- `ideas/picks.py:177` is T1-only and ignores `rr_basis`. The client fallbacks `ideas-view.js:1137` and `desk-model.js:255` are
  unrounded and T1-only. `desk-model.js:1271-1273` recomputes trade R with signed risk; the others use `abs()`.
- Realised R: `trade_tracker/personal_trades.py:2017,2133` (2 dp), `session_outcomes.py:292` (3 dp), `ideas/evidence.py:131` (3 dp),
  `replay_lab/outcomes.py:187` (3 dp, long only).
- **Guard today:** Tracker tests only (`test_t512_…`, `test_t400_alerts.py`).
- **Home:** `reward_risk.py` for planned R and `trade_tracker` for realised R. The client prints server fields only.
- **Guard:** a parity fixture across the Python copies, and a JS test that the desk shows the payload `rr`.

### D-18 Client P&L recompute
- **Home:** `trade_tracker/fills_basis.py:591` `pnl_contract` (FIFO `open_avg`).
- Client `personal-v2/model.js:791` (`kiteBreakdown` :777) recomputes unrealised P&L from `avg_price`, unrounded.
- **Guard:** a test that kiteBreakdown reads the contract fields. Add it to the existing client personal-v2 suite.

### D-19 Time fallbacks that still carry old owner values
- `orchestrator/ideas/options.py:106` `or "14:30"` vs `config/ideas.yaml:79` `last_signal_ist: "INDEX.close"`.
- `orchestrator/risk.py:226` `.get("opening_session_no_trade_minutes", 15)`. The yaml is `null` (T-874), so the message prints "first None minutes".
- `orchestrator/risk.py:234,238`: LAST_15_MINUTES (<15) and TOO_CLOSE_TO_MARKET_CLOSE (<30) are not in any yaml.
- **Home:** the yaml keys, resolved through `market_schedule.resolve_time`. Remove the literal fallbacks.
- **Guard:** add to the D-02 grep test (`"14:30"`, `"14:45"`, `, 15)` on schedule keys).

### D-20 Insight buildup_materiality mode
- `config/insight_signals.yaml:87` `fixed` vs `insight_data/signals.py:86` DEFAULTS `median_abs_change`.
- **Guard:** a general test that `signals.DEFAULTS` equals the yaml on every shared key. It covers D-42 too.

### D-21 Index display names
- FINNIFTY:
  - client `dashboard-v2/model.js:111` 'NIFTY FINANCIAL SERVICES'
  - `config/instruments.yaml:41` 'NIFTY FIN SERVICE'
  - client `chart-v2/model.js:15-20` 'Fin NIFTY' (the comment at dashboard-v2/model.js:110 forbids "FIN NIFTY")
- BANKNIFTY: 'BANK NIFTY' / 'Bank NIFTY' / 'NIFTY BANK'.
- **Home:** the `display_name` column of the D-01 table. **Guard:** part of the D-01 parity test.

### D-22 Index-underlying membership sets (17 copies)
These sets decide whether a symbol is treated as an index:
- `ideas/staged.py:29`, `stop_check.py:26`, `ideas/event_check.py:45`, `ideas/ban_gate.py:34`, `config/risk.yaml:82`, `ideas/messages.py:27`
- `desk_watch.py:66`, `dashboard/desk-watch.js:71`, `desk-model.js:409,868,1185`, `replay_lab/tools/target_exit_study.py:401`
- `insight_data/atm_api.py:17`, `insight_data/snapshots.py:22`, `config/market_events.yaml:108`
- client `chart-v2/model.js:13`, `market-insight/lib/labels.js:18`, `market-insight/v2/model.js:74`
- `aiad/src/aiad/intelligence/safety.py:112-142`

Differences:
- BANKEX is in desk-watch.js but not in desk-model.js:868.
- stop_check has no NIFTYNXT50 / BANKEX / NIFTY_50.
- The aiad regex has no MIDCPNIFTY.
- No set lists "NIFTY FIN SERVICE".

**Home:** `is_index(root)` from the D-01 table. Scope lists (which indices a feature covers) stay as config keys that name roots.
**Guard:** a grep test for set literals containing "BANKNIFTY" outside the home and config.

### D-23 Idea entry-event sets
- `config/risk.yaml:66` [NEW_IDEA, IDEA, ACTIVATED, WATCHLIST]
- `ideas/service.py:55`, `ideas/personal_match.py:23`, `ideas/store.py:428`: {IDEA, ACTIVATED, NEW_IDEA}
- `ideas/evidence.py:20`, `ideas/monitor.py:28`: {ACTIVATED, NEW_IDEA}

**Home:** a named constant in `orchestrator/events.py` (beside `CHANGE_TYPES` :40) per meaning: "entry events" vs "activation
events". **Guard:** a grep test for the set literal.

### D-24 Market data stored in several places: canonical map
| Data | Stores | Canonical (proposed) | Problem |
|---|---|---|---|
| Daily bars | (1) athena `data/zerodha/candles_{SYM}_day.json`, written by `candle_sync.py:64` (non-atomic), `data_fetcher.py:76` (non-atomic) and `chart_history_service.py:377` (atomic, **truncates to 80 000 rows**, :78); (2) athena `data/tickers/{SYM}_day.json` (`offline_data_store.py:410`, effectively unused); (3) `idea_daily_bars` (`ideas/store.py:221`; only store with corporate-action readjust, T-498), also copied into `replay.sqlite3`; (4) `replay_lab/data/universe/day/`; (5) `minute_history/day/`; (6) `backtest/day/*.json.gz` merged "later wins" (`backtest/data.py:73,92`); (7) `vix/india_vix_day.csv` | `idea_daily_bars` for live; backtest Cache for research. Athena charts read the orchestrator store | 7 independent Kite fetches, no reconciliation; 3 writers race on one Athena file |
| 1-minute bars | signal_engine parquet `market_minds/bars_1m` (`signal_engine/store.py:80,106`) live; `minute_history/minute/` historical; universe / backtest copies; athena `candles_*_minute.json`; Insight archive `minute_bars.jsonl.gz` | parquet = live, minute_history = history (already reconciled by `data_quality/reconcile_day.py:70`) | athena copy unreconciled |
| Option chain | Insight `snapshots.db` (`insight_data/snapshots.py:25,34`) + archive; quote tape | `snapshots.db` (already canonical) | orchestrator recomputes max pain (D-14) |
| Quotes | quote tape ndjson (`quote_tape.py:22`), Insight `index_snapshots`, signal ticks parquet, tracker LTP, athena holdings snapshot | per feature by design (evidence of what each saw) | document only |
| Instruments | Insight `instrument_master.sqlite3` (`insight_data/instrument_master.py:21`, R-068) canonical; daily CSV dumps; replay `catalogue/nfo_options.json`; athena `tickers/instruments_*.json`; static lot sizes in `instruments.yaml` | instrument_master | catalogue and athena copies not reconciled |
| Holidays | `config/market_calendar.json` only | the file, through `market_schedule` | parsed in 11+ places (D-12) |

**Guard:** (a) a test that the athena day file has exactly one writer (grep for `_write_candles` / `_save_candles` / `save_cache` targets);
(b) a nightly `data_quality` reconcile of daily bars (`idea_daily_bars` vs backtest day cache vs athena) for the last 5 sessions,
report-only first.

### D-25 Holidays-per-year approximation
`athena/app/ai/src/services/data_fetcher.py:286-300` `_APPROX_HOLIDAYS_PER_YEAR = 15`. The 2026 calendar has 16 holidays.
Use `market_schedule` trading-day counting instead.

### D-26 Change-freeze window
- **Home:** `deploy/ops.conf:9-10` (08:15-15:45; its own header says "ONE place").
- Built-in defaults of **08:30** (DISAGREE): `scripts/mm_policy.py:28`, `scripts/MarketMind-Policy.ps1:9`.
- Hard copies that AGREE: `scripts/Backup-MarketMindData.ps1:85,136` (pinned `tests/ops/test_backup_external_disk.py:126`); client
  `components/DevelopmentBoard.jsx:16` (pinned `t403-handoff.test.jsx:14`); `scripts/install-suite.sh:231,318`.
- Stale "08:30" text: client `settings-v2/teaching.js:23`; comments in `scripts/marketmind.sh:104`, `scripts/coldstart_drill.sh:14`,
  `Update-MarketMind.ps1:10`, `Watch-MarketMindWsl.ps1:10`, `Set-SignalEngineMode.ps1:10`.
- Distinct facts, not copies: the 08:45-15:45 Kite data blackout (`backtest.yaml:38`, `scripts/machine-data.sh:7,24`) and the
  AIAD 08:55-15:45 model window (`aiad/src/aiad/core/warm.py:42`, `install-suite.sh:355`). Each needs its own single home.
- **Guard:** a test that the defaults in mm_policy.py and MarketMind-Policy.ps1 equal ops.conf, plus a grep test for `08:30` in scripts and the client.

### D-27 Agent / process records (docs vs reality)
| Claim | Where | Reality / conflict |
|---|---|---|
| "The SQLite task store is authoritative" | `CLAUDE.md:6`; `AGENTS.md:5-10` ("durable task store is authoritative"); `docs/AGENT_GUIDE.md:4` | `.collaboration/tasks.sqlite3` does not exist. `docs/COLLABORATION.md:16-19` (12 Oct) says the coordinator is **historical** and not the workflow, while :35-39 still describes the store as "the coordination source of truth". The real record is `docs/BOARD.md` (R-109) |
| Active branch `product-review-2026-10`, pushed under its own name | `CLAUDE.md` "Where to work", Workflow step 4 | `docs/COLLABORATION.md:5-10` (owner 12 Oct): only `main` and `develop`, PR develop→main. The owner's memory also says never push product-review-2026-10 |
| "Only the lead commits" vs "Claude and Codex both have authority" vs "Codex may commit" | `CLAUDE.md` (same section, both), `docs/CODEX-QUEUE.md:10` | Self-contradicting in one file |
| "Release with `bash scripts/promote-main.sh` (push main, deploy)" | `CLAUDE.md` | `CLAUDE.md` mandate (10 Oct) and COLLABORATION.md: no direct main push, the owner merges the PR |
| "Do not spawn subagents or local models" | `AGENTS.md:7-8` | `CLAUDE.md` / ticket workflow require specialist-agent review |
| Branch `enable-notification`, `docs/PROJECT_TRACKER.md` canonical | `mia/CLAUDE.md:6-8`, `mia/AGENTS.md` (Skills, Shared task ownership) | Superseded (root CLAUDE.md admits it). `mia/docs/PROJECT_TRACKER.md` carries an "Archived 4 Oct" banner; `docs/PROJECT_TRACKER.md` does not exist |
| Work only in `D:\Projects\Market Inteli Assist` | `mia/AGENTS.md` "Checkout and branch policy" | That path is **frozen** per root CLAUDE.md |
| "AI explanation local only — never call remote LLM APIs" | `mia/CLAUDE.md` core rules | Root rule allows opt-in Claude / Codex CLIs via `AIAD_ANALYSIS_PROVIDERS` |
| Runtime = WSL systemd | `CLAUDE.md` intro, `mia/AGENTS.md` runtime rule | `docs/CURRENT_STATE.md:5` (16 Oct): Docker Desktop is the live runtime |
| Codex priorities / held files | `docs/CODEX-QUEUE.md` (status 9 Oct) | Duplicates board priorities; stale |
| Session state | `docs/CURRENT_STATE.md` stacked hand-off blocks | Old blocks marked superseded; fine as history, but they repeat board facts |

- **Working examples to copy:** `scripts/board_summary.py` regenerates the BOARD status block from its rows, and reuses the
  Development page's own rule (`development_workspace.py`) so both show the same numbers.
- **Home:** `docs/BOARD.md` for work, `docs/COLLABORATION.md` for workflow, root `CLAUDE.md` for invariants only. Nested
  `mia/CLAUDE.md`, `mia/AGENTS.md` and `AGENTS.md` shrink to "see root" plus folder-specific facts. CODEX-QUEUE becomes a filtered view of BOARD (owner = Codex) or is deleted.
  **Owner approval is needed for the CLAUDE.md / AGENTS.md wording** (T-904 note 1).
- **Guard:** a docs test: `tasks.sqlite3`, `enable-notification`, `product-review-2026-10` (as active) and
  `D:\Projects\Market Inteli Assist` (as a work location) appear only in history / archive files, and every instruction file
  names `docs/BOARD.md` as the record.

### D-28 to D-32 (lower risk, disagreeing)
- **D-28 Lot count:** athena `broker_positions.py:300` returns None unless the quantity is an exact multiple. Client
  `personal-v2/model.js:486` and `TradeFile.jsx:191` divide with no check, so fractional lots can show. Per-lot money is
  rounded in `ideas/levels.py:149,152`, `ideas/evidence.py:31` and not in `desk-model.js:116,157`. Home: server `lots` field.
- **D-29 BSE roots:** `orchestrator/daily_budget.py:30` (SENSEX, BANKEX); athena `chart_history_service.py:150` (+SENSEX50);
  `trade_tracker/fills_basis.py:293` inline. Home: the exchange column in the D-01 table.
- **D-30 Age text:** 9 formatters with different units and cut-offs:
  - `desk-model.js:2036`, `desk-format.js:169`, `desk-watch.js:15`, `desk-view.js:16`, `context-panel.js:96`
  - client `market-insight/v2/model.js:164` (cut-off 120 s), `dashboard-v2/model.js:50`, `personal-v2/model.js:67`, `alerts-global/model.js:78`

  Home: `client/lib/ist-format.js` (already has `clampAge`). The desk gets a shared `desk-format.js` `ageText`. Guard: a grep test for local `ageText` / `fmtAge` definitions.
- **D-31 VWAP scope:** the session-reset copies (`chart_history_service.py:541`, `chart-v2/indicators.js:45`,
  `ideas/series.py:116`) and the no-reset copies (`orchestrator/indicators.py:38,49`, `ideas/early_exit.py:161`,
  `signal_engine/scanner.py:308`) give the same formula but a different scope. Make the reset explicit in the home (`indicators.vwap(..., reset="session")`).
- **D-32 Exchange sets:** `DERIVATIVE_EXCHANGES` is (NFO, BFO) in athena `chart_history_service.py:149` but {NFO, BFO, MCX, CDS,
  BCD} in `broker_positions.py:39`. The values differ by design under the same name. Rename one.

---

## Part 3: Agreeing but unguarded (drift waiting to happen)

| # | Fact | Copies | Proposed home / guard |
|---|---|---|---|
| D-33 | Opening range end 09:45 | `ideas/staged.py:268`, `desk_watch.py:631` `time(9,45)`; `ideas.yaml:78` `opening_range_minutes 30`, `:110` `staged.earliest "09:45"` | read `staged.earliest`; t492 ratchet already counts some |
| D-34 | Option tick 0.05 | `ideas.yaml:116,184`; `ideas/staged.py:125`, `ideas/options.py:51`, `ideas/equity.py:66`, `data_integrity.py:32`; `costs.yaml:69`; `target_exit_study.py:295,325` | tick from contract facts (`instruments.yaml` / Kite `tick_size`); grep test for `0.05` tick constants |
| D-35 | Quote age 60 s | `ideas.yaml:250`, `ideas/risk_gate.py:348`, `config.py:125`, `desk_watch_router.py:106`, `nifty_context_router.py:43`, `insight_options.py:34`, `tracker_quotes.py:26,58` (hard-coded), `insight_data/chain.py:26` | `ORCHESTRATOR_FRESHNESS_SECONDS` / ideas.yaml; tracker_quotes reads it |
| D-36 | Signal window / time exit 14:30 | `signal_engine.yaml:84`, `signal_router.py:148`, `observed_signals.py:47`, `signal_engine/outcomes.py:38`, `signal_engine/replay_report.py:50` | `signal_engine.yaml rules.window`; grep test |
| D-37 | Risk-free rate 0.052 | `market_rates.yaml:8` home, `market_rates.py:11`, `ideas.yaml:87`, `selection.yaml:66`, `backtest.yaml:97`, `option_guide.yaml:6`; `user_conditions_study.py:503` falls back to 0.0 | the 4 yaml copies read `market_rates`. Guarded by `test_t377_rules_verification.py:124-139` and `insight_data/tests/test_t875_rate.py:7`, but **against the literal 0.052**: change them to compare with the file |
| D-38 | Wilson z 1.96 | `risk_budget.yaml:30`, `risk_budget.py:423`; parameter defaults `ideas/picks.py:290`, `trade_tracker/analytics.py:74`, 3 replay tools | one `stats.wilson()` |
| D-39 | Volume ratios 1.5 / 3.0 | `signal_engine.yaml:91`, `ideas.yaml:28,53,81,146,207`, `picks.yaml:46`, `research_strategies.yaml:27,65`; athena `signal_calibration_service.py:78,90`, `technical_decision_service.py:72,94,201,237`, `market_data_service.py:215,657` | separate keys are fine (different rules); move athena literals to config |
| D-40 | Alert grouping 300 s / poll 15 s | `alerts.yaml:41`, `alerts-panel.js:55,138`, `desk-model.js:92`, `alerts-fx.js:24,30,922`; `ideas.yaml:237`, `ideas-view.js:2066`, `desk-v2.js:60` | payload values; grep `\|\| 300` / `\|\| 15` |
| D-41 | Desk watch config | `alerts.yaml:100-107` vs `desk_watch.py:60-61` DEFAULTS, `desk_watch_router.py:115` | DEFAULTS = yaml test |
| D-42 | Service DEFAULTS vs yaml | `market_context.py:39-44` vs `market_context.yaml` (partly guarded `test_market_context.py:295-301`); `insight_data/signals.py:66-90` vs `insight_signals.yaml` (PCR only, `test_t898…:90`); `insight_data/options.py:167` 15.0 vs `insight_signals.yaml:89` | one generic "DEFAULTS equal yaml" test per service (it would have caught D-20) |
| D-43 | Kite spot-name full maps | `kite_names.py:32`, `backtest.yaml:71`, `watch_market.py:119`, `tracker_quotes.py:47`, `signal_engine/validation.py:64`, athena `prices_controller.py:64`, client `dashboard-v2/model.js:112`, `instruments.yaml:14-62`, `instruments.py:117`, `ideas/index_targets.py:35` | see D-01. Only `signal_engine/tests/test_t850_index_symbols.py:44` checks the format |
| D-44 | Scanner tag text | `desk-review.js:793`, `scanner-panel.js:38` (source `signal_engine/scanner.py:31`) | shared desk module |
| D-45 | Family lists | `RESEARCH_FAMILIES` `signal_router.py:46` = `signal_engine/gateway.py:28` = `research_strategies.yaml`; staged sets `desk_watch.py:62`, `ideas/policy.py:12`, `ideas/store.py:68`, `nifty_context.py:26` | one constant in `orchestrator/contracts.py` |
| D-46 | bs_price | `insight_data/options.py:46`, `option_guide.py:135`, `ideas/options.py:20`, `signal_engine/validation.py:105`. Guarded: `test_validation.py:41`, `test_option_guide.py:122`; no guard vs insight_data | fold into D-15 |
| D-47 | Service URLs / ports | home `orchestrator/loopback_url.py:20`; ~25 inline `http://127.0.0.1:8001` fallbacks (e.g. `telegram_bot/api.py:44`, `trade_tracker/api.py:70,88`, `personal_trades.py:109`, `market_observability/client.py:59`, athena `session_controller.py:65`, `grounded_research.py:45`, `live_prices_service.py:27`, `config/signal_engine.yaml:47`, `market_events.yaml:81`); client `backend-transport.js:24,57` ("keep in sync with next.config.js") and `next.config.js:10`; `web_guard.py:27`; env names differ (`ORCHESTRATOR_API_BASE_URL`, `ORCHESTRATOR_URL`, `SCHEDULER_ORCHESTRATOR_URL`, `APPROVAL_INBOX_URL`) | `loopback_url.service_url(name)`; client one module; grep test for `127.0.0.1:800` outside the homes |
| D-48 | Charges wording | client `personal-v2/teaching.js:37` "₹20 … STT 0.15%", `personal-v2/model.js:154` | read from the costs payload |
| D-49 | Session open 09:15 | ratchet-guarded services list (`test_t492…:22-40`); unguarded: `replay_lab/backtest/engine.py:56`, `replay_ideas.py:185,197,221,273`, `staged_replay.py:99`, `tools/scoreboard.py:207`, `tools/locate_alerts.py:21,48`, athena `verify_equity_references.py:63`, `chart_history_service.py:628` (`(9*60+15)*60`, missed by the regex) | extend the ratchet to replay_lab and the arithmetic form |

## Part 4: Already guarded (working examples of the R-109 pattern)
- **D-50** Expiry holiday shift: engine vs validation, pinned by `orchestrator/tests/test_t377_rules_verification.py:175`.
- **D-51** Expiry weekday: `backtest.yaml` vs registry, pinned by the registry test.
- **D-52** `settings_registry.yaml` `default` vs every yaml leaf: `orchestrator/tests/test_settings_registry.py:92`
  (`test_yaml_registry_defaults_equal_the_file_values`), with a self-test that a wrong default is caught (:97). This is the model to
  copy: the copy exists for a reason (documentation), and a test compares it with the home on every run. Gap: env-sourced entries
  (e.g. port `8001`, `settings_registry.yaml:3680`) are not compared with the code default.
- **D-53** Supertrend: server vs client chart-v2 (`client/tests/chart-v2-supertrend.test.js`, fixture generated from the
  Python home). This is the model for every JS port.
- **D-54** Insight PCR band: service vs yaml vs page (`test_t898_insight_truth.py:85`, `t898-insight-truth.test.jsx:75`).
- **D-55** Equity / option unit costs: validation vs backtest / outcomes (`signal_engine/tests/test_validation.py:21,24,98`).
- Partly guarded (pins a literal or one family; listed in the items above): D-03, D-04, D-05, D-08, D-09, D-12, D-16, D-37, D-42, D-46, D-49.
- **D-56** `deploy/docker/.docker-context/<sha>/` holds full source copies for two build SHAs. They are gitignored
  (`deploy/docker/.gitignore:1`) and are build artefacts, not a fact to consolidate. Exclude them from future greps.

## Part 5: Proposed consolidation tickets (one change each, in order)
Each ticket is: move to the home, make the other copies read it, and add the guard test that fails on the old copy. Tests that pin
an old value change in the same commit, with the reason stated.

1. **SSOT-01 (D-02, D-19):** risk.py resolves `last_new_entry_time_ist` through `market_schedule.resolve_time` and fails closed;
   drop the 14:45 / 14:30 / 15 fallbacks. Test: PAST_ENTRY_CUTOFF at 15:20 IST CAS day. Files: `orchestrator/risk.py`,
   `orchestrator/ideas/options.py`. `pytest orchestrator/tests -k risk`.
2. **SSOT-02 (D-01 part):** add "NIFTY FIN SERVICE" / "NIFTY MID SELECT" handling by making `signal_router.INDEX_ROOTS` /
   `INDEX_LABELS` derive from `kite_names.INDEX_SPOT_NAMES`. Test `root_for("NIFTY FIN SERVICE") == "FINNIFTY"`.
3. **SSOT-03 (D-03 fx):** map TIME_EXIT / EXPIRY_EXIT / STOP_TO_COST in `alerts-fx.js`, plus a JS test that every yaml-tier type is
   mapped. Desk lane: Claude. It needs a browser check of the sound.
4. **SSOT-04 (D-03 fallbacks):** alert_acks fallback = fail closed (every type critical); desk / alerts-panel regex tiers replaced
   by the payload `tier`; one retired list in alerts.yaml read by the Tracker and the desk.
5. **SSOT-05 (D-04):** one PCR band (owner / lead picks 0.7 or 0.8, inclusive or strict; both UNCALIBRATED). market_context reads
   insight_signals. Cross-family parity test.
6. **SSOT-06 (D-05 client F&O):** ManualTradeJournal / PersonalTradesV2 / shell-v2 / labels.js read the FO close from
   `schedule.js` (Codex lane, e2e test with a fixed clock at 15:35).
7. **SSOT-07 (D-05 ops):** watchdog-lib.sh, session_report.py and crash report read the FO close via mm_policy; update their old-value tests.
8. **SSOT-08 (D-05 python):** `equity.py SESSION_MINUTES` from the CM_CAS session length; extend the t360 guard to replay_lab / scripts.
9. **SSOT-09 (D-06):** strike step from contract facts; the 100-point rule becomes a cited config key or is removed.
10. **SSOT-10 (D-09):** one `costs.charges()`; the 4 hard-coded GST copies and the backtest futures path call it; missing key = error.
11. **SSOT-11 (D-07):** the desk overlay draws the server Supertrend (or a pinned port); delete the dead `lib/chartIndicators.js` exports.
12. **SSOT-12 (D-08):** freshness limits from payloads; remove the `labels.js` 120 and the 45 s literals.
13. **SSOT-13 (D-10):** delete the yaml constituents / sector map and athena `NIFTY50_SYMBOLS`; read the JSON.
14. **SSOT-14 (D-12, D-25):** `market_schedule.is_trading_day` tri-state everywhere; grep test on `market_calendar.json`.
15. **SSOT-15 (D-11, D-13):** remove the expiry-weekday code fallback; the client prints server `sessions_to_expiry`.
16. **SSOT-16 (D-01 rest, D-21, D-22, D-29, D-43):** one underlying table in `kite_names.py` + `/config` field; derive all alias,
    membership, display and exchange sets. Split into one ticket per consumer group: orchestrator, desk JS, client, insight, athena.
17. **SSOT-17 (D-14, D-15, D-46):** one `option_math` module and one max-pain rule, plus parity fixtures.
18. **SSOT-18 (D-16, D-17, D-18, D-28, D-30, D-31):** formula homes plus JS fixtures; the client prints server R / P&L / lots.
19. **SSOT-19 (D-20, D-41, D-42):** a generic "service DEFAULTS equal yaml" test per service.
20. **SSOT-20 (D-26):** mm_policy / PowerShell defaults equal ops.conf; fix the 08:30 text.
21. **SSOT-21 (D-27, owner approval):** rewrite CLAUDE.md / AGENTS.md / mia nested rules so BOARD is the record and only main + develop
    exist; CODEX-QUEUE becomes a board view. Docs guard test.
22. **SSOT-22 (D-24):** one writer for the athena day file; report-only daily-bar reconcile across stores.
23. **SSOT-23 (D-33 to D-40, D-44, D-45, D-47 to D-49):** agreeing copies → read the home; grep guards (batch into small tickets by file area).
24. **SSOT-24 (R-109 meta):** a `tests/ops/test_single_source.py` registry of known facts (literal, home, allowlist). Each SSOT
    ticket adds its row, so a reappearing copy fails the gate.
