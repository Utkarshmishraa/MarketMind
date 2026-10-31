# T-400 Risk, position size and loss alerts for the user's own trades

Status: DESIGN (8 Oct 2026). Nothing is built yet. Tickets: `docs/designs/T-400-risk-and-sizing-tickets.md`.
Authors: an expert panel of three, written by Claude.
- (a) A risk manager from a proprietary trading desk ("RM").
- (b) An Indian F&O trader and coach for NIFTY / BANKNIFTY weeklies, stock F&O and Kite ("Coach").
- (c) A quantitative analyst ("Quant").

Where the three disagree, section 12 says so.

MarketMind is decision support only. It never places, modifies or cancels an order. Trading mode stays SHADOW.
Every number in this document is one of three things:
- read from a live source (Kite, the instrument catalogue, the card);
- taken from a verified table in the repository;
- a personal setting, shown as "your setting: X (recommended Y-Z)" with its sources.

A missing input makes the result UNAVAILABLE. It never makes a guess.

---

## 1. The problem

**What the user said** (8 Oct 2026). This is information about the need, not a source of rules:
> "The ₹1,500 / ₹2,500 limits were just for testing; get them off completely. I really need help here because I don't
> want to lose much on each trade. The system should be smart enough to calculate all these and then suggest and alert.
> No assumption."

**Why this matters.** The risk is documented:
- SEBI's Aug 2026 study: 87.7 % of individual equity-derivative traders lost money in FY26. The average loss was
  ₹1.17 lakh per person. Options were 92 % of individual losses. [S4]
- The earlier studies say the same: 89 % lost in FY22 [S1], 93 % over FY22-FY24 with about ₹2 lakh lost per trader
  including costs [S2], and 91.0 % in FY25 [S3].
- Transaction costs are a large share. Active loss-makers spent another 28 % of their net losses on costs [S1].
  Costs were about ₹25,000 crore in each of FY25 and FY26 [S4].

**What is wrong in the code today** (section 3 has the details):
1. **The 1R base is a typed number.** It is `risk_budget.yaml` `equity.manual_rupees: 300000` (source MANUAL). Kite
   margins are never read, although `get_margins` is on the read-only allowlist.
2. **The test values are still the only rupee budget in four places.** When the guardrails are on, the effective
   per-trade budget is min(1R, ₹1,500). When they are off, the budget is `null`. In that case the option guide and the
   personal-trade sizing show no lots at all.
3. **Missing settings are filled with invented numbers.** For example, `risk_pct` falls back to 1.0, and the daily
   budget falls back to 3R.
4. **There is no daily budget that counts both realised net loss and the open risk to the stops.** The option guide
   assumes a clean day (realised = 0, open risk = 0).
5. **Several checks are not built at all:**
   - no stop-against-volatility check;
   - no theta, expiry or square-off facts on the card;
   - no correlated or opposite-position fact;
   - the break-even hit rate is shown before costs.

---

## 2. Sources

All accessed 8 Oct 2026 unless the row says otherwise. "Could not reach" rows are listed honestly. Nothing in this
design rests on them.

