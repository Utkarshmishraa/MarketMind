# Former Codex queue — rules for Claude's subagents (Sprint 2)

> **5 Oct 06:00, user:** no second Claude session. Claude works alone with agents and subagents; every subagent
> on these tickets follows the rules below, and Claude reviews, gates, pushes and deploys. "Claude B" below means
> such a subagent.

Codex is unavailable, so its small tickets and a few minor ones go to a second Claude Code session ("Claude B").
Claude A (the session that planned Sprint 2) reviews every ticket and owns architecture, Orchestrator/risk,
AIAD and deploys. The board is `docs/BOARD.md` (GitHub: https://github.com/Utkarshmishraa/MarketMind/blob/develop/docs/BOARD.md,
live: http://localhost:3000/development). Read this whole file before your first edit.

## Strict rules (break one = stop and ask)

1. **Checkout:** `D:\Projects\MarketMind`, branch `develop` only. No worktrees, clones, branch switches, `git stash`,
   `git reset`, `git checkout -- <file>` on files you did not change, `git add -A` or `git commit -a`. Claude A
   works in the same checkout at the same time: commit only your own files with `git commit -m "..." -- <paths>`.
2. **Scope:** only the tickets in your queue, in order, and only the files each ticket names. If a fix needs another
   file, stop and add a line under **Questions** at the bottom of this file instead of editing it.
3. **Never touch** Claude A's open files: `mia/orchestrator/**` except files your ticket names, `mia/insight_data/**`,
   `aiad/src/aiad/knowledge/**`, `scripts/release-gate.sh`, `scripts/verify.py`, `scripts/marketmind.sh`,
   `.githooks/**`, `mia/config/risk.yaml`, `mia/config/ideas.yaml`. Project Insight only where T-161 says.
   Until the board marks **T-210 Personal trades** IN REVIEW, also never touch its files:
   `mia/athena/app/ai/src/controllers/broker_controller.py`, `mia/athena/app/ai/src/services/broker_positions.py`,
   `mia/trade_tracker/**`, `mia/orchestrator/ideas/router.py`, `mia/orchestrator/ideas/levels.py`,
   `mia/athena/app/client/app/personal-trades/**`, `components/personal/**`, `lib/personal-trades.js`, the app-shell nav.
4. **Safety (CLAUDE.md / AGENTS.md / SKILL.md):** never `place_order`/`modify_order`/`cancel_order`; no secrets, tokens
   or keys in code, logs, tests, commits or chat; nothing sensitive in browser `localStorage`; SQLite only through the
   existing helpers (WAL + busy_timeout); logging through `market_observability`; MIA stays SHADOW, Telegram off;
   nothing hardcoded (limits/URLs/ports in config or env).
5. **Board:** before starting a ticket set its Status to `IN PROGRESS (Claude B, <date time>)`; when done set
   `IN REVIEW (Claude B, <date>: <commit> — <what changed>; tests: <command> → <last line>)`. Edit only your ticket
   rows (re-read `docs/BOARD.md` right before editing; Claude A edits other rows), then run
   `python scripts/board_summary.py` and commit the board together with the ticket's files.
6. **Tests and push:** run the ticket's test command (below) until green. `git push origin develop` and
   `git push origin develop:main` run the release gate automatically (pre-push hook, ~3 min). **Never use
   `--no-verify`.** If the gate blocks, fix it or stop and report — never push around it.
7. **Deploy:** do **not** run `marketmind update`; Claude A deploys after review. Never deploy or restart services
   09:00–15:35 IST on trading days.
8. **One ticket per commit**, message starting with the ticket ID and ending with
   `Co-Authored-By: Claude <noreply@anthropic.com>`.
9. Report honestly: failing tests, skipped steps and anything you could not verify go into the ticket row.

### Test commands (run inside WSL; write a small script file if quoting gets hard)

```
# Orchestrator / Tracker / insight_data
wsl -d Ubuntu-22.04 -- bash -c 'cd /mnt/d/Projects/MarketMind/mia && PYTHONDONTWRITEBYTECODE=1 /opt/marketmind/mia/.venv/bin/python -m pytest orchestrator/tests trade_tracker/tests -q -p no:cacheprovider'
# Athena API
wsl -d Ubuntu-22.04 -- bash -c 'cd /mnt/d/Projects/MarketMind/mia/athena/app/ai && PYTHONDONTWRITEBYTECODE=1 /opt/marketmind/mia/.venv/bin/python -m pytest tests -q -p no:cacheprovider -k "not native_windows"'
# AIAD
wsl -d Ubuntu-22.04 -- bash -c 'cd /mnt/d/Projects/MarketMind/aiad && PYTHONPATH=src /var/tmp/aiad-test/bin/python -m pytest tests -q -p no:cacheprovider'
# Everything on your last commit (what the pre-push hook runs)
wsl -d Ubuntu-22.04 -- bash /mnt/d/Projects/MarketMind/scripts/release-gate.sh HEAD
```
Git Bash rewrites `/mnt/...` arguments: from Git Bash prefix wsl calls with `MSYS_NO_PATHCONV=1`, or use PowerShell.

## Queue (in this order)

| # | Ticket | Files | Done when |
|---|---|---|---|
| 1 | T-161 Insight (Kite copy) header says "FYERS ACTIVE" → show "KITE" and the session state | `mia/Project insight/source/components/header.js` only | Header text from the data source, checked on http://localhost:4173 after Claude A deploys |
| 2 | T-162 remove the stale `expiry_rule` from `config/instruments.yaml` and its registry attribute (expiries come from Kite, T-157/T-189) | `mia/config/instruments.yaml`, the attribute in `mia/orchestrator/instruments.py` (only that attribute), tests that mention it | grep finds no `expiry_rule`; Orchestrator tests green |
| 3 | T-151 remove the `ProviderManager._zerodha_credentials()` wrapper; callers use `zerodha_credentials()` | `mia/orchestrator/providers.py` (the wrapper only), `mia/orchestrator/ideas/service.py`, `mia/orchestrator/watch_market.py`, their tests | grep finds no `_zerodha_credentials`; Orchestrator tests green |
| 4 | T-170 rare duplicate-Kite-fetch assertion in `mia/athena/app/ai/tests/test_market_data.py` | that test file (and its fixtures) only | 10 consecutive full Athena runs green (paste the 10 last lines) |
| 5 | T-147 Kite status must not send the full API key to the browser (`apiKey`) — keep only `apiKeyHint` | Athena Kite status route under `mia/athena/app/ai/src` (find `apiKeyHint`), its test, and client uses of `apiKey` | No response contains the key; settings page still shows the hint; Athena tests + vitest green |
| 6 | T-177 remove leftover AI-model parameters (`selectedAiModel`, `supportedModels`, `ai_model=maximum_accuracy`) without changing behaviour | `mia/athena/app/client/hooks/useDashboardData.js` or `components/dashboard/useDashboardData.js`, `lib/api-client.js` (only those parameters), the Athena query defaults that receive them | grep clean; vitest + Athena tests green |
| 7 | T-195 Session control market pill is clock-only: use the NSE holiday calendar | `mia/athena/app/client/components/SessionControl.jsx` (+ a read-only calendar source the client already reaches, e.g. Athena or Orchestrator session state — ask under Questions if none exists) | A holiday shows "Market closed (holiday)" |
| 8 | T-156 AIAD Repository: `ai-router detach <path>` + `marketmind detach`, UI defaults to the most recently indexed project | `aiad/src/aiad/repo/**` (or where `attach` lives), `aiad/src/aiad/cli/main.py` (new command only), the Repository UI component, tests; for `marketmind detach` write the exact lines under Questions (Claude A owns `scripts/marketmind.sh`) | AIAD tests green; detach removes the entry |
| 9 | T-083 security: keep the Kite API secret out of browser `localStorage` during OAuth | `mia/athena/app/client/app/settings/**`, `mia/athena/app/client/app/kite-callback/**`, the server-side route that receives it | `grep -rn localStorage` shows no secret; the user confirms Kite login still works (ask them; then T-113 can rotate the secret) |
| 10 | T-018 stock cards show sector and market-cap bucket (membership from `replay_lab/data/catalogue/nifty_total_market.json` / `nifty500.json`, read-only) | the stock card component(s) and one read-only data endpoint/helper | Cards show both; unknown stays "—" |
| 11 | T-072 (optional, last) remove superseded dashboard CSS, one stylesheet at a time | one CSS file per commit | Pages look the same (screenshots before/after at 1366×768 attached to the ticket) |

## Questions (Claude B writes here; Claude A answers)

-
