# 11c — Test committee 5 Oct: status of areas 8 (AIAD), 9 (replay and benchmark), 10 (security and integrity)

Checked 5 Oct 2026 (evening) against the current tree on branch `product-review-2026-10`. Source reports:
`evidence/testing/2026-10-05/08-aiad.md`, `09-replay-benchmark.md`, `10-security.md`. Nothing committed, deployed or
restarted. Status words: FIXED (earlier commit), FIXED NOW (this pass, uncommitted), OPEN, OPERATIONAL (not a code
defect), WON'T FIX (reason given), DECISION (needs the user).

## Area 10 — security and integrity

| Id | Finding | Status | Evidence | Test |
|---|---|---|---|---|
| S-10 / F-1 | Next `/api/*` handlers accept cross-site POST | FIXED (T-214, 9afbcd4) | `mia/athena/app/client/middleware.js`, `lib/cross-site.js` | client vitest (cross-site) |
| S-11 / F-2 | WebSockets accept any Origin (:8000 x2, :8004) | FIXED (T-214) | `market_observability/web_guard.py` `refuse_cross_site_websocket`; used in `news_controller.py` (2 routes) and `insight_data/api.py` `/ws/live` | `insight_data/tests/test_ws_origin_guard.py` |
| S-19 / F-3 | Runtime data mode 777, replay WAL owned by operator | FIXED (T-215) | `scripts/runtime-perms.sh`, `marketmind perms`, UMask=0027 | `scripts/test-runtime-perms.sh` (30 pass) |
| S-23 / F-4 | `/broker/kite/status` returns the full API key | FIXED (T-147) | `kite_auth_service.py` returns `apiKeyHint` only | `athena/tests/test_kite_key_exposure.py` |
| S-24 / F-6 | Kite secret in browser localStorage | FIXED (T-083) | `settings/page.jsx` only clears legacy keys; login URL built server-side | `test_kite_key_exposure.py` |
| S-12 / F-5 | No Host allowlist (DNS rebinding reads) | PARTLY FIXED, DECISION | Logic and `MIA_HOST_GUARD=on` switch exist (`web_guard.is_foreign_host`, Next middleware); default is OFF because the phone gateway (T-231) and Next rewrites forward Host headers and I could not verify them on the live machine tonight. Browser-only check (Origin / Sec-Fetch present), loopback + configured hosts | `insight_data/tests/test_ws_origin_guard.py` |
| F-7 | `/etc/aiad/aiad.env` is 644 | FIXED NOW | `scripts/install-suite.sh` (0640 root:mia), `scripts/runtime-perms.sh` default credential list; systemd reads EnvironmentFile as root so the services are unaffected; takes effect on the next install or `marketmind perms fix` | `scripts/test-runtime-perms.sh` (2 new checks) |
| F-8 | SSRF fetch: `trust_env` on, no total deadline | FIXED NOW | `company_research_service._fetch_url_text`: `trust_env=False`, wall-clock deadline `RESEARCH_DOC_FETCH_DEADLINE_SECONDS` (30 s) | `athena/tests/test_web_security.py` (2 new) |
| F-9 / S-22 | Telemetry field redaction misses `request_token=` | FIXED NOW | `market_observability/client.py` `sanitize` now also covers `request_token`, `refresh_token`, `enctoken` (message/traceback path via `redact.py` already did) | `orchestrator/tests/test_committee_security.py` |
| S-01..S-09, S-13..S-18, S-20, S-21 | passes | PASS (no action) | — | — |
| S-25, S-26 | BLOCKED (user profile, mia-group dirs) | OPERATIONAL | `marketmind perms check` as root covers `/var/lib/mia` and `/var/lib/aiad` | — |
| Info | `/api/sources` :8004 refuses Insight's own origin 4173 | NOT A DEFECT | For T-150 source selector: add the origin through `MIA_ALLOWED_ORIGINS` when a caller exists | — |

## Area 9 — replay and benchmark

