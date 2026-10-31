# T-400 risk and sizing: build tickets

Design: `docs/designs/T-400-risk-and-sizing.md`. Status of every ticket: TODO (proposed, 8 Oct 2026). Nothing here is
built yet. Only the lead edits `docs/BOARD.md`.

Rules for every ticket:
- Decision support only. No `place_order`, `modify_order` or `cancel_order`. No new Kite write. Personal limits stay
  advisory and never gate anything (D-006).
- A missing input gives `UNAVAILABLE` with a reason. Never a fallback number. Never `0` in place of unknown.
- Never read, print, log or store a raw broker body or a secret. Only the normalised fields named below.
- Write a test that fails on the old behaviour first, then change the code.
- Respect the change freeze (08:30-15:45 IST on trading days).

Test commands (run from the repository root inside WSL, as in `docs/COMMANDS.md`):
- `PY` = `/opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider`
- Orchestrator / Tracker: `cd mia && $PY orchestrator/tests/<file> trade_tracker/tests/<file>`
- Athena API: `cd core/athena/app/ai && $PY tests/<file>`
- Dashboard JS: `node --test core/tests/<file>.js`
- Athena client: the vitest suite in the WSL copy (the release gate runs it)

Order: T-400.1 → T-400.2 → T-400.3 → (T-400.4, T-400.5, T-400.6, T-400.7, T-400.8 in parallel, disjoint files) →
T-400.9 → T-400.10 / T-400.11 → T-400.12 / T-400.13 / T-400.14.

---

## T-400.1 Read-only Kite margins route in Athena (Claude)

Why: the 1R base and the cash that fits must come from Kite, not from a typed number (design §3, input I-1, I-2).
Today no route exposes funds. `get_margins` is on the MCP read-only allowlist
(`core/athena/app/ai/src/services/mcp_sse_client.py:38-43`), and Athena already GETs `https://api.kite.trade/user/margins` in the
diagnostics probe (`broker_controller.py:234`).

Files:
- new `core/athena/app/ai/src/services/margins_service.py`
- `core/athena/app/ai/src/controllers/broker_controller.py` (new `GET /broker/kite/margins`, next to `/broker/kite/positions` at line 358)
- new `core/athena/app/ai/tests/test_margins_route.py`

Build:
- GET only (`/user/margins/equity`, Kite Connect v3), through the shared `kite_limiter` and `kite_auth_service`, like
  `broker_positions.py`.
- Return only these normalised fields, each a finite number or `null`:
  `equity.net`, `equity.available.{cash, opening_balance, live_balance, collateral, intraday_payin, adhoc_margin}`,
  `equity.utilised.{debits, exposure, span, option_premium, m2m_realised, m2m_unrealised, payout}`, plus `fetched_at` (IST ISO),
  `source: "KITE_MARGINS"`.
- A Kite 403 returns HTTP 503 with the T-207 message `SESSION_INVALID`. A timeout or a non-success body returns 503.
  Never a zero.
- Log only the outcome code (through `market_observability`). Never log the body.
- Cache it for 10 s (one Kite call per poll cycle at most). This is a load control, not a market number.

Acceptance:
- The fixture body with all fields gives exactly the normalised fields. Unknown extra fields are dropped.
- A field that is missing, a string, NaN or inf gives `null`.
- A 403 gives 503 with `SESSION_INVALID`.
- A grep test shows no `place_order|modify_order|cancel_order` and no logging of the response text in the new files.

Tests: `cd core/athena/app/ai && $PY tests/test_margins_route.py tests/test_broker_positions.py`

---

## T-400.2 Capital snapshot and the 1R base (Claude)

Why: today `risk_budget.yaml` `equity.manual_rupees: 300000` is the 1R base (source MANUAL). `build_budget` also invents
numbers when a setting is missing (`risk_pct` 1.0, range 0.5/2.0, `daily_limit_r` 3.0, capital 4.0 percent:
`core/orchestrator/risk_budget.py:70-78, 99-104`). Design §4.1.

Files:
- `core/orchestrator/risk_budget.py`, `core/orchestrator/risk_budget_router.py`
- `core/config/risk_budget.yaml`
- new `core/orchestrator/capital_snapshot.py` (one row per IST date, stored through `Repository.connect()`)
- `core/orchestrator/tests/test_risk_budget.py`, new `core/orchestrator/tests/test_capital_snapshot.py`

