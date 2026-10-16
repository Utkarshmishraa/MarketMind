# Dataset rights and retention policy (T-809, master prompt Part 4.6)

Written 15 Oct 2026. Kite Connect is the only market-data source. This policy says, per dataset, what the system may
keep and use. It is decision support for the owner, not legal advice; where the sources are silent it says so.

## What the primary sources say (read 15 Oct 2026)

| Source | What it says |
|---|---|
| Zerodha support, "Can I use historical and live data taken from Kite Connect API on other platforms?" ([link](https://support.zerodha.com/category/trading-and-markets/kite-api/articles/can-i-use-historical-and-live-data-taken-from-kite-connect-api-on-other-platforms)) | Data from Kite Connect may not be displayed on other platforms (exchange data-vending rules); Kite Connect is an execution suite, not a data-vending service; for distribution use an exchange-authorised data vendor. |
| Zerodha staff, Kite Connect forum, Apr / Nov 2023 ([link](https://kite.trade/forum/discussion/comment/45067/)) | The API is intended for personal use and data distribution is prohibited; questions about redistribution go to the compliance team (kiteconnect@zerodha.com). |
| Kite Connect historical API docs ([link](https://kite.trade/docs/connect/v3/historical/)) | History spans several years; instrument tokens of expired contracts cannot be retrieved (the `continuous` flag gives day candles of expired NFO/MCX futures only). |
| Kite Connect forum, "Historical data is now free" ([link](https://kite.trade/forum/discussion/comment/49184)) | From 8 Feb 2025 no separate historical-data fee; the base Kite Connect subscription is still required. |

**Not found:** any statement on how long fetched data may be stored, or on training models with it. Treated as
*personal use only, no redistribution*; anything beyond that needs written confirmation from kiteconnect@zerodha.com.

## Owner decisions
- 15 Oct 2026: storing Kite data long term for this platform's own research is approved (copy-only backups; D: keeps
  everything; older history is removed by hand when D: fills).
- The platform is single-user and reachable only on this PC or the owner's tailnet (ADR-C4). No page or API is
  public.
- 16 Oct 2026 (owner): a few trusted testers may reach the application over Tailscale to test it end to end
  (viability, truth and freshness of alerts). This is the owner's own account and data used for the owner's own
  purposes; nothing is redistributed, published or traded by the system. Testers use the owner's running instance;
  they do not get the data outside it.

## Policy
1. **Personal use only.** Data is shown only to the owner on this platform. No public page, export or API.
2. **No redistribution.** No dataset (raw or derived) is shared, uploaded or published. That includes sending
   Kite-derived evidence to **cloud** AI services: the Docker AIAD runs `AIAD_ANALYSIS_PROVIDERS=local` (T-795) and
   stays local unless the owner confirms with Zerodha that this is allowed.
3. **Storage and backups** (this PC's D: and the owner's own external disk) are personal storage: allowed.
4. **Research and model training** on stored data are personal research: allowed internally; a trained model or its
   outputs are never published or sold.
5. **Honest coverage.** Expired option contracts cannot be re-fetched, so live-recorded option observations are the
   only option-level history and are labelled with their source and time.

## Datasets (sizes measured 15 Oct 2026 ~17:45 IST, `local-data/docker`)

| Dataset | Where | Size | Kept | Use | Archive / backup |
|---|---|---|---|---|---|
| Minute and day candles (Kite historical) | `replay-data/minute_history`, `athena-candles` | part of 904 MB / 11 MB | indefinitely (owner) | research, backtests, levels | yes (personal) |
| Live session recordings, engine Parquet bars | `replay-data/live_sessions`, `replay-data/market_minds` | part of 904 MB | indefinitely (owner) | replay, reconcile (DF-5) | yes (personal) |
| Instrument master (versioned) | `insight-data-state/instrument_master.sqlite3` | part of 46 MB | indefinitely | point-in-time contract identity | yes |
| Option chain / quote snapshots | `insight-data-state/snapshots.db` | part of 46 MB | as configured by Insight | context, research | yes (personal) |
| Decisions, ideas, evidence, research ledger | `orchestrator-state/*.sqlite3` | 144 MB | evidence: archive-before-prune; logs 120 days (`config/logging.yaml`) | audit, research | yes |
| Personal trades (owner's own fills) | `tracker-state/tracker.sqlite3` | 4.3 MB | indefinitely | the owner's journal | yes (never shared) |
| Kite session / API key | `insight-session`, `athena-state/.env.local` | <1 MB | until replaced | login only | **never** in backups unless `-IncludeSecrets` |
| AIAD state (local AI) | `aiad-state` | 9.3 MB | indefinitely | local explanations | yes |

## Open items
- Settled by the owner, 15 Oct 2026 (evening): long-term storage for personal research and local model training are
  approved; no further confirmation is pending.
- Revisit this file before any multi-user access, cloud AI provider, or VM outside the owner's control.
