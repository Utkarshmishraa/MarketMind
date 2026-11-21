# Decisions (do not reverse without an explicit review with the user)

The full audit decisions with evidence are in `543472879:docs/audit/2026-10/DECISION-LEDGER.md` (D-001..D-010).
Requirements are recorded as R-xxx in `docs/BOARD.md`. This file collects the decisions a new agent must know.

## Safety and authority (permanent)
| Decision | Why |
|---|---|
| No broker order placement by the running app; Kite MCP stays read-only and order tools stay excluded from it. Staged exception for readiness work only: section "Orders are staged and owner-gated" below (owner, 19 Nov 2026, D-015); the default is unchanged | the user executes manually; the system is decision support until the owner switches a stage on |
| One Kite calculation is allowed beside the reads (owner, 31 Oct 2026, T-2509): Kite's order-margin calculation `POST /margins/orders` (Kite Connect v3 "Margin calculation", https://kite.trade/docs/connect/v3/margins/, retrieved 2026-10-31), read by `core/market_data/order_margin.py` and guarded by `tests/ops/test_t2498_no_order_path.py`. It calculates the margin one lot needs; it places, modifies and cancels nothing. T-3393 (12 Nov 2026): Kite's other read-only calculations are allowed by name only (same docs page, retrieved 2026-11-12): the charges calculation `POST /charges/orders` (virtual contract note) and the basket margin `POST /margins/basket` (hedge / spread margin); every calculation is sent by the one sender `core/market_data/kite_calculations.py`, which refuses any other path | the Desk Size card states what one lot of an option sell or a future needs; no order path exists |
| Secrets only in the machine's env files. Never read, printed, logged or committed | credential leak risk; R-004 fix (host allowlist, https only) |
| No order code and a read-only Kite allowlist; approval checks every alert's quality before it is shown as takeable; a strategy family goes live only when certified and approved by the owner (owner, 28 Oct 2026; replaces "approval first; trading mode SHADOW; signal engine observe-only") | the SHADOW / PAPER / ALERT mode was a label nothing acted on; the real rails are the missing order path and the certification (T-2122) |
| AI never executes a trade or approves one through a gate; it may read, predict and suggest adding and how much (owner 7 Nov 2026, section below); AI work lives in ai | user 4 Oct, changed 7 Nov; no LLM output reaches an order or a gate |
| D-004: market rules are verified from primary sources with URL and date; the user's statements are not evidence. The user decides products, the lead decides technical correctness | several believed rules were wrong (15:30 close after 3 Aug 2026) |
| R-086 (revised by the owner 18 Oct): DONE needs a recorded live check on the live machine; Claude as PM closes tickets | agents marked work DONE on their own review |

## Product and trading-logic decisions
| ID | Decision |
|---|---|
| D-001 | **Flat by the close is every card's default plan (owner, 30 Oct 2026 07:05, T-2348; revises the 8 Oct carry default).** Every option idea's plan exits by the plan exit time (early_exit.yaml `time_stop.last_exit_ist` = INDEX.close via `shared.session`: 15:15 since 3 Aug 2026; never a clock literal): an idea still open then closes at the close of the last bar ending by it (TIME_EXIT, reason PLAN_EXIT; `ideas.yaml plan_exit.flat_by_close`), live and backtest alike. Carrying overnight is the trader's own choice (his own plan; on his own position the product NRML / CNC with a later expiry, T-2100), never the card's. Evidence: replay H3a, 543472879:docs/reviews/2026-10-30-strategy-research.md (the overnight part of a bought option loses 0.03-0.08 R per trade). Earlier text: Carry allowed (owner, 8 Oct 2026 17:45, against the market expert panel's intraday-only recommendation; replaces "intraday only"). Option cards show gap and weekend risk and a 15:15 notice (recommended by the panel, 543472879:docs/reviews/2026-10/market-expert-panel-2026-10-08.md Q1-Q2). Equity Flash and Short Term ideas are POSITIONAL. Flash ideas that hit the stop close at the stop (`convert_on_flash_stop: false`): recommended by the panel (same doc, Q3 / U-Q3, 8 Oct 2026); accepted by the owner 8 Oct ~22:00 (DECISION-LEDGER NOTE); built 9 Oct. The positional follow-up switch defaults to false (lead, 9 Oct) |
| D-002 | Remove volume from index calculations (index VWAP is shown as unavailable); NIFTY futures volume/VWAP later, only if needed (user, 8 Oct) |
| D-003 | Follow the real exchange schedule, including future changes: one effective-dated schedule (`config/session_schedule.yaml`) |
| D-005 | Regime layer has no decision value; keep only volatility context (OPEN for final removal) |
| D-006 | Personal limits (1R per trade = your `risk_pct` x the capital base from Kite start-of-day cash; a daily budget of `daily_limit_r` x 1R; 5 trades; cooldown) are NOT gates. The fixed per-trade and daily rupee test amounts were removed completely (user, 8 Oct 2026; T-400). Alert gates keep only alert-quality checks and fail closed. Optional advisory guardrails are in `config/guardrails.yaml`, default off |
| D-007 | Remove dead code and dead settings after a call-graph check; hide when in doubt |
| D-008 | No hard-coded win rates, half-Kelly sizing, or STRONG BUY/certainty wording |
| D-009 | No conviction score. Show checkable facts and, later, measured hit rates with n and intervals |
| D-010 | Personal analytics page from read-only Kite data |
| D-011 | The backtest gate is ADVISORY for every idea family (owner, 29 Oct 2026; section below): its verdict is shown on every card, it never holds a card or keeps it out of Ready to take |
| D-013 | **No alert is blocked for backtest reasons (owner, 12 Nov 2026 ~19:00 IST):** "going forward i dont want any alerts to be blocked now since we have data for backtesting--- revisit our backtesting system and fix it now itself." Changed: a backtest, certification or proof result never keeps a card out of Ready to take or silences an alert. The Desk no longer reads backtest_gate.mode (`ideas/ideas/desk_action.py`); "idea type not proven on paper" (T-2688) and "no backtest support" (T-2961) become lines on the card and alert; every card carries its backtest chip PROVEN / SMALL EDGE / NO EDGE / NOT TESTED with its sample size; the 44 EMA engine's paper ideas (T-3021) now raise a labelled PAPER TRIAL alert instead of none; the risk gate's `historical_expectancy` check is information only in code, whatever the config lists; an unreadable risk.yaml no longer holds ideas as HELD_BACKTEST (the risk gate itself still fails closed). Urgency may still order the list. Stays fail-closed: stale or missing quote/price, no completed bar, expired or expiring contract, invalid levels, session closed or outside the entry window, F&O ban list, liquidity and the risk gate's non-overridable checks, honest-data labels, and no order code. Paper-trial alerts stay information only (not approvable) because their paper ledger must stay unlinked from real buys. Supersedes the holding modes kept for a future decision under D-011. |
| D-014 | **The research library grades the way sound practice does (owner, 13 Nov 2026, T-3433):** "make the adjustment and proper backtesting ... not asking you to hack anything". Method audit `local-data/reviews/2026-11-13-backtest-method-audit.md` section C. Every grade is on the line's own net after costs (the owner trades the money); a no-signal control's edge is shown beside it as a label. PROVEN = n >= 30, net mean > 0, t >= 3 (Harvey, Liu and Zhu 2016), both halves and every neighbour > 0, AND a Deflated Sharpe probability >= 0.95 (Bailey and Lopez de Prado 2014) over the rule family's EFFECTIVE trials (its tries clustered by the correlation of their daily net results, average linkage cut at 0.5, UNCALIBRATED; a rule mined from the big searches, a live My strategy row, carries every counted try in full), AND one untouched confirmation (the forward record over 12+ months, t >= 2, same sign), AND a net mean >= 1.5x the round trip of the instrument alerted. The 11.9 M tries counted stay on every line as a label (Holm), no longer the bar (it needed t >= 5.76, a net Sharpe of 2.0 over 8 years). SMALL EDGE = hierarchical Benjamini-Hochberg q <= 0.10 (Benjamini and Bogomolov 2014: a Simes p per rule family, BH across families, BH within the selected ones) over SCORED lines; a line not scored yet is NOT SCORED YET, never graded and never a p of 1; the night runs the library in seven shards, one first each night. The forward record is charged as the instrument alerted: an ATM option round trip (charges on the date's schedule, the measured half-spread, theta less the convexity the trade's own move earns, the move read at delta 0.5; premium by Brenner and Subrahmanyam 1988; vol, days to expiry and lot UNCALIBRATED, named on the figure) for index rules and live My strategy rows, not futures. Every grade shows its gross edge against its cost a trade. Grades stay labels: none blocks an alert (D-013). Every t graded is on the DAILY net series (one figure a session) with a Newey-West HAC standard error (T-3445; a stationary block bootstrap beside it, trades and independent sessions both shown, the per-trade t a diagnostic). The main baseline is a matched random-entry control (T-3444: same trades, side, hold, underlying, time-of-day bucket, market cell and volatility bucket, >= 1,000 seeded draws, signal minus control with a paired block-bootstrap 95 % interval and the line's percentile); the every-Nth-candle control stays as a diagnostic. Code: `core/backtest/research/grading.py`, `core/backtest/research/inference.py`, `core/backtest/research_rules.py` `tiers`. |
| R-100 (6 Oct) | Risk 2% per trade (display; the owner's own choice, re-confirmed 8 Oct against both expert reviews' 1 %); capital cap 15% per trade (recommended range 12-15 % by the risk second opinion, 543472879:docs/reviews/2026-10/risk-second-opinion-2026-10-08.md D2a; the owner chose 15 % on 8 Oct ~23:15; was 4%); advisory trade-count chip at 10 (recommended by the same review, D3a; accepted by the owner 8 Oct ~23:15). Risk %, capital cap and the chip were removed 16 Oct (owner, T-882). Reference capital Rs 3 lakh; NIFTY options first, stocks on paper; no stop-the-day rule; weekly/monthly brakes display-only; event days annotated, not blocked; sound/flash only for taken trades; renew Kite after 4 Nov and keep the data layer provider-neutral |
| 2 Oct | Every notification goes to the Orchestrator first and needs approval; dashboards show the top buy/sell, not the universe |
| 5 Oct | Accuracy = T1 before stop, always with net rupees after costs; the most recent 25% of sessions is the holdout (T-052); an ambiguous bar counts as stop (T-053). All three recommended by the lead (543472879:docs/LIQUIDE_PLAN.md, commit fccc746d; research 543472879:docs/research/T-053-ambiguous-bars.md); accepted by the owner 5 Oct 2026 |
| 7 Oct | Alerts-per-day cap never hides alerts about the user's own trades; buy-above cards say stop-limit |

