# Codex live evidence — October 2026

## 2026-10-09 — read-only checks (15:56 IST)

### T-429 — daily live evidence

- `wsl -u root -- marketmind session verify` — exit 0. Last lines: `2026-10-06: OK (no mirror copy)`, `2026-10-07: OK (no mirror copy)`, `2026-10-08: OK (no mirror copy)`.
- `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/health/ready` — `200`.
- `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8002/health/ready` — `200`.
- FAIL — `wsl -u root -- marketmind go-no-go` returned `NO-GO because: Deployed commit.` Its batch line says the 2026-10-09 chain completed with `backtest_run (SUCCESS)` (along with the other listed batch jobs).
- `backtest_run` batch result — `SUCCESS` for 2026-10-09, as reported by `marketmind go-no-go`; no separate matching `mia-batches` journal line was returned by the filtered journal query.

### T-430 — one-off read-only checks

- `curl -s http://127.0.0.1:8000/broker/kite/status` (filtered to key names only) — `apiKey` absent; `apiKeyHint` present. Top-level keys: `apiKeyHint, connected, hasAccessToken, hasApiKey, hasApiSecret, hasCredentials, tokenExpired, tokenUnverified, tokenValid`. No values were printed.
- `git grep -n localStorage -- mia/athena/app/client/app/settings mia/athena/app/client/app/kite-callback` — matches only legacy-key removal in `settings/page.jsx:86`, OAuth result storage/read/removal in `kite-callback/page.jsx:60` and `settings/page.jsx:671-672`, plus the legacy-key comment at `settings/page.jsx:75`.
- `curl -s http://127.0.0.1:8004/api/instruments/RELIANCE` — HTTP `200`, source `KITE`.

### T-485 — daily evidence

- `GET http://127.0.0.1:8001/api/orchestrator/ideas/status` — state `IDLE`; `timeliness` reports target `90.0 s` and `events: 0`. No p50/p90 or per-kind metrics were returned, so today’s per-kind timeliness is unavailable from this response.
- `npm audit --omit=dev` in `mia/athena/app/client` — completed; 71 production packages audited, 5 vulnerable packages (4 high, 1 critical): `nanoid` high, `next` critical, `postcss` high, `source-map-js` high, `xlsx` high (no fix reported for `xlsx`). No upgrades run.
- Python `pip-audit` — unavailable: the MIA and AIAD runtime venvs have no `pip_audit` module and no `pip-audit` command is installed; the checked Athena-specific `.venv` path does not exist. No package installation or upgrade attempted.
- T-486 user demo-check — no 9 Oct result is recorded in `docs/reviews/2026-10/postsession-2026-10-09/D-status.md`; its 10:00–15:00 window had passed when this evidence check was run, so no check was run after the window.

## 2026-10-13 — read-only checks (15:46 IST)

### T-429 — daily live evidence

- FAIL / unavailable — `wsl -u root -- marketmind session verify` — WSL refused to start the command: `Wsl/E_ACCESSDENIED` (exit 1). No session bundle verification result was produced.
- FAIL / unavailable — `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/health/ready` — HTTP `000` (connection unavailable from this Windows process).
- FAIL / unavailable — `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8002/health/ready` — HTTP `000` (connection unavailable from this Windows process).
- FAIL / unavailable — `wsl -u root -- marketmind go-no-go` — WSL refused to start the command: `Wsl/E_ACCESSDENIED` (exit 1). GO/NO-GO and the `backtest_run` batch line were not available; no batch result was inferred.
- `backtest_run` batch result — UNAVAILABLE because the required `marketmind go-no-go` command could not start. No rerun or service action was attempted.

### T-485 — daily evidence

- Alert timeliness — UNAVAILABLE: the required GET to `http://127.0.0.1:8001/api/orchestrator/ideas/status` could not connect (HTTP `000`); no p50/p90 values were available to compare with the 90 s target.
- `npm audit --omit=dev` in `mia/athena/app/client` — could not query the npm audit endpoint: `getaddrinfo ENOTFOUND registry.npmjs.org`. No dependency changes were made.
- Python `pip-audit` for MIA, Athena and AIAD — UNAVAILABLE: WSL startup is denied (`Wsl/E_ACCESSDENIED`); no Windows `pip-audit` command was installed. No install or upgrade was attempted.
- T-486 user demo-check — not run; its permitted 10:00–15:00 IST window had ended by the 15:46 IST evidence run.

