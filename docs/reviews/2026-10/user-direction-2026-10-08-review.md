# Review of the user's direction notes of 8 Oct 2026 (15 points)

Source: `docs/backlog/2026-10-08-user-direction.md`. Reviewed 8 Oct 2026 at commit `9f570cc` by the specialist panel
(ops/release, mobile, security, codebase cleanup, PMO, trust and evidence, trader-education UX, process).
Nothing here is decided. Each point ends with AGREE, CHANGE or DECLINE and a proposed ticket line. The user decides
WHAT is built. The lead decides HOW (D-004). No code, board or config was changed for this review.

How to read the effort figures: one "evening" is about 3 hours of agent work inside the release window.

---

## 1. "Don't open WSL from vasun's account" — why is vasun still connected?

**Ask:** stop the guest account `vasun` from touching the live WSL stack.

**Facts found**
- Since 7 Oct (T-384) the live stack runs in the "Utkarsh Mishra" account. vasun's copy was **disabled, not deleted**.
  vasun's desktop icon only opens the owner's dashboards (memory `marketmind-one-owner-per-pc`, `docs/OPERATIONS.md`
  section "Two Windows users on one PC", lines 860-923).
- WSL distributions belong to one Windows account. They cannot be shared (Microsoft docs quoted in `OPERATIONS.md:862`).
  So vasun still has **its own Ubuntu, its own databases and its own copy of the Kite key/secret files**.
- In mirrored networking mode, only one account's WSL can hold the network. If vasun starts WSL (by opening a
  terminal, VS Code with WSL, or an old logon task), the owner's WSL can lose its network. Then LAN access and the
  Kite feed can drop (`OPERATIONS.md:891-892`).
- The undo command for the move is documented (`OPERATIONS.md:890`). That is why vasun's copy was kept: it is the
  rollback.

