# Flags, switches and modes: trim audit (28 Oct 2026)

Read-only audit of `develop` at `89c08346`. No code, config or board change was made. No secret file was read.
Owner ask (28 Oct): "remove the unnecessary flags like shadow mode and all and make this app more industry standard;
those requirements came from the user and cause a lot of issues across the application; revisit and check what can be
trimmed and removed". Owner addition (same day): design every rule for every segment (option buying and equity cash
today; option selling, futures, maybe currency / commodity later). See section 5.

Classes used:

- **KEEP**: a safety rail (no orders, Kite read-only, secrets, AI never approves), a market / broker rule with a primary
  source, or plain operations plumbing.
- **REPLACE**: an owner preference that acts as a trading rule. Swap it for a calibrated value (replay or quote tape)
  or a primary-source value.
- **REMOVE**: dead code, a duplicate, a finished experiment, or a mode whose other branch nothing uses.
- **MERGE**: two or more switches doing one job.

## 1. Counts

| Scope | Items | KEEP | REPLACE | REMOVE | MERGE |
|---|---|---|---|---|---|
| `mia/config/settings_registry.yaml` rows (every row, appendix A) | 276 | 226 | 14 | 23 | 13 |
| Switches outside the registry (env vars read in code, code constants, compose; section 3) | 29 | 9 | 2 | 12 | 6 |
| **Total** | **305** | **235** | **16** | **35** | **19** |

Python code reads about 190 environment names (`os.getenv` / `os.environ`). About 150 of them are plumbing: URLs,
paths, ports, timeouts and cache TTLs. Those are KEEP and are not listed one by one. Section 3 lists every on/off or mode
switch among them.

Registry status mix (the code's own labels, not my assessment): VALIDATED 17, UNVALIDATED 38, UNCALIBRATED 71,
DECISION_PENDING 9, NOT_APPLICABLE 141. Of the 70 TRADING_RULE rows, only 12 are VALIDATED with a primary source:
the costs (brokerage, STT, exchange, SEBI, stamp duty, GST, futures, BSE F&O), the instrument list, the market open
and the risk-free rate.

## 2. The CLAUDE.md "safe defaults": what protects something real today

CLAUDE.md lists "Orchestrator approval comes first, trading mode is SHADOW, and the signal engine is observe-only" as
non-negotiable. The plain finding:

| Default | Protects something real today? | Evidence | Recommendation (owner decides) |
|---|---|---|---|
| **No order execution** (`place_order` / `modify_order` / `cancel_order` never called; Kite MCP read-only allowlist) | **Yes. This is the real rail.** | Guards in `tests/ops/architecture/test_governance_files.py`, `tests/ops/test_docker_compose_contract.py`; `mia/server/src/services/broker_*` read-only | KEEP, unchanged |
| **Trading mode SHADOW** (`ORCHESTRATOR_TRADING_MODE`) | **No. It is now only a label, and a misleading one.** | Read once in `mia/orchestrator/config.py:114`. Only the NIFTY pipeline stamps it (`engine.py:352,382`), and since T-409 that pipeline can emit only CONTEXT / NO_TRADE (`engine.py:368` assert). The option and stock idea pipeline (`orchestrator/ideas/*`, alerts, sound) never reads it. `deploy/docker/compose.yaml` never sets it, so it is always SHADOW. No code changes behaviour on PAPER or ALERT except dead paths: `release.py:89` observation flag, `trade_tracker/lifecycle.py:29,68` `setup.mode == "ALERT"` (tracked setups come only from the unreachable NIFTY hand-off) and the health check `api.py:97-110`. The registry and UI text say "SHADOW sends nothing", but option and stock ideas DO sound today. | **REMOVE** the mode. In its place show one fixed chip, "Decision support · no orders", which is true by construction. |
| **Signal engine observe-only** (`signal_engine.yaml gateway.mode`, override file `/etc/mia/signal_engine.override.yaml`) | **Partly. It is now a duplicate.** | `mia/signal_mode.py`: since T-1776 even `submit` is refused unless the family holds a CERTIFIED backtest verdict plus the owner's approval reference (`orchestrator/backtest_summary.py family_submit_allowed`). The certification is the real protection; observe/submit is a second switch for the same job. | **MERGE** into one family status (section 4.2). The engine never approves or executes either way; that stays a code boundary (mia/AGENTS.md table). |
| **Orchestrator approval first** | **Yes, but as alert quality, not order safety.** | Approval runs the alert-quality gate (`risk.yaml idea_gate`): F&O ban, quote vs card, expiry, market session (non-overridable), plus spread / volume / OI / chase (overridable with a reason). This stops the owner acting on a stale, banned or expired card. It does not stand between the app and the broker, because the app has no order path and the Tracker reads the owner's own Kite positions either way. | KEEP the gate, renamed in docs as "take / track" (the industry "acknowledge" step). Drop the wording that suggests it guards execution. |
| **Personal limits advisory, never gates (D-006)** | Yes: it stops personal preferences from blocking market alerts | `guardrails.yaml` (advisory only), `risk.yaml` comments | KEEP. The null leftovers are REMOVE (appendix). |
| **Honest data labels (DEMO / MOCK / REPLAY / SIMULATED / TEST)** | Yes | `test_mode.py`, web `fact-format.js` | KEEP the labels; MERGE the three test-mode switches into one fixed rule (section 4.6) |
| **AI never approves; cloud CLIs only with `AIAD_ANALYSIS_PROVIDERS`** | Yes | compose sets `AIAD_ANALYSIS_PROVIDERS: local` (compose.yaml:845); `aiad/src/aiad/intelligence/runner.py` | KEEP |

**Suggested CLAUDE.md wording** (owner decision): replace "Safe defaults stay on (approval first, SHADOW,
observe-only)" with "No order path exists; alert-quality gates fail closed; only a certified family can raise an
approvable idea."

### 2.1 What removing SHADOW / trading mode deletes

- **Code:** `mia/orchestrator/config.py` (`trading_mode` field, env read at :114-116); `engine.py` (`_MODES`,
  `risk_yaml_mode_check`, the `mode` stamp and evidence `trading_mode`); `api.py` (`_TRADING_MODES`, the mode part of
  `_config_check`, `app.state.trading_mode`, :998 and :1455 payload fields); `release.py` (the `observation` block, and
  with it the NIFTY ALERT release-gate set, which T-409 made unreachable); `evidence_image.py:57`;
  `mia/server/src/controllers/session_controller.py:171-178` (the "Trading mode SHADOW" check);
  `orchestrator/settings_overview.py` and `scripts/settings_overview.py` rows; `trade_tracker/lifecycle.py`
  `setup.mode == "ALERT"` branches and the `storage.py:205` SHADOW-as-PAPER note (confirm that nothing writes
  tracked_setups any more); `mia/orchestrator/.env.example`.
- **Config:** `risk.yaml` `mode: SHADOW` plus its comment block; registry rows `rules.trading_mode` and
  `rules.risk_yaml_mode`.
- **Web:** `lib/session-controls.js` (trading-mode control), `components/session/model.js` (SHADOW check),
  `components/settings/model.js` and `OtherSections.jsx` (trading-mode row), `components/shell/model.js:190` (mode
  chip: keep a fixed "no orders" chip), `shell/teaching.js`, `lib/desk-logic/desk-model.js:915,939`,
  `entry-alert-view.js:13`, wording in `ManualTradeJournal.jsx`.
- **Tests:** `orchestrator/tests/test_t220_index_risk.py`, `test_release.py`, `test_t261_health_ready.py`,
  `test_t365_provenance.py`, `test_t409_nifty_context.py`, `test_approval_inbox_flow.py`, `test_ws_a_approval.py`,
  `test_settings_registry.py` (rows), `tests/ops/test_settings_cli.py`, `tests/ops/test_t1182_no_desk_forwarding.py`,
  `web/tests/settings-page.test.jsx`, and e2e `phone-data-first`, `t1018`, `t1019`, `t1092`, `t607`, `t617`, `t806`,
  `t885` plus `support/shell-fixtures.ts` and `sweep-pages.ts`. Total footprint: 14 code files, 27 test files and 9 docs
  mention trading_mode; "SHADOW" as a word appears in 50 code files.