| Id | Finding | Status | Evidence | Test |
|---|---|---|---|---|
| 9.6 / F9-1 | Scoreboard "notified" counts silenced entries | FIXED (T-219, 78f1889) | `replay_lab/tools/scoreboard.py` entry-event rule, `signal_notified` kept as coverage | `test_replay_validation_t219.py` |
| 9.10 / F9-3 | Holdout not untouched | FIXED (T-219) | `replay_lab/splits.py` `calibration_sessions` in `config/validation.yaml`; one global split in `backtest/stats.py` | same file |
| 9.14 / F9-6 | Partial data returns 200, wipes replay ideas | FIXED (T-219) | `require_universe_bars` in `replay_ideas.py` -> 409 before clearing | same file (3 tests) |
| 9.15 / F9-7 | No test for the 409 path | FIXED (T-219) | tests listed above | same file |
| 9.4 / F9-2 | "16/17 to the minute" overstated | FIXED in docs (T-219), report FIXED NOW | `docs/LIQUIDE_PLAN.md` reworded; staged report now carries `reference_timing` (median, min/max, within 15 min, contract-match rate). Matcher still pairs NIFTY cycles by nearest time, not in order: OPEN (changing the matcher is calibration; user/architect call) | `test_committee_security.py::test_staged_reference_timing_summary_reports_distribution` |
| 9.18 / F9-8 | Kite fetch outside the blackout | PARTLY FIXED NOW | `replay_ideas.run()` skips the option-history fetch inside `backtest.yaml fetch.blackout_ist` and records `option_history_fetch: SKIPPED_KITE_BLACKOUT`. `POST /api/orchestrator/replay/kite` (`orchestrator/api.py`) still fetches at any hour: DECISION, because gating it removes the in-session replay chart the user may rely on, and `api.py` is mid-edit by others | `test_committee_security.py::test_replay_run_does_not_fetch_from_kite_inside_the_blackout` (window logic only) |
| 9.11 / F9-9 | Stats older than committed config, STALE by age only | FIXED NOW | `replay_lab/backtest/lookup.py`: status STALE plus reason when `stats.config_version` differs from the live `backtest.yaml` (the card already shows "stale"; the risk gate treats OK and STALE alike) | `test_committee_security.py::test_backtest_lookup_is_stale_when_config_version_differs` |
| 9.3 / F9-5 | Replay store mixes runs; ideas not stamped with config version | OPEN | Needs a column or payload field in the live `IdeaStore` plus scoreboard grouping. Replay-only, no live effect; not safe in the idea store the night before the open | — |
| 9.7 / F9-10a | Live scoreboard with no live data reads as "missed everything" | FIXED (T-219) | `scoreboard.py` marks sessions without MIA data | `test_scoreboard_marks_sessions_without_mia_data` |
| 9.8, 9.12 / F9-10 | 5-minute labelling ambiguity; `data status` omits options/history and needs root; `ideas_in_window` counts warm-up | WON'T FIX | Documented behaviour; reporting detail with no decision impact | — |
| 9.1, 9.2, 9.5, 9.9, 9.13, 9.16 | passes | PASS | — | — |
| 9.17 / F9-4 | Batch failed, ban list empty without as-of | FIXED / OPERATIONAL | T-216 (30b6224: patient fetch, retry timers, paste panel) and C3 (risk gate fails closed on a missing list, 8684152). `backtest_*` / `replay_*` jobs are in `batches.yaml` | T-216 tests |
| Note 11 | `GET /replay/ideas/report` initialises the store | WON'T FIX | `IdeaStore.initialize()` is idempotent schema creation by the service user; files are 640 since T-215 | — |

## Area 8 — AIAD

