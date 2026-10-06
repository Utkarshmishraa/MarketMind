# MAP-decision-lineage: raw market data -> user-visible alert / idea / pick / signal / approval card (Agent L, 6 Oct 2026)

Basis: committed code c2a4309, read by Agent L. Paths are `mia/<path>:function` (line numbers where stable). "Config" lists the files/keys/env that parameterise the hop. Paths relative to `mia/` unless stated. Companion: MAP-architecture.md (service map), MAP-llm-touchpoints.md.

## 0. Summary: how many independent decision engines exist

There is NO single decision engine. A user can be shown directional/option recommendations by at least NINE code paths that do not share indicator code, regime vocabulary, sizing, calendar parsing, or gate. They are never reconciled against each other. In current committed configuration (SHADOW mode, backtest gate `shadow`, signal-engine gateway `observe`, Telegram forwarding OFF, Notifier unit not installed) the user-facing surfaces are the Orchestrator dashboard (:8001, also embedded in :3000), the Athena client pages (:3000), the Insight UI (:4173) and AIAD web (:3100).

| # | Engine | Underlyings | Bar/data | Entry rule source | Gate before user sees it | Surfaces as |
|---|---|---|---|---|---|---|
| E1 | NIFTY decision pipeline | NIFTY index only | Kite 5m/15m candles of the INDEX token 256265 + NIFTY-50 quotes + Insight chain | regime.py + direction.py + forecast.py scoring (hand weights) | providers_agree (>=2 independent live sources), RiskEngine, release gates for ALERT | Decision card WATCH_*/ARMED_*; ALERT_* structurally unreachable (see 1.4) |
| E2 | Ideas: daily equity setups + intraday equity | NIFTY Total Market stocks (min price/turnover) | daily bars (Kite), 15m bars | ideas/equity.py `find_setups`, `find_trigger` (EMA20/50/200 stack, RSI band, 20-day high/low, volume) | policy budgets, backtest_gate (shadow), risk_gate `idea_gate.mode: enforce`, user approval | Inbox STOCK_IDEA, WATCHLIST |
| E3 | Ideas: intraday stock-option | F&O stocks | daily MACD hist & EMA9 bias + 5m opening-range break + option bars | ideas/options.py `option_bias`, `find_intraday_signal`, `choose_contract`, `premium_levels` (Black-Scholes) | same as E2 + F&O ban + liquidity quote at approval | Inbox OPTION_IDEA |
| E4 | Ideas: staged options (watch->idea->activated) + NIFTY index staged + 09:30 INDEX_PLAN | F&O stocks + NIFTY 50 | 1m bars of underlying and option | ideas/staged.py (prior-day high/low break "mirrors the observed external workflow" = Liquide) | same | Inbox WATCHLIST/OPTION_IDEA, INDEX_PLAN card |
| E5 | Signal engine (EMA44/200 pullback, CE/PE) | F&O stocks + NIFTY 50 + NIFTY BANK (index volume from FUT) | live ticks -> 1m/5m bars | signal_engine/rules.py `evaluate`, state.py `step` | gateway observe/submit; engine-side window/limits; Orchestrator `signal_router.evaluate` | "observed signals" board (observe) ; UNPROVEN idea in inbox only if BOTH sides say submit |
| E6 | Picks board | stocks | reads E2/E4 "approaching" rows + engine scanner | ideas/picks.py `score_row`, `slotting` (composite, picks.yaml) | none beyond picks `_hard`/`_pickable`; "decision support only" | Picks panel (frozen top N) |
| E7 | Insight data analytics | NIFTY, BANKNIFTY... | 1-minute Kite chain snapshots | insight_data/signals.py `combine`, atm_api `symbol_entry` (AlphaTrend, OTT, ADX, PCR, walls); weights config/insight_signals.yaml | none (INSUFFICIENT_DATA text) | Insight UI :4173 cards: confluence, "decision", ATM BUY_CE/BUY_PE/SELL_*, best_buyer_trade/best_seller_trade, `top_recommendation`, seller/buyer strategy templates; Orchestrator market-context reads confluence as information |
| E8 | Athena: ticker intelligence / recommendations / position intelligence | NIFTY-50/NSE/BSE universe, user holdings | daily candles + live quotes + news | athena/.../ticker_intelligence_service (3,343 lines), recommendation_service (ATR stop, Kelly), position_intelligence (ADD/HOLD/TRIM/EXIT), decision_fusion | `_evaluate_alert_gate` inside Athena; `fno_risk_gate` (own hard-coded limits) | Athena client: alerts, opportunities, portfolio actions, F&O page |
| E9 | Orchestrator premarket "game plan", option guide, market-context, risk budget | NIFTY etc. | existing reads | read-model composition | n/a (information only) | Plan / Option guide / Context / sizing panels |