Build:
- `equity.source_url` defaults to `http://127.0.0.1:8000/broker/kite/margins` (loopback only, as today).
- **Start-of-day base** = the first successful read of the trading day at or after the pre-open (09:00 IST, from
  `config/session_schedule.yaml`). Base = `equity.available.opening_balance` (cash at the start of the day). Freeze it
  for the day so that 1R does not move with intraday P&L (design §4.1).
- **Live cash** = `equity.available.live_balance` from each read. It is used only for "cash that fits" (T-400.5).
- `manual_rupees` is renamed `trading_capital_cap_rupees` (optional). When it is set, base = min(Kite base, cap) and
  the source says `KITE_CAPPED_BY_SETTING`. The old key name is read once with a deprecation note.
- Remove every invented fallback. A missing or invalid `risk_pct`, `daily_limit_r` or `max_capital_per_trade_pct`
  makes that output `UNAVAILABLE` with the reason. Values outside the documented range are shown as they are, with
  the warning "outside the recommended range", never clamped.
- Output adds `recommended: {risk_pct: [lo, hi], daily_limit_r: [lo, hi]}` and `your_setting` for the UI line
  "your setting: X (recommended Y-Z)". The recommended numbers live in `risk_budget.yaml` with their source keys
  (design §8).

Acceptance (fixtures from design §11):
- Kite `opening_balance` 300000, `risk_pct` 1.0 gives `one_r` 3000, source `KITE_MARGINS`, `as_of` = the first read.
- The second read at 11:00 with `opening_balance` unchanged and `live_balance` 286000 keeps `one_r` 3000.
- `trading_capital_cap_rupees` 200000 gives base 200000 and `one_r` 2000.
- Athena 503 gives `equity` null, `one_r` null and the reason "Kite margins unavailable: …". No typed number is used.
- `risk_pct` missing gives `one_r` null and the reason (the old test expecting 1.0 now fails, then passes after the fix).
- `risk_pct` 2.5 gives `one_r` from 2.5 percent plus the warning (no clamp).

Tests: `cd mia && $PY orchestrator/tests/test_risk_budget.py orchestrator/tests/test_capital_snapshot.py orchestrator/tests/test_invalid_inputs.py`

---

## T-400.3 Remove the ₹1,500 / ₹2,500 test values (Claude)

Why: the user, 8 Oct 2026: "get them off completely". The removal list is design §10.

Files (code and config):
- `core/config/guardrails.yaml:10-11` (delete both keys)
- `core/orchestrator/guardrails.py:66, 70-75, 99-104` (delete the `card_risk`, `daily_loss` and `trade_loss` rows; keep
  `trades_today` and `cooldown`)
- `core/orchestrator/risk_budget.py:79-85, 95-96, 109-114, 121-122` (no ceilings; effective = computed)
- `core/orchestrator/option_guide.py:58-63, 200-211` (budget from the risk budget: 1R available, see T-400.4)
- `core/orchestrator/ideas/levels.py:141-164` (sizing budget = 1R from the risk budget)
- `core/orchestrator/ideas/risk_gate.py:203-245` (delete `_personal_limit`, `_per_trade_risk`, `_daily_loss_remaining`;
  keep `REMOVED_CHECKS` so that an old config cannot revive them)
- `core/orchestrator/ideas/router.py:756-760` (the `/ideas/config` limits: `one_r_rupees`, `daily_budget_rupees` from the
  risk budget)
- `core/orchestrator/premarket_plan.py:106-146` (words from 1R and the daily budget)
- `core/orchestrator/risk.py:422-446` (`risk_today` from the daily budget, T-400.4)
- `core/trade_tracker/personal_trades.py:96-100, 699-716` (the daily alert reads the daily budget, T-400.9)
- `core/config/settings_registry.yaml:44-82` (delete `limits.per_trade_loss` and `limits.daily_loss`; new rows in T-400.13);
  `:4328` (delete "the rupee ceilings above, which still decide")
