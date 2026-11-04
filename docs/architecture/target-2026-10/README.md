# MarketMind target architecture (owner, 21 Oct 2026)

**The reference for every board meeting and review meeting.** Every ticket, design and PR is cross-checked against
the rules below and the owner's full specification, [MASTER-SPEC.md](MASTER-SPEC.md).

The target is written in [MASTER-SPEC.md](MASTER-SPEC.md) and the rules below. The hand-drawn target pictures of
21 Oct were deleted on 1 Nov (owner: they used retired names and a Redis cache judged not needed); what runs today is
drawn from the code on the Development page (Architecture) and in `docs/ARCHITECTURE.md`. Where the code does not
match the target yet, there is a ticket (table at the end).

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
| 03 | Desk shows system alerts only | Done (owner 4 Nov): the outside-call watchlist and its comparison are retired; the Desk holds MarketMind's own ideas and alerts only | — |
| 03 | No external forwarding | Done: no forwarder code; release mode says `sends_telegram: false` | — |
| 03 | One Desk-to-trade link | Open: the idea match (T-2512) is the one link; the old Tracker link waits to be retired | T-1044 |
| 03 | Advice kept apart from trade facts | Open | T-2591 |
| 03 | One alert view-model, one `/monitor` poll per tab | In review: one `monitor` dataset per tab (view=alerts, view=desk while the Desk or Charts list is drawn; view=dashboard deleted) and `core/web/lib/alert-view.js` | T-2592 |
| 04 | One live Kite writer across machines, seven-day buffer | Open, blocked until the cloud move (after 15 Nov) | T-1191 |
| 04 | Every service has limits; capture keeps its share | Partly: memory limits set; on-demand tiers open | T-1172 |
| 04 | Service token on every write | Done: writes need the token and come from this PC | — |
| 05 | Promotion only with the owner's approval per family | Done: certified + owner-approved in `strategies.yaml` | — |
| 05 | Holdout never reused | In review | T-1155 |
| 05 | Past lot sizes and fees for old trades | Fees in review; lot sizes open | T-1157, T-1192 |
| 05 | Trading constants in code are in the registry | In review: `code_constants` covers ideas, trades and market-data; guard `tests/ops/architecture/test_t2594_trading_code_constants.py` | T-2594 |
| Logs | Gate PASS/BLOCK and Desk approve/reject log lines | Open | T-2593 |
| Runtime | Ideas memory growth re-measured | Open | T-2595 |