### Who recommended, who accepted (T-879, 17 Oct 2026)
Board decisions whose values came from our reviews, not from the owner's knowledge. Evidence and old wording:
`543472879:docs/reviews/2026-10/t879-attribution-2026-10-17.md`.

| Decision | Recommended by | Accepted by the owner |
|---|---|---|
| D-16 certification (>= 200 trades, >= 40 sessions, t >= 3, trial ledger, embargo) | trading-domain review `543472879:docs/reviews/2026-10/05-trading-domain.md` change 8 (5 Oct) and the T-225 gate design | 8 Oct ~22:05 (DECISION-LEDGER) |
| D-19 judge signals on the underlying first | expert panel `543472879:docs/reviews/2026-10/postsession-2026-10-09/expert-D19-D22.md` (9 Oct) | 9 Oct ~18:00 |
| D-22 index floor 3 trading sessions to expiry; stock options no new idea inside E-4 | same panel (9 Oct) | 9 Oct ~18:00 |
| D-24 alert budget (<= 6 interrupting alerts an hour, dedupe 300 s, exits always sound) | UI/UX review `543472879:docs/reviews/2026-10/04-ui-ux.md` 6.2-6.3 (5 Oct; EEMUA 191 / ISA-18.2) | 9 Oct ~08:00 |
| D-35 ban list: stock F&O ideas block until today's NSE list loads | the options and the fail-closed fix: trading re-review `543472879:docs/reviews/2026-10/rereview-2026-10-09/trading-claude.md` C-02 (9 Oct) | the owner chose this option 9 Oct ~09:20 |
| FT-53 no stock trigger after 15:00 (now CM_CAS.close, T-873) | "no new idea on the last bar": `543472879:docs/reviews/2026-10/18-market-expert-guidance.md`; the 15:00 value: origin not recorded | recorded as "decided by the user 9 Oct ~08:00" (board, a18dafaf) |

## Platform and operations decisions
| Decision | Why |
|---|---|
| One repo (MarketMind); the original core/ai folders and repos are frozen | single project from 4 Oct |
| One live machine (5070 Ti), dev machine never on Kite | one Kite session per API key |
| WSL + systemd only; Windows only runs launch/ops scripts; everything on the live machine is a one-click script | reliability; the live-machine agent cannot run root WSL commands |
| Release: develop gets instant syntax checks, main gets the full release gate (user, 8 Oct); change freeze 08:15–15:45 IST on trading days, releases any other time (user, 8 Oct); removed code is deleted after a call-graph check; git history is the recovery copy, no archive folder in the tree (owner 17 Oct, R-107; was archive/removed-code, recoverable from commit 385e4668) | stable live sessions |
| No paid services (6 Oct): Tailscale for off-network, no Cloudflare domain, no paid data vendors | user cost decision |
| Remote access read-only until HTTPS; never a public IP; LAN on port 3010 in mirrored mode | security design T-381; mirrored-mode finding 7 Oct |
| Shared data for both Windows users in `C:\ProgramData\MarketMind` | T-382 |
| Comfort density default, header navigation, condensed but readable trading UI | user 6–7 Oct |
| **Current deployment target (owner, 11 Oct 2026):** Windows + Docker Desktop, WSL 2 may be used internally, no cloud VM/Kubernetes; start with a reversible replay-only development stack. The earlier Docker decline in D-34 is superseded for the target only; do not migrate the current live WSL/systemd deployment until the architecture review and a separate cutover/rollback plan are approved. | owner-provided Docker master prompt; T-679 |