Replay/selection (replay_lab/selection: walk-forward model, features, regime) is OFFLINE; the live gate imports only its `regime` helpers (backtest_gate.py:377-378) and the nightly gate cache.

Do they disagree? Yes by construction: (a) E1 and E4/E5 can simultaneously say WATCH_CE on NIFTY and the NIFTY staged engine PE; no cross-check exists; (b) E7 `direction_bands` (>=60 bullish) vs E1 direction strengths vs E5 macro filter use different trend definitions (section 5); (c) E8 regime labels (TRENDING_LOW...) vs E1 (TRENDING_BULLISH...) vs gate (TREND_UP|vol); (d) three F&O liquidity gates (Orchestrator risk.yaml `option_quality`, Athena `fno_risk_gate` constants, Insight none). Nothing in code detects or reports inter-engine disagreement.

## 1. E1: NIFTY decision pipeline (Orchestrator)

### 1.1 Hops
1. Clock: `decision_scheduler.DecisionScheduler.loop` (every 30 s in OPENING..CLOSING, 60 s pre-open; env `DECISION_SCHEDULER_*`; session from `session.MarketSessionEngine.current_session`, calendar `market_calendar.json`).
2. `api.run_decision_cycle` -> `providers.ProviderManager.refresh` (`_fetch_zerodha` Kite quote `NSE:NIFTY 50` direct with Athena session file; `_fetch_fyers` index prices from remote Insight `INSIGHT_API_BASE_URL`; `fetch_kite_indices` from :8004). Config: env `ORCHESTRATOR_FRESHNESS_SECONDS` (60), `ORCHESTRATOR_MAX_PRICE_DISAGREEMENT_PCT` (0.1), `ZERODHA_NIFTY_INSTRUMENT`.
3. `engine.providers_agree` + `independence_key`: Kite-derived (including `INSIGHT / KITE_LIVE`) collapses to ZERODHA; needs >=2 distinct sources within tolerance.
4. `pipeline.run_analysis`: Kite candles (5m, 14 d; 15m, 30 d) for token 256265 -> `candles.CandleManager` -> `indicators.compute_snapshot` (EMA20/44/200, ATR14, Supertrend(7), RSI, Bollinger, ROC; VWAP from the index candles) -> `breadth.compute_breadth` (NIFTY-50 constituent batch quotes) -> `regime.classify_regime` -> 15m regime -> `direction.determine_direction` -> option evidence `provider_manager.fetch_insight_options` + `instruments.get_contract_facts().fresh` (lot, strike step, expiry) + `insight_options.option_metrics` -> `forecast.ForecastEngine.evaluate` -> `risk.RiskEngine.evaluate(RiskContext)` (reads `risk.yaml`; daily state from Tracker `/api/tracker/risk-day`) -> `context_blocks` (HIGHER_TIMEFRAME_UNAVAILABLE, HOURLY_CONTEXT_*).
5. `engine.DecisionEngine.create_decision`: token via `_map_decision` (ENTRY_TRIGGERED->ALERT_*, WATCH_*, ARMED->ARMED_*), forced NO_TRADE if `not provider_agreement`, risk BLOCKED, or entry without ALLOWED risk; ALERT mode adds `alert_release_blocks` (`release.release_status`, `release_approval.json` + strategy validation report). `tracked_setup` must validate or the entry becomes TRADE_PLAN_INCOMPLETE_OR_INVALID. Persist `repository.save_decision` with evidence bundle (`configuration_version`).
6. Fan-out: `decision_events.publish` (SSE), `aiad_validation.submit` (advisory), outbox -> `deliver_outbox` -> inbox (only ALERT_* in PAPER/ALERT mode, storage.py:292) ; `deliver_handoffs` -> Tracker `/api/trades`.
7. Surface: dashboard `dashboard.js` polls `/api/orchestrator/decision|status|market/regime|options|...` (30 s).