- **Risk: low.** Nothing changes behaviour. What must stay true: no order code (guards stay); the UI still says
  "no orders"; decision evidence keeps a provenance id (drop only the mode field). Note that "SHADOW" is also used for
  other things that must NOT be deleted with it: strategy-register stage SHADOW (`web/lib/strategy-register.js`) and
  backtest `shadow` mode (section 4.2). Rename the stage to "Watch only" so one word does not carry three meanings.

### 2.2 Why observe/submit is a duplicate

The engine's `submit` path already requires family certification plus owner approval (`family_submit_allowed`). An
uncertified family under `submit` behaves exactly like `observe`: it is recorded with SUBMIT_REFUSED. So observe/submit
adds a per-machine file, a yaml key, a "fail closed to observe" parser, and an "either side says observe" rule in the
router (`orchestrator/signal_router.py`), all for a decision the certification already makes.

## 3. Switches outside the registry

| Switch | Value now | Read by | Other branch used? | Origin | Kind | Verdict |
|---|---|---|---|---|---|---|
| `OPTION_PAPER_ONLY` | unset = OFF (since 27 Oct 09:35) | `orchestrator/ideas/paper_only.py:24`; `router.py:971,1136,1310,2313`; `alerts/facts.py:84`; `web/lib/desk-logic/desk-rows.js:300` | ON was used 26-27 Oct | owner 26 Oct, T-2018 | experiment | **MERGE** into family status (section 4.2) |
| `idea_status` SKIP / PAPER / ELIGIBLE | computed | `orchestrator/ideas/idea_status.py` | yes | T-1589 era | rule | **MERGE** (it is the family status) |
| `ORCHESTRATOR_ENGINE_BARS` | unset = on | `orchestrator/bar_source.py:60`, `replay_lab/sandbox/guard.py` | tests / sandbox only | T-1176 | test harness | **MERGE** into one `MIA_BACKGROUND_WORKERS=off` test switch |
| `CHAIN_SYMBOLS_READ_ENABLED`, `MARKET_CONTEXT_WARM_ENABLED`, `CONTRACT_FACTS_WORKER_ENABLED`, `CAPITAL_SNAPSHOT_WORKER_ENABLED` | unset = on | `chain_symbols.py:30`, `market_context.py:611`, `api.py:290,326` | conftest turns them off | various | test harness | **MERGE** (same one test switch; also `IDEAS_WORKER_ENABLED`, `DECISION_SCHEDULER_ENABLED` in the registry) |
| `AIAD_LOCAL_SHADOW` | unset = off | `aiad/src/aiad/intelligence/runner.py:418`, `comparison.py` | no: it fires only after a cloud answer, and live is `AIAD_ANALYSIS_PROVIDERS=local` | local-vs-cloud experiment | finished experiment | **REMOVE** |
| `AIAD_VALIDATION` | unset = on | `orchestrator/aiad_validation.py:147` | never set | kill switch | **REMOVE** (the token-presence check already turns it off) |
| `MARKETMIND_NEWS_WRITER` (+ `ENABLE_NEWS_INGESTION_SCHEDULER`) | `aiad` | `server/src/services/news_writer.py`, `aiad/src/aiad/news/writer.py`, `market_feed.py:106` | `server` = rollback only | T-1159 / T-1258, 22 Oct | migration rollback | **REMOVE** the switch and the server collector `market_feed.py` once the owner agrees the rollback window is over |
| `MIA_USER_RULES_OVERRIDE` | unset | `signal_engine/user_rules/loader.py:28` | no ("runtime always refuses") | T-643 | dead | **REMOVE** with `signal_engine/user_rules/` (7 modules) and `user_rules.yaml` |
| `TRACKER_ACCOUNT_READS` | unset (yaml `poll`) | `trade_tracker/account_reads.py` | events not proven live | T-1556 | migration | **REMOVE** with the poll/events choice |
| `ORDER_HISTORY_ENABLED`, `PERSONAL_LIVE_TICKS`, `ENABLE_TRACKER_LOGIN_SYNC`, `IDEAS_BAR_CACHE_PERSIST` | unset = on | `trade_tracker/order_history.py:134`, `live_ticks.py:56`, `server/.../kite_auth_service.py:273`, `orchestrator/api.py:477` | never set in compose | kill switches | dead switches | **REMOVE** (first check tests that set them; move those tests to the one test switch) |
| NIFTY ALERT release gates | always BLOCKED | `orchestrator/release.py release_status` | unreachable since T-409 | T-220 era | dead | **REMOVE** (keep the calendar check if a page shows it) |
| Tracker `setup.mode == "ALERT"` | n/a | `trade_tracker/lifecycle.py:29,68` | only via the dead NIFTY hand-off | T-020 era | dead | **REMOVE** (confirm that tracked_setups gets no new rows) |
| `ideas.yaml equity.allow_sell: false` | false | `orchestrator/ideas/cash_short.py:41`, `ranking.py:104`, `simulate.py:97` | backtest uses `allow_sell=True` | owner 16 Oct, T-871 | owner preference plus a SEBI fact (no positional naked short) | **REPLACE** with a segment rule: intraday cash short (MIS) allowed, positional short only through futures or SLB (section 5) |
| `kind == "OPTION" and side == "BUY"` hard-codes (84 `kind == "OPTION"` sites; `levels.py:62` refuses SELL options) | n/a | `risk_budget.py:215,288,294`, `levels.py`, `staged.py:766,937`, `simulate.py:305`, `ranking.py:76`, `router.py:1891`, `plain_facts.py:94`, `evidence.py:35` | n/a | design | segment assumption | **REPLACE** (section 5) |
| `AIAD_ANALYSIS_PROVIDERS` | `local` | `aiad/.../runner.py`, `providers/cli_agents.py`, `orchestrator/aiad_text.py` | cloud opt-in | CLAUDE.md | safety | KEEP |
| `MARKETMIND_AI_MODE` | `on-demand` | `mia/ai_state.py:20` | `always` on some hosts | T-1172 | ops | KEEP |
| No-order guard + Kite MCP allowlist | fixed | `tests/ops/architecture/*`, `server/src/services/broker_*` | n/a | D-001 | safety | KEEP |
| Secrets file `SERVER_KITE_ENV_FILE` | path | `orchestrator/config.py:101`, compose | n/a | CLAUDE.md | safety | KEEP |
| DEMO / REPLAY / TEST labels | fixed | `orchestrator/test_mode.py`, web `fact-format.js` | n/a | CLAUDE.md | honest data | KEEP |
| `MIA_DEVELOPMENT_BOARD_ENABLED` | unset = true | `server/src/controllers/development_controller.py:9` | dev board | ops | KEEP (or REMOVE if the board page is retired) |
| `MIA_SIGNAL_INDICATOR_BACKEND` | default | `signal_engine/indicators.py` | numba / python fallback | ops | KEEP |
| `MARKETMIND_MARKET_SOURCE` | `mirror` in `compose.dev-mirror.yaml` | `web/lib/server/market-insight/relay-service.server.js` | dev mirror | ops (no Kite on dev) | KEEP |

## 4. REMOVE / MERGE details (code, tests, docs, risk)

### 4.1 Top 10 removals (biggest simplification first)

1. **Trading mode SHADOW / PAPER / ALERT** plus `risk.yaml mode`, the NIFTY ALERT release gates and the Tracker ALERT
   branch. Section 2.1. Risk low.