| Key | Source (primary unless noted) | URL | What we use |
|---|---|---|---|
| S1 | SEBI study, F&O P&L of individual traders FY22 (25 Jan 2023) | https://www.sebi.gov.in/reports-and-statistics/research/jan-2023/study-analysis-of-profit-and-loss-of-individual-traders-dealing-in-equity-fando-segment_67525.html | 89 % lost; costs = +28 % of net losses for active loss-makers |
| S2 | SEBI PR 37/2024 and study FY22-FY24 (23 Sep 2024) | https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html | 93 % lost; about ₹2 lakh average loss including costs |
| S3 | SEBI PR 39/2025, FY25 comparative study (7 Jul 2025) | https://www.sebi.gov.in/sebi_data/attachdocs/jul-2025/1751900271726.pdf | 91.0 % lost in FY25, ₹1,10,069 average loss |
| S4 | SEBI study FY25-FY26 (20 Aug 2026) | https://www.sebi.gov.in/reports-and-statistics/research/aug-2026/study-profitability-of-individual-traders-in-the-equity-derivatives-segment-fy25-fy26-_103835.html | 87.7 % lost in FY26 (options 87.7 %); ₹1.17 lakh average; options 92 % of losses |
| S5 | SEBI circular SEBI/HO/MRD/TPD-1/P/CIR/2024/132 (1 Oct 2024) | https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html | option premium collected upfront from buyers (from 1 Feb 2025); extra 2 % ELM on short options on expiry day; ₹15 lakh minimum contract value |
| S6 | SEBI circular SEBI/HO/MRD/TPD/CIR/P/2025/122 (1 Sep 2025), intraday position limits | https://www.sebi.gov.in/legal/circulars/sep-2025/framework-for-intraday-position-limits-monitoring-for-equity-index-derivatives_96376.html | context only: ₹5,000 cr net / ₹10,000 cr gross FutEq. Not binding at retail size |
| N1 | NSE/FAOP/70616 (3 Oct 2025), index lot sizes | https://nsearchives.nseindia.com/content/circulars/FAOP70616.pdf | NIFTY 65, BANKNIFTY 30 from Jan 2026 (live lot still comes from Kite; T-189) |
| N2 | NSE/FAOP/68747 (25 Jun 2025), expiry day | https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf | weekly and monthly expiries on Tuesday from 1 Sep 2025 |
| N3 | NSE equity derivatives contract specifications (page updated 11 Aug 2026) | https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications | holiday → previous trading day; index option tick 0.05 |
| N4 | NSE equity derivatives price bands | https://www.nseindia.com/static/products-services/equity-derivatives-price-bands | options have a delta-based operating range; orders beyond it go to price freeze. The minimum range is UNCONFIRMED |
| N5 | NSE India VIX white paper | https://nsearchives.nseindia.com/web/sites/default/files/inline-files/white_paper_IndiaVIX.pdf | annualised expected volatility over the next 30 calendar days |
| N6 | NSE SPAN / ELM margins page | https://www.nseindia.com/static/products-services/equity-derivatives-margins | **could not reach** (timeout). Futures margin is therefore UNAVAILABLE here (section 5.2) |
| Z1 | Zerodha, intraday auto square-off timings | https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings | F&O MIS square-off 15:26; CAS stocks 15:12; non-CAS stocks 15:25 |
| Z2 | Zerodha, auto square-off charge | https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/auto-square-off | ₹50 + 18 % GST per order |
| Z3 | Zerodha charges | https://zerodha.com/charges | ₹20 per executed order; STT 0.15 % sell on premium; NSE 0.03553 %; SEBI ₹10/crore; stamp 0.003 % buy; GST 18 %. Same as `config/costs.yaml` (verified R-40 to R-47) |
| Z4 | Zerodha, how STT is calculated | https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated | F&O STT rates in force from 1 Apr 2026 |
| Z5 | Kite Connect v3, user margins | https://kite.trade/docs/connect/v3/user/ | `GET /user/margins/:segment` fields: `net`, `available.{cash, opening_balance, live_balance, collateral, intraday_payin, adhoc_margin}`, `utilised.{debits, exposure, span, option_premium, m2m_realised, m2m_unrealised, …}` |
| Z6 | Kite Connect v3, margin calculation | https://kite.trade/docs/connect/v3/margins/ | `POST /margins/orders`, `/margins/basket`, `/charges/orders`: computations only, but POST and not on the MCP allowlist (open question 5) |
| Z7 | Zerodha Kite MCP server (README and `mcp/*.go`, master) | https://github.com/zerodha/kite-mcp-server | read tools include `get_margins`, `get_positions`, `get_quotes`, `get_historical_data`; there is no order-margin tool |
| Z8 | Zerodha Varsity, position sizing chapters | https://zerodha.com/varsity/chapter/position-sizing-active-traders-part-2/ , https://zerodha.com/varsity/chapter/position-sizing-active-traders-part-3/ | part 2: the "5 % rule" ceiling; part 3: Tharp's methods, an ATR example capping volatility exposure at 2 % of capital |
| Z9 | Zerodha Varsity, theta | https://zerodha.com/varsity/chapter/theta/ | buyers always have negative theta; decay speeds up near expiry |
| Z10 | Zerodha: SL-M blocked for index options | https://zerodha.com/marketintel/bulletin/305785/stop-loss-market-sl-m-orders-blocked-for-index-options | accessed 5 Oct 2026 (05-trading-domain [S17]), not reopened today: stops are SL-limit orders and can be jumped |
| L1 | Van K. Tharp, newsletter #911 (10 Oct 2018) | https://vantharpinstitute.com//Tharps-Thoughts/911-10-10-2018.html | R = the amount risked; position sizing matters most |
| L2 | Tharp newsletter #553 (22 Nov 2011), guest article by D. Witkin | https://vantharpinstitute.com//Tharps-Thoughts/Weekly_553_Nov_22_2011.htm | "Never risk more than 2% of total account equity on any trade" |
| L3 | "The Original Turtle Trading Rules" (© 2003 OriginalTurtles.org, third-party mirror) | https://tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf | unit = 1 % of account per N (ATR); no trade above 2 % risk; stops at 2N; caps on correlated units |
| L4 | J. L. Kelly Jr., Bell System Technical Journal 35(4), 1956 | https://archive.org/details/bstj35-4-917 | the Kelly criterion |
| L5 | MacLean, Thorp and Ziemba, "Good and bad properties of the Kelly criterion" (2010) | https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf | full Kelly very risky short-term; reduce bets under estimation error; cut risk as drawdown grows |
| L6 | Rotando and Thorp, "The Kelly Criterion and the Stock Market" | https://escholarship.org/content/qt2sf6m38g/qt2sf6m38g.pdf | f* = (bp − q)/b |
| L7 | M. F. Schilling, "Long Run Predictions", Math Horizons 1(2), 1994 | https://www.csun.edu/%7Ehcmth031/LongRunPredictions.pdf | typical longest run ≈ log base 1/p of n(1 − p) (independent trials) |
| L8 | StockCharts ChartSchool, ATR (Wilder 1978) | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/average-true-range-atr-and-average-true-range-percent-atrp | True Range definition; ATR(14) with Wilder smoothing |
| L9 | StockCharts ChartSchool, Chandelier Exit (Le Beau) | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/chandelier-exit | daily trend stop = 22-day high − 3 × ATR(22). Context only (multi-day) |
| L10 | OIC, Theta | https://www.optionseducation.org/advancedconcepts/theta | decay is not linear, rises near expiry, largest at the money |
| L11 | OIC, Gamma | https://www.optionseducation.org/advancedconcepts/gamma | gamma is highest at the money and near expiry |
| L12 | Cboe, K. Davitt (16 Nov 2021) | https://www.cboe.com/insights/posts/inside-volatility-trading-options-and-markets-to-be-grateful-for | IV is an annualised 1σ; the rule of 16 (daily ≈ IV/16, trading days) |
| L13 | Topstep, "The value of setting a daily loss limit" (20 Mar 2026). **Practitioner, no research** | https://topstepbrokerage.com/blog/the-value-of-setting-a-daily-loss-limit | a daily limit of 1 % of the account is called common; to be set from risk tolerance |
| L14 | Kaminski and Lo (2014), "When do stop-loss rules stop losses?", J. Financial Markets 18 | https://dspace.mit.edu/handle/1721.1/114876 | abstract read 5 Oct 2026 (05-trading-domain [R8]), not reopened today: under a random walk a stop lowers expected return |
| Repo | `docs/audit/2026-10/RULES-VERIFICATION.md`, `config/costs.yaml`, `config/session_schedule.yaml` | in repo | lot sizes R-01/02; costs R-40 to R-47; F&O close 15:40 (P1); MIS 15:26 (P9) |

Could not reach or confirm:
- Investopedia "2 % rule" (fetch blocked).
- `vantharp.com/?p=10928` (404). Tharp's own "1 % or less" advice is **UNCONFIRMED** from a fetched page.
- The NSE SPAN / ELM page (N6).
- Elder's 2 % and 6 % rules (only secondary, 05-trading-domain [R17]).
- Hull's textbook.
- Any primary source for a daily stop of "2-3R" or for "stop after N losses". Section 8 treats these as practitioner
  convention.

---

## 3. What the code does today

### 3.1 Already right (keep)
- `orchestrator/risk_budget.py`:
  - The stop is never tightened to fit (R-083). Zero lots is reported as `DOES_NOT_FIT`.
  - Loss per lot is all-in: gross plus round-trip charges plus slippage.
  - Lots that fit = min(by risk, by capital).
  - Kelly is floored at 0 and needs a validated hit rate.
  - NaN and inf inputs are refused (T-375).
- `orchestrator/option_guide.py`:
  - The modelled risk at the stop is the larger of delta × move and a Black-Scholes reprice at the plan-exit time,
    plus costs and slippage.
  - Theta to exit is computed.
  - Figures are labelled MODELLED. There is a debit-spread alternative when nothing fits.
- `trade_tracker/fills_basis.charges`:
  - Uses the verified tariff and counts brokerage per executed order.
  - Adds no slippage on real fills.
  - An unknown input gives `None` with a reason.
- `orchestrator/risk.py` and `instruments.py`: the lot size comes only from today's Kite contract facts (T-189).
- `trade_tracker/personal_trades.verdict_for`:
  - Uses the technical stop and its trail only.
  - LIMIT_STOP_ADVISED and LIMIT_LOSS_EXIT are retired.
- `orchestrator/guardrails.py` and `ideas/risk_gate.py`:
  - Personal limits never gate (`REMOVED_CHECKS`).
  - An unreadable source is UNKNOWN, not a clean day.
- The `desk-model.js` step 4 (working tree, T-389) already shows lots by risk and by capital and the risk in R.

