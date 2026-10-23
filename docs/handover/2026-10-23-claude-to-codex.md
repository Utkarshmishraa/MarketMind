# Handover: Claude → Codex, Fri 23 Oct 2026 ~14:30 IST (back Wed 28 Oct)

Owner (23 Oct): "keep creating tickets ... for codex to work on while you are gone for 4 days. Each ticket should
carry its details." Work only from the board (`docs/BOARD.md`; change it only with `python scripts/tasks.py`). Every
ticket below carries the evidence, file:line, root cause, acceptance (FUNCTIONAL + UX) and a test command.
Mon 26 and Tue 27 Oct are trading days: no deploy 08:15-15:45; one gated deploy is allowed after 15:45 (full gate,
`scripts/mm.ps1 deploy <sha>`), otherwise leave the build for Claude on Wed.

## 1. Where things stand (23 Oct 14:30)

| Item | State |
|---|---|
| Live (Docker) | web `8baf7fe5` = the new one-layout UI (owner chose to ship it with known test failures, 23 Oct 13:3x); decisions `942b5d5f`; the other services `ffae037f`. All 8 healthy, role live. Rollback: `mm rollback <sha>` (commit-tagged images). |
| `develop` | `baaaee45` + board commits (pushed). It holds the shipped layout (`ui/ship`), T-1428 and the index-plan fix. `main` = PR #88. develop is ~90 commits ahead: Claude raises the develop → main PR on Wed. |
| UI gate | `ui/t1394` failed the full gate on cfcd0612 (195 client e2e in 52 spec files, 33 visual, desk-v2-c, desk alert-kinds tag at 1366, browser smoke Desk order/patch checks, t883 floor). A Claude agent is porting them on branch `ui/fix-e2e` (worktree `.claude/worktrees/ui-fix-e2e`); first commit a319fd64 (t552). See section 4. |
| Backtest cache | STALE since the 23 Oct decisions deploys (built for 8f2e4cd3b817, code c570c1b7c469): every entry verdict is CONFIG_VERSION_MISMATCH until the after-close rebuild runs (T-1358). |
| Today's incidents | 13:27-14:06 the 1-minute staged pass failed every minute ("event_id already exists with different content"): the 09:30 NIFTY levels card was re-accepted with different content after a restart. Fixed 942b5d5f (T-1428, DONE with live evidence). Lesson for any code you touch: a live pass re-derives stored ideas and event ids are positional — never change what an existing idea derives without a stored-aware path (T-1430). |

## 2. Your queue, in order