2. **One family status instead of five switches.** Today `backtest_gate.mode` (off / shadow / enforce /
   enforce_negative), `OPTION_PAPER_ONLY`, `signal_engine gateway.mode` plus its override file, `signal_engine
   rules.enabled`, `idea_status` (SKIP / PAPER / ELIGIBLE) and `family_ladder` demotion all answer one question: "may
   this family raise an approvable, sounding idea?" Keep one owner, `orchestrator/backtest_summary.py`, and one value
   per family x side: **ELIGIBLE** (certified + owner-approved; demoted by the CUSUM ladder) / **PAPER** (tracked, no
   sound, not approvable) / **HELD** (negative expectancy after costs, shown with figures). That is the
   industry-standard strategy lifecycle (research -> paper -> live -> demoted). Deletes: `backtest_gate.py` mode
   branches (`MODES`, `HOLDING_MODES`, `hold_record` / `release` mode forks, the `enforce`-only index-plan and
   `pipeline_release_gate` paths, and the T-878 `_last_mode` cache), `ideas/paper_only.py`, `mia/signal_mode.py`, the
   router's "either side says observe" rule, the mode-agnostic hashing in `gate_store._verdict_inputs`, and the
   `historical_expectancy` non-blocking-vs-superseded juggling in `risk.yaml`. Tests: 39 test files mention the gate
   modes (`test_backtest_gate_enforce.py`, `test_backtest_gate_cache.py`, ...), 9 the engine mode, 5 paper_only. Docs:
   26 + 16 + 3. **Risk medium:** routing changes for every idea. Ship it with a replay of recorded days showing the same
   held / paper / eligible split as today's `enforce_negative` + `OPTION_PAPER_ONLY=off`.
3. **Legacy NIFTY RiskEngine house rules:** `risk.yaml session_rules.opening_phase_minutes` (15-min OPENING block,
   T-928, no NSE rule), `opening_session_no_trade_minutes: null`, the `stock_options` block (calibrated: false, nulls),
   and the `OPENING_SESSION_NO_TRADE` / `_stock_blocks` code in `orchestrator/risk.py:217-223,361`. The pipeline that
   uses them emits only CONTEXT / NO_TRADE. Keep `session.py`'s OPENING phase only if a screen labels it. Footprint: 12
   code / 9 test files. Risk low.
4. **User rules (T-643):** `mia/config/user_rules.yaml`, `signal_engine/user_rules/` (evaluator, loader, outcomes,
   parity, runtime, store), `service.py:1524` attach, the `/user-rules/shadow` endpoint, `MIA_USER_RULES_OVERRIDE`, and
   registry rows `engine.user_rules_*`. Runtime already refuses them. The research stays in
   `docs/research/2026-10-t634-*`. Risk low.
5. **Disabled blocks no code reads:** `risk.yaml option_quality.nifty_weekly` (0 code readers, T-345),
   `signal_engine.yaml candidate_filters` (all off since T-303), `reconcile.live_enabled: false` (T-281). Also delete
   the matching schema leaves in `signal_engine/config.py:94,128`. Risk nil.
6. **Kite gateway migration switches:** after one full-session EQUAL report (T-1830, re-read fix b3f51110), switch
   `MIA_KITE_GATEWAY_READS` on, then delete it together with `MIA_KITE_GATEWAY_SHADOW`,
   `server/src/services/gateway_shadow.py`, the direct-read branches in `broker_controller.py`,
   `holdings_sync_service.py`, `margins_service.py`, `trade_journal.py`, `orchestrator/operations.py`, and the
   `kite_gateway` exceptions in `tests/ops/architecture/test_kite_gateway.py`. Risk medium: the account reads move to
   market-data (read-only either way).
7. **Other migration switches that should end in one path:** `PERSONAL_ADVICE_TABLE_ONLY` (T-1828: flip on, delete the
   payload copy in `trade_tracker/personal_trades.py:140` and `trade_advice.py`), `tracker.account_reads` poll / events
   plus `TRACKER_ACCOUNT_READS` (T-1556: keep whichever passes the live check), and `ideas.option_bars_source` plus
   `ORCHESTRATOR_UNDERLYING_BARS` (compose already sets `engine` for the underlying; code default `kite_history`;
   `measure` mode is a probe). MERGE these into one bar-source rule owned by market-data, per the owner's
   one-market-data-owner decision of 23 Oct. Risk medium; each needs its replay or live proof first.
8. **News writer rollback:** `MARKETMIND_NEWS_WRITER`, `ENABLE_NEWS_INGESTION_SCHEDULER` and the server's old collector
   `server/src/services/market_feed.py` (writer path); `tests/ops/test_news_single_writer.py` shrinks. Risk low once
   AIAD has been the writer for a release cycle.
9. **Never-set kill switches:** `PERSONAL_TRADES_ENABLED`, `PERSONAL_PLAN_EXIT_ALERTS`, `INSIGHT_RECORD`,
   `ORDER_HISTORY_ENABLED`, `PERSONAL_LIVE_TICKS`, `ENABLE_TRACKER_LOGIN_SYNC`, `IDEAS_BAR_CACHE_PERSIST`,
   `AIAD_VALIDATION`, `AIAD_LOCAL_SHADOW`, and the 7 worker on/off envs. MERGE the workers into one test-only
   `MIA_BACKGROUND_WORKERS`; delete the rest along with their registry rows (`alerts.personal_enabled`,
   `alerts.personal_plan_exit`, `data.insight_record`, `ops.decision_scheduler`, `ops.ideas_worker`). Risk low: check
   `conftest.py` files first.
10. **Half-built or one-sided modes:** `idea_gate.mode` enforce / annotate (annotate unused since T-362: hard-code
    enforce), `GATE_BUILD_ONCE=0` (T-1921; DONE 30 Oct, T-2315: the build-once path, `GateImages.ps1`,
    `GATE_BUILD_ONCE` and `GATE_IMAGE_WEB_MB` are deleted), and test mode's `enabled` + `MIA_TEST_MODE` (keep only the fixed
    "never in session" rule and the label; `test_mode.py` drops `DISABLED_IN_SETTINGS` and
    `FORCED_OFF_BY_ENVIRONMENT`; 23 test files mention test_mode). Risk low.

### 4.2 Other MERGE

- `signal_engine.yaml enabled` + env `MIA_SIGNAL_ENGINE=off`: two off switches for one service. Keep the env (Docker
  can stop the container anyway).
