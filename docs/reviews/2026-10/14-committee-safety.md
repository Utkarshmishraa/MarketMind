# Committee Safety Review — Round 2 (d272289)

**Reviewer:** Claude Sonnet 4.6 (independent peer review)
**Scope:** Committed diff 4d9fc90..d272289, branch product-review-2026-10
**Date:** 2026-10-06
**Verdict:** APPROVED WITH NOTES

---

## Safety checklist results

| Check | Result |
|---|---|
| No `place_order` / `modify_order` / `cancel_order` in changed files | PASS — grep confirms zero hits in production `.py`/`.js`/`.jsx` |
| No hardcoded credentials, API keys, or tokens | PASS |
| Live data does not flow into demo / mock / replay paths | PASS — demo endpoint returns hardcoded SIMULATED values, marked with `mode: SIMULATED` and disclaimer; session_outcomes excludes non-LIVE rows from every total |
| Orchestrator does not import Athena Python packages | PASS — ADR-8 test (`test_orchestrator_never_imports_athena_or_aiad`) enforces this statically |
| Athena does not import Orchestrator packages | PASS — `test_athena_never_imports_orchestrator` with one known-exception allowlist |
| Dashboard JS does not call broker APIs | PASS |
| Dashboard JS does not store sensitive data in `localStorage` | PASS |
| Telegram / Notifier does not make trading decisions | PASS — `forwarding_enabled()` guard is in place; `NOTIFICATION_FORWARDING_ENABLED` is unset in the committed state |
| No auto-approval from demo / replay / manual chart | PASS — `session_outcomes` is read-only; replay / demo cannot promote ideas |
| No per-service file loggers | PASS — no `FileHandler` / `RotatingFileHandler` additions found |
| SQLite connections use WAL helper | PASS (with one production note — see findings) |
| `/{name}.js` allowlist prevents path traversal | PASS — explicit set checked before `FileResponse` |
| Phone gateway read-only guard | PASS — `phoneReadOnly` blocks non-safe methods when HTTPS absent; tested in `phone-readonly.test.js` |
| Host guard bypass / WSL/localhost breakage | NOTE — guard defaults OFF (documented ADR, acceptable for now) |
| CSP / framing headers | PASS — `install_security_headers` sets `frame-ancestors 'self' <loopback>` and `X-Frame-Options: SAMEORIGIN`; tested |
| New endpoints auth / input validation | PASS (with MAJOR note on option-guide SSRF) |

---

## Findings

```
[MAJOR] mia/orchestrator/option_guide_router.py:26 — base() resolves the upstream Insight URL
from config.insight_option_base_url (INSIGHT_OPTION_BASE_URL env var) with no loopback
restriction. risk_budget_router.py line 14 correctly guards with
  if not url.startswith(("http://127.0.0.1", "http://localhost")): return None
option_guide_router has no equivalent check. If INSIGHT_OPTION_BASE_URL is set to a non-
loopback host (misconfiguration or env-var injection), the endpoint will make outbound HTTP
requests to an arbitrary host using user-supplied symbol and expiry parameters.
Fix: add the same loopback guard in base() or in build_router(); fall back to
{"available": false, "reason": "SSRF_GUARD"} for non-loopback URLs.
```

```
[MINOR] mia/.t293_patch.js:1 — Orphaned patch script committed to the repo tree. The file
mutates scripts/session_report.py via fs.writeFileSync at runtime (it is a one-shot apply
script, not a module). It is not referenced by any build or update script (confirmed by
grep) so it cannot be triggered accidentally, but it is a maintenance hazard: if run a
second time it fails silently (the marker string is gone) and it modifies production Python
source at deploy time. The correct fix has already been applied (session_report.py already
contains the patched text); the patch file should be deleted in a follow-up commit.
```

```
[MINOR] mia/orchestrator/tests/test_t290_t289_hardening.py:77 — The test-local _Ctx helper
opens sqlite3.connect(path) without WAL or busy_timeout. This is test-only code and will
not contend with production writers, but it is inconsistent with the project's rule and
could mask a locking bug in CI. Suggest using the signal_engine state.connect_db helper or
adding PRAGMA journal_mode=WAL to the helper.
```

```
[NOTE] mia/orchestrator/security_guards.py:7 — MIA_HOST_GUARD defaults to OFF (documented
in OPERATIONS.md and the settings registry). The comment explains why: phone gateway, WSL
address and Next rewrites have not been validated live yet. This is an acceptable interim
decision, recorded. The switch must be flipped (safety.host_guard = on) before any
external-network exposure.
```

```
[NOTE] mia/orchestrator/api.py:534-540 — The /{name}.js allowlist is correct. The set
{'related-charts', 'trade-alarm', 'operations', 'dashboard', 'release-ui', 'ideas-view',
'scanner-panel', 'context-panel', 'picks-panel', 'outcomes-panel'} is checked before
FileResponse; no path traversal is possible via the name parameter.
```

```
[NOTE] mia/athena/app/client/lib/web-access.mjs:safeNextPath — The post-login redirect
guard correctly requires an absolute local path (^\/), blocks //host double-slash and /\
backslash bypasses, and excludes /login and /api/ prefixes. Open redirect risk is
mitigated.
```

```
[NOTE] mia/orchestrator/session_outcomes.py:37-47 — provenance() correctly classifies rows
as REPLAY/SIMULATED/DEMO; the summarise() function excludes all non-LIVE rows from every
aggregate and reports them in excluded_from_live. Live totals cannot be polluted by replay
or demo data.
```

---

## Service boundary check

| Boundary | Result |
|---|---|
| Orchestrator imports no Athena/AIAD packages | PASS (ADR-8 test) |
| signal_engine is a standalone service; orchestrator communicates via HTTP + signal_router.py | PASS — signal_router.py imports only from `orchestrator.*`; the gateway contract is JSON/HTTP |
| Project Insight not modified | PASS — no files under the Insight path in the diff |
| Trade Tracker receives tokens, does not trade | PASS |
| Notifier deferred | PASS |

---

## Scripts / installer safety

`Start-MarketMind.ps1`: starts all services via `wsl.exe systemctl`; explicitly detects and stops stray Windows copies of the stack on ports 3000/3100/4173/8000-8004/8766; does not start any Windows-native server process; does not read credentials. No issues found.

`post-update.sh`: idempotent, runs as root, fixes permissions, enables systemd timers, installs optional packages with best-effort; exits non-zero on attention items but does NOT roll back the update. No credential handling. No issues found.

---

## Tests run

Tests were not re-executed by this reviewer (read-only review of committed state). The prior build note in the commit message states "not yet gated" — the release gate must be run before promotion to main.

---

*Review performed on committed HEAD d272289 only. Working-tree changes were not examined.*
