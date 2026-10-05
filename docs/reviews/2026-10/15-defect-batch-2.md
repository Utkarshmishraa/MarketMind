# 15 - Defect batch 2 (T-292, non-client part) and UI committee findings

Verified 6 Oct 2026 against the checkout (`product-review-2026-10`) and read-only GETs on the deployed instance
(:8000, :8001, :3000, :8004, :4173). The deployed services still run the old code, so "deployed" results show
the state before these fixes. Vocabulary as in `13-defect-batch.md`.

| Id | Check | Outcome | Evidence / change |
|---|---|---|---|
| FT-24 | `/session/today` after 15:35 | fixed now | `athena/app/ai/src/controllers/session_controller.py` `_recorder_check()`: after the scheduled stop (`SESSION_RECORDER_STOP_IST`, default 15:35) a stale log is PASS "Stopped as scheduled"; in hours it still FAILs after 600 s. Test `tests/test_session_controller.py::test_recorder_check_is_not_a_failure_after_its_scheduled_stop` |
| FT-29 | Insight 501 routes | closed with evidence | `insight_data/signals_api.py` installed by `api.py:183`; deployed :8004 and :4173 answer 200 for `/api/signals/decision/NIFTY` and `/smart-money/NIFTY` |
| FT-33 | Settings DB size in bytes | fixed now | `athena/app/ai/src/services/domain_views.py` `_human_bytes()`; row is now "Database Size" ("225.4 MB"). Test in `test_session_controller.py` |
| FT-34 | parameter validation | fixed now (5 of 5 reproduced) | N-09: `watch_market.UnknownInstrument` -> 404 on `watch/chart` and `watch/related` (503 stays for an unavailable/ambiguous catalogue); N-10: `chart-data?interval=` outside the supported set -> 422 (the `timeframe=zz` of the report is an unknown parameter name; the real parameter is `interval`); N-11: `POST batch/daily?date=` malformed -> 422 (the GET has no `date`); N-12: `/api/operations/events` now has `limit` (1..100, 422 otherwise) and Athena `/news` `limit>=1`, `offset>=0`; N-15: invalid quote selection -> 422 (Athena `broker_controller.py`). Tests `orchestrator/tests/test_ft34_validation.py` (4), `athena tests/test_route_regressions_t154.py::test_ft34_...` |
| FT-35 | unknown ticker 4-8.6 s | partly fixed / re-filed | Deployed now 2.7 s (was 4.1-8.6). A malformed `account_value`/`risk_percent` pair is now rejected before the provider lookups (`ticker_controller.py`). The 404 itself still needs the external lookups; a negative-result cache needs a decision on how long "no data" may be cached. Owner: Athena ticker analysis |
| FT-38 | Operations vs health for Insight | closed with evidence | F7-05 in tree: probe targets the local :8004 `/api/runtime`; deployed latest batch has INSIGHT `UP` (`test_insight_probe_targets_the_local_kite_built_service`) |
| FT-39 | no option-chain provider; FYERS label | partly closed / re-filed | `/api/orchestrator/options` now says plainly it is a placeholder and names the Kite-built chain route (deployed text confirmed). Re-filed: the provider key `FYERS` is a persisted enum/DB key (`contracts.Source`, `provider_health`) and an API field; renaming needs a contract migration. The dashboard row already carries `role` and `upstream_source` ("INSIGHT / NSE_LIVE") |
| FT-41 | small text slips on cards | re-filed | Dashboard JS (`ideas-view.js`, `dashboard.js`) is being edited by another agent in this checkout; the missing-space line was reworked there (`ideas-view.js:753`). Owner: dashboard lane; re-check with a screenshot after that batch |
| FT-42 | "n 1 · T1 100%" | re-filed | still produced by `btStats` (`ideas-view.js:1072`, `n ${s.n} · T1 ...`) without a small-sample label. Dashboard lane; suggested: show "n 1 (too few to judge)" below n=20 |
| FT-47 | replay ideas raw symbols | closed in code / stale data | `ideas/simulate.py:104` already sets `display_name` = Kite label for new replay ideas; the 100 stored replay rows on the deployed instance pre-date it (`display_name` None, `label` present). Regenerate the replay to refresh them |
| FT-53 | equity ideas created at 15:30 bar | re-filed | `entry_at 15:30` is the close of the last bar. Changing "no new idea on the final bar" alters the trade population and is a trading-rule decision (no silent tuning); needs the user/lead, owner `ideas/equity.py` + replay |

## UI committee findings (committee reviewed the wrong checkout; each verified first)

| Finding | Real? | Action |
|---|---|---|
| Notifier probe burns 3 s every 60 s | Real when the deferred Notifier is absent (here it is running, probe 2 ms) | `operations.py`: a deferred service is probed with a 0.5 s timeout (still reads UP if it runs, NOT_DEPLOYED if not). Test `test_deferred_service_probe_uses_a_short_timeout` |
| Empty "AI" sidebar group | Real (local-only link hidden on phone / before the effect runs) | `components/AppShell.jsx`: groups with no visible link are not rendered. Test `tests/app-shell-nav.test.jsx` |
| "Loading index levels..." skeleton when closed | Cosmetic, not trivial | Not changed: it is the initial client state before the first feed answer, not a closed-market state; a closed-market message needs the feed's `closed` verdict, which only exists after load (`stripVerdict` already prints "Last session close" then) |
| `:3000/api/runtime` 404 | Not a defect | No such route exists in the client and nothing needs it: Operations probes the client at `/orchestrator` (`api.py:110`, UP in the latest batch); `/api/runtime` is served by the Python services only. Probe and routes are consistent |

## Verification

- Orchestrator + tracker + insight_data: all pass except `test_settings_registry.py::test_every_setting_is_registered_or_ignored_with_a_reason`, caused by another agent's new untracked `config/signal_variants.yaml` (not in `settings_registry.yaml` yet). Not touched here.
- Athena: 369 passed (`-k "not native_windows"`).
- Client vitest on a temp copy: 261 passed; 1 failed (`web-access.test.js` "covers every script", it resolves `../../../../orchestrator/...` and my temp copy lacks that layout; passes in `release-gate.sh`'s layout).
