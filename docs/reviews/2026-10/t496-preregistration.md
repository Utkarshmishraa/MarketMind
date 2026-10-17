# T-496 pre-registration: option liquidity limits, exit slippage and time to fill

Written 2026-10-17 23:10 IST, BEFORE any outcome was computed for this study. Nothing below may be changed after the
first scoring run; a changed measure, grid or rule is a new pre-registration with a new timestamp.

REPLAY / RECORDED DATA, report only. No live rule change, no config edit from this study: proposed values go to the
lead for the next deliberate backtest rebuild, and to the owner with the evidence (alert-quality gates fail closed).
No order is placed, modified or cancelled anywhere; no Kite call is made.

## What was already looked at (honest in-sample statement)

- The T-973 review (`exit-fills-2026-10-16.md`) is known: IEX26OCT107PE (13 lots all day, spread ~3.3 %, OI ~46 lots)
  and the spread / volume / OI of six other stock options and NIFTY weeklies on 16 Oct. Those contracts are therefore
  in-sample; they are scored like every other idea and are not used to pick the grid.
- Before writing this file only the data layout was inspected (table schemas, row counts, one tape row), no outcome.

## Data (fixed)

- Every recorded LIVE session with option ideas in a read-only copy of the live orchestrator DB: 2026-10-15 and
  2026-10-16 (ideas, idea_events, paper ledger rows).
- Quote tape (`ORCH_QUOTE_TAPE_DIR/live_sessions/<date>/{option_quotes,desk_quotes}.ndjson`: bid, ask, LTP, day volume,
  OI, lot size; **no depth, no last-trade time**): only 2026-10-16 exists.
- 1-minute option candles (`universe/options_minute/<tradingsymbol>.json`, KITE_HISTORICAL OHLC + volume): 2026-10-15
  and 2026-10-16.
- Tracker fills (personal positions): used only as a cross-check of the time-to-fill proxy on the trades the owner
  actually made, not scored.

## Unit and times (fixed)

- Unit: an OPTION idea with a contract (tradingsymbol + lot size). Two sets:
  - S-ALERT: every option idea of the two sessions (entered or not), for the liquidity measures at the alert.
  - S-ENTERED: option BUY ideas with a paper ledger row (entered), for the outcome measures.
- A (alert time) = the earliest `idea_events.at` of the idea among IDEA, NEW_IDEA, WATCHLIST, APPROACHING, ACTIVATED.
- E (entry time) = the ledger `entry_at`. X (exit time) = the ledger `exit_at` (CLOSED rows only).
- Tape row "at t" = the latest tape row of that tradingsymbol (either file) with quote timestamp in [t - 120 s, t];
  none = UNAVAILABLE (never a stale number). Rows with bid <= 0, ask < bid or a missing side are not two-sided.

## Liquidity measures (at A, and again at E)

- L1 spread % of premium = (ask - bid) / ((ask + bid) / 2) x 100 (exactly `liquidity.py` `spread_pct`). Tape only.
- L2 day volume in lots = totalTradedVolume / lot_size (tape); from candles when no tape: sum of candle volume from
  09:15 up to the last candle ending at or before t, / lot_size (labelled CANDLE).
- L3 open interest in lots = openInterest / lot_size. Tape only.
- L4 minutes since the last trade = t minus the END (start + 1 min) of the latest 1-minute candle with volume > 0
  that ends at or before t, floored at 0; no traded candle since 09:15 = minutes since 09:15 (labelled NONE_TODAY).
  Cross-check on 16 Oct: the last tape row before t whose volume rose versus the previous row.
- L5 quoted depth: NOT RECORDED (tape has no depth). Reported as UNAVAILABLE; listed as the first data gap.
- L6 share of traded minutes = minutes with volume > 0 / minutes from 09:15 to t (candles).

## Outcome measures (S-ENTERED)

- O1 exit spread cost at X (tape): half-spread % = (mid - bid) / mid x 100, and the exit shortfall in R =
  (ledger exit_fill - bid at X) / risk_points (positive = the ledger price was better than selling into the bid).
- O2 time-to-fill proxy (candles): minutes from X to the start of the first candle starting at or after X's minute
  with volume > 0 AND high >= ledger exit_fill (a buyer paid at least the exit price). Censored at 15:30; reported as
  ">= m (censored)". O2b: minutes from X to the next candle with any volume.