- `core/config/risk_budget.yaml:1-3` (header comment: no ceilings exist)
- `core/config/risk.yaml:5-9` (header comment: say that the test values are removed)
- `ai/src/aiad/intelligence/trade_desk.py:43` (string "the daily loss limit (Rs 2,500) is reached" → "your daily
  loss budget is used")

Tests to update (they assert 1,500 / 2,500 as limits; replace with the computed values of design §11):
`core/orchestrator/tests/test_risk_budget.py:11,30,35-39,125,165,177,181`, `test_option_guide.py:63,133`,
`test_personal_levels.py:21,242-247,258`, `test_picks.py:64`, `test_premarket_plan.py:47,62`,
`test_semantic_rules.py:134`, `test_settings_overview.py:27,32,61,121,138`, `test_t362_fail_closed.py:105-106,286,364-368`,
`test_invalid_inputs.py:430,547`; `core/trade_tracker/tests/test_personal_trades.py:29,426-428,456`,
`test_position_verdict.py:19,65`; `core/tests/test_coach.js:9`.
Leave alone: `test_risk_today.py:25-28` (1500.0 is a loss amount, not a limit), `test_personal_levels.py:77-86`
(an INFY price of 1500), every `1500` / `2500` that is a delay, a price, a strike or a byte count.

Acceptance:
- `grep -rnE "per_trade_loss_rupees|daily_loss_rupees: *2500|\b1,?500\b.*(limit|budget|guardrail)|\b2,?500\b.*(limit|budget|guardrail)" mia ai/src scripts`
  finds nothing outside the board archive, the audit folder and the dated reviews.
- New test `test_t400_no_test_limits.py`: `guardrails.load()` has no rupee keys, `build_budget` has no `ceilings` key,
  and `option_guide.budget` with a 1R of 3000 gives `effective` 3000 (not 1500).
- The Morning Check "YOUR LIMITS AT A GLANCE" no longer prints 1500 or 2500 (`scripts/settings_overview.py glance_text`
  over the new registry).

Tests: `cd mia && $PY orchestrator/tests trade_tracker/tests` and `node --test core/tests/test_coach.js`

---

## T-400.4 Daily loss budget (Claude)

Why: design §5.6. The daily budget is computed from capital and the per-trade setting, and it counts realised net
loss and the open risk to the stops. Advisory only (D-006). No "stop the day" rule (R-100).

Files:
- new `core/orchestrator/daily_budget.py` (pure)
- `core/orchestrator/risk.py` (`risk_today`)
- `core/orchestrator/risk_budget_router.py` (adds `GET /api/orchestrator/risk-day`)
- new `core/orchestrator/tests/test_daily_budget.py`

Build:
- `daily_budget = daily_limit_r × 1R` (R from T-400.2).
- `realised_net` = today's closed legs, gross minus charges (`fills_basis.day_summary` `closed_net`). Unknown
  charges give `realised_net` UNAVAILABLE. Never use gross in its place without saying so.
- `open_risk` = for each open personal position, the larger of 0 and (LTP − current stop) × signed quantity, plus the
  exit-side charges at the stop (`fills_basis.charges` for the exit leg only), plus the exit-side slippage allowance. A position with no stop gives
  `open_risk` UNAVAILABLE ("no stop set on <symbol>").
- `used = max(0, −realised_net) + open_risk`. `remaining = daily_budget − used`. `one_r_available = min(1R, remaining)`,
  floored at 0.
- Output: every part, `used_pct`, `as_of`, and the sources.

Acceptance (design §11 example 3): budget 9000, realised net −2399.65, open risk 1724.28 gives used 4123.93,
remaining 4876.07, `one_r_available` 3000.

Tests: `cd mia && $PY orchestrator/tests/test_daily_budget.py orchestrator/tests/test_risk_today.py`

---

## T-400.5 Sizing v2: lots that fit, break-even after costs, R-multiples (Claude)

Why: design §5.1-5.5. Today `idea_sizing` sizes against the guardrail ceiling, ignores the cash available, and the UI
shows the break-even hit rate before costs (`desk-model.js:563`, `ideas-view.js:1192`).

Files: `core/orchestrator/risk_budget.py` (`idea_sizing`, `item_sizing`), `core/orchestrator/tests/test_risk_budget.py`,
new `core/orchestrator/tests/test_t400_sizing.py`

Build:
- `lots_by_risk = floor(one_r_available / all_in_loss_per_lot)`, where all-in = gross to the stop + round-trip charges
  at entry and stop + slippage (half the live spread per side when quoted, else the labelled costs.yaml fallback).
- `lots_by_cash = floor(live_cash / (entry × lot + buy-side charges))` for option buying. SEBI collects the full
  premium upfront (design §2, source S5). Futures: UNAVAILABLE until a read-only order-margin source exists (open
  question in the design).
- `lots_by_capital = floor(capital_cap / (entry × lot))` (the user's setting).
- `lots_that_fit = min` of the available ones. `binding` names which one. Any missing one is listed under `unavailable`.
- `worst_case_per_lot = entry × lot + buy charges` (the most a long option can lose), in ₹ and in R.
- `break_even_hit_rate_after_costs = loss_all_in / (win_net + loss_all_in)` at the R:R basis target. Also show the
  before-costs value `1 / (1 + RR)`.
- `r_multiple(price) = (price − entry) × side / (entry − stop)` per unit. The trade's R = |entry − stop| × qty (Tharp).
- Kelly stays a shown number only, 0 for a non-positive edge, and "not computed" without a validated hit rate (D-008).

Acceptance (design §11 examples 1 and 2): costs 62.70 at the stop and 69.44 at T1, slippage 70.20 and 87.75,
all-in loss 1692.90, lots by risk 1, by cash 36, by capital 1, fits 1 (binding risk and capital), break-even 48.57 percent
after costs against 44.44 percent before. With 1R 1500, lots by risk 0, `DOES_NOT_FIT`, and the stop is unchanged.

Tests: `cd mia && $PY orchestrator/tests/test_t400_sizing.py orchestrator/tests/test_risk_budget.py`

---

## T-400.6 Stop distance against volatility (Claude)

Why: design §5.7. A stop inside the normal bar range is likely to be hit by noise (Kaminski and Lo (2014) [L14]). Shown as
a fact, with an advisory label when it is too tight or too wide.

Files: new `core/orchestrator/stop_check.py` (pure), `core/orchestrator/ideas/router.py` (attach `stop_check` to entry
cards), `core/orchestrator/ideas/levels.py` (attach to personal levels), new `core/orchestrator/tests/test_stop_check.py`

Build:
- Inputs: the underlying invalidation distance in points, ATR(14, Wilder) of the setup timeframe (signal engine
  `/indicators/{symbol}` `atr14`), daily ATR(14) (`DailyContext.atr`), and for an option the premium-bar ATR(14) when the
  contract's bars exist.
- Output: `stop_atr_setup = distance / ATR_setup`, `stop_atr_daily = distance / ATR_daily`, label `TOO_TIGHT` when
  `stop_atr_setup < 1`, `TOO_WIDE` when `stop_atr_daily > 1` on an intraday (D-001) card, else `OK`.
- Missing ATR → `UNAVAILABLE`. From 15:15 IST the index spot is frozen (closing auction, RV-003): index ATR checks are
  `UNAVAILABLE` ("spot frozen in the closing session").

Acceptance (design §11 example 4): distance 25 points, ATR(15m) 38 gives 0.66 and `TOO_TIGHT`; distance 60, ATR(15m) 38,
daily ATR 230 gives 1.58 / 0.26 and `OK`; distance 260, daily ATR 230 gives 1.13 and `TOO_WIDE`.

Tests: `cd mia && $PY orchestrator/tests/test_stop_check.py`

---

## T-400.7 Option time facts: theta, expiry, square-off (Claude)

Why: design §6 and §5.8. These facts exist in `option_guide.py` but are not on the cards.

Files:
- `core/orchestrator/option_guide.py` (export `time_facts(contract, entry, plan_exit, chain_leg, now)`)
- new `core/config/broker_rules.yaml` (dated, with source URLs): `zerodha.mis_square_off_ist.fo` and the auto
  square-off charge (design §2 sources Z-1, Z-2)
- `core/config/settings_registry.yaml` (cover the new file; the registry guard test requires it)
- new `core/orchestrator/tests/test_time_facts.py`

Build:
- `dte_calendar`, `dte_trading` (holiday calendar), `expires_today`.
- `theta_per_day` (Black-Scholes, MODELLED, chain IV), `theta_to_plan_exit_rupees_per_lot`, the same in R and as a
  percentage of the premium.
- `minutes_to_plan_exit` (`early_exit.yaml` `time_stop.last_exit_ist`), `minutes_to_mis_square_off` (broker_rules.yaml),
  `minutes_to_fo_close` (session_schedule.yaml).
- A missing IV or chain leg gives UNAVAILABLE for the Greeks. The times still show.

Acceptance: at 14:05 on an expiry Tuesday, `expires_today` true, plan exit 70 min, MIS square-off 81 min, F&O close
95 min. No time string is written in Python (a grep test over the new code).

Tests: `cd mia && $PY orchestrator/tests/test_time_facts.py orchestrator/tests/test_option_guide.py orchestrator/tests/test_settings_registry.py`

---

## T-400.8 Correlated and opposite positions (Claude)

Why: design §5.9. This is the trader review must-fix 9 ("you hold BANKNIFTY OCT 56500 PE, opposite direction,
correlated index").

Files: new `core/orchestrator/exposure.py` (pure), `core/orchestrator/ideas/router.py` (attach `exposure` to entry cards),
new `core/orchestrator/tests/test_exposure.py`

Build:
- Open positions come from the Tracker (`/api/tracker/personal/positions?status=open`). Unreadable → UNKNOWN, never "none".
- Direction: long CE, short PE and long futures or stock are +1. Long PE, short CE and short futures are −1.
- `same_underlying`, `same_direction`, and `rho` = the correlation of daily log returns of the two underlyings over the
  last 60 completed sessions from stored Kite daily bars. The window is a method choice, written in the output.
  Fewer than 60 bars → `rho` UNAVAILABLE.
- `combined_open_risk_r` = (open risk of the related positions + this card's 1-lot all-in risk) / 1R.

Acceptance: holding NIFTY CE long while a BANKNIFTY PE card arrives gives `same_direction` false and `rho` computed
from a fixture series. A fixture with ρ = 1 by construction gives 1.0.

Tests: `cd mia && $PY orchestrator/tests/test_exposure.py`

---

## T-400.9 Tracker alerts for the user's own trades (Claude)

Why: design §7. Exact, timely, not nagging.

Files: `core/trade_tracker/personal_trades.py` (`_check`, `_daily_limit_check`, new `_time_check`), `core/config/alerts.yaml`
(tiers), `core/trade_tracker/tests/test_personal_trades.py`, new `core/trade_tracker/tests/test_t400_alerts.py`

Build:
- `STOP_NEAR`: when the distance to the current stop is at most 1 × ATR(14) of the setup timeframe (from the levels
  payload). It fires once per leg per stop level. It is suppressed when the initial distance was already below
  1 ATR, because the card said `TOO_TIGHT`. `PERSONAL_STOP_NEAR_PCT_OF_RISK` (25) is removed.
- `DAILY_BUDGET_LOW` (ACTION, once a day): `remaining < 1R`.
- `DAILY_BUDGET_USED` (CRITICAL, once a day): `used ≥ daily_budget`. It replaces the guardrail-driven
  `DAILY_LIMIT_REACHED`. The old type stays readable for stored rows.
- `POSITION_ADDED` (INFO fact): quantity raised on an open leg. The text gives the R at the add and the new open risk in R.
- `PLAN_EXIT_NEAR` (ACTION) at `time_stop.minutes_before` before the plan exit. `PLAN_EXIT_REACHED` (CRITICAL) at the
  plan exit while the leg is open. Both name the MIS square-off time and charge from broker_rules.yaml.
- Every text is the exact wording in design §7. Each event fires at most once per leg (or per day) per level.

Acceptance: the fixtures in design §11 example 5 give one `STOP_NEAR` at spot 24,978 (not at 24,990), no second one
at 24,970, one `DAILY_BUDGET_LOW` (remaining 2912.78) and one `DAILY_BUDGET_USED` (realised loss 9187.22).

Tests: `cd mia && $PY trade_tracker/tests/test_t400_alerts.py trade_tracker/tests/test_personal_trades.py orchestrator/tests/test_alert_budget.py`

---

## T-400.10 Orchestrator case file step 4 and the status strip (Codex, small)

Files: `core/orchestrator/dashboard/desk-model.js` (`sizingFacts`, step 4 at lines 551-571), `core/orchestrator/dashboard/ideas-view.js:1188-1203`
(the bug: it compares the 1-lot risk with the DAILY amount), `core/tests/test_desk_model.js` (new or extended)

Build: render exactly the step 4 lines in design §9.1 from the server blocks `sizing`, `stop_check`, `time_facts`,
`exposure` and `/risk-day`. The client computes nothing that the server sends. Show "break-even after costs". Remove
"before costs (higher after costs)". The strip shows "Realised net ₹x · open risk y R · daily budget used z %".

Acceptance: a fixture card renders the design §9.1 text line for line. A card without `sizing` shows "Lots that fit:
UNAVAILABLE (reason)". No "1,500" or "2,500" appears.

Tests: `node --test core/tests/test_desk_model.js core/tests/test_desk_poll.js`

---

## T-400.11 Personal trades page (Codex, small)

Files: `core/athena/app/client/components/personal/PersonalTrades.jsx`, `core/athena/app/client/lib/personal-trades.js`,
`core/athena/app/client/tests/personal-trades.test.js`, `core/athena/app/client/tests/personal-blotter.test.jsx`

Build: the design §9.2 lines (risk at the current stop in ₹ and R, R-multiple now, net after charges, the daily budget
bar, time to plan exit, the discipline facts). Fixtures use budget 3000 instead of 1500.

Acceptance: the tests render the §9.2 strings. A position with no stop shows "UNKNOWN: no stop set".

Tests: client vitest `personal-trades.test.js personal-blotter.test.jsx`

---

## T-400.12 Docs and design sources (Claude)

Files: `docs/DECISIONS.md:23`, `docs/CURRENT_STATE.md:79`, `docs/OPERATIONS.md:69,181`, `docs/PERSONAL_TRADES.md:201,337`,
`docs/LIQUIDE_PLAN.md:94`, `docs/designs/T-323-risk-budget.md:3-4`, `docs/designs/T-362.md:41-42`,
`docs/designs/T-389-orchestrator-desk-redesign.md:154,169`, `docs/designs/canvases/orchestrator-desk/project/Main.dc.html:176,372,388,420,436,452,563`,
`.../Phone.dc.html:107`

Build: replace each test value with the computed figure and its source ("1R = 1 % of the Kite start-of-day cash").
Leave dated reviews, the audit folder and the board archive unchanged: they are history.

Acceptance: the grep in T-400.3 finds nothing in `docs/` outside `docs/reviews/`, `docs/audit/` and `docs/board-archive/`.

---

## T-400.13 Settings registry and Morning Check (Claude)

Files: `core/config/settings_registry.yaml`, `core/orchestrator/settings_overview.py:459-471` (glance order),
`scripts/settings_overview.py:44-50`, `core/orchestrator/tests/test_settings_overview.py`,
`core/athena/app/client/tests/rules-and-limits.test.jsx`, `core/athena/app/client/tests/ui-list-7oct.test.jsx`

Build: new rows `limits.risk_pct` (glance `one_r`: "1R ₹3,000 = your setting 1 % (recommended 0.5-1 %) of the Kite
start-of-day cash ₹3,00,000"), `limits.daily_limit_r` (glance `daily_budget`), `limits.capital_base` (glance: the source
and its time). Each row has `enforcement: ADVISORY` and the source keys of design §2.

Acceptance: the Morning Check prints the three lines with live numbers, or "UNAVAILABLE: Kite margins not read yet".
The registry guard test passes.

Tests: `cd mia && $PY orchestrator/tests/test_settings_overview.py orchestrator/tests/test_settings_registry.py`

---

## T-400.14 End-to-end fixtures (Codex, small)

Files: `tests/e2e/coach-ui.cjs:50`, `tests/e2e/orch-polish-shots.cjs:51,103`, `tests/e2e/plan-ui.cjs:37-38,84`

Build: replace the 1500/2500 fixture limits with `one_r_rupees: 3000`, `daily_budget_rupees: 9000` and the new words.

Acceptance: the e2e scripts pass against the fixture server, and none prints "Rs 1,500".
