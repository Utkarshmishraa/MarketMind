# Product refinement — 2 October 2026

## Acceptance criteria and implementation order

1. Performance first: remove redundant browser-to-Next-to-Athena hops from verified API contracts, retain server-only secrets, share request caches, deduplicate reads, retain unchanged React data and measure requests/latency. Do not memoize changing prices into stale UI.
2. Compact responsive workspace: market/contract chart first; secondary evidence, health and audit available on demand. Separate market breadth from strategy BUY/SELL recommendations; no fabricated recommendation fallback.
3. Contract watch: select underlying, actual expiry, CE/PE and strike from Kite's current instrument master. Multiple independent chart panels, default 5m/15m/1h/1D, alternate timeframes. Manual selection is WATCH ONLY and cannot create a trading alert.
4. Index coverage: discover NSE indices from the broker catalogue, including NIFTY Next 50 and sector indices where present. Chart-only indices must not inherit NIFTY option eligibility. Never manufacture an option for an index with no listed contract.
5. Replay: automatically load recent NIFTY history, pan/zoom/timeframe controls, session replay report against recorded decisions. Remove JSON upload UI. Broker failure remains visible, with no silent synthetic replacement.
6. Global news: US, Europe, Asia, energy, currency, rates and geopolitics alongside India; show publication/source/fetch health and explicitly conditional India transmission channels. Informational only, no news-derived BUY/SELL calls.
7. NIFTY 50 stock-option alerts: use stock-specific underlying identity, actual contracts, multi-timeframe evidence, fresh independent provider confirmation, liquidity/spread, expiry and stock settlement/event risk checks. Persist WATCH before trigger, risk approval, evidence, tracker handoff and durable notification. Do not enable stock trading by renaming NIFTY in an existing rule.

## Boundaries

Insight stays independent. Orchestrator alone owns live F&O decisions. Manual charts and replay do not approve trades. News explanations must distinguish reported events from possible Indian-market effects. Both bullish and bearish stock recommendations require existing strategy evidence and validation; breadth colours alone are not recommendations.

## Delivery ledger

Implemented and verified:

- Direct Athena API transport for the shared client and stock-analysis modal; broker activation keeps its explicit `/activate` backend contract. Reads coalesce and cache JSON for 15 seconds, mutations invalidate cached reads, streaming/live-price and cancellable requests bypass caching. Old route files remain compatibility endpoints, not active client transport; the research-route compatibility test still depends on one. No server credentials moved into browser code.
- Query cache survives navigation for ten minutes, shares unchanged data structurally, news restores its previous list on revisit, stock heatmap cells are memoized, sidebar route bundles prefetch. The UI now runs the successful production build, rather than on-demand development compilation.
- Chart-first responsive Orchestrator tabs: Markets, Replay, Evidence, Operations. Two-column chart layout avoids three charts plus a mostly empty row. Added existing Athena stock strategy heatmap with explicit unvalidated labels, timestamps and bullish/bearish colours; these are not option entry approvals.
- Kite catalogue discovered 136 NSE indices (including NIFTY Next 50), 219 listed option underlyings and 48 stocks matching the older configured NIFTY 50 list. Last figure exposes outdated membership; it is not claimed to be the current complete index. Contract picker uses exact broker token, expiry, strike, type and lot size. Multiple watch panels remain independent and manual watches persist locally with remove controls.
- Browser verification selected NIFTY Next 50 and a RELIANCE CE contract successfully; four chart timeframes rendered with no JavaScript errors. Index volume/VWAP may be absent, and manual charts do not generate a strategy signal.
- Replay auto-loaded 1 October 2026: 75 candles, zero stored entry alerts. Pan/zoom, 5m/15m/1h chart selectors and prefix-time slider work. Removed JSON upload controls (browser count zero); retained the underlying replay API for automated tests. 1D and longer history remain available in the market watch charts. Reports still cannot establish option P&L or proven missed trades from underlying candles alone.
- News repaired: discovered 470 configured feed queries being fetched together; refresh now rotates bounded 24-source batches with global and Indian sources in each batch. Handles namespaced Atom, exposes invalid HTML/RSS errors, serves the first completed publisher before the full batch, keeps refresh asynchronous. Removed unused headline BUY/SELL and fake-confidence functions. News schema now carries conditional India transmission context and no trade probability. Browser showed 34 real stories and 12 India-context panels, calling Athena directly with no JavaScript errors.

Validation: 94 Orchestrator tests, 56 frontend tests and 32 affected Athena tests passed; production build including type/lint checks passed. JavaScript syntax checks and PowerShell launcher parsing passed. Existing dependency deprecation warnings remain.

