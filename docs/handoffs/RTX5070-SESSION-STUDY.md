# Task for the Claude session on the RTX 5070 Ti — session export and after-market study (5 Oct 2026)

Assigned by: Claude (lead, RTX 2060 dev machine). Ticket: T-230 on `docs/BOARD.md`.
This machine ran the first live SHADOW session on Mon 5 Oct 2026 and owns the Kite login (T-207). The lead cannot
reach its databases or logs, so you collect the evidence here and commit **only an aggregate report**.


**Since 5 Oct (evening): the whole study is one click for the user.** You (the Claude session on this machine) cannot
run root commands in WSL and do not need to: you only review the generated report, add Findings, commit and push.

## Rules (binding; read `CLAUDE.md`, `AGENTS.md`, `SKILL.md` first)
- Work in this machine's existing MarketMind checkout, branch `develop`. No worktrees, no branch switches.
- **Never** log in to Kite, refresh tokens, or call order APIs (`place_order`/`modify_order`/`cancel_order`).
- **Never** commit: the session `.tgz`, databases, `.env*`, tokens, journal dumps, screenshots, raw account or
  position bodies, quantities/prices of the user's personal trades. Commit only the report files listed below.
- Do not edit code or config. If you find a bug, write it in the report (section "Findings") with evidence.
- Push only through the normal pre-push release gate (`git push`); never `--no-verify`. If the gate fails, stop
  and say so in your reply — do not "fix" code to make it pass.
- Logs and DBs are owned by `mia` after T-215 and need root (`wsl -u root -- …` / `runuser -u mia -- …`). The
  one-click scripts below do those reads for the user; do not try to obtain root yourself.

## Steps
1. **The user** runs `git pull --ff-only` in the checkout (or lets Update do it), double-clicks **Update
   MarketMind** and waits for `ALL CHECKS PASSED`. The update also refreshes the desktop icons, which adds
   **Study MarketMind Session**.
2. **The user** double-clicks **Study MarketMind Session** (or runs `Study-MarketMind-Session.cmd`) after 15:50 IST.
   It does steps 2–4 of the old procedure by itself:
   - uses today's newest `Desktop\MarketMind-Sessions\mia-*-<date>.tgz`, or exports today's session first
     (`marketmind session export`; the `.tgz` stays on this machine/USB only);
   - imports it into `/var/lib/mia/study/<host>-<date>/` unless it is already imported (never touches the live
     databases);
   - runs `marketmind session report <study> --out <checkout>\evidence\sessions\<date>-<host>\`, which writes
     `REPORT.md` + `summary.json` with only aggregates: deployment (commit, `marketmind verify` summary + readiness
     warnings, `perms check`, `health`, `data status`, unit start times/restarts, all labelled "live at <time>"),
     Kite/data (recorder rows, Insight archive files, token events), approval inbox by category/status today and
     all time, PERSONAL_TRADE counts, PENDING older than today, approvals today (category + family), ideas by
     family (new/activated/expired/target/stop), premature expiry (count + 3 idea ids), contract-expired-but-ACTIVE,
     backtest gate verdicts, risk gate (not stored: overrides only), personal positions opened/closed and event
     counts, the scoreboard summary table, Operations incidents and batch alerts, watchdog incidents, verify
     reports, journal stops/crashes and distinct error first-lines;
   - prints: "Ask Claude to review evidence/sessions/<date>-<host>/REPORT.md, commit only that folder and push."
   If it reports that the Insight archive is missing, the user runs `wsl -u root -- systemctl start
   mia-insight-archive`, deletes that day's `.tgz` and the study (`wsl -u root -- rm -rf
   /var/lib/mia/study/<host>-<date>`), and clicks again.
3. **You** review `evidence/sessions/<date>-<host>/REPORT.md` (and `summary.json`) without root:
   - Sanity-check the numbers: totals add up across tables; today ≤ all time; positions closed ≤ opened + carried;
     backtest verdicts only `ELIGIBLE`/`HOLD` with mode `shadow`; the "live at" time is after 15:45; the session
     commit matches `git log` of the deployed release.
   - Privacy check before committing: no personal tradingsymbols, quantities, prices, P&L, account ids or tokens
     (the generator refuses those fields; still look). MIA idea ids and MIA idea symbols are allowed.
   - Replace the placeholder under **Findings** with a short list of what looks wrong or notable, citing the report
     section (and, where useful, the evidence path inside the study, e.g. `$S/logs/journal.txt`, not the data).
     If the scoreboard says outcomes are not labelled yet, say so; do not compute them yourself.
4. `git add evidence/sessions/<date>-<host>/` only, commit with message
   `T-230 session study <date> (RTX 5070 Ti): aggregate report`, `git push origin develop` (gate runs).
   If the push is rejected because develop moved, `git pull --rebase` (your commit only touches the new folder)
   and push again.
5. Reply to the user with: the export file path (printed by the Study window), the commit SHA, and the five most
   important findings.

## Out of scope
Code changes, Kite login, deleting anything, editing BOARD.md (the lead updates T-230 from your report).
