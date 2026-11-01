# MarketMind target architecture (owner, 21 Oct 2026)

**The reference for every board meeting and review meeting.** Every ticket, design and PR is cross-checked against
these diagrams and against the owner's full specification, [MASTER-SPEC.md](MASTER-SPEC.md).

These diagrams show the **target**, not what is deployed today. Each box is an ownership boundary, not a container.
Where the code does not match yet, there is a ticket.

The images live in one place: the app serves them at `/architecture/<file>`, and the **Development** page links to
each one (`core/web/public/architecture/`).

## Overview

| # | Diagram | What it fixes |
|---|---|---|
| 00 | [Overview (all six views)](../../../core/web/public/architecture/00-overview.webp) | The whole platform on one page |
| 01 | [System architecture](../../../core/web/public/architecture/01-system-architecture.png) | One owner per domain. Redis/Valkey is an optional cache, never canonical storage |
| 02 | [Redis: cache and data flow](../../../core/web/public/architecture/02-redis-cache-and-data-flow.png) | Event-driven updates plus cache-aside reads. A cache outage is not data loss. Stale inputs fail closed |
| 03 | [Desk vs personal trades](../../../core/web/public/architecture/03-desk-vs-personal-trades.png) | Desk approval means monitor, not trade. No broker order from Desk. P&L comes only from actual trades |
| 04 | [Cloud vs laptop deployment](../../../core/web/public/architecture/04-cloud-vs-laptop-deployment.png) | Independent cloud trading with a seven-day buffer. Laptop AIAD is optional. Never two canonical Kite writers |
| 05 | [Strategy research: validation and approval](../../../core/web/public/architecture/05-strategy-research-and-approval.png) | Automatic experiments are allowed. Only owner-approved, immutable configurations reach MIA |

## Detail views

| # | Diagram |
|---|---|
| 10 | [Platform: market data, research and AIAD](../../../core/web/public/architecture/10-detail-platform-data-research-aiad.png) |
| 11 | [MIA trading intelligence](../../../core/web/public/architecture/11-detail-mia-trading-intelligence.png) |
| 12 | [Redis: hit, miss, invalidation and outage](../../../core/web/public/architecture/12-detail-redis-hit-miss-invalidation.png) |
| 13 | [Desk and personal trades workflows](../../../core/web/public/architecture/13-detail-desk-vs-trades-workflows.png) |
| 14 | [Deployment: cloud, laptop, Redis, AIAD](../../../core/web/public/architecture/14-detail-deployment-cloud-laptop.png) |
| 15 | [Quantitative research pipeline](../../../core/web/public/architecture/15-detail-quant-research-pipeline.png) |

## Rules every review checks (from the spec)

1. **One authoritative owner** for each dataset, decision and configuration. Caches, replicas and backups are
   explicitly non-authoritative.
2. **One service, one responsibility. One screen, one primary purpose.**
3. **Desk shows system-generated alerts only.** Approving one means "monitor it". There is no external forwarding and
   no second alert monitor; Desk reuses the existing alert lifecycle.
4. **Personal Trades is the canonical record of what the user actually traded.** Desk evidence links to it read-only.
   Facts and advice stay apart.
5. **The cache is optional.** Removing duplicate fetching and computation is mandatory. A cache outage is not data
   loss, and stale inputs fail closed.
6. **AIAD is optional.** MIA trades without AIAD, Ollama or the GPU. AI never approves, sizes or executes.
7. **Research runs automatically; promotion does not.** Only owner-approved, versioned configurations reach production.
8. **Cloud and laptop are never competing canonical Kite writers.**
9. **No autonomous order execution.** Keep the current risk policy and the current Docker log format. No unjustified
   hardcoding.

## Where the code stands against the target (checked 1 Nov 2026)

Each row is either done in today's code or open with its board ticket; the board holds the detail. Names are today's:
`broker`, `ideas`, `trades`, `market-data`, `collector`, `jobs`, `ai` (T-2508).

| View | Target | Status 1 Nov | Ticket |
|---|---|---|---|
| 01 | No second risk gate or sizing engine in the broker | Done: `fno_risk_gate.py` and `position_sizing.py` are gone | — |
| 01 | One schedule source | Done: the jobs container's one chain (`batches.yaml`); no systemd or Windows task | T-1162 |
| 01 | No old page versions (`?x=v1`) | Done: none left | — |
| 01 | One indicator implementation per service | Done | T-958 |
| 01 | One candle and bar owner | Open: bars are still built in `ideas/bar_source.py`, `market_data/signals.py` and the backtest | T-1520 |
| 02 | History cache with one fetch per window | Done: market-data's day-piece history cache | — |
| 02 | Tick overflow raises a gap and refills | Done: the collector opens a gap and refills it | — |
| 02 | A stale option chain says STALE | Done: per-row `KITE_STALE` | — |
| 02 | Redis / Valkey | Not needed: no measured slow read it would fix (re-measure only if one appears) | — |
| 03 | Desk shows system alerts only | Owner chose otherwise (30 Oct): the Desk also holds your watchlist of outside calls, clearly labelled, never an order | — |
| 03 | No external forwarding | Done: no forwarder code; release mode says `sends_telegram: false` | — |
| 03 | One Desk-to-trade link | Open: the idea match (T-2512) is the one link; the old Tracker link waits to be retired | T-1044 |
| 03 | Advice kept apart from trade facts | Open | T-2591 |
| 03 | One alert view-model, one `/monitor` poll per tab | Open (three 15 s polls today) | T-2592 |
| 04 | One live Kite writer across machines, seven-day buffer | Open, blocked until the cloud move (after 15 Nov) | T-1191 |
| 04 | Every service has limits; capture keeps its share | Partly: memory limits set; on-demand tiers open | T-1172 |
| 04 | Service token on every write | Done: writes need the token and come from this PC | — |
| 05 | Promotion only with the owner's approval per family | Done: certified + owner-approved in `strategies.yaml` | — |
| 05 | Holdout never reused | In review | T-1155 |
| 05 | Past lot sizes and fees for old trades | Fees in review; lot sizes open | T-1157, T-1192 |
| 05 | Trading constants in code are in the registry | Open | T-2594 |
| Logs | Gate PASS/BLOCK and Desk approve/reject log lines | Open | T-2593 |
| Runtime | Ideas memory growth re-measured | Open | T-2595 |
