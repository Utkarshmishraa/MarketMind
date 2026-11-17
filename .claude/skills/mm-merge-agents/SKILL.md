---
name: mm-merge-agents
description: Bring finished subagent or Codex worktree branches into develop safely (review, merge, targeted tests, board, cleanup). Use when one or more agent branches report done.
---

# Merge agent branches

## Steps
1. List them: `git worktree list`, then `git log --oneline develop..<branch>` for each. Check each branch's base:
   agents sometimes start on `main`; a branch must sit on current `develop` (rebase only your own agent branch, never
   Codex's).
2. Every hand-back must carry `GUARDS PASSED <sha>` for the branch's head commit (T-1704: `scripts\mm.ps1 guards
   <worktree>` runs the guard manifest `tests/guards.txt` on that commit's LF archive in /dev/shm). No line, a FAILED
   line or a different sha: run `scripts\mm.ps1 guards <worktree>` yourself before merging; never merge on a failure.
   T-4049: and `PRECHECK PASSED <sha>` for the same head (`scripts\mm.ps1 impact <worktree>`: the release gate's own
   runner on the branch's diff since what runs live); missing or FAILED: run it yourself, never merge on a failure.
   Read the hand-back critically: "fails on old code" claims, where the tests ran (Windows Python is not WSL), files
   outside the agent's lane, and board files touched (agents must not touch `docs/board.*`).
3. Review each diff with `/code-review` (high for services, money, alerts; medium for docs and tests). Fix the findings
   or send them back to the agent before merging.
4. Merge one branch at a time into `develop` in the main checkout (`git merge --no-ff <branch>`, message names the
   tickets). Resolve conflicts by reading both sides; shared files (`service.py`, `desk-model.js`) get extra care.
5. After all merges: the targeted suites of every changed area in WSL (`mm-wsl-tests`), `scripts\mm.ps1 guards` on the
   merged develop (the dev gate's architecture lane: the whole guard manifest), and `bash scripts/cleanup-check.sh` from
   Git Bash.
6. Board: `python scripts/tasks.py update T-xxxx --status "IN REVIEW; <merge sha> ..."` for each ticket, plus new
   tickets for follow-ups the agents named. Commit `docs/board.json` and `docs/BOARD.md` by explicit path.
7. Cleanup: remove each merged worktree (`git worktree remove`) and delete its branch (`git branch -d`). Never
   `stash`, `reset` or `checkout` over another agent's work; never prune Codex worktrees from WSL.
8. Then deploy with `mm-deploy`.