### 3.2 Assumes (to fix)
| Where | Assumption | Fix |
|---|---|---|
| `config/risk_budget.yaml:19` `equity.manual_rupees: 300000` | 1R base typed by hand (source MANUAL) | Kite start-of-day cash (§4.1); the old value becomes an optional cap (open question 2) |
| `orchestrator/risk_budget.py:70-78` | `risk_pct` missing → 1.0; range missing → 0.5 / 2.0; `daily_limit_r` missing → 3.0 | UNAVAILABLE with a reason |
| `orchestrator/risk_budget.py:75-77, 105-107` | out-of-range values are clamped, so the shown value is not the user's setting | show the setting as it is, plus "outside the recommended range" |
| `orchestrator/risk_budget.py:99-104` | capital cap missing → 4 % | UNAVAILABLE |
| `orchestrator/option_guide.py:200-211` | daily remaining assumes realised = 0 and open risk = 0 unless passed; budget is `null` when the guardrails are off | daily budget from §5.6 |
| `orchestrator/ideas/levels.py:141-164` | personal sizing budget = guardrail ₹1,500, else `null` | 1R available |
| `trade_tracker/personal_trades.py:92` | STOP_NEAR at 25 % of the initial risk (env default, no source) | 1 × ATR of the setup timeframe (§7) |
| `trade_tracker/personal_trades.py:699-716` | DAILY_LIMIT_REACHED compares the guardrail ₹2,500 with the realised figure | DAILY_BUDGET_USED on realised **net** (§7) |
| `orchestrator/dashboard/ideas-view.js:1198-1202` | compares the **1-lot** risk with the **daily** amount (a bug) | 1R available (T-400.10) |
| `desk-model.js:563`, `ideas-view.js:1192` | break-even hit rate "before costs" | after costs (§5.4) |
| `config/costs.yaml` `slippage.fallback_pct_of_premium_per_side: 0.5` | UNCALIBRATED engineering estimate | keep only as a labelled fallback; use half the live spread when quoted |
| `option_guide.py` / `staged.py` time to expiry ÷ 365 calendar days | model convention (R-17 UNVERIFIED) | keep, labelled MODELLED; not used for any warning (§5.7) |

### 3.3 Where the ₹1,500 / ₹2,500 test values appear
The full list with replacements is §10.

---

## 4. Inputs and where each comes from

| # | Input | Source (read-only) | Code today | If missing |
|---|---|---|---|---|
| I-1 | Start-of-day cash: the **1R base** | Kite `GET /user/margins/equity` → `available.opening_balance` [Z5]; first read of the day at or after 09:00 IST | none (no route; `broker_controller.py:234` probes the URL only) → **new** `GET /broker/kite/margins` (T-400.1) | 1R UNAVAILABLE |
| I-2 | Live cash for premium | the same body, `available.live_balance` [Z5] | none → T-400.1 | lots by cash UNAVAILABLE |
| I-3 | Risk per trade, % | `risk_budget.yaml risk_pct`: your setting | `risk_budget.py:71` | 1R UNAVAILABLE |
| I-4 | Daily budget in R | `risk_budget.yaml daily_limit_r`: your setting | `risk_budget.py:78` | daily budget UNAVAILABLE |
| I-5 | Capital cap per trade, % | `risk_budget.yaml max_capital_per_trade_pct`: your setting | `risk_budget.py:101` | lots by capital UNAVAILABLE |
| I-6 | Lot size, tick, expiry | Kite instrument catalogue → `ContractFactsStore.lot_size` (`orchestrator/instruments.py:351`); chain `lot_size` (insight_data) | yes | sizing UNAVAILABLE (never `instruments.yaml`) |
| I-7 | Entry, stop, targets, underlying invalidation | the card (`ideas/*`), or personal levels (`ideas/levels.py compute`) | yes | sizing UNAVAILABLE |
| I-8 | Live bid / ask / LTP | Insight chain (Kite-built) for cards; Athena positions LTP for held trades | yes | slippage falls back to the labelled costs.yaml value; chase check UNAVAILABLE |
| I-9 | Charges | `config/costs.yaml` (verified R-40 to R-47 against [Z3]); `risk_budget.round_trip_costs`, `fills_basis.charges` | yes | costs UNAVAILABLE (never 0) |
| I-10 | ATR(14) on the setup timeframe | signal engine `/indicators/{symbol}` `atr14` (`market_context.py:375`) | yes | stop check UNAVAILABLE |
| I-11 | Daily ATR(14) | `DailyContext.atr` (`ideas/levels.py:184`) | yes | stop check UNAVAILABLE |
| I-12 | IV, delta, theta | Insight chain IV → `option_guide.bs_*` (MODELLED) | yes | Greeks UNAVAILABLE |
| I-13 | Days to expiry, holidays | Kite catalogue + `config/market_calendar.json` | yes | — |
| I-14 | Times | `session_schedule.yaml` (F&O close 15:40); `early_exit.yaml time_stop.last_exit_ist` 15:15 (policy); **new** `broker_rules.yaml` MIS 15:26 [Z1], charge [Z2] | partly | the time line says UNAVAILABLE |
| I-15 | Realised P&L and charges today | Tracker `fills_basis.day_summary` → `closed_net` | yes | daily budget UNAVAILABLE ("charges unknown") |
| I-16 | Open positions, current stops | Tracker personal positions (Athena `/broker/kite/positions`, read-only) | yes | open risk UNAVAILABLE, never 0 |
| I-17 | Daily closes for correlation | stored Kite daily candles (`candle_sync.py`, Kite `get_historical_data`) | yes | ρ UNAVAILABLE |
| I-18 | Hit rate for Kelly | backtest-gate cache, development layer (T-225) | yes | Kelly "not computed" |

Kite rule: only the live machine reads Kite. The dev machine never logs in. Tests use fixtures.

### 4.1 The capital base
- **Base = Kite `available.opening_balance`**, read at the first successful margins read of the trading day (at or after
  the 09:00 pre-open). It is frozen for the day.
- **Why opening cash.** A long option is paid in full in cash, upfront [S5]. Pledged `collateral` cannot pay a
  premium, so it is left out by default (open question 2).
- **Why frozen.** Fixed-fractional sizing [L1, L3] risks a share of *current* equity, so the base refreshes every
  morning. Inside a session it does not move. A morning win must not raise the afternoon's 1R, and a loss is already
  counted in the daily budget. Counting it twice would understate the room.
- **Your optional cap.** If `trading_capital_cap_rupees` is set, base = min(Kite base, cap) and the source says so.

---

## 5. Formulas

Notation, per contract:
- **R** on its own means your budget unit, 1R (§5.1). **R-multiple** means a multiple of the trade's own initial
  risk |E − S| (Tharp [L1]). Every line names which one it uses.
- `E` = entry, `S` = technical stop, `T_k` = targets, `L` = lot size, `n` = lots.
- `side` = +1 for long, −1 for short.
- All money is in ₹, all prices are per unit.

### 5.1 1R in rupees
- `1R = base × risk_pct / 100`.
- The trade's own R, in the Tharp sense [L1], is `R_trade = |E − S| × L × n` (gross).

### 5.2 Lots that fit (take the minimum)
- `loss_per_lot_all_in = |E − S| × L + charges(E → S) + slippage(E, S)`
  - charges: round trip at entry and stop, `costs.yaml`.
  - slippage: half the live spread per side when quoted, else the labelled fallback.
