# MarketMind target architecture (owner, 21 Oct 2026)

**The reference for every board meeting and review meeting.** Every ticket, design and PR is cross-checked against
these diagrams and against the owner's full specification, [MASTER-SPEC.md](MASTER-SPEC.md).

These diagrams show the **target**, not what is deployed today. Each box is an ownership boundary, not a container.
Where the code does not match yet, there is a ticket.

The images live in one place: the app serves them at `/architecture/<file>`, and the **Development** page links to
each one (`mia/athena/app/client/public/architecture/`).

## Overview

| # | Diagram | What it fixes |
|---|---|---|
| 00 | [Overview (all six views)](../../../mia/athena/app/client/public/architecture/00-overview.webp) | The whole platform on one page |
| 01 | [System architecture](../../../mia/athena/app/client/public/architecture/01-system-architecture.png) | One owner per domain. Redis/Valkey is an optional cache, never canonical storage |
| 02 | [Redis: cache and data flow](../../../mia/athena/app/client/public/architecture/02-redis-cache-and-data-flow.png) | Event-driven updates plus cache-aside reads. A cache outage is not data loss. Stale inputs fail closed |
| 03 | [Desk vs personal trades](../../../mia/athena/app/client/public/architecture/03-desk-vs-personal-trades.png) | Desk approval means monitor, not trade. No broker order from Desk. P&L comes only from actual trades |
| 04 | [Cloud vs laptop deployment](../../../mia/athena/app/client/public/architecture/04-cloud-vs-laptop-deployment.png) | Independent cloud trading with a seven-day buffer. Laptop AIAD is optional. Never two canonical Kite writers |
| 05 | [Strategy research: validation and approval](../../../mia/athena/app/client/public/architecture/05-strategy-research-and-approval.png) | Automatic experiments are allowed. Only owner-approved, immutable configurations reach MIA |

## Detail views

| # | Diagram |
|---|---|
| 10 | [Platform: market data, research and AIAD](../../../mia/athena/app/client/public/architecture/10-detail-platform-data-research-aiad.png) |
| 11 | [MIA trading intelligence](../../../mia/athena/app/client/public/architecture/11-detail-mia-trading-intelligence.png) |
| 12 | [Redis: hit, miss, invalidation and outage](../../../mia/athena/app/client/public/architecture/12-detail-redis-hit-miss-invalidation.png) |
| 13 | [Desk and personal trades workflows](../../../mia/athena/app/client/public/architecture/13-detail-desk-vs-trades-workflows.png) |
| 14 | [Deployment: cloud, laptop, Redis, AIAD](../../../mia/athena/app/client/public/architecture/14-detail-deployment-cloud-laptop.png) |
| 15 | [Quantitative research pipeline](../../../mia/athena/app/client/public/architecture/15-detail-quant-research-pipeline.png) |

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
