# 08 — AIAD (test committee agent 8, T-097)

- When: Mon 5 Oct 2026, 06:20–06:35 IST (pre-open; live SHADOW session at 09:15)
- Scope: AIAD API :8766 via the web proxy `http://127.0.0.1:3100/api/aiad/...` (Windows localhost), AIAD UI :3100,
  `aiad/` checkout at `develop` @ `2ffc434`, WSL systemd units.
- Mode: read-only. No code edits, commits, restarts, settings/retention changes or knowledge purge. No tokens printed
  (the session token file is not readable by the operator user; the proxy holds it server-side).
- Side effects (disclosed): one Market-tab question (`aiad-ui`, refused, logged as request); one `ai-diagnose.sh` run on a
  **scratch copy** of an incident report, whose Ollama fallback loaded `qwen3:8b` with Ollama's default 5-min keep-alive
  (expired ~06:33:47 IST). The original incident file was not touched.

## Results

| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |
|---|---|---|---|---|---|
| A01 | AIAD pytest (`PYTHONPATH=src /var/tmp/aiad-test/bin/python -m pytest tests -q -p no:cacheprovider`) | all pass | **674 passed, 1 skipped**, 1 warning (Starlette httpx deprecation), 39.9 s, exit 0 | PASS | WSL run, scratch `a8_tests.out` |
| A02 | `scripts/check_workflow.py --base origin/develop` | gate runs | `Workflow gate FAILED: ... No such file or directory: '/mnt/d/Projects/MarketMind/docs/governance/CHANGE_RECORD.json'` — script resolves `git rev-parse --show-toplevel` = MarketMind root, but the record lives at `aiad/docs/governance/`. Would also fail on `develop` branch rule. Not a code defect in this run's change set; the gate cannot run at all in the monorepo layout | FAIL (tooling) | exit 1 |
| A03 | Proxy health / allowlisted GETs | 200, no tokens in bodies | 19/20 allowlisted GETs 200 (0.01–0.41 s); `route` 422 (requires `category`, expected); grep of all bodies for token/secret/password values: 0 hits | PASS | scratch `api/*.json` |
| A04 | Proxy guards | refuse cross-site / no-origin / disallowed | no-Origin POST 403; foreign Origin POST 403; `Sec-Fetch-Site: cross-site` GET 403; foreign Host 403; `knowledge/purge` via proxy 404 (not allowlisted); direct :8766 without token 401 | PASS | curl status codes |
| A05 | Overview — Hardware/Models | real values, unknown shown as unknown | WSL, 5.8 GB RAM, RTX 2060 6 GB, Ollama 0.35.1 on 127.0.0.1:11434; 4 local models (nomic-embed, llama3.1:8b, qwen3:14b, qwen3:8b), none cloud-backed; "Inference location: unverified" | PASS | UI Overview text, `/status` |
| A06 | Overview — Storage card | sizes, retention, disk | aiad.sqlite3 373 KB (134 rows, oldest 2026-10-04 17:33Z), knowledge 82.2 MB (8 665 docs / 11 309 chunks / 15 901 revisions), repo-index 19.7 MB, models 19.7 GB; retention 7 d (env); no warnings. Free-disk figure is the WSL VHDX virtual size (1 012 GB free of 1 081 GB), "lasts 38 million days" | PASS (with P2 note) | UI Overview, `/data/storage` |
| A07 | Overview — Model admission (cold, 06:25) | admits a text model for market/text | **All text models refused**: qwen3:8b needs ~6.0 GB vs free VRAM 4.2 GB, "free RAM 0.0 GB after reserves" (RAM reserve 6.0 GiB ≥ WSL total 5.8 GiB). Decisions: `market/explain_decision` and `text/generate` = **blocked**, LOCAL_ONLY forbids cloud | FAIL (P1) | `/admission` 06:25 |
| A08 | Overview — Model admission (resident, 06:29) | admits once model loaded | With qwen3:8b resident (5.97 GB total, 4.21 GB in VRAM, rest on host), both capabilities = **run_local qwen3:8b (reuse_resident)** @4096; 8192 (think) refused; nomic-embed refused (free VRAM 0.1 GB) | PASS (conditional) | `/admission` 06:29, Ollama `/api/ps` |
| A09 | Overview — Applications | MIA client listed, no token shown | `mia` active, scopes intelligence, 133 req/7 d (knowledge/publish 67+, knowledge/search 19+, text/generate ok 1 / rejected 2 / unavailable 40+, market/answer_question unavailable 3); tokens "stored only as hashes" | PASS | UI, `/clients` |
| A10 | Requests tab | list + facets + detail | 100 most recent, facets ok 88 / rejected 2 / unavailable 44; clients mia 133, aiad-ui 1; detail view shows evidence, warnings, model path | PASS | UI Requests, `/data/requests/131` |
| A11 | MIA→AIAD text/generate today | answered | Every `text/generate` since 2026-10-04 17:41Z is **unavailable** (no model admitted); last ok = id 3, qwen3:8b, 16.8 s, `reuse_resident` | FAIL (same root cause as A07) | `/data/requests` |
| A12 | Secret guard false positive | prompts with `max_tokens` accepted | ids 1–2 (2026-10-04 17:33–17:38Z) **rejected**: "context appears to contain credentials or secrets at: max_tokens". Later identical requests no longer rejected (now `unavailable` instead) — looks fixed, not re-tested with a model | PASS (historical P2) | `/data/requests/1` |
| A13 | Market tab — desk | today's session from MIA | 2026-10-05: 0 ideas, 0 non-NO_TRADE, 113→118 NO_TRADE (all SHADOW); top blocks OPTION_* unavailable, PROVIDER_DISAGREEMENT, MARKET_SESSION_UNAVAILABLE (pre-open, expected); MIA reachable at :8001; AIAD judges data STALE (ZERODHA DISCONNECTED at 06:29 / STALE at 06:25, FYERS DELAYED); "No 5m candles returned from Zerodha" | PASS (correctly conservative) | UI Market, `/market/desk`, `/market/status` |
| A14 | Market tab — ask (one question) | answer, or refusal with admission reason | Q "Why is today NO_TRADE so far?" (live): stream fetching→evidence (0 ideas, 0 decisions, 113 NO_TRADE)→analyzing→result **status unavailable** in 0.52 s; reason = admission (qwen3:8b needs ~6.0 GB; free VRAM 4.2 GB, free RAM 0.0 GB after reserves; LOCAL_ONLY). No model ran, so no answer latency. Not repeated after the model became resident (one-question limit) | BLOCKED (no admitted model at 06:27) | scratch `api/ask.ndjson`; request "aiad-ui market/answer_question unavailable" |
| A15 | Knowledge search (BM25) sanity | relevant, symbol filter works, no-hit empty, injection-safe | Retrieval `revision-aware-v4-bm25`, FTS on, 40–90 ms. `Reliance`+symbol → RELIANCE docs top 5 (0.95–0.96); `NIFTY NO_TRADE low volatility` → orchestrator_decision NIFTY; `crude oil` (market_news) → relevant crude articles; nonsense term → 0 results; SQL-ish string → harmless results, no error. Issues: duplicate titles fill top-k (same article under 3 raw ids); `HDFC Bank results` ranks ICICI/Canara above HDFC Bank; mis-tagged symbols (Asian Games→ASIANPAINT, crude-oil outlook→MEDANTA, box office→STARHEALTH) | PASS (with P2 notes) | scratch knowledge queries |
| A16 | Reference ledger | status readable | `/reference/status`: 0 sessions, 0 reference alerts, reliability "insufficient"; archive not configured (`AIAD_ARCHIVE_DIR` unset). `aiad-reference-daily.timer` active, weekdays 16:30 IST | PASS (empty; no data to compare yet) | `/reference/status`, systemctl |
| A17 | Trust / evidence | honest levels | qwen3:8b chat UNPROVEN; market-explain OBSERVED 1/2 (50%); text-generation OBSERVED 1/1; 0 reviewed, no sign-off — nothing marked trusted | PASS | `/trust`, `/evidence` |
| A18 | `scripts/ai-diagnose.sh` on a sample incident (copy) | local analysis appended, cites cause | Real incident `20261005-002043-aiad-api-auto-restart.md` (cause in log: "Port 8766 is not available (Address already in use)"). Run on scratch copy: AIAD path skipped (token not readable by operator user), **Ollama qwen3:8b direct fallback** answered in 29.9 s. Analysis says "application crash or failure to bind to port" but does **not** cite the "Address already in use" line, and suggests `/health` (actual `/v1/health`) and a non-existent `/var/log/aiad-api.log`. The original watchdog analysis of the same incident was equally generic. Root cause: the script sends only `head -c 7000`; the log section starts at byte 1371 and the decisive line is at byte 10 526 | FAIL (quality, P2) | scratch `incident-copy.md` |
| A19 | Keep-alive timers | warm before open, cool after close | `aiad-warm.timer` next Mon 08:55 IST (`ai-router warm`, Persistent=true), `aiad-cool.timer` next Mon 16:00 IST (`warm --unload`); both active/waiting, never run yet (LAST n/a). Market window env set. `warm` loads via `pick_model` **without** consulting admission | PASS (not yet exercised) | `systemctl list-timers`, `systemctl cat` |
| A20 | Services | api + web up | `aiad-api` active (since 06:22:54 IST, NRestarts=0 but ~10 stop/start cycles 05:12–06:22 IST in journal — other agents/operator), `aiad-web` active, knowledge-intake timer every 2 min (latest index 35 s old). `ollama.service` not-found in WSL (Ollama served on 127.0.0.1:11434 from the Windows side) | PASS | systemctl, journalctl |
| A21 | UI console | no errors | Windows in-app browser on 127.0.0.1:3100: no console errors; Chat/Market/Requests/Overview render. Clicks via the pane timed out (pane not drawn); tabs switched with page JS for inspection only | PASS | browser pane |

