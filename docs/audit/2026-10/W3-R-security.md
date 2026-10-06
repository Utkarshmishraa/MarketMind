# W3-R: Security and Integrity Review (Agent R, 6 Oct 2026)

Scope: committed state `c2a4309`. Read-only on production code. Reproductions run only against throwaway
in-process instances (FastAPI `TestClient` on temp SQLite files, or a loopback HTTP listener bound by the
repro script itself) built from an extracted copy of the tree — never against the running WSL services.
Tools under `tools/R/`. One read-only `ss -ltnp` / unit listing was taken inside WSL per AUDIT-RULES.

## 0. Scope and method

Reviewed: secret handling and git history, every HTTP route across Athena (:8000), Orchestrator (:8001),
Trade Tracker (:8002), Notifier (:8003, uninstalled), Insight data (:8004) / Insight UI (:4173), signal
engine (:8005), AIAD (:8766) and its web proxy (:3100), Athena client (:3000) API routes and middleware,
phone-access (`web-access.sh`, `web-access.mjs`, `passcode.mjs`, `lan-gateway.mjs`) and Tailscale remote-access
scripts, systemd units (`User=`, `EnvironmentFile=`, bind addresses), SQL string-building, path handling in
the session export/import tar pipeline and the ban-list/dashboard-script file servers, dependency versions,
and a live `ss -ltnp` + unit listing inside WSL.

## 1. REFERENCE EXPECTATIONS

- A service that accepts state-changing requests over any network interface (even loopback) should
  authenticate the caller or restrict the caller's identity (process/user), not rely solely on the browser
  security model (CORS/Origin/Sec-Fetch-Site), because any **local process** — a script, a compromised
  dependency, a second local user, a malicious VS Code extension, a container with host networking — can
  speak plain HTTP to 127.0.0.1 without ever presenting an `Origin` header. OWASP ASVS 4.0 V1.2/V4.1 and
  the CWE-306 (missing authentication for critical function) standard both treat "same-origin-only" as a
  browser-abuse mitigation, not an authorization mechanism.
- Credential files should be `0600`/`0640` and owned by the service account, never world-readable; secrets
  must never appear in git history, logs, or committed config (OWASP ASVS V6, CWE-532).
- Archive extraction (zip-slip, path traversal) must validate every member path before writing (CWE-22).
- A pinned dependency set should have no known-exploited CVEs matching the installed major.minor at time
  of audit.
- Services should bind to loopback only unless there is an explicit, narrow proxy with authentication for
  remote access (CWE-284).

## 2. What I inspected / what remains UNVERIFIED

Inspected (file:line references appear in findings below): `market_observability/web_guard.py`,
`orchestrator/security_guards.py`, `orchestrator/api.py`, `orchestrator/ideas/router.py`,
`orchestrator/inbox.py`, `orchestrator/alert_acks_router.py`, `orchestrator/signal_router.py`,
`orchestrator/ban_list.py`, `trade_tracker/api.py`, `trade_tracker/lifecycle.py` (via `market_contracts/trades.py`),
`insight_data/api.py`, `insight_data/history_api.py`, `signal_engine/service.py`,
`athena/app/ai/src/app_factory.py`, `athena/app/ai/src/controllers/broker_controller.py`,
`athena/app/ai/src/services/broker_config_service.py`, `athena/app/ai/src/services/mcp_sse_client.py`,
`athena/app/client/middleware.js`, `athena/app/client/lib/{web-access.mjs,passcode.mjs,cross-site.js}`,
`athena/app/client/scripts/lan-gateway.mjs`, `athena/app/client/app/api/aiad/[...path]/route.ts`,
`aiad/src/aiad/api/app.py`, `aiad/src/aiad/security/clients.py`, `aiad/src/aiad/core/apply.py`,
`aiad/src/aiad/tools/runner.py` (PathScope), `scripts/session_transfer.py`, `scripts/web-access.sh`,
`scripts/Set-PhoneAccess.ps1`, `scripts/Set-RemoteAccess.ps1`, `scripts/runtime-perms.sh`,
`deploy/systemd/*.service.in`, `mia/requirements/runtime.lock.txt`, `mia/scripts/bootstrap-wsl.sh`.

UNVERIFIED / out of reach under the audit rules:
- The live 5070 Ti machine (not reachable); findings about bind addresses and perms are from the local
  WSL install only (one read-only `ss -ltnp`, confirmed loopback-only for every MIA/AIAD port, plus a unit
  listing), not from the production host. Windows port-proxy / firewall state could not be read on this
  machine (no phone/remote access configured here), so the T-231/T-304 scripts were reviewed by static
  reading only, not by a live reproduction of the proxy.
- `pip-audit` / `npm audit` were not available offline in the WSL venv; CVE matching below is from
  version-number inspection plus the knowledge cutoff, not a live advisory database query (no WebSearch
  was run — mark the specific CVE claims below UNVERIFIED-CURRENT and re-check online before acting).
- `/var/log/marketmind` and `journalctl` for `mia-*`/`aiad-*` were pattern-grepped read-only for
  token/secret-like strings (zero hits across ~25k journal lines and 212 archived files checked by name);
  I did not read full log bodies line-by-line beyond that, so a low-frequency leak under a different field
  name cannot be ruled out with full confidence.
- Could not run `pip-audit`/`npm audit` with network access (offline environment); CVE severity below should
  be re-verified against the live advisory databases before the user treats it as final.

## 3. Findings

