# T-367 security and QA review: local API token for mutations

- **Reviewer:** independent Claude review agent. I did not write this change.
- **Date:** 9 Oct 2026, 21:30-22:30 IST (outside the freeze)
- **Scope:** commit `7144ce3` "feat(security): require local API token for mutations (T-367)". The other
  `--grep T-367` commits (`64eaf5f`, `37edaae`, `be3b166`, `5d36c0e`) are board and queue edits only. Reviewed at
  HEAD `e0ed31b`.
- **Method:**
  - Code reading of every writer.
  - Throwaway Orchestrator + Tracker started from a clean `git archive HEAD` (`/tmp/t367/src`), the way
    `tests/e2e/run-smoke.sh` does it, on spare ports 18001/18011/18021.
  - Real headless Chromium driving Desk v2.
  - curl matrix.
  - Vitest probes of `middleware.js` in the throwaway copy.
  - `precheck.sh all` and the desk e2e suites.
- **Safety:** live `:8001`/`:8000`/`:3000` were never contacted. No secret file was read. Only `stat` was run on
  `/etc/mia/*.env` and `/etc/aiad/aiad.env`.

## Verdict: **BLOCK**

The Python guard itself is sound: constant-time compare, fails closed, reads unaffected, nothing leaks. But the
release would break almost every legitimate write in the product on the live machine:

- **Desk v2 at :8001.** Every write is refused with 401: Acknowledge, Approve/Reject, AI ask/debrief, link
  enter/skip, refresh, alert cap, replay. The desk cannot hold a server-only token, and the guard has no browser
  path. This is proven in a real browser below.
- **The Next.js app on :3000.**
  - Every `/api/*` write gets 503, because the `mia-client` unit never receives `MARKETMIND_API_TOKEN`. The
    `EnvironmentFile` was added to `aiad-web` (:3100) instead.
  - Every `/mia-backend/*` write gets 401, because the middleware only injects the token for `/api/*`. The
    browser's `api-client.js` rewrites Athena writes to `/mia-backend/athena/...`.
- **Signal engine.** Every signal POST is refused (401), so they are recorded as REFUSED.
- **First deploy.** The services restart with `MARKETMIND_API_TOKEN_REQUIRED=1` **before** `install-suite.sh` writes
  the token, and nothing restarts them afterwards. Every write, including Tracker → inbox, then returns 503. This
  passes `verify.py`, because it accepts 503 on the replay POST.

T-367 cannot ship in the next release as built. The fixes are listed below. The smallest safe release is in
section "Conditions to unblock".

## Findings

### P0: release-blocking regressions

#### P0-1. Desk v2 (served by the Orchestrator on :8001) cannot write anything

- **Where:**
  - `mia/market_observability/web_guard.py:142-146` (the token check runs for every unsafe method; there is no
    browser or same-origin path).
  - `mia/orchestrator/api.py:356` (`require_api_token=True`).
  - `mia/deploy/systemd/mia-orchestrator.service.in:17-18` (`MARKETMIND_API_TOKEN_REQUIRED=1`).
- **Desk writers affected.** All of them use relative `/api/orchestrator/...` from the :8001 origin and send no
  token:
  - `dashboard/alert-acks.js:75` (ack/snooze), `:270` (alert cap), `:283` (history marks)
  - `desk-v2.js:1270` (Approve/Reject `decide`)
  - `desk-ai.js:175` (ask/debrief)
  - `ideas-view.js:1515` (approve with override), `:1838` (link enter/skip/unlink), `:2422` (replay ideas)
  - `desk-review.js:688` (replay ideas)
  - `replay-view.js:46` (replay kite)
  - `dashboard.js:502` (refresh)
  - `operations.js:35` (batch)
- **The embedded desk breaks too.** On this PC, `orchestratorDashboardUrl()` (`lib/backend-transport.js`) points
  the Athena-embedded desk at `http://127.0.0.1:8001`, so it hits the same guard.
- **Silent failure in the UI.** `alert-acks.js` `post()` returns `null` on a non-OK answer. In the browser test the
  Acknowledge button **disappeared after a 401**, so the user believes the alert was acknowledged. It comes back
  after a reload, or is never recorded server-side.
- **Proven in Chromium.** See Evidence B: every desk write returns 401 with the token configured, 503 with the
  token missing, and 200 on the legacy build.