**Standard / source:** Microsoft, "Set up a WSL development environment": distributions are per user
(https://learn.microsoft.com/windows/wsl/setup/environment). Microsoft, "Mirrored mode networking"
(https://learn.microsoft.com/windows/wsl/networking#mirrored-mode-networking).

**Recommendation: AGREE.** vasun should not start WSL. The kept copy was a safety net for the move. The move has
now run for a day.
1. Now: check that no scheduled task in vasun's account starts WSL. Remove it if found (it is not needed).
2. After 15 Oct (one week on the owner account with no rollback): the user exports vasun's distro as a backup file
   (`wsl --export`), then unregisters it in vasun's account. Unregistering is permanent, so **only the user does it**.
   That also removes the second copy of the Kite credentials.

**Effort:** 1 hour for a read-only check script plus a doc step. The deletion is the user's 5-minute task.

**Ticket:** `T-4xx | Retire vasun's WSL copy: read-only check for vasun logon tasks; documented export + unregister step for the user after 15 Oct | Claude (check) / User (unregister) | TODO`

---

## 2. Why does the website access 127.0.0.1?

**Ask:** explain the 127.0.0.1 addresses and whether they break phone/LAN use.

**Facts found.** 127.0.0.1 means "this same computer" (loopback). It is correct when the **server** calls another
service on the laptop. It is wrong when the **browser** is told to open it: on a phone, 127.0.0.1 is the phone itself.
- **Server-side, correct (most uses):** the Next.js proxy (`mia/athena/app/client/next.config.js:7-11`), about 50 API
  route handlers under `mia/athena/app/client/app/api/**/route.js`, and the LAN gateway, which listens on
  `<LAN IP>:3010` and forwards to Next on `127.0.0.1:3000` (`mia/athena/app/client/scripts/lan-gateway.mjs`). The
  phone only ever talks to `192.168.1.14:3010`.
- `lib/backend-transport.js:18-51` already switches correctly: it uses 127.0.0.1 only on the PC, and same-origin
  paths everywhere else.
- **Browser-side, breaks on the phone (3 bugs):**
  1. `mia/athena/app/client/app/insight/page.jsx:4-18`: the Insight iframe and its "Open standalone" link are fixed to
     `http://127.0.0.1:4173`. On a phone the frame is blank.
  2. `mia/orchestrator/dashboard/context-panel.js:143`: builds a link to `<host>:4173`. Port 4173 is not open on the LAN.
  3. `components/ResearchWorkspace.jsx:121,139,174` and `components/MarketResearchPanel.jsx:85` call
     `aiadKnowledgeUrl()`, which defaults to `127.0.0.1:3100`, and do not hide the link on the LAN (the nav links do).
- **Slow but not broken:** `app/api/broker/kite/{connect,status,disconnect,diagnostics}/route.js:3-4` use `localhost`
  instead of `127.0.0.1`. On Windows `localhost` may try IPv6 first. The 5 Oct platform test measured about 21 s.
- **User-facing text, intentional:** `lib/ux-designs.js:159` tells the user to open the design page on the PC.

**Standard / source:** RFC 6890 / RFC 1122 define 127.0.0.0/8 as host loopback
(https://www.rfc-editor.org/rfc/rfc6890). Same-origin relative URLs are the web norm for apps served behind a proxy.

**Recommendation: CHANGE** (the question is answered; fix the 3 browser-side bugs and the `localhost` lines).
Route Insight through a same-origin path (or hide it on the LAN), hide or proxy the AIAD links on the LAN, and use
`127.0.0.1` in the four Kite routes. Add a client test that fails when a browser component contains a literal
`127.0.0.1` or `localhost` outside an "on this PC" guard.

**Effort:** 1 evening including tests.

**Ticket:** `T-4xx | LAN-safe links: Insight iframe/link, context-panel :4173 link, AIAD knowledge links hidden or proxied on LAN; localhost->127.0.0.1 in 4 Kite routes; vitest guard against loopback URLs in browser code | Claude | TODO`

---

## 3. Keep the app local; version it; document how to run each version

**Ask:** git always current, numbered versions, and steps to run any old version for investigation.

**Facts found**
- Git is current: `develop`, `main` and the release branch are pushed after every gate pass.
- Versions are only commit hashes. There are two tags in total: `known-good-2026-10-05` and `monday-2026-10-05`
  (`git tag`). `PROCESS.md` §3 says to tag `known-good-<date>` after a clean session, but it has not happened since 5 Oct.
- Going back already works: `wsl -u root -- marketmind update <tag or commit>` (`OPERATIONS.md` §4). The deploy log
  `/var/log/mia-deploy.log` records every `old -> new`. There is no icon to pick an older version
  (`OPERATIONS.md` "Still needs a decision").
- Release notes exist only once (`docs/releases/2026-10-05-analysis-machine.md`, `docs/RELEASE-2026-10-06.md`).
- Each decision is not yet stamped with the code version (audit P-001, ticket T-365).

**Standard / source:** Calendar Versioning (https://calver.org) suits apps released by date; Semantic Versioning
(https://semver.org) suits libraries. Keep a Changelog (https://keepachangelog.com). Google SRE book, "Release
Engineering": every release is built from a tagged, reproducible source (https://sre.google/sre-book/release-engineering/).

**Recommendation: AGREE, with CalVer.** Version = `vYYYY.MM.DD.N` (for example `v2026.10.08.1`), an annotated git tag
on the exact deployed SHA, created by `marketmind update` after `verify` passes. One short release note per version in
`docs/releases/`. Show the version in the app header and in Status MarketMind. "How to run version X" is one line:
`marketmind update v2026.10.08.1`, plus a "pick a version" icon. Note: data-format changes (database migrations) can
stop an old version reading new data. The release note must say when a version cannot go back.

**Effort:** 1-2 evenings (tagging in update, header badge, release-note template, picker icon).

**Ticket:** `T-4xx | CalVer releases: annotated tag vYYYY.MM.DD.N on each verified deploy, version in header/status, release note per version, "Run an older version" icon, migration warning | Claude | TODO`

---

## 4. Allow pushes while the market is live; live fixes through a hotfix pipeline

**Ask:** the change freeze should not block pushes in market hours.

**Facts found**
- **Git pushes are not blocked by any tool.** The pre-push hook runs the release gate only; it has no time check
  (`.githooks/pre-push`, `scripts/release-gate.sh`). `PROCESS.md` §3: "Agents may commit to a branch at any time."
  The "no pushes 08:30-15:45" limit comes from CLAUDE.md and the memory `push-to-main-standing-ok`, because a push to
  `main` is what the next Update deploys.
- **Deploys** are blocked by `marketmind update` and the Update icon inside 08:30-15:45 (`deploy/ops.conf:6-9`).
- **The hotfix lane already exists**: `PROCESS.md` §5a, trial 8-15 Oct. A defect fix passes the full gate on the exact
  SHA, then `marketmind update <sha> --force-reason "<what broke>"`, logged as an incident, announced first.

**Standard / source:** Trunk-based development: integrate to the main line often, release from it with control
(https://trunkbaseddevelopment.com). Google SRE book: progressive, controlled rollouts and "roll back first"
(https://sre.google/sre-book/release-engineering/). Change freezes during peak business hours are a standard ITIL
change-management practice.

**Recommendation: CHANGE.** Split "push" from "deploy":
- Pushes to `develop` (gate-passing) are allowed at any time, also in market hours. Nothing is deployed by a push.
- `main` stays "what the live machine may run". In market hours only a hotfix reaches `main` (§5a).
- Feature releases still happen 15:45-20:00. Reason: a deploy restarts every service for about a minute and can lose
  live ticks. Losing data mid-session is the real cost, not the push.
- Review the §5a trial on 15 Oct as planned, then make it permanent if no incident came from it.

**Effort:** 1 hour (update CLAUDE.md, PROCESS.md and the memory wording after the user agrees).

**Ticket:** `T-4xx | Process: develop pushes allowed any time; main only via release window or §5a hotfix; decide §5a permanence on 15 Oct | Claude (docs) / User (decision) | TODO`

---

## 5. Remove enable/disable and other scripts; build, deploy in Docker, open the URL as admin

**Ask:** one simple build, one Docker container, one admin URL.

**Facts found**
- The root has 21 `.cmd` icons (`Launch-`, `Update-`, `Repair-`, `Morning-Check`, etc.). Each wraps one script in
  `scripts/*.ps1` or `marketmind <cmd>`. All 21 are live (cleanup survey). They exist because of the user's own rule of
  5 Oct: "nobody types a WSL or shell command" (`OPERATIONS.md` "Everything is a script").
- Two pairs are duplicates: `Enable-/Disable-Phone-Access.cmd` are byte-for-byte the same as `Enable-/Disable-LAN-Access.cmd`.
- The stack is 11+ services under systemd in WSL (ports 8000, 8001, 8002, 3000, 3010, 4173, 4174, 8004, 8766, 3100;
  `OPERATIONS.md` §6), 9 timers (`deploy/systemd/`, `mia/deploy/systemd/`), a watchdog, and Ollama on Windows using the GPU.
- Most icon scripts are about **Windows** (WSL start, LAN firewall rules, desktop icons, crash reports). Docker does
  not remove them: Docker on Windows also runs inside WSL, and the LAN/firewall steps stay.
- There is no "admin" login. The PC is the admin (loopback); the LAN is read-only by design (D: "Remote access
  read-only until HTTPS").

**Standard / source:** Docker Compose for multi-service apps (https://docs.docker.com/compose/). Docker Desktop is free
only for personal use and small businesses (https://docs.docker.com/subscription/desktop-license/); Docker Engine
inside WSL is free. GPU in containers needs the NVIDIA Container Toolkit
(https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).

**Recommendation: CHANGE.** Agree with "simpler", not with "Docker now".
- A Docker move is a re-platform of 11 services, 9 timers, the watchdog, the data paths and permissions. It is
  several weeks of work and a new risk to a stack that works today. It does not remove the Windows-side scripts.
- Do now instead: (a) delete the duplicate Phone icons; (b) group the remaining icons into one **MarketMind** menu
  (`MarketMind-Tools.cmd` already exists) so the desktop shows 3 icons: MarketMind, Update, Morning Check;
  (c) one "Admin" page on the PC (Settings already works only on the PC).
- Revisit Docker when the new development machine is set up (point 8). A Compose file for **development** only
  (replay data, no Kite) is a good first step there.

**Effort:** icons and menu 1 evening. A full Docker move: 3-4 weeks; not recommended now.

**Ticket:** `T-4xx | Fewer icons: remove duplicate Phone-Access icons, fold rarely used icons into the MarketMind Tools menu, desktop keeps Launch/Update/Morning Check | Claude | TODO` and `T-4xx (later) | Dev-only Docker Compose on the new dev machine (replay data, no Kite) | Claude | BACKLOG`

---

## 6. Mobile: can we have an APK?

**Ask:** an installable phone app.

**Facts found**
- The phone uses `http://192.168.1.14:3010`, plain HTTP, read-only, home Wi-Fi only (`OPERATIONS.md` §11, T-381).
- The client has no web app manifest and no service worker (`mia/athena/app/client/public` has none).
- Tailscale for off-network access is still likely broken in mirrored mode (`CURRENT_STATE.md`).

**Standard / source**
- Installable web apps (PWA) need a manifest and HTTPS; service workers only run in a secure context
  (https://web.dev/articles/install-criteria, https://developer.mozilla.org/docs/Web/Security/Secure_Contexts).
- A real APK that wraps a website (Trusted Web Activity) also needs HTTPS and a domain proof
  (https://developer.chrome.com/docs/android/trusted-web-activity). A plain WebView APK would need cleartext HTTP
  allowed, which Android blocks by default since Android 9
  (https://developer.android.com/privacy-and-security/security-config).
- Tailscale gives free HTTPS certificates on `*.ts.net` names (https://tailscale.com/kb/1153/enabling-https).

**Recommendation: CHANGE.** No APK.
- An APK for a read-only, LAN-only website adds signing, sideloading and updates, for no feature gain. A store
  release is out of scope.
- Now: add a web app manifest and icons. Chrome on Android then offers "Add to Home screen". It opens like an app,
  works over HTTP, needs no install.
- Later, when HTTPS exists (Tailscale HTTPS, after the Tailscale fix): a real PWA. Off-network access also comes with it.

**Effort:** manifest and icons 2 hours. PWA with HTTPS after the Tailscale ticket: 1-2 evenings.

**Ticket:** `T-4xx | Phone home-screen app: web app manifest + icons + standalone display (no service worker on HTTP); PWA after Tailscale HTTPS | Claude | TODO`

---

## 7a. Cleanup of leaked secrets or credentials (security)

**Ask:** find and remove any secret that leaked into the code or history.

**Method (values never printed).** The audit's own scanner `docs/audit/2026-10/tools/R/secret_scan.py` was run on 8 Oct
over **every blob in every ref of git history** (7,003 unique blobs, 4,182 text blobs). Patterns: private keys, JWTs,
Bearer tokens, Kite/Zerodha key/secret/token assignments, generic `*_SECRET/*_PASSWORD/*_API_KEY/*_TOKEN` assignments,
Telegram, AWS, GitHub, Slack, Anthropic/OpenAI-style keys. Output shows only path, blob, line, length and a hash.
Each non-test hit was re-checked by shape only (is the right-hand side a quoted literal or a code name).
Also checked: every file ever added whose name looks like `.env`, `.pem`, `.key`, token or session files; and the
committed `evidence/` folder (62 files) for account fields.

**Findings (by file; no values)**

| Where | Hits | Verdict |
|---|---|---|
| `aiad/tests/*` (agent, apply, intelligence_safety, intelligence_text, knowledge, tools_redaction, trade_desk) | 19 groups incl. 2 "private key" headers | Test fixtures for the redaction code. Not secrets |
| `docs/audit/2026-10/W3-R-security.md` | 3 | The audit describing its own fake samples |
| `mia/orchestrator/{api,config,pipeline,replay}.py`, `mia/orchestrator/tests/test_logs_retention.py` | 46 | All are code names (`access_token = <variable>`), not literal values |
| `mia/athena/app/ai/src/services/kite_auth_service.py` | 3 | Code names and a constant name. Not values |
| `mia/athena/app/client/app/kite-callback/page.jsx`, `app/settings/page.jsx`, `components/settings-v2/KiteSection.jsx` | 11 | Form-state variable names (`apiSecret`, `savedApiSecret`). Not values |
| `mia/athena/app/client/lib/passcode.mjs:6` | 1 | A default **file path** for the passcode hash. Not a secret |
| Files named like secrets | `.env.example` files only (5) | Templates. Real `.env` / `.env.*` are ignored in `mia/.gitignore:31-34` and `aiad/.gitignore:4-6` |
| `evidence/sessions/*/summary.json` | 0 | Only the git commit hash looks like a key. `kite_token_events_today` holds event counts, not tokens |

**Result: no live secret found in git history** (same as the 6 Oct audit, W3-R, 61 groups; now 78 groups, all
classified). Gaps: (1) regex coverage only; (2) the root `.gitignore` does not list `.env` (a `.env` at the repo root
or in `deploy/` would not be ignored); (3) the release gate has **no** secret scan; (4) the machine's own secret
files and vasun's copy (point 1) were not scanned, by rule.

**Standard / source:** OWASP Secrets Management Cheat Sheet
(https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html); gitleaks
(https://github.com/gitleaks/gitleaks) as a pre-commit/CI scan; GitHub, "Removing sensitive data" (rotate first, then
rewrite history) (https://docs.github.com/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

**Recommendation: AGREE, as prevention.** Nothing needs removing or rotating. Add `.env`/`.env.*` (with `!*.example`)
to the root `.gitignore`. Add the existing masked scanner (or gitleaks with an allowlist for the test fixtures) to the
release gate on the **pushed diff**, failing closed on a new hit. If a real secret is ever found: rotate it at Kite
first, then rewrite history.

**Effort:** 2-3 hours.

**Ticket:** `T-4xx | Secret hygiene: root .gitignore for .env*, masked secret scan of the pushed diff in the release gate (fail closed, fixture allowlist) | Claude | TODO`

## 7b and 15. Code cleanup; keep removed code in a separate folder

**Ask:** keep only code we use; move the rest to a reference folder, delete later.

**Facts found (evidence: no code reference by grep outside docs; systemd ExecStart lines checked)**

| Path | Verdict | Evidence |
|---|---|---|
| `Enable-Phone-Access.cmd`, `Disable-Phone-Access.cmd` | Duplicate | Same calls as the LAN pair; `OPERATIONS.md:259` calls it the old name |
| `scripts/collect-diagnostics.sh` | Dead | No reference; replaced by `crash_report_wsl.sh` |
| `scripts/migrate-legacy-mia.sh`, `scripts/rollback-legacy-mia.sh` | Dead (one-time) | Only reference each other |
| `scripts/migrate-to-monorepo.sh` | One-time, still pointed to | `install-suite.sh:64,70`, `bootstrap-wsl.sh:149` |
| `mia/scripts/setup-network-access.ps1` | Dead | No reference (old `mia.local` setup) |
| `mia/scripts/watch-service-events.ps1` | Dead | No reference |
| `mia/scripts/dev/insight-feed.sh` | Dead | No reference; header says NSE/FYERS feed |
| `mia/scripts/mia-logs.ps1` | Docs only | Windows-era |
| `mia/athena/app/*_current.patch` (2) | Dead | Mentioned only in audit docs |
| `aiad/scripts/run-daily-reference.ps1` | Dead | No reference; points to frozen `D:\Projects\AIAD`; replaced by `aiad-reference-daily.timer` |
| `aiad/scripts/start-aiad.ps1`, `stop-aiad.ps1` | Docs only | systemd runs AIAD |
| `mia/orchestrator/adapters/fyers.py` + `/api/providers/fyers/*` | Live but legacy | Wired in `orchestrator/api.py:32,741,913-923`; Kite is the only provider used |
| `mia/Project insight/` vs `mia/insight-reference/` | Both live, near-copies | Separate systemd units; `insight-reference` is the frozen original (do not edit) |
| Stale docs naming removed `start-market-stack.ps1` and `athena/app/ai/.venv` | Stale text | `mia/docs/STANDALONE_INFRASTRUCTURE_PLAN.md`, `mia/replay_lab/README.md:31-46`, `mia/docs/evaluation/README.md:6` |

The larger cleanup is already planned: T-370 (dead code and settings after a call-graph check, D-007) and T-299 (dead
routes and AI-era Athena services). The survey did not open every package inside `mia/` and `aiad/`.

**Standard / source:** git keeps every removed file forever (`git log -- <path>`, `git show <sha>:<path>`)
(https://git-scm.com/docs/git-log). Martin Fowler, "Refactoring": remove dead code; version control is the archive
(https://refactoring.com/catalog/removeDeadCode.html).

**Recommendation: CHANGE.** Agree to clean up. Decline a "removed code" folder **inside** the working tree: tests,
greps, the gate and agents would keep finding it, and it rots. Instead:
- Delete with a git tag `pre-cleanup-<date>` on the last commit that had it, plus one register file
  `docs/REMOVED-CODE.md`: path, reason, evidence, tag/commit to restore it from. That keeps "revisit later" with
  one command and no clutter.
- Dead items above: remove in one batch. Fyers adapter: remove under T-370 after a call-graph check. Insight copies:
  keep (the original is a reference by rule).

**Effort:** dead batch 1 evening; T-370 is its own multi-evening ticket.

**Ticket:** `T-4xx | Cleanup batch 1: remove the 11 dead/duplicate scripts listed in this review, tag pre-cleanup-<date>, add docs/REMOVED-CODE.md register, fix stale doc mentions | Claude | TODO`

---

## 8. Clean up the board; remove DONE tickets; track the new work

**Ask:** a board with only open work: new UI design, refactoring, new development machine.

**Facts found**
- `docs/BOARD.md` has 478 lines and 284 tickets: 122 DONE, 112 IN REVIEW, 32 TODO, 11 IN PROGRESS, 7 BLOCKED
  (status block, 8 Oct 09:22).
- The WIP limit in `PROCESS.md` §7 is 2 IN PROGRESS and 5 AWAITING USER. Both are far over (11 and 112).
- The board is stale in places: T-360, T-362, T-365, T-369, T-372, T-374 are "TODO" on the board but listed as built and
  awaiting acceptance in `CURRENT_STATE.md`.
- An archive already exists: `docs/board-archive/2026-10.md` (T-299 pattern: rows copied verbatim with section and date).
- The Development page parses `BOARD.md` (`development_workspace.py`, used by `scripts/board_summary.py`).

**Standard / source:** Kanban: limit work in progress and make policies explicit (Kanban Guide,
https://kanbanguides.org/english/). Archiving finished items keeps history and audit trail.

**Recommendation: CHANGE.** Archive, do not delete.
1. Move every DONE row to `docs/board-archive/2026-10.md` (the existing file; it can be named `BOARD-ARCHIVE` if the
   user prefers one file), verbatim.
2. One acceptance session with the user for the 112 IN REVIEW items, grouped by page (30-45 minutes). Each becomes
   DONE (archived), back to TODO, or dropped with a reason. Agents must not mark DONE (R-086).
3. Fix the stale audit rows.
4. Three new epics at the top: **New UI design** (T-393..T-404), **Refactoring/cleanup** (T-370, T-299, point 7),
   **New development machine** (RTX 2060 replacement; `docs/MIGRATION_CHECKLIST.md`).
5. Add a `board_summary.py --check` warning when IN PROGRESS > 2.

**Effort:** archive move 2 hours; acceptance session 45 minutes of the user's time; WIP check 1 hour.

**Ticket:** `T-4xx | Board reset: archive DONE rows to docs/board-archive, correct stale audit rows, three epics (UI design, refactoring, new dev machine), WIP warning in board_summary --check; user acceptance pass for IN REVIEW | Claude / User | TODO`

---

## 9. One run-and-debug document, always current, checked by the release gate

**Ask:** a single "how to run and debug" guide that cannot go out of date.

**Facts found**
- Run/debug knowledge is spread over `README.md`, `docs/OPERATIONS.md` (942 lines), `docs/RUNBOOK.md`,
  `docs/MONDAY_RUNBOOK.md`, `docs/AGENT_GUIDE.md`, `docs/RTX5070TI_SETUP.md`.
- `OPERATIONS.md` itself lists docs that still show old typed commands ("Still needs a decision").
- Known stale text: README "use 127.0.0.1" (`CURRENT_STATE.md` discrepancy table), `start-market-stack.ps1` mentions.
- The gate checks code, not docs.

**Standard / source:** Diátaxis documentation framework: separate how-to, reference, explanation (https://diataxis.fr).
Docs-as-code: docs live with code and are tested in CI (https://www.writethedocs.org/guide/docs-as-code/).

**Recommendation: AGREE.** One file, `docs/RUN-AND-DEBUG.md`, short (under 200 lines): start, stop, status, versions
(point 3), logs per service, ports, top 10 problems and fixes, how to run a past version, how to debug on the dev
machine without Kite. `OPERATIONS.md` stays the long reference. A gate test (`tests/ops/test_run_doc.py`) fails when:
a systemd unit in `deploy/systemd` or `mia/deploy/systemd` is not named in the doc; a port in `OPERATIONS.md` §6 is
missing; a root `.cmd` icon is missing; or the doc names a script path that does not exist.

**Effort:** 1-2 evenings.

**Ticket:** `T-4xx | docs/RUN-AND-DEBUG.md (one page) + gate test: every unit, port, icon covered and every named path exists | Claude | TODO`

---

## 10. How far can the user trust the output? No manipulated values

**Ask:** what the product can claim, and proof that values are not made up.

**Facts found**
- The 6 Oct forensic audit verdict is **PREVIEW ONLY** (`docs/audit/2026-10/FINAL-VERDICT.md`).
- **Trustworthy (verified):** indicator maths matches independent oracles to 1e-9 (except live EMA200 and Athena
  RSI/ATR/ADX); Black-Scholes, lot sizes, Tuesday expiry, option cost rates and 2026 holidays match NSE/SEBI sources;
  no AI output reaches trading state; no live secrets in git.
- **Not trustworthy yet:** no idea family has a positive after-cost edge (options measured negative in 11 of 11 years
  on stocks); published backtest stats are stale and in-sample; decisions are not stamped with code/config version;
  the live idea store mixed replayed items; some Insight "confluence / smart money" scores restate price direction
  (W1-D, D-001); "high call OI = resistance" is unsupported as a rule.
- Fix tickets T-360..T-377 exist. Several are built and awaiting the user (see point 8); T-361, T-363, T-364, T-366,
  T-367, T-368, T-370, T-371, T-373, T-376 are still TODO.
- Labels already in the client: DEMO/REPLAY/SIMULATED/UNAVAILABLE/UNVERIFIED/UNPROVEN appear in about 20 v2
  components (dashboard-v2, chart-v2, market-insight v2, personal-v2, shell-v2 strip, etc.).
- Where values come from: prices, OI, margins and fills are read-only from Kite (Athena :8000, insight-data :8004);
  1R comes from Kite start-of-day cash (T-400) or shows "UNAVAILABLE"; costs from `config/costs.yaml`.

**Standard / source:** SEBI study, Sep 2024: 93% of individual equity F&O traders lost money in FY22-FY24
(https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html).
That is why every claim needs evidence. W3C PROV (https://www.w3.org/TR/prov-overview/) for "where did this value come from".

**Recommendation: AGREE**, as a visible "trust statement", not a promise.
1. One page "What you can trust" (in the app, More menu) with three columns: **Facts** (from Kite or NSE, with time),
   **Calculations** (formula and inputs, verified), **Opinions** (ideas and scores: UNPROVEN, no measured edge).
2. Every number gets a source tag on hover: Kite live / Kite as of HH:MM / calculated from X / replay / demo.
   `MetricHelp.jsx` already has "Where it comes from"; make it mandatory on v2 pages and test it.
3. Finish T-365 (stamp every decision with code and config version) and T-363 (honest wording) first. These are what
   make "no manipulated values" checkable.
4. "No manipulated values" can be **proved** for facts (a daily check: shown value equals Kite value at the same time).
   It cannot be proved for opinions. Say so plainly.

**Effort:** trust page 1 evening; source tags 2 evenings; T-365/T-363 as already scoped.

**Ticket:** `T-4xx | Trust page (facts / calculations / opinions) + mandatory source tag on every v2 number + daily "shown = Kite" spot check; depends on T-365, T-363 | Claude | TODO`

---

## 11. Explain each scenario and the market move in plain words; levels for newbie and experienced

**Ask:** say what each situation means for the user, explain OI in plain words, two levels of jargon.

**Facts found**
- `components/MetricHelp.jsx` already has a "?" with "What it means for you" and "Where it comes from".
- A teaching layer exists in the design canvases (`docs/designs/canvases/_tools/gen_teaching.py`); the 8 design
  revisions are paused until after 20:00 (`CURRENT_STATE.md`).
- The OI audit (`docs/audit/2026-10/W1-D-oi-microstructure.md` R1-R7) gives the correct meaning: OI is the number of
  open contracts; each has one buyer and one seller; rising OI means new positions opened, not "who is winning"; the
  4 build-up labels describe, they do not predict; "high call OI = resistance" is unsupported as a rule.

**Standard / source**
- NSE investor awareness programmes (https://www.nseindia.com/invest/investors-awareness-programs) and NSE Academy
  "Basics of Futures and Options" (https://www.nseindia.com/learn/online-courses-certifications-live-modern-financial-instruments).
- SEBI investor site (https://investor.sebi.gov.in/) and the SEBI F&O loss study (point 10) for the risk message.
- Plain-language standard: ISO 24495-1:2023 (https://www.iso.org/standard/78907.html).
- Progressive disclosure (Nielsen Norman Group, https://www.nngroup.com/articles/progressive-disclosure/).

**Recommendation: AGREE**, with a content rule so the explanations stay correct.
- Two levels, switch in Settings (default **Learning**): **Learning** = plain words, one example, "what this means for
  you", no jargon. **Experienced** = short label and number, the jargon, the formula on hover.
- Every explanation has three parts: what happened, what it can mean (and what it does **not** mean), what to check
  before acting.
- OI in Learning mode, for example: "Open interest is how many option or futures contracts are still open. Each has a
  buyer and a seller. If it rises, more people opened new positions. It does not tell you who is right."
- Each text is checked by the trader reviewer against the W1-D rules and an NSE/SEBI source, and stored in one
  content file with a source line (D-004). No text claims a direction OI cannot show.

**Effort:** level switch and content file 1-2 evenings; writing and review of texts about 1 evening per page.

**Ticket:** `T-4xx | Explanation levels: Learning / Experienced switch, one reviewed content file with sources, "what it means / what it does not mean / what to check" on Market insight first (OI, PCR, build-up) | Claude + trader reviewer | TODO (after the UI design revisions)`

---

## 12. Skip deployment and run the app on localhost during the live market

**Ask:** develop and run directly on the live laptop in market hours, without deploying.

**Facts found**
- The deployed stack already listens on 127.0.0.1 ports 3000, 8000-8004, 4173, 4174, 3100, 8766 (`OPERATIONS.md` §6).
  A second copy (`npm run dev`, uvicorn) on the same ports fails, or on other ports runs a **second Athena**.
- Kite allows **one active session per API key**. A new login (new access token) invalidates the previous one
  (Kite Connect docs and forum: https://kite.trade/docs/connect/v3/user/,
  https://kite.trade/forum/discussion/16200/). A second Athena that logs in would log the live stack out mid-session.
  Reusing the live token means reading the secret files, which is forbidden.
- The hotfix lane (PROCESS.md §5a) already gives a gated way to ship a fix during market hours.
- `next.config.js` reads backend ports from env, so a client-only dev server can point at the deployed backends.

**Standard / source:** separate environments for development and production (12-Factor App, dev/prod parity and
config, https://12factor.net/); Google SRE release engineering (above).

**Recommendation: DECLINE a second live stack; CHANGE to two safe options.**
1. **UI-only dev server on the live laptop, in market hours, allowed:** `next dev` on a free port (for example 3005),
   reading the deployed backends through 127.0.0.1. No second Kite session, no restart of the live stack. It must
   never call write endpoints (approve, settings, Kite connect); the dev server sets a flag that blocks them.
2. **Backend changes:** test on replay data (no Kite), then ship through the gate and the §5a hotfix lane.
Never start a second Athena, orchestrator or insight-data while the live stack runs.

**Effort:** a `Dev-UI-MarketMind.cmd` with a write-block flag: 1 evening.

**Ticket:** `T-4xx | Safe UI dev in market hours: next dev on :3005 against the live backends, write endpoints blocked by a dev flag, no Kite calls; documented in RUN-AND-DEBUG | Claude | TODO`

---

## 13. Specialist review and market standards by default, without the user repeating it

**Ask:** make "specialist review + standards" the normal way of working.

**Facts found**
- Already in memory (`specialist-review-mandatory`, `knowledge-from-experts`) and partly in `PROCESS.md` §1 item 3
  (sign-offs) and §2 item 2 (independent review). D-004 covers market rules.
- **Not** in `CLAUDE.md`, the file every agent reads first. Codex and new sessions may not see the memory.
- No ticket field records which specialist reviewed and which source was used.

**Standard / source:** independent review and separation of duties (Google Engineering Practices, code review,
https://google.github.io/eng-practices/review/). ISO/IEC/IEEE 29119 style review records.

**Recommendation: AGREE.**
1. One rule line in `CLAUDE.md`: "Every request is reviewed by the matching specialist role and checked against a
   primary source or industry standard before building. User direction goes to `docs/backlog/` first. Agents may
   decline or propose changes."
2. A "Review" column in the board: role + review file path. A ticket cannot enter IN REVIEW without it.
3. A gate check: a commit that touches `mia/config/*.yaml` (trading rules) must reference a review file in
   `docs/reviews/`.
4. This document is the first use of the pattern.

**Effort:** 2 hours (docs) + 1 hour (gate check).

**Ticket:** `T-4xx | Specialist review by default: CLAUDE.md rule, board Review column, gate check for trading-config commits without a review reference | Claude | TODO`

---

## 14. Deploy only once there is good progress locally

**Ask:** fewer deploys; deploy when a set of work is ready.

**Facts found**
- Since 5 Oct there were many deploys per day, including a night deploy of a gate-failed build (rolled back;
  memory `deploy-only-after-push`).
- `PROCESS.md` §3 already says one release per trading day at most, after a replay soak, with `known-good` tags.
- 112 items are IN REVIEW: too much is deployed and waiting for acceptance.

**Standard / source:** small batches with a clear release train (Google SRE release engineering, above; DORA research
on change failure rate, https://dora.dev/guides/dora-metrics-four-keys/).

**Recommendation: AGREE**, with a definition of "good progress":
- A release = a group of finished tickets on `develop` that passed the gate **and** a replay soak, with a release
  note and a CalVer tag (point 3). At most one per trading day, 15:45-20:00.
- Hotfixes (point 4) are the only other deploys.
- Do not deploy while the user's acceptance queue is over 5 (PROCESS.md §7); clear it first.

**Effort:** process only, 1 hour of docs.

**Ticket:** `T-4xx | Release train: one tagged release per day max after gate + replay soak + release note; no release while acceptance queue > 5 | Claude / User | TODO`

---

## What to build first (recommended order)

1. **Point 2: LAN-safe links** (1 evening). Real bugs the user sees on the phone today.
2. **Point 8: board reset and acceptance pass** (2 hours + 45 minutes of the user). Needed before any new work is
   tracked; it also unblocks point 14.
3. **Point 7a: secret scan in the gate and root .gitignore** (2-3 hours). Cheap prevention; history is clean.
4. **Point 3: CalVer tags and release notes** (1-2 evenings). Makes "go back and investigate" one command.
5. **Point 9: RUN-AND-DEBUG.md with a gate test** (1-2 evenings).
6. **Points 4, 13, 14: process wording** (half an evening, after the user agrees; decide §5a on 15 Oct).
7. **Point 12: safe UI dev server in market hours** (1 evening).
8. **Points 7b/15: cleanup batch 1 + REMOVED-CODE register** (1 evening).
9. **Point 10: trust page and source tags** (3 evenings; with T-365 and T-363).
10. **Point 11: explanation levels** (after the paused UI design revisions).
11. **Point 6: home-screen manifest now; PWA after Tailscale HTTPS.**
12. **Point 1: vasun retirement** (check now; user unregisters after 15 Oct).
13. **Point 5: fewer icons now; Docker only for development on the new dev machine, later.**
