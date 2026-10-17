# T-490 / T-367 security scope (17 Oct 2026, develop HEAD eac82652, Docker runtime)

Written before any code change. Sources: `rereview-2026-10-09/platform-claude.md` (F-01..F-19),
`stakeholder-findings-status-2026-10-09.md` (Security), `deploy/docker/compose.yaml`, and read-only checks on this
machine (UTKARSH, listed in `deploy/live-machines.txt`). No secret file was opened; container environments were
filtered to `ROLE|HOST_GUARD|ALLOWED` names only.

Busy files (other agents, not edited here): `mia/orchestrator/api.py`, `ideas/router.py`, `ideas/store.py`,
`ideas/monitor.py`, `engine.py`, `contract_validity.py`, `risk.py`, `session.py`.

## 1. What the Docker runtime exposes today (evidence)

- **Published ports:** only the client, `127.0.0.1:3300 -> 3000` (`compose.yaml:87-88`). `Get-NetTCPConnection`
  on this machine: the only MarketMind listener is `127.0.0.1:3300`. Nothing listens on 3000, 3017, 3100,
  8000-8005 or 8766 on Windows.
- **Tailnet:** `tailscale serve status` -> `https://utkarsh-1.tailfa041a.ts.net (tailnet only) / proxy
  http://127.0.0.1:3300`. That is the only remote entry; no Funnel, no LAN gateway (the `mia-lan-gateway` unit is
  gone from the repository).
- **Backends** (athena, orchestrator, tracker, insight-data, signal-engine, scheduler, aiad) sit on the `backend`
  network, which is `internal: true` (`compose.yaml:530-532`). No browser reaches them except through the client's
  `/mia-backend/<service>/*` rewrites (`next.config.js:41-43`) and `/api/*` route handlers.
- **Containers:** uid 10001, `read_only`, `cap_drop: [ALL]`, `no-new-privileges` (`compose.yaml:23-28`).
- **Who accepts writes:** every backend POST/PUT/PATCH/DELETE route, reachable by (a) any browser page that gets a
  request through `:3300` and (b) any other container on `backend`. Guards on (a): Next middleware cross-site check
  plus the backends' `web_guard` Origin / `Sec-Fetch-Site` check. No token on either path.
- **Machine role:** the client container runs `MARKETMIND_ROLE=live` (T-917). **The athena container has no
  `MARKETMIND_ROLE`** (`docker inspect`; `compose.yaml` passes it to `client` only).

## 2. Broker-login path (T-490)

| Step | Browser route (Next) | Athena route | Who can trigger it today |
|---|---|---|---|
| Save key + secret | `POST /api/broker/kite/credentials` | `POST /broker/kite/credentials` | Any same-origin page on localhost or the tailnet; also `POST /mia-backend/athena/broker/kite/credentials` |
| Open Kite login | `GET /api/broker/kite/login` (302 to kite.zerodha.com) | `GET /broker/kite/login` | Anyone who can load the app |
| Token exchange (saved secret) | `POST /api/broker/kite/complete` | `POST /broker/kite/complete` | Same as save; also via `/mia-backend/athena/...` |
| Token exchange (key+secret in body) | `POST /api/broker/kite/connect` | `POST /broker/kite/connect` | Same |
| Disconnect | `POST /api/broker/kite/disconnect` | `POST /broker/kite/disconnect` | Same |

- **Role check:** none on the server. Settings v2 only prints "Development PC: never log in here"
  (`SettingsV2.jsx:116`) and skips the status read on dev; nothing stops a dev machine from completing the exchange.
  Because `/mia-backend/athena/*` reaches Athena directly, the only place a check covers every path is **Athena**.
- **Passcode / PIN:** none exists. The owner retired the Wi-Fi passcode for Tailscale-only access (D-27, 12 Oct);
  the 9 Oct "desk writes need a desk login" decision (DECISIONS.md) is not built. Owner item, not re-opened here.
- **Secrets to the browser:** the access token, key and secret never reach a JSON body (`broker-dto.js` strips
  sensitive keys; tests `test_kite_key_exposure.py`, `kite-credentials-guard.test.js`). Still true.
- **Incident records:** Docker watchdog (`deploy/docker/watchdog.py`) writes `incidents.jsonl` (decision rows,
  restart stderr up to 200 chars) and, before an Orchestrator restart, `diagnostics/<stamp>-<name>.log` = the raw
  last 10 minutes of `docker logs`, **not redacted**. Service logs pass `market_observability` redaction, but
  uvicorn/tracebacks/stack dumps written to stdout do not all go through it.

## 3. Findings and status

Status: TRUE = still true on develop in Docker; MOOT = applies only to the retired WSL/systemd runtime; ADDRESSED =
fixed earlier; DECIDED = owner decision. "Busy" = the fix needs a busy file.