- **Why it can't be fixed by "putting the token in the page":** the desk is unauthenticated on loopback. Any
  mechanism that hands the browser the capability, such as an inline token or a cookie set on `GET /`, also hands
  it to any local process that can `GET /`. The lead has to choose a model:
  - **(a) Recommended.** Split routes into two classes.
    - **Service routes** (machine-to-machine) require the token:
      - `inbox/events`, `inbox/personal-events`, `levels`
      - `signals/intraday`, `ban-list`, `ban-list/attempts`, `ban-list/fetch`
      - `operations/events`, `batch/daily`, `replay/kite` when no browser is involved
    - **Desk user actions** accept either the token or a same-origin browser request. A same-origin browser
      request means all of the following:
      - `Origin` is in the allowlist;
      - `Sec-Fetch-Site: same-origin`;
      - the Host guard is ON;
      - an `HttpOnly; SameSite=Strict` desk cookie, minted on `GET /` only for an allowed Host. This is a
        double-submit pattern against rebinding and blind cross-site POSTs.
    - Write down in `docs/DECISIONS.md` that local processes running as the operator are trusted for desk actions,
      as they are today.
  - **(b)** Add a desk login (like the LAN passcode, T-231) and bind writes to that session.
  - Either way, add a test that drives the real desk against a real Orchestrator with
    `MARKETMIND_API_TOKEN_REQUIRED=1` (see P1-4).

#### P0-2. Next.js client (:3000) never receives the token, so every `/api/*` write returns 503

- **Where:**
  - `mia/deploy/systemd/mia-client.service.in:15-19` has no `EnvironmentFile` and no `MARKETMIND_API_TOKEN`.
  - `middleware.js:29-30` returns 503 when the token is unset.
  - The commit added `EnvironmentFile=-/etc/aiad/aiad.env` to `deploy/systemd/aiad-web.service.in:19-21`. That is
    the **AIAD** web app on :3100, which has no code that uses the token. This looks like a unit mix-up.
- **Affected writes:**
  - Every write that reaches a Next `/api` route handler:
    - broker accounts/connect/complete/disconnect
    - finance, data-sources, knowledge sync, tickers scan/universe, zerodha syncs/imports, backtest run
    - `/api/web-access/login` and `/logout` (phone login is therefore broken too)
    - `/api/ux-designs/reviews` (UX approval page, see memory "UX design approval flow")
  - Writes that reach the Orchestrator through the `/api/orchestrator/*` rewrite, such as the desk over home Wi-Fi
    via `/orchestrator-ui`.
- **Proven.** The Vitest probe `no token: POST /api/orchestrator/alerts/ack -> 503` (Evidence D) and the commit's
  own test `web-access.test.js` ("...503") show the behaviour. The unit file shows that production has no token.
- **Fix:**
  - Give `mia-client` the token through a dedicated root-owned 0600 file, for example
    `EnvironmentFile=-/etc/mia/client.env` containing only `MARKETMIND_API_TOKEN`. Do not reuse
    `orchestrator.env`, which holds Kite/AIAD secrets the Next process does not need. Write that file in
    `install-suite.sh`.
  - Remove the useless `EnvironmentFile` and `MARKETMIND_API_TOKEN_REQUIRED` from `aiad-web.service.in`.
  - Add an ops test asserting `mia-client.service.in` loads the token file.

#### P0-3. Browser writes through `/mia-backend/*` are never given the token, so Athena and the Orchestrator return 401

- **Where:**
  - `middleware.js:25` only sets `needsApiToken` for `pathname.startsWith('/api/')`.
  - `lib/backend-transport.js:54-59` `backendUrl()` rewrites browser calls to `/api/{news|ai|knowledge|finance|zerodha|research|tickers|broker|settings|...}`
    into `/mia-backend/athena/...`, which `next.config.js:46-48` proxies straight to :8000/:8001/:8002.
- **Affected writes.** About 25 write calls in `lib/api-client.js` go to Athena: lines 16, 190, 207, 217, 247,
  327, 337, 509, 527, 574, 599, 612, 620, 630, 644, 650, 694, 710, 721, 731, 738, 762, 773, 780. These cover trade
  review, finance, knowledge sync/ask, portfolio CRUD, holdings sync, broker connect/disconnect, settings and AI
  POSTs. The Next route handlers the commit patched are mostly **not on the browser path**.
