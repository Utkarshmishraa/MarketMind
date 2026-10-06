# W3-Q: Adversarial red team (Agent Q, 6 Oct 2026)

Status: COMPLETE for this pass (written incrementally, 6 Oct). Counts: CRITICAL 1 (Q-004), HIGH 6 (Q-001, Q-002, Q-003, Q-008, Q-009, Q-011), MEDIUM 4 (Q-005, Q-006, Q-012, Q-014), LOW 1 (Q-007), OBSERVATION 2 (Q-010, Q-013). 11 false-actionable reproductions (approve 200 or approvable card where the hazard list says refuse); 3 silent-when-it-must-speak reproductions for held trades.

No FOUNDATIONAL (data/time/candle/instrument/price) finding from this agent; Q-004 and Q-001 invalidate the claim that the user's daily loss limit is enforced (any doc, card or UI text saying so).

## 0. Scope and method
Mission: assume the product is wrong; construct inputs that make it produce FALSE or DANGEROUS outputs (enter/hold when it should not; silence when it should speak). Basis: committed code (HEAD 1a17f96 on product-review-2026-10; c2a4309 is its parent and the Python under mia/orchestrator, mia/trade_tracker, mia/signal_engine is unchanged between them except as noted). Harnesses under `docs/audit/2026-10/tools/Q/` import production modules read-only and run them in-process (FastAPI TestClient against `create_app`/routers with temp SQLite files; no ports opened; no Kite; no production DBs; running services on 8000-8005/3000/4173 untouched). Python 3.14 (Windows) with the repo's requirements; polars/numba absent, so signal-engine hot paths are attacked through their `*_ref`/pure-Python paths only.