| # | Finding | Status (evidence) | Sev | Fix | File(s) | Busy |
|---|---|---|---|---|---|---|
| B-1 | Dev machine can complete a Kite login (no server role check) | TRUE (sec. 2) | HIGH | Athena refuses save/login/connect/complete unless the machine role is `live`, with a plain 403; compose passes `MARKETMIND_ROLE` to athena | `athena/app/ai/src/services/machine_role.py` (new), `controllers/broker_controller.py`, `deploy/docker/compose.yaml`, Next `broker-controller.js` (pass the reason through) | no - **BUILT** |
| B-2 | DNS rebinding against `:3300`: host guard off by default, and `crossSiteRefusal` accepts an Origin equal to the request's own Host, so a rebinding page (Origin = Host = `rebind.example:3300`) can read and **write** through the client | TRUE (`lib/host-guard.mjs:12`, `lib/cross-site.js:22`) | HIGH | Client host guard on by default (loopback, `*.ts.net`, `MIA_ALLOWED_HOSTS`); `MIA_HOST_GUARD=off` is the explicit opt-out | `client/lib/host-guard.mjs` | no - **BUILT** |
| B-3 | `/mia-backend/*` writes skip the client cross-site check, and the middleware then rewrites any Origin (also a foreign one) to `http://127.0.0.1:3000`, so the backend's Origin check is laundered; only `Sec-Fetch-Site` still protects (absent in older browsers) | TRUE (`middleware.js:23-30`) | MEDIUM | Refuse cross-site writes on every proxied path before the Origin rewrite | `client/middleware.js` | no - **BUILT** |
| B-4 | Watchdog diagnostics log is raw `docker logs` (unredacted); restart stderr in incidents unredacted | TRUE (`watchdog.py:176-179, 196`) | MEDIUM | Pass both through the shared `market_observability/redact.py` (one redaction engine); withhold the capture when redaction cannot load | `deploy/docker/watchdog.py` | no - **BUILT** |
| B-5 | No passcode / desk login for writes | DECIDED in part (D-27 retired the passcode, Tailscale is the wall); 9 Oct desk-login decision unbuilt | MEDIUM | Owner to confirm whether the 9 Oct desk login still stands after D-27 | - | owner |
| S3 / F-10 | Unauthenticated writes (loopback, now: any container on `backend`) | TRUE; the T-367 token was reverted; `MARKETMIND_API_TOKEN_REQUIRED=1` in compose is read by no code (transformation README 2.4) and pinned by `test_docker_compose_contract.py:149` | MEDIUM (internal network only) | Service-to-service token on mutating routes, desk path per DECISIONS 9 Oct; remove or honour the dead flag | Orchestrator routes in `api.py`, ideas router | **busy** |
| F-09 | Host guard off by default on the Python services | MOOT in Docker for browsers (backends not published, `internal: true`); the client guard (B-2) now covers the only browser entry. Turning the Python guard on would also need the compose service names allowed | LOW | Keep off in Docker; decide with the WSL retirement | `market_observability/web_guard.py` | no (deferred, needs live check of proxied Host names) |
| Weak loopback prefix | String-prefix loopback checks (T-434) | ADDRESSED: `orchestrator/loopback_url.py` parses the host; the grep for `startswith('http://127` / `localhost` prefixes finds none outside tests | - | - | - | - |
| ML R-010 | Env service URLs without loopback check | PARTLY: `picks.py:803`, `market_context.py:379` now use `require_loopback`; `card_risk.py:34` uses `is_internal_service_url`. Not re-verified line by line | LOW | - | ideas files | busy |
| AIAD least privilege | MIA's AIAD client token | PARTLY: client routes are bearer + `intelligence` scope only and refuse browsers (`aiad/api/app.py:341-361`); the session-token routes (`/v1/apply`, `/v1/propose`) are loopback-Host only and unreachable in Docker (no published port). But `Run-Docker.ps1:178` creates the `mia` client with **all capabilities** | LOW | `client add mia --capability ...` with the list MIA uses (`market/*`, `knowledge/publish`, `knowledge/search`, `knowledge/purge`) | `deploy/docker/Run-Docker.ps1` | no, but needs a live token re-issue: lead/owner |
| UD-12 / :3017 | `next dev` preview can write to the live system | MOOT in Docker: nothing listens on 3017 and the live backends are not published, so a preview has no live backend to write to. Would return if a backend port were published | LOW | Keep backends unpublished (contract test exists) | - | - |
| F-01 | Root runs mia-writable code | MOOT (systemd). Docker: non-root, read-only rootfs, cap_drop ALL | - | Retire WSL units | - | - |
| F-02 | Scheduled task stops on battery | TRUE for the **Docker** watchdog too: `Install-DockerWatchdog.ps1:26` has no `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries` (LAPTOP-33V4IGM1 is a live machine) | MEDIUM | Add both switches + static test | `deploy/docker/Install-DockerWatchdog.ps1` | no - **BUILT** |
| F-03, F-04 | Repair / WSL keep-alive | MOOT (WSL); Docker restarts are `restart: unless-stopped` + host watchdog | - | - | - | - |
| F-05 | Two Ollama runtimes | MOOT for WSL; Docker uses the Windows Ollama only (`AIAD_OLLAMA_URL=host.docker.internal`) | - | - | - | - |
| F-06 | Update stashes the shared checkout | Not security; ops (T-504) | - | - | - | - |
| F-07 | Gate SKIP counts as pass; no server-side gate record | TRUE in part (`release-gate.sh:88,134,340,348`) | MEDIUM | T-504 (release tooling) | - | out of scope |
| F-08 | Dev gate load in session | ADDRESSED: `dev-gate.sh:48` syntax-only unless `DEV_GATE_TESTS=1` | - | - | - | - |
| F-11, F-18 | Watchdog alerts / coverage | Covered by T-491 / T-445 | - | - | - | - |
| F-12 | Incident files world-readable | MOOT (WSL `/var/log`); Docker incidents are under the user's `D:\MarketMind\local-data` | - | Content redaction is B-4 | - | - |
| F-13 | Token on curl argv | MOOT (WSL watchdog.sh); the Docker watchdog sends no token | - | - | - | - |
| F-14, F-16, F-17 | journald, freeze coverage of `marketmind restart`, apt | MOOT (WSL) | - | - | - | - |
| F-15 | Firewall rule for 100.64.0.0/10 on :3000 | Not re-checked (Windows firewall, owner machine settings; changing it is a system setting) | LOW | Owner removes the stale rule | - | owner |
| F-19 | Env files 640 root:mia | MOOT (WSL); Docker reads `athena-state/.env.local` inside the container only | - | - | - | - |
| 20-security | Alert ack/snooze POST has no auth | TRUE, same as S3 | MEDIUM | S3 | `api.py` | **busy** |