- **Orchestrator writes from the client are also affected.** They use `orchestratorBaseUrl()` =
  `/mia-backend/orchestrator`:
  - `api-client.js:145` (ban list)
  - `components/alerts-global/useGlobalAlerts.js:142` (global alert ack)
  - `components/session-v2/SessionV2.jsx:62,164` (ban fetch, alert cap)
  - `components/SessionControl.jsx:126`
  - `components/SignalHeatmapDashboard.jsx:85` (ideas scan)
  - `lib/telemetry.js:32` (client telemetry)
  - `lib/personal-trades.js:339` (tradebook import to Athena)
- **Proven.** Vitest probe (Evidence D): `POST /mia-backend/athena/knowledge/sync -> token injected: NO`,
  `POST /mia-backend/orchestrator/... -> NO`, `POST /orchestrator-ui/api/orchestrator/alerts/ack -> NO`, while
  `/api/orchestrator/alerts/ack -> yes`.
- **Fix.** Apply the same rule (origin check, then inject) to unsafe methods on every proxied backend prefix: the
  `isProxiedPath()` set already lists `/mia-backend`, `/orchestrator-ui` and `/api/(orchestrator|operations|market|providers)`.
  Add Vitest cases for each prefix.

#### P0-4. Signal engine submissions are refused

- **Where:** `mia/signal_engine/gateway.py:76` builds `httpx.AsyncClient(timeout=5.0)` with no token, and `:118`
  POSTs to `http://127.0.0.1:8001/api/orchestrator/signals/intraday`
  (`mia/config/signal_engine.yaml:47`).
- **Effect:** a 401 is `< 500`, so it is recorded as `REFUSED` with no retry. This happens in observe mode too:
  the engine always POSTs and the Orchestrator decides "observed". So the observed-signals panel stops filling.
  `mia-collector` already loads `orchestrator.env`, so the token is available but unused.
- **Fix:** send `X-MarketMind-API-Token` from `os.environ` on the gateway client, and add a test with a
  `MockTransport` asserting the header.

#### P0-5. First deploy leaves the Orchestrator and Athena failing closed (503 on every write)

- **Where:**
  - `scripts/marketmind.sh:140-143` runs `mia update` and then `install-suite.sh --update`.
  - `mia update` runs `bootstrap-wsl.sh`. It renders the new units with `MARKETMIND_API_TOKEN_REQUIRED=1` and
    restarts all units (`bootstrap-wsl.sh:379`) while the env files have no token yet.
  - `install-suite.sh:381-386` then appends the token to `/etc/mia/orchestrator.env` and `athena.env`, but restarts
    the services only on the "register MIA with AIAD" branches (`:402`, `:415`).
  - On a machine that is already registered, which is the live laptop, **nothing restarts**.
- **Effect until the next restart or reboot:** every write to :8001/:8000 returns 503 "Local API token is not
  configured". This includes Tracker → inbox events, personal events, levels, ban-list push, the telemetry from
  every service, and every desk action. Evidence C shows this state on port 18011.
- **Why verify does not catch it:** `verify.py:217-228` treats HTTP 503 on the replay POST as a "stated reason"
  pass. The release would be **kept**.
- **After a later restart:** `verify.py` sends no token, so the replay check returns 401 → FAIL, and the next
  `marketmind update` **rolls back**. `marketmind.sh` exports the token for verify (`load_local_api_token`), but
  `verify.py` never reads it.
- **Fix:**
  - Generate and write the token **before** any unit restart. Put it in `bootstrap-wsl.sh`'s "configuration" step,
    or have `install-suite` restart `mia-orchestrator mia-athena mia-tracker mia-client mia-collector` whenever it
    changed or added the token.
  - Make `verify.py` send the token on its POST and treat 401 or 503-not-configured as FAIL.
  - Add an ops test for the order.

### P1: must fix before DONE

#### P1-1. DNS rebinding turns the Next middleware into a token-minting deputy

- **Where:**
  - `lib/cross-site.js:21-22` accepts `Origin == http://<Host>` for any Host.
  - `lib/web-access.mjs:61` makes the Host guard opt-in (`MIA_HOST_GUARD`), and it is not set by any unit or
    installer.
  - `middleware.js:33-39` then injects the token.