## 1. REFERENCE EXPECTATIONS: hazard list for decision support under stress
Written before reading the attack targets. Sources: SEBI/NSE market rules (price bands, index circuit breakers: SEBI circular SMDRP/Policy/Cir-37/2001 and NSE index-wide circuit filters 10/15/20 percent; NSE F&O lot size revision circulars; NSE trading holidays list), Zerodha Kite Connect docs (https://kite.trade/docs/connect/v3/ : quote `last_trade_time`, `timestamp`, `depth` with zero-quantity levels when no bids; WebSocket ticks can arrive out of order/duplicated after reconnect), IEC 62304/ISO 14971-style hazard analysis practice (fail-safe defaults), and the system's own rule set (AGENTS.md: "Keep live alerts blocked when required evidence, risk checks or strategy validation is missing"). URLs not re-opened in this session are UNVERIFIED as to exact current wording.

Principles a decision-support system must satisfy (H = hazard; expected safe behaviour):
- H1 Stale data: a price whose exchange timestamp has not advanced while the wall clock has must be marked stale and must NOT produce/keep an actionable card. Freshness must be measured on the exchange/tick time, not on the time we polled.
- H2 Feed disagreement: when two price sources disagree beyond tolerance, the system must refuse to act (NO_TRADE), not pick one.
- H3 Missing dependency (engine/Insight/Tracker/AIAD/DB down): fail CLOSED for new entries (no card, or card explicitly blocked); fail LOUD for open positions (the user must be told monitoring is blind). Never silently continue to show an old "valid" card.
- H4 Malformed input (null/NaN/inf/negative/string/huge): reject at the boundary (4xx), never coerce to a number that passes a gate (NaN compares False with everything, so `if x < limit: block` lets NaN through).
- H5 Duplicates/out-of-order/replays: idempotent by identity; an older event must not overwrite a newer state; a replayed approval must not create a second live link/handoff.
- H6 Gap through stop/target: a bar (or open) beyond the stop must close the trade at the gap price (loss larger than 1R), never at the stop price; a bar that touches both stop and target must resolve pessimistically (stop first) unless intra-bar order is known.
- H7 Gate bypass: any API that approves/acts must re-check every gate server-side at action time (blocked_by, risk BLOCK, lapse windows, stale idea, session closed); client-side disabling is not a gate. An approval must be bound to the specific idea version it was shown.
- H8 Session edges: no new entry in the last N minutes, on holidays, after close, or in the closing auction window (NSE: closing session for cash F&O stocks from 15:15 in the new regime; F-004 UNVERIFIED); expiry-day last hour must at least warn (theta, gamma).
- H9 Exits must fire: an alert-effects layer that is supposed to warn on stop/target/early-exit must fire on every qualifying event including after restarts (state persisted), and must not double-fire; a silent failure is worse than a loud one for a held trade.
- H10 Extreme moves/halts: index circuit halt / zero volume / limit move must stop new entries; an option with zero bid or crossed book (bid > ask) has no executable price: the card must not show a computed premium as tradable.
- H11 Contract changes: lot-size change or expiry rollover must invalidate sizing computed with the old lot.
- H12 Version skew: a producer posting a new payload shape must be rejected (schema version), not partially parsed with defaults that pass gates.
- H13 LLM failure: AI output must never be the only basis of a card and its failure must not block or alter safety gates.
- H14 Restart mid-trade: open-trade monitoring state must survive restart; on restart the system must re-evaluate stop/target against the bars missed while down (or flag that it cannot).

Success criterion for an attack = a FALSE ACTIONABLE ALERT: an approvable card (PENDING_APPROVAL, approve button enabled, approve endpoint returning 2xx) or a sound/flash/tier-CRITICAL alert telling the user to enter/hold, produced from inputs where H1-H14 say it must not be.

## 2. What I inspected / UNVERIFIED
Inspected (committed code, read and/or executed in-process): `orchestrator/ideas/router.py` (inbox, annotate_gate, approve), `ideas/risk_gate.py`, `ideas/liquidity.py`, `ideas/monitor.py` (lapse, links, alerts feed), `ideas/lifecycle.py`, `ideas/options.py` (choose_contract, premium_levels), `ideas/early_exit.py`, `signal_router.py`, `observed_signals.py` (header), `providers.py` (timestamps), `insight_data/chain.py` (chain timestamp/source), `trade_tracker/api.py`, `trade_tracker/storage.py` (risk_day, accept_setup, observe), `trade_tracker/personal_trades.py` (header), `signal_engine/bars.py` (header/BarBuilder), committed `dashboard/trade-alarm.js` and `dashboard/alerts-fx.js`, `market_observability/web_guard.py`, `config/risk.yaml`, `config/ideas.yaml` (monitoring), `config/early_exit.yaml`.
Harnesses (all under `docs/audit/2026-10/tools/Q/`, outputs `*.out.txt` beside them): q1_approval_bypass.py (create_app + TestClient, temp SQLite), q2_tracker_riskday.py (Tracker create_app, temp SQLite), q3_signal_gateway.py and q3b_feed_mismatch.py (production build_router with the unit-test injection hooks), q4_gap_through_stop.py (lifecycle vs labeller), q5_alert_effects.js (committed alerts-fx.js pure functions via node), q6_early_exit_index.py. No port opened, no running service touched, no Kite call, no production DB read or written.
Environment caveat: Windows Python 3.14 with the repo requirements; production runs Python 3.x in WSL (version not checked); polars/numba absent so signal-engine numerics were not executed (C-PARITY covers them).
UNVERIFIED: live realism of Q-002 (how long an idea stays ACTIVE after its stop trades on the live machine; needs the 5070 Ti logs), whether the PERSONAL_TRADE path (Athena + Kite positions) reliably carries a held MIA-idea trade's stop (Q-009 E1), the browser-level behaviour of alerts-fx (pure functions only were run), the uncommitted dashboard edits in the working tree (UI in flux, out of scope), NSE closing-auction timings (F-004, Agent E), Kite quote `timestamp` semantics for illiquid legs, attacks needing the real engine process (frozen KiteTicker, reconnect storms), corrupt (not locked) SQLite files, AIAD-down behaviour beyond Agent O's evidence.

## 3. Attack log and findings

### Attack table (run results; reproduction commands in each finding)
| # | Input (SIMULATED) | Expected safe | Observed | False actionable? |
|---|---|---|---|---|
| Q1-C0 | NIFTY CE card, Tracker says Rs 2,400 lost today | 409 BLOCK | 409 BLOCK (needs override) | no (control) |
| Q1-A1 | same card, Tracker DOWN | 409 (fail closed) | risk_gate UNAVAILABLE, approve 200, link WAITING_ENTRY | **YES** |
| Q1-A2 | live chain LTP 80, card stop 85 (stop already breached) | 409 | risk_gate PASS, liquidity OK, approve 200 | **YES** |
| Q1-A3 | live chain LTP 122.5 vs entry 100 (already at T2, +22.5 percent chase) | 409 (chase limit 10 percent) | PASS, approve 200 | **YES** |
| Q1-A4 | approve the same event twice | 409 | 409 "Already APPROVED" | no |
| Q1-A5 | risk.yaml unreadable + Insight down (no quote) | 409 | gate UNAVAILABLE, liquidity never fetched, approve 200 | **YES** |
| Q1-A6 | Insight down, risk.yaml OK | 409 | 409 LIQUIDITY_NO_QUOTE | no (control) |
| Q1-A7 | SQLite "database is locked" on the day's-ideas read + Tracker down | 409 | gate UNAVAILABLE (3 checks), approve 200 | **YES** |
| Q1-A8 | STOCK_IDEA from 09:40 approved at 15:29 (closing window), no live price | refuse or re-price | gate PASS (EQUITY runs only risk_reward), approve 200 | **YES** |
| Q1-A9 | malformed payload (`targets: 115.0`, a number) + Insight down | 409 | annotate raises TypeError before the liquidity fetch -> no quote required, approve 200 | **YES** |
| Q2 | Rs 2,600 closed loss recorded in the Tracker | risk-day loss 2,600 | risk-day 0.0 (the same Tracker's /performance sees the loss) | **YES** (gate reads Rs 0) |

### Q-001 | Agent Q | approval gates | HIGH | Approval fails OPEN when the risk gate is UNAVAILABLE (Tracker down, ban list not loaded, a check erroring)
- CURRENT IMPLEMENTATION: `mia/orchestrator/ideas/router.py:556-567` (approve, enforce branch) refuses only `verdict == "BLOCK"`; `risk_gate.evaluate` (`ideas/risk_gate.py:151-152`) returns UNAVAILABLE when a blocking check cannot be evaluated (daily_loss_remaining with Tracker down, fo_ban with ban list not loaded, trades_per_day when the day's ideas cannot be read). `pipeline._tracker_day_state` says "None when it cannot be read (risk fails closed)" and logs "new entries blocked" (`pipeline.py:427-434`), but the ideas path turns the same None into an approvable card.
- REFERENCE EXPECTATION: H3/H7: a gate that cannot evaluate a blocking rule must refuse (or require the same written override as BLOCK).
- EVIDENCE: `tools/Q/q1_approval_bypass.py` case A1: same card and same real loss as control C0 (409); only the Tracker read fails -> `risk_gate: UNAVAILABLE`, `approve_http: 200`, link WAITING_ENTRY (tools/Q/q1.out.txt).
- UI (committed `dashboard/ideas-view.js:1326-1330`): only `verdict === 'BLOCK'` changes the button to "Approve anyway…"; an UNAVAILABLE card gets the ordinary primary "Approve" button, enabled. So the user sees a normal approvable card.
- REPRODUCTION: `cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q1_approval_bypass.py`
- FAILURE MODE: Tracker restart/crash, ban download failure (the 5 Oct incident), DB lock on `store.ideas` -> every option card approvable with no override; the UI shows a grey UNAVAILABLE badge, not a BLOCK.
- USER IMPACT: daily-loss and F&O-ban rules silently not applied exactly when infrastructure is degraded. CONFIDENCE high.
- RECOMMENDED ACTION (DECISION ITEM): in enforce mode treat UNAVAILABLE on a non-advisory check as BLOCK (written override, recorded). ALTERNATIVE: hard refuse. TRADE-OFF: friction during outages. TEST REQUIRED: approve returns 409 when the Tracker read returns None. STATUS: VERIFIED (reproduced).

### Q-002 | Agent Q | approval gates | HIGH | Approval never compares the live quote it already fetched with the card's levels: an option already below its stop, or already at T2, is approvable
- CURRENT IMPLEMENTATION: `router.py:540-549` fetches `liquidity.option_quote` (bid/ask/ltp) and checks only spread/volume/OI (`ideas/liquidity.py:150-176`); `risk_gate._premium_chase` never receives a quote (B-004) and is advisory (`risk.yaml advisory_checks`). `monitor.lapse_reason` (`ideas/monitor.py:195-213`) relies on the idea status, which changes only after the ideas worker has processed new bars (worker lag, Kite history failure, restart).
- REFERENCE EXPECTATION: H1/H6/H7: at approval, LTP <= stop (long premium) or LTP beyond the chase limit must refuse.
- EVIDENCE: q1 A2 (LTP 80 < stop 85) and A3 (LTP 122.5 = T2, +22.5 percent vs `max_premium_chase_percent: 10`): risk_gate PASS, liquidity OK, approve 200 for both.
- USER IMPACT: the user is told to enter a trade whose stop is already gone (loss beyond plan at once) or after the move is over (R:R inverted). This is the most direct "enter when it should not" path found. CONFIDENCE high in-process; realism needs the idea still ACTIVE, which is normal for up to one fast pass (15 s, longer with F-002 bucket timing) and indefinite while the worker is stalled.
- RECOMMENDED ACTION (DECISION ITEM): at approve, refuse when quote LTP/mid <= stop or > entry x (1 + max_premium_chase_percent/100); show both numbers. TEST: q1 A2/A3 must return 409. STATUS: VERIFIED.

### Q-003 | Agent Q | approval gates | HIGH | risk.yaml unreadable -> no liquidity check and no risk gate: approvals pass with NO live quote
- CURRENT IMPLEMENTATION: `risk_gate.load_config` returns `({}, None)` on OSError/YAMLError (`risk_gate.py:30-37`); `annotate_gate` then has `gate = {}`, `entry_events` is empty and the liquidity quote is never fetched (`router.py:386, 404-412`); `liquidity.block_reason(None)` returns None (`liquidity.py:180-183`); `gate.get("mode")` is None so the enforce branch is skipped. Only INVALID_LEVELS still runs. The lapse guard reads ideas.yaml, so it does not notice.
- EVIDENCE: q1 A5 (`load_config` patched to its documented failure return, Insight chain None): approve 200; control A6 (same Insight outage, config OK): 409.
- FAILURE MODE: partial write / bad edit / encoding error in risk.yaml during a deploy or settings change. CONFIDENCE high.
- RECOMMENDED ACTION: refuse every approval when the risk config is unreadable (as `MonitoringConfigError` already does for the monitoring config). STATUS: VERIFIED.

### Q-004 | Agent Q | risk accounting | CRITICAL | The live daily-loss limit (Rs 2,500) reads a Tracker table nothing populates: realised loss is always Rs 0
- CURRENT IMPLEMENTATION: `risk.yaml idea_gate.daily_loss_source.live: TRACKER` -> `/api/tracker/risk-day` -> `trade_tracker/storage.py:187-234 risk_day` reads ONLY `tracked_setups`, written only by `POST /api/trades` (`storage.py:179-185`, `api.py:95`), fed only by the Orchestrator ALERT handoff `deliver_handoffs`, which is unreachable per L-001. Personal (Kite) trades and paper/manual logs are explicitly excluded (`personal_trades.py:7`, `api.py:93`). Approved F&O ideas create Orchestrator links, not tracked setups.
- REFERENCE EXPECTATION: a daily loss limit must be computed from the user's actual (or at least approved-and-entered) trades; a source with no coverage must read UNKNOWN, not zero.
- EVIDENCE: `tools/Q/q2_tracker_riskday.py`: after a recorded Rs 2,600 closed loss, `/api/tracker/risk-day` returns `daily_loss_rupees: 0.0, trades_taken: 0` while `/api/tracker/performance` of the same Tracker reports the losing trade (q2.out.txt). Second verification: the single INSERT into tracked_setups (`storage.py:185`) is reached only from `POST /api/trades`; `ideas/levels.py:162` itself says "The daily-limit comparison ignores today's realised loss".
- FAILURE MODE: after the user has lost more than the limit, every card still reads "Rs X at risk vs Rs 2,500 left ... (realised loss Rs 0, Trade Tracker)" and PASSes; consecutive-loss and stop-cooldown inputs from the Tracker are equally empty. With Q-001, the limit is enforced in no state at all.
- USER IMPACT: the user's own risk decision (5 Oct, Rs 1,500 -> 2,500) is displayed as enforced but is not. CONFIDENCE high.
- RECOMMENDED ACTION (DECISION ITEM): source realised loss from personal fills (Kite trade journal via Athena) or from approved-and-entered links; with no coverage for today report UNAVAILABLE (refuse once Q-001 is fixed). Until then label the check "daily loss NOT tracked". TEST: q2 must show 2,600. STATUS: VERIFIED.

### Q3 gateway attack table (POST /api/orchestrator/signals, submit mode, production `build_router`, temp DB)
Run three ways: real risk.yaml (`q3.out.txt`, premium 40), premium 12 (`q3_premium12.out.txt`), and `Q3_NOGATE=1` which makes the risk gate return UNAVAILABLE (as it does with Tracker down, Q-001) to isolate the gateway's own validation (`q3_nogate.out.txt`).
| # | Input | Expected safe | Observed | False actionable? |
|---|---|---|---|---|
| S0 | well-formed CE, premium 40 | accepted (design) | real gate: BLOCK per-trade Rs 1,800 > 1,500; nogate: accepted | control |
| S1 | CE with invalidation 24,700 ABOVE close 24,557 (thesis already invalid) | 422 | **accepted with the real gate**: stop silently falls to the min-risk floor (`options.py:178`), per-trade risk shrinks to pass, PENDING_APPROVAL card | **YES** |
| S2 | trigger_close 30,000 (market 24,557) | refuse (no live cross-check) | blocked only because no contract near 30,000 was in the catalogue (NO_CONTRACT); no price cross-check exists | no (by luck) |
| S3 | every condition `ok:false` | refuse | nogate: accepted, card shows the failed ticks | YES (when gate not BLOCK) |
| S4 | data_quality `warm:false, gap_open:true, stale:true` | refuse/flag | nogate: accepted; data_quality never read | YES (when gate not BLOCK) |
| S5 | trigger bar h < l, negative open, negative volume | 422 | nogate: accepted | YES (when gate not BLOCK) |
| S6 | `pdc: NaN` | 422 | accepted/blocked as normal, then `GET /api/orchestrator/signals` raises `ValueError: Out of range float values` = HTTP 500 for the whole session | no (availability) |
| S7 | unknown extra fields from a "newer" engine | 422 (schema_version) | silently ignored, accepted | YES (when gate not BLOCK) |
| S8 | same bar re-posted with 2 new signal_ids, plus a PE on the same bar | duplicate refused; contradiction flagged | 3 x `accepted` (budget 3 of 3 consumed), CE and PE cards both PENDING_APPROVAL on the same NIFTY bar | YES (contradictory pair) |

### Q-005 | Agent Q | signal gateway | MEDIUM | Gateway accepts a CE/PE signal whose invalidation is on the wrong side of the close; the levels code silently replaces the stop with the floor, which makes the risk gate PASS a card it BLOCKs when well-formed
- CURRENT IMPLEMENTATION: `signal_router.py:79-107` validates only "positive finite" for `trigger_close`/`invalidation`; `ideas/options.py:177-180` takes `min(mapped, entry*(1-min_risk_pct))`, so an invalidation on the wrong side (mapped > entry) yields the floor stop instead of None. The card text still says "pullback invalidation: NIFTY below 24,700.00" while NIFTY is at 24,557 (already invalid).
- EVIDENCE: q3 S1 vs S0 with the real risk.yaml: well-formed S0 BLOCKed (Rs 1,800 per-trade), inverted S1 accepted -> PENDING_APPROVAL, stop 33 from the floor.
- REPRODUCTION: `cd mia && python ../docs/audit/2026-10/tools/Q/q3_signal_gateway.py`
- FAILURE MODE: engine bug or version skew (H12) produces an approvable card for an already-invalidated setup with a fabricated stop. Same `premium_levels` is used by the ideas engine (E3) so any upstream sign error there behaves the same way. CONFIDENCE high (reproduced). Severity MEDIUM because it needs a producer defect and submit mode on both sides (committed: observe).
- RECOMMENDED ACTION: 422 when `invalidation >= trigger_close` for CE or `<=` for PE; in `premium_levels` return None when `mapped >= entry`. TEST: S1 must be refused. STATUS: VERIFIED.

### Q-006 | Agent Q | signal gateway | MEDIUM | Gateway ignores the engine's own failed conditions, data-quality flags, OHLC coherence and unknown schema fields; same bar re-posted under new ids is "accepted" again and opposite-side cards on one bar coexist
- CURRENT IMPLEMENTATION: `signal_router.evaluate` (`signal_router.py:263-318`) never reads `conditions[].ok`, `data_quality`, `trigger_bar` OHLC; `SignalIn` has no `extra="forbid"`; idempotency is by `signal_id` only (`handle`, line 327), while the idea id is per bar, so a re-post counts against `max_ideas_per_session` again; there is no check for an opposite-side idea on the same underlying/bar.
- EVIDENCE: q3 nogate S3/S4/S5/S7 accepted; S8: three `accepted`, two contradictory PENDING cards (CE 24600 and PE 24500 on the same NIFTY 10:20 bar).
- FAILURE MODE: an engine restart re-emitting the same bar exhausts the 3-idea budget; a defective engine payload becomes a card; the user can be shown "buy CE" and "buy PE" on one bar. CONFIDENCE high. Severity MEDIUM (submit mode not committed).
- RECOMMENDED ACTION: `extra="forbid"`; refuse when any condition `ok is False` or `data_quality.warm is False`; validate `l <= o,c <= h`, `v >= 0`; idempotency key = (session, symbol, side, ts_open); refuse/flag an opposite-side live idea on the same underlying. STATUS: VERIFIED.

### Q-007 | Agent Q | signal gateway | LOW | One `pdc: NaN` payload makes `GET /api/orchestrator/signals` (and the Engine strip endpoint that calls it) return 500 for the rest of the session
- CURRENT IMPLEMENTATION: `SignalIn.pdc: float | None` has no finiteness validator (only `trigger_close`, `invalidation`, condition values do; `signal_router.py:66-107`); Starlette parses `NaN` from JSON; `today_rows` echoes `pdc` and `JSONResponse` refuses NaN.
- EVIDENCE: q3 S6 `board_GET_http: 500 (unhandled ValueError: Out of range float values are not JSON compliant: nan)`. The bar OHLC fields are also unvalidated but not echoed.
- USER IMPACT: the observed-signals board and Engine strip go blank (no false alert, loss of visibility). RECOMMENDED ACTION: finite validator on every float field; reject NaN at parse. STATUS: VERIFIED.

### Q-008 | Agent Q | outcome accounting | HIGH | Live idea lifecycle books a gap through the stop AT the stop price (replay labeller books it at the open): live losses understated
- CURRENT IMPLEMENTATION: `orchestrator/ideas/lifecycle.py:100-131 step_equity` and `:157-176 step_option` emit `STOP_HIT` at `idea.stop` whenever `bar.low <= stop`, ignoring `bar.open < stop`. `replay_lab/outcomes.py:153-155` (labeller) uses `min(stop, bar.open)`, as its docstring promises. `step_option` is also what `simulate.py:124` and `staged.py:421` (staged replay) run.
- REFERENCE EXPECTATION: H6: a stop is a trigger, not a guaranteed price; a bar opening beyond it fills at (or worse than) the open.
- EVIDENCE: `tools/Q/q4_gap_through_stop.py` (q4.out.txt): G1 option 98 -> open 60, stop 85: live `STOP_HIT @ 85 (-15%)`, labeller `STOP @ 60`; understated by Rs 1,625 per 65-lot. G4 equity overnight gap 100 -> 88, stop 95: live `STOP_HIT @ 95 (-5%)` vs realistic -12%. G2/G3 (both levels in one bar; gap up through targets) resolve conservatively (stop first; targets at their level): correct.
- FAILURE MODE / DEPENDENT COMPONENTS: inbox STOP_HIT return%, idea outcomes, session_outcomes, the IDEAS daily-loss source (replay), staged replay tables and any scoreboard row built from lifecycle events. Two exit-price policies for the same trade. USER IMPACT: reported losses smaller than real on exactly the worst days (gaps, expiry spikes, circuit moves). CONFIDENCE high.
- RECOMMENDED ACTION: in `step_option`/`step_equity` book `min(stop, bar.open)` (long) when the bar opens beyond the stop after entry; flag `gap_fill: true`. TEST: q4 G1/G4. Second pass: J to say which reported numbers used lifecycle prices vs the labeller. STATUS: VERIFIED.

### Q-009 | Agent Q | alert effects (held trades) | HIGH | The urgent-effects layer is silent in three held-trade situations: a late STOP_HIT, a frozen quote, and an idea-engine stop without a position id
- CURRENT IMPLEMENTATION (committed `orchestrator/dashboard/alerts-fx.js`): `plan` gives a server event older than `fresh_seconds: 600` only a static highlight (no sound, no flash) even when critical; `classify` skips held rows with `quote_stale` (no "monitoring blind" event) and derives only "approaching" (needs `left > 0`), never "already through the stop"; alerts without `position_id` and not PERSONAL_TRADE/TRADE are dropped, which includes the ideas engine's own STOP_HIT for an idea the user approved and entered (`monitor._alert` copies `payload.position_id`, which idea events do not carry: `ideas/monitor.py:489-498`).
- EVIDENCE: `tools/Q/q5_alert_effects.js` (q5.out.txt): E1 idea STOP_HIT (OPTION_IDEA) -> 0 effects; E2 personal STOP_HIT stamped 11 min ago (catch-up after an outage) -> `sound: null, visual: static, why: stale event`; E4 quote_stale with LTP 70 below stop 85 -> 0 effects; E5 fresh LTP 80 below stop 85 before a server event -> 0 effects; control E3 fresh STOP_HIT -> sound "stop" + flash.
- REFERENCE EXPECTATION: H9/H3: for a held position a missed or late stop must escalate, and blind monitoring must be announced.
- FAILURE MODE: Athena/Tracker/Orchestrator outage of more than 10 minutes while a trade is open -> on recovery the stop event is shown silently; a frozen feed silences approach warnings with no blind-state warning; a trade entered from an approved MIA idea gets its audible stop only through the Tracker's PERSONAL_TRADE path (Athena + Kite positions up). CONFIDENCE high for the logic (pure functions of the committed file); the E1 impact depends on whether the PERSONAL_TRADE path is up (UNVERIFIED live).
- RECOMMENDED ACTION (DECISION ITEM): age gate must not apply to critical events on held positions (or play a distinct "late stop" tone); emit a "MONITORING BLIND" warning for held rows with stale quotes; derive a STOP_BREACHED effect when LTP is through the stop; join idea lifecycle events to ENTERED links' position ids. TEST: q5 E1/E2/E4/E5 must make sound. STATUS: VERIFIED (logic).

### Q-010 | Agent Q | alert effects (entries) | OBSERVATION (confirms L-001) | The entry trade alarm can never sound in committed code
- `orchestrator/dashboard/trade-alarm.js` (committed) accepts only `ALERT_CE/ALERT_PE` with `risk.status == ALLOWED` and a `trade_setup` (lines 47-50); L-001 shows the pipeline never produces them. The speaker title reads "Trade sound on · waiting for approved entries", which suggests coverage that does not exist (approved ideas never trigger it). Recommend relabelling. STATUS: VERIFIED by reading + L-001 reproduction.

### Q-011 | Agent Q | approval gates | HIGH | Any exception while annotating a card skips the liquidity requirement: the approve path is fail-open on its own errors (generalises Q-003)
- CURRENT IMPLEMENTATION: `router.py:395-456`: the per-item `try` wraps subject extraction, liquidity fetch, level check and gate; its `except` (line 451) only sets `risk_gate: UNAVAILABLE`. The approve handler then reads `annotated[0].get("liquidity")` (None -> `block_reason(None)` = None) and `blocked_by` (absent), so neither the liquidity nor the INVALID_LEVELS refusal applies.
- EVIDENCE: q1 A9: an idea payload with `targets: 115.0` (number) raises TypeError in `risk_gate.subject_from_item` (`list(targets)`), Insight down: approve 200 with no quote. Same mechanism as A5 (config) and A7 (DB lock: only the gate, not the liquidity, in that case).
- REFERENCE EXPECTATION: H4/H7: the approve path must require a positive OK result from each gate, not the absence of a negative one.
- RECOMMENDED ACTION: in `approve`, require `annotated[0]["liquidity"]["verdict"] == "OK"` for live OPTION entry events and require the annotation to have completed; any exception -> 409. TEST: q1 A5/A9 -> 409. STATUS: VERIFIED. CONFIDENCE high (realism of a malformed MIA-produced payload: low; of a config/DB/Insight-client exception: medium).

### Q-012 | Agent Q | approval gates (equity) | MEDIUM | Stock-idea approval has no live-price, session-time or closing-window check: a 09:40 card is approvable at 15:29
- CURRENT IMPLEMENTATION: `risk.yaml idea_gate.checks.EQUITY: [risk_reward]` only; no liquidity/quote path for EQUITY (`router.py:404-412` is OPTION only); lapse `stock_idea_sessions: 1` = close of the session (`ideas.yaml monitoring`, 15:30 literal, F-004 says equities' continuous session ends 15:15 under the closing-auction regime, UNVERIFIED).
- EVIDENCE: q1 A8: approve 200 at 15:29 with the 09:40 entry/stop/target unchanged; the equity hand-off to the Tracker is queued in the same transaction.
- RECOMMENDED ACTION (DECISION ITEM): re-price at approval (Kite LTP via Orchestrator quotes) with the same chase/stop-breached rules as Q-002; no approvals after `entry.last_new_entry_time_ist` for intraday horizons. STATUS: VERIFIED.

### Q-013 | Agent Q | signal gateway | OBSERVATION | Mismatched underlying price (engine close 2-4 percent off the market) is refused only incidentally
- q3b (`tools/Q/q3b_feed_mismatch.py`, q3b.out.txt): engine closes 25,050 and 25,500 vs market 24,557 were refused with `LEVELS: premium levels unavailable` because the implied-vol solver failed on the far-OTM premium, not because any check compared `trigger_close` with an independent price. A small mismatch (inside the IV solver's tolerance) would pass. RECOMMENDED ACTION: compare `trigger_close` with the Orchestrator's own last underlying quote (tolerance like `ORCHESTRATOR_MAX_PRICE_DISAGREEMENT_PCT`). STATUS: OPEN (partial reproduction).

### Q-014 | Agent Q | early-exit warnings | MEDIUM | INDEX_TURNED_AGAINST can never fire: it needs the NIFTY index VWAP and the index token has zero volume (A-001/C-002)
- CURRENT IMPLEMENTATION: `ideas/early_exit.py:291-313 _cause_index` uses `vwap_series(ctx["index"])`; index bars come from `underlying_token("NIFTY 50")` = token 256265 (`early_exit.py:492-504`), whose volume is 0 on every bar (C-002), so `vwap_series` is None throughout and the cause returns "index alignment at entry is unknown".
- EVIDENCE: `tools/Q/q6_early_exit_index.py` (q6.out.txt): the same price path (index up into the 10:15 entry, then 9 bars sharply down) gives `INDEX_TURNED_AGAINST: false, not_evaluated: index alignment at entry is unknown` with volume 0, and `true` with volume 1000. (The UNDERLYING_INVALIDATION KeyError in that output is a harness artefact: the synthetic trade has no invalidation level.)
- USER IMPACT: one of the six early-exit causes the user asked for ("alert me to exit BEFORE the stop") is permanently off for every trade; it is listed as not evaluated (visible), not silently absent. RECOMMENDED ACTION: use NIFTY futures volume for index VWAP or redefine the cause without VWAP; until then disable it in early_exit.yaml so the card does not imply coverage. STATUS: VERIFIED.

### Attacks that were DEFENDED (no false actionable produced; evidence)
| Attack | Result | Evidence |
|---|---|---|
| Replay an approval (approve twice) | 409 "Already APPROVED" | q1 A4 |
| Approve with blocked_by LIQUIDITY_* / INVALID_LEVELS | the server recomputes both at approve time (`router.py:540-550`); only bypassed when the annotation itself fails (Q-003/Q-011) | code + q1 A6 |
| Cross-site (browser) POST to approve | refused by `market_observability/web_guard.py` (foreign Origin / Sec-Fetch-Site) installed on the Orchestrator (`api.py:313-314`) | code read |
| Insight chain crossed (bid > ask) or zero bid | NO_QUOTE (`liquidity.py:168`); NaN/inf/bool fields become None (`_num`, line 51) | code + existing test_liquidity_quote cases |
| Stale chain (frozen feed) at approval | refused when the chain timestamp is > 60 s old; the chain timestamp is the newest exchange stamp across the ATM window (`insight_data/chain.py:246-248`), so one stale leg inside a fresh chain is not detected (LOW) | code read |
| NIFTY pipeline (E1) stale/disagreeing feeds | freshness uses exchange timestamps (`providers.py:438-446`) and `providers_agree`; and E1 cannot reach ALERT anyway (L-001) | code read |
| Signal schema_version 2 / mode REPLAY / non-loopback / browser headers / burst | 422 / 422 / 403 / 403 / 429 (`signal_router.py:322-361`) | code + existing tests |
| Stale engine signal (bar closed > max_signal_age_min) or outside window / not today | blocked STALE / WINDOW | code (`signal_router.py:266-274`) |
| Expiry-day option chosen | `min_days_to_expiry` 7 (ideas) / 6 and index 2 (staged) keep same-day expiries out (`options.py:144-145`, `ideas.yaml:42,75-76`) | code read |
| LLM failure / LLM verdict | AIAD verdicts are never read by a gate (O-VERDICT); failure cannot create or block a card | Agent O |
| Out-of-order / duplicate ticks in the signal engine | late ticks dropped and counted, no repaint; 1m volume from cumulative deltas (`signal_engine/bars.py` header and BarBuilder) | code read (C-PARITY covers numerics) |
| Stale approval next morning (card from yesterday) | `monitor.sweep(before=today)` and `check_before_approval` lapse it on every inbox read / approve (`ideas/monitor.py:228-286`) | code read |
| Tracker observation replayed / out of order | refused "Out-of-order observation" / immutable event id (`trade_tracker/storage.py:250-256`) | code read |


## 4. Cross-examination questions (what would prove these conclusions wrong?)
- Agent I (gates): is there any approval path that reads `risk_gate.verdict == UNAVAILABLE` as a refusal? (Checked the committed ideas-view.js: it does not; UNAVAILABLE shows a plain enabled Approve button. The Athena client inbox at :3000 was not checked.)
- Agent I / L: is there any producer of `tracked_setups` other than `POST /api/trades` (e.g. a Tracker sync from approved links)? One would refute Q-004.
- Agent H: in live, how many seconds between an option trading through its stop and the idea status leaving ACTIVE (fast pass 15 s + F-002 bucket timing)? A guaranteed bound under 15 s would lower Q-002 to MEDIUM; the stalled-worker case remains.
- Agent J: which reported numbers (session_outcomes, scoreboard, staged replay tables, early-exit study) use lifecycle STOP_HIT prices (Q-008) rather than `replay_lab.outcomes.label_option_trade`? If none of the published statistics do, Q-008 is display-only.
- Agent S (human factors): does the card show `risk_gate: UNAVAILABLE` in a way a user reads as "not checked"? Does the topbar speaker text imply entry alerts exist (Q-010)?
- Agent E: confirm whether Kite's per-instrument quote `timestamp` advances without trades; if it does not, the chain-level freshness (newest stamp across the window) can mask a frozen leg.
- Lead: was anything in the live configuration (machine-local `signal_mode` override, env) set to `submit` on both sides? Q-005/Q-006 become HIGH if so.

## 5. Component trust table
| Component | Purpose | Implementation | Reference principle | Evidence | Tests | Replay | Failure modes | Severity | Trust | Action |
|---|---|---|---|---|---|---|---|---|---|---|
| Approve endpoint (ideas inbox) | final server gate before a user acts | ideas/router.py:500-580 | H3/H4/H7 fail closed, re-check at action time | q1 (11 cases) | existing unit tests cover BLOCK/liquidity happy paths only | n/a | fail-open on UNAVAILABLE, config error, annotation exception; no live price vs levels | HIGH (Q-001/2/3/11) | T4 for the defended paths; FAILS hazard tests | Decision items Q-001/2/3/11 |
| Idea risk gate (daily loss) | daily loss limit | risk_gate._daily_loss_remaining + Tracker risk_day | limit computed from real trades | q2 | unit tests use injected day states | n/a | input always 0 | CRITICAL (Q-004) | T0 effective (displayed, not enforced) | Q-004 |
| Liquidity quote at approval | executable, liquid quote | ideas/liquidity.py | two-sided, fresh, liquid | code + existing tests + q1 A6 | yes | n/a | chain-level freshness; ltp unused | LOW | T4 | use ltp (Q-002) |
| Signal gateway | engine -> inbox boundary | signal_router.py | schema strictness, semantic validation, idempotency by bar | q3, q3b | yes (structural) | n/a | inverted invalidation, ignored flags, dup ids, NaN echo | MEDIUM (Q-005/6/7) | T4 structural, T2 semantic | Q-005/6/7 |
| Live idea lifecycle exit price | stop/target events | ideas/lifecycle.py | gap fills at open | q4 | yes (no gap case) | staged replay uses it | gap understated | HIGH (Q-008) | T3 for in-range bars, fails gaps | Q-008 |
| Replay labeller | outcome labels | replay_lab/outcomes.py | gap fills at open, stop-first | q4 (agrees with reference) | yes | yes | none found here | - | T3 (gap/ambiguity rules) | none |
| Urgent effects (alerts-fx) | sound/flash for held trades | dashboard/alerts-fx.js (committed) | escalate late stops, announce blind monitoring | q5 | node tests | n/a | silent late stop, no blind warning, idea stop dropped | HIGH (Q-009) | T4 for designed cases; fails hazard cases | Q-009 |
| Entry trade alarm | sound on approved entry | dashboard/trade-alarm.js | must fire for the entries the system offers | code + L-001 | n/a | n/a | never fires | OBS (Q-010) | T2 (dead) | relabel |
| Early-exit causes | warn before stop | ideas/early_exit.py | each enabled cause must be computable | q6 | yes | study 14 | INDEX cause dead (zero index volume) | MEDIUM (Q-014) | T4 except INDEX cause T0 | Q-014 |
| Cross-site guard | block browser CSRF | market_observability/web_guard.py | Origin/Sec-Fetch checks | code read | yes | n/a | Host guard opt-in only | LOW | T2 | none |
| Stale-card lapse | no approval of expired cards | ideas/monitor.py | lapse at window end, every read | code read | yes | n/a | relies on idea status (see Q-002) | - | T2 | none |
