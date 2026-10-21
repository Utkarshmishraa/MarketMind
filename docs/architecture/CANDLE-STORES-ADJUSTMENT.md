# Candle stores and corporate actions (T-820)

Kite re-adjusts an equity's **past** candles on a corporate-action ex-date (split, bonus, rights, spin-off,
extraordinary dividend), retroactively (Zerodha support + Kite Connect forum staff, read 15 Oct 2026). A store that
fetched a day once and keeps it can then hold unadjusted old days beside adjusted new ones. Indices are not adjusted.

| Store | Where | Kind | How a re-adjustment is handled |
|---|---|---|---|
| Daily bars of the idea engine | Orchestrator ideas store | Kite-fetched, kept | Each refresh re-reads 10 overlapping sessions; a moved close refetches 450 days and **replaces** the series (`IdeasService.readjusted`). |
| 1-minute archive | `replay-data/minute_history/minute/<SYMBOL>.json` | Kite-fetched, kept | Each nightly fetch overlaps 7 stored days; a moved close refetches the whole stored span and **replaces** the file, which records `readjusted` (when, which closes moved) in its header (`fetch_minute_history.moved_closes`). |
| Chart history cache | `server-candles` | Kite-fetched, kept | Once per symbol, interval and IST day, re-reads 7 cached sessions; a moved close replaces the cache with a fresh read (`chart_history_service.moved_closes`). |
| Signal-engine store, backfill partitions | `<store>/…` with `_source.json` (`BACKFILL`) | Kite-fetched, kept | Filled from the 1-minute archive; follows it. |
| Signal-engine store, live partitions | `<store>/…` without a sidecar (`LIVE`) | **Recorded live, never adjusted** | Never rewritten. After a re-adjustment the warm-up uses the adjusted archive alone and skips these sessions (`warmup.load_minute_history`, event `warmup_store_skipped_readjusted`). |
| Backtest cache | `replay-data/backtest/<kind>/<SYMBOL>…` | Copies of the archive | When the archive file of a symbol carries `readjusted`, the backtest reads that file alone (its own older, unadjusted copies are not merged) and lists the symbol in `Cache.readjusted_symbols` (`backtest/data.py`). |
| Live session recorder | `replay-data/live_sessions/` | Events, not prices | Not affected. |

Rule: one series per symbol is either all adjusted (Kite history) or recorded live and labelled so; the two are
never merged after a re-adjustment. Tests: `signal_engine/tests/test_t820_warmup_readjusted.py`,
`replay_lab/tests/test_t820_backtest_readjusted.py` (both fail on the behaviour before T-820).