- **How the attack works.** A page on `rebind.attacker.test` that re-resolves to 127.0.0.1 sends
  `Host: rebind.attacker.test:3000`, `Origin: http://rebind.attacker.test:3000` and `Sec-Fetch-Site: same-origin`.
  It passes and **receives the token server-side**, so it can approve, reject or acknowledge through
  `/api/orchestrator/*`.
- **Proven:** Vitest probe `rebinding: status 200 token injected: YES` (Evidence D).
- **Before T-367 vs now.** Before T-367 the same request also passed. But T-367's stated purpose includes the
  "host guard decision" (board row), and the token now gives a false sense of protection.
- **Fix:**
  - For unsafe methods, refuse a non-loopback Host unless it is a configured LAN host. Make the Host check
    unconditional for writes, independent of `MIA_HOST_GUARD`.
  - Drop the `own` host shortcut for writes.
  - Add a Vitest case.

#### P1-2. The release gate cannot see any of the P0s

- `tests/e2e/run-smoke.sh` starts the Orchestrator without `MARKETMIND_API_TOKEN_REQUIRED`/`MARKETMIND_API_TOKEN`,
  and the smoke performs no POST.
- The desk e2e suites (`tests/e2e/*-ui.cjs`) serve fixture APIs, not the real guard.
- `precheck` and the release gate pass while the product is broken (see Evidence E).
- **Fix:** run the smoke with `MARKETMIND_API_TOKEN_REQUIRED=1` and a generated test token, and add a desk write to
  it (Acknowledge plus an Approve on a fixture inbox item) that must return 2xx.

#### P1-3. The ticket's own tests are mostly grep tests

- `tests/ops/test_local_api_token_wiring.py` asserts strings exist (for example, that `aiad-web` loads `aiad.env`).
  It checks no behaviour, and it enshrines the wrong unit.
- **Fix:** replace these with behavioural tests:
  - every unit that hosts a writer or the Next app loads the token;
  - every `.post(` to `:8001`/`:8000` in `mia/` either sends the header or is allowlisted;
  - the middleware covers every proxied prefix.

#### P1-4. Acknowledge failure is silent

- `alert-acks.js:73-79` swallows non-OK answers, and the row disappears anyway (seen in Evidence B).
- This is independent of T-367, but T-367 makes it reachable on every click.
- **Fix:** keep the row and show "not saved (HTTP n)". This should be its own ticket.

### P2

- **P2-1. Restart and rotation.** A changed token in `aiad.env` is copied into the MIA env files, but the running
  services keep the old one, which gives mismatched tokens until a restart. Restart the consumers whenever the
  value changes, and document the rotation steps in `docs/OPERATIONS.md`.
- **P2-2. Least privilege.**
  - The source of truth is `/etc/aiad/aiad.env`, so every AIAD unit (`aiad-api`, `-warm`, `-cool`,
    `-knowledge-intake`, `-reference-daily`, `aiad-web`) now has `MARKETMIND_API_TOKEN` in its environment and
    needs none of them.
  - The Claude/Codex CLI children do **not** inherit it: `aiad/src/aiad/providers/cli_agents.py:61-66` and
    `security/env.py:23-36` use allowlists. I verified that, so it is not a credential-to-AI leak. It is still
    broader exposure than needed.
  - Fix: keep the token in `/etc/mia/` (for example `/etc/mia/api-token.env`, root 0600) and load it only in the
    MIA units that write.
- **P2-3. Fail-closed message.** The 503 body "Local API token is not configured" is right for a fail-closed guard.
  But the desk shows it as "AI assistant unavailable: Local API token required/..." with no operator hint. Add a
  `marketmind doctor`/`verify` check that names the fix.

### P3

- **P3-1. Non-ASCII token header crashes the guard (500).**
  - `hmac.compare_digest(str, str)` raises `TypeError` for non-ASCII str (`web_guard.py:98`).
  - Evidence: `non-ASCII token header -> HTTP 500 Internal Server Error`.
  - It still fails closed, but it produces a 500 with a traceback.
  - Fix: compare `supplied.encode('latin-1', 'replace')` with `expected.encode()` as bytes, and catch
    `TypeError` → 401.
- **P3-2. Token visible in process listings.** `install-suite.sh` passes the token on `sed` command lines
  (`setenv_a`/`setenv_file`), so it is briefly visible in `ps`/`/proc/*/cmdline` to other local users. Write it
  with a temp file plus `mv`, or with `python3` reading it from stdin.