- `one_r_available = min(1R, daily_remaining)`, floored at 0 (§5.6).
- `lots_by_risk = floor(one_r_available / loss_per_lot_all_in)`.
- `lots_by_cash = floor(live_cash / (E × L + buy_charges(E × L)))`. Option buying only: the full premium is collected
  upfront [S5].
- `lots_by_capital = floor(capital_cap / (E × L))`, where `capital_cap = base × max_capital_per_trade_pct / 100` (your
  setting).
- `lots_that_fit = min(available ones)`. `binding` names the smallest. If it is 0: `DOES_NOT_FIT`. Skip the trade.
  The stop is never tightened (R-083).
- **Futures and short options** need SPAN + exposure margin. The NSE margin page could not be reached [N6], and Kite's
  order-margin calculation is a POST outside the allowlist [Z6, Z7]. So `lots_by_margin` is UNAVAILABLE until open
  question 5 is answered.

### 5.3 Worst case for a long option
- `worst_case_per_lot = E × L + buy_charges`. This is the most a bought option can lose: premium to zero after a gap
  or an IV fall.
- It is shown in ₹ and in R. It is a fact, not a sizing input.

### 5.4 Break-even hit rate after costs
- `win_net = |T − E| × L − charges(E → T) − slippage(E, T)`, at the R:R basis target (`risk.yaml rr_basis`, today T2,
  falling back as in T-349).
- `loss_all_in = loss_per_lot_all_in`.
- `p* = loss_all_in / (win_net + loss_all_in)`.
- Before costs: `1 / (1 + RR)`. Both values are shown, and only the after-costs value is labelled "break-even".

### 5.5 R-multiples
- Per unit: `r(price) = side × (price − E) / |E − S|`.
- A closed trade:
  - `R_gross = side × (exit − E) / |E − S|`;
  - `R_net = net_pnl / R_trade`, where net = gross − actual charges (`fills_basis`).
- Expectancy is the mean `R_net` of closed trades, shown with n and a bootstrap interval (`trade_tracker/analytics.py`
  already does this). No win rate is hard-coded (D-008, D-009).

### 5.6 Daily loss budget (advisory, D-006; no "stop the day" rule, R-100)
- `daily_budget = daily_limit_r × 1R`.
- `realised_loss = max(0, −closed_net_today)`. This is net of actual charges. If the charges are unknown the value is
  UNAVAILABLE, never gross in its place.
- `open_risk = Σ over open legs of max(0, side × (LTP − current_stop)) × |qty| + exit charges at the stop + exit
  slippage`. A leg with no stop makes `open_risk` UNAVAILABLE ("no stop set on X").
- `used = realised_loss + open_risk`. `remaining = daily_budget − used`.
- Monthly drawdown (display only, R-100): month-to-date net / base. It is shown with the recovery arithmetic
  `L / (1 − L)` (a 20 % loss needs +25 %).

### 5.7 Stop distance against volatility
Inputs:
- `d` = distance from the entry level to the invalidation, on the underlying for an option card (in points);
- `ATR_setup` = ATR(14, Wilder [L8]) on the timeframe the setup is read on;
- `ATR_day` = daily ATR(14).

Outputs:
- `stop_atr_setup = d / ATR_setup` and `stop_atr_day = d / ATR_day` (facts).
- **TOO_TIGHT** (advisory) when `stop_atr_setup < 1`. The stop lies inside the true range of one average bar of the
  setup's own timeframe. That is the definition of ATR [L8], not a fitted threshold. A stop inside normal noise is the
  random-walk case in which stops lower expectancy [L14].
- **TOO_WIDE** (advisory) when `stop_atr_day > 1` on an intraday card (D-001). The stop is farther than an average
  whole day's range, so the forced exit, not the stop, will usually decide the loss. The 2N and 3 × ATR stops of
  [L3, L9] are for multi-day trades and do not apply here.
- For an option without an underlying invalidation, use the premium bars' ATR on the same timeframe.
- From 15:15 the index spot is frozen in the closing session (RV-003). Index-based checks are then UNAVAILABLE.
- The IV-based expected move (S × IV × √t) is **not** used for the warning. The chain IV is solved on a calendar-day
  basis (R-17, unverified), while the Cboe rule of 16 uses trading days [L12]. Mixing the two gives a factor of about
  2.4 on a 4-hour horizon. The ATR check uses real bars and needs no time convention.

### 5.8 Theta and expiry facts (options)
- `theta_per_day` and `theta_to_plan_exit = (BS(now) − BS(plan_exit)) × L`, at the current spot and IV. MODELLED
  (`option_guide.bs_*`).
- These are shown in ₹ per lot, in R and as a percentage of the premium.
- Also shown: `dte_calendar`, `dte_trading`, and `expires_today`.
- Theta is not linear. It rises near expiry and is largest at the money; gamma is highest at the money near expiry
  [L10, L11, Z9].

### 5.9 Correlated and opposite positions
- Direction:
  - long CE, short PE, long futures or long stock = +1;
  - long PE, short CE, short futures = −1.
- `rho` = the correlation of daily log returns of the two underlyings over the last 60 completed sessions of stored
  Kite daily bars. The window is a method choice, written in the output.
- `combined_open_risk_r = (open risk of related legs + this card's 1-lot all-in loss) / 1R`.
- Turtle-style caps on correlated units [L3] are cited as context only. No cap is applied (D-006).

---

## 6. Options: what is different

1. **The premium stop and the underlying invalidation.** The thesis lives in the underlying.
   - The card's premium stop is a mapping of the invalidation.
   - The sizing risk per lot is the **larger** of two numbers:
     - the loss if the premium stop fills;
     - the modelled loss if the underlying reaches the invalidation at the plan-exit time. This is
       `option_guide._modelled`: the larger of delta × move and the BS reprice.
   - Both are shown: "risk if the premium stop fills ₹A; risk if NIFTY reaches 24,940 by 15:15 ₹B (MODELLED); sized on
     max(A, B)".
2. **Execution.** Index options have no SL-M [Z10]. A stop is an SL-limit order that can be jumped, so the realised
   loss can be beyond the stop. The exit-side slippage allowance is part of `loss_per_lot_all_in`. The real slip is
   shown after the close.
3. **Buyer's cash.** The full premium is collected upfront [S5]. There is no leverage, so `lots_by_cash` uses cash.
   The extra 2 % expiry-day ELM [S5] is for **short** options. It does not apply to buying.
4. **D-001 (intraday only).**
   - Every option card plans an exit the same day: `early_exit.yaml` 15:15, a policy.
   - Zerodha squares off F&O MIS positions at 15:26 [Z1] and charges ₹50 + 18 % GST per order [Z2].
   - F&O trades continuously until 15:40 (`session_schedule.yaml`, RULES P1).
   - Holding a bought option to expiry in the money attracts STT of 0.15 % on the intrinsic value [Z3]. D-001 avoids
     this, and the card says so on expiry day.
