# T-324 / T-325 / T-326 — Today's picks / breakout watch board (R-093, R-094)

User requirement (5 Oct 2026 night): "not 10 trades a day but at max 5 till we test our system... the 5 best of all the results... track the
stocks nearing breakout/breakdown with proper entry, exit and SL values like Liquide does." Industry-adopted methods only, nothing forced,
thresholds in `core/config/picks.yaml` (UNCALIBRATED defaults), decision support only (no order, no Telegram, nothing auto-approved).
R-094: every pick carries backtest evidence and its approval state.

## 1. Sources (no new level rules)
- Candidates: `latest_scan()` of the idea engine, `buy` / `sell` rows (the same source as `/ideas/top`, top `ranking.top_n` per side, so at
  most 12). Entry = the row's trigger, stop and target = `levels_if_triggered` unchanged (flash levels); T2/T3 are null (one target exists).
  Trigger kind: BREAKOUT family = 20D_HIGH / 20D_LOW, PULLBACK family = PDH / PDL.
- ATR is derived from the stored stop (`|entry-stop| / equity.flash.stop_atr`), the only ATR the scan row exposes.
- Live enrichment: engine `GET /scanner` over loopback (ltp, change %, time-of-day relative volume, tags, tick age, index context); rows missing
  from the scanner's top lists use `GET /indicators/{symbol}` (ltp, tags, last closed 5m close). Unreachable engine: daily-scan fields only,
  stated in `notes`, no lifecycle moves from live prices.
- Excluded: F&O ban list (setups with `fno` true), stale quotes (`STALE_QUOTE`, shown, never picked), setups already beyond the stop or already
  extended beyond `equity.max_gap_atr` (not chased), levels that fail the side check.

## 2. Selection rule (score 0..100 = sum weight x component; unknown component = 0, `score_parts` null)
| Component (default weight) | Value 0..1 | Rationale and source |
|---|---|---|
| momentum (25) | daily-scan score / 100 | Trend stack, RSI, 20-session relative strength, volume: the idea engine's existing ranking (`ideas/scan.py`). Overlaps proximity and volume partly (documented, accepted). Time-series momentum: Moskowitz, Ooi, Pedersen 2012. |
| proximity (20) | 1 - distance_atr / 1.0 | Closer to the level = earlier, tighter entry; live distance when a quote exists, else the scan's. Same ATR yardstick as `equity.approach_atr`. |
| rvol (20) | (rvol - 1) / (3 - 1) | "Stocks in play": opening-range breakouts concentrate their edge in names with unusually high relative volume (Zarattini, Barbon, Aziz 2024, "A Profitable Day Trading Strategy For The U.S. Equity Market", Swiss Finance Institute RP 24-98). UNVERIFIED: only the abstract and a listing were read, not the paper body; the 1-3x scaling is ours. |
| market (10) | 0.5 + 0.5 x side x NIFTY change % / 0.5 | The side agrees with the index trend vs PDC (the engine scanner `context`); 0.5 (neutral) when unknown, stated in `why`. |
| rr (15) | R:R to T1 / 3 | Reward:risk to T1 from the reused levels. Below `min_rr` (risk.yaml `entry.min_risk_reward`, 1.5) a setup is shown with `RR_BELOW_MIN` and never picked (`enforce_min_rr`; shipped as false on 6 Oct: shown and flagged, so the watch list is not empty). |
| liquidity (5) | 20-session mean turnover (Rs cr) / 50 | From stored daily bars (needs 20). The universe already filters >= Rs 5 cr. |
| compression (5) | (1 - mean range last 5 / mean range last 20) / 0.4 | Volatility contraction before a break (Crabel NR4/NR7; Bollinger BandWidth squeeze). From stored daily bars; null with fewer than 20. |

Known finding: the reused flash levels give reward:risk about 0.5 (target 0.75 ATR or 2.5%, stop 1.5 ATR), under the 1.5 minimum, so with the
default config most setups are listed under `more` with `RR_BELOW_MIN` and no pick forms. Reported, not tuned (`selection.enforce_min_rr: false`
would annotate instead of block; that is a user decision).

## 3. Cap and stability
`board.max_picks` slots; the rest in `more` (`more_max`). The board forms on the first evaluation of the session and re-ranks ONLY at
`rescore_times_ist` (late start: earlier times are marked done) and when a pick becomes INVALID / EXPIRED (that slot refills with the best
pickable challenger at once). At a re-rank a challenger replaces the weakest unfilled pick only if its score exceeds it by `replace_margin`
(points); picks blocked at that moment drop to `more`. Between times only scores and live fields update. TRIGGERED / ACTIVE / target / STOP
picks are locked in their slot all day. `max_triggered_per_day`: triggers beyond it become CAP_REACHED (tracked, outcome recorded, not
highlighted). All triggers (picks and `more`) count, in time order. risk.yaml `trading.max_trades_per_day` is 5 (user decision 5 Oct night).