## Rejected approaches
- **Exposing plain HTTP plus a passcode on a public IP:** refused. Also refused: "the password is your IP".
  Device approval with a pairing code is the designed alternative, and it is deferred.
- **Cloudflare Tunnel with a paid domain:** rejected as a paid service.
- **Netsh port proxy on port 3000 in WSL mirrored mode:** never listens. Replaced by a gateway on `:3010`.
- **A conviction or certainty score, and hard-coded win rates:** rejected (D-008, D-009).
- **Personal limits as alert gates:** rejected (D-006).
- **Copying Liquide's selection:** not reproducible. The engine reproduces 16 of 17 timing events but not the
  selection. The goal is better outcomes, with agreement only as a diagnostic.

## Assumptions to revalidate periodically
- **Kite subscription and API limits:** the subscription runs to about 4 Nov 2026, then is renewed.
  Per-request history limits are unverified. Re-check them against the Kite docs.
- **NSE session schedule and holiday list:** re-read the circulars at each change and each year.
- **Lot sizes, weekly expiry day, cost rates, risk-free rate:** costs are in `config/costs.yaml`; the risk-free
  rate is in `config/market_rates.yaml` (dated 9 Sep 2026); constituents are in
  `config/nifty50_constituents.json` (STALE after 200 days).
- **Edge:** no family has a positive after-cost expectancy yet. Re-test as data grows: the recorder collects
  index option minute data.
- **Live machine networking:** WSL mirrored mode, LAN IP `192.168.1.14`. Reserve it in the router.


## 9 Oct 2026: SQLite synchronous=NORMAL (T-565, user decision)
User approved `synchronous=NORMAL` with WAL for the MarketMind SQLite databases (faster commits; the last few seconds of writes can be lost on a power cut), on the condition that a full backup is taken first. Backup: `/var/lib/marketmind/db-backups/2026-10-09-t565/` (20 databases, MANIFEST.json with sha256 and row counts); restore steps in docs/OPERATIONS.md section 4. Implemented in `core/shared/observability/sqlite_pool.py` (b96a2cf).


## 9 Oct 2026: desk writes need a desk login (T-367, user decision)
The local API token protects mutating routes. Machine-to-machine routes require the token; the desk's own writes (approve/reject, acknowledge, AI ask) require a desk login: a passcode like the LAN passcode (T-231), writes bound to that session. Chosen by the user over the same-origin-cookie option after the independent security review (543472879:docs/reviews/2026-10/t367-security-review.md) blocked the first build.


## 15 Oct 2026: cloud transformation ADRs approved (owner)
The owner approved ADR-C1..C8 in `543472879:docs/transformation/README.md`: Compose modular monolith; SQLite + Parquet/DuckDB, no PostgreSQL in v1; one Oracle Always Free A1 VM (2 OCPU / 12 GB) later, Docker on the laptop until then (this replaces the 11 Oct "no cloud VM" decision for the target); Tailscale-only access; one Kite session owner; long-term storage of Kite data for personal research/ML approved; backups pulled by the laptop when online plus an on-demand export to an external disk, with a hard laptop disk budget; local AI loads only on the GPU. Tickets T-759..T-768 (C-01..C-10).

## 15 Oct 2026: external-disk backups are copy-only (owner)
Backups to the external disk copy `D:\MarketMind\local-data` and never move or delete anything on D:; D: keeps everything. The owner cleans up older history by hand when D: fills. No automatic move-off-D: step will be built (T-767 revised).

## 15 Oct 2026: alerts back on the Desk; fixes allowed during market hours while in development (owner)
- **Alerts (T-775):** the owner asked that ideas and alerts reach the Desk for testing. `backtest_gate.mode` is back to `shadow` (verdict shown on every card, routing unchanged) and the signal engine's EMA44 strategy is evaluated again (`rules.enabled: true`, still `gateway.mode: observe`, never an inbox item). Both had been switched on 13 Oct (fb9f4599) without a recorded owner approval. Trading mode stays SHADOW, Telegram forwarding OFF, no order is ever placed. The families remain UNPROVEN (audit verdict PREVIEW ONLY; T-634 found no edge for the user's C1/C2 rules, which stay locked off in code). Enforcing the gate again needs the owner's approval.
- **Change freeze:** while MarketMind is in development, a defect seen in the live market is fixed and deployed during market hours instead of waiting for 15:45 (owner, 15 Oct). Every fix still needs its tests and precheck; this replaces the 08:15-15:45 freeze for development builds until the owner restores it.


## 22 Oct 2026: thin option contracts are approvable with a written reason (owner)
Owner, 22 Oct ~11:30 IST (chat answer "Approvable with a reason"): an option contract whose live quote fails the `option_quality` limits (spread, day volume or open interest: verdict THIN) is no longer REFUSED or watch-only. It is an entry card and an entry alert again, approvable only with a written override reason (`idea_gate.min_override_chars`) like any other overridable gate BLOCK, and the card keeps its "hard to exit: spread X%, OI Y lots" warning. Nothing else in the gate changes: no usable live quote (NO_QUOTE), an INVALID_LEVELS card, a live price past the card's levels (`quote_vs_levels`), notices, the F&O ban list and every other never-approvable reason stay REFUSED; personal limits stay advisory (D-006). The thresholds are unchanged (still UNVALIDATED, T-496). Replaces the T-976 lead decision of 17 Oct (THIN = watch-only) and the T-1247 save-time judgement.

## 22 Oct 2026: four advisory loss warnings (owner)
Owner, 22 Oct ~13:20 IST, after a day of 15 trades with 14 losses: "Yes, build the four advisory loss warnings: cool-down, flip, weak-entry and evening review." The personal guardrails (`core/config/guardrails.yaml`, `ideas/guardrails.py`, the one component) are switched back on for WARNINGS ONLY: a cool-down after a losing close (30 min, the owner's earlier value of 5 Oct), a losing streak (3 losing closes in a row today), a flip to the opposite side of the same underlying soon after a loss (30 min), a weak entry (the card's own reward:risk check FAILed), and an evening review. D-006 stands: nothing blocks, gates, sizes or approves; `blocking` is always False and the texts state facts, never advice. The values are the owner's preferences, not market rules (no exchange, SEBI or broker rule sets them; status UNVALIDATED, enforcement ADVISORY in the settings registry). Trades-per-day stays removed and no day-loss figure is set (the realised net is always shown as a fact). Owner, 31 Oct 2026 (T-2509): ADD a warning-only personal daily-loss limit (guardrails.yaml `day_loss_rupees`, settable in System > Every setting; unset = no limit): the Desk "Room today" turns amber near it and red over it; it never blocks, gates, sizes, suppresses an alert or changes an approval (D-006). Partly reverses T-882 (owner 16 Oct: "there should be no such personal rules") for warnings only. Tickets T-1320 (cool-down / streak), T-1321 (flip), with the weak-entry and evening-review tickets.