- **P3-3. Unused export.** `scripts/collect-diagnostics.sh:13-16` exports the token into the diagnostics shell,
  but no command there uses it. Remove it: each `run` child inherits it, and the redaction is pattern-based.
- **P3-4. Middleware mismatch.** `middleware.js:28` requires an `Origin` for `/api` writes, but
  `crossSiteRefusal` deliberately lets header-less server-side calls through. Today no server-side code POSTs to
  Next's own `/api`, so this is fine. Note it in the comment.
- **Observation, not T-367.** The throwaway Orchestrator/Tracker started like `run-smoke.sh` showed **real personal
  closed trades** on the desk (13 closed today). Some personal-trades path is not redirected to the temp
  databases, so the smoke harness is not fully isolated. This should be a separate ticket. Because of it, I kept the
  screenshots out of the repository (they stay in `/tmp/t367`).

### What is correct (verified)

- **Constant-time compare.** `hmac.compare_digest` (`web_guard.py:98`).
- **Fails closed.**
  - Required but unset → 503 on every unsafe method.
  - Reads (`GET`) stay open.
  - `PUT` without a token → 401 before routing.
  - (Evidence A)
- **Token sources the guard ignores.** A token in the query string or a cookie is ignored (401). Only the header
  counts.
- **Cross-site rules hold with the token in place.** A foreign `Origin`, `Origin: null` and
  `Sec-Fetch-Site: cross-site` are refused with 403 before the token check. A CORS preflight from a foreign origin
  gets 400 and is not allowed. `x-marketmind-api-token` is not in the Orchestrator's CORS `allow_headers`.
- **Generation.** `secrets.token_urlsafe(32)` (256-bit) is generated once and reused when present (idempotent), and
  `unset MARKETMIND_TOKEN` runs at the end.
- **Storage.** `/etc/mia/orchestrator.env`, `/etc/mia/athena.env` and `/etc/aiad/aiad.env` are all `600 root:root`
  on this machine (`stat`). systemd reads them as root.
- **No exposure:**
  - Not in a URL, a log line or an error body. The 401/503 bodies are generic, and the token string appears 0 times
    in the Orchestrator log and 0 times in the served desk assets.
  - No `NEXT_PUBLIC_*` variable. `server-api-token.js` reads `process.env.MARKETMIND_API_TOKEN`, which Next does not
    inline into client bundles.
- **MCP.**
  - `mcp_sse_client.py:37-44` `READ_ONLY_TOOLS` is unchanged and read-only: no `place_order`/`modify_order`/
    `cancel_order`/GTT write tools.
  - The REST token is not sent to the MCP host. The MCP `_post` headers are `Content-Type` only.
  - `follow_redirects=False` is kept.
- **Internal writers that do forward the token:**
  - Tracker outbox (`trade_tracker/api.py:72-74`)
  - personal events and levels (`personal_trades.py:693-696`, `:1520-1523`)
  - telemetry client (`market_observability/client.py:104-108`)
  - ban-list CLI and timer (`market_events/cli.py:48-69`, `scripts/ban_list_cli.py:106-112`)
  - `marketmind ban-list` (`load_local_api_token`)
  - These units all load `orchestrator.env`.
- **Writers with no affected POSTs:** watchdog, notifier (`telegram_bot`), AIAD connectors and intake, batches,
  `go_no_go.py`, `fault_drill.py`. They use GET only, or post to other services.

## Writer inventory (how each legitimate writer gets past the guard)

| Writer | Target | Mechanism in 7144ce3 | Result on the live machine |
|---|---|---|---|
| Desk v2 / old desk at `127.0.0.1:8001` (and Athena-embedded) | :8001 | none | **401** (P0-1) |
| Desk over home Wi-Fi `/orchestrator-ui` → `/api/orchestrator/*` | :3000 → :8001 | Next middleware injects | **503** (P0-2, no token in `mia-client`) |
| Next pages → Next `/api/*` route handlers | :3000 → :8000 | middleware + `withLocalApiToken` | **503** (P0-2) |
| Next `api-client.js` → `/mia-backend/athena/*` | :8000 | none | **401** (P0-3) |
| Next components → `/mia-backend/orchestrator/*` (global ack, ban list, alert cap, scan, telemetry) | :8001 | none | **401** (P0-3) |
| Tracker outbox, personal events, levels | :8001 | header from env | OK after a restart; **503 on first deploy** (P0-5) |
| Signal engine gateway | :8001 | none | **401 → REFUSED** (P0-4) |
| Telemetry client (all Python services) | :8001 | header from env | OK where the env has it |
| Ban-list timer / CLI / `marketmind ban-list` | :8001 | header from env | OK |
| `verify.py` replay POST | :8001 | none (env exported but unused) | 503 accepted as a pass on first deploy, **401 FAIL → rollback** later (P0-5) |
| AIAD web (:3100) `/api/aiad/*` | AIAD :8766 | n/a (not guarded) | OK; the token env added there is unused |
| Watchdog, notifier, batches, AIAD intake | GET only | n/a | OK |

