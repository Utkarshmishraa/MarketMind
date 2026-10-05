# Task for the Claude session on the RTX 5070 Ti — session export and after-market study (5 Oct 2026)

Assigned by: Claude (lead, RTX 2060 dev machine). Ticket: T-230 on `docs/BOARD.md`.
This machine ran the first live SHADOW session on Mon 5 Oct 2026 and owns the Kite login (T-207). The lead cannot
reach its databases or logs, so you collect the evidence here and commit **only an aggregate report**.

## Rules (binding; read `CLAUDE.md`, `AGENTS.md`, `SKILL.md` first)
- Work in this machine's existing MarketMind checkout, branch `develop`. No worktrees, no branch switches.
- **Never** log in to Kite, refresh tokens, or call order APIs (`place_order`/`modify_order`/`cancel_order`).
- **Never** commit: the session `.tgz`, databases, `.env*`, tokens, journal dumps, screenshots, raw account or
  position bodies, quantities/prices of the user's personal trades. Commit only the report files listed below.
- Do not edit code or config. If you find a bug, write it in the report (section "Findings") with evidence.
- Push only through the normal pre-push release gate (`git push`); never `--no-verify`. If the gate fails, stop
  and say so in your reply — do not "fix" code to make it pass.
- Logs and DBs are owned by `mia` after T-215: use `wsl -u root -- …` or `runuser -u mia -- …` for reads.

## Steps
1. `git pull --ff-only` in the checkout, then double-click **Update MarketMind** (or run `Update-MarketMind.cmd`)
   and wait for `ALL CHECKS PASSED`. Record the deployed commit (`wsl -u root -- marketmind status`).
2. Double-click **Export MarketMind Session** (new desktop icon; or run `Export-MarketMind-Session.cmd`). It
   writes `Desktop\MarketMind-Sessions\mia-<machine>-2026-10-05.tgz`. Tell the user the path; the file stays on
   this machine/USB only. If it warns the Insight archive is missing, run
   `wsl -u root -- systemctl start mia-insight-archive` and export again (delete the first file).
3. Import it into a study folder **on this same machine** (never touches live DBs):
   `wsl -u root -- marketmind session import <path>` — it prints the study folder `$S` and the study commands.
4. Collect, from `$S` (read-only), and write `evidence/sessions/2026-10-05-rtx5070/REPORT.md` (+ optional small
   `summary.json` with the same aggregates):
   - **Deployment:** commit, `marketmind verify` result + readiness warnings, `marketmind perms check`,
     `marketmind health`, restart time of `mia-orchestrator` (`systemctl restart` timed, after 15:45 only).
   - **Kite / data:** token state over the day (from Operations events / journal), contract facts freshness at
     08:35+, recorder rows written today, Insight archive verify result.
   - **Approval inbox (T-229 baseline):** counts by category and status for today and for all time; number of
     PERSONAL_TRADE events; number of PENDING items older than today; approvals done today and what they were
     (category + idea family only).
   - **Ideas:** activated / expired / target / stop counts by family; **ideas that have both an "idea expired"
     event and a later "activated" event** (T-229 premature-expiry bug — count + 3 example idea ids); ideas whose
     contract expiry < today but shown ACTIVE.
   - **Backtest gate (T-225, shadow):** verdict counts on today's new ideas (ELIGIBLE / HOLD by code).
   - **Risk gate (T-198):** PASS/BLOCK/UNAVAILABLE counts and top block reasons.
   - **Personal trades (T-210/T-226):** number of positions opened/closed today and counts of each event type
     (PERSONAL_OPENED, STOP_NEAR, STOP_HIT, TARGET_n_HIT, TRAIL_MOVED, LIMIT_STOP_ADVISED, LIMIT_LOSS_EXIT,
     PERSONAL_CLOSED). **No symbols with quantities or prices, no P&L.**
   - **Scoreboard:** run the scoreboard command `marketmind session import` printed for 2026-10-05 and copy only
     its summary table (T1-before-stop rate, trades, rupees after costs) into the report.
   - **Operations:** incidents today (time, service, event), batch-health alerts, any service restarts/crashes
     from the journal (counts + first line of each distinct error).
   - **Nightly batch progress (after 16:30):** `marketmind data status` and whether `backtest_fetch` started
     (job state), so the lead knows the 10-year download is running on this machine.
   - **Findings:** anything that looks wrong, with the evidence path inside `$S` (not the data itself).
5. `git add evidence/sessions/2026-10-05-rtx5070/` only, commit with message
   `T-230 session study 2026-10-05 (RTX 5070 Ti): aggregate report`, `git push origin develop` (gate runs).
   If the push is rejected because develop moved, `git pull --rebase` (your commit only touches the new folder)
   and push again.
6. Reply to the user with: the export file path, the commit SHA, and the five most important findings.

## Out of scope
Code changes, Kite login, deleting anything, editing BOARD.md (the lead updates T-230 from your report).
