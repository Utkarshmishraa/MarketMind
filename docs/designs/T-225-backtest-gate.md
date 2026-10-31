# T-225 — Backtest gate before approval (R-071) — design, phase 1

Status: **DESIGN ONLY (5 Oct 2026).** No code or config has been changed. Owner Claude; reviewer: Claude review
agent (BOARD.md T-225). Decision support only: nothing here places, modifies or cancels orders. AI never approves
a trade, and Telegram forwarding stays off.

> R-071 (user, 5 Oct 2026, verbatim): "all recommended trade must be back tested before it comes for approval...
> we have live and historical data for 10 years from kite... so do proper back testing--- include any strategy or
> any other tools if you like to produce better results.. proven strategy only- that too in the market they are
> suited".

Grounding: written against the working tree of `develop` on 5 Oct 2026. That tree includes other agents'
**uncommitted** T-219/T-220 edits in `replay_lab/backtest/stats.py`, `replay_lab/splits.py`,
`orchestrator/engine.py`, `orchestrator/risk.py`, `config/risk.yaml` and `config/validation.yaml`. The build
batches below must re-read those files and claim them on the board before editing.

---

## 0. Summary

- **Today:** the T-190 backtest exists, but it only *annotates* the approval card. `historical_expectancy` is listed
  in `idea_gate.non_blocking_checks`. It covers only the four option families, and every one of them currently
  shows **negative** development expectancy after costs. Equity ideas, the NIFTY 09:30 index plan and the NIFTY
  pipeline decisions are not backtested at all.
- **Proposal:**
  1. A **strategy library** (`config/strategies.yaml`). Every idea family maps to one published strategy class, with
     the regimes where the literature and MIA's own data say it works.
  2. A nightly **regime-matched walk-forward backtest** per (symbol, family, side, regime, config version), with a
     documented peer-group fallback. Results are cached in SQLite.
  3. A **pre-inbox gate**. An idea reaches `PENDING_APPROVAL` only when its family is eligible in today's regime
     *and* its cached backtest meets the `risk.yaml` minimums. Otherwise the idea is recorded with status
     `HELD_BACKTEST` and the reason is shown. The gate fails closed when data is missing, stale or for another config
     version.
- **Rollout:** `off → shadow → enforce`. Switching to enforce is a config change and goes through T-187 with user
  approval.
- **Honest consequence:** on today's evidence almost no option idea would pass. With enforce on, the approval queue
  would be close to empty until a family proves itself. That is the gate doing its job, and the user should expect it
  (open decision D1).

---

## 1. What exists today (code read 5 Oct 2026)

### 1.1 How ideas are generated

| Path | Code | Families / output | Reaches the inbox how |
|---|---|---|---|
| Daily equity scan | `orchestrator/ideas/service.py` `scan()` → `scan.rank_universe` → `equity.find_setups` | `BREAKOUT` (20-session high/low, RSI 55–78, volume ≥ 1.5×) and `PULLBACK` (EMA20 touch in a stacked EMA trend). Kind `EQUITY`; horizon `FLASH`, which converts to `SHORT_TERM` (`ideas.yaml equity.*`) | `intraday_pass` → `simulate_equity` on 15-minute bars → `apply_notification_budget` → `IdeaStore.save_ideas` |
| Intraday option ideas | `options.find_intraday_signal`, `choose_contract`, `premium_levels` (via `simulate.simulate_options`) | `INTRADAY_BREAKOUT` (CE) / `INTRADAY_BREAKDOWN` (PE): first 5-minute close through the 30-minute opening range and the prior-day level, beyond VWAP, on a 3× volume surge, with the daily MACD/EMA bias (`option_bias`) | same budget, then `save_ideas` |
| Staged (Liquide-style) option alerts | `staged.find_watch` / `simulate_staged` on 1-minute bars (`staged_pass`) | `STAGED_BREAKOUT` / `STAGED_BREAKDOWN`. Sequence: WATCHLIST → IDEA ("BUY above ₹X") → ACTIVATED → targets/stop. Levels are 0.28/0.52/0.76 and 0.44 × daily ATR | `apply_staged_budget` (6 watchlists, 4 ideas per session, one per sector per 15-minute window, NIFTY always) → `silence_duplicate_options` → `save_ideas` |
| NIFTY 09:30 index plan | `staged.index_levels` → `_post_index_plan` | `INDEX_PLAN` inbox item: previous-day high plus 0.26/0.48/0.9 ATR steps | `inbox.accept(... category="INDEX_PLAN")` directly. It has **no `idea_id`**, so the risk gate returns N/A |
| NIFTY decision pipeline | `orchestrator/pipeline.py` `run_analysis` → `regime.classify_regime` → forecast → `RiskEngine` → `engine.create_decision` | `ALERT_CE` / `ALERT_PE` decisions (methodology `pipeline-v1`) | Not via the idea inbox. In ALERT mode `alert_release_blocks` requires `release.strategy_validation` (a reviewed validation report). Nothing replays this path historically |

The inbox (`orchestrator/inbox.py`) has three statuses: `PENDING_APPROVAL`, `APPROVED` and `REJECTED`.
`save_ideas` calls `accept_in(... status PENDING_APPROVAL)` for every notified, non-silenced event.

**Observation (fix in Batch 3):** T-198 "enforce" does **not** keep BLOCKed ideas out of `PENDING_APPROVAL` in the
database. The gate is evaluated when the inbox is read (`annotate_gate`) and again when an idea is approved
(`approve` needs an override reason). The dashboard (`ideas-view.js:730`) only *displays* BLOCKed items apart.
`counts()` and `pending_by_segment()` still count them as pending.

### 1.2 What T-190 computes (`replay_lab/backtest/*`, `docs/BACKTEST.md`)

- **Engines:** the live engine functions, imported unchanged, on cached Kite candles, in two layers that are never
  mixed:
  - `REAL_OPTION|minute`: real 1-minute premiums of *live* contracts.
  - `MODELLED|5minute` and `MODELLED|minute`: the underlying's candles, with Black-Scholes premiums from a
    realised-volatility IV proxy (20-session volatility × 1.15, clipped to 10–120 %). The expiry calendar and the
    strike grid are modelled.