Final responsive browser check at 390px width: no JavaScript errors and no horizontal overflow. Desktop and mobile captures are saved alongside this document. Automated verification also confirmed independent NIFTY Next 50 and RELIANCE option panels and zero replay upload inputs.

Current measurements (single local run, **not** a controlled before/after benchmark): news API 231 ms, production news HTML 188 ms, Orchestrator page HTML 174 ms. Headless Edge DOMContentLoaded: `/orchestrator` 30 ms, `/portfolio` 22 ms, `/news` 36 ms. These measure shell/navigation, not complete portfolio broker/AI latency. The new transport test demonstrates two simultaneous reads use one backend request, a cached repeat uses none, and mutation forces a fresh read.

Pending: validated NIFTY 50 stock-option alert generation, stock-specific risk/tracker contracts, independently validated recommendation heatmap, controlled browser before/after and p95 timings, current NIFTY 50 membership verification, full signal-to-Telegram lifecycle acceptance. Global coverage is a rotating source set, not exhaustive world coverage. Live trading gates remain fail-closed.

Startup now prefers an existing `.next` production build. Use `-Development` for hot reload; when no production build exists, the launcher reports its development fallback. This avoids recompiling a page on first navigation during normal product use. Rebuild after frontend source changes before restarting production.


## Current membership and stock tracking increment — 2 October 2026

Implemented:
- Official NIFTY 50 constituent CSV is validated for 50 unique symbols and ISINs. Snapshots retain source URL, fetched UTC timestamp and SHA-256 content version in Orchestrator SQLite. Daily cache avoids repeated source calls; failed refresh labels cached membership STALE and makes it ineligible for live alerts. Fetch time is not an asserted historical effective date.
- Watch catalogue now uses official membership rather than the outdated YAML stock list. Running API verified 50 stocks, 136 indices including NIFTY NEXT 50, and FRESH membership.
- Tracker accepts explicit stock/index underlying identities, validates underlying alongside token/symbol on observations, preserves target-one history across degraded data and restart, and rejects reused observation IDs containing changed data.
- Lifecycle events carry original setup, contract identity and decision/forecast references. Telegram formatting uses that identity, premium entry/stop/targets and original event timestamp in IST. No real Telegram messages were sent.
- Regression suite: 100 passed. These are operational correctness tests, not measured strategy accuracy.

Still pending before production stock alerts:
- Stock-specific candidate evaluation using broader market/sector context, verified option chain, independent fresh providers and closed multi-timeframe evidence.
- Cash-denominated portfolio risk, event/derivatives-ban checks and expiry/settlement exit policy; live thresholds require calibration.
- Automatic tracker price subscription and durable Orchestrator-to-tracker trigger handoff.
- Official point-in-time constituent history for historical stock-universe replay. Current membership must not be used as evidence of historical membership.
- End-to-end approved entry with immutable evidence image through the Telegram delivery pipeline, then an explicitly authorized real delivery test.

Manual watch charts remain WATCH_ONLY. Generalized tracker schemas do not enable live stock signal generation. Existing NIFTY live entry gate remains blocked when required option evidence is missing.


## Runtime, central telemetry, chart context and alarm checkpoint — 2 October 2026

Completed: shared central logging transport (Athena/Orchestrator/Tracker/Notifier/client), scheduled performance probes and request percentiles in Operations, exact underlying/NIFTY 5m+15m context above contract charts, live quote polling, acknowledged repeating trade sound with SSE/recovery, full managed launcher including Tracker/Notifier, safe child-process stop handling, stock cash-risk/membership/expiry/ban/event hard gates, shared trade schemas and durable Tracker-before-entry-notification handoff. Removed the unused forwarding helper, unused browser fetch logger and duplicate Athena file/request logging implementation.

Stock validation remains false in configuration. No real Telegram messages were sent. Notification delivery is disabled by default. Manual and sample chart workflows cannot approve entries. See `docs/RUNTIME_AND_OBSERVABILITY.md` for measured evidence, limitations and remaining release gates.

Repository policy: `AGENTS.md` applies to Codex, Claude and Copilot. No new worktrees or alternative checkouts. After this checkpoint, ongoing development stays on `enable-notification` unless the user explicitly instructs otherwise. Existing worktrees were left intact.

Checkpoint verification: 120 Orchestrator/service tests, 29 affected Athena API/news tests and 56 frontend tests passed. Production build, JavaScript syntax and PowerShell parsing passed. Desktop alarm acknowledgement and Operations display verified in Edge; mobile exact RELIANCE/NIFTY context had no JavaScript errors or horizontal overflow. These checks do not establish financial strategy accuracy.