- O3 ledger net R after costs (`paper_ledger.net_r`, costs.yaml as built live).
- O3b bid/ask net R: (bid at X - ask at E) x lot - the costs.yaml non-slippage charges of that round trip, / (risk_points
  x lot). Only where both tape rows exist.
- Expected move M = target_1 - card_entry (premium points). Round-trip spread cost at A = ask - bid (buy at the ask,
  sell at the bid, both against the mid). Cost ratio CR = (ask - bid at A) / M.

## Candidate grid (fixed)

- max spread % (L1 at A): 1, 1.5, 2, 2.5, 3, 4, 5, none
- min day volume, lots (L2 at A): 0, 10, 25, 50, 100, 250, 500
- min OI, lots (L3 at A): 0, 50, 100, 250, 500, 1000
- max minutes since the last trade (L4 at A): 1, 2, 5, 10, 15, 30, none
- The current rule is scored as the comparison: THIN if spread > 2 % or volume < 100 lots or OI < 500 lots
  (`risk.yaml option_quality`, `liquidity.py _judge`).

## Decision rule (fixed before looking)

1. An idea is COSTLY when CR > X with X = 0.25 (a quarter of the planned T1 move lost to the round-trip spread).
   X is a policy value, not a market fact: results are also shown at X = 0.10, 0.20 and 0.33, and the owner may pick
   another X; the selection below is run with 0.25 only.
2. For each measure separately, on S-ALERT ideas with that measure available: a threshold is ACCEPTABLE when at least
   90 % of the ideas it keeps are not COSTLY. The proposed value is the loosest acceptable grid value (the one that
   keeps the most ideas). If no grid value is acceptable, the measure gets no proposal ("no limit supported").
3. Direction check on S-ENTERED: the proposal stands only if the ideas it rejects have a worse median O1 (half-spread
   %) AND a worse or equal median O2 than the ideas it keeps. Otherwise "not supported by outcomes".
4. The combined proposed rule is the AND of the per-measure proposals (THIN if any fails), scored against the current
   rule on CR, O1, O2, O3 and O3b (descriptive).
5. Sample rule: if the kept or the rejected group of a proposal has fewer than `validation.yaml reporting.min_n` (30)
   ideas, or the measure comes from one session only, the proposal is PROVISIONAL: it may be applied only at a
   deliberate rebuild with the owner seeing this evidence, and is re-scored when 10 more taped sessions exist. No
   statistical test is claimed below min_n.
6. Near-ban warnings are not scored (no MWPL utilisation is recorded). Their threshold is taken from primary sources
   only (SEBI/HO/MRD/TPD-1/P/CIR/2025/79; NSE/SURV/71090), reported separately.

## Amendment 1 (2026-10-17 23:15 IST, before any outcome was computed)

The first extraction run (availability counts only, no outcome measure printed) found **no** tape row in
[t - 120 s, t] for any idea at A as defined above. Cause: `idea_events.at` and the ledger `entry_at` / `exit_at`
are **bar times** (the start of the signal bar), while the card is quoted, and therefore taped, only after the
alert is detected (`idea_events.detected_at`, typically 1-3 minutes later). WATCHLIST / APPROACHING cards are not
quoted for approval at all. Changed, for every measure and outcome, before scoring:

- A = `detected_at` of the idea's first IDEA, NEW_IDEA or ACTIVATED event (the entry alert the trader sees).
  Ideas with only WATCHLIST / APPROACHING events have no A and are not in S-ALERT.
- E = `detected_at` of the idea's first ACTIVATED event (else the ledger `entry_at`, labelled BAR).
- X = `detected_at` of the idea event whose `at` equals the ledger `exit_at` and whose type is an exit
  (STOP_HIT, TRAILING_STOP_HIT, TARGET_n_HIT, TARGET_HIT, TIME_EXIT, IDEA_CANCELLED, IDEA_EXPIRED); else the ledger
  `exit_at` (labelled BAR).
- Tape row "at t" = the tape row of that tradingsymbol NEAREST to t within +/- 120 s (the gate's quote is read at
  the first inbox read after detection). Candle measures (L2 CANDLE, L4, L6, O2) still use only candles that END at or
  before t (no look-ahead into the minute of t for the liquidity measures).
Nothing else changes (grid, X = 0.25, decision rule, sample rule).