- **Labelling:** `replay_lab.outcomes.label_option_trade`.
  - Outcomes: T1 before the stop, stop first, or neither.
  - Horizon: 2 sessions.
  - Ambiguous bar: counts as the stop (T-053).
  - Rupees: 1 lot after `costs.yaml` costs, including slippage of 0.5 % of premium per side (fallback).
- **Statistics:** `stats.build`, per (symbol, family|side), per universe family, and per family × NIFTY trend label.
  - Measures: n, T1 rate, expectancy, total, worst trade, worst day, max drawdown, time to T1.
  - Split: one global calendar split (T-219). The most recent 25 % of sessions is the holdout, and
    `calibration_sessions` can never be holdout.
- **Output files:** `stats.json` and `trades.jsonl` under the data root.
- **Lookup:** `lookup.backtest_for` serves the cached file, re-read at most every 60 s. Statistics older than 7 days
  are marked STALE.
- **Risk gate:** `risk_gate._historical_expectancy` takes the first layer in `backtest_layer_order` that has
  ≥ `min_backtest_trades` (30) development trades. It returns PASS/FAIL against `min_backtest_expectancy_rupees` (0).
  `evaluate()` puts the check in `non_blocking_checks`, so it **never** changes the verdict.
- **Schedule:** nightly `backtest_fetch` at 16:30 IST and `backtest_run` at 17:05 IST (`config/batches.yaml`). The
  fetch respects the 08:45–15:45 weekday blackout and paces at 2 requests/s.

**Why it is non-blocking now:**
1. Phase 1 of T-190 was evidence only.
2. The first run used cached data only (1 Jul–1 Oct 2026, 66 sessions; the real-option layer has 3 sessions).
3. The regime dimension has only the NIFTY trend; India VIX was not cached.
4. Equity and index paths have no backtest.
5. A blocking gate on that sample would have been decided on noise.

First-run development numbers (₹ per lot after costs, MODELLED 5m) are all negative:

| Family | Expectancy per lot |
|---|---|
| Staged CE | −789 |
| Staged PE | −614 |
| Intraday CE | −486 |
| Intraday PE | −898 |

**Defects to fix while building the gate:**

- **Weekly expiry history.** `backtest.yaml modelled.weekly_expiry_underlyings: [NIFTY]` applies weekly expiries to
  all of history. NIFTY weekly options started in 2019, and SEBI cut weekly index expiries to one per exchange from
  Nov 2024. The modelled calendar needs dated ranges, as `expiry_weekday` already has.
- **Lot sizes.** Rupee figures use today's lot. This is acceptable for "what would this trade risk today", but it
  must be labelled. The contract-size revision of Nov 2024 changed lots market-wide.
- **Regime label.** The regime used by `stats.build` is the trend only (`regime_labeller`). It needs volatility and
  breadth.

### 1.3 What Kite actually provides (verified 5 Oct 2026)

