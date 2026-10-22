# T-1336 pre-registration: do MIA's own rules make money on hard-to-exit (THIN) option contracts after real exit costs?

Written 2026-10-22 14:10 IST, BEFORE any outcome of this study was computed. Nothing below may be changed after the
first scoring run; a changed measure, split or rule is a new pre-registration with a new timestamp (T-496 pattern,
`t496-preregistration.md`).

REPLAY / RECORDED DATA, research only. No rule, config or code path that decides anything is changed by this study.
No order is placed, modified or cancelled anywhere; no Kite call is made. The orchestrator database is read only
from a copy (sqlite3 backup API from the live file opened `mode=ro`, into `/dev/shm`), never written.

## Question and hypothesis

Owner, 22 Oct 2026: do MIA's existing strategies and rules make money on hard-to-exit (THIN) option contracts after
real exit costs, and is there anything to leverage?

- H0 (expected): THIN ideas do no better than OK ideas on T1-before-stop, and lose more net R once filled at the
  ask on entry and at the bid on exit.
- H1: some family has a THIN bucket whose net R after bid/ask fills and costs is positive.
- With four taped sessions this study cannot accept H1. It can only describe and say whether it is worth collecting.

## What was already looked at (honest in-sample statement)

- 16 Oct 2026 was scored by T-496 (`t496-liquidity-calibration.md`): it is in-sample (calibration), kept in the
  development set and marked as already seen in every table.
- Before writing this file only the data layout and availability were inspected: table schemas, row counts per
  session of `idea_outcomes` (option ideas, closed counts, the outcome codes used: T1, STOP, NONE, EXIT_OTHER), one
  tape line per file, and one example idea row (TORNTPHARM 21 Oct). No rate, net R or bucket split was computed.
- **Finding before scoring:** `idea_alert_snapshots` (the first-shown verdict table) has **0 rows** in the live
  database. `orchestrator/ideas/journal.record_first_shown` has no production caller, so the live first-shown verdict
  was never journalled. The THIN label therefore comes from the replay only (below); there is no live verdict to
  compare against. This gap is raised as its own ticket.

## Data (fixed)

- Sessions with taped bid/ask (`local-data/docker/replay-data/live_sessions/<date>/{option_quotes,desk_quotes}.ndjson`):
  **2026-10-16, 2026-10-19, 2026-10-21, 2026-10-22**. 15 Oct (100 KB, no usable bid/ask) and 20 Oct (no quote file)
  are excluded.
