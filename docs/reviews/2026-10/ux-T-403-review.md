# T-403 Secondary pages redesign: trader and UX review

Date: 8 Oct 2026. Reviewer: Claude subagent (F&O desk lead and trading-terminal UX/accessibility, read-only). Read: `docs/designs/T-403-secondary-pages-redesign.md`, all 10 canvases in `canvases/secondary-pages/project/`, today's routes and `SystemLinks.jsx`, `BatchWorkspace.jsx`, `BanListPanel.jsx`, `DevelopmentBoard.jsx`, `UxDesignReview.jsx`, `lib/aiad.js`, `lib/web-access.mjs`, `system_controller.py`, `development_controller.py`, `finance_controller.py`, `domain_views.py`, Orchestrator `dashboard/index.html`, `workspace.js` and `operations.js`, `batches.yaml`, the systemd timers, `signal_engine.yaml`, `costs.yaml`, `PROCESS.md`, and reviews T-395 and T-397. All figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The direction is right. One health view, honest "reported, not verified" wording, no automatic ledger correction, no `127.0.0.1` link on a phone, and moved-route notes in place of 404s. But the mapping table claims "nothing dropped", and that is not true. The two "new" pages reuse route names that already serve a different subject. LAN read-only is still a UI promise, not a server rule. The Batch jobs schedule does not match `batches.yaml`. And the teaching layer the spec promises is not on any canvas.

## 2. Must-fix

1. **Complete the mapping. Several things are dropped.**
   - Why:
     - System links: today has 21 links (`system_controller.py:52-75`); the canvas has 8. It drops the AIAD Requests, Knowledge and History tabs, the AIAD API, the three API-docs links and Project Insight `:4173`.
     - The Orchestrator Operations tab has four parts (`workspace.js:9`), but only the audit trail and release readiness are mapped. Not mapped: the health bar, which includes Telegram `:8003` (`index.html:201-209`), and "Service performance", with its "Run performance batch" POST and request records (`operations.js:4`).
     - Development: the canvas loses the Owner, Show (findings, requirements) and search filters. It also loses the BLOCKED, READY TO DEPLOY and Unclassified stages, the task dialog with "Copy agent handoff", and standing rules (`DevelopmentBoard.jsx:9,42-46,50`).
     - Batch jobs: the canvas loses the Daily decision report job, Duration, "Open workspace" and the job error line (`BatchWorkspace.jsx:20,25`).
   - Change: add a mapping row for each item, saying where it goes or why it is retired. Draw the dialog and the full set of stages.
2. **"Audit" and "Ledger maintenance" already mean something else.**
   - Why: `/api/audit` and `/api/ledger-maintenance` exist today (`finance_controller.py:33,48`). They return the news-feed source health and the "weak stories", and each story has a BUY/SELL/HOLD `signal` field (`domain_views.py:21-40,131-156`). The spec calls these "unused client functions". The design reuses both names for the decision trail and the personal ledger, and never says what happens to the news data.
   - Change: map news source health to T-402 News. Retire the old endpoints and their `api-client.js:153,171` callers in T-403.4/.5 so the names are not shared. Never show the per-story "signal" again.
3. **Make LAN read-only a server rule, and audit every ledger repair.**
   - Why: `web-access.mjs:170` refuses LAN writes only while `phoneReadOnly` is on and the request is not HTTPS. "No write control rendered" and "Repairs run only on this PC" (`Ledger.dc.html:128`) are UI promises. The canvas also contradicts open question 2, which asks whether repairs should exist at all.
   - Change:
     - deny LAN-marked requests on both HTTP and HTTPS for: ledger repairs, UX design approve/request-changes, the ban-list load, "Run performance batch" and Development reads;
     - if repairs exist, write each one to an append-only record (who, when, before, after, reason) and show it on the Ledger page;
     - add acceptance tests for both schemes.
4. **Batch jobs must match `batches.yaml` and the timers.**
   - Why: the canvas shows "history_build 16:02", "backtest_run 16:40", "scoreboard 17:10" and "fills_capture every 60 s". The real jobs are minute_history 16:15, scoreboard 16:40 and backtest_run 17:05 with a 2 h limit (`batches.yaml:74,141,170`). No job named history_build exists, and fills capture is not a batch job. "16:00-20:00 window (batches.yaml)" is not in that file: replay_catalogue runs at 15:55 (`:50`). The canvas also leaves out the morning timers: ban list 08:05 and 08:40 (`mia-ban-list.timer:6-7`), pre-open check 08:35, recorder 08:50. session_bundle runs at 19:20, not 19:30 (`marketmind-session-bundle.timer:6`).
   - Change:
     - list all 11 jobs plus the morning timers, with times taken from the config;
     - because the release window 15:45-20:00 (`PROCESS.md:32`) overlaps backtest_run, show "job running: a release now interrupts it".
