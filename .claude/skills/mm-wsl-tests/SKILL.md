---
name: mm-wsl-tests
description: Run MarketMind tests in WSL the way that works on this PC (pytest, node, Vitest, Playwright, precheck, gate). Use before any test run, when a WSL command fails for an environment reason, or when a worktree cannot be tested from WSL.
---

# Running MarketMind tests in WSL

The commands themselves live only in `docs/COMMANDS.md` ("Tests", "Which shell runs what", "Known problems"). Read
that section first; this skill is the order of work and the traps, not a second command list.

## Steps
1. Pick the smallest suite that covers the change (the ticket's test file, then its folder). The full gate runs once
   per release (`scripts/run-gate.sh`), never while building.
2. Run from PowerShell as `wsl.exe -d Ubuntu-22.04 -u root -- ...`. Anything with a pipe, `$`, quotes or more than one
   command goes into a script file in the session scratchpad, run through `scripts/wsl-run.sh` (CRLF fix).
3. Always `TMPDIR=/dev/shm` (only the tests' small temp files) and the venv `/opt/marketmind/mia/.venv/bin/python`.
4. Copy any result you need to a Windows path inside the same script: `/dev/shm` is lost when WSL idles.
5. Report pass/fail counts with the exact command.

## Traps
- Windows has Python: call `python` (3.10) or `.venv-win\Scripts\python.exe`. `python3` is the Microsoft Store stub and
  runs nothing, so never conclude "no Python" from it, and never hand-edit generated files (docs/BOARD.md, board.json)
  instead of running `python -X utf8 scripts/tasks.py ...`.
- Never run test suites or builds straight from `/mnt/d` or `/mnt/c` when several run at once: WSL reads the Windows
  drive through `wslservice`, and on 23 Oct parallel runs held the disk at 97 % (~425 MB/s) while CPUs sat half idle.
  Copy the tree to `/var/tmp` (disk; owner 11 Nov 2026: never a copy in `/dev/shm`, it is the VM's RAM) (tar without node_modules/.next; node_modules come from `nm_for` in
  `scripts/nm-cache.sh`, never a hand link to `/opt`), run there, delete the copy after.
- A Windows-created worktree (`.claude/worktrees/...`, Codex worktrees): WSL git cannot read its `.git` pointer.
  Pytest on plain files still works by path; anything that needs git (precheck, cleanup-check) uses the bridge in
  COMMANDS.md ("Windows-native task worktree") or runs from the main checkout after the merge.
- `test_t229 ... lf_endings` fails from `/mnt/d` checkouts with CRLF working copies and passes inside the gate. Not a
  regression unless that file is in the diff.
- Market hours (08:15-15:45 IST, trading days): targeted tests only, at `nice -n 10`; no gate, no builds, no load tests.
- One gate at a time; timing tests fail under extra load.
- A command that fails for an environment reason: add a line to COMMANDS.md "Known problems" and fix `scripts/mm.ps1`
  in the same commit, as that section says.
- Blocked or unexplained failure: give the raw output to a fresh expert agent before patching (owner, 23 Oct).