## 4. Lifecycle (per row, from live prices; stale or missing quotes never move a state)
WATCHING -> NEAR (within `near_atr` ATR; leaves only beyond x`near_exit_factor`) -> TRIGGERED (price beyond entry +/- `equity.entry_buffer_pct`;
with `confirm_on_close` the last closed 5m bar from `/indicators` must also be beyond it) -> ACTIVE -> T1 / T2 / T3 (existing targets; the last
defined target ends the trade) or STOP (outcome R = side x (exit - triggered price) / |entry - stop|, exit = detected price). INVALID: stop side
breached before the trigger, or extended beyond the trigger. EXPIRED: past `last_entry` (risk.yaml) or session end. Triggered picks still open at
`session_end_ist` close as OPEN_AT_CLOSE (R marked). Every change is an event {time, symbol, event, price, detail}.
Storage: `picks_rows` (one JSON row per session/symbol/side), `picks_events` (append-only), `picks_sessions` (formation time, done re-ranks),
created with CREATE IF NOT EXISTS through the idea store's connect() (WAL, busy_timeout); nothing is deleted. Reset = new session date.
`idea_id` links the idea the existing pipeline created (same session, symbol, side, non-option); the board never creates one.

## 5. R-094 evidence fields (do not affect score or rank)
- `backtest`: {verdict, n, hit_rate, hit_rate_ci (Wilson 95%), mean_r_after_costs, window, source, status MISSING|SHADOW|OK}. Read from the existing
  precomputed stats (`replay_lab.backtest.lookup.backtest_for`, the cache the approval card shows). That cache covers option idea families only,
  so equity-only setups are MISSING by construction; hit_rate is the stored T1 rate; mean R after costs and a gate verdict are not stored there
  (null). SHADOW = evidence exists while `risk.yaml backtest_gate.mode` is not `enforce`. MISSING adds `NO_BACKTEST_EVIDENCE` to `blocked_by`
  (informational: still shown, still pickable).
- `ack`: {state NONE|ACKNOWLEDGED|APPROVED|REJECTED, at, by}, read-only from the linked idea's inbox rows (latest decided row). The inbox has no
  separate acknowledgement record, so ACKNOWLEDGED is not produced yet. Approval stays with the Orchestrator.

## 6. Contract: `GET /api/orchestrator/picks`
`{as_of, session_open, mode: "LIVE", rules{max_picks, max_triggered_per_day, rescore_times_ist, near_atr, min_rr, confirm_on_close},
counts{watching, near, triggered_today, cap, candidates}, engine: OK|UNREACHABLE|STALE, picks[], more[], events[<=50 newest first], notes[]}`.
Pick: `rank, slot, symbol, name, side, instrument_token, status, locked, score, score_parts{momentum, proximity, rvol, market, rr, liquidity,
compression}, trigger{kind, level}, levels{entry, stop, targets[3], rr_t1}, ltp, change_pct, distance_pct, distance_atr, rel_volume, tags,
added_at, triggered_at, triggered_price, outcome{result, r, exit_price, exit_at, targets_hit}, why[], blocked_by[], idea_id,
contract_to_watch, tick_age_s, backtest, ack`, plus `awaiting_confirmation`. Unknown numbers are null.

## 7. Open
All weights and thresholds are guesses until a multi-session record exists (`marketmind session report` has a Picks section). Candidates are
limited to the idea engine's top shortlist per side. Closed-bar confirmation uses the engine's 5m close, so a trigger can lag by up to 5 minutes.

## 8. Committee follow-up (6 Oct 2026, display only; R-083: nothing tightened or retuned)
- `score_is_partial` / `score_missing` on every public row: when any score component is unknown (None) the row says so and `why`
  gains "score is PARTIAL: unknown ..." (an unknown component counts as 0 points, never estimated).
- CAP_REACHED rows keep that status and still record `outcome` (STOP / T1 / T2 / T3 / OPEN_AT_CLOSE with R) once they close;
  the session report's Picks section shows how the capped rows closed.
- `max_triggered_per_day` (picks.yaml) only limits how many underlying breaks are tracked as evidence. It is NOT the risk gate's
  `max_trades_per_day` (risk.yaml), which limits approved activations. The view's `rules.note` says so.