5. **Theta to plan exit** is part of the card (§5.8). On expiry day it can be a large share of R (example 6 in §11).
6. **Expiry date.** It always comes from the Kite catalogue. A Tuesday holiday moves to the previous trading day
   [N2, N3], for example 20 Oct 2026 → Mon 19 Oct (RV-006).

---

## 7. Alerts

Classes:
- **FACT**: a line on the card or the position. No event, no colour, no sound.
- **ADVISORY**: an amber chip on the card, never an event or a sound.
- **ACTION**: an event, visible and grouped, with no sound (`alerts.yaml` action).
- **CRITICAL**: an event that is never grouped and is allowed a sound (`alerts.yaml` critical).

Rules for every class:
- Nothing blocks or approves anything, and nothing is an order (D-006).
- Each event fires at most once per leg (or per day) per level.
- An unknown input says UNAVAILABLE and never fires.

### 7.1 Before entry (on the card, case-file step 4)
| ID | Trigger | Wording (example numbers from §11) | Class |
|---|---|---|---|
| P1 Risk above budget | `n × loss_per_lot_all_in > one_r_available` (n = planned lots, default 1) | "1 lot risks ₹1,692.90 (1.13 R) to the technical stop. Your 1R available is ₹1,500. 0 lots fit. Skip it, or pick a contract whose technical stop fits. The stop is never tightened." | ADVISORY |
| P2 Lots that fit | always | "Lots that fit: 1 (by risk 1 · by cash 36 · by your capital cap 1). Binding: risk and capital." | FACT |
| P3 Cash short | `lots_by_cash < 1` | "Kite cash ₹5,000.00 is less than ₹7,827.11 for 1 lot (premium + buy charges)." | ADVISORY |
| P4 Daily room | always; ADVISORY when `loss_per_lot_all_in > remaining` | "Daily budget left ₹4,946.46 of ₹9,000.00 (realised net −₹2,399.65 · open risk ₹1,653.89)." | FACT / ADVISORY |
| P5 Stop against volatility | §5.7 | "Stop 60 pts = 1.58 ATR(15m) = 0.26 daily ATR: OK." / "Stop 25 pts = 0.66 ATR(15m): TOO TIGHT, inside one average 15-minute bar." / "Stop 260 pts = 1.13 daily ATR: TOO WIDE for an intraday trade; the time exit will usually decide the loss." | FACT / ADVISORY |
| P6 Costs and break-even | always | "Round trip at the stop: charges ₹62.70 + slippage ₹70.20 = 0.09 of the trade's risk (0.04 R). Break-even hit rate after costs 48.6 % (44.4 % before costs)." | FACT |
| P7 Worst case | option buying | "Most you can lose on 1 lot: ₹7,827.11 = 2.61 R (premium to zero after a gap or an IV fall)." | FACT |
| P8 Related positions | an open leg on the same or a correlated underlying | "You hold BANKNIFTY 27 OCT 56500 PE (opposite direction). 60-session ρ NIFTY / BANKNIFTY <computed>. Together: <computed> R open." | FACT |
| P9 Theta and expiry | option | "Theta to 15:15: ₹579/lot (0.19 R, MODELLED). EXPIRES TODAY: time value is zero at expiry." | FACT; "EXPIRES TODAY" is ADVISORY |
| P10 Time | always | "Plan exit 15:15 (70 min) · Zerodha MIS square-off 15:26 · F&O close 15:40." | FACT |

### 7.2 While holding (Trade Tracker events about the user's own positions)
| ID | Trigger | Wording | Class |
|---|---|---|---|
| H1 STOP_NEAR | the distance to the invalidation (or the stop) is ≤ 1 × ATR_setup. Suppressed when the initial distance was already < 1 ATR (the card said TOO TIGHT) | "NIFTY 13 OCT 25000 CE: NIFTY 24,978 is 38 pts (1.0 ATR 15m) from the invalidation 24,940: one average bar from your stop. Loss if the stop fills now: ₹1,724.28 (0.57 R)." | ACTION |
| H2 STOP_HIT (exists) | price at or through the current stop | "… at or through the rule stop 96.00. Loss if you exit at 95.50: ₹1,655.13 net of charges (R-multiple −1.06; 0.55 R). No SL-M on options: exit with a limit order." | CRITICAL |
| H3 DAILY_BUDGET_LOW | `remaining < 1R` (open risk included), once a day | "Daily budget left ₹2,912.78 is less than your 1R ₹3,000.00: one more full loss passes your daily budget. Information only." | ACTION |
| H4 DAILY_BUDGET_USED | realised net loss ≥ daily budget, once a day (replaces DAILY_LIMIT_REACHED) | "Realised net loss today ₹9,187.22 has used your daily budget ₹9,000.00 (3 R). Information only: nothing is blocked and no order is placed." | CRITICAL |
| H5 POSITION_ADDED | quantity raised on an open leg | "Added 1 lot at 110.00 (R-multiple −0.42 at the add). Open risk now ₹1,929.97 for 2 lots (0.64 R)." | FACT (event INFO) |
| H6 PLAN_EXIT_NEAR | `time_stop.minutes_before` (20) before the plan exit, leg open | "Plan exit 15:15 in 20 min. Zerodha squares off MIS F&O at 15:26 (₹50 + 18 % GST per order)." | ACTION |
| H7 PLAN_EXIT_REACHED | plan exit time reached, leg open (D-001) | "15:15 plan exit reached on NIFTY 13 OCT 25000 CE, still open. MIS square-off at 15:26." | CRITICAL |
| H8 Exit slip | on close, when the exit was beyond the stop | "Exit 95.00 was 1.00 below the stop 96.00: ₹65.00 slip (0.04 of the trade's risk)." | FACT |
| — Discipline | stop moved, averaging, trade count, minutes since last loss | plain facts (trader review must-fix 9): "trade 6 today · last loss closed 4 min ago" | FACT |

Interrupts are limited to H2, H4 and H7, plus the existing stale-feed and target events. This is in line with the
05-trading-domain §11 tiering ("interrupt only for money at risk now").

---

## 8. Recommended defaults and ranges (personal settings)

| Setting | Recommended | Your setting today | Reasons and sources |
|---|---|---|---|
| `risk_pct` (1R as % of base) | **0.5-1 %**, default 1 % | 2 % (R-100, 6 Oct) → shown "your setting: 2 % (recommended 0.5-1 %)" | 2 % is the published ceiling [L2, L3]; Varsity's "5 % rule" [Z8] is a ceiling the panel rejects for an unproven edge. The edge is unproven (T-323: engine family Kelly −44 %; backtest gate HOLD), and under estimation error the bet should be cut [L5]. A no-edge loss rate of 55 % gives a typical worst streak of about 6.4 losses in 100 trades [L7] (§11 example 7): −6.2 % at 1 %, −12.1 % at 2 %. The floor of 0.5 %: below it one NIFTY lot rarely fits a technical stop (`12-option-selection-research.md` §5) |
| `daily_limit_r` | **2-3 R** | 3 R | No primary source; practitioner convention only [L13]. 2-3 R lets the day absorb two or three full losses, the shortest streaks [L7] says are routine. Cutting risk as drawdown grows follows [L5]. Advisory only |
| `max_capital_per_trade_pct` | **no published standard** | 4 % (R-100) | Kept as your preference. For option buying the worst case (§5.3) is shown in R beside it, so the cap can be judged (open question 3) |
| Capital base | Kite start-of-day cash (§4.1) | manual ₹3,00,000 | Fixed-fractional on current equity [L1, L3]; premium is cash upfront [S5] |
| STOP_NEAR distance | 1 × ATR(14) of the setup timeframe | 25 % of the initial risk (env) | ATR definition [L8]; one average bar away |
| TOO_TIGHT / TOO_WIDE | < 1 ATR(setup) / > 1 daily ATR (intraday) | none | §5.7 [L8, L14]; definitional, not fitted; tune only through T-187 evidence |
| Kelly fraction (display only) | 0.25 shown beside full Kelly; 0 for a non-positive edge | 0.25 | [L4, L5, L6]; D-008 forbids sizing from it |
| Correlation window | 60 completed sessions | none | method choice, labelled |
| Slippage fallback | half the live spread; else 0.5 % per side (UNCALIBRATED, labelled) | 0.5 % | `costs.yaml`; to be measured (T-164 / T-183) |

