# T-859: option stops filled past the planned stop? (REPORT ONLY, no rule change)

Run 17 Oct 2026 by Claude, offline. Live numbers come from `orchestrator/session_outcomes.py` (the new
`stop_slippage` row field and `summary.stop_slippage`) run in WSL against a COPY of the live orchestrator database and
the session's quote tapes (Insight `option_quotes.ndjson` and Desk `desk_quotes.ndjson`) in `/dev/shm`. The replay
numbers come from `replay_lab/tools/stop_slippage_study.py` (real Kite 1-minute premiums from the backtest cache). Kite
was never contacted. No live rule, idea or database changed.

## What the field measures

For an idea closed by its initial stop (`STOP_HIT`; a trailed stop and an underlying-invalidation exit are not stop
fills), `r_beyond_stop` = (stop - fill) / risk. A value above 0 means the fill was worse than the stop.

- **TAPE** (`basis`): a recorded quote of the contract lies within 60 s of the stop bar (the STOP_HIT time, the bar
  close). The fill is that quote's bid (its ask for a short).
- **CANDLE** (`basis`): otherwise. The fill is the candle model's fill: the stop, or the bar open when the bar opened
  through it (audit Q-008). The reason is given (no tape, no quote within 60 s, no bid).

The row also gives the stop bar's worst point (`stop_bar_worst_r_beyond_stop` = MAE - 1 R) and how long after the stop
bar the stop was detected (`alert_detected_after_s`). Both are context only.

## 16 Oct (live data copy, 16 premium stop exits; 2 equity stops at the stop price)

| Family | n | Basis | R beyond the stop: sum / mean / max | Rs beyond the stop, 1 lot each |
|---|---|---|---|---|
| STAGED_BREAKDOWN | 12 | MIXED (6 TAPE, 6 CANDLE) | 0.031 / 0.003 / 0.054 | 178.75 |
| STAGED_BREAKOUT | 4 | MIXED (2 TAPE, 2 CANDLE) | 0.223 / 0.056 / 0.192 | 961.25 |
| BREAKOUT (equity) | 1 | CANDLE | 0 | n/a (no lot size) |
| PULLBACK (equity) | 1 | CANDLE | 0 | n/a |

15 Oct: there is no quote tape, so all 11 option stops are CANDLE: STAGED_BREAKDOWN 4 (0.04 R, Rs 168.75) and
STAGED_BREAKOUT 7 (0 R).

**The -1.02 to -1.18 R in the ticket were adverse excursions (MAE), not fills.** Realised R on 16 Oct was -1.0 for
most stops and at worst -1.049 (MARICO 780 PE, a candle gap). The stop bar traded at most 0.177 R beyond the stop
(ASIANPAINT 2320 PE, its MAE of 1.177 R). The nearest recorded bid at that bar's close was 19.10, above the 18.50 stop.
The largest TAPE slip was BAJAJHLDNG 11300 CE: bid 137.45 against a 148.00 stop, 0.192 R or Rs 791 a lot.

**The larger gap is time to the alert.** Option stops were detected a median of about 14 minutes after the stop bar
(15 Oct median 869 s, 16 Oct 861 s, worst 8,201 s). A trader who acts on the alert, not at the stop bar, exits later
than any figure above. That is a monitoring-latency question, recorded here for a separate ticket, not measured as
slippage.

## Replay: each family's own floor, and a stop on the bid (16 Oct, 59 activated staged ideas)

| Check | STAGED_BREAKDOWN (29) | STAGED_BREAKOUT (30) |
|---|---|---|
| Stop distance below entry (min-max) | 21.1-43.8 % | 19.9-42.4 % |
| Floor 12 % (staged) binds on | 0 | 0 |
| Floor 17.5 % (options) binds on | 0 | 0 |
| Candle stop exits / R beyond (mean, max) | 12 / 0.008, 0.049 | 4 / 0.0, 0.0 |
| Stop bar low beyond the stop (mean, max) | 0.06, 0.177 R | 0.043, 0.14 R |
| Bid stop: ideas with tape after activation | 26 | 28 |
| Bid stop: stopped on a taped bid / R beyond (mean, max) | 8 / 0.033, 0.078 | 2 / 0.03, 0.061 |

Reading (Claude, report only):
1. `min_risk_pct` cannot change the slippage on these sessions. Every staged stop sits 20-44 % below entry, wider than
   both floors (12 % staged, 17.5 % options), so neither floor applies. The ATR-based stop sets the distance, and the
   floor value makes no difference.
2. A stop on the recorded bid fills 0.03 R beyond the stop on average (max 0.078 R) where the tape shows it. That is
   small next to the 1 R risk and about the bid-ask half-spread. The tape is sparse (gate and card moments), so 4 of 12
   breakdown and 2 of 4 breakout candle stops have no taped bid at or below the stop. This is a lower bound, not a
   measurement of every stop.
3. No rule change. The stop slippage is small and the floors do not bind. The new fields keep measuring it on every
   session that has a tape (`ORCH_QUOTE_TAPE_DIR`).
