# MarketMind — instructions for all coding agents

**All development happens in this repository (`D:\Projects\MarketMind`) only** (user, 4 Oct 2026).

- `mia/` and `aiad/` are this project's own copies. Change, refactor and move code here.
- The original projects are frozen reference copies: never edit, commit, push or tag in
  `D:\Projects\Market Inteli Assist`, `D:\Projects\AIAD`, or the GitHub repositories
  `Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD`.
- One board for everything: `docs/BOARD.md` (owners Claude / Codex / User). Codex runs on its smallest model:
  give it only small tickets with named files, acceptance and a test command. The old trackers are history.
- Board discipline: every commit that starts, finishes or changes a ticket updates its row in `docs/BOARD.md`
  (status + commit) and runs `python scripts/board_summary.py` in the same commit. Finished tickets move to
  the Done table. Once per clone: `git config core.hooksPath .githooks` (pre-push reminder).
- AI providers (user, 4 Oct 2026): local Qwen first-class; Claude/Codex CLIs only on machines that opt in via
  `AIAD_ANALYSIS_PROVIDERS` (the RTX 5070 Ti analysis machine), evidence-only, never credentials, every answer
  labelled with its provider; goal is local-only (`docs/RTX5070TI_SETUP.md`). This supersedes MIA's old
  "AI explanation local only" rule for those machines only. AI never approves or executes trades.
- `main` = tested release, `develop` = integration branch. Deploy with `marketmind update` (see README).
- Project rules still apply inside the folders: `mia/AGENTS.md`, `mia/SKILL.md`, `mia/CLAUDE.md` (safety rules,
  service boundaries) and `aiad/AGENTS.md`; where they name `mia/docs/PROJECT_TRACKER.md`, use `docs/BOARD.md`. Their checkout/branch
  instructions that name the old folders or branches are superseded by this file.
