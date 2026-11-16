# Routes and environments (T-1575, 24 Oct 2026)

Owner, 24 Oct: "remove proxies if not needed ... simplify the app so even I can run and test the application ... one
localhost and one prod env". This page lists every way a browser request reaches a service and every place the app
runs, with what was kept and why. Two files hold the lists; everything else reads them:

| List | File | Read by |
|---|---|---|
| Routes (browser -> service) | [`core/web/lib/front-door-routes.json`](../../core/web/lib/front-door-routes.json) | `core/web/lib/front-door.cjs` (next.config.js, middleware.js, the write routes, every route handler) |
| Environments (prod, local) | [`deploy/docker/environments.json`](../../deploy/docker/environments.json) | `deploy/docker/Environments.ps1` (Run-Docker.ps1, scripts/mm.ps1, the volume, backup, cleanup and latency scripts), `deploy/docker/run-docker.sh`, `deploy/docker/watchdog.py`, `scripts/go_no_go.py`, the post-deploy smoke, the Playwright live-audit config |

Guards: `core/web/tests/t1575-front-door.test.js` (every route handler, rewrite and proxied path is in the route table;
removed routes stay removed) and `tests/ops/test_t1575_routes_and_environments.py` (two environments only, no other
app port or stack in code or live docs, compose defaults equal production, this page names every route).
Commands to start, stop and test: [COMMANDS.md](../COMMANDS.md); the owner's one page: [README.md](../../README.md).

Ports (T-1603, owner 24 Oct 2026): the live app is http://127.0.0.1:4000 and the local copy http://localhost:3000; the
web app listens on 3000 inside its container in both stacks. A port changes only in `environments.json` (plus the
compose defaults the guard compares with it). Bound to the live port outside this repository: Tailscale Serve (rerun
`tailscale serve --bg http://127.0.0.1:4000` after the first deploy on a new port) and browser bookmarks. The Kite
redirect URL on this PC is the Tailscale HTTPS address with no port, so a port change does not touch it (an
`http://127.0.0.1:<port>/kite-callback` redirect would have to change in `local-data/docker/kite-redirect-url` and the
Kite developer console together). The ideas service's top-level redirect (to the Ideas page) reads the published port from `MARKETMIND_WEB_PORT`.

## Why the web app is the only front door

The services (broker, ideas, trades, market-data, collector, ai) sit on Docker's internal network
(`backend`, `internal: true`) and publish no port. A browser can reach them only through the web app, and that is on
purpose: (1) nothing but the web app is reachable from the PC or the tailnet; (2) every write needs the machine's
service token, which the web server adds and the browser never sees (T-1190); (3) the browser calls one origin, so no
CORS and no service address ever appears in a page. The web server also checks the Host and Origin of every request
(`lib/host-guard.mjs`, `lib/cross-site.js`) before anything is forwarded.

## Who is the owner: the trust boundary (T-3512, 13 Nov 2026)