- `backtest_gate.allow_override` + `idea_gate.min_override_chars`: one override rule ("a written reason of N
  characters; non-overridable checks never").
- `rules.strike_liquidity` (ideas.yaml) and `risk.yaml option_quality`: one liquidity rule, one owner.

### 4.3 REPLACE (owner preference used as a trading rule)

No exchange or SEBI rule sets a minimum option OI, volume or spread, a cool-down, a direction arbiter or a side cap
(confirmed by the files' own comments, T-874 / T-878 / D-004). The industry-standard replacement is a
**calibrated** value: a pre-registered replay / quote-tape study (the T-496 method) with the result recorded in the
registry, not an owner number. Rows: `rules.max_spread_pct`, `min_option_volume`, `min_option_oi`,
`staged_cancel_premium_below_stop`, `staged_activation_filters`, `direction_arbiter`, `intraday_regime`, `side_cap`,
`strike_liquidity`, `picks_board`, `alerts.held_track_promotion`, `engine.rules_all` ("user spec" EMA44 / RSI / 1.5x
volume values), `safety.host_guard` (the industry default is ON: turn on and delete the switch). Separately,
`limits.last_entry_time` is already a sourced market rule (NSE/CMTR/73362, `INDEX.close`) but is labelled
UNVALIDATED. Give it its citation and VALIDATED status.

The owner's advisory loss warnings (`guardrails.yaml`: cool-down 30 min, 3 losses in a row, flip 30 min) are owner
preferences that only warn (D-006). They are KEEP as preferences; the owner may drop them. The null leftovers
(`trades_per_day`, `day_loss_rupees`) are REMOVE.

## 5. Segment readiness (option selling, futures, currency / commodity)

The data model already names `kind` OPTION / FUTURE / EQUITY and `side` BUY / SELL (`orchestrator/ideas/levels.py:29`),
but the rules assume **long options** and **long cash equity**:

| Hard-code | Where | What breaks for option selling / futures | Segment-generic replacement |
|---|---|---|---|
| Short options refused | `levels.py:62` ("MIA's option rules cover bought options only") | every short option position or idea gets no levels | levels per (kind, side): for a short option the stop is ABOVE the entry premium and the target below |
| `stop < entry < T1 < T2 < T3` | `levels.py:225`, `staged_levels`, `premium_floor_levels` | inverted for shorts (and for futures shorts) | one `direction = +1/-1` from side; order the levels by direction |
| Costs and slippage "modelled for option buying only" | `risk_budget.py:288-306` (`option_buy`, `else: unavailable["costs"]`) | futures and short options show no all-in loss | `costs.yaml` already has `futures` and `bse_fo` (VALIDATED); pick the charge set from (segment, side). STT on a sold option differs from a bought one. |
| Risk = premium x lot (bounded) | `risk_budget.idea_sizing`, `loss_per_lot_at_stop` | short options and futures risk is open-ended; sizing needs **margin** | a margin model from one owner: Kite order-margin API (`/margins/orders`, `/margins/basket`) per contract, read-only; NSE SPAN + exposure as the fallback fact. Cite on implementation (not fetched in this audit). |
| "Does not fit" texts for long options only | `risk_budget.does_not_fit_alternatives:215` | no guidance for shorts / futures | per-segment text table |
| Ideas built as `side="BUY"` | `staged.py:766,937`, `simulate.py:305`, `ranking.py:76`, `router.py:1891`, `plain_facts.py:94`, `evidence.py:35` (`side="BUY"`) | CE / PE is treated as direction; a sold CE is bearish | carry (instrument kind, option type, side) separately and derive the market direction from them in one helper |
| Equity BUY only (`equity.allow_sell: false`, T-871) | `cash_short.py`, `ranking.py:104`, `simulate.py:97` | no intraday cash short | segment rule: intraday (MIS) short allowed, positional short only through futures / SLB (SEBI short-selling framework; cite on implementation) |
| Liquidity limits in option lots / premium % | `risk.yaml option_quality`, `strike_liquidity` | futures need spread in ticks and impact cost | per-segment liquidity block, calibrated (section 4.3) |
| Physical-settlement / ITM-long carry margin | `ideas.yaml:96,146` (long ITM delivery margin from E-4) | a short ITM option has the mirror obligation; futures settle physically for stock F&O | expiry rules keyed by (segment, side) from the instrument owner |
| `lot_size` assumed (EQUITY forced to 1) | `levels.py:72`, 246 sites | currency / commodity lot and tick differ | instrument facts (lot, tick, freeze qty, multiplier) from the ONE instrument owner (`orchestrator/instruments.py` + `instruments.yaml`) |
| Session times | `market_schedule.py` segments CM_CAS / FO / INDEX | currency (09:00-17:00) and commodity (MCX to 23:30) sessions are missing | add segments to `session_schedule.yaml` from NSE CDS / MCX circulars |
| Backtest layers `OPTION: MODELLED|5minute`, `EQUITY: EQUITY|15minute` | `risk.yaml backtest_gate.layers` | no FUTURE / short layer, so the family status would be HOLD for every new segment (fail closed, correct, but nothing can certify) | layer per (kind, side) |

**Recommendation:** one segment owner, an `instrument_segment` record (kind, side, settlement, margin model, cost
set, liquidity block, session segment, lot / tick / multiplier). Every rule then reads that record instead of testing
`kind == "OPTION"`. Do this before any new segment, and in the same change as the family-status merge (4.1 item 2),
because certification layers depend on it.

## 6. What must stay true after any trim

- No call path to `place_order` / `modify_order` / `cancel_order`; the Kite MCP allowlist stays read-only; the
  architecture guards stay as they are.
- Secrets are read only from `SERVER_KITE_ENV_FILE`, and never shown, logged or committed.
- AI never approves, sizes or executes; cloud providers only through `AIAD_ANALYSIS_PROVIDERS`.
- Alert-quality gates fail closed. Non-overridable checks (F&O ban, quote vs card, expiry, market session) stay
  non-overridable.
- Demo, replay and test data are always labelled; no TEST data during the live session.
- Market rules come from primary sources, through `market_schedule.py` and the registry citations.
- The change freeze, `DEV_MEMORY_GUARD` and the restart budgets are operations rules; this ask does not touch them.

## Appendix A: every registry row with its verdict

Columns come from `mia/config/settings_registry.yaml`. The verdict is this audit's. Rows without a named reason follow
the default rule: VALIDATED or OPERATIONS or SAFETY or DISPLAY -> KEEP; an owner-decided TRADING_RULE -> REPLACE; an
architect TRADING_RULE -> KEEP and calibrate.

| id | status | risk class | enforcement | by | source | verdict | why |
|---|---|---|---|---|---|---|---|
| `limits.capital_base` | DECISION_PENDING | DISPLAY | ADVISORY | USER | `risk_budget.yaml:risk_budget.equity` | **KEEP** | display / advisory tunable |
| `limits.max_trades_per_day` | NOT_APPLICABLE | DISPLAY | NOT_ENFORCED | USER | `guardrails.yaml:trades_per_day` | **REMOVE** | null, NOT_ENFORCED since T-882 |
| `limits.cooldown_after_stop` | UNVALIDATED | DISPLAY | ADVISORY | USER | `guardrails.yaml:cooldown_after_loss_minutes` | **KEEP** | owner preference, ADVISORY |
| `limits.guardrails_enabled` | UNVALIDATED | DISPLAY | ADVISORY | USER | `guardrails.yaml:enabled` | **KEEP** | owner preference, ADVISORY (D-006); owner may drop |
| `limits.losses_in_a_row` | UNVALIDATED | DISPLAY | ADVISORY | USER | `guardrails.yaml:losses_in_a_row` | **KEEP** | owner preference, ADVISORY |
| `limits.flip_window_minutes` | UNVALIDATED | DISPLAY | ADVISORY | USER | `guardrails.yaml:flip_window_minutes` | **KEEP** | owner preference, ADVISORY |
| `limits.day_loss_rupees` | UNVALIDATED | DISPLAY | ADVISORY | USER | `guardrails.yaml:day_loss_rupees` | **REMOVE** | null, never set by the owner |
| `ops.family_ladder` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:family_ladder` | **KEEP** | house trading value; calibrate (status says so) |
| `limits.no_trade_opening` | UNVALIDATED | SAFETY_LIMIT | NOT_ENFORCED | USER | `risk.yaml:session_rules.opening_session_no_trade_minutes` | **REMOVE** | null since T-874; check already retired (REMOVED_CHECKS) |
| `limits.opening_phase` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | USER | `risk.yaml:session_rules.opening_phase_minutes` | **REMOVE** | house 15-min block in the legacy NIFTY RiskEngine whose pipeline emits only CONTEXT/NO_TRADE (T-409); no NSE rule |
| `limits.last_entry_time` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | USER | `risk.yaml:entry.last_new_entry_time_ist` | **KEEP** | market rule (NSE/CMTR/73362, INDEX.close); status should read VALIDATED with the citation |
| `limits.market_open` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:idea_gate.market_open_ist` | **KEEP** | market rule, cited |
| `limits.stock_options` | DECISION_PENDING | SAFETY_LIMIT | NOT_ENFORCED | USER | `risk.yaml:stock_options` | **REMOVE** | NIFTY RiskEngine stock path that cannot alert (L-001); calibrated:false + nulls |
| `rules.min_risk_reward` | UNVALIDATED | TRADING_RULE | ADVISORY | ARCHITECT | `risk.yaml:entry.min_risk_reward` | **KEEP** | display only (non_blocking_checks); practitioner value |
| `rules.rr_basis` | UNVALIDATED | TRADING_RULE | ADVISORY | ARCHITECT | `risk.yaml:entry.rr_basis` | **KEEP** | display only |
| `rules.max_premium_chase_pct` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:entry.max_premium_chase_percent` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.max_spread_pct` | UNVALIDATED | TRADING_RULE | ENFORCED | USER | `risk.yaml:option_quality.max_bid_ask_spread_percent` | **REPLACE** | owner number (2 %): tape-calibrated spread per underlying (T-496); no exchange minimum exists |
| `rules.min_option_volume` | UNVALIDATED | TRADING_RULE | ENFORCED | USER | `risk.yaml:option_quality.min_option_volume` | **REPLACE** | owner number: calibrate from the quote tape |
| `rules.min_option_oi` | UNVALIDATED | TRADING_RULE | ENFORCED | USER | `risk.yaml:option_quality.min_option_oi` | **REPLACE** | owner number (500 -> 250 on 24 Oct): calibrate from the quote tape |
| `rules.min_days_to_expiry_option` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:option_quality.min_days_to_expiry` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.risk_gate_mode` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `risk.yaml:idea_gate.mode` | **REMOVE** | enforce/annotate: annotate branch unused since T-362; enforce becomes the only behaviour |
| `rules.min_override_chars` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `risk.yaml:idea_gate.min_override_chars` | **KEEP** | safety / data-quality rail |
| `rules.backtest_gate_mode` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `risk.yaml:backtest_gate.mode` | **MERGE** | 4 modes (off/shadow/enforce/enforce_negative), only enforce_negative used; fold with OPTION_PAPER_ONLY + idea_status + ladder into one family status |
| `rules.backtest_gate_allow_override` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `risk.yaml:backtest_gate.allow_override` | **MERGE** | same rule as idea_gate min_override_chars; one override rule |
| `rules.trading_mode` | DECISION_PENDING | SAFETY_LIMIT | ENFORCED | USER | `ORCHESTRATOR_TRADING_MODE` | **REMOVE** | SHADOW label; nothing reads PAPER/ALERT to change behaviour; never set in compose (sec. 2.1) |
| `rules.risk_yaml_mode` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `risk.yaml:mode` | **REMOVE** | informational copy of the env mode; only a mismatch warning reads it |
| `rules.trailing` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:exits.trailing` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.stop_to_cost` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:exits.stop_to_cost` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.time_stop` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:exits.time_stop` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.underlying_invalidation` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:exits.underlying_invalidation` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.ambiguous_bar_rule` | NOT_APPLICABLE | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:ambiguous_bar_rule` | **KEEP** | house trading value; calibrate (status says so) |
| `data.option_bars_source` | UNCALIBRATED | OPERATIONS | ENFORCED | USER | `ideas.yaml:option_bars_source` | **MERGE** | with ORCHESTRATOR_UNDERLYING_BARS: one bar source (market-data owner); delete kite_history/measure branches after replay proof |
| `data.underlying_bars_source` | UNCALIBRATED | OPERATIONS | ENFORCED | USER | `ORCHESTRATOR_UNDERLYING_BARS` | **MERGE** | compose sets engine, code default kite_history; see option_bars_source |
| `data.option_bars_lease` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `ideas.yaml:option_bars_lease` | **KEEP** | operations plumbing |
| `engine.leases` | UNCALIBRATED | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:leases` | **KEEP** | operations plumbing |
| `rules.staged_levels` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:staged` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.staged_stock_min_sessions_to_expiry` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:staged.stock_min_sessions_to_expiry` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.staged_cancel_premium_below_stop` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:staged.cancel_premium_below_stop` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.staged_activation_filters` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:staged.activation_filters` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.direction_arbiter` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:direction_arbiter.rule` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.intraday_regime` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:intraday_regime` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.side_cap` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:side_cap` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.strike_liquidity` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `ideas.yaml:strike_liquidity` | **REPLACE** | owner preference: merge into the one liquidity rule |
| `rules.option_idea_levels` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:options` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.intraday_option_min_sessions_to_expiry` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:options.min_sessions_to_expiry` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.stock_idea_levels` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:equity` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.idea_universe` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:universe` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.entry_timing` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:entry_timing` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.costs_brokerage` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:brokerage` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_stt` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:stt` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_exchange` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:exchange` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_sebi` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:sebi` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_stamp` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:stamp_duty` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_gst` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:gst` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_slippage` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:slippage` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.paper_cost_bases` | UNCALIBRATED | TRADING_RULE | ADVISORY | USER | `paper_ledger.yaml:cost_bases` | **REPLACE** | owner value used as trading rule: replay-calibrate or cite |
| `rules.nifty_weekly_enabled` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:option_quality.nifty_weekly.enabled` | **REMOVE** | disabled since T-345; no code reads the block |
| `rules.nifty_weekly_min_volume_lots` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:option_quality.nifty_weekly.min_volume_lots` | **REMOVE** | see nifty_weekly_enabled |
| `rules.nifty_weekly_min_oi_lots` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:option_quality.nifty_weekly.min_oi_lots` | **REMOVE** | see nifty_weekly_enabled |
| `rules.nifty_weekly_max_spread_pct` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `risk.yaml:option_quality.nifty_weekly.max_spread_pct` | **REMOVE** | see nifty_weekly_enabled |
| `rules.costs_futures` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:futures` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_bse_fo` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:bse_fo` | **KEEP** | market / broker rule with primary-source citation |
| `rules.costs_equity_intraday` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `costs.yaml:equity_intraday` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.costs_equity_delivery` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `costs.yaml:equity_delivery` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.indicator_min_candles` | NOT_APPLICABLE | TRADING_RULE | ENFORCED | ARCHITECT | `indicators.yaml:minimum_candles` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.indicator_set` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `indicators.yaml:indicators` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.strategy_library` | UNVALIDATED | TRADING_RULE | ADVISORY | ARCHITECT | `strategies.yaml:classes` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.regime_cells` | NOT_APPLICABLE | TRADING_RULE | ADVISORY | ARCHITECT | `strategies.yaml:regimes` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.instrument_list` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `instruments.yaml:instruments` | **KEEP** | market / broker rule with primary-source citation |
| `engine.mode` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | USER | `signal_engine.yaml:gateway.mode` | **MERGE** | observe/submit duplicates the family certification check (signal_mode + family_submit_allowed); one family status (sec. 2.2) |
| `engine.enabled` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:enabled` | **MERGE** | yaml enabled + env MIA_SIGNAL_ENGINE: two off switches for one engine; keep one |
| `engine.strategy_enabled` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | USER | `signal_engine.yaml:rules.enabled` | **MERGE** | rules.enabled: third on/off for the engine rules; fold into family status |
| `engine.user_rules_enabled` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `user_rules.yaml:user_rules.enabled` | **REMOVE** | runtime always refuses; definitions not read; keep the research doc only |
| `engine.user_rules_definitions` | UNVALIDATED | DISPLAY | ADVISORY | USER | `user_rules.yaml:rules` | **REMOVE** | see user_rules_enabled |
| `engine.max_ideas_per_session` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `signal_engine.yaml:gateway.max_ideas_per_session` | **KEEP** | safety / data-quality rail |
| `engine.max_signal_age_min` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | ARCHITECT | `signal_engine.yaml:gateway.max_signal_age_min` | **KEEP** | safety / data-quality rail |
| `engine.universe` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `signal_engine.yaml:universe` | **KEEP** | house trading value; calibrate (status says so) |
| `engine.scanner_enabled` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `signal_engine.yaml:scanner.enabled` | **KEEP** | display / advisory tunable |
| `engine.env_switch` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `MIA_SIGNAL_ENGINE` | **MERGE** | see engine.enabled |
| `engine.mode_override_file` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `MIA_SIGNAL_ENGINE_OVERRIDE` | **MERGE** | per-machine override of engine.mode; goes with it |
| `alerts.budget` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:notifications` | **KEEP** | house trading value; calibrate (status says so) |
| `alerts.approval_lapse` | NOT_APPLICABLE | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:monitoring.approval_lapse` | **KEEP** | house trading value; calibrate (status says so) |
| `alerts.position_link` | NOT_APPLICABLE | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:monitoring.link` | **KEEP** | house trading value; calibrate (status says so) |
| `alerts.monitor_closed_linger` | VALIDATED | DISPLAY | ADVISORY | ARCHITECT | `ideas.yaml:monitoring.closed_linger_seconds` | **KEEP** | market / broker rule with primary-source citation |
| `alerts.monitor_poll` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `ideas.yaml:monitoring.poll_seconds` | **KEEP** | operations plumbing |
| `alerts.quote_stale` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `ideas.yaml:monitoring.quote_stale_seconds` | **KEEP** | display / advisory tunable |
| `alerts.max_entry_age` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:monitoring.max_entry_age_minutes` | **KEEP** | house trading value; calibrate (status says so) |
| `alerts.personal_enabled` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `PERSONAL_TRADES_ENABLED` | **REMOVE** | core Tracker kill switch, default on, never set |
| `alerts.personal_poll` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `PERSONAL_TRADES_POLL_SECONDS` | **KEEP** | operations plumbing |
| `alerts.personal_account_reads` | DECISION_PENDING | OPERATIONS | ENFORCED | USER | `tracker.yaml:tracker.account_reads` | **REMOVE** | poll/events: keep one path after the owner live check (T-1556) |
| `alerts.personal_account_read_intervals` | UNCALIBRATED | OPERATIONS | ENFORCED | ARCHITECT | `tracker.yaml:tracker.events` | **KEEP** | operations plumbing |
| `alerts.personal_plan_exit` | NOT_APPLICABLE | SAFETY_LIMIT | ADVISORY | ARCHITECT | `PERSONAL_PLAN_EXIT_ALERTS` | **REMOVE** | default on, never set |
| `data.kite_gateway_reads` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `MIA_KITE_GATEWAY_READS` | **REMOVE** | migration switch: flip on after one EQUAL session, delete direct reads + switch (T-1830) |
| `data.kite_gateway_shadow` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `MIA_KITE_GATEWAY_SHADOW` | **REMOVE** | T-1830 proof harness; delete when the gateway reads flip |
| `data.advice_table_only` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `PERSONAL_ADVICE_TABLE_ONLY` | **REMOVE** | T-1828 migration switch: flip on, delete the payload copy |
| `alerts.personal_quote_age` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `PERSONAL_QUOTE_MAX_AGE_SECONDS` | **KEEP** | safety / data-quality rail |
| `alerts.personal_session_open` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `PERSONAL_SESSION_OPEN_IST` | **KEEP** | operations plumbing |
| `alerts.personal_session_close` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `PERSONAL_SESSION_CLOSE_IST` | **KEEP** | operations plumbing |
| `alerts.tracker_quote_age` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `TRACKER_QUOTE_MAX_AGE_SECONDS` | **KEEP** | safety / data-quality rail |
| `alerts.tracker_outbox_attempts` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `TRACKER_OUTBOX_MAX_ATTEMPTS` | **KEEP** | operations plumbing |
| `data.insight_record` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `INSIGHT_RECORD` | **REMOVE** | default on, never set |
| `data.snapshot_days` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `INSIGHT_SNAPSHOT_DAYS` | **KEEP** | operations plumbing |
| `data.snapshot_symbols` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `INSIGHT_SNAPSHOT_SYMBOLS` | **KEEP** | operations plumbing |
| `data.kite_until` | DECISION_PENDING | OPERATIONS | ENFORCED | USER | `MIA_ARCHIVE_UNTIL` | **KEEP** | operations plumbing |
| `data.archive_margin` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `MIA_ARCHIVE_CLOSE_MARGIN_MIN` | **KEEP** | operations plumbing |
| `data.kite_api_key` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `ZERODHA_API_KEY` | **KEEP** | safety / data-quality rail |
| `data.kite_access_token` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `ZERODHA_ACCESS_TOKEN` | **KEEP** | safety / data-quality rail |
| `data.candle_history` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `CANDLE_HISTORY_MINUTES` | **KEEP** | operations plumbing |
| `data.candle_refresh` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `CANDLE_REFRESH_INTERVAL_SECONDS` | **KEEP** | operations plumbing |
| `data.context_freshness` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:stale_after_seconds` | **KEEP** | display / advisory tunable |
| `data.context_walls` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:walls` | **KEEP** | display / advisory tunable |
| `data.context_hint` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:hint` | **KEEP** | display / advisory tunable |
| `data.context_writer` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:writer_pressure` | **KEEP** | display / advisory tunable |
| `data.context_buildup` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:buildup` | **KEEP** | display / advisory tunable |
| `data.insight_signals_window` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:analysis_steps` | **KEEP** | display / advisory tunable |
| `data.insight_signals_weights` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:confluence_weights` | **KEEP** | display / advisory tunable |
| `data.insight_signals_votes` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:votes` | **KEEP** | display / advisory tunable |
| `data.insight_signals_direction` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:direction_bands` | **KEEP** | display / advisory tunable |
| `data.insight_signals_regime` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:regime` | **KEEP** | display / advisory tunable |
| `data.insight_signals_buyer` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:buyer` | **KEEP** | display / advisory tunable |
| `data.insight_signals_seller` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:seller` | **KEEP** | display / advisory tunable |
| `data.events_retention` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:retention_days` | **KEEP** | operations plumbing |
| `data.events_scope` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:fo_universe_only` | **KEEP** | operations plumbing |
| `data.events_fo_ban` | VALIDATED | SAFETY_LIMIT | ENFORCED | ARCHITECT | `market_events.yaml:sources.nse_fo_ban.enabled` | **KEEP** | market / broker rule with primary-source citation |
| `data.events_calendar` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:sources.nse_event_calendar.enabled` | **KEEP** | operations plumbing |
| `data.events_board` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:sources.nse_board_meetings.enabled` | **KEEP** | operations plumbing |
| `data.events_rbi` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:sources.rbi_mpc.enabled` | **KEEP** | operations plumbing |
| `data.events_expiries` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_events.yaml:sources.kite_expiries.enabled` | **KEEP** | operations plumbing |
| `ops.owner_restart_budget` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `deploy/ops.conf:OWNER_RESTART_BUDGET` | **KEEP** | safety / data-quality rail |
| `ops.freeze_start` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `deploy/ops.conf:FREEZE_START` | **KEEP** | safety / data-quality rail |
| `ops.freeze_end` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | USER | `deploy/ops.conf:FREEZE_END` | **KEEP** | safety / data-quality rail |
| `ops.freeze_tz` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:FREEZE_TZ` | **KEEP** | operations plumbing |
| `ops.disk_warn` | NOT_APPLICABLE | OPERATIONS | ADVISORY | ARCHITECT | `deploy/ops.conf:DISK_WARN_GB` | **KEEP** | operations plumbing |
| `ops.disk_fail` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:DISK_FAIL_GB` | **KEEP** | operations plumbing |
| `ops.clock_warn` | NOT_APPLICABLE | OPERATIONS | ADVISORY | ARCHITECT | `deploy/ops.conf:CLOCK_WARN_SECONDS` | **KEEP** | operations plumbing |
| `ops.clock_fail` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:CLOCK_FAIL_SECONDS` | **KEEP** | operations plumbing |
| `ops.batch_max_age` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:BATCH_MAX_AGE_SESSIONS` | **KEEP** | operations plumbing |
| `ops.batch_loop_schedule` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `batches.yaml:loop` | **KEEP** | operations plumbing |
| `ops.chain_wait_max_minutes` | UNCALIBRATED | OPERATIONS | ENFORCED | ARCHITECT | `batches.yaml:settings.chain_wait_max_minutes` | **KEEP** | operations plumbing |
| `ops.chain_rest_enabled` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:CHAIN_REST_ENABLED` | **KEEP** | operations plumbing |
| `ops.batch_live_window` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `batches.yaml:settings` | **KEEP** | operations plumbing |
| `ops.advisory_batch_jobs` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:ADVISORY_BATCH_JOBS` | **KEEP** | operations plumbing |
| `ops.ready_fail_limit` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:READY_FAIL_LIMIT` | **KEEP** | operations plumbing |
| `ops.restart_budget` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:RESTART_BUDGET` | **KEEP** | operations plumbing |
| `ops.restart_backoff` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:RESTART_BACKOFF_SECONDS` | **KEEP** | operations plumbing |
| `ops.win_watchdog_interval` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:WIN_WATCHDOG_INTERVAL_MINUTES` | **KEEP** | operations plumbing |
| `ops.dev_memory_guard` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:DEV_MEMORY_GUARD` | **KEEP** | operations plumbing |
| `ops.heavy_run_slots` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:HEAVY_RUN_SLOTS` | **KEEP** | operations plumbing |
| `ops.pw_gb_per_worker` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:PW_GB_PER_WORKER` | **KEEP** | operations plumbing |
| `ops.gate_mb_per_slot` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MB_PER_SLOT` | **KEEP** | operations plumbing |
| `ops.gate_max_jobs` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MAX_JOBS` | **KEEP** | operations plumbing |
| `ops.gate_mem_reserve_mb` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MEM_RESERVE_MB` | **KEEP** | operations plumbing |
| `ops.gate_min_free_mb` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MIN_FREE_MB` | **KEEP** | operations plumbing |
| `ops.gate_memory_high` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MEMORY_HIGH` | **KEEP** | operations plumbing |
| `ops.gate_memory_max` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_MEMORY_MAX` | **KEEP** | operations plumbing |
| `ops.gate_build_once` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:GATE_BUILD_ONCE` | **REMOVED** | T-2315 (30 Oct): deleted with the build-once path |
| `ops.gate_image_web_mb` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:GATE_IMAGE_WEB_MB` | **REMOVED** | T-2315 (30 Oct): only the build-once path used it |
| `ops.perf_capture_enabled` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:PERF_CAPTURE_ENABLED` | **KEEP** | owner: till 30 Nov 2026, then REMOVE with the probe |
| `ops.perf_probe_every_minutes` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:PERF_PROBE_EVERY_MINUTES` | **KEEP** | operations plumbing |
| `ops.perf_probe_keep` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:PERF_PROBE_KEEP` | **KEEP** | operations plumbing |
| `ops.memory_guard_free_pct` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:MEMORY_GUARD_FREE_PCT` | **KEEP** | operations plumbing |
| `ops.memory_guard_resume_pct` | NOT_APPLICABLE | OPERATIONS | ENFORCED | USER | `deploy/ops.conf:MEMORY_GUARD_RESUME_PCT` | **KEEP** | operations plumbing |
| `ops.heavy_hold_max` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:HOLD_MAX_MIN` | **KEEP** | operations plumbing |
| `ops.orphan_max_age` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:ORPHAN_MAX_AGE_MIN` | **KEEP** | operations plumbing |
| `ops.reaper_every` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `deploy/ops.conf:REAPER_EVERY_MINUTES` | **KEEP** | operations plumbing |
| `ops.batch_jobs` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `batches.yaml:jobs` | **KEEP** | operations plumbing |
| `alerts.alert_review_cuts` | UNCALIBRATED | OPERATIONS | ADVISORY | ARCHITECT | `alert_review.yaml:tags` | **KEEP** | operations plumbing |
| `alerts.held_track_promotion` | UNCALIBRATED | OPERATIONS | ADVISORY | USER | `alert_review.yaml:held_track.promotion` | **REPLACE** | owner promotion rule: use the certification standard (min_trades/t-stat) |
| `alerts.alert_candidates` | UNCALIBRATED | OPERATIONS | ADVISORY | ARCHITECT | `alert_review.yaml:candidates` | **KEEP** | operations plumbing |
| `ops.batch_recovery` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `batches.yaml:settings.recovery_sessions` | **KEEP** | operations plumbing |
| `ops.log_level` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `logging.yaml:logging.journal_level` | **KEEP** | operations plumbing |
| `ops.retention_events` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `logging.yaml:retention.operations_events_days` | **KEEP** | operations plumbing |
| `ops.retention_decision_evidence` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `logging.yaml:retention.decision_evidence_days` | **KEEP** | operations plumbing |
| `ops.telemetry_writer` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `logging.yaml:telemetry_writer` | **KEEP** | operations plumbing |
| `ops.archive_root` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `logging.yaml:archive.root` | **KEEP** | operations plumbing |
| `ops.decision_scheduler` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `DECISION_SCHEDULER_ENABLED` | **MERGE** | test-only worker switch: one MIA_BACKGROUND_WORKERS for tests |
| `ops.decision_interval` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `DECISION_SCHEDULER_INTERVAL_SECONDS` | **KEEP** | operations plumbing |
| `ops.decision_preopen` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `DECISION_SCHEDULER_PREOPEN_INTERVAL_SECONDS` | **KEEP** | operations plumbing |
| `ops.decision_idle` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `DECISION_SCHEDULER_IDLE_POLL_SECONDS` | **KEEP** | operations plumbing |
| `ops.ideas_worker` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `IDEAS_WORKER_ENABLED` | **MERGE** | see ops.decision_scheduler |
| `ops.ideas_fast_pass_degraded_after` | UNCALIBRATED | OPERATIONS | ADVISORY | ARCHITECT | `IDEAS_FAST_PASS_DEGRADED_AFTER` | **KEEP** | operations plumbing |
| `ops.ideas_fast_pass_stall_seconds` | UNCALIBRATED | OPERATIONS | ADVISORY | ARCHITECT | `IDEAS_FAST_PASS_STALL_SECONDS` | **KEEP** | operations plumbing |
| `ops.replay_defaults` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `mia/replay_lab/settings.yaml:replay` | **KEEP** | operations plumbing |
| `ops.selection_model` | NOT_APPLICABLE | TRADING_RULE | ADVISORY | ARCHITECT | `selection.yaml:model` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.selection_publish` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `selection.yaml:publish` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.selection_regime` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `selection.yaml:regime` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.validation_split` | NOT_APPLICABLE | TRADING_RULE | ENFORCED | ARCHITECT | `validation.yaml:split` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.validation_minimum` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `validation.yaml:minimum_sample` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.reporting_baseline` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `validation.yaml:reporting` | **KEEP** | display / advisory tunable |
| `ops.validation_promotion` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `validation.yaml:promotion` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.validation_labelling` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `validation.yaml:labelling` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.validation_backtest_gate` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `validation.yaml:backtest_gate` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.backtest_stats` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `backtest.yaml:gate_cache` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.backtest_modelled` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `backtest.yaml:engine.modelled` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.backtest_equity` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `backtest.yaml:engine.equity` | **KEEP** | house trading value; calibrate (status says so) |
| `ops.backtest_blackout` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `backtest.yaml:fetch.blackout_ist` | **KEEP** | operations plumbing |
| `ops.backtest_rate` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `backtest.yaml:fetch.rate_limit_per_second` | **KEEP** | operations plumbing |
| `safety.host_guard` | DECISION_PENDING | SAFETY_LIMIT | ENFORCED | ARCHITECT | `MIA_HOST_GUARD` | **REPLACE** | DNS-rebinding guard defaults OFF; industry standard is always on: switch on, delete the switch |
| `safety.allowed_hosts` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `MIA_ALLOWED_HOSTS` | **KEEP** | safety / data-quality rail |
| `safety.allowed_origins` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `MIA_ALLOWED_ORIGINS` | **KEEP** | safety / data-quality rail |
| `safety.clock_warn` | NOT_APPLICABLE | SAFETY_LIMIT | ADVISORY | ARCHITECT | `MIA_CLOCK_WARN_SECONDS` | **KEEP** | safety / data-quality rail |
| `safety.config_snapshot_check` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `MIA_CONFIG_SNAPSHOT_CHECK_SECONDS` | **KEEP** | safety / data-quality rail |
| `safety.test_mode` | UNVALIDATED | SAFETY_LIMIT | ENFORCED | USER | `mia/replay_lab/settings.yaml:test_mode.enabled` | **MERGE** | enabled + MIA_TEST_MODE + allow_during_market_hours: one fixed rule |
| `safety.test_mode_market_hours` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `mia/replay_lab/settings.yaml:test_mode.allow_during_market_hours` | **KEEP** | the real rule (no TEST data in the live session); keep as fixed behaviour |
| `safety.test_mode_env` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `MIA_TEST_MODE` | **MERGE** | see safety.test_mode |
| `safety.engine_loopback` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `signal_engine.yaml:service` | **KEEP** | safety / data-quality rail |
| `safety.strict_stack` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `signal_engine.yaml:strict_stack` | **KEEP** | safety / data-quality rail |
| `safety.orchestrator_host` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `ORCHESTRATOR_HOST` | **KEEP** | safety / data-quality rail |
| `safety.orchestrator_port` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `ORCHESTRATOR_PORT` | **KEEP** | operations plumbing |
| `alerts.tiers` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:tiers` | **KEEP** | display / advisory tunable |
| `alerts.retired` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:retired` | **KEEP** | display / advisory tunable |
| `alerts.grouping` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:grouping` | **KEEP** | display / advisory tunable |
| `alerts.sound` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:sound` | **KEEP** | display / advisory tunable |
| `alerts.opening_quiet` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:opening_quiet` | **KEEP** | display / advisory tunable |
| `alerts.queue` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:queue` | **KEEP** | display / advisory tunable |
| `alerts.load` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:load` | **KEEP** | display / advisory tunable |
| `alerts.user_cap` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `alerts.yaml:user_cap` | **KEEP** | display / advisory tunable |
| `alerts.service` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:service` | **KEEP** | display / advisory tunable |
| `alerts.desk_watch` | UNVALIDATED | DISPLAY | ADVISORY | USER | `alerts.yaml:desk_watch` | **KEEP** | display / advisory tunable |
| `alerts.new_idea_sound` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `alerts.yaml:new_idea_sound` | **KEEP** | display / advisory tunable |
| `alerts.new_idea_sound_until` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `alerts.yaml:new_idea_sound_until` | **KEEP** | display / advisory tunable |
| `alerts.daily_summary_from` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `alerts.yaml:daily_summary_from` | **KEEP** | display / advisory tunable |
| `rules.strategy_families` | UNVALIDATED | TRADING_RULE | ADVISORY | ARCHITECT | `strategies.yaml:families` | **KEEP** | house trading value; calibrate (status says so) |
| `data.context_live_sources` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `market_context.yaml:live_sources` | **KEEP** | display / advisory tunable |
| `data.context_warm_lead` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `market_context.yaml:warm_lead_minutes` | **KEEP** | operations plumbing |
| `data.insight_signals_components` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:component_weights` | **KEEP** | display / advisory tunable |
| `data.events_fo_ban_cutoff` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `market_events.yaml:sources.nse_fo_ban.evening_cutoff_ist` | **KEEP** | safety / data-quality rail |
| `engine.gateway_retries` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:gateway.retries` | **KEEP** | operations plumbing |
| `engine.sessions` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:sessions` | **KEEP** | operations plumbing |
| `engine.ws` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:ws` | **KEEP** | operations plumbing |
| `engine.reconcile` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `signal_engine.yaml:reconcile` | **KEEP** | keep the block; REMOVE leaf live_enabled (false since T-281, never on) |
| `data.insight_signals_atm` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:atm_signals` | **KEEP** | display / advisory tunable |
| `rules.risk_gate_details` | NOT_APPLICABLE | SAFETY_LIMIT | ENFORCED | ARCHITECT | `risk.yaml:idea_gate` | **KEEP** | safety / data-quality rail |
| `rules.relative_volume` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `ideas.yaml:relative_volume` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.approval_quote` | UNCALIBRATED | SAFETY_LIMIT | ENFORCED | ARCHITECT | `ideas.yaml:approval_quote` | **KEEP** | safety / data-quality rail |
| `rules.backtest_gate_thresholds` | UNCALIBRATED | TRADING_RULE | ADVISORY | ARCHITECT | `risk.yaml:backtest_gate` | **KEEP** | house trading value; calibrate (status says so) |
| `engine.rules_all` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `signal_engine.yaml:rules` | **REPLACE** | "user spec" values (30 min cooldown, 1.5x volume, RSI zone): replay-calibrate before any submit |
| `engine.scanner` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `signal_engine.yaml:scanner` | **KEEP** | display / advisory tunable |
| `engine.candidate_filters` | UNVALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `signal_engine.yaml:candidate_filters` | **REMOVE** | all three filters off since T-303 in an observe-only engine |
| `rules.picks_board` | UNCALIBRATED | TRADING_RULE | ENFORCED | USER | `picks.yaml:board` | **REPLACE** | owner preference used as rule: replay-calibrate |
| `rules.picks_tracking` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `picks.yaml:tracking` | **KEEP** | house trading value; calibrate (status says so) |
| `rules.picks_selection` | UNCALIBRATED | TRADING_RULE | ENFORCED | ARCHITECT | `picks.yaml:selection` | **KEEP** | house trading value; calibrate (status says so) |
| `limits.risk_budget` | DECISION_PENDING | DISPLAY | ADVISORY | USER | `risk_budget.yaml:risk_budget` | **KEEP** | display / advisory tunable |
| `limits.broker_rules` | VALIDATED | DISPLAY | ADVISORY | ARCHITECT | `broker_rules.yaml:zerodha` | **KEEP** | market / broker rule with primary-source citation |
| `rules.exchange_freeze_quantity` | VALIDATED | TRADING_RULE | ADVISORY | ARCHITECT | `instruments.yaml:freeze_quantity` | **KEEP** | market / broker rule with primary-source citation |
| `data.candle_max_jump_pct` | UNCALIBRATED | OPERATIONS | ENFORCED | ARCHITECT | `mia/data_quality/validate.py:candle_quality.max_jump_pct` | **KEEP** | operations plumbing |
| `rules.option_guide_model` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `option_guide.yaml:model` | **KEEP** | display / advisory tunable |
| `rules.option_guide_plan` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `option_guide.yaml:plan` | **KEEP** | display / advisory tunable |
| `rules.option_guide_flags` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `option_guide.yaml:flags` | **KEEP** | display / advisory tunable |
| `data.option_guide_iv_history` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `option_guide.yaml:iv_history` | **KEEP** | display / advisory tunable |
| `data.event_calendar` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `event_calendar.yaml:events` | **KEEP** | display / advisory tunable |
| `rules.idea_quote_ttl` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `IDEAS_QUOTE_TTL_SECONDS` | **KEEP** | operations plumbing |
| `rules.idea_quote_timeout` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `IDEAS_QUOTE_TIMEOUT_SECONDS` | **KEEP** | operations plumbing |
| `rules.idea_quote_max_age` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `IDEAS_QUOTE_MAX_AGE_SECONDS` | **KEEP** | operations plumbing |
| `alerts.early_exit.enabled` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `early_exit.yaml:enabled` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.bar_minutes` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:bar_minutes` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.max_bar_age_bars` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `early_exit.yaml:max_bar_age_bars` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.worker_interval_seconds` | NOT_APPLICABLE | DISPLAY | ADVISORY | ARCHITECT | `early_exit.yaml:worker_interval_seconds` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.severity` | NOT_APPLICABLE | DISPLAY | ADVISORY | USER | `early_exit.yaml:severity` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.underlying_invalidation` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:underlying_invalidation` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.vwap_ema` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:vwap_ema` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.momentum_reversal` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:momentum_reversal` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.index_alignment` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:index_alignment` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.time_stop` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:time_stop` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.near_stop` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:near_stop` | **KEEP** | display / advisory tunable |
| `alerts.early_exit.opening_quiet` | UNCALIBRATED | DISPLAY | ADVISORY | USER | `early_exit.yaml:opening_quiet` | **KEEP** | display / advisory tunable |
| `alerts.liquidity_hysteresis` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:liquidity_hysteresis` | **KEEP** | display / advisory tunable |
| `alerts.alert_clear` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:alert_clear` | **KEEP** | display / advisory tunable |
| `alerts.approach_hysteresis` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `alerts.yaml:approach_hysteresis` | **KEEP** | display / advisory tunable |
| `data.insight_buildup_materiality` | VALIDATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:buildup_materiality` | **KEEP** | market / broker rule with primary-source citation |
| `data.insight_walls_weak_margin` | UNCALIBRATED | DISPLAY | ADVISORY | ARCHITECT | `insight_signals.yaml:walls.weak_margin_pct` | **KEEP** | display / advisory tunable |
| `rules.risk_free_rate` | VALIDATED | TRADING_RULE | ENFORCED | ARCHITECT | `market_rates.yaml:risk_free_rate` | **KEEP** | market / broker rule with primary-source citation |
| `rules.rule_sets` | NOT_APPLICABLE | OPERATIONS | ADVISORY | ARCHITECT | `rule_sets.yaml:families` | **KEEP** | operations plumbing |
| `data.kite_limits` | VALIDATED | OPERATIONS | ENFORCED | ARCHITECT | `kite_limits.yaml:families` | **KEEP** | market / broker rule with primary-source citation |
| `data.kite_limiter_lanes` | NOT_APPLICABLE | OPERATIONS | ENFORCED | ARCHITECT | `kite_limits.yaml:lanes` | **KEEP** | operations plumbing |
| `data.kite_history_max_days` | UNVALIDATED | OPERATIONS | ENFORCED | ARCHITECT | `kite_limits.yaml:history_max_days` | **KEEP** | operations plumbing |