---
**R-001** | Agent R | AuthN/AuthZ | **HIGH** | CLAUDE.md states "no Telegram notifications yet" and
"Orchestrator approval first", but the approval pipeline's only real control is the T-089 cross-site guard
(CORS + Origin/Sec-Fetch-Site check), which authenticates *browsers*, not *callers*. Any local process that
does not set an `Origin` header (curl, a Python script, a compromised npm/pip dependency running under the
same WSL user, a container with host networking, or anything on the same user account) can POST directly
to `/api/orchestrator/ban-list`, `/api/orchestrator/inbox/events`, `/api/orchestrator/inbox/{id}/approve`,
`/api/orchestrator/alerts/ack`, `/api/orchestrator/risk-budget/size`, etc., with **zero credential, no
per-caller identity recorded**, and succeed.
CURRENT IMPLEMENTATION: `orchestrator/security_guards.py:6` records the explicit design decision ("Host
guard … stays OFF by default"); `market_observability/web_guard.py:97-110` (`is_cross_site`) only inspects
`Origin`/`Sec-Fetch-Site`, both headers a non-browser client simply omits; `orchestrator/api.py:313-314`
installs only this guard on every mutating route; `orchestrator/inbox.py:107-144` (`accept_in`) and
`orchestrator/ideas/router.py:500` (`approve`) record `by: "person"` unconditionally (`inbox.py` history
entries) with no actual caller identity.
REFERENCE EXPECTATION: CWE-306 / OWASP ASVS V1.2 — a function that approves a trading signal for live
alerting must authenticate the caller, not merely infer "probably a browser, probably same machine."
EVIDENCE / REPRODUCTION: `docs/audit/2026-10/tools/R/repro_unauth_state_mutation.py` run against a throwaway
`TestClient(create_app(settings, repo))` (temp SQLite, no Kite credentials, lifespan not started) shows:
  - Browser-style cross-site POSTs (foreign `Origin`, `Origin: null`, `Sec-Fetch-Site: cross-site`) are
    correctly refused with HTTP 403 (guard works as designed for browsers).
  - A same request with **no Origin header at all** (how `httpx`/`curl`/a script calls it by default)
    succeeds with HTTP 200 for: overwriting the day's NSE F&O ban list with an empty list while claiming
    `source: "NSE"` (`POST /api/orchestrator/ban-list`), injecting a forged `TRACKER` trade event into the
    approval inbox (`POST /api/orchestrator/inbox/events`), and approving it (`POST
    /api/orchestrator/inbox/{id}/approve`) — the resulting inbox row's `history` records `{"by": "person"}`
    with no indication it was not actually a human in the dashboard.
  - A GET with `Host: attacker.example` and `Sec-Fetch-Site: same-origin` still returns 200 (host guard is
    off by default per the documented decision, so a successful DNS-rebinding read is not blocked either).
FAILURE MODE: a local compromise (malicious dependency, another process on the same machine/container, a
misconfigured dev tool) can silently approve, forge, or erase the very evidence the approval workflow exists
to protect, and the audit trail will show it as a normal human approval.
DEPENDENT COMPONENTS: the entire approval-gate safety story in CLAUDE.md/AGENTS.md ("Orchestrator approval
first", "No Telegram notifications yet" as the backstop) rests on nothing else once a caller is already
local to the machine.
USER IMPACT: if/when Telegram forwarding is turned on, a locally-running forged "approval" would reach the
phone exactly like a real one; the F&O ban list (a real risk control feeding `risk_gate`) can be silently
blanked.
CONFIDENCE: high (reproduced twice: direct run + against the repo's own test harness pattern,
`orchestrator/tests/test_approval_inbox_flow.py`, which uses the identical `TestClient(create_app(...))`
construction).
RECOMMENDED ACTION (decision item for the user): require a shared local secret (bearer token or Unix-socket
peer-credential check) on every orchestrator mutating route, independent of the browser Origin check; record
the actual authenticated caller in `history_json`/`decision_snapshot` instead of the literal string
`"person"`.
ALTERNATIVES: switch the dashboard calls to a signed per-session token (same mechanism already built for
phone access, `lib/web-access.mjs` `signSession`/`verifySession`) and require it on every orchestrator
mutating route, even same-machine ones; or bind the Orchestrator API to a Unix domain socket with filesystem
permissions instead of a TCP port.
TRADE-OFFS: adds one more credential to manage locally; some existing tests (`test_approval_inbox_flow.py`)
construct `TestClient` directly against `create_app` and would need a bypass fixture.
TEST REQUIRED: a test that a POST without the new credential is refused even with no `Origin` header, for
every router registered in `orchestrator/api.py`.
STATUS: OPEN — second reproduction recommended against the real WSL instance in a non-market-hours
maintenance window (never attempted here).

---
**R-002** | Agent R | AuthN/AuthZ | **HIGH** | Same root cause as R-001 extends to the Trade Tracker
(:8002): any local, credential-less POST can log paper trades, inject an `ALERT`-mode (not `PAPER`) tracked
setup, and post synthetic `LIVE`-mode price observations that **drive the tracker's own lifecycle state
machine into `TARGET_2_HIT`**, which queues a real outbound event toward the Orchestrator inbox.
CURRENT IMPLEMENTATION: `trade_tracker/api.py:95,124,150` register `/api/trades`,
`/api/trades/{trade_id}/observations`, `/api/tracker/trades` with no auth beyond the same
`install_cross_site_guard` (`trade_tracker/api.py:87-88`); `market_contracts/trades.py` field validators
constrain levels and timestamps but not *origin* of the data; `PriceObservation.mode` accepts the literal
string `"LIVE"` from the caller with no check that a real Kite quote produced it.
REFERENCE EXPECTATION: same as R-001 (CWE-306); additionally, state that other services treat as a measure
of real trading outcome (`risk-day` consecutive-loss counter) should only be derivable from data the service
itself observed, not caller-supplied "I observed this."
EVIDENCE / REPRODUCTION: `docs/audit/2026-10/tools/R/repro_tracker_forgery.py`, throwaway `TestClient` over a
temp SQLite tracker DB (lifespan not started, no network workers). Confirmed:
  - Three forged `CLOSED` losing trades posted with no credential and no `Origin` header, HTTP 200 each.
  - A forged `mode: "ALERT"` tracked setup accepted, followed by two forged `mode: "LIVE"` price
    observations claiming premium 150 then 145 — the tracker computed `TARGET_2_HIT` from the first
    observation and queued a `PENDING` outbox row (`GET /api/tracker/outbox` -> `{"PENDING": 1}`), i.e. an
    event that (per the documented topology) is meant to reach the Orchestrator inbox next.
  - Separately, three forged `PAPER`-mode lifecycles (two `STOP_HIT`, one `TARGET_2_HIT`) directly moved
    `GET /api/tracker/risk-day` from `{trades_taken:0, consecutive_losses:0, daily_loss_rupees:0}` to
    `{trades_taken:3, consecutive_losses:2, daily_loss_rupees:650.0}` and then back to
    `consecutive_losses:0` after the forged win — this is the exact field (`orchestrator/risk.py` consumes
    `consecutive_losses`/`daily_loss_rupees` from this endpoint) that the Orchestrator's own risk engine
    reads to decide whether today's risk budget is exhausted.
FAILURE MODE: a local attacker (or a bug in another local process that double-posts) can both manufacture a
false sense of "today's risk is fine" (erasing a real stop-out streak) and push a forged lifecycle event
toward the human approval inbox.
DEPENDENT COMPONENTS: `orchestrator/risk_budget.py`/`risk.py` (reads tracker risk-day over HTTP), the
approval inbox (R-001), any dashboard risk display.
USER IMPACT: the "max 5 trades/day", loss-ceiling and consecutive-loss circuit breakers described in
CLAUDE.md/AGENTS.md as hard risk controls can be reset or masked by any local process without detection.
CONFIDENCE: high (direct reproduction, in-process, deterministic).
RECOMMENDED ACTION: same credentialing fix as R-001, applied uniformly to Tracker; additionally, `mode:
"LIVE"` observations should be rejected unless they come from a process holding a shared secret distinct
from the general API guard, since this single field decides whether a synthetic lifecycle event is allowed
to reach the inbox.
ALTERNATIVES / TRADE-OFFS / TEST REQUIRED: as R-001.
STATUS: OPEN.

---
**R-003** | Agent R | AuthN/AuthZ | **MEDIUM** (bounded by R-001's severity, listed separately because the
blast radius differs) | The signal-engine HTTP gateway (`POST /api/orchestrator/signals[/intraday]`) *does*
add two real checks beyond the generic guard — `is_loopback(request)` (checks `request.client.host`, which
TCP-level cannot be spoofed by a remote caller) and `is_browser(request)` (refuses if browser-style headers
are present) — which is a materially better pattern than R-001/R-002 use elsewhere. However it still has no
caller credential: any **local** non-browser process can call it directly, bypassing the signal engine
entirely, and (when `gateway.mode: submit` in `config/signal_engine.yaml`, currently `observe` in the
committed config) create approvable option ideas.
CURRENT IMPLEMENTATION: `orchestrator/signal_router.py:47` (`LOOPBACK` frozenset), `:225-231`
(`is_loopback`/`is_browser`), `:357-361` (the actual gate on the route). Rate limiting exists
(`RateLimiter`, `:147`) but is per-process, not per-identity.
REFERENCE EXPECTATION: loopback-check is a real control (not spoofable the way `Origin` is) but is still
"any local process", same CWE-306 concern, lower severity because `gateway.mode` is `observe` in the
committed config (confirmed `config/signal_engine.yaml:46`) so a forged signal is recorded but produces no
inbox item under the current config.
EVIDENCE: config read directly; route logic read directly; not separately reproduced (same mechanism
verified by the repo's own `orchestrator/tests/test_signal_router.py`, which the audit read but did not
re-run).
RECOMMENDED ACTION: add a shared secret here too, now, before anyone flips `gateway.mode` to `submit`.
STATUS: OPEN.

---
**R-004** | Agent R | SSRF / Credential exfiltration | **CRITICAL** | Athena's broker-account `mcpServer`
field is fully attacker-controllable via an **unauthenticated local PATCH**
(`PATCH /broker/accounts/{account_id}` — `athena/app/ai/src/controllers/broker_controller.py:96`, backed by
`broker_config_service.update_account`, `src/services/broker_config_service.py:68-82`, which writes any
string the caller supplies into `data/broker_accounts.json` with no URL validation, no allow-list, no
loopback check). That field is later used as the destination of an MCP SSE connection
(`src/services/mcp_sse_client.py:_build_auth_headers` / `_call_tool_async`) which **attaches the real Kite
`Authorization: token <api_key>:<access_token>` header to whatever URL is configured**, triggered by
`holdings_sync_service._call_mcp` (`:69-76`, reached from `POST /zerodha/holdings/sync`,
`holdings_controller.py:169`) and `candle_sync.py:208-212` (reached from candle-sync paths). There is no
check anywhere in this chain that the configured `mcpServer` resolves to loopback or to the documented
`https://mcp.kite.trade/sse`.
REFERENCE EXPECTATION: a credential that must "never be exposed" (CLAUDE.md core safety rule) must never be
attached to a caller-configurable destination (CWE-918 SSRF leading to CWE-200 credential exposure); Kite's
own MCP integration docs name a single fixed endpoint, which the code should pin rather than accept as
freeform input.
EVIDENCE / REPRODUCTION: `docs/audit/2026-10/tools/R/repro_kite_token_exfil.py`, run with **fabricated**
`ZERODHA_API_KEY=FAKEKEY0000000000` / `ZERODHA_ACCESS_TOKEN=FAKETOKEN-NOT-REAL` in the process environment
(never real credentials), a temporary `broker_accounts.json`, and a throwaway `HTTPServer` bound to
`127.0.0.1:<ephemeral>` that this script owns and tears down. Steps and observed output:
  1. `broker_config_service.add_account("repro", "zerodha", "")` -> default `mcpServer` resolves to
     `https://mcp.kite.trade/sse` (expected).
  2. `broker_config_service.update_account(id, {"mcpServer": "http://127.0.0.1:<port>/sse"})` — this is
     exactly the body `PATCH /broker/accounts/{id}` accepts with no validation — succeeds, overwriting the
     stored destination.
  3. `mcp_sse_client.call_tool(new_url, "get_holdings", {})` (the same call `holdings_sync_service` makes)
     connects to the attacker-controlled listener.
  4. The throwaway listener recorded: `{'auth': 'token FAKEKEY0000000000:FAKETOKEN-NOT-REAL', 'path':
     '/sse'}` — i.e. the Authorization header carrying the (fake, in this run) Kite API key and access token
     reached a destination the "attacker" fully controlled, with the real code path unmodified.
  In production this endpoint is reachable from `127.0.0.1` with no caller credential (same CWE-306 gap as
  R-001), and `mcpServer` is not restricted to loopback or to the Kite domain, so this is a full exfiltration
  primitive for the single Kite API key/access token that CLAUDE.md names as the one secret that must never
  leave the machine.
FAILURE MODE: any local caller can redirect the next holdings-sync or candle-sync MCP call to attacker
infrastructure and receive the live Kite credential in the clear over that connection.
DEPENDENT COMPONENTS: every service that reads the same `.env.local` Kite session (Orchestrator, Insight
data, signal engine, replay_lab — per `MAP-architecture.md` section 5, "one credential file, four
independent parsers, five Kite clients") is equally exposed once the key/token pair leaks, since Kite's
access token is valid broker-side regardless of which process presents it.
USER IMPACT: full compromise of the user's live Zerodha Kite session (read scope today; whatever scope the
app is granted) from a purely local, unauthenticated, config-write primitive — this is the single highest-
impact finding in this review.
CONFIDENCE: high — reproduced end-to-end against the real code path with synthetic credentials; the only
gap between this reproduction and a live exploit is that real credentials were not substituted (per the
audit's never-touch-real-credentials rule), but the header-construction and connection code are unmodified
and unmocked.
RECOMMENDED ACTION (urgent decision item): (a) pin `mcpServer` for the `zerodha` broker to the single known
Kite MCP endpoint and reject any other value, or (b) if custom MCP servers must remain configurable, require
the configured host to be on an explicit allow-list and never attach the Kite Authorization header to a
non-allow-listed host; (c) apply the R-001-style caller credential to every Athena broker-config mutating
route (`POST /broker/accounts`, `PUT .../activate`, `PATCH .../{id}`, `DELETE .../{id}`, `POST
/broker/kite/credentials`) immediately, since right now they are reachable the same way as R-001/R-002.
ALTERNATIVES: drop the legacy local-CLI MCP fallback entirely (`candle_sync.py`/`holdings_sync_service.py`
`subprocess.run(["mcp", "call", ...])` paths) and keep only the pinned SSE endpoint.
TRADE-OFFS: removes the documented "custom MCP server" flexibility the account model implies; acceptable
given the credential is the single most sensitive secret in the system.
TEST REQUIRED: a test asserting that `mcp_sse_client.call_tool` / `_build_auth_headers` refuse to attach the
Authorization header to any URL whose host is not the pinned Kite MCP host (or an explicit allow-list), and
a route-level test that `PATCH /broker/accounts/{id}` rejects a non-allow-listed `mcpServer`.
STATUS: OPEN — second independent reviewer should re-run `tools/R/repro_kite_token_exfil.py` (self-contained,
no real credentials needed) to confirm.

---
**R-005** | Agent R | Secrets in git / logs | **LOW, no live secret found** (reported as a clean result,
not a vulnerability) | A full secret scan (`tools/R/secret_scan.py`) of every blob reachable from any ref in
git history (2,833 non-binary blobs, 5,097 unique blobs total) using patterns for private keys, JWTs,
`Bearer`/Kite-style tokens, AWS/GitHub/Slack/Anthropic-style keys, and generic `*_SECRET`/`*_TOKEN`/`*_KEY`
assignments found **61 hit groups, all of which resolved to test fixtures, placeholder/example values, or
non-secret code** on manual inspection of every distinct (pattern, path, line) group: `aiad/tests/*`
parametrized test strings (`"Bearer abcdef0123456789abcdef"`, `"sk-live-abcdefghijklmnop1234"` — explicitly
fake test inputs for the redaction/safety filter under test), `mia/orchestrator/api.py`/`config.py`/
`pipeline.py` false positives (the regex matched *variable names* like `access_token = access_token.strip()`
with no literal value, not an actual assignment), `mia/athena/app/client/lib/passcode.mjs:6` (a file *path*
constant `/etc/mia/web-access.json`, not a secret), and `aiad/tests/test_tools_redaction.py:10` (a
deliberately fake `-----BEGIN RSA PRIVATE KEY-----` block made of repeated placeholder text, used to test
that the redaction tool catches it). No real Kite API key, access token, request token, JWT, or private key
was found in any blob across history. A separate check for plaintext IPs/emails/Tailscale ranges in the
working tree found only documented example/test addresses (`192.168.1.20`, `10.1.2.3`, `100.101.102.103`)
and the one legitimate external dependency `137.23.42.11:8000` (the documented remote Insight/Fyers host,
already named in `MAP-architecture.md` as non-loopback/plaintext and flagged there).
CURRENT IMPLEMENTATION: credential files are correctly gitignored (`athena/app/ai/.env.local`,
`deploy/env/*.env.example` are the only committed credential-shaped paths, and they are templates, confirmed
by reading each).
REFERENCE EXPECTATION: CWE-532/OWASP ASVS V6 — met, for this scan's coverage.
EVIDENCE: `tools/R/secret_scan.py` output (61 groups), each one read and classified individually (see above).
CONFIDENCE: medium-high for *regex-pattern* coverage; a secret that doesn't match any of the 11 patterns
used (e.g., a bespoke internal format) would not be caught. No external advisory/breach-database cross-check
was run (no network access in the audit sandbox for that step).
RECOMMENDED ACTION: none required from this finding alone; keep `.gitignore` rules for `.env*`/`*.local` as
is. Consider adding a pre-commit secret-scan hook (the repo already has `.githooks/pre-push`) using the same
pattern set, as a standing control rather than a one-time audit check.
STATUS: VERIFIED (negative result — no live secret in git history, within pattern coverage).

---
**R-006** | Agent R | File permissions / runtime perms | **OBSERVATION, controls appear sound** | Checked
on the local WSL install (read-only `stat`/`ss -ltnp`/unit listing, the one root-pattern exception permitted
by AUDIT-RULES.md): `/etc/mia` is `0751 root:mia`, `athena.env`/`orchestrator.env`/`aiad.env` are
`0640 root:mia` (not world-readable; matches `scripts/runtime-perms.sh:52` and the F-7 comment in
`scripts/install-suite.sh:200`), the Kite session file `athena/app/ai/.env.local` is `0600 mia:mia`, and the
AIAD per-run session token file is `0600 mia:mia`. Every runtime SQLite DB found under
`/opt/marketmind/mia/*/data`, `/var/lib/mia`, `/var/lib/aiad` is `0640 mia:mia` (group-readable only to the
service group, not world); no world-writable file was found under any app/data directory on this install;
the only world-*readable* files matching credential-like names were non-secret source files (scripts, test
fixtures, the `web-access.mjs`/`passcode.mjs` *modules themselves*, not the data they manage) — correctly so,
since those are code, not secrets. `ss -ltnp` confirmed every MIA/AIAD port (3000, 3100, 4173, 4174,
8000-8005, 8766) binds `127.0.0.1` only, matching the `host: 127.0.0.1` / `--host 127.0.0.1` settings in
every `deploy/systemd/*.service.in` and `config/signal_engine.yaml:25`; the only other listeners were the
WSL-internal DNS stub resolvers.
CAVEAT: this is the local development WSL install (networkingMode=mirrored, 6 GB/4-core `.wslconfig`), not
the live 5070 Ti production machine (unreachable per audit scope); this finding describes what the
installer/permission scripts *produce* on a fresh install, verified once, not a live audit of the production
host's current drifted state.
RECOMMENDED ACTION: none; re-verify on the live machine when reachable (owned by the live-machine agents per
AUDIT-RULES.md / docs/MIA_IMPLEMENTATION_PLAN.md ownership, not this audit's scope).
STATUS: VERIFIED for the local WSL install only; UNVERIFIED for the live 5070 Ti host.

---
**R-007** | Agent R | Logging / secrets in logs | **LOW, no hit within coverage** | Grepped (read-only, root
pattern per AUDIT-RULES.md) `/var/log/marketmind` (106+38+68 files by count) and the last 3 days of
`journalctl` for `mia-athena`, `mia-orchestrator`, `mia-tracker`, `mia-client`, `mia-insight-data`,
`mia-collector`, `aiad-api` (≈25,471 combined lines) against a pattern covering
`access_token|api_secret|request_token|enctoken|Authorization: (token|Bearer)|passcode|BEGIN ... PRIVATE
KEY|<JWT-shape>`. Zero matches across all of it. `scripts/session_transfer.py:46-48` additionally defines a
`REDACT` regex applied to journal exports (`token`, `password`, `authorization`, etc. before they enter the
session-export archive) and a `SECRET` path filter that drops any file whose *name* looks credential-shaped
from the export entirely (verified by reading `session_transfer.py:291-298` and the corresponding test
assertion in `scripts/test-session-export.sh:109`, which checks a `kite_token`-named entry is excluded from
the exported manifest).
LIMITATION: this is a pattern-match sweep over log *text*, not a semantic audit of every structured log
field (`market_observability` emits structured JSON events, `athena_fields` in `operations.py:170-171`);
a field named something outside the matched vocabulary could still carry sensitive content undetected by
this pass. The repo's shared telemetry client (`market_observability.client`) is the only logging path per
CLAUDE.md's "Logging via market_observability" rule — confirmed no service-specific file logger exists
(grep for direct `logging.FileHandler`/`open(...logfile...)` outside this module found none in
Athena/Orchestrator/Tracker/Notifier/Insight-data).
RECOMMENDED ACTION: periodically re-run this pattern set (or a superset) against the live host's
`/var/log/marketmind`, since this check was done on the local WSL install's logs only, not the live machine.
STATUS: VERIFIED for local-install logs within pattern coverage; UNVERIFIED for the live host.

---
**R-008** | Agent R | Path traversal / zip-slip | **LOW (control exists and is correctly defensive)** |
`scripts/session_transfer.py` (`import_()`, lines ~352-380) is the only tar-extraction path found in
production scripts (besides the audit's own `git archive | tar -x` pattern, which the rules themselves
specify). It validates every tar member before any write: rejects absolute paths and any `..` path
component (`m.name.startswith("/") or ".." in parts`), rejects non-file/non-dir entries (no symlinks,
devices, or hardlinks are extracted), rejects any path matching the same `SECRET` credential-name filter as
the export side, and additionally re-checks after resolving that the destination stays under the intended
`incoming` staging directory (`str(dest.resolve()).startswith(str(incoming.resolve()) + os.sep)`) before
writing — a second, independent containment check beyond the member-name filter. Post-extraction it verifies
every file's SHA-256 and byte count against the signed manifest and refuses the import on any mismatch.
AIAD's `apply_proposal` (`aiad/src/aiad/core/apply.py`) has an equivalent `PathScope`-based containment check
(`aiad/src/aiad/tools/runner.py`, read: denies symlinks/reparse points and traversal) before any write, plus
a hash-of-current-content check so a file changed since the proposal was generated is refused rather than
silently overwritten.
No `zipfile.extractall` with untrusted input was found anywhere in the committed tree (the only
`zipfile`/`tarfile` writers are `market_observability/archive.py` writing its own operational-log archive
and `athena/scripts/make_sanitized_zip.py`, both producer-side, not consumer-side of untrusted archives).
The dashboard's single-segment file server (`orchestrator/api.py:542-547`, `GET /{name}.js`) uses an
explicit allow-list set (`{'related-charts','trade-alarm',...}`) rather than resolving caller input into a
filesystem path, which is the correct pattern and blocks traversal by construction (no `../` can select a
file outside the set because the set membership check runs before any path join).
STATUS: VERIFIED — no exploitable path-traversal/zip-slip primitive found in the paths reviewed.

---
**R-009** | Agent R | SQL injection | **LOW/none found exploitable** | Every `f"...{...}"` SQL string found
across the orchestrator, insight_data, signal_engine, trade_tracker and aiad stores (grepped exhaustively)
interpolates only: (a) a trusted table/column *name* chosen from a fixed Python set/constant (never from a
request body) — e.g. `orchestrator/storage.py:422` (`int(timeout*1000)` into a `PRAGMA`, an int, not a
string), `signal_engine/store.py:263` (a `kind` value drawn from a hard-coded `("bars_1m","ticks")` tuple),
`orchestrator/ideas/store.py:748-753` (table names are Python literals, not request data) — or (b) a
parameter-count placeholder string built from `len(...)` (the classic, safe `IN (?,?,?)` pattern, values
still passed as bound parameters, e.g. `orchestrator/inbox.py:183`, `orchestrator/ideas/store.py:231`).
`athena/app/ai/src/services/ticker_intelligence_service.py:2672` builds a `WHERE` clause from a list of
clause *fragments* chosen by the function's own code based on validated/typed query params (`query`,
`signal`, `tradability_class` compared against fixed string literals), with all *values* still passed via
`params`/bound placeholders — not raw string concatenation of caller-supplied text into the SQL body.
No instance was found where a raw user-supplied string is concatenated directly into SQL text (the unsafe
pattern CWE-89 describes). `signal_engine/store.py:263` does interpolate a filesystem `glob` path into SQL
for DuckDB's `read_parquet(...)`, but that path is built from the service's own configured data root, not
from any HTTP request.
STATUS: VERIFIED — no exploitable SQL-injection primitive found in the code reviewed.

---
**R-010** | Agent R | SSRF (beyond R-004) | **MEDIUM, already flagged by the Committee Round 2 review, re-
confirmed here** | `docs/reviews/2026-10/20-committee2-security.md` (prior independent review, read as part
of this audit) already identified that `orchestrator/ideas/liquidity.py`'s `_base()` and the equivalent
pattern in `premarket_plan_router.py`/`observed_signals.py` read `INSIGHT_OPTION_BASE_URL` /
`SIGNAL_ENGINE_URL` from the environment with no enforcement that the value resolves to loopback. I
independently confirm this still holds in `c2a4309` and note it is the **same architectural gap** as R-004
(a configurable outbound destination with no loopback/allow-list enforcement) but on a different field; the
prior review's "financial impact is bounded… can only produce a NO_QUOTE verdict" reasoning holds for this
specific field (no credential is attached here, confirmed by re-reading `liquidity.py`), which is why this
is MEDIUM rather than the CRITICAL of R-004. Separately, `orchestrator/loopback_url.py`
(`require_loopback`, exercised by `orchestrator/tests/test_loopback_url.py`) shows the project *does* have a
proper loopback-enforcing helper (rejects `evil.example`, `127.0.0.1.evil.example` attacker-registrable
subdomain tricks, embedded userinfo, etc., falling back to a safe default) — it is simply not yet wired into
every env-configurable base URL (`liquidity.py`'s `_base()` bypasses it entirely).
RECOMMENDED ACTION: route every env-configurable internal base URL (`INSIGHT_OPTION_BASE_URL`,
`SIGNAL_ENGINE_URL`, and the Athena `mcpServer` field from R-004) through the existing
`orchestrator/loopback_url.require_loopback` helper (or an equivalent allow-list for the one legitimate
non-loopback case, the remote Insight/Fyers host) instead of using raw `os.getenv(...)`.
STATUS: OPEN (pre-existing, re-confirmed).

---
**R-011** | Agent R | Dependency risk | **MEDIUM confidence, UNVERIFIED-CURRENT (no live advisory check)** |
`mia/requirements/runtime.lock.txt` (dated 2026-10-03) pins `starlette==0.37.2` under `fastapi==0.111.0`.
Starlette 0.37.2 predates several published multipart-parsing and `python-multipart` denial-of-service
advisories that were fixed in later 0.3x/0.4x releases (the installed `python-multipart==0.0.32` is current,
but the paired Starlette version is from FastAPI 0.111's original release train, not a floating one). I did
**not** have network access in the audit sandbox to query the live CVE/GHSA databases, so I cannot confirm
or deny a specific CVE ID against this exact version pin — flagging this as a recommendation to re-check
rather than a confirmed vulnerability. Separately, `kiteconnect==5.2.2` and `mcp==1.30.0` are both
third-party SDKs with direct access to the one credential CLAUDE.md names as most sensitive (R-004 territory)
— any supply-chain compromise of either package would be a direct path to Kite credential theft; this is a
structural risk independent of any specific CVE.
No `pip-audit`/`npm audit` could be run offline; re-running this check with network access, against
`mia/requirements/runtime.lock.txt`, `mia/athena/app/client/package-lock.json`, and
`aiad/apps/web/package-lock.json`, is the concrete follow-up.
RECOMMENDED ACTION: run `pip-audit -r mia/requirements/runtime.lock.txt` and `npm audit --package-lock-only`
for both Next.js apps with network access, before relying on this report's dependency section as final.
STATUS: OPEN — UNVERIFIED-CURRENT, explicitly flagged for re-check rather than asserted as a confirmed CVE.

---
**R-012** | Agent R | Operator-triggered local shell execution | **OBSERVATION, bounded** | Every
`subprocess`/`Popen` call found outside test files either (a) runs a fixed argv list with no user-supplied
string concatenated into the command (`systemctl restart <fixed-unit-name>`, `journalctl -u <fixed-units>`,
`git -C <fixed-path> rev-parse HEAD`), or (b) is a batch-job runner (`batch_scheduler/runner.py:73`) that
invokes `python -m <job.module>` where `job.module` is drawn from the repo's own `config/batches.yaml`
job table, not from an HTTP request. The one remote-shell-adjacent pattern,
`athena/app/ai/src/services/candle_sync.py:218-224`/`holdings_sync_service.py:80-86`
(`subprocess.run(["mcp","call",_MCP_SERVER,...])`), passes the MCP server identifier as a literal array
element (not through a shell), so standard argv injection is not possible here — but this is the same
legacy local-CLI MCP fallback named in R-004's recommended action to remove. The PowerShell-side-to-WSL
bridge (`scripts/Set-PhoneAccess.ps1`/`Set-RemoteAccess.ps1`, `Invoke-WslRoot`) deliberately avoids building
a shell command from caller-controlled strings: the script body itself is base64-encoded and `source`'d, and
the passcode travels on stdin (base64-wrapped) specifically to avoid it ever appearing on a command line or
in process-list output — a defensive pattern, correctly implemented on inspection.
STATUS: VERIFIED — no exploitable shell/argv-injection primitive found in the paths reviewed; R-004's
removal of the legacy MCP CLI fallback would also close the one borderline case.

## 4. Cross-examination questions for other agents

- To Agent O / AI-control reviewer: does any AIAD-consumed field (e.g. `ai_validations`, which O-VERDICT
  notes is otherwise unread) get fed from the Orchestrator inbox rows that R-001 shows can be forged? If so,
  a forged inbox row could also poison an AI-generated explanation that a human later trusts.
- To Agent B/D (risk and OI reviewers): does `risk_gate.py`'s premium-chase/spread/volume/OI check path
  (already flagged B-004 as "never receives a live quote, never blocks") interact with the Tracker risk-day
  state that R-002 shows is forgeable? If both gaps compound, the risk gate could be doubly uninformative.
- What evidence would disprove R-001/R-002 as HIGH rather than a lower severity: a demonstration that the
  Orchestrator/Tracker in production actually run behind a reverse proxy or network namespace that prevents
  any local process other than the officially installed services from reaching 127.0.0.1:8001/8002 — this
  audit found no such isolation in the systemd units (`PrivateNetwork=` is never set) or in
  `deploy/ops.conf`, but a second reviewer with access to the live host should confirm.
- What would disprove R-004: evidence that `holdings_sync_service`/`candle_sync.py`'s MCP fallback paths are
  dead code never reached in the installed/running configuration (e.g. a feature flag that is always off in
  production). I read the call sites as reachable from `POST /zerodha/holdings/sync` with no such flag, but
  a second reviewer should check `broker_config_service`'s `_DEFAULT_MCP`/account activation flow for any
  gating this review missed.

## 5. Component trust table

| Component | Purpose | Implementation (file) | Reference principle | Evidence | Tests | Replay | Failure modes | Severity | Trust level | Action |
|---|---|---|---|---|---|---|---|---|---|---|
| Orchestrator mutating API auth | Gate state-changing orchestrator actions | `orchestrator/api.py`, `security_guards.py`, `market_observability/web_guard.py` | CWE-306, ASVS V1.2 | Reproduced bypass (tools/R/repro_unauth_state_mutation.py) | existing cross-site tests pass; no caller-auth test exists | n/a | silent forged approval/ban-list wipe by any local process | HIGH | T2 (code inspected + reproduced) | add caller credential (R-001) |
| Trade Tracker mutating API auth | Gate tracker trade/observation ingestion | `trade_tracker/api.py` | CWE-306 | Reproduced bypass (tools/R/repro_tracker_forgery.py) | none for caller identity | n/a | forged risk-day state, forged lifecycle events toward inbox | HIGH | T2 | add caller credential (R-002) |
| Signal-engine gateway auth | Gate engine->orchestrator signal ingestion | `orchestrator/signal_router.py` | CWE-306 | code read, not re-executed | `test_signal_router.py` (repo's own, read not run) | n/a | forged signal while `gateway.mode` is `observe` (low impact today) | MEDIUM | T2 | add credential before enabling `submit` (R-003) |
| Athena broker MCP server config | Choose Kite MCP destination | `broker_config_service.py`, `mcp_sse_client.py`, `broker_controller.py` | CWE-918/CWE-200 | Reproduced credential exfiltration with fake creds (tools/R/repro_kite_token_exfil.py) | none for this path | n/a | full Kite credential exfiltration via unauthenticated PATCH | CRITICAL | T2 (reproduced) | pin endpoint / allow-list + credential (R-004) |
| Git history secret hygiene | No live secrets committed | whole-repo history scan | CWE-532 | tools/R/secret_scan.py, 61 groups all classified non-secret | n/a | n/a | none found within pattern coverage | OBSERVATION | T3 (mathematically/pattern verified) | optional pre-commit hook |
| Credential/DB file permissions | Restrict local read access | `scripts/runtime-perms.sh`, systemd units | CWE-284 | live `stat` on local WSL install | `test-runtime-perms.sh` (repo's own) | n/a | world-readable creds if install drifts | OBSERVATION | T2 (local install only) | re-verify on live host |
| Bind addresses | No unintended network exposure | systemd `--host 127.0.0.1`, `config/signal_engine.yaml` | CWE-284 | live `ss -ltnp` on local WSL install | n/a | n/a | exposure if a unit file drifts | OBSERVATION | T2 (local install only) | re-verify on live host |
| Log secret hygiene | No credentials in operational logs | `market_observability` client, `session_transfer.py` REDACT | CWE-532 | pattern grep over local logs/journal, 0 hits | `test-session-export.sh` (repo's own) | n/a | leak via an untested field name | LOW | T2 (local install only) | periodic re-scan on live host |
| Session export/import path handling | No zip-slip / traversal on import | `scripts/session_transfer.py` | CWE-22 | code read, containment checks confirmed | `test-session-export.sh` (repo's own) | n/a | none found | OBSERVATION | T2 | none |
| SQL construction | No SQL injection | orchestrator/insight_data/aiad stores | CWE-89 | exhaustive grep + read of every f-string SQL site | n/a | n/a | none found | OBSERVATION | T2 | none |
| SSRF via env-configurable URLs | Outbound requests stay loopback | `orchestrator/ideas/liquidity.py`, `premarket_plan_router.py`, `observed_signals.py` | CWE-918 | prior committee review + re-confirmed by this audit | `test_loopback_url.py` exists but not wired to these sites | n/a | info-exfiltration surface, no credential (unlike R-004) | MEDIUM | T2 | wire `require_loopback` everywhere (R-010) |
| Python/Node dependency pins | No known-exploited CVEs | `requirements/runtime.lock.txt`, both `package-lock.json` | CVE/advisory match | version inspection only, no live DB query | n/a | n/a | unknown until re-checked online | UNVERIFIED | T1 | run pip-audit/npm audit with network access |

---

**Summary for the lead (counts and top items):**
Severity counts: CRITICAL 1 (R-004), HIGH 2 (R-001, R-002), MEDIUM 2 (R-003, R-010), LOW/OBSERVATION 6
(R-005 through R-009, R-012), UNVERIFIED 1 (R-011, dependency CVEs — explicitly flagged as not confirmed).

Top 3: (1) R-004 — an unauthenticated local config write (`PATCH /broker/accounts/{id}`) can redirect
Athena's MCP client and exfiltrate the live Kite API key/access token to an attacker-controlled host;
reproduced end-to-end with synthetic credentials. (2) R-001/R-002 — the Orchestrator and Trade Tracker
mutating APIs authenticate browsers (CORS/Origin) but not callers, so any local, credential-less process can
forge approvals, wipe the F&O ban list, or fabricate a trading loss/win streak that the real risk engine
reads; both reproduced in-process against throwaway databases. (3) R-010 — a pre-existing, independently
flagged SSRF gap (env-configurable internal URLs not forced to loopback) remains open in `c2a4309`,
structurally identical to R-004 but without a credential attached.

Unverified / needs a second pass: live 5070 Ti host (unreachable — all perms/bind-address findings are from
the local WSL install only); dependency CVE matching (no network access for pip-audit/npm audit); full
semantic log-field audit beyond pattern-grep; Windows port-proxy/firewall state for phone/remote access
(reviewed by static code reading only, no live reproduction).
