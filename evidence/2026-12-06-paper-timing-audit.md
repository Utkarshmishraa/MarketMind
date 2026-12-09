# T-4361 · Historical Paper Capital entry chronology

Audit date 6 December 2026. Code and historical policy come from review-branch baseline `96cf3da4e`. The source is the detached 4 December volume backup. The audited capital window has 2,336 live ledger rows over 25 recorded sessions from 29 October through 3 December 2026.

## Findings

| Historical population | Scored | Net wins | Net win rate | Net R profit factor | Mean net R |
|---|---:|---:|---:|---:|---:|
| All equity ledger rows | 211 | 147 | 69.7% | 1.1049 | +0.0334 |
| All option ledger rows | 2,210 | 692 | 31.3% | 0.7291 | −0.1146 |
| Equity matched to an entry alert in the capital window | 203 | 139 | 68.5% | 1.0363 | +0.0120 |
| Options matched to an entry alert in the capital window | 658 | 178 | 27.1% | 0.5933 | −0.1792 |

The backup has 3,043 LIVE rows across 34 sessions and 52 recorded run dates. On 4 December the detached orchestrator snapshot has five operational alerts, zero persisted idea outcomes and no ledger run. The jobs snapshot also has no 4 December outcome records. A read-only live check on 6 December resolves the date discrepancy. The live ledger has 53 run dates and the same 3,043 live rows. Its additional run is 4 December, built at 18:41 IST with zero rows. The live performance endpoint still returns zero outcome records for that date. The underlying reason why the session produced no idea outcomes remains open.

The Desk reconciliation takes stored, non-test, action or critical entry alerts, grouped by session and idea ID. Of 1,125 alert rows, 1,094 distinct session and idea pairs remain. Of these, 1,063 match a LIVE ledger row. All 31 unmatched pairs are from the `IDEAS:OPTION_IDEA` producer and stored `IDEA` alert kind. All 31 have outcome records marked NOT_ENTERED with no paper status. Of these, 13 were filtered out (eight real-option and five modelled), nine real-option ideas were invalidated before entry, and nine real-option ideas never triggered. The 31 count is a paper-entry reconciliation, and these lifecycle states carry no win or loss.

The volume backup has both desk and option quote tape files for the 25 capital-window sessions. The 4 December folder contains a session log and neither quote tape. File presence establishes session-level availability. Executable depth and quote coverage after each alert still need to be measured.

## ₹1 lakh replay and timing screen

| Metric | Historical baseline | Historical pullback shortlist | Execution-aware outcome |
|---|---:|---:|---|
| Entries in stored capital replay | 40 | 16 | Not available |
| Net wins | 25 | 12 | Not available |
| Rupee profit factor | 0.6209 | 1.4682 | Not available |
| Net P&L | −₹1,745.50 | +₹630.90 | Not available |
| Booked maximum drawdown | 2.60% | 0.81% | Mark-to-market drawdown unavailable |
| Stored rows passing the timing screen at 0, 5, 15, 30, 60 or 120 seconds | 0 at each delay | 0 at each delay | New quote replay required |

The original shortlist chose three rising-market equity pullbacks per session by recorded entry time before checking outcomes. All 46 used the planned entry fallback. Of these, 31 joined an entry alert and all 31 had a recorded entry before first producer fire. The 19 scored and matched rows led the alert by a median 26.4 seconds. The ₹630.90 result cannot support execution or promotion.

The legacy fill path keys side-quote lookup to the simulated trigger, can floor the price at the trigger level, and can fall back to the planned card price. The ledger retains a separate quote timestamp. Existing Paper Capital sizes from the ledger's stored entry time, skips open and unpriced observations, then measures drawdown on booked exits. At zero delay, the timing screen identifies 1,273 baseline rows with no matching entry alert, 1,041 with entries before fire, and 22 with a quote timestamp different from the simulated entry. The last group requires new entry and exit reconstruction. The audit does not move a legacy entry to the quote time and carry forward the old outcome.

First producer fire is an audit boundary. Current stored severity can reflect a later update, and first fire alone cannot establish when an actionable idea was displayed or delivered. A replay suitable for certification needs decision-time actionability, publication evidence, post-delay receipt-time quotes, executable depth and freshness, entry invalidation checks, re-derived exits and portfolio marks. These data and checks are also prerequisites for measuring unfilled ideas and comparing instrument-specific performance.

## Reproduce

Expand these gzip files into a detached scratch folder. Use the jobs-owned ledger, since the orchestrator-owned copy predates the move. SHA-256 values identify the compressed snapshots.

| File under `local-data/volume-backup/2026-12-04` | SHA-256 |
|---|---|
| `orchestrator-state/data/orchestrator.sqlite3.gz` | `8fedd1f31aa48349f9f9d53289d4b47d5e6d5a8975130217135d6b21e79115a0` |
| `jobs-state/data/orchestrator-paper-ledger.sqlite3.gz` | `abe1545ef42dba5b87f137e01479d5e958806665d710b3e2d997a5c3337d434e` |

Run the detached Paper Capital timing audit in [Commands](../docs/COMMANDS.md#tests-wsl-from-powershell).

The capital replay uses the checked-in `core/config/paper_capital.yaml`, ₹500 planned risk, and after-cost ledger P&L. It is deterministic. The timing screen uses six requested delays and exact equality between the stored quote and entry timestamps. This is a conservative screen of existing evidence. Recovered executable fills depend on the original market observations.

Kite's archived candles provide OHLC, volume and optionally OI. The full market quote endpoint supplies bid/ask depth. Keep these evidence types distinct when evaluating historical fills. Retrieved 6 December 2026. [Historical candle data](https://www.kite.trade/docs/connect/v3/historical/) [Market quotes and instruments](https://kite.trade/docs/connect/v3/market-quotes/)