## Evidence

### A. curl matrix (throwaway Orchestrators; `t367_curl.sh`)

| Request (`POST /api/orchestrator/refresh` unless noted) | :18001 token set | :18011 required, no token | :18021 legacy |
|---|---|---|---|
| no token, no Origin (curl) | 401 | 503 | 200 |
| Origin `http://evil.example` | 403 | 403 | 403 |
| Origin `null` | 403 | 403 | 403 |
| `Sec-Fetch-Site: cross-site` | 403 | 403 | 403 |
| same-origin browser headers, no token | 401 | 503 | 200 |
| wrong token | 401 | 503 | 200 |
| token only in query string | 401 | 503 | 200 |
| token only as cookie | 401 | 503 | 200 |
| correct token header | **200** | 503 | 200 |
| `PUT` no token | 401 | 503 | 405 |
| `GET /status` no token | 200 | 200 | 200 |
| foreign CORS preflight | 400 | 400 | 400 |

The 401 body is `{"detail":"Local API token required"}`. The 503 body is
`{"detail":"Local API token is not configured"}`. The token string appears 0 times in the Orchestrator log and 0
times in the served `index.html`, `desk-v2.js`, `dashboard.js`, `alert-acks.js` and `desk-ai.js`.

### B. Real Chromium, Desk v2 (`/?desk=v2`), SIMULATED fixture inbox event (`t367_browser.cjs`)

| Action from the desk page | :18001 token set | :18011 no token | :18021 legacy |
|---|---|---|---|
| Seed fixture event (server-side, as the Tracker does) | 200 (with token) | **503** | 200 |
| **UI click "Acknowledge"** | **401**, and the button vanished anyway | not rendered (seed refused) | 200 |
| **UI "Ask" in the AI assistant** | **401**; the desk shows "AI assistant unavailable: Local API token required" | 503 | 200 |
| alert-acks.js `POST /alerts/ack` | 401 | 503 | 200 |
| alert-acks.js `POST /alerts/snooze` | 401 | 503 | 200 |
| alert-acks.js `POST /ui-prefs/alert-cap` | 401 | 503 | 200 |
| alert-acks.js `POST /alerts/history/marks` | 401 | 503 | 200 |
| desk-v2.js `POST /inbox/{id}/reject` | 401 | 503 | 200 |
| desk-v2.js `POST /inbox/{id}/approve` | 401 | 503 | 409 "Already REJECTED" (the route works) |
| ideas-view.js `POST /links/{id}/skip` | 401 | 503 | 404 (no such link; the route works) |
| desk-ai.js `POST /desk/ai/ask` | 401 | 503 | 200 |
| dashboard.js `POST /refresh` | 401 | 503 | 200 |
| operations.js `POST /api/operations/batch` | 401 | 503 | 200 |

Notes on the browser run:

- The fixture is a TRADE `TARGET_HIT`, so no Approve button rendered. Approve/Reject were sent from the desk page
  with the desk's own body and headers. The browser added `Origin` and `Sec-Fetch-Site: same-origin` exactly as for
  a click.
- A foreign page (`http://evil.test`) could not reach 127.0.0.1 at all: Chromium's local-network protection blocks
  it, so this is defence in depth. The server-side foreign-origin refusal is shown in A.
- Everything ran headless at 1440x900 against the throwaway database in SHADOW mode. Nothing was approved on any
  live desk.

### C. First-boot state

:18011 reproduces a unit with `MARKETMIND_API_TOKEN_REQUIRED=1` and no token. This is the state after
`bootstrap-wsl.sh:379` restarts the services and before (or without) any restart after `install-suite` writes the
token. Every write gets 503, including the Tracker's inbox event and the desk.