### 1.2 Config / parameters
`indicators.yaml` is NOT read for parameters (hash only, release.py:26); parameters are literals in `indicators.py`/`pipeline.py`/`regime.py`/`direction.py`/`forecast.py` (hand-set weights and thresholds; Agent C/G audit). Mode: env `ORCHESTRATOR_TRADING_MODE` only (`risk.yaml mode:` ignored, engine.py:15-47). Release: `config/release_approval.json` (absent).

### 1.3 Gates in order (committed config)
provider agreement (needs the remote Insight Fyers feed: `INSIGHT_API_BASE_URL`, http, non-loopback) -> option evidence VALID (contract facts fresh after 08:35, ATM window verified, lots from units) -> RiskEngine (fail-closed on missing option stop/target) -> higher-timeframe/hourly context -> in ALERT mode release gates.

### 1.4 Reachability finding (see W1-L L-001)
`pipeline.run_analysis` passes `option_stop=None, option_target_1=None` (pipeline.py:334-336) so `risk.py:394-396` always emits OPTION_STOP_UNAVAILABLE / OPTION_TARGET_UNAVAILABLE -> `risk_decision == BLOCKED`; and no code sets `analysis["trade_setup"]` (grep: consumers engine.py:347, handoff.py:10, release.py:69, evidence_image.py:51, option_charts.py:13; no producer). Therefore ALERT_CE/ALERT_PE from E1 cannot be produced; the tracker handoff path `deliver_handoffs`, `handoff.tracked_setup`, `/api/trades`, outbox `ALERT` delivery, the evidence image and option-chart evidence of E1 are dead in practice. Only WATCH/ARMED tokens and `NO_TRADE` can reach the dashboard (verified by reading; no runtime reproduction possible offline; second verification = grep of producers).

## 2. E2-E4: ideas engine (Orchestrator `ideas/`)

