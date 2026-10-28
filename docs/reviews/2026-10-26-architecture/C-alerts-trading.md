# C. Alert quality and trading engine review (brief section 7, Part 8 alert parts)

READ-ONLY review of D:\MarketMind develop HEAD (267f48bc), 26 Oct 2026. No code changed, no restart, no Kite, no secrets.
Method: reuse of the 26 Oct evidence (logic expert review, alert outcomes, alert timeliness, three deep scans, R-111,
R-112, R-113, T-2038), each claim re-checked against the code with file:line. No study was re-run.
File paths are relative to `mia/` unless stated.

## 0. Verdict in plain words

1. **No option or cash idea family has a proven edge after costs.** Every pre-registered holdout from 26 Oct is negative
   or unproven: stock options SO3 -453 Rs/lot [-652, -271]; NIFTY NO2 -307 [-842, +196]; cash SC2 -190 per Rs 1 lakh
   [-340, -36]; R-111 V1 -127; T-2038 F1 -331 (REAL); R-112 N8 +266 on 26 trades [-509, +1,164] (not proven). This
   still holds on today's code: the levels geometry that causes it has not changed (section 3).
2. **The loss is in the trade's shape.** Staged option T1 = 0.28 daily ATR, stop = 0.44 ATR with a risk floor of at least 12 %
   of the premium. So T1 is about 0.64 of the stop distance, and break-even needs 59 % hits before costs and 62-66 % after.
   The measured hit rate is 56-59 %. Cash flash: T1 0.75 ATR vs stop 1.5 ATR (the config comment itself says it "needs a
   >67% hit rate"). No entry filter has fixed this. R-113 tested 11 filter sets and every one stayed negative.
3. **The option side is now mostly non-actionable, but not everywhere.** The `OPTION_PAPER_ONLY` switch (T-2018) blocks
   option-idea alert facts and approvals on the server. Three paths still let an unproven idea make noise or be approvable
   (section 5): (a) the browser's own "New idea" chime ignores paper-only; (b) under `enforce_negative`, cash
   (EQUITY) ideas with no figure stay PENDING_APPROVAL with an alert; (c) the NIFTY 09:30 INDEX_PLAN (family INDEX_LEVELS,
   UNPROVEN) is accepted as PENDING_APPROVAL, and `approval_decision` runs no check on rows without an idea_id.
4. **Ideas are late because of the Kite-history queue, not the alert pipeline.** An alert is written in the same
   transaction as its event, and the Desk shows it a median 2.6 s later. Option-idea bars come from Kite history at
   2 req/s (`config/ideas.yaml:346 option_bars_source: kite_history`, `orchestrator/ideas/service.py:288`), so 5-minute
   exits arrive 85-150 s late and staged 1-minute ideas 17-72 s late. Making alerts faster does not help while the
   strategy loses money (brief: "a faster unprofitable strategy is not a better trading system").

## 1. The path, verified (authority per step)

| Step | Authority in code | Single or duplicate |
|---|---|---|
| Ticks | `signal_engine/collector.py:1,281-314`: ONE KiteTicker. Tracker ticks come over SSE from it (`trade_tracker/live_ticks.py:7,151`). `server/.../prices_controller.py:101` reads the same engine | **Single** (git grep: no other KiteTicker) |
| Watch leases | `signal_engine/collector.py:49 WATCH_LEASE_S = 330.0` (T-1967; was 30 s, so every read fell back to REST) | single |
| 1-minute bars from ticks | `signal_engine/bars.py:208 BarBuilder` | single builder from ticks |
| Underlying bars for ideas | `orchestrator/bar_source.py:58-75`: `ORCHESTRATOR_UNDERLYING_BARS`, default kite_history. The live stack runs `engine` (`deploy/docker/compose.yaml:314`), but the settings registry note still says "default-off until measured" | two sources by switch (engine live, Kite history fallback) |
| Option premium bars for ideas | `config/ideas.yaml:346 option_bars_source: kite_history` (the stream path, T-1552, is IN REVIEW and switched off) | Kite history only, which is the latency root cause |
| History gateway | `bar_source.insight_history` is the one caller of `fetch_zerodha_candles` (guard `tests/ops/test_t1176_one_history_gateway.py`) | single |
| Resample 1m to 5m/15m | **Two resamplers.** `orchestrator/bar_source.py:118-125` anchors with a hard-coded `local.replace(hour=9, minute=15)` (line 120). `replay_lab/backtest/data.py:205-215` anchors on `market_schedule.fetch_start(day)`. Study tools add a third (`replay_lab/tools/user_conditions_study.py:280 resample15`) | **Duplicate.** The live one breaks the time-aware rule (CLAUDE.md: never a hard-coded time) |
| Indicators actually used | Staged: previous-day high/low, 15-minute hold, VWAP side (`staged.require_vwap_side`), daily ATR, BS implied vol (`staged.py:568-584`). Intraday: 5-minute extreme + 3x slot volume (`options.min_bar_volume_ratio`). Equity: RSI, 20-session breakout, EMA touch (`ideas.yaml:48-57`). Gate regime: S1_TSMOM daily trend, VIX. **Supertrend is not used by any idea family** (no hit in `orchestrator/ideas`) | n/a |
| Strategy conditions | `orchestrator/ideas/staged.py` (find_watch :332, plan_idea :416, choose_staged_contract :277), intraday families in `options.py`, equity `entries.py`/`simulate.py` | One engine module per family, shared by live and replay (good) |
| Strike choice (T-2013) | `staged.py:262-300` + `ideas.yaml:228-233` (OI >= 500 lots, spread <= 1.5 %, premium >= 100 ticks, at most 3 strikes). **Live only**: replay and backtest pass `liquidity=None` (`staged.py:704`) | live and backtest pick different contracts |
| Direction / side cap (T-2014) | `direction_arbiter.py:92-120` side_cap 3 ON; `intraday_regime.hold_against: true` (`ideas.yaml:212`). `direction_arbiter.rule: "off"` (`ideas.yaml:203`) | routing only: no gate cell sees them |
| Backtest gate | `orchestrator/ideas/backtest_gate.py`. Mode `enforce_negative` (`config/risk.yaml:157`), `allow_override: true` (`risk.yaml:159`). PEER interval fix T-2010 (`backtest_gate.py:288-292`, hold on expectancy OR ci_high OR stressed, `:823-850, :937-943`). Pre-entry notices gated (T-2011, `:585-595`) | single gate |
| Paper only (T-2018) | `orchestrator/ideas/paper_only.py` (env switch, default ON). Used in `alerts/facts.py:83-85`, `router.py:969,1134,1308,2309` | a stamp, not a status: see 5a |
| Risk / approvability | `router.py:1298-1398 approval_decision` (single), used by approve `:1935-1990` and adopt `:2422` | single, but its whole body sits under `if pay.get("idea_id")` (`:1306`) |
| Alert writer | `orchestrator/alerts/service.py:90,154`: the only INSERT into alerts / alert_events | **Single writer** |
| Alert-worthiness | `alerts/facts.py:67-104 from_inbox` (server) **and** `web/lib/desk-logic/alerts-fx.js:332-347 newIdeaIds` / `:351 approachingIds`, used in `web/components/alerts-global/useGlobalAlerts.js:110-127` (browser chime) | **Duplicate decider.** The browser one has no paper-only check |
| Refire / dedupe | `alerts/model.py:138-158 decide`: one key (kind, subject), cooldown per kind, critical always refires, DISMISSED quiet until a new event (T-2037), close of a position resolves its alerts (`service.py:202,237-258,697`) | single |
| Delivery | event-stream hint after COMMIT, 15 s poll fallback, 120 s safety poll (timeliness review) | single |
| Personal stop | `trade_tracker/personal_trades.py:916-933 stop_in_force` (owner plan > broker GTT > MIA rule), used at `:2136,:2359` | single (T-2003 DONE) |
| Leg anchor | `personal_trades.py:469-530 set_leg_anchor`; a wrong-side stop is never stored (`:1320`) (T-2031 IN REVIEW; old rows still hold wrong anchors, trades deep scan) | single |
| Near-expiry levels | `orchestrator/ideas/levels.py:171-215`: inside the 3-session floor, same-day premium levels (`options.min_risk_pct 17.5`, `targets_r [1.0,1.5,2.33]`) | single, UNCALIBRATED |

Other duplicated clocks: `orchestrator/instruments.py:214 KITE_FACTS_READY = dtime(8, 35)` duplicates
`market_schedule.INSTRUMENT_LIST_READY` (data deep scan). Eligibility is spread over seven deciders: backtest gate, risk
gate, option liquidity, paper-only, intraday-regime hold, side cap and the T-2013 strike filter. Approvability has ONE
function (`approval_decision`). Alert-worthiness has two (server facts + browser chime). Lane placement is decided in a third
place (`ideas/monitor.py:1800-1850`).

## 2. Late, duplicate and stale signals: causes (verified)

| Cause | Evidence | Code |
|---|---|---|
| L1 One Kite-history queue at 2 req/s shared by the fast (1m) and slow (5m) passes; the fast pass holds it | staged 17-72 s, intraday 5m exits 84-150 s (timeliness C1/C2) | `service.py:288`, `:1824 with self.limiter.hold()`, `ideas.yaml:346` |
| L2 5-minute close rule: a stop crossed at :20:30 is decided at :25 | by design, up to +5 min | intraday family |
| L3 Entry link only on the 30 s early-exit worker | ENTRY_DETECTED 17-32 s vs PERSONAL_OPENED 3 s | `ideas/monitor.py` link pass, `early_exit.yaml worker_interval_seconds: 30` |
| L4 Quote screen misses near-level symbols until a 15-minute cold refresh | LICI 950 s, SUZLON 319 s (Desk only) | `pacing.py hot_atr 0.25, cold_refresh_s 900` |
| L5 Mid-session restarts: warm start inside the first pass; the engine spool replays on the event loop (8-27 s) | 9 decisions restarts on 26 Oct; SHREEJISPG 336 s | T-2067 TODO; process (hotfixes inside the freeze) |
| L6 One Kite 403 is treated as "session expired", and the whole quote batch is dropped for 30 s | 17 batch failures | T-2064 IN REVIEW (market-data), T-2062 TODO (decisions) |
| S1 **No staleness fail-close at the alert service.** `data_age_s` is recorded, never used to stop a late fire | 23 Oct intraday exits saved 2.8 days late on 26 Oct 09:16 (not alerted that day only because they were HELD) | `alerts/model.py:138-158` (no age rule); T-2007 TODO |
| S2 Entered ideas still ACTIVE after the close (carried into the next morning's catch-up) | 25 + 1 ideas ACTIVE at 16:52 | T-1962 RECURRING TODO |
| D1 IDEA + ACTIVATED are two entry rows of one idea | handled by `one_card_per_idea` (`monitor.py:1848`) and the `already_approved` mark (`:1805-1814`) | ok |
| D2 Same (kind, subject) refire | cooldown + T-2037 dismiss/quiet; 26 Oct: 6 refires, 39 suppressed, 0 stuck | ok |
| D3 Liquidity flood | T-2002 DONE (one alert per leg) | ok |
| D4 Ideas on 40 names = one market bet, flipping side | side cap 3 (T-2014) | routing only, not replayed |

## 3. Expiry, targets and stops

- **Staged option levels** (`staged.py:568-584`, `ideas.yaml:164-166`): T1/T2/T3 = premium at spot +0.28/0.52/0.76 daily
  ATR, stop = premium at spot -0.44 ATR, then `min(stop_raw, entry*(1-12 %))`. This is a **minimum-risk floor**, not a cap
  (the logic review calls it a cap): the stop is never nearer than 12 % of the premium. The result is T1 ≈ 0.64-0.7 R in
  premium. R-113: break-even needs about 59 % hits before costs (cash 64-66 %), and the measured rate is 54-62 %. This is
  arithmetic, not bad luck, and every R-113 filter left it unchanged.
- **Cash flash** (`ideas.yaml:58-63`): target 0.75 ATR, stop 1.5 ATR (R:R 0.5).
- **Intraday options** (`ideas.yaml:91-93`): stop floor 17.5 %, targets 1.0/1.5/2.33 R. The geometry is better, yet the family is
  still -449/-580 Rs/lot over 13.5k trades (the trigger itself has no edge).
- **Expiry**: stock and index contracts need at least 3 sessions to expiry (`staged.py:228-260`, `options.min_sessions_to_expiry: 3`).
  An expiry-week idea is not carried. Personal trades inside the floor get same-day premium levels (`levels.py:171-215`,
  T-2003). Because of the floor, R-111's V10 near-expiry stop never applied to ideas: the owner's near-expiry losses came
  from personal trades. The Tuesday weekly expiry and the SEBI 1-weekly-per-exchange rule were **not re-fetched** from a
  primary source in the 26 Oct reviews. Verify them before relying on them (D-004).
- **Personal trades** get the same staged geometry as their "MIA rule" reference stop and targets when outside the expiry
  floor (`levels.py:216-230`). The owner's own reference levels therefore carry the negative 0.64 R shape. `stop_in_force`
  correctly puts the owner's plan and GTT stops first.

## 4. Live / replay equivalence

What is shared (good): the backtest engine runs the live `simulate_staged` / `simulate_equity` and `config/ideas.yaml`
(R-113 checks: the engine's own costs reproduced within Rs 2 on 289 of 293 trades).

What differs, so that the gate certifies a different trade from the one alerted:
1. **Exit policy**: the gate labels T1-or-stop over 2 sessions (`config/validation.yaml:46,49`). Live uses a trailing stop
   (lock 0.75 R), T2/T3 and an intraday close at 15:15. On MODELLED, T-1590 found the two policies differ in sign.
2. **Contract**: live picks the strike with T-2013 liquidity (`staged.py:704`); replay and backtest use the plain strike rule.
3. **Routing filters** (side cap, intraday-regime hold, paper-only) are not in any backtest cell.
4. **Bars**: live underlying bars are built from ticks (`compose.yaml:314 engine`), while history is Kite historical candles. The
   volume-based triggers (3x slot volume) can differ: auction ticks are counted as volume glitches (T-2068), and 636 PDC
   mismatch lines were logged on 26 Oct (T-1993).
5. **Resample anchor**: the hard-coded 09:15 (`bar_source.py:120`) vs `market_schedule.fetch_start` (`data.py:213`). They agree today; they
   will diverge on a special session (Muhurat, a shortened session).
6. **Costs**: the gate uses a 0.5 % slippage fallback, while the measured stock-option half-spread is 0.8-1.5 % per side (R-111,
   R-113). Gate figures are therefore **optimistic** for stock options.
7. **Version blindness**: after an in-session deploy, 37 % of entry checks had no figure (T-1358); in `enforce_negative`
   an entry with no figure is released, not held.

## 5. Is every unproven family non-actionable? (answer: not fully)

`config/strategies.yaml`: every idea family the live engine produces is UNPROVEN (`:114-178`). No family is certified.

| Path | What happens | Actionable? | Evidence |
|---|---|---|---|
| Option idea alert fact (server) | `paper_only.applies` returns None from `from_inbox` (`facts.py:83-85`) | no alert, as intended | |
| Option idea approve / adopt | `approval_decision` adds `paper_only.REASON` to `never`, so the request gets a 409 (`router.py:1306-1310, 1989, 2424`) | not approvable, as intended | |
| **5a Browser "New idea" chime** | `useGlobalAlerts.js:110-127` chimes on `monitor.queue.items` via `newIdeaIds` (`alerts-fx.js:333-347`): status PENDING_APPROVAL, category `*_IDEA`, not risk BLOCK. Paper-only only **stamps** the row (`paper_only.py:45-49`) and never changes its status or lane (`monitor.py:1828-1831` puts every non-BLOCK pending row in `items`). No paper-only check in alerts-fx.js; the only web use is the row label `desk-rows.js:297-301`; no chime test exists (`web/tests/t2018-desk-paper-only.test.js` has none) | **A paper-only option idea can still chime "New idea"** (index ideas always sound, `alerts-fx.js` rankOf). Held ideas do not chime (HELD_BACKTEST is its own lane) | code-level; **to verify live** |
| 5a' APPROACHING chime | `approachingIds` (`alerts-fx.js:351-358`) counts any APPROACHING whose status is not LAPSED/EXPIRED/...; it does not exclude HELD_BACKTEST or paper-only | the same gap, if the caller passes notices | caller not traced to the end: verify |
| **5b Cash (EQUITY) ideas, UNPROVEN** | `enforce_negative` holds only on a negative figure (`backtest_gate.py:937-943`). The EQUITY layer cache has about 7 sessions (R-113 s.1), so its cells often carry no figure, and the idea then routes UNCHANGED to PENDING_APPROVAL with an alert. Paper-only does not cover stocks | **Yes**: 26 Oct: GRWRHITECH and SGMART PULLBACK NEW_IDEA alerts fired (timeliness rows 11, 82). R-113 SC0/SC2 is negative on 10 years and on the holdout | |
| 5c UNPROVEN with no figure in general | NO_CACHE, CONFIG_VERSION_MISMATCH without an older figure, EVALUATION_ERROR and UNPROVEN_FAMILY without a cell are all released in `enforce_negative` (`backtest_gate.py:966-970` "keeps the shadow routing"; `risk.yaml:142-147`) | yes (options are caught by paper-only; stocks are not) | fails OPEN, against "gates fail CLOSED" |
| **5d NIFTY 09:30 INDEX_PLAN** | `index_plan_policy` is None in `enforce_negative` (`backtest_gate.py:984-997`), so the plan is accepted with the default status PENDING_APPROVAL (`service.py:1926-1931`, `inbox.py:175-177`). It carries index option levels. `approval_decision` checks nothing when there is no idea_id (`router.py:1306`), so the state is OK. It raises no alert (`facts.py:79`) | **possibly approvable** (family INDEX_LEVELS, UNPROVEN, never backtested) | verify on the Desk: is an approve button shown for INDEX_PLAN? |
| Held option idea with allow_override | the HELD_BACKTEST path is approvable with a 10-character reason (`router.py:1954-1967`, `risk.yaml:159`), but paper-only refuses it first | blocked while paper-only is ON | if `OPTION_PAPER_ONLY` is ever set false, held option ideas become approvable again with a reason |
| Paper-only switch scope | env var on decisions only, default ON (`paper_only.py:21-23`), deliberately not in shared config | single point of failure: a false word in compose re-enables option alerts | |

## 6. Recommendations, in the four required groups (no gate weakened, no strategy invented)

### 1. Infrastructure latency
1. Prove and switch `option_bars_source: stream` (T-1552) so option premium bars come from the leased engine bars.
   Expected: staged 17-72 s down to about 5-10 s, intraday exits 85 s down to about 10 s. Prerequisite: the 330 s lease (T-1967).
2. Until then, in the slow pass simulate ACTIVE intraday ideas first, and have the fast pass give up the limiter on a 5-minute close.
3. Run the entry link on the PERSONAL_OPENED event (L3: 17 s down to 3 s).
4. Chunk the engine spool replay off the event loop (T-2067). No decisions hotfix inside the freeze or within 3 minutes of a bar close.
5. Do not raise `IDEAS_KITE_HISTORY_RPS` above 2/s without the owner: the Kite limit is 3/s, shared by every caller of the one key.

### 2. Data correctness
1. One resampler. Delete `bar_source.resample`'s hard-coded 09:15 and anchor on `market_schedule` (one shared util for
   live and backtest). Delete `instruments.KITE_FACTS_READY`.
2. A staleness fail-close at the alert service: a fact whose `data_as_of` is older than a per-kind age (UNCALIBRATED)
   becomes a history row marked "late", never a sound or banner (T-2007). Also close carried ideas at the session close (T-1962).
3. Record the per-session tick-bar vs Kite-bar volume and OHLC difference (T-2068, T-1993) before a volume trigger is trusted live.
4. Replace the 0.5 % slippage fallback with the measured half-spread table in the gate (logic review #8). Gate figures then show the losses honestly.
5. One exit policy shared by live, gate and studies (logic review #5). Until then show the more pessimistic figure.

### 3. Strategy quality
1. Keep every family "measured, not recommended". No study qualified, and the holdouts used on 26 Oct are now partly spent.
2. The only lever left untested is the **payoff shape**: T1 at or beyond the risk, as a NEW pre-registered family on a fresh
   holdout once REAL has at least 200 trades / 40 sessions (`validation.yaml` minima). R-111's 1.0-1.5 R test covered 2026 only.
3. Treat stock (cash) ideas like options: route UNPROVEN cash families with no or negative figures to paper-only or held
   (owner decision; it closes 5b). Cash expectancy is negative on 10 years and on the holdout.
4. Make `enforce_negative` fail closed for UNPROVEN families with no figure. Owner decision: today that case is released
   (5c), which contradicts the "gates fail CLOSED" rule. Never lower `strike_liquidity` or option_quality to raise volume.
5. Put the live strike-liquidity rule and the side cap into the replay where data allows (point-in-time quotes from the
   recorded tape since mid-Oct), so the gate measures what is shown.

### 4. Notification and Desk UX
1. **Make paper-only a status or lane, not a stamp.** Put paper-only rows outside `queue.items` (or check `paper_only` in
   `newIdeaIds` / `approachingIds`), with a Vitest/Playwright test that a paper-only row never chimes (5a). Better: let the
   browser chime only from alert-service facts, so one decider exists.
2. INDEX_PLAN: INFO_ONLY in every holding mode, or an explicit refusal in `approval_decision` for rows without an idea_id (5d).
3. Build the R-113 "Few but solid" section. Until a setup record exists, it shows "No setup qualifies today" instead of held cards with levels.
4. Held or paper rows: no entry/stop/target levels presented as a trade (logic review #1). A quiet "measured, not
   recommended" log row with its figures.
5. Personal-trade experience is already on time (0.7-3.6 s). Keep the one stop in force (T-2003) and finish T-2031: the old
   wrong anchors still in the store. Add the "bought below the trigger / late entry" advisory (alert outcomes rule 4,
   advisory per D-006); 4 pre-trigger buys cost -3,064 Rs on 26 Oct.

## 7. Part 8: what will improve, and by which change

| Area | Improvement | Change |
|---|---|---|
| Timing | 85-150 s down to about 10 s (5m exits); 17-72 s down to about 5-10 s (staged) | stream option bars; slow-pass order; event-driven link |
| Reliability | no batch dropped on one 403; no 8-27 s stall on restart | T-2064 / T-2062; T-2067; no hotfix in the freeze |
| Duplicate suppression | already single: one writer, one key, cooldown, dismiss quiet-until-new, close resolves | add a stale-fact fail-close (T-2007) |
| Accuracy | gate figures describe the alerted trade | one exit policy, measured slippage, live strike rule in the replay |
| Risk checks | unproven-with-no-figure no longer releases; cash ideas no longer alert unproven | enforce_negative fail-closed for UNPROVEN; cash paper-only |
| Option-contract selection | OI >= 500, spread <= 1.5 %, at least 100 ticks before an idea exists (done, T-2013) | replay it; verify the premium floor on the nearest strikes |
| Actionable vs research-only | one state machine: ACTIONABLE only when the family is certified and owner-approved; everything else PAPER/HELD lane, never chimed, never approvable | paper-only as a lane; INDEX_PLAN info-only; browser chime from facts only |
| Personal trades | already 0.7-3.6 s; one stop; correct anchors | finish T-2031; pre-trigger / late-entry advisory |

## 8. To verify live (not proven by code reading alone)
- 5a: a paper-only option IDEA in PENDING_APPROVAL that is not BLOCKed chimes "New idea" in the browser.
- 5d: the Desk shows an approve button for the INDEX_PLAN row, and the approve POST returns 200 for it. Check on a read-only
  mock, never by approving live.
- 5b: today's cash NEW_IDEA verdicts carried no expectancy figure (`backtest_gate` verdict `routing: UNCHANGED`).