- Ideas: LIVE option BUY ideas in `idea_outcomes` (the system's own outcome labeller, `evidence.compute_outcome`)
  of those sessions, joined to `ideas` (kind OPTION). Unit = one idea, one lot.
- Entry card: the idea's first entry event (IDEA, NEW_IDEA or ACTIVATED, earliest `detected_at`) and its
  `notification_inbox` row (same `event_id`): contract from the inbox payload (as `replay_gate.shown_cards`), card
  time = the inbox `received_at` (when MIA put the card up), else the event's `detected_at`.
- Limits: `config/risk.yaml option_quality` as it stands in the working tree at run time (recorded with its values in
  the results), read by `replay_gate.load_limits`.
- Costs: `config/costs.yaml` through `replay_lab.outcomes.load_costs` (its `config_version` hash is recorded).

## THIN label (fixed; no new classifier)

`replay_lab/tools/replay_gate.replay_verdict` on the card: the latest taped quote of the contract at or before the
card time, through `liquidity.chain_from_contract_quote` and `liquidity.build_quote` with the same risk.yaml limits.
Buckets: **THIN**, **OK**, and **UNLABELLED** (no taped quote at or before the card time, or any other verdict).
UNLABELLED ideas are counted and reported, never merged into THIN or OK.

## Fills (fixed)

- Times: entry quote time E = `idea_outcomes.entry_detected_at`. Exit quote time X = `detected_at` of the idea event
  whose `at` equals `exit_at` and whose type is an exit (STOP_HIT, TRAILING_STOP_HIT, TARGET_n_HIT, TARGET_HIT,
  TIME_EXIT, EXPIRY_EXIT, IDEA_CANCELLED, IDEA_EXPIRED, IDEA_WITHDRAWN) when it falls on the same IST session at or
  before 15:30; otherwise `exit_at` itself (time basis BAR). Every row carries its time basis (DETECTED / BAR).
- Entry fill: the taped **ask** NEAREST to E within +/- 120 s (the `paper_ledger.tape_entry_quote` probe, window
  widened from its 60 s to 120 s as in T-496 amendment 1) -> basis TAPE. Else the card entry price -> basis CANDLE.
- Exit fill: the taped **bid** nearest to X within +/- 120 s -> basis TAPE. Else the idea's own exit price
  (`idea_outcomes.exit_price`, the candle model) -> basis CANDLE.
- Costs: `replay_lab.outcomes.costs_for(entry_fill, exit_fill, lot_size, 1, costs, spread=...)`. A TAPE side already
  paid the half-spread, so its spread is 0 (only the per-unit floor, exactly as `paper_ledger.paper_row`). A CANDLE
  side pays half the spread (ask - bid) of the card's labelling quote when one exists (half-spread slippage), else
  the costs.yaml fallback % of premium. Every row records its slippage basis.
- Net R = (exit_fill - entry_fill) x lot - costs total, divided by (card entry - initial stop) x lot. Unknown charges
  stay unknown (None), never 0.
- For comparison each row also carries the candle-only net R (card entry, idea exit price, costs.yaml fallback
  slippage), i.e. what the paper ledger shows without a tape.
- Only CLOSED ideas get fills and net R. Open ideas are counted, not scored.

## Metrics (fixed)

Per cell = family x bucket (THIN / OK / UNLABELLED), and per bucket over all families:

- n (closed ideas), n_open (not scored).
- T1-before-stop rate = ideas whose `first_outcome` is T1 / closed ideas, with the **Wilson 95 % interval**
  (`replay_lab.baseline.wilson_interval`). NONE and EXIT_OTHER count as not T1. The labeller's ambiguous-bar rule
  (a bar touching both counts as stop) is the system's own and is not changed.
- Net R after bid/ask fills and costs: mean, median, sum, and net rupees for 1 lot (sum).
- Candle-only net R mean (comparison) and the paired gap (bid/ask minus candle).
- Fill basis counts: entry TAPE / CANDLE, exit TAPE / CANDLE, exit time DETECTED / BAR, slippage basis.

## Split (fixed)

`replay_lab.splits.chronological_split(sessions, holdout_fraction=0.25 from config/validation.yaml,
calibration = validation.yaml calibration_sessions + 2026-10-16)`: development = 16 (already seen), 19, 21 Oct;
**holdout = 22 Oct**, scored once, after the development results are written, and reported separately. Holdout
numbers are never used to choose anything in this study.

## Decision rule (fixed before looking)

1. `config/validation.yaml` requires 40 distinct sessions per cell for any certification; here there are 3
   development sessions. Every result is **PROVISIONAL / DESCRIPTIVE**. No statistical test is claimed, and cells
   below `reporting.min_n` (30) are flagged.
2. The study may recommend nothing stronger than **"keep collecting"**: no bucket is proposed for normal alerting,
   and no rule or limit change is proposed, whatever the numbers show.
3. A cell is called "worth watching" only if its development net R mean after bid/ask fills is > 0 AND its holdout
   net R mean is > 0 with n >= 5 in both; this is a note for the next study, not a proposal.
4. Re-score when 10 more taped sessions exist (with depth and exit quotes, see the follow-up ticket), under a new
   pre-registration.

## Primary sources (retrieval attempted 22 Oct 2026, ~14:05 IST)

| Source | URL | Status |
|---|---|---|
| NSE, equity market trading system (price-time priority) | https://www.nseindia.com/static/products-services/equity-market-trading-system | **Could not be opened** (request timed out twice). Not used as evidence; nothing is claimed from it. |
| NSE F&O regulations | https://nsearchives.nseindia.com/global/content/regulations/NSEFOregulations.pdf | **Could not be opened** (timed out twice). Not used as evidence. |
| NSE impact cost | https://www.nseindia.com/static/products-services/indices-impact-cost | **Could not be opened** (timed out). Not used as evidence. |
| Zerodha Kite Connect v3, market quotes | https://kite.trade/docs/connect/v3/market-quotes/ | Opened 22 Oct 2026. The full `/quote` response carries `last_trade_time`, `volume`, `oi`, `buy_quantity` / `sell_quantity` and market depth (`depth.buy[]` / `depth.sell[]`, each with price, quantity, orders; the sample shows five levels per side); up to 500 instruments per call. Used for the follow-up only: depth is available from the broker but not recorded by `QuoteTape.record`. |

Market-microstructure statements in the results are limited to what the recorded tape shows (bid, ask, volume, OI);
the fill model "buy at the ask, sell at the bid" is the conservative assumption for a marketable order and is not
claimed from the unopened NSE pages.