5. **Build the teaching layer, and make it different on each page.**
   - Why: spec §4 promises a "why?" on every status word and an audit glossary. All 10 canvases carry the same `.why` CSS, but none renders a "why?" control. Each page has only one grey note and the same footer.
   - Change:
     - System links: what UP, DEGRADED and DOWN mean. Today DEGRADED means HTTP >= 400, not slowness (`system_controller.py` `check`).
     - Batch jobs: the GREEN/AMBER rule, plus DEFERRED for `kite_heavy` jobs (`batches.yaml:23-26`).
     - Audit: code_commit, config_id, REPLAYED_INTO_LIVE, and HOLD (shadow).
     - Ledger: "trade R unknown" and reconcile.
     - Development: "reported" against user-accepted (R-086).
6. **Fix the Development handoff and the DONE wording.**
   - Why: today's handoff says "on branch develop" and "no deploys 09:00-15:35 IST" (`DevelopmentBoard.jsx:37`). The active branch is `product-review-2026-10`, and the freeze is 08:30-15:45 (CLAUDE.md, `PROCESS.md:31`). The canvas fixes only the path. Its stage chip also reads "DONE", where today's label is "Reported done".
   - Change: generate the branch and freeze from config, and keep "Reported done".

## 3. Should-fix

- Audit rows are out of order: 11:40, 11:26, 11:30. Sort them newest first. Today's CONFLICT column is dropped (`index.html:225`); say so.
- The Signals note should say "observe mode: recorded and shown, no inbox item · UNCALIBRATED" (`signal_engine.yaml:46,52`). The old route was "signal performance and calibration" (`signals/loading.jsx`), so name its new owner.
- F&O note: say where expiries and lot sizes now live, and where the ban list now lives (Session and checks).
- Analysis and Chat must carry `?symbol=` on to Live chart and AIAD Knowledge. Today's `/chat` does this (`chat/page.jsx:9`).
- Chat canvas: "/chat has no page today" is wrong. A page exists and redirects to `http://<lan-host>:3100`, which is dead because AIAD binds `127.0.0.1` (`aiad-web.service.in:21`). The phone note is the right fix.
- System links: "Insight original" reads "local only", yet it renders "opens in a new tab" because it is in the MIA group (canvas script). "Signal engine" has no probe today. Add AIAD and Local AI filters, and keep "Check again".
- UX designs: Approve is one click. Keep today's confirmation ("Approve this design?", `UxDesignReview.jsx:103`). The spec says status is "a shape plus a word", but `.tag` has no glyph.
- No canvas has a phone artboard, so the "read-only on phone" claims are not drawn.

## 4. Domain and accessibility errors

- Batch job names and times: see must-fix 4 (`batches.yaml`, `deploy/systemd/*.timer`).
- Handoff freeze "09:00-15:35": wrong (`PROCESS.md:31`).
- Correct: "Release window 15:45-20:00 (change freeze 08:30-15:45)" on Audit; `costs.yaml 06 Oct 2026` (`costs.yaml:5`); "ask +12.8%" BLOCK against the 10% chase limit; 05 Oct is a Monday.
- Contrast (dark/light tokens):
  - `--dim` on `--s1` is 6.07:1. Light `--dim` on `--s2` is 4.96:1. `t-act` tags are 7.83:1 (dark) and 5.29:1 (light). All pass.
  - Chip and card borders `--line` on `--s1` are 1.37:1 (dark) and 1.41:1 (light), below the 3:1 needed for a UI component.
  - The pressed chip differs only by `--s3` against `--s2` and font weight. Add a check glyph.
- Chips are about 25 px tall: they pass the 24 px minimum but are below 44 px on the phone.

## 5. Keep

- One health view, with the shell strip, and no `127.0.0.1` link over the LAN.
- "Counts are not win rates, net P&L or verified strategy accuracy."
- The ban-list loader moves to Session and checks (T-396, which owns it).
- Every decision stamped with code and config, and past-dated rows quarantined, never deleted.
- Ledger shows differences rather than fixing them, and "trade R unknown; never imputed" (M3).
- Moved-route notes instead of 404s. On a phone, Chat explains instead of dead-ending. New AI stays in AIAD.
- Hidden-tab pause added to System links.