## 22 Oct 2026: negative-expectancy families are held by the backtest gate (owner)
Owner, 22 Oct ~15:00 IST, after the live engine review (STAGED_BREAKDOWN: 39 closed today, -13.8 R paper; its backtest cell n 406, T1 59% vs break-even 71%, expectancy -211 and stressed -391 rupees per lot after costs): "Yes: families whose backtest expectancy after costs is negative are held from sound and To decide, shown in a visible 'Held by backtest' section with the numbers; everything else unchanged. Keep improving those families with replay-tested fixes." Built as `backtest_gate.mode: enforce_negative` (T-1357, `core/ideas/ideas/backtest_gate.py`, the one gate component): an entry whose verdict carries an expectancy after costs below zero (the deciding cell: the symbol's own, else the shrunk peer cell the verdict used) is stored HELD_BACKTEST, never pending and never an alert, with its figures (n, sessions, T1 rate vs break-even, expectancy, stressed expectancy, as-of) in `payload.backtest_hold`; later events of a held idea are held too; a held card is approvable with a written reason (`allow_override: true`, `idea_gate.min_override_chars`), consistent with the thin-contract decision above. This replaces the T-775 shadow (owner, 15 Oct) for the negative families only: unproven families without a figure, unknown expectancy (no cell, stale or rebuilt cache), zero and positive cells, the NIFTY index plan and the release gates stay exactly as in shadow. The held families keep being improved with replay-tested fixes (T-1342, T-1350..T-1356), not switched off.

## 22 Oct 2026: UX redesign approved; open risk only in the top bar (owner)
Owner, ~15:50: "Approve the redesign as in the mockup and spec, but keep the earlier rule: open risk only in the top bar,
no P&L figure. Go with the designer's choices on the 4 open points." Spec 543472879:docs/designs/T-1361-ux-redesign.md and mockup
docs/designs/T-1361-mockup/index.html (T-1361): one right-side Alert box on every page (T-1360, CRITICAL pinned on top),
8-page navigation (Insight renamed Options, News its own item, AI health and the Dev board inside System), equal-height
card grid with at most 10 cards in 2 rows (wide/tall exception for charts, the OI ladder, tables, the Dev board), Desk case
cards 2 x 2 at 1366, plain-language layer (T-1359). The top bar shows open trades and rupees at the stops, never a P&L
figure (Q3 / T-612.7 stands). Build tickets T-1363..T-1374 (Desk: Claude; web: Codex). Hard-to-exit ideas are skipped
(no sound, folded footer; reverses the 13:45 chime part of T-1334).

## 22 Oct 2026: UI tests check what the trader needs, not a frozen layout (owner)
Owner, ~16:00: "our ui will keep changing as per our need let's not hardcode it's layout too much which makes changing
impossible". From now on UI tests (Desk ui tests, web Playwright, visual baselines) assert BEHAVIOUR and the trader's
needs - the right facts and numbers are shown with their age, fresh vs stale is visible, nothing overlaps or is cut off,
text stays legible (type scale), alerts arrive, actions work - NOT exact pixel heights, row counts, column counts, CSS
class names or full row-key lists. Layout values (column widths, card heights, grid columns, sizes) live in one place as
CSS tokens / a layout config the tests read, so a layout change edits that place and the tests follow. Visual baselines
are kept for a few key screens only and are refreshed with a stated reason when the owner changes a layout. The rules
that guard against bugs (no layout shift on polls, no lost row, no overlap, legibility minimums) stay.

## 22 Oct 2026: automatic rule tuning with one-click owner approval (owner)
Owner, ~18:55, after asking that "our system should auto tune it's rules to produce best result based on past tests"
and weighing the overfitting risk (about 6 recorded sessions): "Yes: automatic nightly search, holdout scoring and
forward shadow runs; proven winners come to me for one-click approval." The search, holdout scoring (once per
candidate, Holm across candidates, costs included) and a forward paper track on live sessions (labelled, no alerts)
run automatically; only a candidate that beats the current rules on forward data reaches the owner, and the owner's
click is the only switch (then the normal ticket, gate and deploy). Builds on T-1343/T-1346 and Test a day (T-1383).

## 22 Oct 2026: on a backtest version mismatch, keep holding families whose last complete backtest was negative (owner)
Owner, ~17:45: "Yes: on a version mismatch, keep holding families whose last complete backtest was negative, labelled
with the old version; never release on an old figure; approvable with a reason." In `mode: enforce_negative`, while the
gate cache's newest complete run is built for another config version (a deploy changed the code before the rebuild),
an entry whose cell had an expectancy after costs below zero in that run is HELD_BACKTEST with that run's figures and
'previous build <v> (as of <date>)'; the verdict itself stays HOLD CONFIG_VERSION_MISMATCH without a figure, so
an old figure never releases an entry or makes anything ELIGIBLE (an older positive or unknown figure keeps the shadow
routing; in `enforce` a mismatch still holds). Approvable with a written reason as in T-1357. Lead decision with it
(T-1358, correctness): the config version fingerprints exactly the code the backtest build and the certification load
(their import closure, guarded by backtest/tests/test_t1358_fingerprint.py) plus the config files that code reads
(selection.yaml, market_rates.yaml and broker_rules.yaml added); live routing and plumbing (idea service, policy, bar
cache, candles, signal engine, the gate's routing) no longer reset it; the threshold rules moved to
backtest/core/gate_rules.py. Operations shows the share of the day's checks that were built for another version.

## 22 Oct 2026: one UI layout for the whole app, approved (owner)
Owner, ~20:50: "Approve the Recommended layout as in the mockup; freeze it and start building, preview on
localhost:3000 first. Keep the designer's KPI picks; no SENSEX for now." Spec 543472879:docs/designs/T-1394-layout-system.md and
mockup docs/designs/T-1394-mockup/index.html: one-line header (pages + tabs), no footer, a right rail on every page with
the always-visible Market & status panel (indices + VIX with ages, session, Kite, data age, SHADOW, open risk only -
never P&L) above the one Alert box; every page = KPI strip of page-specific facts + equal-height card grid + drawer;
repeated displays removed; AI screens (System > AI, News + Knowledge) inside the same layout. The token / layout /
performance-budget config is the one source in `core/config/ui/` (the T-1395 freeze lock was removed 24 Oct, owner:
"everything old should be removed"). Every page is previewed on local :3000 with real data before live :4000. Supersedes the earlier Desk list-vs-board and alert-box
layout details where they differ. Builds: T-1395..T-1404.

## 25 Oct 2026: retired Desk and Codex workflow history

The old framed Desk and its page scripts (`desk-v2.js`, `coach.js`) were removed under T-1645; the React Desk is the
current Desk. The T-1595 development replay view that exposed `replay.sqlite3` in the Desk was retired; replay reports
remain available in their run folders. The earlier SQLite Codex coordinator, per-ticket branch flow, release PR lane
and UI ownership lane were replaced by `docs/CODEX_PROMPT.md` and the task board.

## 26 Oct 2026: a backtest verdict with no figure is held, not released (owner)
Owner, ~21:15, on architecture review 26 Oct defect #8 (543472879:docs/reviews/2026-10-26-architecture/C-alerts-trading.md 5c: `enforce_negative` failed open): hold.
In `mode: enforce_negative` a HOLD verdict without an expectancy after costs (NO_CACHE, a config-version mismatch
without an older negative figure, UNPROVEN with no cell, an evaluation error) is HELD_BACKTEST like a negative one,
code NO_BACKTEST_FIGURE, reason "no backtest figure: <fault>", approvable with a written reason; a verdict with zero
or positive figures, the index plan and the release gates stay as in shadow (T-2077). This narrows the 22 Oct
"unknown expectancy stays as in shadow" clause above. Every verdict also says what it rests on (`evidence_state`
FIGURE / NO_EVIDENCE / DATA_FAULT, `data_faults`, T-2121), so a data fault is never counted as evidence.

## 28 Oct 2026: dead switches and the trading mode are deleted (owner)

The owner approved items 1-4 of the flags trim audit (`543472879:docs/reviews/2026-10-28-flags-trim-audit.md`; T-2122):
"Yes, remove 1-4". Deleted, not switched off: (1) the SHADOW / PAPER / ALERT trading mode (`ORCHESTRATOR_TRADING_MODE`,
`risk.yaml mode`), the unreachable NIFTY ALERT release gates, the dead decision outbox and tracker hand-off chain and the
Tracker's option ALERT branch; every screen says the true fact instead: "Decision support only: MarketMind never places
orders." (2) The old NIFTY risk engine's house rules: the 15-minute OPENING block (no NSE rule; the session is ACTIVE from
the continuous open), the null opening no-trade window and the stock-options block. (3) The owner's own-rules feature
(T-643: `user_rules.yaml`, `signal_engine/user_rules/`, `MIA_USER_RULES_OVERRIDE`); the research stays in
`docs/research/2026-10-t634-*`. (4) Blocks and switches nothing used: `risk.yaml option_quality.nifty_weekly`,
`signal_engine.yaml candidate_filters` (all off since T-303) and the live `reconcile` sample (`live_enabled`, never on),
and the never-set kill switches `PERSONAL_TRADES_ENABLED`, `PERSONAL_PLAN_EXIT_ALERTS`, `INSIGHT_RECORD`,
`ORDER_HISTORY_ENABLED`, `PERSONAL_LIVE_TICKS`, `ENABLE_TRACKER_LOGIN_SYNC`, `IDEAS_BAR_CACHE_PERSIST`, `AIAD_VALIDATION`
(the ai token is the one switch) and `AIAD_LOCAL_SHADOW` (the finished local-vs-cloud experiment). The safe-defaults
rule in CLAUDE.md now names the real rails. Items 5-6 of the audit (one family status; calibrated thresholds) wait for
a replay proof.