### D. Next middleware probes (Vitest in the throwaway copy; nothing added to the repository)

```
backendUrl(/api/knowledge/sync) = /mia-backend/athena/knowledge/sync
backendUrl(/api/broker/accounts) = /mia-backend/athena/broker/accounts
POST /mia-backend/athena/knowledge/sync -> status 200 token injected: NO
POST /mia-backend/orchestrator/api/orchestrator/alerts/ack -> status 200 token injected: NO
POST /orchestrator-ui/api/orchestrator/alerts/ack -> status 200 token injected: NO
POST /api/orchestrator/alerts/ack -> status 200 token injected: yes
POST /api/broker/accounts -> status 200 token injected: yes
no token: POST /api/orchestrator/alerts/ack -> 503
rebinding: status 200 token injected: YES
```

### E. Test suites (clean copy of HEAD `e0ed31b` in WSL)

- **Desk e2e** (`tests/e2e/*-ui.cjs`, `PLAYWRIGHT_BROWSERS_PATH=/home/utkarsh/.cache/ms-playwright`): all 10
  passed: alert-acks, alerts-fx, coach, desk-v2, ideas-view, observed, outcomes, picks, plan, scanner. They use
  fixture APIs, so they cannot see P0-1 to P0-5.
- **Browser smoke** (`tests/e2e/run-smoke.sh`): SMOKE PASSED. It runs without the token flag (P1-2).
- **`precheck.sh all`:** FAILED, but on items unrelated to T-367. The first run skipped client e2e and visual
  regression because port 3110 was taken by a concurrent run, so I re-ran `client` and `ops`.
  - **Client:**
    - vitest: 84 files, 1,298 tests passed.
    - Client e2e: 15 specs, 96 passed, 10 quarantined.
    - Visual regression: 2 failed, both
      `t595-portfolio-single-screen.spec.ts:114` (portfolio at 1366x768 and 1673x908). The baselines are stale
      after HEAD `e0ed31b` "Distribute empty Portfolio content"; this is not T-367.
  - **Python:**
    - orchestrator: 2,803 passed, 24 skipped
    - signal_engine: 745 passed
    - trade_tracker: 204 passed
    - insight_data: 117 passed
    - market_observability: 10 passed
    - athena: 543 passed
  - **Ops:**
    - 445 passed and 1 failed: `tests/ops/test_study_fresh_export.py::test_fresh_session_behaviour`. This is the
      known `/tmp` path through PowerShell problem already recorded on the board, not T-367.
    - In a plain clean copy outside precheck, ops gives 446 passed.
  - None of these suites runs the guard with `MARKETMIND_API_TOKEN_REQUIRED=1` against a real browser writer
    (P1-2). Green suites here do not show that the product works.

## Conditions to unblock (for the lead)

1. **Smallest safe release.** Remove `Environment=MARKETMIND_API_TOKEN_REQUIRED=1` from
   `mia-orchestrator.service.in` and `mia-athena.service.in`, or ship `require_api_token=False`.
   - The guard then stays a no-op while the token is unset.
   - **But** `install-suite` would still write `MARKETMIND_API_TOKEN` into `orchestrator.env`/`athena.env`, which
     arms the guard (`web_guard.py:96-99`: a set token is enforced even when not required). So the
     `install-suite` hunk must also be held back.
   - Without both changes, T-367 cannot be in the next release.
2. **Full fix, in order:**
   - P0-1: route classes plus desk browser path, decided by the lead.
   - P0-2: `mia-client` token file.
   - P0-3: middleware covers every proxied prefix.
   - P0-4: signal engine header.
   - P0-5: token written before restart, restart on change, `verify.py` sends the token and treats 401/503 as
     FAIL.
   - P1-1: unconditional Host check for writes.
   - P1-2: smoke with the flag on and a desk write.
3. **Re-review:** repeat Evidence A-D on a throwaway stack that includes the Next client (built with throwaway
   backend ports). Then get user acceptance on the live machine outside 08:15-15:45 before DONE.

Scratch scripts used, which are not part of the repository: `t367_start.sh`, `t367_curl.sh`, `t367_browser.cjs`,
`t367-review.test.js`, `t367_e2e.sh` and `t367_nonascii.sh`, in the agent scratchpad. Their runtime output is in
`/tmp/t367/` in WSL.
