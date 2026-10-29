# MarketMind architecture tour (KT-3, T-2303)

**Draft 30 Oct 2026 — Claude to review with the owner.** Written against develop `933bef21`. Every path below exists
in that commit. Commands are copied from [docs/COMMANDS.md](../COMMANDS.md), the one command list; if a command here and
that file ever disagree, COMMANDS.md wins and this page is out of date.

This is a walk-through for an experienced developer who has not lived in this code. It explains what runs, who owns
what, how one price tick becomes a card on the Desk, and where to look when something is off. The deeper references
are [docs/ARCHITECTURE.md](../ARCHITECTURE.md) (section 2 is generated from
[docs/architecture/owners.yaml](../architecture/owners.yaml)), [mia/AGENTS.md](../../mia/AGENTS.md) and
[docs/DECISIONS.md](../DECISIONS.md).

---

## 1. The one sentence

MarketMind reads market data from Zerodha Kite (read-only), turns it into trade ideas, checks each idea against
alert-quality gates, and shows the result on the Desk for a human to decide. **It never places, modifies or cancels an
order.** There is no order code in the repository, and tests in the release gate fail if any appears.

---

## 2. What runs: 8 services and the collector project

Everything runs in Docker Desktop on one Windows PC (`utkarsh-1`). The list of services is
`deploy/docker/services.json`; their containers are defined in `deploy/docker/compose.yaml` (the app project
`marketmind-prod`) and `deploy/docker/compose.feed.yaml` (the collector's own project `marketmind-prod-feed`).
Service name = container name (`marketmind-prod-<name>`) = image name (`marketmind/<name>:<tag>`).

| Service | Code it owns | What it owns (owners.yaml) | Port in the stack | Capture? |
|---|---|---|---|---|
| `web` | `mia/web/` (Next.js) | every screen; the only published port | 3000 (published as 4000 live) | no |
| `server` | `mia/server/` | the Kite session and login, account reads (holdings, positions, orders, fills), news read adapter | 8000 | no |
| `decisions` | `mia/orchestrator/` | ideas, risk and alert gates, the one alert service, the Desk's take/watch rule | 8001 | no |
| `trades` | `mia/trade_tracker/` | the owner's own trades, fills, day net | 8002 | no |
| `market-data` | `mia/insight_data/` | Kite REST (quotes, instruments, history) through `mia/kite_limiter.py`; option chain, OI, PCR, walls; the minute Recorder | 8004 | **yes** |
| `live-signals` | `mia/signal_engine/` | the ONE Kite WebSocket: ticks, bars, observe-only signals | 8005 | **yes** |
| `jobs` | `mia/batch_scheduler/`, `mia/replay_lab/`, `mia/strategy_lab/`, `mia/market_events/`, `mia/data_quality/` | every scheduled job (`mia/config/batches.yaml`), the backtest and research | - | **yes** |
| `ai` | `aiad/` | local AI (Ollama / Qwen), news ingestion; advisory only | - | no |

- **The collector project.** `live-signals` is the collector. It runs in its own compose project with its own image
  (build context = `scripts/feed_context.py`'s import closure of `signal_engine`). An app deploy, rollback,
  `--remove-orphans` or watchdog restart never touches it; only `mm deploy collector <sha>` changes it, and only
  off-market (section 9 of the runbook).
- **Capture services** (`capture: true` in services.json: market-data, live-signals, jobs) record things that cannot be
  fetched again (ticks, minute snapshots). A restart of one in session loses data for good, so they are never rebuilt
  or restarted in session.
- **Shared code** every service may import is listed under `shared:` in owners.yaml: `mia/market_schedule.py`,
  `mia/market_observability/` (the only logging path), `mia/kite_limiter.py`, `mia/market_contracts/`,
  `mia/option_charges.py`, `mia/config_cache.py` and a few more.
- **Settings** live in `mia/config/*.yaml` and `deploy/ops.conf`; every one of them is explained by a row in
  `mia/config/settings_registry.yaml` (a guard fails when a key has no row).

```mermaid
flowchart LR
  subgraph feed["marketmind-prod-feed (collector project)"]
    ls["live-signals<br/>Kite WebSocket, ticks, bars"]
  end
  subgraph app["marketmind-prod (app project)"]
    web["web :4000"]
    server["server"]
    decisions["decisions"]
    trades["trades"]
    md["market-data"]
    jobs["jobs"]
    ai["ai"]
  end
  kws["Kite WebSocket"] --> ls
  krest["Kite REST"] --> md
  kacct["Kite account"] --> server
  ls --> decisions
  md --> decisions
  server --> trades
  decisions --> web
  trades --> web
  server --> web
  jobs -. "nightly backtest cache" .-> decisions
  ai -. advisory .-> web
  browser["Browser / phone"] --> web
```

Generated pictures of the real system (read from the source files) are in `docs/architecture/diagrams/`
(`1-containers.svg` ... `5-environments.svg`); regenerate them with `python scripts/architecture_diagrams.py`.

---

## 3. One tick's journey: from Kite to a Desk card

```mermaid
sequenceDiagram
  participant K as Kite WebSocket
  participant C as live-signals (collector.py)
  participant S as spool.py / bars.py
  participant D as decisions: ideas/service.py
  participant G as gates (backtest, liquidity, loss filters, risk)
  participant A as desk_action.py + alerts/service.py
  participant W as web Desk
  K->>C: tick
  C->>S: append to spool (write-ahead), then build 1m bar
  S-->>D: GET /bars/{token} (bars_read.py) via bar_source.py
  D->>D: idea pass on closed bars (same simulation as the backtest)
  D->>G: each entry idea checked
  G-->>A: verdicts
  A->>A: TAKE or WATCH; READY_TO_TAKE alert once per idea and session
  A-->>W: /monitor read model
  W->>W: Desk lanes and cards
```

| Step | What happens | Key file |
|---|---|---|
| 1. Tick arrives | One KiteTicker connection; never logs in, never writes the token, never imports an order API. A connection loss becomes a gap event for the REST back-fill. | `mia/signal_engine/collector.py` |
| 2. Tick is saved first | Every tick is appended to the crash-safe spool (`spool/YYYY-MM-DD/ticks-HH.ndjson`) before it is processed. | `mia/signal_engine/spool.py` |
| 3. Tick becomes bars | Tick -> 1-minute bar -> 5m / 15m / 60m. A bar closes when a later minute's tick arrives or the grace passes; late ticks are dropped and counted, never merged (no repainting). Pure code, no I/O. | `mia/signal_engine/bars.py` |
| 4. Bars are served | `GET /bars/{token}`: only CLOSED 1-minute bars, never the forming minute. | `mia/signal_engine/bars_read.py` |
| 5. Decisions picks a bar source | The one intraday bar path. Switch `ORCHESTRATOR_UNDERLYING_BARS`: `engine` = the collector's bars first, falling back to the market-data history endpoint when they are not complete and current; `kite_history` = history only. The live compose file sets `engine` (line in `deploy/docker/compose.yaml`); option contracts still read Kite history. | `mia/orchestrator/bar_source.py` |
| 6. The ideas engine runs | Live idea passes re-run the same deterministic simulation the backtest uses, over the session's closed bars so far; stable ids make repeated passes idempotent. | `mia/orchestrator/ideas/service.py` (staged family: `mia/orchestrator/ideas/staged.py`) |
| 7a. Backtest gate (advisory) | The idea's family + today's regime + the nightly gate cache -> `ELIGIBLE` or `HOLD` with reasons. Since D-011 (29 Oct) it is **advisory for every family** (`risk.yaml backtest_gate.mode: advisory`): shown on every card, never holds one. | `mia/orchestrator/ideas/backtest_gate.py` |
| 7b. Liquidity | An option idea needs a live quote (spread %, volume, OI) within `config/risk.yaml option_quality`, read from market-data's cached chain. Never calls Kite itself. | `mia/orchestrator/ideas/liquidity.py` |
| 7c. Loss filters | The staged family's three loss-cutting filters; one definition shared by the live pass and the backtest, so replay == live. | `mia/orchestrator/ideas/loss_filters.py` |
| 7d. Risk gate | Alert-quality checks only, failing CLOSED: a missing limit or input is UNAVAILABLE, never PASS. Personal limits are not gates (D-006). | `mia/orchestrator/ideas/risk_gate.py` |
| 8. Take or watch | The Desk's ONE take-or-watch rule: TAKE only when every check passes (live pending entry, time window, liquid, risk PASS, entry triggered on the right side, not through the stop); otherwise WATCH with one plain reason. | `mia/orchestrator/ideas/desk_action.py` |
| 9. Alert | The ONE alert service is the only creator of alerts; a TAKE row raises one `READY_TO_TAKE` alert per idea and IST session. | `mia/orchestrator/alerts/service.py` |
| 10. Read model | `/monitor` builds the Desk's read model (shared market facts once per body). | `mia/orchestrator/ideas/monitor.py`, `mia/orchestrator/ideas/read_views.py` |
| 11. Desk card | The browser never decides take or watch. The row model builds the lanes (My trades, Ready to take, Watch only, Finished); the cards draw the facts. | `mia/web/lib/desk-logic/desk-rows.js`, `mia/web/components/desk/DeskApp.jsx`, `mia/web/components/desk/deskCards.jsx` |

Things to remember about this path:
- The browser reaches services only through the web app's routes (`mia/web/lib/front-door-routes.json`).
- Every SQLite connection goes through `connect_db()` or `Repository.connect()` (WAL + busy_timeout).
- Demo, replay and simulated data is always labelled; it never looks like a live recommendation.

---

## 4. The backtest

- **Code:** `mia/replay_lab/backtest/` (`engine.py` replays the idea families over history using the live idea
  engines read-only; `cli.py`, `certify.py`, `approvals.py`, `regime_report.py`).
- **The gate cache and its fingerprint:** `mia/replay_lab/backtest/gate_store.py`. `gate_config_version()` hashes
  everything that changes a cell or a verdict: `ideas.yaml`, `strategies.yaml`, `costs.yaml`, `validation.yaml`, the
  `backtest_gate` block of `risk.yaml`, the `engine` and `gate_cache` blocks of `backtest.yaml`, and the code the
  backtest loads (`IMPLEMENTATION_FILES`). If the running code computes a different version than the stored run, every
  verdict reads as a version mismatch (stale) until the rebuild. `version_inputs()` names which input changed.
- **The night rebuild:** jobs in `mia/config/batches.yaml`, all in the after-close chain under the night hold:
  `backtest_fetch`, `backtest_run`, `backtest_certify`, `backtest_stale_rebuild`. `backtest_fetch` and `backtest_run`
  are `critical: true` (the night rest waits for them). `mia/replay_lab/backtest/stale_check.py` reports CURRENT /
  STALE and, outside the live window, rebuilds; the deploy also starts it after every app deploy. About 20 minutes with
  3 workers.
- **Who approves a family:** only the owner, with the commands in COMMANDS.md "Backtest" (never a job or an agent).
- Full detail: [docs/BACKTEST.md](../BACKTEST.md).

---

## 5. One clock: `mia/market_schedule.py`

Every decision that depends on the time of day asks this one module (it is the only reader of
`mia/config/session_schedule.yaml`; holidays in `mia/config/market_calendar.json`). It knows session state, pre-open,
close and bar finality, holidays and special sessions (Muhurat). An unverified day fails closed (no new alerts).
Times in config are **schedule anchors**, not clock times, for example `deploy/ops.conf`:
`FREEZE_START=CM_CAS.open-60m` (08:15 on a regular day), `FREEZE_END=FO.close+5m` (15:45),
`MORNING_START=CM_CAS.open-75m` (08:00). A special session moves all of them with it.

Never hard-code 15:30 or 09:15. In tests use a fixed clock; the test clock `MM_NOW` counts only with `MM_TEST_CLOCK=1`.

---

## 6. The board

- The task database `.collaboration/tasks.sqlite3` (git-ignored) is the single source of truth.
- `docs/board.json` is its committed copy; `docs/BOARD.md` is generated from it. Never edit either by hand.
- Every change goes through `scripts/tasks.py` (COMMANDS.md "Board"):

```bash
python scripts/tasks.py add --owner Claude --title "..." --details "what, files, acceptance, test"
python scripts/tasks.py update T-123 --status "IN REVIEW; <sha> ..."
python -X utf8 scripts/tasks.py show T-123
python -X utf8 scripts/tasks.py list --owner Codex
python scripts/tasks.py export --check
```

Commit `docs/board.json` and `docs/BOARD.md` with every change. DONE needs a recorded live check, not just tests.

---

## 7. Gate tiers and the guards

| Tier | When | What runs | Entry |
|---|---|---|---|
| While developing | every change | only the targeted tests of the changed area | the one-file commands in COMMANDS.md "Tests" |
| Before hand-back | agent done | the guard manifest `tests/guards.txt` on the committed branch; ends `GUARDS PASSED <sha8>` | `.\scripts\mm.ps1 guards <worktree>` |
| Dev gate | `git push origin develop` | pre-push hook `scripts/dev-gate.sh`: the guard manifest + syntax of changed files | automatic (`git config core.hooksPath .githooks` once per clone) |
| Change-impact gate | before every deploy | guards, syntax, the tests the change reaches since what runs live (`last-good.txt`), and always `tests/impact-always.txt` (safety: no order path, read-only Kite, no secrets; integrity on a schema change; collector continuity on capture code). Selection: `scripts/hotfix_plan.py impact`; runner `scripts/impact-gate.sh` | `.\scripts\mm.ps1 gate [sha]` |
| Hotfix check | in-session fix of one service | reduced gate `scripts/hotfix-check.sh` (target under 90 s) | `.\scripts\mm.ps1 hotfix <sha> <service>` |
| Nightly | after the night rest starts | the full suite incl. Playwright, as a **report** (never a blocker); each failed suite becomes a `[nightly] <suite> failed` ticket (`scripts/nightly_report.py`) | `.\scripts\mm.ps1 nightly [sha]` |

**The guards** (`tests/ops/architecture`, listed in `tests/guards.txt`) enforce ownership from owners.yaml, import
boundaries, the settings registry, citations for VALIDATED market rules, one indicator per language and more. They are
never weakened to pass: move the code to its owner, or add a reasoned, ticketed exception.

---

## 8. Logs, health and the slow list

| What | Where |
|---|---|
| Container logs | `docker logs marketmind-prod-<service>` (Docker `local` driver, 10 MB x 3 files) |
| Operations events index | `orchestrator-observability.sqlite3` (14 days hot), written through `market_observability` |
| Job results | System > Jobs; `jobs-state/batch_scheduler/state.json`; the chain summary (`chain_summary` job) |
| Health of every service | System > Health (`mia/web/components/system/SystemHealth.jsx`): Kite login, one card per service with **Restart…**, nightly jobs with the stale-backtest warning, data collection |
| Watchdog files | `local-data\docker\watchdog\`: `status.json`, `incidents.jsonl`, `service-alerts.json`, `restarts.json`, `rest-log.jsonl`, `storage.json`, `diagnostics\` |
| Slow list | System > Health card "Slow pages and APIs" (`mia/web/components/system/SlowPages.jsx`, same answer as `GET /api/operations/slow`); probe results in `local-data\perf-probe\` (`latest.json`); each slow page or read becomes one `[perf] ...` ticket, written uncommitted by the watchdog (switch `PERF_CAPTURE_ENABLED` in `deploy/ops.conf`) |
| Deploy history | `local-data\deploy-smoke\deploy-log.tsv`, `last-good.txt`, `good-history.txt` |
| Gate evidence | `local-data\gate-logs\<sha8>\` |
| Storage | System > Storage (store list and limits in `mia/config/storage_stores.json`) |

---

## 9. Safety rules (non-negotiable)

- **No order code.** `place_order`, `modify_order`, `cancel_order` are never called; the gate's always-run safety tests
  check it on every deploy.
- **Read-only Kite.** Kite MCP and every Kite caller are limited to a read-only allowlist; market REST goes through the
  shared limiter.
- **No Kite on a dev machine.** Kite allows one session per API key; a login on a dev machine logs the live machine
  out. The local copy (`mm dev up`, http://localhost:3000) refuses the Kite login.
- **No secrets.** Secrets live only in `local-data/docker/server-state/.env.local` on the host. Never read, print, log
  or commit them.
- **Gates fail closed; personal limits only advise (D-006).** **AI never approves, sizes or executes trades.**
- **Change freeze** 08:15-15:45 IST on trading days (`deploy/ops.conf`); the hotfix lane is the only way in.

---

## 10. Your first 5 changes

Targeted test commands below are COMMANDS.md's one-file templates with the file name put in. Before you hand back, run
`.\scripts\mm.ps1 guards <worktree>`; before you deploy, `.\scripts\mm.ps1 gate <sha>`.

**One Python test file** (template from COMMANDS.md "Tests"; swap the path):
```powershell
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/mia && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests/test_t911_alert_service.py'
```
**One Vitest file:** COMMANDS.md bullet "One client unit-test file (Vitest)": in a script file, copy `mia/web` to
`/dev/shm` without `node_modules` and `.next`, then `PATH=/opt/node/bin:$PATH bash
/mnt/d/MarketMind/scripts/collaboration-targeted.sh /dev/shm/vt tests/<file>.test.js`, and delete the copy.

### 1. Change a Desk wording (for example a "Watch only" reason)
- The reason text is decided by the server: `mia/orchestrator/ideas/desk_action.py` (for example
  `watch("Plan levels only: no entry yet")`). The web only draws it: `mia/web/lib/desk-logic/desk-rows.js`,
  `mia/web/components/desk/deskCards.jsx`.
- Tests: `orchestrator/tests/test_t2111_desk_action.py` (pytest), `tests/t2111-desk-take-watch.test.js` (Vitest). If the
  wording is in the backtest advisory line: `orchestrator/tests/test_t2261_backtest_advisory.py`.
- Rules: plain words, no internal codes on screen; never a buy word on a WATCH row. Check the look live in Chrome
  (skill `mm-live-check`), never with a screenshot test.

### 2. Add or change a chart toggle
- `mia/web/components/chart/toolbar-model.js` (the one toolbar: every line, pane and level is its own on/off button),
  the catalogue `mia/web/components/chart/catalogue.js`. Toggles are viewer display choices
  (`mia/web/lib/ui-core/viewer-prefs.js`); they never reach a service.
- Tests: `tests/t2340-chart-toolbar.test.jsx` (Vitest), plus `tests/live-chart.test.jsx` if drawing changes.
- Web-only change: the gate takes about half a minute; it can go out in session through the hotfix lane (`web`).

### 3. Change a settings value (with its registry row)
- The value: the real file under `mia/config/` (or `deploy/ops.conf`). The row: `mia/config/settings_registry.yaml`
  (its `default` must equal the committed value; a VALIDATED trading or safety value needs a primary-source
  `evidence` entry with URL, title and retrieved date, otherwise UNVALIDATED / UNCALIBRATED).
- Tests: `orchestrator/tests/test_settings_registry.py`; the citation guard `tests/ops/architecture` (COMMANDS.md
  "Architecture guards" line). If the client reads that file, regenerate its fixture: `cd mia && python -m
  orchestrator.config_context write`.
- Watch out: `ideas.yaml`, `strategies.yaml`, `costs.yaml`, `validation.yaml`, `risk.yaml backtest_gate` and
  `backtest.yaml` are in the backtest fingerprint, so the backtest is stale until the rebuild. `mia/config/` is never
  hotfixable: it waits for 15:45 and the change-impact gate.

### 4. Add a new test
- Put it next to the code: `mia/<service>/tests/test_t<ticket>_<what>.py` (pytest) or `mia/web/tests/t<ticket>-<what>.test.js`
  (Vitest); Desk JS node tests in `mia/tests/`.
- It must **fail on the old behaviour**, use mocked data and a fixed clock, check behaviour (never layout values or
  pixels), and carry `pytestmark = pytest.mark.timing` if it asserts on elapsed time (`tests/ops/test_t1709_timing_marker.py`).
- Run it with the one-file template. The change-impact gate picks it up when it imports or names the changed module.

### 5. Write a backtest report
- Pattern to copy: `mia/replay_lab/backtest/regime_report.py` (read-only on the gate cache), its test
  `replay_lab/tests/test_t2246_regime_report.py`.
- Run it after a finished run, in the jobs container (COMMANDS.md "Backtest"):
  `python -m replay_lab.backtest.regime_report` in `/opt/mia`; before the jobs image carries a new module, pipe it in:
  `Get-Content -Raw mia\replay_lab\backtest\regime_report.py | docker exec -i marketmind-prod-jobs sh -c "cd /opt/mia && python - --out /tmp/t2246" > regime_report.md`
- Never in market hours. A report changes no verdict; if it should, that is a ticket and an owner decision.