The settings page and the Morning Check show each row as "your setting: X (recommended Y-Z)" with its source keys.

---

## 9. What is shown

### 9.1 Orchestrator case file, step 4 "Risk and size" (entry card)
```
4 RISK AND SIZE                                                        ADVISORY · information only (D-006)
1R            ₹3,000.00 = your setting 1 % (recommended 0.5-1 %) of Kite start-of-day cash ₹3,00,000.00 (09:02)
Daily budget  ₹9,000.00 (3 R) · used ₹4,053.54 (realised net ₹2,399.65 + open risk ₹1,653.89) · left ₹4,946.46
1 lot         risk to stop ₹1,560.00 + charges ₹62.70 + slippage ₹70.20 = ₹1,692.90 (0.56 R)
              if NIFTY reaches 24,940 by 15:15: loss from entry ₹1,653.89 (MODELLED) · sized on the larger
Lots that fit 1  (by risk 1 · by cash 36 · by your capital cap 1) · binding: risk and capital
Worst case    ₹7,827.11 per lot (2.61 R) if the premium goes to zero
Break-even    48.6 % after costs (44.4 % before) at R:R 1.25 to T1
Stop vs vol   60 pts = 1.58 ATR(15m) · 0.26 daily ATR · OK
Time          plan exit 15:15 (70 min) · MIS square-off 15:26 · F&O close 15:40 · DTE 6 (calendar)
Theta         ₹46/lot to plan exit (0.02 R, MODELLED) · −14.61 pts/day
Related       you hold BANKNIFTY 27 OCT 56500 PE (opposite direction) · ρ <computed> (60 sessions) · together <computed> R
```
- A held position shows: risk at the current stop for the lots held (₹ and R), the R-multiple now, time to plan exit,
  and the discipline facts. Entry sizing is not shown on an open trade (T-389).
- The status strip shows "Realised net ₹x · open risk y R · daily budget used z %". This replaces the
  "Risk used ₹693/₹2,500" pill.

### 9.2 Personal trades page (per open position)
- "Remaining loss from LTP 121.50 to stop 96.00: ₹1,724.28 = 0.57 R (incl. exit charges and slippage)".
- "Now R-multiple +0.06 (LTP 121.50)".
- "Plan exit 15:15 · 70 min".
- "Net if closed now (fills): ₹x after ₹y charges".
- The day header: "Realised net −₹2,399.65 · open risk ₹1,653.89 · daily budget ₹9,000.00, used 45.0 %".
- Closed rows: R_gross, R_net, exit slip in ₹ and R.
- When the stop is missing: "UNKNOWN: no stop set".

---

## 10. Removal plan for the ₹1,500 / ₹2,500 test values

**Replacement everywhere:**
- the per-trade figure becomes the computed `1R` / `one_r_available` (§5.1, §5.6);
- the daily figure becomes the computed `daily_budget` / `remaining`.

There is no ceiling and no fallback.

| File:line | Today | Replace with |
|---|---|---|
| `core/config/guardrails.yaml:10` | `per_trade_loss_rupees: 1500` | delete |
| `core/config/guardrails.yaml:11` | `daily_loss_rupees: 2500` | delete |
| `core/config/settings_registry.yaml:44-63` (`limits.per_trade_loss`, `default: 1500` at :51, glance at :63) | row | delete; new row `limits.risk_pct` with glance `one_r` |
| `core/config/settings_registry.yaml:64-82` (`limits.daily_loss`, `default: 2500` at :70, glance at :82) | row | delete; new row `limits.daily_limit_r` with glance `daily_budget` |
| `core/config/settings_registry.yaml:4328` | "…the rupee ceilings above, which still decide" | "1R and the daily budget are computed; no ceiling exists" |
| `core/config/risk_budget.yaml:1-3` | header says enforced limits stay in risk.yaml | correct the header |
| `core/config/risk.yaml:5-9` | header names Rs 1,500 / Rs 2,500 | "test values removed 8 Oct 2026 (T-400)" |
| `core/orchestrator/risk_budget.py:79-85, 95-96, 109-114, 121-122` | guardrail ceilings, effective = min | effective = computed; `ceilings` key removed |
| `core/orchestrator/option_guide.py:58-63, 200-211` | budget from the guardrails | `one_r_available` and `remaining` from §5.6 |
| `core/orchestrator/ideas/levels.py:141-164` | `budget = per_trade_loss_rupees` | 1R available |
| `core/orchestrator/ideas/risk_gate.py:203-245` | `_per_trade_risk`, `_daily_loss_remaining` read the guardrails | delete the helpers; keep `REMOVED_CHECKS` |
| `core/orchestrator/ideas/router.py:756-760` | `/ideas/config` limits from the guardrails | `one_r_rupees`, `daily_budget_rupees` |
| `core/orchestrator/premarket_plan.py:106-146` | "No single trade may risk more than Rs …" | "1R ₹3,000 (1 % of Kite cash) · daily budget ₹9,000 (3 R)" |
| `core/orchestrator/risk.py:422-446` | meter limit = guardrail daily | daily budget |
| `core/orchestrator/guardrails.py:66, 70-75, 99-104` | `card_risk`, `daily_loss`, `trade_loss` rows | delete; keep `trades_today` and `cooldown` (open question 4) |
| `core/trade_tracker/personal_trades.py:96-100, 699-716` | DAILY_LIMIT_REACHED from the guardrail | DAILY_BUDGET_USED (§7) |
| `core/orchestrator/dashboard/ideas-view.js:1198-1202` | `max_daily_loss_rupees` (and the per-lot vs daily bug) | `one_r_available` |
| `core/orchestrator/dashboard/dashboard.js:647-652` | meter over `daily_loss_limit_rupees` | daily budget fields |
| `ai/src/aiad/intelligence/trade_desk.py:43` | "the daily loss limit (Rs 2,500) is reached" | "your daily loss budget is used" |
| `scripts/settings_overview.py:44-50` via registry glance; `core/orchestrator/settings_overview.py:459-461` (order list) | Morning Check "YOUR LIMITS AT A GLANCE" prints 1500 / 2500 | glance tags `one_r`, `daily_budget`, `capital_base` |
| Docs: `docs/DECISIONS.md:23`, `docs/CURRENT_STATE.md:79`, `docs/OPERATIONS.md:69,181`, `docs/PERSONAL_TRADES.md:201,337`, `docs/LIQUIDE_PLAN.md:94`, `docs/designs/T-323-risk-budget.md:3-4`, `docs/designs/T-362.md:41-42`, `docs/designs/T-389-orchestrator-desk-redesign.md:154,169` | the values as limits | computed wording |
| Canvas: `docs/designs/canvases/orchestrator-desk/project/Main.dc.html:176,372,388,420,436,452,563`, `Phone.dc.html:107` | ₹1,500 / ₹2,500 | the §9.1 lines |
| Tests (assert the values as limits): `orchestrator/tests/test_risk_budget.py:11,30,35-39,125,165,177,181`; `test_option_guide.py:63,133`; `test_personal_levels.py:21,242-247,258`; `test_picks.py:64`; `test_premarket_plan.py:47,62`; `test_semantic_rules.py:134`; `test_settings_overview.py:27,32,61,121,138`; `test_t362_fail_closed.py:105-106,286,364-368`; `test_invalid_inputs.py:430,547`; `trade_tracker/tests/test_personal_trades.py:29,426-428,456`; `test_position_verdict.py:19,65`; `core/tests/test_coach.js:9`; client `personal-blotter.test.jsx:15,21`, `personal-trades.test.js:219-220`, `rules-and-limits.test.jsx:18,21,40,43`, `ui-list-7oct.test.jsx:100,105`; e2e `tests/e2e/coach-ui.cjs:50`, `orch-polish-shots.cjs:51,103`, `plan-ui.cjs:37-38,84` | 1500 / 2500 | the §11 figures |

