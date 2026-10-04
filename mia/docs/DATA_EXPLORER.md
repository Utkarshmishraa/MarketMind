# Data Explorer — user-facing evidence overview

The Athena Data page uses existing read-only metrics, knowledge, instrument-cache and daily-candle APIs. It does not query broker credentials or approve trades.

Implemented:

- Four pinned cards: research corpus, daily candle coverage, scanner universe and knowledge activity time.
- Overview with deterministic attention notes, observed source breakdown, endpoint response status and next-action links.
- Knowledge library with text filtering and explicit sample limit; existing knowledge-sync action.
- Daily candle sample with date ranges, symbol filtering and clearly labelled calendar age and sampled bar counts.
- Research search with symbol/source/time filters, excerpts and citation timestamps. Relevance is not trading confidence.
- Independent parallel source loading, changed-response state updates, visible-tab refresh every 30 seconds, retained data labelled potentially outdated after failures.
- Scoped responsive CSS, readable contrast, accessible labels, scroll-contained tables and keyboard focus indication.

Corrections: unavailable measurements no longer become invented zero counts; candle sample totals are not presented as whole-universe bar totals; chunk sizing is described in characters; last index observation is not source freshness; no-data markers and source errors are surfaced.

Verification: 59 frontend tests passed; production build/lint/type checking passed. Installed Edge checked four views at desktop and mobile widths without horizontal overflow or JavaScript errors. Only Athena frontend was restarted; concurrent Orchestrator work was preserved.

Scope remains a data-inspection workflow. Full generative grounded chat, retrieval evaluation, durable review/report ingestion and historical revision storage remain tracked in MIA_IMPLEMENTATION_PLAN.md. Counts and API availability do not establish strategy accuracy.
