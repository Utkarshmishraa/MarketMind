# ARCHIVED — not served (T-899, 17 Oct 2026)

This folder is a copy of a friend's market-insight site ("mybullandbear"). Its wording and verdicts were never
verified against primary sources (audit T-894: docs/reviews/2026-10/insight-audit-and-redesign-2026-10-17.md found
claims such as "CERTAINTY / High Conviction", "AI Top Picks" and "Institutional Smart Money" that MarketMind does not
support). It is no longer installed or probed by any launcher (bootstrap-wsl.sh retires the mia-insight unit).

Market Insight lives in the client at /market-insight (verified and corrected in T-898, redesigned in T-895).

Only `lightweight-charts.js` here is still used: the Orchestrator serves it for the Desk chart. Do not delete it
without moving that route first. Nothing else in this folder may be served or copied into the product.