Not changed:
- `1500` or `2500` used as a delay, a price, a strike, a byte count or a bar count (for example `candles.py:65`,
  `alerts-fx.js:465`, `test_personal_levels.py:77-86`, `test_risk_today.py:25-28`).
- Dated reviews, `docs/audit/` and `docs/board-archive/`: they are history.
- `docs/BOARD.md` rows: only the lead edits them, when T-400 is claimed.

---

## 11. Migration plan and test plan

### 11.1 Migration (each step is one release in the 15:45-20:00 window)
1. **T-400.1 margins route.** It is deployed, and the live machine shows the margins summary on the Morning Check.
   Nothing reads it yet.
2. **T-400.2 base switch.**
   - 1R moves from MANUAL to KITE_MARGINS.
   - `manual_rupees` is renamed `trading_capital_cap_rupees`. Whether ₹3,00,000 stays as a cap is open question 2.
   - The invented fallbacks are removed.
   - The settings snapshot records the change under "changed since last release".
3. **T-400.3 removal.** Done in one commit with its tests (§10). Old stored events keep their type, and the UI still
   labels them.
4. **T-400.4 to T-400.8 facts.** These blocks are additive. Cards show them, and nothing else changes.
5. **T-400.9 alerts.** `DAILY_LIMIT_REACHED` becomes `DAILY_BUDGET_USED`. `PERSONAL_STOP_NEAR_PCT_OF_RISK` is removed
   from `/etc/mia/*.env` documentation (the live file is the user's; nobody edits it remotely).
6. **T-400.10 to T-400.14 UI, docs and fixtures.**
7. **Acceptance.** The user watches the numbers in two live sessions on the live machine (R-086): the 1R line, lots
   that fit, the daily budget and each alert firing once. Until then the board says IN REVIEW.

Rollback: revert the release. Guardrails stay `enabled: false`, so no limit comes back.

### 11.2 Worked examples (test fixtures; NIFTY lot 65 [N1]; costs.yaml rates [Z3]; arithmetic shown)

**Example 1: 1R and lots that fit** (T-400.2, T-400.5)
- Kite `opening_balance` 3,00,000, `live_balance` 2,86,000, `risk_pct` 1 → 1R = 3,00,000 × 1 / 100 = **₹3,000.00**.
- Card: NIFTY CE buy, E 120.00, S 96.00, T1 150.00, lot 65.
- Gross loss per lot = (120 − 96) × 65 = **₹1,560.00**.
- Charges at the stop. Buy value = 120 × 65 = 7,800 and sell value = 96 × 65 = 6,240, so turnover = 14,040.

| Part | Arithmetic | ₹ |
|---|---|---|
| Brokerage | 20 × 2 | 40.00 |
| NSE | 14,040 × 0.03553 % | 4.9884 |
| SEBI | 14,040 × 10 / 1e7 | 0.0140 |
| IPFT | 14,040 × 0.01 / 1e7 | 0.0000 |
| STT | 6,240 × 0.15 % | 9.36 |
| Stamp | 7,800 × 0.003 % | 0.234 |
| GST | 18 % × (40 + 4.9884 + 0.0140) | 8.1004 |
| **Total** | | **62.70** |

- Slippage (fallback 0.5 % per side): (120 × 0.005 + 96 × 0.005) × 65 = (0.60 + 0.48) × 65 = **₹70.20**.
- All-in loss per lot = 1,560.00 + 62.70 + 70.20 = **₹1,692.90** = 0.56 R.
- Lots by risk = floor(3,000 / 1,692.90) = floor(1.772) = **1**.
- Buy charges for 1 lot = 20 + 2.7713 + 0.0078 + 0.234 + 18 % × 22.7791 = **₹27.11**. Cash for 1 lot = 7,800 + 27.11 =
  **₹7,827.11**. Lots by cash = floor(2,86,000 / 7,827.11) = floor(36.54) = **36**.
- Capital cap = 3,00,000 × 4 % = 12,000. Lots by capital = floor(12,000 / 7,800) = **1**.
- **Fits 1. Binding: risk and capital.**
- Worst case = 7,827.11 / 3,000 = **2.61 R**.

**Example 2: break-even after costs, and DOES_NOT_FIT** (T-400.5)
- Charges E→T1 (buy 7,800, sell 9,750) = **₹69.44**. Slippage = (0.60 + 0.75) × 65 = **₹87.75**.
- win_net = 30 × 65 − 69.44 − 87.75 = 1,950 − 157.19 = **₹1,792.81**.
- p* = 1,692.90 / (1,792.81 + 1,692.90) = 1,692.90 / 3,485.71 = **48.57 %**. Before costs: 1 / (1 + 30/24) = 1 / 2.25 =
  **44.44 %**.
- In R (R_trade = 1,560): win +1.149 R, loss −1.085 R.
- With `risk_pct` 0.5 (1R ₹1,500): floor(1,500 / 1,692.90) = **0** → `DOES_NOT_FIT`. The stop stays at 96.00.
- Shown Kelly if the validated `p_lb` were 0.52: b = 1,792.81 / 1,692.90 = 1.0590; f* = 0.52 − 0.48 / 1.0590 =
  **0.0668**. It is display only (D-008). Without a validated `p_lb`: "not computed".

**Example 3: daily budget with an open trade** (T-400.4)
- Budget = 3 × 3,000 = **₹9,000.00**.
- Closed trade A: bought 1 lot at 110.00, sold at 74.00. Gross (74 − 110) × 65 = −2,340.00. Charges from fills = 59.65
  (brokerage 40.00, STT 7.21, NSE 4.25, SEBI 0.01, stamp 0.21, GST 7.97). Net = **−₹2,399.65**.
- Open trade B: entry 120.00, stop 96.00, LTP 121.50, 1 lot.
  - Gross loss from entry to stop (120 − 96) × 65 = 1,560.00.
  - Entry charges = **₹27.11**.
  - Exit charges at 96 (sell 6,240) = 20 + 2.2171 + 0.0062 + 9.36 + 18 % × 22.2233 = 35.58.
  - Exit slippage 0.48 × 65 = 31.20.
  - Open risk = 1,560.00 + 27.11 + 35.58 + 31.20 = **₹1,653.89**.
- Used = 2,399.65 + 1,653.89 = **₹4,053.54**. Remaining = 9,000 − 4,053.54 = **₹4,946.46**.
  `one_r_available` = min(3,000, 4,946.46) = **₹3,000.00**.

**Example 4: stop against volatility** (T-400.6)
- d 25, ATR(15m) 38: 25 / 38 = 0.66 < 1 → **TOO_TIGHT**.
- d 60, ATR(15m) 38, daily ATR 230: 1.58 and 0.26 → **OK**.
- d 260, daily ATR 230: 1.13 > 1 → **TOO_WIDE** (intraday).
- 15:16 on NIFTY: **UNAVAILABLE** (spot frozen).

**Example 5: alerts fire once** (T-400.9)
- STOP_NEAR, with invalidation 24,940 and ATR(15m) 38:
  - the alert level is 24,940 + 38 = 24,978;
  - spot 24,990 → no alert;
  - spot 24,978 → **one STOP_NEAR**;
  - spot 24,970 → no repeat;
  - the initial distance was 60 ≥ 38, so it is not suppressed.
- Daily, continuing example 3:
  - B exits at 95.00: gross −1,625.00, charges 62.57, net −1,687.57. Realised = −4,087.22; remaining = 4,912.78
    (no alert).
  - Trade C closes net −2,000.00: remaining = 9,000 − 6,087.22 = 2,912.78 < 3,000 → **one DAILY_BUDGET_LOW**.
  - Trade D closes net −3,100.00: realised loss 9,187.22 ≥ 9,000 → **one DAILY_BUDGET_USED**. No second one that day.
- The exit slip of B is 96.00 − 95.00 = 1.00 × 65 = ₹65.00 = 65 / 1,560 = **0.04 R**.
  - B's R_net = −1,687.57 / 1,560 = **−1.08 R**.

**Example 6: theta on expiry day** (T-400.7; BS, MODELLED, repo convention ÷ 365 calendar, r 5.2 %, expiry 15:30
from `market_schedule.option_expiry_at`)
- NIFTY 25,000, ATM 25000 CE, IV 12 %, at 14:05 on expiry Tuesday (85 min to expiry):
  - BS premium = 15.33;
  - at 15:15 (15 min to expiry), unchanged spot and IV = 6.41;
  - decay = 8.91 pts × 65 = **₹579.35/lot = 0.19 R**.
- The same strike 6 calendar days out: 164.30 → 163.59 over 70 min = **₹46.24/lot**.
- Times at 14:05: plan exit **70 min**, MIS square-off **81 min**, F&O close **95 min**.

**Example 7: losing streak arithmetic** (why 0.5-1 %)
- With loss rate q = 0.55 and n = 100 trades:
  - typical longest losing run = ln(100 × 0.45) / ln(1 / 0.55) = 3.8067 / 0.5978 = **6.37** [L7];
  - at 1 % per loss: 0.99^6.37 = 0.938 → **−6.2 %**, recovery needed 6.6 %;
  - at 2 %: 0.98^6.37 = 0.879 → **−12.1 %**, recovery needed 13.7 % (L / (1 − L)).
- All-in losses are about 1.085 R (example 2), so the real figures are worse.

### 11.3 Test list
- Each example above is a unit test with exact `==` on rounded paise.
- Fail-closed tests:
  - Athena 503 → 1R UNAVAILABLE;
  - `risk_pct` missing → UNAVAILABLE (fails on today's code, which shows 1.0);
  - charges unknown → daily budget UNAVAILABLE;
  - no stop on an open leg → open risk UNAVAILABLE;
  - ATR missing → stop check UNAVAILABLE;
  - IV missing → theta UNAVAILABLE while the times still show.
- Removal test: T-400.3 grep acceptance.
- Safety test: no `place_order|modify_order|cancel_order`, and no raw margins body in any log.
- Commands are in the tickets file.

---

## 12. Where the panel disagreed

- **Risk percent.**
  - RM wanted a 0.5 % default until the user's own net expectancy is positive.
  - Coach answered that at 0.5 % of ₹3 lakh (₹1,500) one NIFTY lot almost never fits a technical stop, which would
    push the user to tighten stops: the wrong repair (R-083).
  - Quant sided with 1 % because the streak arithmetic (example 7) makes 2 % hard to justify without an edge.
  - Result: recommended 0.5-1 %, default 1 %. The user's 2 % stays their setting, shown against the range.
- **Daily budget.**
  - RM: 2 R.
  - Coach: 3 R, because two full losses plus slippage reach 2 R on an ordinary day.
  - Quant: no primary source exists, so give the range and let the user choose.
  - Result: 2-3 R. The user's 3 R sits inside.
- **Volatility check.**
  - Quant preferred an IV-based touch probability.
  - The panel rejected it for the warning because of the calendar / trading-time mismatch (§5.7). ATR is used, and
    the IV move may be added later as a labelled fact.
- **Capital cap.** RM would express it as worst case in R. Coach keeps the user's percentage. Both are shown.

---

## 13. Open questions for the user (real preferences only)

1. **Risk per trade.** Your setting is 2 % (6 Oct). The panel recommends 0.5-1 %, default 1 %. Keep 2 % or move to 1 %?
2. **Capital base.** Should 1R be computed from:
   - Kite start-of-day cash only; or
   - the lower of that and your ₹3,00,000 trading-capital figure?
   Should pledged collateral ever count? The panel says no, because it cannot pay an option premium.
3. **Capital cap per trade.** It is 4 % of the base (₹12,000 premium on ₹3 lakh). There is no published standard.
   Keep it, change it, or drop it now that the worst case is shown in R?
4. **Trades-per-day (5) and cooldown (30 min) guardrails.** They were set together with the test values. Remove them
   too, keeping only the facts "trade 6 today" and "last loss 4 min ago"? Or keep them as optional advisory warnings?
5. **Futures and option selling sizing.** This needs Kite's margin calculation (`POST /margins/orders`). It is a
   calculation, not an order, but it is outside today's read-only allowlist. Allow it? If not, futures and short-option
   lots stay UNAVAILABLE.