| Id | Finding | Status | Evidence | Test |
|---|---|---|---|---|
| A02 / P1-2 | `check_workflow.py` cannot run in the monorepo | FIXED (T-221, f7c50a6, 283891f) | `aiad/scripts/check_workflow.py`; this pass: `--base origin/develop --ci` passes | gate run |
| A07, A11 / P1-1 | No text model admitted cold (6 GB RAM reserve on 5.8 GB) | FIXED (T-221) | `hardware/planner.py` `Reserves.for_snapshot` scales with RAM, host-Ollama aware | `tests/test_admission_reserves.py` |
| A19 | `warm` loads without consulting admission | FIXED (T-221) | `core/warm.py` reports `admission` and `admission_override` | `tests/test_market_session_warm.py` |
| A18 / P2-3 | ai-diagnose misses the cause | FIXED (T-221) | `scripts/ai-diagnose.sh` sends error-line excerpts and the tail | `tests/ops` |
| A20 | Crash loop on port in use, web exit 143 | FIXED (T-168, T-223) | port-wait in the API start; `aiad-web.service.in` `SuccessExitStatus=143` | `test_admission_reserves.py::test_listening_ports_parse_proc_net_tcp` |
| P2-5 | WSL disk projection meaningless | FIXED (T-221) | `storage/disk.py` virtual-disk marking, optional `AIAD_DISK_HOST_PATH` | storage tests |
| A12 / P2-7 | Secret guard false positive on `max_tokens` | FIXED (T-155) | regression test exists | `tests/test_intelligence_safety.py` |
| P2-4 | Duplicate articles fill top-k | FIXED NOW | `aiad/src/aiad/knowledge/store.py` `search_knowledge`: one result per URL (or title+source+time without a URL). Symbol mis-tagging is on the MIA news-ingest side: OPEN, not AIAD | `tests/test_knowledge.py::test_search_collapses_one_article_published_under_several_ids` |
| P2-6 | Embedding model refused while a text model is resident | WON'T FIX | Correct admission outcome (VRAM full); no embedding feature uses it; AIAD frozen | — |
| P2-8 | Reference ledger empty, archive unset | OPERATIONAL | Fills after the 16:30 daily run; set `AIAD_ARCHIVE_DIR` if wanted | — |
| P2-9 | Starlette/httpx deprecation warning in tests | WON'T FIX | Upstream deprecation in test client only; no runtime effect | — |
| A14 | Market ask blocked pre-open | OPERATIONAL | Resolved by the admission fix; re-check after 08:55 warm | — |
| A01, A03..A06, A08..A10, A13, A15..A17, A21 | passes | PASS | — | — |

## Not fixed, and why

1. F-5 Host allowlist default OFF: DECISION. Turn on with `MIA_HOST_GUARD=on` in `/etc/mia/*.env` only after a browser check through the phone gateway and the Next rewrites on the live machine.
2. `POST /api/orchestrator/replay/kite` blackout: DECISION (see 9.18).
3. F9-5 config-version stamp on stored replay ideas: OPEN, needs an idea-store change.
4. Staged matcher in-order cycle pairing (F9-2): OPEN, calibration-class change.
5. News symbol mis-tagging: MIA news-ingest, not in these areas.

## Verification

- MIA: `orchestrator trade_tracker insight_data signal_engine` tests: 1360 passed. Athena (not native_windows): 366 passed.
- AIAD: 696 passed, 1 skipped; `check_workflow.py --base origin/develop --ci` passed (change record unchanged: `src/aiad/` and `tests/` already allowed).
- `scripts/test-runtime-perms.sh`: 30 pass. Client vitest not run (client untouched).

## Files changed this pass

`mia/market_observability/client.py`, `mia/athena/app/ai/src/services/company_research_service.py`, `mia/athena/app/ai/tests/test_web_security.py`, `mia/replay_lab/replay_ideas.py`, `mia/replay_lab/staged_replay.py`, `mia/replay_lab/backtest/lookup.py`, `mia/orchestrator/tests/test_committee_security.py` (new), `aiad/src/aiad/knowledge/store.py`, `aiad/tests/test_knowledge.py`, `scripts/install-suite.sh`, `scripts/runtime-perms.sh`, `scripts/test-runtime-perms.sh`.

After deploy: `wsl -u root -- marketmind perms fix` sets `/etc/aiad/aiad.env` to 640 root:mia. The first `backtest_run` after deploy refreshes `stats.json`; until then cards show "stale" if its config version differs.