The owner (writes, the owner's trades and P&L) is decided from the **connection**, never from a header alone. Before
T-3512 a loopback `Host` with no Tailscale login made any request the owner; web listens on `0.0.0.0:3000` and is also on
the `backend` network, so any backend container could send `Host: localhost` to `web:3000` and write as the owner
through the write proxy (service token attached).

- **The stamp.** The web runs `core/web/server.mjs` (the production build as `next start` serves it, plus one step):
  before Next or `middleware.js` sees a request it removes any client copy of `x-marketmind-peer` and sets it from the
  socket's LOCAL address (`lib/peer-trust.mjs`): `local` when the connection arrived on a loopback address or on an
  address of the interface holding the container's default route, else `other`. In the container that interface is
  `host-ingress`, the only network with the published port (`127.0.0.1:4000 -> 3000`): Docker's port forward connects
  there. `backend` is `internal: true` (no default route), so a backend container's connection arrives on web's backend
  address and is `other`. No readable route table (not Linux): only loopback is `local` (fails closed).
- **The roles** (`lib/host-guard.mjs` `accessRole`): without `local` everyone is a **viewer** (view only, no personal
  reads), whatever its `Host` or `Tailscale-User-Login` says. With `local`: loopback `Host` and no login = **owner** (this
  PC); a `*.ts.net` `Host` with a login in `MIA_OWNER_TAILSCALE_LOGINS` = **owner**, another login = **tester**, no login =
  **viewer** (Tailscale Serve on the PC proxies to `127.0.0.1:4000`, so the tailnet arrives through the published port and
  Serve sets the login header itself).
- **What a tester sees (owner 16 Nov 2026).** A tester sees every page and tab but System (`/system`, `/settings`,
  `/logs`, `/development`, `/kite-callback`: `components/shell/nav.js`), reads trade ideas, AI notes, sizing and the
  owner's trades, positions, holdings and P&L (the owner-read mark is set for the owner and a tester), and is refused
  every write, every read that starts work (an AI explanation: the Ideas card says "AI note: on the owner's screen
  only"; the company ask, the knowledge search, a `refresh` / `force` re-fetch), System's own reads (logs, the Kite API
  list) and the Development board and Kite login APIs (`middleware.js`). A viewer (no Tailscale login) is refused the
  personal reads and (T-3383, compliance) every trade idea, AI note and sizing read: one list (`private.refused`, any
  spelling) and one role check (`lib/owner-private.mjs` `seesOwnerTrades`); the Charts view withholds its ideas part
  without the owner-read mark. Guards: `core/web/tests/t1917-tester-access.test.js`, `core/web/tests/t1981-owner-private.test.js`,
  `core/web/tests/tester-home-reads.test.jsx`, `tests/ops/test_t2508_front_door_privacy.py`.
- **Every server runs `server.mjs`:** the image's CMD, `scripts/client-e2e.sh` and
  `scripts/collaboration-targeted-playwright.sh`. A plain `next start` sets no stamp: nobody is the owner there.
  Guard and tests: `core/web/tests/t3512-peer-owner.test.js`.
- **What it does not cover.** A process that can reach the PC's own `127.0.0.1:4000` (the PC itself, Tailscale Serve)
  arrives through the published port and is trusted like the PC; the ai container reaches the Windows host
  (`host.docker.internal`, for Ollama); if that path also reaches the published port, ai would arrive like the PC
  (open question, not yet measured: check it live and keep ai to the Ollama port only). A
  container on `host-ingress` would also be `local`: in production only web is on it
  (`tests/ops/test_docker_compose_contract.py`); the dev stack's debug add-on (`compose.dev-debug.yaml`, `mm dev up
  -Debug`) puts the Python services there, so in that local debug copy they can act as the owner (no Kite, own data).
  Live check: `GET /api/shell/machine` says `"access":"owner"` from the PC's browser and `"viewer"` when asked from inside
  another container with `Host: localhost`.

## Environments: exactly two

| Environment | Address | Start / stop | Data | Kite login | Status |
|---|---|---|---|---|---|
| **prod** (the owner's live app), project `marketmind-prod` | http://127.0.0.1:4000 (tailnet: Tailscale Serve to it) | `scripts\mm.ps1 deploy <sha>` (rollback: `mm rollback`) | Docker volumes `marketmind-prod-*`, binds in `local-data/docker` | yes, the only one | NEEDED |
| **local** (try a change), project `marketmind-dev` | http://localhost:3000 | `scripts\mm.ps1 dev up` / `dev down` | replay copy of production's recordings, or `-Mirror` = production's market data read-only; own volumes `marketmind-dev-*`, binds in `local-data/docker-dev` | refused (role dev) | NEEDED |
| prod overlay `compose.ai-always.yaml` | - | added by Run-Docker on an ai-mode always host | - | - | NEEDED (part of prod) |
| local overlay `compose.dev-mirror.yaml` | - | `mm dev up -Mirror` | - | - | NEEDED (part of local) |
| Linux runner `deploy/docker/run-docker.sh` up/rollback/down | - | - | - | - | LEGACY, **removed** (T-1527; only its `context` command is left, for the release gate) |
| Test builds (`scripts/client-e2e.sh`, `scripts/precheck.sh`, the gate, `scripts/collaboration-targeted-playwright.sh`) | a free port, dead backend ports | the scripts start and stop them | mocked | no | NEEDED (not an environment: nobody opens it) |
| `next dev` on :3000 (`npm run dev`, its single-server guard, Playwright's fallback web server) | - | - | - | - | LEGACY, **removed** |
| VS Code task "Preview UI changes" on :3017 (live data through unpublished ports: never worked on Docker) | - | - | - | - | LEGACY, **removed** |
| Old project `marketmind-local` (20 Oct switchover code in Run-Docker, its image cleanup) | - | - | - | - | LEGACY, **removed** |
| Retired earlier: AIAD web :3100 (T-1225), Insight UI :4173 (T-1144), direct Ideas :8001 (T-771), WSL/systemd stack (T-1204) | - | - | - | - | gone; live-doc mentions removed |

## Ports

| Service (compose) | Port | Published? |
|---|---|---|
| web | 3000 inside the container | **yes, the only one**: `127.0.0.1:4000` (prod) / `127.0.0.1:3000` (local), from `environments.json` through `MARKETMIND_WEB_PORT` |
| broker | 8000 | no (internal network) |
| ideas | 8001 | no |
| trades | 8002 | no |
| market-data | 8004 | no |
| collector | 8005 | no |
| ai | 8766 | no (reaches Ollama on the PC, :11434, through its own egress network) |
| jobs | none | no |

## The address scheme: `/api/<service>/<route>`, the service named once (T-2508 R2, 31 Oct; T-2681, owner 2 Nov 2026)

Every browser address names the service it reaches, by its compose name, **once**. Before T-2681 the front door dropped
`/api/<service>` and ideas and trades mounted their routes under `/api/<service>` again, so the browser called
`/api/ideas/api/ideas/status`, `/api/ideas/api/operations/slow`, `/api/trades/api/trades/personal/positions` and
`/api/broker/broker/kite/positions`. Now (route table `proxies[].keep_prefix`, read by `lib/front-door.cjs`):

- **ideas and trades own their namespace** (`keep_prefix: true`): every route lives under `/api/ideas/*` or
  `/api/trades/*` and the front door forwards the browser address unchanged, so the browser address IS the service's
  own path (`GET /api/ideas/monitor` is ideas' `GET /api/ideas/monitor`). ideas' other roots moved in:
  `/api/operations/*` -> `/api/ideas/operations/*`, `/api/system/*` -> `/api/ideas/system/*`, ideas' market relay
  `/api/market/{indices,quotes}` -> `/api/ideas/market/{indices,quotes}`, `/api/providers/*` -> `/api/ideas/providers/*`
  (trades' `/api/equity-ideas/*` moved to `/api/trades/equity-ideas/*`, then T-1044 deleted it). Their root `/health/*` stays for Docker and the
  watchdog inside the stack; the front door reaches the same probes at `/api/{ideas,trades}/health/{live,ready}`
  (and ideas' aggregate at `/api/ideas/health`).
- **the broker's routes are domain-rooted** (`/zerodha`, `/news`, `/kite`, ...): the front door drops `/api/broker`
  (`GET /api/broker/zerodha/holdings` is broker's `GET /zerodha/holdings`). Its `/broker/{kite,accounts,active}` routes
  lost the repeated `/broker`: `/kite/*`, `/accounts/*`, `/active`.
- **browser code** puts `browserBase(service)` before a service path (`lib/backend-transport.js`
  `ideasBaseUrl()` / `trackerBaseUrl()` = `''`, `serverBaseUrl()` = `/api/broker`; on the server each is the
  internal origin), and the write proxy forwards `servicePath(service, rest)`; `/api/service-write/<service>/<rest>` is
  the browser address without its `/api/<service>` (`/api/service-write/ideas/inbox/1/approve`,
  `/api/service-write/trades` for `POST /api/trades`, hence the optional catch-all `[[...path]]`).
- **no resource is named like its service** (owner 2 Nov: "find similar duplication and fix"): the idea list
  `/api/ideas/ideas/*` is `/api/ideas/list/*` (`/api/ideas/list`, `/api/ideas/list/{status,config,top,scan,
  stock-profiles,why-quiet}`, `/api/ideas/list/{idea_id}/{review,chart,process}`; `list` is no other ideas route), the
  paper-trade log `/api/trades/trades` is `/api/trades/paper-log` (GET and POST; `POST /api/trades` stays the accept of
  a tracked setup) and the closed personal legs `/api/trades/personal/trades[/{id}]` are
  `/api/trades/personal/closed[/{id}]`. No path segment after `/api/<service>` is `api` or the service's name.

The old addresses are removed, not aliased. The access rules moved with them, endpoint for endpoint:
`tests/ops/test_t2681_one_service_name.py` maps every route of broker, ideas and trades back to its old address and
checks its class is unchanged (refused to a viewer, or open; for a write, whether a viewer
may send it), and that no address has `api` or its service name as a segment after `/api/<service>`, at any depth.

**No clash with the web's own handlers.** The first segment after `/api/` is either a service name (`broker`, `ideas`,
`trades`, `market-data`, `collector`) or a web handler, never both: `/api/broker/*`, `/api/ideas/*` and `/api/trades/*`
are whole-service proxies; `/api/market-data/*` is market-data's front door as an allow-list handler (no whole-service
proxy); `collector` has no browser route (its state comes through `/api/shell/stream`). Every other handler lives under
a segment that is not a service name (`service-write`, `kite`, `development`, `shell`). The web's two Kite
handlers are `/api/kite/{credentials,login}` (`/api/broker/*` is the broker's proxy; since T-2681
`/api/broker/kite/login` is the broker's own read of its login URL, as `/api/broker/broker/kite/login` was), and the
broker's `/api/<domain>` shortcut (`server_api`, T-1598) is deleted: the browser calls `/api/broker/<domain>/*`. Guards:
`core/web/tests/t1575-front-door.test.js` (no `app/api` folder is named after a proxied service),
`tests/ops/test_t2508_front_door_privacy.py` (every GET route of broker, ideas and trades, as the browser reaches it, is
matched by a private pattern of the route table or listed public in `tests/ops/t2508_front_door_public_reads.json`, so a
renamed private read can never become public) and `tests/ops/test_t2681_one_service_name.py`.

| Old address (browser) | New address |
|---|---|
| `/mia-backend/server/<path>` | `/api/broker/<path>` |
| `/mia-backend/orchestrator/<path>` | `/api/ideas/<path>` |
| `/mia-backend/tracker/<path>` | `/api/trades/<path>` |
| `/mia-backend/orchestrator/api/orchestrator/<path>`, then `/api/ideas/api/ideas/<path>` | `/api/ideas/<path>` (T-2681) |
| `/mia-backend/tracker/api/{tracker,trades}/<path>`, then `/api/trades/api/trades/<path>` | `/api/trades/<path>` (T-2681) |
| `/api/ideas/api/{operations,system,market,providers}/<path>` | `/api/ideas/{operations,system,market,providers}/<path>` (T-2681) |
| `/api/trades/api/equity-ideas/<path>`, then `/api/trades/equity-ideas/<path>` | deleted (T-1044: approve-to-track AT-3 retired; with ideas' `/api/ideas/equity-quote`) |
| `/api/broker/broker/{kite,accounts,active}/<path>` | `/api/broker/{kite,accounts,active}/<path>` (T-2681) |
| `/api/<domain>/<path>` (`news`, `zerodha`, `tickers`, `broker`, `knowledge`, ... : the old `server_api`) | `/api/broker/<domain>/<path>` |
| `/api/broker/kite/credentials`, `/api/broker/kite/login` (web handlers) | `/api/kite/credentials`, `/api/kite/login` |
| `/api/market-insight/<path>` (market-data allow-list) | `/api/market-data/<path>` |
| `/api/service-write/{server,orchestrator,tracker}/<path>`, then `/api/service-write/<service>/<service's own path>` | `/api/service-write/{broker,ideas,trades}/<the browser address after /api/<service>/>` (T-2681) |
| service route `/api/orchestrator/*` (ideas) | `/api/ideas/*` |
| service route `/api/tracker/*` (trades) | `/api/trades/*` |
| service routes `/api/operations/*`, `/api/system/*`, `/api/market/{indices,quotes}`, `/api/providers/*` (ideas) | `/api/ideas/operations/*`, `/api/ideas/system/*`, `/api/ideas/market/{indices,quotes}`, `/api/ideas/providers/*` (T-2681) |
| service route `/api/equity-ideas/*` (trades), then `/api/trades/equity-ideas/*` | deleted (T-1044) |
| service routes `/broker/{kite,accounts,active}/*` (broker) | `/kite/*`, `/accounts/*`, `/active` (T-2681) |
| `/api/ideas/ideas`, `/api/ideas/ideas/<path>` (the idea list and its sub-routes) | `/api/ideas/list`, `/api/ideas/list/<path>` (T-2681, 2 Nov) |
| `/api/trades/trades` (the paper-trade log, GET and POST) | `/api/trades/paper-log` (T-2681, 2 Nov) |
| `/api/trades/personal/trades[/{id}]` (closed personal legs) | `/api/trades/personal/closed[/{id}]` (T-2681, 2 Nov) |

## Routes: every way a browser request reaches a service

| Route | Goes to | Status and why |
|---|---|---|
| `/api/broker/*` | broker :8000 | NEEDED: every page's broker reads (rewrite, prefix dropped) |
| `/api/ideas/*` | ideas :8001 | NEEDED: every page's ideas reads (rewrite, address unchanged: T-2681) |
| `/api/trades/*` | trades :8002 | NEEDED: every page's trades reads (rewrite, address unchanged: T-2681) |
| `/api/service-write/[backend]/[[...path]]` | broker, ideas, trades | NEEDED: every browser write; middleware.js sends it here and the web server adds the service token |
| `/api/kite/credentials` | broker | NEEDED: saves the Kite key/secret with the token; the reply is filtered |
| `/api/kite/login` | broker | NEEDED: redirect to Kite with a login URL the server builds |
| `/api/development/board` (GET) | broker :8000 | NEEDED (T-1283): the Development page's board with lean rows; a ticket's details (`?ticket=`) and the search (`?q=`) on demand |
| `/api/data-sources` (GET, POST) | market-data | DEAD: one provider, nothing to choose; the POST went in T-1575, the GET and market-data's `/api/sources` in T-1166, **removed** |
| `/api/market-data/[...path]` | market-data | NEEDED: an allow-list of read paths only |
| `/api/market-insight/context`, `/api/shell/context` | none (core/config) | DUPLICATE of the Orchestrator's config readers, **removed** (T-1208): every page reads ideas' `GET /api/ideas/config-context` through `/api/ideas` (server-rendered pages through the internal origin); the web parses no core/config file |
| `/api/shell/machine` | none (this web server's environment) | NEEDED: the status bar's machine role (live / dev) and read-only flag; the role is the environment (`MARKETMIND_ROLE`, `/etc/mia/mia.conf`, `local-data/live-machines.txt`), not core/config, so it stays in the web |
| `/api/shell/health` (GET) | ideas :8001 | NEEDED (T-1697): the System pill's lean view of `/api/ideas/operations/board` (overall, incidents today, computed at) on every page; System and News read the full board |
| `/api/shell/stream` | collector :8005 | NEEDED: the status bar's WS state (the collector has no proxy prefix) |
| `/api/zerodha/prices/stream` | broker | DUPLICATE of the `/api/broker` rewrite, **removed** (T-1209): the browser opens `/api/broker/zerodha/prices/stream`; the server answers `Cache-Control: no-transform`, so each message passes as sent |
| Same-origin API: `/api/orchestrator/*`, `/api/operations/*`, `/api/market/*`, `/api/providers/*` without a service prefix (the old route table `same_origin_api`) | ideas | LEGACY, **removed** (T-1757): T-1645 (owner 24 Oct 2026) deleted the framed Desk (`/orchestrator-ui/*`, its 35 root files, `/ui-core/:file`) and the React Ideas reads and writes through `/api/ideas` (guard `core/web/tests/t1645-react-desk-proxy.test.js`); the Paper ledger's reads were the last bare caller and now use the proxy prefix too |
| `/documentation/:id` | ideas | DEAD (no page or Ideas file linked it), **removed** with the Orchestrator's README endpoint |
| Pages `/dashboard`, `/orchestrator`, `/personal-trades`, `/portfolio`, `/market-insight`, `/insight`, `/chart`, `/backtesting`, `/paper-ledger` | web | RENAMED (T-3633, owner 15 Nov 2026), the old routes **removed**, no redirect: Home `/home`, Ideas `/ideas`, Trades `/trades` (Holdings `/trades?tab=holdings`), Option chain `/option-chain`, Charts `/charts`, Research `/research` (Paper `/research?tab=paper`); guard `core/web/tests/t3633-page-names.test.js` |
| Redirects `/fno`, `/signals`, `/analysis`, `/settings`, `/session`, `/batches`, `/audit`, `/ledger-maintenance`, `/ai`, `/ai/news`, `/chat`, `/holdings` (-> `/trades?tab=holdings`, Holdings) | pages | LEGACY bookmarks, kept (cheap; in the route table) |
| Server-side service lookup `lib/server-backends.js` (with the unused `aiad` backend and the `AI_SERVICE_URL`, `NEXT_PUBLIC_AI_BASE_URL`, `COLLECTOR_URL` aliases) | - | DUPLICATE of next.config.js's own lookup, **removed**: both now use `lib/front-door.cjs` |
| Browser transport `lib/backend-transport.js`: its own copy of the three prefixes, the `/api/<domain>` list, the `AI_BASE_URL` / `ORCHESTRATOR_URL` / `TRACKER_URL` fallbacks, the browser opt-ins `NEXT_PUBLIC_AI_BASE_URL` / `NEXT_PUBLIC_ORCHESTRATOR_URL` / `NEXT_PUBLIC_TRACKER_URL` (set nowhere) and a `http://127.0.0.1:8001` frame fallback | - | DUPLICATE, **removed** (T-1598): it reads `lib/front-door.cjs`; the `/api/<domain>` list became the table's `server_api`, itself deleted in T-2508 R2 (`/api/broker/<domain>`); compose's web aliases `AI_BASE_URL`, `ORCHESTRATOR_URL`, `TRACKER_URL` are gone (one URL setting per service) |
| CORS middleware for `http://127.0.0.1:3000` in decisions, market-data, server and trades | - | DEAD (no browser calls a service cross-origin), **removed** (T-1599); `tests/ops/test_t1599_no_cors_middleware.py` keeps it out |
