# 10 — Security & data integrity (T-097 committee, agent 10)

- Run: Mon 5 Oct 2026, ~06:30–07:00 IST, before the 09:15 SHADOW session. Against the live WSL install
  (Ubuntu-22.04, systemd, `/opt/mia -> /opt/marketmind/mia`, `/opt/aiad -> /opt/marketmind/aiad`) and the
  `D:\Projects\MarketMind` checkout (branch `develop`, 216 commits).
- Mode: read-only. No code edits, commits or restarts. No secret value was printed, copied or written; secrets
  are described only by file path, line and kind. Live DBs were never opened by SQLite: they were copied to a
  private `/tmp` dir, checked, and the copies deleted.
- Cross-site probes used a non-existent path, malformed JSON bodies (rejected before any handler runs) or a
  path that the guard must refuse. Two probes hit real state-changing routes (`/broker/kite/disconnect`,
  `/api/orchestrator/inbox/<nonexistent>/approve`) with a foreign Origin; both returned 403 from the guard,
  so nothing changed.

## Results

| ID | Check | Expected | Observed | Result | Evidence |
|---|---|---|---|---|---|
| S-01 | Secrets in tracked files (1089 files): key/token/secret assignments, known token formats (sk-, ghp_, AKIA, Telegram bot, JWT, PEM) | Only fixtures/placeholders | 23 assignment hits + 5 format hits: all test fixtures (`aiad/tests/test_*redaction*/foundation/knowledge/intelligence_*`) or variable references (`mia/orchestrator/config.py`, `pipeline.py`, `api.py`). `.env.example` files hold placeholders or empty values | PASS | `git grep` (locations only) |
| S-02 | Secrets in git history (`git log --all -p`, added lines) | None real | 4 format hits (commits 4fea8fee, 65e20025, 40b7355f) and 13 env-style hits (4fea8fee): all in test fixtures with fake values or `mia/athena/.env.example` placeholders | PASS | awk scan of `git log -p` |
| S-03 | Sensitive files ever committed (`.env`, `.db`, `.sqlite*`, session/token json) | None | None added in history. `evidence/insight-reference/**/session.json` contain only market-session state, no credential keys. `.env.local`, runtime DBs, session dir, `evidence/daily_trades/*.png` are git-ignored | PASS | `git log --diff-filter=A`, `git check-ignore` |
| S-04 | Cross-site guard, :8000/:8001/:8002/:8004 — POST/PUT/PATCH/DELETE with `Origin: http://evil.example`, `Origin: null`, `Sec-Fetch-Site: cross-site` (no Origin), text/plain form POST | 403 | 403 `Cross-site request refused` for all 32 probes; control with `Origin: http://127.0.0.1:3000` → 404 (proves the guard runs before routing, i.e. covers all 69 mutating routes listed in OpenAPI: 47/14/7/1) | PASS | curl probes |
| S-05 | Guard on real routes (malformed JSON) | evil → 403, allowed origin → 422 | `/tickers/watchlist`, `/api/orchestrator/ban-list`, `/api/tracker/manual-trades`: evil 403 / control 422. `/broker/kite/disconnect`, `/inbox/<x>/approve`: evil 403 | PASS | curl probes |
| S-06 | CORS preflight from foreign origin | no `Access-Control-Allow-Origin` | none on :8000/:8001/:8002/:8004 | PASS | OPTIONS probes |
| S-07 | AIAD :8766 (per-route `guard`/`client_guard`) — POST/DELETE `/v1/chat`, `/v1/settings/retention`, `/v1/knowledge/purge`, `/v1/intelligence/analyze`, `/v1/intelligence/jobs/x`, `/v1/apply` | evil Origin 403, evil Host 403, no token 401 | exactly that for all 6 | PASS | curl probes |
| S-08 | AIAD web proxy :3100 `/api/aiad/*` with foreign Origin | refused | 403 `request refused` | PASS | curl probe |
| S-09 | Next.js :3000 rewrites `/mia-backend/{athena,orchestrator,tracker}/*` with foreign Origin | 403 (Origin forwarded) | 403 from backend guard on all three | PASS | curl probes |
| S-10 | Next.js :3000 **route handlers** `app/api/**/route.js` (21 export POST/PUT/PATCH/DELETE) with foreign Origin | refused | **Accepted.** `POST /api/finance/accounts` with evil Origin reached the handler (503 from its catch, not 403). Handlers re-issue the call server-side *without* Origin, so the backend guard passes. `app/api/broker/kite/disconnect/route.js` needs no body: a simple cross-site form POST would wipe Kite credentials | **FAIL** | see F-1 |
| S-11 | WebSockets with foreign Origin | handshake refused | **101 Switching Protocols** on `ws://127.0.0.1:8000/ws/portfolio`, `/ws/scan-status`, `ws://127.0.0.1:8004/ws/live` (body discarded). HTTP middleware does not run for websocket scope; handlers call `accept()` with no Origin check | **FAIL** | see F-2 |
| S-12 | Host-header validation (DNS rebinding) on MIA services | foreign Host refused | `GET /openapi.json` with `Host: evil.example` → 200 on :8000/:8001/:8002/:8004 (AIAD :8766 refuses foreign Host). POSTs still blocked by Origin; GET data readable after a rebind | **FAIL** (low) | see F-5 |
| S-13 | SSRF in research ingest (`company_research_service._fetch_url_text`) | https only, public IPs, no redirect escape, size cap | https-only, no userinfo, every resolved address must be `is_global`, connection pinned to the verified IP (SNI/Host kept), redirects off and each hop re-checked (max 3), 2 MB cap. AIAD fetches only fixed/validated endpoints (`connectors/mia.py validate_base_url`, Ollama) | PASS (2 notes) | code review, see F-8 |
| S-14 | Loopback-only bindings (`ss -ltnp` in WSL) | all 127.0.0.1 | 3000, 3100, 4173, 4174, 8000, 8001, 8002, 8004, 8766 + two ephemeral Next ports all on 127.0.0.1; no `0.0.0.0`/`[::]` listeners (only systemd-resolved DNS). Windows: only Ollama on 127.0.0.1:11434; no Windows process on MIA ports; `.wslconfig` networkingMode=mirrored | PASS | `ss`, `Get-NetTCPConnection` |
| S-15 | `athena/app/ai/.env.local` mode | 600, owner mia | `600 mia:mia` (writer uses `NamedTemporaryFile` → 0600, atomic replace) | PASS | `stat` |
| S-16 | `/etc/mia/*.env` modes | 640 root:mia | `/etc/mia` 751 root:mia; `athena.env`, `orchestrator.env` 640 root:mia | PASS | `stat` |
| S-17 | `/etc/aiad/aiad.env` mode | not world-readable if it can hold secrets | `644 root:root`, set by `scripts/install-suite.sh:177`. Today holds only 6 non-secret `AIAD_*` settings | PASS (note) | see F-7 |
| S-18 | SQLite `PRAGMA integrity_check` on `/tmp` copies (db + -wal + -shm) | ok | `orchestrator.sqlite3` (377 MB) ok, `news.db` (214 MB) ok, `tracker.sqlite3` ok, `notifications.sqlite3` ok, `replay.sqlite3` ok; all `journal_mode=wal` | PASS | sqlite3 on copies |
| S-19 | Runtime data file permissions | 640/600, owner mia | **6982 world-writable files** (mode 777) under `/opt/marketmind/mia`, including all five live SQLite DBs, `orchestrator/data/*.log`, `athena/data/zerodha/*` (4183), `replay_lab/data/**`; dir `athena/app/ai/data/logs` 777; `replay.sqlite3-wal/-shm` owned by `utkarsh` not `mia` | **FAIL** | see F-3 |
| S-20 | Token patterns in journal (all MIA/AIAD units since 1 Oct, ~123k lines) | 0 | 0 hits (access/request/refresh token, api_secret, enctoken, Bearer, X-Aiad-Token, Telegram bot token); full Kite api_key value: 0 occurrences | PASS | `journalctl` grep, counts only |
| S-21 | Token patterns in readable logs, incident reports, DB files | 0 | `orchestrator/data/*.log`, `athena/app/ai/data/logs`: 0; `/var/log/marketmind/incidents` (7 files): 0; byte-grep of orchestrator/tracker/news DBs: 0 | PASS | grep counts |
| S-22 | Redaction code covers Kite OAuth params | `request_token` redacted | `market_observability/client.py:28-30` string rules redact `bearer/token <ws>`, `/bot…`, `access_token=`, `api_key=`, `secret=`, `password=` — **not `request_token=`** (Kite callback query). `scripts/watchdog.sh:25` does cover `…token=` | PASS (note) | see F-9 |
| S-23 | T-147: `/broker/kite/status` still returns `apiKey`? | absent (hint only) | **Still returned**: full 16-char `apiKey` (unmasked) on :8000 and via :3000 `/api/broker/kite/status` and `/mia-backend/athena/...`, beside the masked `apiKeyHint`. Source `mia/athena/app/ai/src/services/kite_auth_service.py:188` | **FAIL** | see F-4 |
| S-24 | T-083: Kite API secret in browser localStorage (code) | never stored | **Still stored**: `mia/athena/app/client/app/settings/page.jsx:1066-1074` writes `kite_pending_apiKey`/`kite_pending_apiSecret` before the OAuth redirect; read in `app/kite-callback/page.jsx:39-40,82`; removed only on success (`:93`) — the failure branches (`:102`, `:110`) leave the secret in localStorage. Tracker row T-083 is TODO | **FAIL** | see F-6 |
| S-25 | Live browser localStorage contents | inspect | not inspected (user's browser profile; reading it would expose the secret) | BLOCKED | code-only finding F-6 |
| S-26 | `/var/lib/mia`, `/var/lib/aiad` contents (incidents/DBs there) | inspect | `750 mia:mia`; operator `utkarsh` is not in group `mia` and `sudo` needs a password | BLOCKED | `stat`, `id` |

Totals: 26 checks — **19 PASS** (4 with notes), **5 FAIL**, **2 BLOCKED**. Secrets in repo/history: **0 real**.

## Findings

### P0 — blocks Monday
None. Trading mode is SHADOW, no order paths are reachable, and no secret was found in the repository,
history, journals, logs, incidents or DB files. The failures below are cross-site/local-tampering exposures;
their Monday mitigation is operational (below).

### P1 — fix this week

**F-1 (P1, high) — CSRF bypass through Next.js route handlers on :3000.**
21 handlers under `mia/athena/app/client/app/api/**/route.js` accept cross-site POST/PUT/PATCH/DELETE and
replay them to Athena server-side without the browser's `Origin`, so the T-089 guard never sees a foreign
request. Worst case: any web page the user opens can submit a plain form to
`http://127.0.0.1:3000/api/broker/kite/disconnect` (no body needed) and clear the Kite credentials during the
session; other reachable handlers include `broker/accounts`, `broker/kite/connect|complete`,
`zerodha/holdings/sync|import`, `zerodha/portfolio/[id]` (DELETE needs preflight, so blocked by the browser),
`finance/*`, `tickers/scan/run`, `backtest/run`.
Repro: `curl -X POST -H 'Origin: http://evil.example' -H 'Content-Type: text/plain' --data '{' http://127.0.0.1:3000/api/finance/accounts` → 503 from the handler (expected 403).
Fix: add a Next.js `middleware.js` that applies `market_observability.web_guard` rules (foreign Origin or
`Sec-Fetch-Site: cross-site` on non-GET → 403) to `/api/:path*`, or forward the caller's `Origin` header in
every handler; prefer moving these handlers to the `/mia-backend/*` rewrites, which already work (S-09).
Owner: Codex (Athena UI) with Claude review; relates to T-089.
Monday mitigation: during the session use a separate browser profile for MIA and avoid opening untrusted
sites in it.

**F-2 (P1) — Cross-site WebSocket hijacking: `/ws/portfolio` leaks holdings to any website.**
`mia/athena/app/ai/src/controllers/news_controller.py:300` (`ws_portfolio`) and `:259` (`ws_scan_status`), and
`mia/insight_data/api.py:170` (`/ws/live`) call `accept()` without checking `Origin`; the HTTP cross-site guard
does not run for websocket scope and CORS does not apply to WebSockets. A foreign page can read live holdings
and prices (`portfolio` query param, default `utkarsh`).
Repro: WebSocket upgrade with `Origin: http://evil.example` → `101`.
Fix: shared `websocket_origin_ok(ws)` helper in `market_observability/web_guard.py` (same allowlist), close with
1008 otherwise. Owner: Claude (Athena API / insight_data).

**F-3 (P1) — Runtime data world-writable (mode 777).**
6982 files under `/opt/marketmind/mia` are `rwxrwxrwx`, including the live DBs
(`orchestrator/data/orchestrator.sqlite3`, `trade_tracker/data/tracker.sqlite3`,
`telegram_bot/data/notifications.sqlite3` + wal/shm, `athena/data/news.db`, `replay_lab/data/replay.sqlite3`),
`orchestrator/data/*.log`, `athena/data/zerodha/*`, and dir `athena/app/ai/data/logs` (777). Any local user or
process can alter trading evidence, decisions or the outbox. Parent dirs are 755 so files cannot be
created/deleted by others, only rewritten. Likely cause: data migrated from the Windows/NTFS checkout with modes
preserved. `replay.sqlite3-wal/-shm` are owned by `utkarsh` (a replay run outside the `mia` user), which can
cause `attempt to write a readonly database` for the service.
Fix: installer/repair step `chmod -R u=rwX,g=rX,o= <data dirs>` + `chown -R mia:mia`; add a `marketmind health`
check for world-writable data. Owner: Claude (installer `scripts/install-suite.sh` / `bootstrap-wsl.sh`) — do
not change while services run.

### P2 — later

**F-4 (P2) — T-147 still open: `/broker/kite/status` returns the full Kite `apiKey`.**
`mia/athena/app/ai/src/services/kite_auth_service.py:188` ("pre-fill on reconnect"). Exposed to the browser
through :3000 `/api/broker/kite/status` and `/mia-backend/athena/broker/kite/status`. The Kite api_key is not a
secret on its own (it appears in the login URL), and foreign origins cannot read it via CORS, but it breaks the
"no credentials to browser" rule and is readable after a DNS rebind (F-5). Fix: drop `apiKey`, keep
`apiKeyHint`; have the settings form ask the server to start OAuth instead. Owner: Claude (API) + Codex (form).

**F-5 (P2) — No Host-header allowlist on MIA services (DNS-rebinding read exposure).**
:8000/:8001/:8002/:8004 answer any `Host` (AIAD :8766 rejects foreign hosts). After a rebind, a foreign page
could read GET endpoints (status, portfolio, ideas). POSTs remain blocked because the rebound Origin is foreign.
Fix: add `TrustedHostMiddleware(allowed_hosts=["127.0.0.1","localhost","[::1]"])` alongside
`install_cross_site_guard`. Owner: Claude.

**F-6 (P2 here; tracker lists T-083 as P0 security) — Kite API secret in browser localStorage.**
`mia/athena/app/client/app/settings/page.jsx:1066-1074` stores `kite_pending_apiSecret` before the OAuth
redirect; `app/kite-callback/page.jsx:93` removes it only on success; error branches (`:102`, `:110`) leave it.
Origin-scoped to `127.0.0.1:3000`, so exploitable only with XSS on that origin or local profile access. Still
TODO in `docs/PROJECT_TRACKER.md` (T-083), including rotation of the Kite secret. Fix: POST key+secret to
Athena (`/broker/kite/connect`) before redirect and keep it server-side; clear the keys on every callback
outcome. Owner: Codex (UI) / Claude (API).
Monday note: if this morning's Kite login fails in the browser, clear site data for `127.0.0.1:3000` afterwards.

**F-7 (P2) — `/etc/aiad/aiad.env` is 644 by design** (`scripts/install-suite.sh:177`). No secrets today, but it
is an `EnvironmentFile` for five AIAD units; any future provider key put there is world-readable. Make it
`0640 root:mia` like `/etc/mia/*.env`. Owner: AIAD.

**F-8 (P2) — SSRF hardening notes** (`company_research_service.py:149-215`): httpx `Client` uses
`trust_env=True` (an `HTTPS_PROXY` env would bypass IP pinning); timeout is per-operation, not a total deadline
(slow-drip up to 2 MB). Set `trust_env=False` and a wall-clock deadline. Owner: Claude.

**F-9 (P2) — Telemetry string redaction misses `request_token=`** (`mia/market_observability/client.py:30`).
Kite's OAuth callback query carries `request_token`; it is single-use and short-lived, and 0 occurrences were
found in journals/logs/DBs, but add it (and `enctoken`) to the regex. Owner: Claude.

### Informational
- `/api/sources` on :8004 allows origins from `DEFAULT_PORTS` only; a POST from Insight's own origin
  (`127.0.0.1:4173`) is refused (403). No caller exists today; note for the T-150 source selector.
- `mia-batches.service` is in `failed` state (area 1/7).
- `/var/lib/mia` and `/var/lib/aiad` could not be inspected without the `mia` group or sudo (S-26 BLOCKED).