Counts: **21 checks — 16 PASS (A06, A08, A12, A15, A16 with notes/conditions), 4 FAIL (A02, A07, A11, A18), 1 BLOCKED (A14).**

## Findings

### P0 — blocks Monday
None. AIAD is advisory only; it cannot change MIA decisions, SHADOW mode or forwarding. Its Market desk correctly
reports STALE/NO_TRADE pre-open.

### P1 — fix this week
1. **No text model is admissible cold on the WSL install; AI answers depend entirely on the 08:55 warm timer.**
   `Reserves.ram_bytes = 6 * GIB` (`aiad/src/aiad/hardware/planner.py:25`) is ≥ the WSL VM's total RAM (5.8 GiB,
   `.wslconfig memory=6GB`), so the RAM spill term is always 0 and qwen3:8b (~6.0 GB estimate) never fits the 4.2 GB
   usable VRAM. The planner measures WSL RAM, while Ollama runs on the Windows host and actually splits the model
   (4.21 GB VRAM + ~1.76 GB host RAM). Result: 44 `unavailable` requests since yesterday evening, the Market ask
   refused at 06:27. Once a model is resident, `reuse_resident` admits it (A08), so after 08:55 it should work — but
   if Ollama evicts/restarts mid-session, nothing reloads the model until the next weekday 08:55 and every request is
   refused again. Also `ai-router warm` (`aiad/src/aiad/core/warm.py`) and the `ai-diagnose.sh` Ollama fallback load
   models without admission, so the "admission" verdict and actual behaviour disagree.
   Repro: `curl http://127.0.0.1:3100/api/aiad/admission` with no model resident → all text plans `reject`.
   Suggested owner: AIAD (planner reserves should be host-aware or configurable, e.g. measure host RAM / env
   `AIAD_RESERVE_RAM_GB`). **Verify at 09:00 IST** that `/api/ps` shows qwen3:8b with long expiry and `/admission`
   decisions = `run_local`.
