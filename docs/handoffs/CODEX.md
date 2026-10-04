# Codex handoff — small tickets (MarketMind `docs/BOARD.md`)

Codex runs on its smallest model with tight limits, so each ticket here is small and self-contained.
Rules for every ticket:
- Work in `D:\Projects\MarketMind` on branch `develop` only. Never touch `D:\Projects\Market Inteli Assist` or `D:\Projects\AIAD`.
- Change only the files named in the ticket. If something else seems needed, stop and write a note on the board instead.
- Never call `place_order` / `modify_order` / `cancel_order`; never print or commit secrets.
- Run the ticket's test command; paste the last lines of output into the board row; set the status to IN REVIEW.
- One commit per ticket, message starting with the ticket ID; in the same commit update the ticket row in
  `docs/BOARD.md` and run `python scripts/board_summary.py`. Claude reviews.

Run tests inside WSL, for example:
`wsl -d Ubuntu-22.04 -- bash -c 'cd /mnt/d/Projects/MarketMind/mia && PYTHONDONTWRITEBYTECODE=1 /opt/mia/.venv/bin/python -m pytest orchestrator/tests -q -p no:cacheprovider'`

## Queue (updated 4 Oct 23:25 IST by Claude) — work top to bottom
1. **Independent reviews (read-only, one row each; write APPROVED / APPROVED WITH NOTES / FINDING in the row):**
   T-020 (risk: `git show ee3a4c0 3bb8c0c`), T-155 (AIAD credential rule `1a99b9b`), T-154 (Athena 500 sweep `9847864`),
   T-157 (Kite facts + expiry rules `b24eee3`), T-146 (lot sizes `4056e01`), T-089 (cross-site guard), T-104 (AI move),
   T-130, T-114, T-102. Safety first: T-020, T-155, T-089.
2. **Re-check T-020 and T-089** — your findings are fixed in `c2c0e1f` and `da2232f`.
3. **T-147** — return only `apiKeyHint` from Athena's Kite status (small).
4. **T-160 / T-161 / T-162 / T-163** — flaky test, Insight header label, stale expiry_rule, `marketmind smoke` (all small).
5. **T-151** — remove the `_zerodha_credentials` wrapper (small).
6. **T-156** — AIAD `detach` + Repository default project (small).
7. **T-083** — Kite secret out of localStorage.

Done: T-087, T-110, T-115, T-125, T-071 (all approved). Thank you — the T-110 and T-139 findings were real bugs.

## T-087 — SQLite busy_timeout (DONE 4 Oct)
Files: `mia/orchestrator/storage.py` (`Repository.connect`), and the storage helpers found by
`grep -rn "sqlite3.connect" mia/orchestrator mia/trade_tracker mia/telegram_bot` (skip tests).
Change: after each connect, `connection.execute("PRAGMA busy_timeout = 30000")` (WAL is already set in Repository).
Test: `python -m pytest orchestrator/tests trade_tracker -q -p no:cacheprovider` from `mia/` → all pass.

## T-110 — four long-failing Athena tests
Files: only the tests and, if the fixture is the problem, the test fixtures:
`mia/athena/app/ai/tests/test_signal_calibration_service.py` (2 tests: missing `strategy_name` column),
`tests/test_holding_analysis_backtest_metrics.py` (expects 1.67, gets 2.0 — decide whether the test or the metric is wrong; if the metric, stop and note it on the board),
`tests/test_universe_sync_route.py` (needs the `ticker_universe` table created in its fixture).
Test: from `mia/athena/app/ai`: `python -m pytest tests -q -p no:cacheprovider -k "not native_windows"` → 0 failed.

## T-115 (DONE 4 Oct) — review Claude's T-104 web-client changes (read-only, no edits)
Files to read: `mia/athena/app/client/components/ResearchWorkspace.jsx`, `components/MarketResearchPanel.jsx`,
`app/chat/page.jsx`, `lib/aiad.js`, `lib/api-client.js`. Check: dead imports or state, broken links, keyboard access,
anything still calling removed `/api/ai/*` or `/api/knowledge/{documents,metrics,search}` routes.
Output: findings as new board rows (one per finding) or "no findings" in the T-115 row.

## T-083 — Kite API secret out of browser localStorage
Files: `mia/athena/app/client/app/settings/**` and `mia/athena/app/client/app/kite-callback/**` only
(find with `grep -rn localStorage mia/athena/app/client/app`). The secret must never be written to
localStorage/sessionStorage; keep only what the callback needs that is not secret, and let the server side hold the secret.
Test: `grep -rni "secret" ` over those files shows no storage writes; `npx next build` from a copy passes (ask Claude to run the build if your limits are tight).
After deploy the user rotates the secret (T-113).
