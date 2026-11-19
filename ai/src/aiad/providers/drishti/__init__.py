"""Drishti (Manasija) market-intelligence provider (T-4117): the ONE guarded client of a paid, credit-billed API.

Every billable call is priced from the published cost table (costs.py) before it is sent, its estimate reserved
atomically across threads and processes (reserve.py, BEGIN IMMEDIATE) against the run budget, the daily cap and the
reserve floor, sent once (never retried), written to the append-only credit ledger (store.py) and answered from the
answer cache the next time (0 credits). The live balance is read first (free `/v1/account/usage`) and the lower of
Drishti's figure and our ledger's is used; without it nothing that costs credits is sent. Unknown outcomes are matched
against Drishti's own ledger (reconcile.py, free). Free routes are never stopped by a credit limit.

Rewritten from the v2 POC (D:\\MarketMind-v2\\core\\providers\\drishti, owner 19 Nov 2026: fold v2 into this app) to
this repository's plumbing: logging through the service's shared logging (aiad.central_logs), SQLite through
aiad.knowledge.store.connect_db (WAL + busy_timeout), values in core/config/settings_registry.yaml.
"""