### 2.1 Hops (live)
1. Worker: `api.lifespan` -> `ideas_worker` = `IdeasService.worker` (env `IDEAS_WORKER_ENABLED`, `IDEAS_*` tuning, `IDEAS_KITE_HISTORY_RPS` default 2/s, `PassTuning`). Credentials check `_credentials_ready` (Athena session file).
2. Universe: `IdeasService.members` downloads `niftyindices.com/.../ind_niftytotalmarket_list.csv` (external, unauthenticated, plain parse, >=500 rows sanity). Instruments/lots: `catalogue()` from Kite instruments (`Contract` with lot_size, expiry).
3. Daily bars: `refresh_daily` (Kite) -> `IdeaStore.upsert_daily_bars`; contexts `equity.daily_contexts` (EMA20/50/200, RSI, ATR, 20/50/252 highs/lows, volume ratio) with `ideas/series.py` indicator helpers.
4. `scan()`: `scan.rank_universe` -> BUY/SELL "APPROACHING" rows (score = `0.85*setup.score + 15*RS percentile`; setup score weights 30/25/12/15/20/10 are literals in equity.py `_score`) -> `store.save_scan` -> `top_view` (/ideas/top). Config `ideas.yaml` `universe, equity, ranking`.
5. Slow pass (300 s): `slow_pass` -> equity: `simulate_equity` (15m bars) ; options: `simulate_options` (5m bars, option bars, `options.choose_contract`, `premium_levels`). Fast pass (15 s): `fast_pass` -> `staged_pass` -> `find_watch`/`find_breakout_at`/`simulate_staged` (1m) + `_post_index_plan` (NIFTY 09:30 levels).
6. `_commit`: `policy.apply_notification_budget`, `apply_staged_budget`, `silence_duplicate_options`; `store.backtest_screen` (gate verdict; routing only if `backtest_gate.mode == enforce`).
7. `IdeaStore.save_ideas`: appends immutable events, `risk_gate` evidence stamp (`_entry_stamp`), levels coherence (`levels_issue` T-335), `inbox.accept_in` (category WATCHLIST / OPTION_IDEA / STOCK_IDEA) -> status PENDING_APPROVAL (or HELD_BACKTEST in enforce); triggers `aiad_validation.submit_idea`.
8. Surface: dashboard `ideas-view.js` -> `/api/orchestrator/inbox`, `/ideas`, `/ideas/top`, `/monitor`; `annotate_gate` adds `risk_gate` (idea_gate.mode enforce: BLOCKed cards are not pending, approving needs written override), `liquidity` quote (`ideas/liquidity.option_quote` from :8004), `backtest_gate` verdict, `blocked_by` (INVALID_LEVELS), early-exit warnings.
9. Approval: `POST /inbox/{id}/approve` (router.py:500): `monitor.check_before_approval` (lapse windows), INFO_ONLY/HELD_BACKTEST refusals, `liquidity.block_reason` (no live liquid quote -> 409), INVALID_LEVELS (no override), risk BLOCK needs override text >=10 chars -> `inbox.decide` -> `equity_handoffs` outbox (STOCK_IDEA) -> Tracker `/api/equity-ideas`; F&O: `monitor.create_link_on_approval` (waits for the user's own entry; MIA places no order). Forward to Notifier only if `NOTIFICATION_FORWARDING_ENABLED` and `NOTIFICATION_SERVICE_URL` (unit absent).
10. Post-entry: `monitor` (lapse sweeper 60 s), `early_exit` (T-331, config/early_exit.yaml), Tracker monitor (stop/target transitions via Orchestrator quotes), `record_outcomes` (idea_outcomes), `session_outcomes`, nightly `scoreboard`.

### 2.2 Config files per hop
`ideas.yaml` (universe/equity/options/ranking/notifications/staged/exits/entry_timing/monitoring), `risk.yaml` (`idea_gate`, `option_quality`, `trading`, `entry`, `session_rules`, `backtest_gate`), `strategies.yaml` + `backtest.yaml` + `validation.yaml` + `costs.yaml` (gate cache), `alerts.yaml` (display), `early_exit.yaml`, `instruments.yaml` (index roots), `market_calendar.json`, `batches.yaml` (nightly inputs). Decorative keys found: `equity.breakout.lookback_sessions`, `equity.pullback.touch_sessions` (windows 20 and 3 are literals in `equity.daily_contexts`, equity.py:60-61).

### 2.3 Provenance caveat
`ideas.yaml` header: "Fitted to three externally published alerts (AZAD, MARKSANS, APLAPOLLO PE, 29 Sep-1 Oct 2026). Three samples are a hypothesis"; staged module docstring: "Mirrors the observed external workflow" (Liquide). `equity.flash` has stop 1.5 ATR vs target 0.75 ATR (R:R 0.5, annotated "needs >67% hit rate").

## 3. E5: signal engine (separate process :8005)

1. `service.main` -> guard (CPU only) -> `Engine.start` -> credentials (session file via `collector.read_credentials`) -> `load_universe` (config `signal_engine.yaml universe`; `universe_rank` when `liquidity_top_n`).
2. Warm-up: `warmup`/`backfill` read nightly `replay_lab/data/minute_history/minute/<SYM>.json` (batch job `minute_history`) and Kite REST fill (`_backfill`, `_on_gap`).
3. Live: `collector.KiteTickerAdapter` -> spool (write-ahead NDJSON) -> `Engine.on_tick` -> `bars` (1m/5m builders, `_on_1m`, `_on_5m`) -> `indicators` (numba/polars; `*_ref` reference implementations) -> `filters` (optional, off) -> `rules.evaluate(side, ctx, st, cfg)` -> `state.step` (WATCH->ARMED->TRIGGERED->COOLDOWN, SQLite `engine.sqlite3`) -> `gateway.Gateway.deliver` POST `/api/orchestrator/signals`.
4. Orchestrator `signal_router.build_router`: validation (loopback only, no browser headers, rate limit 60/min, schema), `evaluate`; `observe` (default: both engine and Orchestrator config must say submit to create an idea) -> `engine_signals` row status `observed` + `would_be`; `submit` -> `options.choose_contract`/`premium_levels` + risk gate -> idea family INTRADAY_44EMA_PULLBACK (UNPROVEN) into inbox (same inbox path as 2.1 step 7-9).
5. Surfaces: `observed_signals.ObservedSignals.view` (live tracking from engine LTP samples folded into synthetic 1m bars in memory; rules copied from `signal_engine.outcomes`, parity-tested only in tests), Engine strip (`engine-strip.js`), scanner (`/api/orchestrator/scanner`, picks inputs).
Config: `signal_engine.yaml` (`gateway.mode`, rules, filters, scanner, universe, pre-filter; read by BOTH processes), `costs.yaml`, `validation.yaml` (offline reports). Shadow outcome: `signal_engine.outcomes` nightly (not in `batches.yaml`; UNVERIFIED who runs it).

## 4. E6: picks board / E9 read models
- Picks: `PicksService.worker` (supervised, optional) -> `_read_sources` (`/ideas/top` same process + engine `:8005/scanner` loopback) -> `components`/`score_row` (config/picks.yaml) -> `slotting`/`step` (frozen between re-rank times) -> `advance_row` WATCHING->...->outcome; evidence `backtest_evidence` (replay_lab.backtest.lookup) with its own `wilson`.
- Premarket plan: `PremarketPlanService` assembles market-context (Insight :8004), picks, scanner, stored regime, risk.yaml, risk budget, ban list, event calendar, last-session outcomes. Option guide: Insight chain + Black-Scholes (`option_guide.yaml`, IV history from Insight `snapshots.db` file). Risk budget: `risk_budget.idea_sizing` (display only).

## 5. E7: Insight data analytics (:8004) -> Insight UI (:4173)
Chain: Kite quote/instruments -> `chain.InsightData` (`option_chain`, `oi_analytics`) -> `snapshots.Recorder` (1/min to `snapshots.db`) -> `signals.compute` (config `insight_signals.yaml`) -> `signals_api.confluence_payload/decision_payload/smart_money_payload`, `atm_api.symbol_entry` (`BUY_CE`/`BUY_PE` when strike score >=65 + OTT + build-up agree; TQS; `top_recommendation`), `seller_strategy`/`buyer_strategy` templates (defined-risk iron condor; targets/stops as percent of premium). All stamped UNCALIBRATED in YAML. Source selector (`providers.SourceRouter`) can serve the REMOTE (Fyers) Insight instead of Kite; payload carries `provider`.

## 6. E8: Athena (:8000)
Ticker scanner `ticker_intelligence_service.run_ticker_scan` (`_scanner_loop`, universe NIFTY-50/NSE/BSE, `_evaluate_alert_gate`, `_derive_signal`, `_persist_alert_candidate`, SSE `/tickers/alerts/stream`), `recommendation_service.generate_recommendation` (ATR stop/target, Kelly, long-only `entry - stop` sizing), `position_intelligence.build_position_intelligence` (ADD/HOLD/TRIM/EXIT + scenario probabilities), `decision_fusion_service.fuse_holding_decision`, `signal_calibration_service` (runtime parameter profiles, walk-forward calibration, `signal_feedback`), `market_regime.classify_regime` (4 regimes by ADX25/ATR%2, daily NIFTY 50), `fno_risk_gate.evaluate_fno_risk` (constants: freshness 30 s, OI 100,000, volume 100,000, spread 5%). Athena has its own SQLite DBs and its own strategy set (`strategies/*.py`, ensemble). Surfaces: Athena client pages (signals, analysis, portfolio, fno, chat). F&O demo analytics are served as UNAVAILABLE with a DEMO label (`fno_controller._served_demo`).

## 7. Tracker / outcome side (not recommendation, but it feeds gates)
`personal_trades` (Kite positions/trade-journal via Athena) -> `fills_basis` (legs, P&L) -> `/api/tracker/risk-day` (daily realised loss, trades) consumed by E1 `_tracker_day_state` and E2-E4 `risk_gate.day_state_from_tracker` (daily loss/trade-count checks). Tracker `monitor`/`lifecycle` give STOP_NEAR/stop-hit transitions for approved trades; `early_exit` merges with them.

## 8. Every code path that can produce a user-visible "recommendation", with gating

| Path | Visible as | Gating in committed config | Operator-visible label |
|---|---|---|---|
| E1 decision WATCH/ARMED | Decision card, SSE, history | provider agreement; risk; not ALERT-capable (L-001) | tokens WATCH_CE/ARMED_PE... |
| E1 ALERT_* | would be inbox + tracker handoff | unreachable (L-001) | n/a |
| E2/E3/E4 inbox events (IDEA, ACTIVATED, NEW_IDEA, WATCHLIST, targets/stops) | Approval inbox, alerts feed, sound for CRITICAL | budgets, risk_gate enforce w/ override, backtest gate SHADOW (does not block), liquidity at approval, lapse windows | "UNPROVEN"? (family status only for engine family; ideas.yaml says uncalibrated) |
| E4 INDEX_PLAN | "INTRADAY LEVELS NIFTY" card | shadow: shown as normal card, approvable | no backtest (info_only only in enforce) |
| E5 observed signals | Observed board + Engine strip | observe mode; none | "UNPROVEN", "observed" |
| E5 submit mode ideas | inbox INTRADAY_44EMA_PULLBACK | both-side `submit`, window, max_ideas, risk gate | UNPROVEN |
| E6 picks | Picks panel | none (decision support only) | WATCHING status, composite score |
| E7 Insight cards | :4173 UI, market-context hints | none; UNCALIBRATED | "decision support" text in YAML only |
| E8 Athena alerts/recs/position actions | Athena client | Athena's own gates | AI commentary (LLM) adjunct |
| Premarket plan, option guide, risk budget, early-exit warnings | panels / ACTION-tier alerts | information-only; early-exit alerts fire on rules | "INFORMATION ONLY" |
| AIAD assessment SUPPORTED/CONTRADICTED/INCONCLUSIVE | badge on cards | advisory; no gate reads it (grep) | advisory |
| Telegram | none | forwarding off + notifier not installed | n/a |

## 9. Parallel implementations on this lineage (facts for other agents)

| Concern | Implementations (file:function) | Differences found |
|---|---|---|
| Wilson interval | `ideas/picks.py:250 wilson`, `risk_budget.py:140 wilson_lower`, `replay_lab/baseline.py:49 wilson_interval`, `replay_lab/tools/early_exit_study.py:35 wilson`, `signal_engine/replay_report.py:72 wilson` (validation.py/variants.py reuse it), `aiad/analytics/trades.py:64 wilson_interval` | 6 (not 3); z=1.96 vs 1.959964 vs config `ci_level`; return types differ (list / float / tuple); no shared tested helper |
| Lot size | Kite contract facts `instruments.py:340 lot_size` (E1), `Contract.lot_size` from catalogue (E2-E4), `instruments.yaml` via `insight_data/providers._config_lot_sizes`, user-typed `manual_trades.lot_size`, Athena demo `contract_size=75`, `units_to_lots` (pipeline.py:405) | Config vs Kite vs user-entered; lot changes by NSE circular would diverge |
| Sizing / lots that fit | `risk_gate._lot_risk` (fixed `idea_gate.lots: 1`), `risk_budget.idea_sizing` (budget // all-in loss incl. costs+slippage, capital cap), `option_guide._lots_fit` (floor, modelled theta/delta), `ideas/levels.risk_block`, Athena `position_sizing.calculate_position_size` (2% x confidence x account) and `calculate_risk_budget_position_size` (long only) | Five formulas, different cost treatment; Athena scales risk by confidence |
| Session calendar / hours | 11 parsers of `market_calendar.json` (MAP-architecture section 6) + literals 09:15/15:30 repeated in ~15 files | Different treatment of unverified year, `special_sessions_pending_times`, 15:30 inclusivity, pre-open boundaries (insight_data/chain.py:34-51 ignores `year`/`sources`/pending list and treats an unreadable calendar as "no holidays") |
| Regime vocabulary | `orchestrator/regime.py` (TRENDING_BULLISH/BEARISH, RANGE_BOUND, BREAKOUT*, ...), Athena `market_regime.py` (TRENDING_LOW...), gate `strategies.yaml` `<TREND_UP|TREND_DOWN|RANGE>|<vol>`, `replay_lab/selection/regime.py` (ADX/ATR percentile), Insight `bias_label`/`direction_bands`, signal engine macro/index-trend filter | `regime_vocab.py` renames only for display; no live decision uses the canonical vocabulary except the gate |
| EMA/ATR/RSI | `orchestrator/indicators.py` (SMA-seeded EMA, Wilder ATR/RSI), `ideas/series.py` (EMA/Wilder seeded with first value; RSI delta[0]=0; RSI None when loss==0), `signal_engine/indicators.py` (`*_ref` + numba), `insight_data/signals.py` (SMA-seeded EMA, ATR as SMA of TR, Wilder RSI), Athena `holding_analysis_service._ema/_rsi/_atr` and `market_data_service._rsi/_atr` (numpy/pandas), `api.py:1054` inline `_ema`, `replay_lab/selection/regime.py` ADX | Seeds and ATR definition differ; agent C owns numerical certification |
| Costs | `replay_lab/outcomes.costs_for`, `replay_lab/baseline.cost_rupees_from_model`, `signal_engine/validation.option_costs`/`equity_costs`, `risk_budget.round_trip_costs`, `session_outcomes._rupees`, `trade_tracker/personal_trades` | All read `costs.yaml` but via six code paths |
| Option pricing (Black-Scholes) | `ideas/options.py:bs_price/implied_vol`, `insight_data/options.py:bs_price/implied_volatility`, `signal_engine/validation.py:bs_price`, `replay_lab/backtest/engine.py`, `option_guide.py` | Five BS implementations, risk-free 0.065 set in 3 places (ideas.yaml, option_guide.yaml, backtest.yaml) |
| Calendar events/ban | `market_events` (NSE ban list) via batch job AND ban-list timer; `event_calendar.yaml` | duplicate schedulers |
| Kite client | `orchestrator/candles.fetch_zerodha_candles`, `providers._fetch_zerodha`, `insight_data/kite.KiteClient`, `signal_engine/collector` (+ `service._fetch`), Athena `zerodha_service`/`market_feed`, `replay_lab/kite_session` | Five clients, no shared rate limiter |

END MAP-decision-lineage.
