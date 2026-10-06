# Remediation rules (6 Oct 2026, after the forensic audit)

Authority: the user decided (6 Oct) that the lead decides TECHNICAL correctness from evidence and primary sources and that the user decides products. Decisions D-001..D-010 in DECISION-LEDGER.md are approved. Verdict and defects: FINAL-VERDICT.md. Findings: MASTER-LEDGER.md. Tickets: docs/BOARD.md T-360..T-377.

Rules for every remediation agent (same checkout D:\Projects\MarketMind, branch product-review-2026-10; no worktrees, no branch switching):
- Touch ONLY the files in your assignment (plus new files and tests you create); other agents work in parallel on other files; re-read a shared file right before each edit; minimal diffs; never rewrite a whole file.
- No commits, pushes, deploys, restarts, Update/Repair; no Kite calls or logins; no .env/token reads; do not edit docs/BOARD.md or docs/audit/*.md (the lead does). You may add docs/designs/<ticket>.md.
- Safety rules stay: no order calls, no credential exposure, Telegram forwarding stays OFF, WAL+busy_timeout SQLite helper, logging via market_observability, demo data marked, local-only AI.
- Fail CLOSED for alert-quality checks (stale data, liquidity/spread, invalid levels, ban list, missing inputs): an unavailable check must block or demand an explicit typed reason: never pass silently.
- Verify market rules from primary sources and record the URL/date in the design note (D-004); never rely on the user's statements about the market.
- Every change has tests that FAIL on the old behaviour (write the failing test first; reproductions exist in docs/audit/2026-10/tools/<agent>/; reuse them as test fixtures where possible) and must not be derived from the production logic they test (use independent expected values).
- Run the tests of every area you touch and, once at the end, the broader suites: `wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests trade_tracker/tests insight_data/tests signal_engine/tests"`, athena tests, `node --test mia/tests/*.js`, client vitest the way scripts/release-gate.sh does, and the tests/e2e/*-ui.cjs scripts when you touch dashboard JS/CSS. Report failures outside your area without fixing them.
- LF line endings. Deadline as given in your assignment. Final report under 250 words: files changed, tests, what you did NOT do and why, what the lead must check.