2. **`scripts/check_workflow.py` cannot run in the MarketMind monorepo.** It reads
   `<git toplevel>/docs/governance/CHANGE_RECORD.json`; after the flatten the toplevel is MarketMind, the record is at
   `aiad/docs/governance/`. The governance gate therefore fails for every change regardless of content (A02).
   Suspected file: `aiad/scripts/check_workflow.py` (`main`, `root = ...show-toplevel`). Also path scopes would
   need the `aiad/` prefix.

### P2 — later
3. **AI incident analysis misses the cause** (A18): `scripts/ai-diagnose.sh` sends `head -c 7000` of the report; the
   journal tail with the real error sits past byte 10 000, so the model sees health/ports/resources only. Send the
   *tail* of the log section (or grep error lines) instead; also the suggested commands use wrong endpoints
   (`/health`, `/var/log/aiad-api.log`). The AIAD path is never used from an operator shell (token unreadable); under
   the watchdog it was skipped too on 00:20 (API down), so Ollama-direct is the de facto path.
4. **Knowledge search quality** (A15): near-duplicate articles under different raw ids occupy several top-k slots
   (no title/URL dedupe); multi-term queries can rank other banks above the named one; symbol tagging of news is
   noisy (ASIANPAINT, MEDANTA, STARHEALTH examples). Tagging is probably on the MIA news-ingest side
   (`knowledge/publish` source); dedupe belongs in AIAD retrieval.
5. **Disk projection is meaningless in WSL** (A06): free space and "lasts ~38 million days" are computed on the
   VHDX's virtual 1 TB size, not the Windows drive that backs it.
6. **Admission UI while resident** shows nomic-embed refused (free VRAM 0.1 GB) — harmless today (BM25 search), but
   would block any embedding feature during market hours.
7. **Secret guard false positive** on the key `max_tokens` (requests 1–2, 4 Oct). Appears fixed (no later
   rejections); add a regression test if not already present.
8. **Reference ledger empty** (0 sessions, archive unconfigured) — nothing to compare until the 16:30 daily run
   records a session; `AIAD_ARCHIVE_DIR` unset.
9. **Starlette deprecation warning** in tests (`httpx` via `starlette.testclient`).

### Cross-area notes (not AIAD-owned)
- At 06:29 IST MIA reports provider ZERODHA **DISCONNECTED** and "No 5m candles returned from Zerodha" (was STALE at
  06:25) — daily Kite login not yet done; area 2 should confirm after login.
- aiad-api had ~10 stop/start cycles 05:12–06:22 IST (operator/other agents); the 00:16 incident was a port-in-use
  crash loop (`Address already in use` on 8766) — area 1 should confirm no duplicate/stray listener remains.

## Pre-open checklist items for AIAD
- 08:56 IST: `systemctl status aiad-warm.service` → success; `curl -s 127.0.0.1:11434/api/ps` → qwen3:8b, expiry far
  future; `curl -s 127.0.0.1:3100/api/aiad/admission` → decisions `run_local`.
- Then one Market-tab question to record model + latency (not done in this run because no model was admitted).
