# Local development from VS Code (KT-2, T-2306)

**Draft 30 Oct 2026, to walk through with the owner.** Commands are the ones in [docs/COMMANDS.md](../COMMANDS.md);
if they disagree, COMMANDS.md wins. The VS Code buttons in `.vscode/tasks.json` only call those commands.

## 1. What the local copy is

A second, separate copy of the whole app on **http://localhost:3000**, next to the live app on
http://127.0.0.1:4000. It has its own containers (`marketmind-dev-*`), its own data volumes and its own images, so
nothing you do there can touch the live app, its data or its collector. The list of environments is
`deploy/docker/environments.json` (`prod` = live, `dev` = local copy).

It is for trying a change before it goes live. It never places an order (MarketMind has no order code at all).

## 2. Where its data comes from, and how it is labelled

- **Default: replay data.** The first time you start it, `dev up` copies the **recorded sessions** from the live
  app's replay volume (live sessions, catalogue, universe, minute history, VIX) into the local copy's own volume. The
  live volume is only read. So the local copy shows real past days, not today's market. A second start does not copy
  again; `Run-Docker.ps1 -Action up -Stack dev -ReseedReplay` copies again when you want fresher recordings.
- **Optional: mirror.** `dev up -Mirror` (run it in a terminal) reads the live app's market data read-only. It needs
  the live stack running.
- **Labelled.** The local copy runs with the role `dev` (`MARKETMIND_ROLE=dev`); the status bar shows the machine role,
  so you can tell the two apps apart at a glance. Demo, replay and simulated data are always labelled in the app
  (the project rule "honest data"). If you ever see a number on localhost:3000 and cannot tell what it is, that is a bug:
  write it down as a ticket.

## 3. The one rule: no Kite login on this machine

Kite allows **one login per API key**. If you log in to Kite from the local copy, the live machine is logged out and
live data stops. So the local copy is started with Kite login **refused**: the server rejects Kite login, keys and
token exchange in role `dev`. Do not paste the Kite key into the local copy, do not try to "make it work". If a page
asks you to log in to Kite, that is expected to be refused; use replay data instead. Never read or copy the file
`.env.local` (it holds the live secrets).

## 4. Step by step (about 15 minutes, most of it the first image build)

Needs Docker Desktop running and WSL (Ubuntu-22.04) set up as on this PC (see
[docs/MIGRATION_CHECKLIST.md](../MIGRATION_CHECKLIST.md) for a new machine).

1. **Open the folder.** VS Code > File > Open Folder > `D:\MarketMind`. Accept "Install recommended extensions"
   (`.vscode/extensions.json`: Python, WSL, Docker, PowerShell, ESLint).
2. **Not in market hours.** The first start builds about 8 GB of images and loads the PC; do it off-market (the change
   freeze is 08:15-15:45 IST on trading days). Targeted tests are fine any time.
3. **Start it.** Ctrl+Shift+P > `Tasks: Run Task` > **MM: local copy UP**. This runs `scripts\mm.ps1 dev up` and prints
   `local app: http://localhost:3000` when it is ready. It exits with an error line if it did not come up.
4. **Open the page.** Run Task > **MM: open the local copy**, or press F5 and pick *Browser: open the local copy and
   debug the web app* (Chrome with the debugger attached to the web code).
5. **Make a change.** For example, change a label in `mia/web/components/...`. The local copy runs built images, so a
   change shows after you run **MM: local copy UP** again (it rebuilds from your folder).
6. **Run its tests.** Pick the task for the kind of file you changed:
   - web test: **MM: test - one web test file** (asks for a file such as `tests/t586-data-hub.test.js`);
   - Python under `mia/`: **MM: test - Python file or folder under mia/** (asks for a path such as
     `orchestrator/tests/test_t911_alert_service.py`);
   - repository checks: **MM: test - repository checks** (default `tests/ops/architecture`);
   - Desk and dashboard node tests: **MM: test - Desk and dashboard node tests**;
   - before you commit: **MM: guards** must end with `GUARDS PASSED <sha>`.
   Run only the tests of the area you changed; the full gate runs once per release (docs/PROCESS.md 5b).
7. **Commit and push a branch** as described in [CLAUDE.md](../../CLAUDE.md) (work in a branch/worktree, `develop` is
   merged by the lead, never `--no-verify`; once per clone `git config core.hooksPath .githooks`). Record the work on
   a ticket: Run Task > **MM: tickets (board, read only)**; changes to tickets go through `python scripts/tasks.py`.

## 5. Stop it

Run Task > **MM: local copy DOWN** (`scripts\mm.ps1 dev down`). It removes the local containers and the `:dev` images
(the next start rebuilds them, so allow the build time again). The live app is not touched.

## 6. What you can and cannot debug

| What | Can you attach a debugger? |
|---|---|
| The web app in the browser | **Yes.** F5 > *Browser: ...* (the production build is minified, so breakpoints are rough; run the Vitest file for precise stepping) |
| Python helper scripts (`scripts/*.py`) | **Yes.** F5 > *Python: this file* (Windows Python) |
| Python services inside the containers (decisions, server, jobs, ...) | **No, not today.** The compose files publish only the web port and the images do not start a debug server. Attaching needs a compose / image change (a published debug port plus `debugpy`), which is a Claude change, not a settings change; it is written up as a follow-up. Until then: read container logs with the Docker extension, and reproduce the behaviour in a unit test |
| A Python test | The tasks run pytest in WSL (not attachable from Windows VS Code). To step through one, use the Remote - WSL extension (open the folder in WSL) and run the test with the debugger there |

## 7. Common problems

The first stop is the **Known problems** table in [docs/COMMANDS.md](../COMMANDS.md#known-problems-add-a-line-whenever-a-command-fails-for-an-environment-reason-and-fix-mmps1-in-the-same-commit).
The ones you will meet:

- Pipes, `$` or quotes vanish in a `wsl.exe ... bash -c` you typed by hand: known problem 2. Use the tasks.
- Port 3000 refuses connections after `wsl --shutdown`: known problem 10 (Docker stopped forwarding ports; restart the container).
- A Vitest file fails on `xlsx` versions: known problem 21 (shared WSL `node_modules`), not your change.
- `python3` does nothing on Windows: use `python` (known problem 12).
- A fresh machine has no recorded sessions, so the local copy opens nearly empty: copy the recordings (a replay
  volume) from the live PC first. A small sample-data set is a follow-up.
- Port 3000 already used by something else: stop it; `next dev` on 3000 was removed and must not be started.

More: [operator runbook](operator-runbook.md) (the live stack) and [architecture tour](architecture-tour.md).