Counts (30 rows counting grouped findings singly): TRUE 8 (B-1..B-4, F-02 built here; S3/F-10, alert ack, F-07
not), PARTLY 2 (R-010, AIAD capabilities), ADDRESSED 2 (prefix checks, F-08), MOOT in Docker 13 (F-01, F-03, F-04,
F-05, F-09, F-12, F-13, F-14, F-16, F-17, F-19, UD-12/:3017), owner 2 (B-5, F-15), other tickets 3 (F-06, F-11, F-18).

## 3a. Built (working tree, not committed)

| Item | Change | Test (fails on HEAD code) |
|---|---|---|
| B-1 | `src/services/machine_role.py` (same order as `mm_policy.machine_role`; unknown = refused); `broker_controller.py` adds a `_live_machine_only` dependency to credentials / login / connect / complete (403, plain reason; status and disconnect stay open); `compose.yaml` passes `MARKETMIND_ROLE` to athena; Next `broker-controller.js` shows the reason on save and redirects login to `kite_error=not_live_machine` | `athena/app/ai/tests/test_t490_kite_live_machine_only.py` (8 of 11 fail on HEAD); `tests/ops/test_t490_docker_hardening.py::test_athena_receives_the_host_resolved_machine_role`; `client/tests/t490-host-guard-kite-role.test.js` (refusal block). `test_kite_key_exposure.py` fixture now sets `MARKETMIND_ROLE=live` |
| B-2 | `lib/host-guard.mjs`: on unless `MIA_HOST_GUARD` is `0/off/false/no` | `t490-host-guard-kite-role.test.js` (rebinding read + write refused; loopback, `*.ts.net`, configured hosts pass) |
| B-3 | `middleware.js`: cross-site refusal also on `PROXIED_PATHS`, before the Origin rewrite | same file (foreign Origin on `/mia-backend` without `Sec-Fetch-Site` -> 403) |
| B-4 | `deploy/docker/watchdog.py`: diagnostics log and restart stderr through `market_observability/redact.py`; capture withheld if it cannot load | `tests/ops/test_t490_docker_hardening.py` (3 tests) |
| F-02 | `Install-DockerWatchdog.ps1`: `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries` | `test_watchdog_task_runs_on_battery` |

Deploy note: B-1 needs the athena container recreated with the new compose (the runner already exports
`MARKETMIND_ROLE`); without it the live machine would refuse its own Kite login. B-2 is live once the client image is
rebuilt; the tailnet name and 127.0.0.1:3300 are allowed. Owner check after deploy: Settings -> Kite login opens on the
live machine; on the dev PC it is refused with the plain reason.

## 4. Not built here (for the lead)

1. **Local API token (S3/F-10, alert ack):** needs Orchestrator route changes in `api.py` / `ideas/router.py`
   (busy) and the desk-login decision; also delete or honour `MARKETMIND_API_TOKEN_REQUIRED` (dead flag, pinned by a
   contract test).
2. **AIAD `mia` client capabilities:** re-issue with an allow-list; needs a live token rotation (Run-Docker
   `aiad-token`), so the lead schedules it outside the freeze.
3. **Python host guard (F-09):** keep off in Docker; when the WSL stack is retired, delete the switch or turn it on
   with the compose service names allowed and a live check of the Host the Next rewrite sends.
4. **Settings copy for `kite_error=not_live_machine`:** Settings v2 shows the generic "Could not open Kite login"
   text for it; a one-line UI change with a Playwright test (Codex lane).
5. **Owner:** desk login after D-27 (B-5); stale Windows firewall rule (F-15).
