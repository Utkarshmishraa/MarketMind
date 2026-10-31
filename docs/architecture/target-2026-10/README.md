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

## Gap audit and plan (21 Oct 2026, night)

Five read-only reviews compared the code at `1929506f` against the spec, one per domain. Evidence (file:line) is in the
board tickets. Existing tickets are referenced, not duplicated. "Owner" means the step needs the owner's yes (spec
Stage 4: removing a working feature, an ownership move with production impact, security exposure, or a policy change).

### What already matches the target
- **Kite access.** One WebSocket owner (signal engine) and one market-data REST gateway (insight-data :8004). Account
  calls go only through the server. One shared rate limiter.
- **No order path anywhere.** AI is evidence-only: it never approves, sizes or executes, and every decision is final
  before AIAD sees it. MIA trades with AIAD off.
- **Personal Trades** is built only from fills (FIFO), and no idea data leaks into personal P&L.
- **Costs** have one source (`costs.yaml`) and one formula (`option_charges.py`).
- **Configuration.** The registry covers every YAML setting. Nothing promotes a strategy into config by itself.
- **Docker logs** use one plain-text format.

### Gaps, by architecture view

| View | Gap | Severity | Ticket |
|---|---|---|---|
| 01 One owner per domain | Candles built in 4 places; indicator maths in about 9 copies (one in the browser) | P1 | One candle owner (owner); T-958 extended |
| 01 | A second risk gate and sizing engine in the server (`fno_risk_gate.py`, `position_sizing.py`) | P1 | Retire the server risk gate and sizing (owner) |
| 01 | Three schedule sources (scheduler loop, `batches.yaml`, leftover systemd/Windows tasks). AIAD intake may not run under Docker | P1 | T-1162; AIAD intake under Docker |
| 01 | Five old page versions still reachable with `?x=v1`. Docs still describe WSL/systemd | P2 | Retire v1 pages (owner); source-of-truth registry |
| 02 Cache | No duplicate-safe cache for candle history; every consumer re-requests the same windows | P2 | History cache with single-flight in insight-data |
| 02 | Ticks dropped on queue overflow raise no gap event | P1 | Overflow → gap event → refill |
| 02 | An option chain says LIVE if any one quote is fresh | P2 | Per-row freshness; stale chain labelled STALE |
| 02 | Redis/Valkey **not justified yet**: the cost is duplicate fetching, not slow reads. Re-measure after the steps above | — | none until measured |
| 03 Desk vs trades | Desk shows the owner's own positions; approval means "waiting for your buy" (owner-approved R-074, which conflicts with the target) | P1 | **Owner decision**: Desk = system alerts only |
| 03 | Telegram forwarding is live code behind one switch (OFF) | P1 | Guard test now; remove forwarder (owner) |
| 03 | Desk-to-trade link stored in three places; a time match counts as a link | P2 | One association (INFERRED/CONFIRMED) in T-1044 |
| 03 | Advisory levels stored with fill facts; no supported/contradicted assessment | P2 | Split advice storage; trade evidence state |
| 03 | Alert rules copied in three browser places; up to three polls of `/monitor` per tab | P2 | One alert view-model, one poll |
| 04 Cloud / laptop | Nothing stops two "live" machines writing Kite data. No seven-day buffer queue | P1 (blocked to 15 Nov) | Single live-writer lease (owner, after 15 Nov) |
| 04 | Web, server, signal engine and AI have no limits; nothing reserves memory or CPU weight for capture | P1 | T-1172 extended |
| 04 | `MARKETMIND_API_TOKEN_REQUIRED` is read by no code. Mutating routes accept any caller on the backend network | P1 (P0 before cloud) | Service token (owner); honest contract test now |
| 05 Research | A CERTIFIED backtest cell would become ELIGIBLE with no owner sign-off once the gate switches to enforce (dormant: shadow) | P1 | T-1152: approval reference per cell |
| 05 | The one-time holdout is reused by every config change | P1 | T-1155 |
| 05 | No single strategy registry; versions are hashes of mutable YAML | P1 | T-1152 |
| 05 | Today's lot sizes used in 10-year MODELLED trades; today's fee rates for past years | P2 | Historical lot sizes; T-1157 |
| 05 | Trading constants in code are outside the settings registry | P2 | Registry guard for trading constants |
| Logs (spec 16) | No log line for gate PASS/BLOCK with reason, strategy or policy version, or for Desk approve/reject | P2 | Decision and Desk log lines |
| Runtime | Decisions service memory rose from a 432 MiB median to 1.3 GB over 14–21 Oct | P2 | Investigate growth before the new 2.7 GB limit bites |

### Order of work
1. **Safe now** (tests, read-only, no behaviour change for trading):
   - history cache with single-flight;
   - gap event on overflow;
   - per-row chain freshness;
   - guard tests:
     - no forwarding;
     - no new indicator, risk-gate or calendar copies;
     - trading constants in the registry;
     - honest token flag;
   - decision and Desk log lines;
   - one alert poll per tab;
   - source-of-truth registry;
   - decisions-service memory investigation;
   - AIAD intake under Docker.
2. **Owner decisions next:**
   - Desk = system alerts only (reverses R-074);
   - remove the Telegram forwarder;
   - one candle owner;
   - retire the server risk gate and sizing;
   - retire v1 pages;
   - service token;
   - an approval reference per CERTIFIED cell.
3. **After 15 Nov (cloud move):** live-writer lease, seven-day buffer, per-host Kite redirect.
