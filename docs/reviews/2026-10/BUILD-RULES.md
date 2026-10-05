# Build rules for the single PR (branch `product-review-2026-10`) — binding for every build agent

Lead architect / integrator: Claude (lead session). User mandate 5 Oct 2026: review first, then build everything
at once and deliver ONE pull request; core robustness first; every change has a recorded reason.

1. Work only in `D:\Projects\MarketMind` on branch `product-review-2026-10`. Never switch branches, never create
   worktrees. **Do not commit, push, deploy, restart/stop/signal services, or edit `docs/BOARD.md`** (the scribe
   owns the board; the lead commits). Never log in to Kite or call order APIs; never read `.env*`/token files.
2. Read `CLAUDE.md`, `AGENTS.md`, `SKILL.md` and the review reports named in your task (they carry file:line
   evidence) before editing. Every change must trace to a finding id / ADR / requirement — put it in a code comment
   only where the reason is not obvious, and list finding → change in your final report.
3. **File ownership:** edit only the files your task lists as yours. Several agents work in this checkout at once.
   If you must touch a shared file (`mia/orchestrator/api.py`, `mia/orchestrator/ideas/router.py`,
   `mia/orchestrator/inbox.py`, `mia/orchestrator/dashboard/index.html`, `scripts/marketmind.sh`,
   `scripts/install-suite.sh`, `mia/config/*.yaml`, `docs/OPERATIONS.md`): re-read it immediately before each
   edit, make the smallest possible edit with the Edit tool (never rewrite the file), and say so in your report.
   Prefer new modules/files over growing shared ones (e.g. a new FastAPI router module included with one line).
4. **No trading-value changes**: do not change thresholds, levels, limits or strategy parameters in
   `mia/config/*.yaml` (new keys for new mechanisms are allowed, defaulting to current behaviour). Exception:
   R-083 (user decision: never tighten stops to fit the budget). Backtest gate stays `shadow`; Telegram stays off.
5. Nothing hardcoded (config/env with documented defaults); fail closed; decision support only; logging through
   `market_observability`; SQLite through the existing connect helpers (WAL + busy_timeout) with idempotent
   migrations that never delete evidence; LF for py/js/sh/md/yaml, CRLF for ps1/cmd; new shell scripts need +x
   (report them).
6. Tests are mandatory for every behaviour change. Run in WSL:
   `wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests trade_tracker/tests insight_data/tests"`;
   Athena: `cd /mnt/d/Projects/MarketMind/mia/athena/app/ai && /opt/marketmind/mia/.venv/bin/python -m pytest tests -q -p no:cacheprovider -k "not native_windows"`;
   client vitest on a temp copy with per-entry links to `/opt/marketmind/mia/athena/app/client/node_modules`
   (see `scripts/release-gate.sh`); `node --check` for dashboard JS.
   Other agents are editing concurrently: a failure in a file you did not touch may be theirs mid-edit — re-run
   once after a minute, then report it rather than "fixing" their code.
7. The deployed services on this machine run the OLD code from `/opt/marketmind`; do not rely on them reflecting
   your changes. For runtime checks start a throwaway instance on a spare port with a temp DB (no Kite), and
   kill it afterwards.
8. Final report (under 450 words): files changed (new/modified), finding → change map, test counts, anything you
   deliberately did not do and why, anything the lead must verify in a browser or on the live machine.