| Data | Availability | Source |
|---|---|---|
| Intervals | minute, 3/5/10/15/30/60minute, day | [Kite Connect historical API](https://kite.trade/docs/connect/v3/historical/) |
| Per-request span | minute 60 days; 3/5/10minute 100 days; 15/30minute 200 days; 60minute 400 days; day 2,000 days | [Kite forum: limits on historical data](https://kite.trade/forum/discussion/comment/10462/), [interval exceeds limit](https://kite.trade/forum/discussion/6184/kiteconnect-exceptions-inputexception-interval-exceeds-limit-185-days) |
| Depth | intraday (minute) data from about 2015, so ~10 years; daily bars longer | same forum thread |
| Rate | 3 historical requests/s (MIA paces 2/s because the live scanner shares the key) | [Kite API rate limits](https://kite.trade/docs/connect/v3/exceptions/) |
| Expired contracts | "The instrument master API only returns instrument_tokens for contracts that are live. It is not possible to retrieve instrument_tokens for expired contracts." | [historical API](https://kite.trade/docs/connect/v3/historical/) |
| Continuous futures | `continuous=1` returns **day** candles across expired NFO/MCX **futures** from a live token, with optional `oi=1` | same page |
| India VIX | NSE index token 264969, daily history (`selection.yaml regime.vix_files`) | already used by `replay_lab.selection.regime` |

**What 10 years of Kite data can and cannot test:**

| Can test (real data) | Can test only when **MODELLED** and labelled as such | Cannot test |
|---|---|---|
| Underlying entry/exit rules for every NSE equity and index: 10 years of 5-minute or 1-minute bars, longer on daily bars | Option P&L of any idea older than ~2–3 months. Premium is priced from the underlying (Black-Scholes with an IV proxy, or a delta/gamma approximation). This misses IV crush/expansion, skew, bid-ask, and expiry-day gamma | Real premiums, real IV and real spreads of **expired** option contracts |
| Cash-equity ideas (BREAKOUT / PULLBACK) end to end: equity P&L needs no option model | NIFTY weekly-option ideas before 2019, which are N/A (no such contracts existed) | Delisted or merged stocks, which have no live token (survivorship, §5) |
| Index futures daily (continuous) | | Historical lot sizes and F&O eligibility (not in Kite; NSE circulars needed) |
| India VIX regime history | | Order-book or tick-level fills |
| The REAL_OPTION layer for live contracts, growing ~1 session/day plus the T-183 archive | | |

**Conclusion:** "10 years" is real for the **underlying** and for **equity** ideas. For **option** ideas, roughly 10
years of *modelled* evidence is available, plus a short and growing *real* layer. The gate must treat them
differently (§3.3).

---

## 2. Proven-strategy library

**Principles:**
- **"Proven" means published, reputable evidence** (a peer-reviewed paper, or a widely replicated practitioner rule
  where that is stated) **and** passing MIA's own regime-matched backtest on Indian data. Published evidence is the
  prior. MIA's backtest is the proof.
- **Nothing in the library is fitted to MIA data.** Rules and parameters are the published ones, held in config.
  Calibration happens only through T-187.
- **Every family declares its strategy class.** A family that maps to no class is `UNPROVEN` and can never reach
  approval while the gate is enforcing (decision D2).

### 2.1 Structural caveat for option buying

Index option buyers pay the **variance risk premium** on average: implied volatility exceeds realised volatility
(Carr & Wu 2009, *Variance Risk Premiums*, RFS 22(3)). That is why the backtest's 0.72 reward:risk at a ~52 % T1
rate loses after costs. A long-option family therefore needs a directional edge large enough to beat theta, the IV
premium and costs. The library treats option buying as a **vehicle** for an underlying strategy that is proven on
its own. It is never a strategy in itself.

### 2.2 Strategy classes

| ID | Strategy (evidence) | Suited regime | Rules (all parameters in `strategies.yaml`) | MIA family mapping |
|---|---|---|---|---|
| **S1 Time-series momentum / trend filter** | Moskowitz, Ooi & Pedersen 2012, *Time Series Momentum*, JFE 104(2); Hurst, Ooi & Pedersen 2017, *A Century of Evidence on Trend-Following Investing*, JPM; Faber 2007, *A Quantitative Approach to Tactical Asset Allocation*, JWM (10-month SMA) | Trending markets, any volatility, but weak at turning points; index or single stock; swing horizon | Direction is allowed only with the sign of the `lookback_sessions` (default 252, plus 126) return and with close above or below `sma_sessions` (200). **Used as a direction filter on every family**, not as an entry trigger | Filter for all families (CE only when S1 is long; PE only when short) |
| **S2 Cross-sectional / 52-week-high momentum** | Jegadeesh & Titman 1993, JF 48(1); George & Hwang 2004, *The 52-Week High and Momentum Investing*, JF 59(5); India: [Ansari & Khan 2012, *Momentum anomaly: evidence from India*, Managerial Finance 38(2)](https://emerald.com/insight/content/doi/10.1108/03074351211193730/full/html) (1995–2006). Crash risk: Daniel & Moskowitz 2016, *Momentum Crashes*, JFE 122(2); Barroso & Santa-Clara 2015, *Momentum Has Its Moments*, JFE 116(1) | Single stocks; swing (weeks to months); NORMAL VIX. **Ineligible in HIGH_VOL after a market drawdown** (the crash regime) | Rank the universe by 12-1 month return (`formation_sessions` 252, `skip_sessions` 21) and by distance to the 52-week high. Only the top `top_fraction` (0.2) may produce BUY ideas, and only the bottom fraction SELL ideas | Selection filter for equity `BREAKOUT` / `PULLBACK` and stock-option families |
| **S3 Channel (Donchian) breakout** | Brock, Lakonishok & LeBaron 1992, *Simple Technical Trading Rules…*, JF 47(5) (trading-range break); Turtle rules (Faith 2007, practitioner). **Counter-evidence:** Sullivan, Timmermann & White 1999, JF 54(5) found the rules' edge on the DJIA did not persist out of sample; Park & Irwin 2007, J. Econ. Surveys (mixed) | Trending, with ATR expanding; index and liquid stocks; swing | Entry on close beyond the `channel_sessions` (20 or 55) high/low. Stop `stop_atr` × ATR(20); exit on the `exit_channel_sessions` (10 or 20) opposite channel. Requires S1 to agree | Equity `BREAKOUT` (20-session) is an S3 variant |
| **S4 Short-term mean reversion in a long-term trend** | Jegadeesh 1990, JF 45(3) and Lehmann 1990, QJE 105(1) (short-term reversal); Connors & Alvarez 2008, *Short Term Trading Strategies That Work* (RSI(2), practitioner). Post-publication decay: McLean & Pontiff 2016, JF 71(1) | Stock or index above its 200-SMA; RANGE or mild trend; NORMAL VIX; swing of 2–10 sessions. **Cash or futures-like exposure, not option buying** (theta over a 5-day hold) | Long when close > SMA(`trend_sma` 200) and RSI(`rsi_period` 2) < `rsi_entry` (10). Exit when close > SMA(`exit_sma` 5) or after `max_sessions`. Short is the mirror image (weaker evidence; off by default) | Equity `PULLBACK` is closest. A rule-exact S4 family is new (Batch 4, optional) |
| **S5 Opening-range breakout (ORB)** | Crabel 1990 (practitioner); Holmberg, Lönnbark & Lundström 2013, *Assessing the profitability of intraday opening range breakout strategies*, Finance Research Letters 10(1) (crude-oil futures); Zarattini, Barbon & Aziz 2024, *A Profitable Day Trading Strategy for the U.S. Equity Market*, SSRN ([summary](https://www.cxoadvisory.com/individual-investing/intraday-trading-of-overactive-stocks-via-opening-range-breakout/)): works only on "stocks in play" (relative volume ≥ 100 %, top 20). Independent replications on broad indices report ≈ zero net edge after costs | Intraday; **high relative volume / news day**; trend days; poor on range days. Stocks in play and index futures | Opening range of `or_minutes` (5 or 30). Enter on a close through the range in the direction of the bar, only when relative OR volume ≥ `min_rel_volume` (1.0) and the stock ranks in the `top_n_rel_volume` (20). Stop at the other side of the range or `stop_atr` × ATR(14); exit at the close | `INTRADAY_BREAKOUT` / `INTRADAY_BREAKDOWN` (30-minute OR, 3× bar volume) is an S5 variant. **Staged families are closest to S5 / prior-day-level breaks (D2)** |
| **S6 Intraday market momentum** | [Gao, Han, Li & Zhou 2018, *Market Intraday Momentum*, JFE 129(2)](https://www3.nd.edu/~zda/intramom.pdf): the first half-hour return predicts the last half-hour return, more strongly on volatile, high-volume and news days | Index only; HIGH volatility and high-volume days; the last 30 minutes | Sign of (previous close → 09:45) return; position from 15:00 to the close | NIFTY only. Conflicts with `entry.last_new_entry_time_ist: 14:45` and with option theta, so it is **listed, not enabled** (D5) |
| **R1 Volatility regime filter** (tool, not a strategy) | Moreira & Muir 2017, *Volatility-Managed Portfolios*, JF 72(4); Daniel & Moskowitz 2016 | Defines the HIGH_VOL / NORMAL_VOL regimes | India VIX percentile over `vix_percentile_lookback` (252) ≥ `vix_high_percentile` (0.8) → HIGH_VOL. For option buying, also IV-rank of the contract (high IV means a crush risk for buyers) | Regime dimension for all families |

**Unproven today:** `STAGED_BREAKOUT` / `STAGED_BREAKDOWN`. These are Liquide's reverse-engineered rules
(previous-day high/low break, premium pullback, ATR-fraction targets). The nearest published class is S5 (or a
prior-day trading-range break), but the ATR-fraction levels and the pullback entry are not a published rule set.
Under R-071 they stay `UNPROVEN` unless the user accepts the S5 mapping **and** they pass the local gate (D2).

### 2.3 Regime detection with data MIA already has

All regime inputs are computed **as of the previous close** (the existing `replay_lab.selection.regime` functions:
`before()`, `trend()`, `vix_state()`, `daily_breadth()`). The live gate and the backtest call the same functions.

| Dimension | Definition (existing keys in `selection.yaml regime`) | Values |
|---|---|---|
| Market trend | NIFTY 50 daily ADX(14) ≥ `adx_trend_min` (20) **and** \|EMA20 slope over 5 sessions\| ≥ `slope_min_atr` (0.25) × ATR | `TREND_UP`, `TREND_DOWN`, `RANGE` |
| Market volatility | India VIX percentile over 252 sessions ≥ `vix_high_percentile` (0.8) | `HIGH_VOL`, `NORMAL_VOL` |
| Breadth | Share of the universe closing above EMA20 (`breadth_ema`) | Feature; in the stats only as a family-level split |
| Symbol trend alignment | The symbol's close vs EMA20/EMA50 (`own_ema_fast/slow`) relative to the idea's direction | `ALIGNED`, `AGAINST`, `NEUTRAL` |
| Symbol volatility | ATR(14)/close percentile over 252 sessions (new key `atr_percentile_lookback`) | Feature; peer bucket (§3.4) |

- **Gate regime key:** `MARKET = TREND|VOL` (6 cells) plus the idea's `ALIGNMENT` (3), giving 18 cells. That is
  coarse on purpose, so each cell keeps enough trades over 10 years.
- **Eligibility per family:** `strategies.yaml` lists `eligible_regimes` and `ineligible_alignment`, for example
  `STAGED_BREAKOUT CE: AGAINST → ineligible`. The 2-session hint (CE against a down-trend: 19 % T1, −₹2,311) is a
  hypothesis that the 10-year backtest will confirm or reject.
- **NIFTY pipeline consistency:** `pipeline.py` uses `orchestrator.regime.classify_regime` on 5-minute bars. That is
  an intraday regime, a different quantity. The gate uses the daily as-of regime above, and the card shows both.

---

## 3. The gate

### 3.1 Rule

An **entry event** (`idea_gate.entry_events`: NEW_IDEA, IDEA, ACTIVATED, WATCHLIST) of an idea may enter the inbox as
`PENDING_APPROVAL` only when all of the following hold:

1. **Family eligible.**
   - Its family maps to a strategy class in `strategies.yaml` (not UNPROVEN).
   - Today's regime key is in the family's `eligible_regimes`.
   - The family's S1 direction filter agrees (when the family requires it).
2. **Family certified.** The family × market-regime cell has a **certification** for the current
   `config_version`: a one-time holdout evaluation, §3.2.
3. **Backtest passes.** The nightly cache has a row for (symbol or peer group, family, side, regime cell,
   `config_version`) that meets every `risk.yaml backtest_gate` minimum:

| Check | Key | Proposed start value (UNCALIBRATED) |
|---|---|---|
| Regime-matched development trades | `min_trades` | 200 (T-297 / D-16) |
| Distinct sessions | `min_sessions` | 40 |
| Session-level mean-R t statistic | `min_t_stat` | 3 |
| T1-before-stop rate | `min_t1_rate` | `break_even` (derived: cost-adjusted break-even rate from the median reward:risk) or a number |
| Expectancy per lot after costs | `min_expectancy_rupees` | 0 |
| Lower confidence bound of expectancy (session-clustered bootstrap) | `min_expectancy_ci_low_rupees`, `ci_level`, `bootstrap_samples` | 0, 0.90, 2000 |
| Expectancy at stressed costs (slippage × k) | `cost_stress_multiplier` | 2.0, and must still be ≥ 0 |
| Max drawdown, 1 lot, development | `max_drawdown_r` | 9 R: the largest fall of cumulative R, R = each trade's own initial risk (T-878, 16 Oct 2026). UNCALIBRATED: no primary source; it carries the previous level (3 daily budgets of 3 R). Replaces `max_drawdown_daily_budgets`, which needed the personal daily budget removed in T-882. A cell without `max_dd_r` → MISSING_STAT → HOLD (fails closed) |
| Walk-forward test folds with positive expectancy | `min_walk_forward_positive_share` | 0.5 |
| Freshness | `max_stats_age_sessions` | 1 (the stats must include the previous session) |

4. **Otherwise the event is held.**
   - It is recorded (idea and event rows as today) and gets inbox status `HELD_BACKTEST`, with a structured reason,
     for example `{"code": "REGIME_INELIGIBLE", "detail": "STAGED_BREAKOUT CE not eligible in TREND_DOWN|NORMAL_VOL"}`.
   - Held items are visible in a "Held by backtest" list but **cannot be approved**: `Inbox.decide` already refuses
     any status other than `PENDING_APPROVAL`.
   - Later lifecycle events of a held idea are held too, mirroring how the budget silences them, so the user never
     gets a target or stop for a trade they were never offered.
   - Override: `allow_override: false` by default (D3).
5. **Fail closed.** Each of these makes the event HOLD with a named reason, never PASS:
   - missing cache;
   - a `config_version` mismatch;
   - stale stats;
   - a missing regime input (VIX not loaded, NIFTY daily missing);
   - a lookup exception.

   This is the opposite of today's `lookup` behaviour (STALE is still shown and advisory).

**Decision time and immutability:**
- The gate is evaluated **once, when the event is accepted** (inside `save_ideas`), and the verdict is stored in the
  inbox payload together with the cache row id and `config_version`.
- Read-time annotation shows the stored verdict and never re-decides it. A nightly cache refresh must not
  retroactively flip yesterday's held or pending items.
- This also fixes the §1.1 observation: held items are not counted as pending.

**Order of operations in `intraday_pass` / `staged_pass`:**
1. Engine.
2. Backtest gate.
3. Notification budget, over gate-passing ideas only, so a held idea never takes a budget slot. Point-in-time stays
   safe because the gate depends only on the previous close and the nightly cache.
4. Duplicate silencing.
5. `save_ideas`.

**Paths outside the idea store:**

| Path | Gate behaviour |
|---|---|
| `INDEX_PLAN` (NIFTY 09:30 levels) | Gated as family `INDEX_LEVELS` (S5 / prior-day-break class). Until it has a backtest it is accepted as `HELD_BACKTEST` with a reason (D4) |
| NIFTY pipeline `ALERT_CE` / `ALERT_PE` | A new release gate `BACKTEST_GATE` in `release.release_status`. It requires a pipeline-v1 replay certification for the current configuration version. The pipeline replay itself is out of scope here (no historical replay of `run_analysis` exists); until it exists the gate is unmet and ALERT stays blocked, which it already is because `strategy_validation` is unmet |
| Equity ideas | A new `EQUITY` layer: cash P&L on 5-minute bars resampled to 15-minute (the live engine's interval), no option model, 10 years. This is the strongest evidence MIA can produce |

### 3.2 Holdout and walk-forward (user decisions T-052, T-053)

- **Walk-forward, rules fixed:** the strategy parameters come from config and are not refitted. Walk-forward
  therefore means *rolling out-of-sample evaluation*. Expanding window over development sessions
  (`walk_forward_min_train`, `walk_forward_step` in `validation.yaml`); each test fold reports expectancy; the gate
  needs `min_walk_forward_positive_share` positive folds. Folds use whole months (new key
  `backtest_gate.fold_unit: month`), because single-session folds are too noisy for per-symbol cells.
- **As-of statistics:** a trade counts only when its horizon closed before the decision session. No trade from the
  decision session or later can influence the gate.
- **Holdout (the most recent 25 % of sessions, `split.holdout_fraction`):**
  - Never used for walk-forward or development statistics (`replay_lab.splits.chronological_split`, with
    `calibration_sessions` excluded from the holdout as T-219 does).
  - Used **once per (family, side, market-regime, deciding layer)** for *certification*, across config versions:
    development and holdout must both meet the minimums (200 trades, 40 sessions, session-level mean-R t >= 3).
  - Recorded in an append-only certification ledger. A second evaluation is refused across config versions unless it
    is explicitly marked as a repeat; every attempted cell and config version is counted in the trial ledger.
  - A failed certification remains ineligible; changing config cannot reset use of the same holdout.
- **Recency (D6):** over 10 years the 25 % holdout is the last ~2.5 years. Recommendation:
  - After certification, the per-symbol live statistics may include the holdout sessions *for go/no-go only*. No
    parameter may be tuned on them.
  - Every session after the certification date becomes the **forward holdout** for the next T-187 change.
  - The strict alternative (development only) would gate today's trades on data that is at least 2.5 years old.
- **Ambiguous bar:** counts as the stop (`labelling.ambiguous_bar_rule: stop_first`) unless 1-minute bars resolve the
  order. That is already in `label_option_trade`, and the equity layer reuses it.

### 3.3 Which data layer decides

| Kind | Deciding layer | Veto |
|---|---|---|
| Stock / index option | `MODELLED|5minute` (10 years). A 1-minute modelled layer over the archive where available | `REAL_OPTION|minute`: with ≥ `real_option_veto_min_trades` (10) trades and negative expectancy → HOLD (`REAL_OPTION_CONTRADICTS`) |
| Equity | `EQUITY|15minute` (real) | none |

The card always names the layer: **Modelled** (purple) or **Real**, as today. The modelled IV proxy is calibrated
against the real layer as overlap grows (BACKTEST.md "next"). Until it is calibrated, the modelled layer uses
`cost_stress_multiplier` as its safety margin.

### 3.4 Peer-group fallback

When the symbol's own regime-matched cell has fewer than `min_trades`:

1. **Sector peers:** same catalogue `industry` (`selection.yaml data.catalogue`) with ≥ `min_peers` (5) symbols.
2. Otherwise a **bucket peer**: same ATR% tercile × turnover tercile, measured as of the decision date.
3. The peer statistic is **shrunk**. For the symbol's own trades, `n_own`, the estimate is
   `(n_own × own + k × peer) / (n_own + k)`, with `shrinkage_k` (30). The thresholds apply to the shrunk value and to
   the peer lower bound.
4. When `n_own ≥ own_veto_min_trades` (10) and the symbol's own expectancy is below 0 → HOLD (`SYMBOL_CONTRADICTS`).
5. The card labels the source: `PEER:sector=Capital Markets (n 412)`.

This uses no future data (peer membership and buckets are as of the decision date) and is documented in the stored
verdict.

### 3.5 Config keys (all new keys UNCALIBRATED; changes only via T-187)

`config/risk.yaml`:
```yaml
backtest_gate:                       # T-225 / R-071
  mode: shadow                       # off | shadow (verdict stored and shown, routing unchanged) | enforce (HELD_BACKTEST)
  applies_to: [OPTION, EQUITY, INDEX_PLAN]
  allow_override: false              # D3
  min_trades: 30
  min_t1_rate: break_even            # number or "break_even"
  min_expectancy_rupees: 0
  min_expectancy_ci_low_rupees: 0
  ci_level: 0.90
  bootstrap_samples: 2000
  cost_stress_multiplier: 2.0
  max_drawdown_r: 9                  # T-878: drawdown in R (each trade's own risk); UNCALIBRATED
  min_walk_forward_positive_share: 0.5
  max_stats_age_sessions: 1
  layers: {OPTION: "MODELLED|5minute", EQUITY: "EQUITY|15minute"}
  real_option_veto_min_trades: 10
  peer_fallback: {enabled: true, order: [sector, bucket], min_peers: 5, shrinkage_k: 30, own_veto_min_trades: 10}
  regime_key: [market_trend, market_vol, alignment]
  on_missing: HOLD                   # never PASS
```
At enforce, `idea_gate.non_blocking_checks: [historical_expectancy]` is removed. The old check is then superseded
by `backtest_gate` and is kept only for display.

`config/validation.yaml`:
```yaml
backtest_gate:
  fold_unit: month
  certification_ledger: backtest/certifications.jsonl
  trial_ledger: backtest/trials.jsonl
  fdr_q: 0.10                        # Benjamini-Hochberg across family x regime cells (multiple testing)
```
The holdout fraction, calibration sessions and minimum samples are reused, not duplicated.

`config/strategies.yaml` (new):
```yaml
schema_version: 1
classes:
  S5_ORB:
    evidence: [...]
    params: {or_minutes: 30, ...}
    eligible_regimes: [TREND_UP|NORMAL_VOL, TREND_UP|HIGH_VOL, ...]
families:
  INTRADAY_BREAKOUT:
    class: S5_ORB
    direction_filter: S1
    ineligible_alignment: [AGAINST]
  STAGED_BREAKOUT:
    class: UNPROVEN                  # D2
```

`config/backtest.yaml`:
- `fetch.intervals`: `day {days: 3800}`, `5minute {days: 3650}`, `minute {days: 730}`.
- `fetch.vix: true`.
- `modelled.weekly_expiry_underlyings` becomes dated ranges.
- `engine.families` gains `BREAKOUT`, `PULLBACK` and `INDEX_LEVELS`.
- `stats.regime_dimensions`.

`config/ideas.yaml`: unchanged. The gate never changes how ideas are generated.

**Config version:**
- Definition: the hash of ideas.yaml + strategies.yaml + costs.yaml + validation.yaml + the `backtest_gate` block of
  risk.yaml.
- It is stored on every cache row, certification and verdict.
- A mismatch between the live config and the cache → HOLD `CONFIG_VERSION_MISMATCH` until the nightly run catches
  up.

**Change path, T-187:**
1. A proposal is written as a candidate config.
2. `replay_lab/tools/promote.py` runs development and walk-forward, then the one-time holdout.
3. Promotion report.
4. User approval.
5. Commit; the old version stays for rollback.

Switching `mode` from shadow to enforce is itself a T-187 change. Evidence for it: the shadow period shows that held
ideas would have lost money relative to passed ideas.

---

## 4. Compute plan

- **When:** nightly in the batch window only, never 08:45–15:45 IST on weekdays.
  - `backtest_fetch` 16:30 (exists).
  - `backtest_run` 17:05 (exists), extended to write the gate cache.
  - New `backtest_certify`: on demand or weekends, after a config change.
  - Full rebuilds (a new config version, or a first 10-year load) run on weekends or overnight in resumable chunks
    under `max_runtime_minutes`.
- **Incremental nightly:**
  - Append the previous session's trades. For each symbol, only re-simulate sessions whose horizon window changed
    (the last `horizon_sessions` + 1).
  - Recompute the affected cells. The bootstrap only reruns for changed cells.
- **Approval time:** read-only, indexed SQLite lookup (milliseconds). **Approval never waits on a backtest.** No row
  means HOLD with a reason.
- **Storage:** new `backtest/gate.sqlite3` under the replay data root. It is opened through a small `GateStore`
  modelled on `IdeaStore.connect` / `Repository.connect`, which set `PRAGMA journal_mode=WAL` and
  `busy_timeout=30000`. The Orchestrator opens it read-only. Tables:
  - `cells(symbol, family, side, regime_key, layer, config_version, n, t1_rate, expectancy, ci_low, stressed_expectancy, max_dd, wf_positive_share, from_session, to_session, peer_source, generated_at, PRIMARY KEY(symbol, family, side, regime_key, layer, config_version))`
  - `certifications(family, side, market_regime, layer, config_version, dev_json, holdout_json, verdict, evaluated_at, repeat INTEGER)`
  - `regime_daily(session PRIMARY KEY, nifty_trend, adx, ema_slope_atr, vix_level, vix_percentile, vix_state, breadth)`
  - `runs(run_id, started_at, finished_at, config_version, trials, status)`

  Trades stay in `trades.jsonl`, partitioned by year to keep files small.
- **Bootstrap volume (Kite, 2 requests/s):**

| Data | Symbols | Requests per symbol (10 y) | Requests | Time at 2/s | Bars | Size (gzip JSON ≈ 15 B/bar) |
|---|---|---|---|---|---|---|
| day | ~750 (Total Market) + indices + VIX | 2 | ~1,550 | ~13 min | ~1.9 M | ~30 MB |
| 5minute | ~220 F&O underlyings | ~37 | ~8,100 | ~68 min | ~41 M | ~0.6 GB |
| 5minute | remaining ~530 (equity ideas only) | ~37 | ~19,600 | ~2.7 h | ~99 M | ~1.5 GB |
| minute | ~220 F&O, 2 years (ambiguous-bar resolution + modelled 1m) | ~13 | ~2,900 | ~25 min | ~41 M | ~0.6 GB |
| minute | ~220 F&O, full 10 years (optional) | ~61 | ~13,400 | ~1.9 h | ~206 M | ~3 GB |
| options (live contracts) | as today | — | ≤ 600/run | ~5 min | — | small |

  - The recommended first load (day for all, 5minute for all, minute for 2 years) is ≈ 32,000 requests ≈ **4.5 h**
    of Kite time, split over 2–3 nights by `max_runtime_minutes`. Disk is ≈ 3 GB compressed.
  - The current JSON-per-symbol cache is uncompressed (≈ 60 B/bar, ≈ 9 GB for the same data), so Batch 1 adds gzip
    per symbol-year.
  - This needs checking against the T-159 disk report on the RTX 2060 machine (D7).
  - The Kite subscription ends around 4 Nov 2026 (memory, T-150), so the 10-year load must finish before then. After
    that the cache is frozen and new sessions come from the chosen provider.
- **CPU:**
  - The first run did 66 sessions × 219 symbols in ~5 minutes. Ten years (~2,500 sessions) is ≈ 38×, about 3 h for
    the current four option families on one core.
  - The equity layer is cheaper. `multiprocessing` per symbol brings a full rebuild under ~1 h on 4 cores.
  - Nightly incremental work is minutes.

---

## 5. Risks and controls

| Risk | Control |
|---|---|
| **Overfitting** | Library rules and parameters are published and live in config; nothing is fitted inside the gate. Walk-forward on fixed rules. One-time holdout certification. Parameter changes only via T-187 promotion with user approval. Coarse regime cells (18) so cells keep samples. Shrinkage for per-symbol cells |
| **Multiple testing** (≈ 8 families × 18 cells × 220 symbols) | Eligibility is decided at **family × regime** level with a Benjamini-Hochberg FDR (`fdr_q`) on the bootstrap p-values of expectancy > 0. Symbol-level statistics only *veto* or confirm, after shrinkage. Every run records the number of trials (`runs.trials`). The report shows a deflated Sharpe ratio (Bailey & López de Prado 2014, *The Deflated Sharpe Ratio*, JPM) and probability-of-backtest-overfitting via CSCV (Bailey, Borwein, López de Prado & Zhu 2017, J. Computational Finance) on the family level. Background: Harvey, Liu & Zhu 2016, RFS 29(1); White 2000, *A Reality Check for Data Snooping*, Econometrica 68(5) |
| **Survivorship** (current NIFTY TOTAL MARKET and current F&O list; Kite has no tokens for delisted stocks) | Unavoidable for delisted names, so it is labelled on every universe or peer statistic ("survivor universe"). For each symbol, restrict sessions to periods when it was F&O-eligible, using NSE F&O inclusion/exclusion circulars (a dated list in `catalogue/fo_eligibility.json`; the open item is to build it). Index membership changes from niftyindices.com for the peer groups. Peer statistics never include the symbol's own trades after its decision date. The bias is upward, so thresholds are not relaxed to compensate |
| **Look-ahead** | Regime and daily context strictly before the session (`regime.before`). Intraday bars count only once complete (`as_last_minute`, `as_bar_open`). As-of statistics: a trade enters a cell only after its horizon closed. Peer buckets as of the decision date. The leakage tests of `test_selection_pipeline.py` (rewrite future bars → gate unchanged) are extended to the gate. Corporate actions: verify that Kite daily bars are split/bonus-adjusted; flag overnight gaps > `max_gap_atr_flag` as suspicious and exclude them from labelling |
| **Costs / slippage** | `costs.yaml` (Zerodha F&O, STT 0.15 % sell side from 1 Apr 2026). Today's costs over all of history are conservative, since STT was lower before. Slippage fallback is 0.5 %/side until the T-164/T-183 measured half-spread replaces it. The gate also requires non-negative expectancy at `cost_stress_multiplier` × slippage. Modelled premiums carry no IV crush, which the real-option veto (§3.3) covers. The equity layer gets its own cash cost block (`costs.yaml equity_intraday`, `equity_delivery`) |
| **Modelled-option error** | Layer is always labelled. Continuous calibration of the IV proxy against the real layer, with tracking error shown on the card. Real-option veto. Dated expiry calendar (fix the NIFTY-weekly-from-2000 assumption) |
| **Regime misclassification / break** | Regime computed with the same code live and in backtest. Fail closed when VIX or NIFTY data are missing. Cell statistics are reported per regime, so a regime change shows up as cells changing eligibility, not as silent averaging |
| **Gate wrongly holds everything** | Shadow mode first. The gate's own historical track record (as-of verdicts replayed: held vs passed net) is the evidence for enforce. Held ideas stay fully tracked and labelled, so the scoreboard keeps measuring them |
| **Operational** | Approval never computes. The cache is written atomically (one transaction per run, `runs.status`). A run that is stale or failed → HOLD with the reason. Logging only via `market_observability`. Kite read-only; no order APIs |

---

## 6. Phased implementation plan

Each batch: run safe-edit-preflight, claim files on BOARD T-225, grep for `place_order|modify_order|cancel_order`
(must be zero), add tests, get a Claude review agent's review, and update BOARD.

### Batch 1 — data, regime, library, gate cache (no behaviour change)

- **Files:**
  - `core/config/strategies.yaml` (new)
  - `core/config/backtest.yaml` (history depth, VIX, dated weekly expiries, gzip)
  - `core/replay_lab/backtest/data.py` (VIX + day for all members, gzip read/write, resumable 10-year chunks)
  - `core/replay_lab/backtest/engine.py` (full regime key; EQUITY layer via `simulate_equity` on resampled bars;
    dated expiry calendar)
  - `core/replay_lab/backtest/stats.py` (regime cells, month folds, bootstrap CI, stressed cost, shrinkage/peer)
  - `core/replay_lab/backtest/gate_store.py` (new SQLite store, WAL + busy_timeout)
  - `core/replay_lab/backtest/cli.py` (`run --gate`)
  - `core/replay_lab/selection/regime.py` (ATR percentile helper only)
  - `core/config/costs.yaml` (equity cost block)
- **Tests:**
  - `core/replay_lab/tests` or `orchestrator/tests/test_backtest_gate_cache.py`: as-of statistics (a future trade
    never counts); regime-label leakage (rewrite the session's own bar → label unchanged); dated expiry calendar
    (NIFTY 2018 → monthly only); bootstrap determinism with a seed; GateStore pragmas; gzip round-trip.
  - Existing backtest tests stay green.
- **Acceptance:** `cli run --gate` on the cached 66 sessions writes `gate.sqlite3` with cells for every family,
  regime and layer. A 10-year fetch plan is printed (requests, time, disk) without fetching. No live path is touched.

### Batch 2 — gate evaluation in shadow, certification ledger

- **Files:**
  - `core/orchestrator/ideas/backtest_gate.py` (new; pure `evaluate(idea, event, regime_today, cache_row, config) → verdict`)
  - `core/replay_lab/backtest/certify.py` (new; one-time holdout per family × regime × config version; ledger refuses
    repeats)
  - `core/orchestrator/ideas/store.py` (store the verdict in the event detail and inbox payload; routing unchanged)
  - `core/orchestrator/ideas/router.py` (card shows the stored verdict; `/api/orchestrator/ideas/config` exposes
    `backtest_gate`)
  - `core/config/risk.yaml` and `core/config/validation.yaml` (new blocks, `mode: shadow`)
  - `core/config/batches.yaml` (`backtest_certify`)
  - `core/replay_lab/tools/promote.py` (holdout ledger reuse, closing the T-187 note)
  - Dashboard chip in `orchestrator/dashboard/ideas-view.js`
- **Tests:**
  - Fail-closed matrix: no cache, stale, config mismatch, VIX missing, exception → HOLD with a code.
  - UNPROVEN family → HOLD.
  - Regime-ineligible → HOLD.
  - Peer fallback and own-veto.
  - Real-option veto.
  - Verdict frozen at accept (cache changed afterwards → stored verdict unchanged).
  - Second holdout evaluation refused.
  - Gate track-record report reproducible.
- **Acceptance:**
  - Every new entry event on the live inbox carries a stored `backtest_gate` verdict with reason, layer, cell and
    config version.
  - Routing is identical to before (shadow).
  - The first 10-year run completes in the batch window.
  - A report lists the eligible and held cells and the gate's as-of track record.

### Batch 3 — enforce path (switched on only after T-187 + user approval)

- **Files:**
  - `core/orchestrator/inbox.py` (status `HELD_BACKTEST`; not counted as pending; not decidable)
  - `core/orchestrator/ideas/store.py` (accept as HELD when `mode: enforce`; hold later events of a held idea)
  - `core/orchestrator/ideas/service.py` (gate before `apply_notification_budget` / `apply_staged_budget`; INDEX_PLAN
    through the gate)
  - `core/orchestrator/ideas/router.py` (Held list endpoint; `approve` returns 409 for HELD)
  - `core/orchestrator/release.py` (`BACKTEST_GATE` gate for pipeline ALERT decisions)
  - `core/orchestrator/dashboard/ideas-view.js` (Held tab)
  - `core/config/risk.yaml` (`non_blocking_checks` cleanup)
- **Tests:**
  - A held idea never appears in `PENDING_APPROVAL`, `counts` or `pending_by_segment`.
  - `approve` on HELD → 409.
  - The budget skips held ideas and stays point-in-time.
  - Lifecycle events of a held idea are held.
  - The release gate is unmet without a certification.
  - Telegram forwarding stays off (`forwarding_enabled` unchanged).
  - The order-API grep is zero.
- **Acceptance:** BOARD T-225 acceptance — "No idea reaches PENDING_APPROVAL without a regime-matched backtest meeting
  risk.yaml minimums" — demonstrated in a replay session and in a live session with `mode: enforce`.

**Batch 3 as built (5 Oct 2026, uncommitted, switched OFF: `mode: shadow`).**
- Enforce only: HELD_BACKTEST at accept (never pending, no budget slot, not decidable; `allow_override: false`
  → 409, `true` → written reason), later events of a held idea held, held ideas never silence an eligible
  duplicate, `index_plan: info_only` → the 09:30 plan is `INFO_ONLY` (D4), release gate `BACKTEST_GATE` needs a
  `PIPELINE_V1` certification (none exists, so unmet). Tests: `orchestrator/tests/test_backtest_gate_enforce.py`.
- `mode`, `allow_override` and `index_plan` no longer feed the gate config_version (the committed hash is unchanged).
- `idea_gate.non_blocking_checks` cleanup is left for the switch itself (removing it now would change T-198 verdicts).
- **Not done — T-198 BLOCK stored as HELD_RISK:** `idea_gate.mode` is already `enforce` live, so any accept-time
  change alters today's routing. The T-198 verdict also depends on inputs that change after accept (Tracker
  realised loss, trades today, cooldown, ban list), and it is re-evaluated on every read and at approval with a
  written override. Freezing it would change those semantics. Proposal for a separate change: an opt-in
  `idea_gate.hold_blocked_at_accept: false` that evaluates the gate in `save_ideas`, stores BLOCK as `HELD_RISK`
  (excluded from `counts`/`pending_by_segment`), and keeps the read-time verdict plus override approval.

**Batch 4 (optional, after D2/D5):** rule-exact S2/S3/S4 families as new SHADOW idea families, each entering
through the same gate.

---

## 7. Open decisions for the user

| # | Decision | Recommendation |
|---|---|---|
| D1 | Accept that enforce may leave the queue nearly empty (all four option families are negative today) | Yes. Run shadow ≥ 20 sessions, then decide enforce via T-187 |
| D2 | Staged (Liquide) families: treat them as `UNPROVEN` (always held), or as S5 variants that must pass the local gate | Treat as S5 variants that must pass the gate *and* be regime-eligible; with today's numbers they would be held |
| D3 | May a HELD idea be approved with a written override (as T-198 BLOCK allows)? | No (`allow_override: false`); R-071 says "before it comes for approval" |
| D4 | NIFTY 09:30 INDEX_PLAN: hold until backtested, or keep it informational (not an approvable trade)? | Make it informational (no approve button) until it has a backtest |
| D5 | S6 intraday momentum needs entries after 14:45 (conflicts with `last_new_entry_time_ist`) | Keep it listed but disabled |
| D6 | Holdout recency: after one-time certification, may the live per-symbol go/no-go statistics include the 25 % holdout (no tuning on it), with later sessions as the forward holdout? | Yes; otherwise today's trades are judged on data ≥ 2.5 years old |
| D7 | Data volume: 5-minute for all ~750 symbols (needed for equity ideas, ~4.5 h of Kite time, ~3 GB compressed) before the Kite subscription ends (~4 Nov), and full-10-year 1-minute data (+3 GB) or 2 years only | 5-minute for all; 1-minute for 2 years; check free disk (T-159) |
| D8 | Starting thresholds (min trades 30, expectancy and CI-low ≥ ₹0, drawdown ≤ 3 daily budgets (T-400: computed from Kite start-of-day cash; was a fixed rupee figure), 2× cost stress, ≥ 50 % positive folds) | Accept as UNCALIBRATED starting values, changeable only via T-187 |

Sources (accessed 5 Oct 2026):
[Kite historical API](https://kite.trade/docs/connect/v3/historical/) ·
[Kite forum: per-request limits](https://kite.trade/forum/discussion/comment/10462/) ·
[Kite forum: interval limit errors](https://kite.trade/forum/discussion/6184/kiteconnect-exceptions-inputexception-interval-exceeds-limit-185-days) ·
[Kite rate limits](https://kite.trade/docs/connect/v3/exceptions/) ·
[Ansari & Khan 2012](https://emerald.com/insight/content/doi/10.1108/03074351211193730/full/html) ·
[Gao, Han, Li & Zhou 2018](https://www3.nd.edu/~zda/intramom.pdf) ·
[Zarattini, Barbon & Aziz 2024 (summary)](https://www.cxoadvisory.com/individual-investing/intraday-trading-of-overactive-stocks-via-opening-range-breakout/) ·
[ORB replication on indices, net ≈ 0 (practitioner)](https://www.mql5.com/en/blogs/post/776235).
Papers cited by journal reference were not re-fetched in this session; their bibliographic details should be
verified when `strategies.yaml` evidence fields are written.