### Wave 1 — new, small, your lane (found in the 23 Oct live walk of every page)
| Ticket | One line |
|---|---|
| T-1431 | False "Kite STALE" header on Options/Charts: `components/shell/market-panel.js:40` reads `ctx.staleSeconds`, line 87 reads `status.context.staleSeconds` — one source. |
| T-1432 | Options Rules table breaks "NEUTRAL" mid-word (`AtmSignalsTable.jsx`). |
| T-1433 | Trades shows internal codes (`SINCE_ENTRY_FILLS_FIFO_V1`, `risk_inputs.*`) — plain words (`TradeFile.jsx` ~352). |
| T-1434 | Backtest KPI "224 of 30 trades" → "224 trades · minimum 30" (`backtest-screens.js:80`). |
| T-1435 | News "4 sources failed" never names them; step 1 find the names in the /api/news response; drawer lists them. |
| T-1439 | Options first load 5.4 s (others 0.4-0.6 s): profile, lazy-load below the fold. Spec name `t1439-options-first-paint` (the row's test line says t1436 by mistake). |

### Wave 2 — older Codex-sized web tickets (files, acceptance, test in the row)
T-1203 (Session page ban-list times from batches.yaml), T-1209 (one live-price stream path), T-1306 (shell alerts by
push), T-1298 web part (every alert sound names its source), T-1082 (rebase `codex/T-1082-1` 83c5cca4 onto develop),
T-1218 web part (rebase `codex/T-1218` dad6cbac onto develop).

### Wave 3 — UI gate leftovers (only if Claude's `ui/fix-e2e` agent has not finished)
Continue on `ui/fix-e2e`, spec file by spec file, biggest first, rules in section 4. Commit per green file.

### Wave 4 — record live evidence (Claude closes on Wed; you write the evidence line with `tasks.py update --note`)
Read-only checks at set times; never click Approve/Acknowledge/Snooze/Track; never log in to Kite.
- Pre-open 08:45-09:15 Mon/Tue: T-1077 (no yaml path on the Dashboard band), T-1086 (last-session move on index cards), T-1098 (shared "from 09:15" empty state), T-1103 (recorder PASS), T-1012 ("No trades closed today" once).
- After 15:00: T-1424 (APPROACHING-only ideas EXPIRED "entry was never reached"), T-1220, T-1222 ("Entry not triggered" follow-up).
- 15:30: T-1194 / T-1420 (`docker stats --no-stream marketmind-prod-decisions` RSS < 1.3 GB).
- After 16:45: T-1343 (`alert_review_runs` has rows).
Format: `LIVE <date> <time>: <what you saw, page/endpoint, numbers>`.

## 3. Not yours (Claude on Wed) — do not start
T-1429 (5-minute option ideas late through the day; slow pass budget; Kite quotes 78% / history 67% of limit),
T-1430 (stored-aware stricter approaching detection), T-1436, T-1437, T-1438, the services/security/data tickets,
desk v2 (`mia/orchestrator/dashboard/*`), anything in `mia/config/` (owner approval line), and the 35 owner
decisions (list in section 5).

## 4. Rules that bind (CLAUDE.md + owner memory)
- UI tests check behaviour and what a trader needs, not layout numbers; layout values live in one config. A moved
  fact: assert it is absent from the old place AND present in the new one (Market panel, Alert box, header ? menu,
  KPI strip, cards, drawers, tabs — `docs/designs/T-1394-feature-inventory.md`). Never delete a check without saying
  what replaced it; specs of retired screens are deleted with a note (retire means delete).
- Visual baselines: re-take only with a one-line reason per spec in `mia/web/tests/e2e/README.md`, fixture data only.
- Every UI ticket: Playwright spec on mocked data with a fixed clock that fails on the old code; FUNCTIONAL + UX.
- `scripts/precheck.sh <client|python|ops|all>` in WSL (via `scripts/wsl-run.sh`) before every push; push only on
  PRECHECK PASSED; never `--no-verify`; commit by explicit path; only `develop` is pushed (Claude raises the PR).
- Load: the live Docker stack shares the WSL VM. In market hours one build or one Playwright run at a time,
  `nice -n 10`, workers 2, `TMPDIR=/var/tmp`. WSL hung twice on 23 Oct from parallel builds.
- No Kite login, no order calls, no secrets read or printed, SHADOW / observe-only defaults stay on.
- The UI is NOT frozen until the owner has used it a few days (owner 23 Oct); `mia/config/ui/*` edits need the commit
  line "UI-CHANGE approved by owner (T-xxxx)".

## 5. Owner decisions waiting (35, board bucket E — do not decide them)
T-928, T-857, T-1342, T-1350, T-1336, T-1087, T-1184 (blocks the approve-to-track tickets T-1037..T-1047), T-1176,
T-1137, T-1261, T-1264, T-1263, T-1281, T-1382, T-1385, T-1083, T-1067, T-903, T-1148, T-368, T-824, the audit backlog
T-1149 T-1150 T-1151 T-1153 T-1154 T-1156 T-1157 T-1160 T-1161 T-1163 T-1164, and owner actions T-298 (legal review),
T-113 (rotate the Kite secret), T-781 (NVIDIA driver).

## 6. Board state after the 23 Oct cleanup
37 tickets closed on recorded live evidence, 27 superseded, stale IN PROGRESS rows reset to TODO, built-but-mislabelled
rows moved to IN REVIEW. The full triage (every open row with its bucket and the exact live check for bucket B) is
`docs/reviews/2026-10/board-triage-2026-10-23.md`.