## 29 Oct 2026: D-011 the backtest gate is advisory for every family (owner)
Owner, 29 Oct ~16:30 IST: "flip the switch today", and to the scope question: ALL FAMILIES. Built as
`risk.yaml backtest_gate.mode: advisory` (T-2261), the one switch (`backtest_gate.advisory_mode`, settings registry
`rules.backtest_gate_mode`). The verdict (expectancy after costs, stressed, n, T1 vs break-even, evidence state) is
still computed, stored and shown on every card, as a plain advisory line ("Backtest: loses ₹186 / lot after costs
(604 past trades, T1 58% vs 64% needed) — advisory, not a block": amber, green when the expectancy is above zero). It
never holds a card (no new HELD_BACKTEST) and never keeps a card out of the Desk's "Ready to take" lane
(`ideas/ideas/desk_action.py`), and approval no longer needs an ELIGIBLE verdict. Every other check still
gates Ready: the risk gate (its non-overridable blocks such as quote_vs_levels and the premium chase included),
liquidity, entry triggered, inside the entry window, the T-1006 loss filters and the honest-data rules. Cards held
before the switch keep their stored HELD_BACKTEST status (history, never rewritten); new ideas follow the new mode.
**Supersedes:** the 22 Oct enforce_negative hold (T-1357) with its 22 Oct version-mismatch and 26 Oct no-figure
extensions (T-1358, T-2077) above; rule A1 "backtest not negative" for the Ready lane in
`543472879:docs/reviews/2026-10-28-ui-rethink.md` (28 Oct); and the 25 Oct owner decision that the gate leaves shadow only after a
certified family. The holding modes stay in the code for a future owner decision. T-2351 (1 Nov): the old `shadow` mode
is deleted (advisory is the one non-holding mode); a config that still says shadow is refused as INVALID_MODE.

## 30 Oct 2026: the live regime LOW_VOLATILITY is a RANGE day (owner)
Owner, 30 Oct 11:00 IST (multiple choice, T-2282 with T-2272): LOW_VOLATILITY counts as RANGE (sideways: both sides
allowed, range-day handling), not UNKNOWN. `regime.classify_regime` gives LOW_VOLATILITY only for a NIFTY trend score of
-1..1 with low ATR %, the same scores as RANGE_BOUND. Built in the one mapping, `ideas/regime_vocab.py`
(`_ORCHESTRATOR_LIVE`): idea evidence, the AGAINST / WITH / NEUTRAL alignment (`ideas/intraday_regime.py`), the plan
bias, session outcomes, the replay studies and the backtest regime report all read it from there. Effect: in such a
session the current regime is RANGE, so the alignment is NEUTRAL and the AGAINST-trend hold does not apply to either
side; before, the label was UNMAPPED and the idea's regime had no current basis. HIGH_VOLATILITY, UNCERTAIN, EVENT_RISK
and the bare BREAKOUT / BREAKDOWN labels stay UNMAPPED. Not a backtest input (the backtest cells are keyed on the
previous close's daily regime), so the backtest fingerprint is unchanged.

## 30 Oct 2026: the same-side cap counts only live ideas and is decided again (owner)
Owner, 30 Oct 11:00 IST (multiple choice, T-2014): the per-side cap (`ideas.yaml side_cap`, 3, UNCALIBRATED, number
unchanged) counts only LIVE ideas. A slot is held by an option idea raised as approvable while the idea is live and its
entry card is pending or approved; a LAPSED, rejected or information-only card frees it. The cap is decided again at
every entry event of an idea, and a live idea held by the cap alone is decided again when a slot of its side frees,
oldest first: its card (same event, same levels) becomes approvable inside that card's own approval window, never a
fresh one, recorded in the card's history and judged again by the one alert service. The Desk says "Information only:
3-per-side limit full" for a capped idea, and the approve route refuses it. Owner 30 Oct 12:40: built tonight,
replay-tested on the day's recorded ideas, live from Monday's open (not an in-session hotfix).

## 30 Oct 2026: the certification holdout drops the calibration sessions from both sets (owner, T-2349)
Owner, 30 Oct 18:00 IST (multiple choice, option A; 543472879:docs/reviews/2026-10-30-strategy-research.md rule S2 and P4): the
three calibration sessions (validation.yaml `split.calibration_sessions`, 29 Sep-1 Oct 2026) are dropped from BOTH
development and holdout, and the holdout is the latest 25 % of the remaining sessions with the labelling-horizon gap
before it (about 618 sessions on today's history). Before, the holdout had to lie strictly after the last calibration
session, which left 12-15 sessions, so no cell could ever reach the 40 holdout sessions certification asks for. Built
in the one split rule, `backtest/splits.py` `embargoed_split` (rule name `chronological_embargo_drop_calibration_v2`):
the backtest stats, the gate cells, the certification and every other scored split read it. **Caveat (recorded with
the decision):** the T-1006 loss filters already in force were read from the T-869 development tables and confirmed
on a 614-session holdout that overlaps the new holdout, so the new holdout is not untouched for the filter choice in
force (it is untouched for the 30 Oct research hypotheses H1-H5); a fully clean test of those filters exists only in
sessions after 30 Oct 2026 (the forward paper trial).

## 30 Oct 2026: the backtest certifies the managed exit the card plans (owner, T-2421)
Owner, 30 Oct 18:00 IST (multiple choice: "certify what the card tells the trader to do"): the gate cells (the input
of every card's backtest verdict), the certification and the gate's track record judge the managed exit (T-2346: half
at T1, the rest with its stop moved to the entry, everything flat by the plan exit), not T1-or-stop. One switch,
validation.yaml `labelling.certify_exit: managed_exit`, read by `backtest/core/stats.py` `judged_rows` (a trade
without a managed label is not judged; a managed switch with the label turned off is refused loudly). The T1-or-stop
cells stay in the backtest results as information, next to `exit_policies.managed_exit`. The card's advisory line
names the exit it judged: "Backtest (managed exit): loses ₹186 / lot after costs (...)". The T1 rate and its break-even
on that line are still T1-before-stop figures (now T1 before the stop by the plan exit) and are information only.

## 5 Nov 2026: one trailing rule, the idea engine's, for tracked legs (lead, T-2793)
The option exit rule is `core/ideas/ideas/lifecycle.py` `step_option` with `config/ideas.yaml` `exits` (the rule the
backtests and replays measure): a target hit moves the stop to the ladder rung (T1 -> entry, Tn -> T(n-1)) and
restarts the trail from that target (the next trail step is measured from the target; the bar that hit it does not
trail). The Tracker asks the same rule through `levels.trailing_step`; it now sends which targets its last answer
covered (`targets_answered`), so a target reached since restarts the trail as the engine does (before: the ladder was
taken but the trail ran on in the same answer from the old trail level, tighter than the engine; NIFTY NOV 23450 CE,
5 Nov). A gap through several targets takes the highest rung and trails from the highest target reached. No owner
decision was needed: no second rule is kept, and a caller that does not send `targets_answered` gets the T-2844 answer.

## 6 Nov 2026: limits become lines; verification informs, it does not silence (owner, T-3110)
Owner, Fri 6 Nov 2026 evening: "check what all can be removed which is user request or hardcoded". Evidence:
local-data/reviews/2026-11-06-alert-review/ (limits.txt, funnel.txt, evidence.txt). Each of these used to keep an idea from the
owner; now it reaches him with the reason as a plain line. Only a verified idea reads Ready and approval still checks quality
before anything shows as takeable: an idea may be approvable and say Not verified; the Desk's TAKE rule is otherwise unchanged.
- Market now: against, or unknown, is a normal card with its line, never Ready (T-2689 asked for "marked (advisory)"; it was
  built as information only). Replay on 2 Nov only, UNCALIBRATED.
- Stock score cut of 60 (T-876, UNCALIBRATED; 54 % hit target below it, 53 % above): deleted; every stock idea states its score.
- Duplicates (85 ideas, +0.146 R, no worse than those shown): the rule is deleted. Another family or another strike has its own
  row with "Another idea type agrees: ...". The same contract from the same family stays one alert (T-1352).
- Entry over 5 minutes late (66 ideas, -0.174 R): rings as its entry, once per idea, "Late by N min. Entry was X, price now Y",
  shown last (`idea_rank`), never approvable or Ready. No live price: it says it cannot be acted on. The 5 minutes stays.
- Near the plan exit: a line with the minutes left, no longer a step of the Ready rule (T-2690 replaced; T-874 removed the same
  14:45 clock rule). An unreadable plan exit still fails closed.
- Paper trials (T-2960, T-2965, T-2782): an alert labelled PAPER TRIAL under the same flow rule; ALERT_ONLY, so never approvable
  and never Ready. A trial's silence was its design, so its measurement is kept intact: `paper_trials.py` and the stored idea are
  unchanged (notify false, reason paper_trial, idea_notify_log shown 0); the ledger reads ideas and events, not the inbox; no AI
  read; no attachment or arbiter; nothing to Take, so no link. The 44 EMA paper family (T-3021) stays recorded only: its own
  evidence ticket is open (limits.txt 50).
- Data-safety drops (levels invalid, contract refused, cash sell, replayed, a late entry of an ended idea): still never an entry,
  now ONE info row per idea and reason (NOT_OFFERED) saying why and that it cannot be acted on. No tier names the kind: no sound,
  so a replayed row can never ring.
Stay, with reasons: the loss filter until a replay of its cancelled ideas (another change moves its timing); the 30-minute lapse
until its measurement (limits.txt 21); the intraday regime hold (limits.txt 27), not part of this decision. No figure here says
removing a limit makes money: 6 Nov was one strong up day; more notifications means more losing cards too, which is why each
line is stated and late ideas are shown last.

## 6 Nov 2026: every new idea notifies; no same-side limit; flow control decides only how loudly (owner, T-3092, T-3093)
Owner, Fri 6 Nov 2026 evening: on 6 Nov the idea NIFTY 17th w NOV 24500 CE (Staged breakout, entry 369.05 at 10:29) reached
all 3 targets, +53.7 % on paper, and the owner got no notification. The owner removed the "only Ready, verified ideas alert"
rule (T-2953, 5 Nov) and the same-side limit (T-2014, 30 Oct; T-2914). This reverses both, and T-2000 for a held idea's new
entry. A new option or stock idea and its entry reached are ACTION alerts with sound and banner, approvable or information
only or held; the alert states its status in plain words ("Not verified: <reason>" or "Ready, verified"), and it stays
decision support: no order code, unproven stays labelled unproven. One notification per idea per event.
Owner, same evening: "The same-side limit did protect you on bad days: then somehow we have to optimize this right" and
"Alert volume will jump: have some mechanism in place to control the flow but dont block them all." So no idea is blocked or
hidden by count. The cap's block and re-offer are deleted (the old `idea_side_cap` rows stay, unread); a stated exposure fact
takes its place on the alert and card ("5th bullish idea open now; you hold 1 bullish position: these tend to win or lose
together"), information only, never a gate. Flow (`alerts.yaml idea_flow`, UNCALIBRATED, 5-minute window from the evidence
review's load: 131 new ideas a day median, peak 20 and 68 in 5 minutes): every idea has its row; per window the ideas shown
first ring one by one, the rest share one notice ("+6 more bullish ideas") with one sound; a Ready, verified idea always rings;
flood mode never silences an idea and ideas do not load its count. The order (`ideas/ideas/idea_rank.py`, one pure function) is
NOT quality: nothing measured picks winners ahead of time (0 of 68 session tests pass correction,
local-data/reviews/2026-11-06-alert-review/evidence.txt), so the screen says "shown first", never "best": Ready first, index
ideas next, then the rest, last (labelled) a missed entry, corrected levels, an entry from 14:30 on. Tier and rank are stamped
on each alert when it fires so later sessions can measure them. A missing count-limit key now means off. The new-idea sound
policy (top-ranked only, none after the close) is deleted. Other limits (market-now hold, min_equity_score, approval lapse,
missed entry, duplicates, loss filter) are unchanged: the lead decides them after the evidence review.

## 6 Nov 2026: a setup can be tuned and rerun on screen; it never changes an alert and never reads as proven (owner, T-3103)
Owner: "lets make each parameter configurable and rerunnable on ui". Backtest > Test a setup: a job, owner only, refused in
session, with saved results readable at any time. The verdict is the one proof rule (`card_readiness.type_proof`), which needs
a backtest a setup does not have, so a good-looking sample still reads "Not proven". Every new setup, and every nearby setting
tried, is a row in the runtime trial ledger: the count is on the page, because more tries mean more chance of a lucky result.
That ledger is the one count (`all_trials`), so these tries also raise the certification bar. The same setup again adds none.
A later step may link a setup to alerts; not now.

## 6 Nov 2026: alerts as Chrome notifications while a tab is open; no phone push for now (owner, T-3102)
Owner, evening: first "Yes, build web push", then "lets not focus more on phone... web view is the current target on
chrome". So: Chrome on the desktop, with a MarketMind tab open, visible or in the background. A plain `new Notification`
from the tab that owns sound. No service worker, so T-480 UD-6 stands unchanged and `manifest.test.js` is untouched; no
server sender, key pair, push library or outbound call, so T-1182 (nothing forwarded outside the app) stands too. With
Chrome closed or every tab closed nothing arrives, and the control says so; a phone gets nothing.
What rings is decided once (T-3092): the notification follows the sound step's list (`soundsToPlay` over alerts-fx `plan`
and `applyFlow`), one per ringing alert or idea and one per group notice. Sound off silences only the sound. It does not wait
for the audio unlock that `drainRings` waits for, because a background tab nobody clicked has no audio. Text is kind, symbol
and a plain status, never a price, P&L or the alert's title. The record is the alert's own append-only log (`alert_events`:
NOTIFY_SHOWN, NOTIFY_CLICKED, NOTIFY_NOT_SHOWN with the reason), no new table; Seen stays the alert's ack; owner only.
Web push remains the way to reach a locked phone, if the owner asks again: analysis in
`local-data/reviews/2026-11-06-alert-review/delivery.txt` section 6.
policy (top-ranked only, none after the close) is deleted. Other limits were decided after the evidence review (T-3110, above).

## My strategy: live alerts from the owner's setups (owner, 6 Nov 2026 night, T-3144)
Owner's words, with the whole T-3121 search result in front of him: "with the entire result show above, i am willing to try this
strategy; add new column which say my strategy; publish all the alerts here, not just 45 min, any other which is giving somewhat
positive results; no such restriction going forward anymore." And later that night, naming the first five for the Muhurat session of
Sun 8 Nov and Mon 9 Nov onward: he has followed this approach for years.
The owner approves, fully informed that NOTHING HERE BEAT THE LUCK TEST (`local-data/reviews/2026-11-06-alert-review/setup-search.txt`).
This overrides "certified first" for the families of `core/config/my_strategies.yaml` only. Still in force: no order code; AI does not
approve; every alert states "My strategy, not proven: did not beat the luck test"; never Ready, verified unless the one proof rule says
so (a family has no backtest row, so it stays RESEARCH); the data-safety checks; time-aware rules; market rules as in CLAUDE.md.
How: a pass in the ideas service, on the candles that just closed, on bars it already reads: the ideas service owns decisions and needs
no collector deploy (data collection stays untouched, T-2123), and the rule is the research evaluator itself, so a setup runs as tested.
Each signal takes the gateway's route (contract, levels, costs, gates as they stand) into a card and alert of its own family; the paper
ledger keeps its forward record, real quotes only; T-3092's flow control decides how loudly it arrives.
Viewers see none of it (owner's own setups, as Test a setup). A value changes in the file, no code.
Owner's additions, same night: each setup has a watchlist (the names where its backtest had results, chosen after seeing them, so biased, stated on its
card; the owner edits it in the file); days to expiry is a per-setup switch, off live on the two stock setups so they do not sit idle, each alert saying
"Without the expiry filter, not as tested"; the session's end compares three sides per session (My strategies, the system's paper trades on the same
recorded prices and costs, the owner's real fills, owner only).

## AI assists on live positions (owner, 7 Nov 2026)

Owner, on "the project rule says AI never sizes a trade": "then it should change we are actively using ai to assist and this is major part where it can help predict things faster then human". So AI may read a live position, predict how a pullback will resolve, and suggest adding and how much.

What stays: no order path, ever. No AI output reaches an order, a gate or an idea's approval; the owner decides. New: every read is labelled AI, states its measured record (none yet, until scored), and is stored with what happened next, so the record is real. Known against it at the time of the change: on 15 live sessions, adding a lot at the line had a worst day 86 % larger; 7.5 years of history showed a touch of the line no better than a random time. Those figures are shown with any add suggestion.

## Bulk history reads use both Kite keys (owner, 14 Nov 2026, decision D2)

Owner, in chat, after being told that Kite's docs do not say whether the rate limit is per API key or per account, and
the Kite Connect terms clause (https://kite.trade/terms, retrieved 2026-11-13: use beyond the limits needs Zerodha's
written consent, 2(b); a circumvention can end API access, 2(a)): "use both keys and make it 2x faster".

Why it stays inside the limits: the two keys belong to the owner's TWO separate Zerodha accounts (A and B), each its own
Kite Connect app, API key and daily login, so each has its own documented "Historical candle 3req/second"
(https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-14). Each key spends only its own budget, paced to
its own target (2.0/s, `core/config/kite_limits.yaml`); no key ever goes above it.

What changes: bulk-lane history reads (`/instruments/historical` only: backfills, the after-close band fetches, backtest
fetches) go round-robin across every logged-in key (`core/market_data/kite.py`), so two keys read bulk history up to twice
as fast. The after-close near-the-money band job asks 4 contracts at once and its cap doubled (6000 to 12000); its last
line says how many keys served it. What stays: urgent and normal reads keep their fixed key; a read is never re-sent on
another key after a 429 (it fails labelled RATE_LIMITED, and that key leaves the bulk rotation for
`bulk_spread.bench_seconds_after_429`, UNCALIBRATED, logged once); a key whose session ended hands its reads on as before;
account reads never move; one key logged in = exactly as before. `bulk_spread.enabled` (default on, the owner's) turns it
off.

## Quotes and history reads use the key with the most free budget (owner, 19 Nov 2026, T-3857)

Owner, 19 Nov 2026 evening, on "every quote runs on Account B's key while Account A's quote budget is unused" (live 17 Nov:
B took 1,500 quote reads an hour, half of its 60 a minute, A took 4): "YES, spread quotes across both Kite keys", with the
design left to the lead.

Why it stays inside the limits: each key spends only its own family budget through the shared limiter
(`core/kite_limiter.py`, per key files), paced to 70 % of its own documented limit (quote 1 req/s, historical 3 req/s,
https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-10-23; `core/config/kite_limits.yaml`). Two keys = two
budgets; neither goes above its own target.

What changes (`core/market_data/kite.py`, `kite_limits.yaml` `read_spread`, on by default): with two keys logged in
(`shared.contracts.kite_session.logged_in_keys`, the one rule), every quote read and every urgent / normal history read goes
on the key whose queue in that family is shortest (the shared slot file, which any process's grants and any 429 rest push
out, plus this process's reads still waiting); level keys take turns. A candle read keeps its instrument on one key unless
that key's queue is more than `sticky_slack_seconds` (2 s, UNCALIBRATED architect choice) longer; a quote is a stateless
snapshot and has no affinity. A read answered 429 is sent ONCE more on the other key (its own budget and rest apply; a
second 429, a resting key or a full queue leave the labelled RATE_LIMITED answer): one retry, never a storm. This changes
the committee review's "a 429 never moves a read" (13 Nov) for these reads only; account reads, bulk history (D2 above) and
a one-key machine are as before. A key whose token Kite rejected is skipped. The collector's stream stays on its own key.
System > Kite shows each key's quote and history use per minute (T-3408) and now the reads the choice placed on the key
and the reads it took over after the other key's 429.

## Deploys in market hours: only the collector is held (owner, 17 Nov 2026, T-3802)
Owner, 17 Nov 2026 07:40-07:45 IST: "Only collector deployment should be blocked in market hours" ... "Fix and optimize
it." This replaces the change freeze for the app stack (the 8 Oct row above and T-1130 / T-1487 / T-1253).
- **Allowed any time:** a gated `scripts/mm.ps1 deploy <sha> [service ...]`, `release` and `rollback`. Inside the session
  hold (deploy/ops.conf FREEZE_START/END, the one hold rule) they restart only the app services the change reaches (web,
  broker, trades, ideas, jobs, ai), each against the commit it runs, and say which restart and which keep running. Why:
  each Python image holds all of core/, so restarting by image would restart the market-data capture for any change;
  the import graph restarts only what the change can affect.
- **Market-data:** only with the owner's written reason (`-OwnerReason`, recorded with the Windows user): a restart drops
  the live quote stream and the minute snapshots of the restart. Without it a change that reaches market-data deploys
  the other services and its part waits.
- **Jobs:** allowed. Its session recorder re-reads the ideas inbox from its own log after a restart (the inbox keeps the
  last 100 events), so nothing is lost; only the lag of the gap's events reads late. A running batch job runs again at
  its next slot.
- **Backtest fingerprint changes:** allowed in session (T-2269's refusal goes): a deploy only queues the rebuild, which a
  request after the morning cut-off runs in the after-close chain; the Ideas cards label the previous build's figures.
- **Kept on every deploy:** the change-impact gate of the exact tree (low priority in session; never the full suite), one
  deploy at a time (the deploy lock), the post-deploy check with automatic rollback of the services it restarted, the
  deploy-log row.
- **Still held in the session window:** the collector (`mm deploy collector` only, no override, T-2123), heavy jobs and
  rebuilds in the jobs container, the full suite / nightly, the compaction, any WSL shutdown, `mm rest`.
- **Safety review (17 Nov):** refused in session: a schema change, a dependency lock, a change that would leave
  market-data or the collector on old code beside the restarted services (unless `-OwnerReason` restarts market-data or
  `-PartialDeploy '<why>'` accepts it, logged with the Windows user), a jobs restart over a running backtest. A partial
  deploy or one that restarted nothing is never reported as success (exit 5 / 4; `release` does not push); after the
  session the watchdog names the services still on an older commit. A deploy queued into the session (lock wait, long
  build) never starts; the hold is read again after the wait and before the containers change.
- **Retired:** the hotfix lane (its reduced check `hotfix-check.sh`, its evidence folder, its one-service / one-commit
  P0-P1 / shared-config rules) and the `mm hotfix` command: `mm deploy <sha> <service>` is the one way.

## Orders are staged and owner-gated (owner, 19 Nov 2026, D-015): APPROVED by the owner 21 Nov 2026, stage 0 only; stages 1-2 wait for the readiness gate
Owner, 19 Nov 2026 20:20 IST: "this has to change, else how are we going to algo and automated trading: we need to work
towards readiness" (CLAUDE.md, "Orders are staged and owner-gated"). Owner, 21 Nov 2026: the design below is APPROVED as the
plan, and ONLY stage 0 is built now: no live order path and no order service exist. Stages 1 and 2 are not built and each
needs the owner's written yes after the readiness gate (`python -X utf8 scripts/algo_readiness.py`); the gate numbers are in
docs/ARCHITECTURE.md section 14 (UNCALIBRATED unless a source is cited there).
- **Stage 0 (built, 21 Nov 2026):** the dry-run order path (core/trades/dry_run_*) builds the exact Kite request, answers it
  with a SIMULATED response and sends nothing. Every would-be order also passes pre-trade controls (trades/order_controls.py:
  session guard through core/shared/session.py, price band and tick, freeze quantity, market-protection rules, tag), a rate
  planner and broker-reply states (trades/order_rate.py: Kite's 10 a second, 400 a minute, 5000 a day, 25 modifications per
  order, 429 as a back-off), and a pure risk engine (trades/risk_engine.py: per-trade risk, daily loss, heat cap, open lots,
  drawdown halt, kill switch; limits from config, UNCALIBRATED, 1 lakh scenario); the verdict is stored beside the request
  and a failed check refuses the order. A reconciliation plan (trades/order_reconcile.py) runs on the dry-run record only. It
  stays the only order code until stage 1 is approved. Known gap: the repo holds no dated price-band facts, so the band is an
  input (the quote's circuit limits on the paper row) and without it the order is refused "band not known"; freeze limits
  exist for the NSE indices only.
- **Stage 1 (NOT built, waits for the readiness gate):** an order layer in its OWN top-level package and compose project (`orders/`, never inside `core/` or `ai/`), OFF
  by default, unreachable from a dev machine, every order approved by the owner one by one, tiny size, buy-side only.
- **Stage 2 (NOT built):** supervised automation (orders sent inside hard limits, the owner watching and holding the kill switch), only
  after the stage-1 gate passes and the owner switches it on.
- **Every stage keeps:** one kill switch, per-order and daily limits, idempotent client order ids, reconciliation with the
  broker, an append-only audit log, the session guard of core/shared/session.py, static-IP and algo-tag compliance from
  primary sources (SEBI circular 4 Feb 2025 SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013 and its extension 30 Sep 2025
  SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/132, Kite Connect docs, Zerodha support).
- **Safety tests move with the stage and are never weakened to pass:** an order call is allowed in exactly one file of the
  order package (`orders/src/orders/kite_live.py`) and nowhere else; the current guards (tests/ops/test_t2498_no_order_path.py,
  the MCP allow-list, the read-only order book) stay as they are until the owner approves stage 1, and the new guard set is
  written in docs/ARCHITECTURE.md section 14.5.
- **Superseded for the order path only (owner decision needed, not taken):** D-006 (personal limits are advisory) and D-013
  (a backtest never blocks): an order's daily-loss, per-trade-risk, exposure and edge limits BLOCK it. Alerts and cards keep
  D-006 and D-013 unchanged.
