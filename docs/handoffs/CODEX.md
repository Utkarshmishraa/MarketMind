> **Superseded 8 Oct 2026 by `docs/CODEX-ONBOARDING.md`.** Codex never commits and never edits the board; only the lead does. Kept for history.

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

## Queue (reset 5 Oct 00:40 IST by Claude after Codex's session expired) — start at 1, do not resume old work
Claude finished your in-flight T-160 (your isolation change was kept and committed with credit; 5 green runs).
1. **Re-check T-020, T-146** (your findings fixed in `c2c0e1f` / the T-152 commit) and **T-089** (`da2232f`). Read-only.
2. **T-147** — return only `apiKeyHint` from Athena's Kite status (small).
3. **T-161 / T-162 / T-163** — Insight header label, stale `expiry_rule`, `marketmind smoke` (all small).
4. **T-170** — rare duplicate-Kite-fetch flake in `test_market_data.py` (the one you spotted).
5. **T-151**, **T-156**, **T-083**.
**5 Oct 03:50 — Codex unavailable: the user reassigned all pending independent reviews to Claude (separate
Claude review agents, recorded as such on the board, never as Codex). Item 6 below is done; items 1-5 (Codex's own
tickets T-147, T-151, T-156, T-161, T-162, T-170, T-177, T-083, T-072, T-018) stay with Codex.**
6. ~~**Independent reviews (added 5 Oct 02:30 by Claude, read-only; one verdict line each in the ticket row:
   APPROVED / APPROVED WITH NOTES / BLOCKED — reason):** T-180 (`c67d36c`, replay sessions), T-176 (Athena demo
   F&O endpoints now UNAVAILABLE), T-175 (`b6ff857`, per-story news validation), T-172 (`scripts/verify.py`,
   `scripts/marketmind.sh` rollback), T-179 (`mia/orchestrator/dashboard/ideas-view.js` approval cards; limits must
   come from `/api/orchestrator/ideas/config`, never literals). These cannot move to DONE without your review.~~ Done by Claude review agents (see board).
Before any commit: run the ticket's tests, commit only your files, update the ticket row, `python scripts/board_summary.py`.
Nothing is deployed during market hours (09:00–15:35 IST) unless something is already broken.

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
