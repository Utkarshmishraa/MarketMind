# 01 — Architecture review (Lead Architect) — MarketMind / MIA

Ticket T-232 · requirements R-075 … R-082 (first priority R-077) · branch `product-review-2026-10` · 5 Oct 2026.
Read-only review. Code references are `path:line` in this branch. Runtime measurements were taken read-only on the
development machine (RTX 2060, host `Utkarsh`, WSL Ubuntu-22.04) on 5 Oct 17:45 IST; the live machine (RTX 5070 Ti) is
represented by its exported session study (`evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md`). No `.env`,
token or credential file was opened; only variable *names* were listed.

**Verdict in one paragraph.** The decision rules are careful and fail closed, and deploy / rollback / watchdog /
session-export tooling is far better than usual for a one-user system. But the *platform under the rules* is not yet
"robust, self-healing, self-reliant, keeps all logs" (R-077). Six facts decide that: (1) the NIFTY decision cycle runs
only while a browser tab is open; (2) application log messages are thrown away — neither journald nor the Operations
database receives the text; (3) the journal is capped at 500 MB / 30 days and the Operations events are deleted after
14 days, with no archive; (4) background workers inside the Orchestrator are unsupervised and die silently on the
first SQLite error while `/health` keeps answering "healthy"; (5) runtime databases and the Kite session file live
inside the git checkout that `update` rewrites; (6) four separate processes call Kite with their own rate limiters and
read Athena's credential file directly. These are fixed first. One application (R-081) comes second and is mostly a
routing and ownership decision, not a rewrite.

---

## 1. The architecture as built

### 1.1 Diagram

```mermaid
flowchart LR
  subgraph WIN["Windows 11 host (live: RTX 5070 Ti · dev: RTX 2060)"]
    BR["Browser tabs<br/>:3000 MIA · :8001 Orchestrator · :3100 AIAD · :4173 Insight"]
    PH["Phone (home Wi-Fi)"]
    OLL["Ollama :11434"]
    TASKS["Scheduled tasks: logon keep-alive,<br/>Evening Study 16:15"]
    PP["netsh portproxy LAN:3000 -> 127.0.0.1:3001"]
  end
  subgraph WSL["WSL2 Ubuntu-22.04 · systemd · user mia · all listeners 127.0.0.1"]
    GW["mia-lan-gateway :3001"]
    CL["mia-client :3000<br/>Next.js + BFF /mia-backend/*"]
    AT["mia-athena :8000<br/>Kite login, quotes, news, portfolio"]
    OR["mia-orchestrator :8001<br/>decisions, ideas, risk, inbox,<br/>Operations collector, static dashboard"]
    TR["mia-tracker :8002<br/>lifecycle, personal trades, risk-day"]
    ID["mia-insight-data :8004<br/>Kite chain, minute snapshots"]
    IN["mia-insight :4173 (Node)"]
    IR["mia-insight-reference :4174 (Node)"]
    AA["aiad-api :8766"]
    AW["aiad-web :3100"]
    WD["marketmind-watchdog (timer 60 s)"]
    TM["timers: mia-batches, mia-recorder,<br/>mia-insight-archive, mia-insight-compare,<br/>aiad-warm/cool/intake/reference"]
    ENV[("athena/app/ai/.env.local<br/>Kite key + daily token")]
    ODB[("orchestrator.sqlite3")]
    TDB[("tracker.sqlite3")]
    SDB[("snapshots.db + archive/")]
    NDB[("athena news.db")]
    JR[("journald 500 MB / 30 d")]
  end
  KITE["Zerodha Kite API"]
  NSE["NSE / niftyindices downloads"]
  REM["Remote Insight server"]

  BR --> CL
  BR -->|"direct, and POST /refresh every 30 s"| OR
  BR --> AW
  BR --> IN
  PH --> PP --> GW --> CL
  CL -->|rewrites| AT
  CL -->|rewrites| OR
  CL -->|rewrites| TR
  AT -->|writes| ENV
  OR -.->|reads file| ENV
  ID -.->|reads file| ENV
  TM -.->|batches read file| ENV
  AT --> KITE
  OR --> KITE
  ID --> KITE
  TM --> KITE
  TM --> NSE
  OR -->|GET| AT
  OR -->|GET| ID
  OR -->|GET| IR
  IR --> REM
  IN --> ID
  OR -->|handoffs POST| TR
  TR -->|quotes GET, events POST| OR
  TR -->|positions GET| AT
  OR -->|advisory| AA
  AA --> OLL
  AW --> AA
  AT -->|telemetry POST| OR
  TR -->|telemetry POST| OR
  ID -->|telemetry POST| OR
  CL -->|telemetry POST| OR
  OR --> ODB
  TR --> TDB
  ID --> SDB
  AT --> NDB
  WD -->|health GET, systemctl restart| OR
  TASKS -->|session export| WSL
```

### 1.2 Services, stores, schedulers

| Unit | Port | Role | Store (measured on dev, 5 Oct) | Evidence |
|---|---|---|---|---|
| `mia-athena` | 8000 | Kite OAuth + token file, quotes, news, portfolio, positions; 27 k lines incl. legacy analysis services | `athena/data/news.db` 236 MB; `athena/app/ai/.env.local` | `mia/deploy/systemd/mia-athena.service.in` |
| `mia-orchestrator` | 8001 | Decision pipeline, ideas worker, risk/backtest gates, approval inbox, Operations collector, static dashboard, replay | `orchestrator/data/orchestrator.sqlite3` **634 MB**, 26 tables | `mia/orchestrator/api.py:89-266` |
| `mia-tracker` | 8002 | Tracked setups, equity ideas, personal trades, daily risk state, outbox to inbox | `trade_tracker/data/tracker.sqlite3` 0.3 MB | `mia/trade_tracker/api.py:20-93` |
| `mia-client` | 3000 | Next.js UI, same-origin proxy `/mia-backend/{athena,orchestrator,tracker}`, login for LAN | none (reads `/etc/mia/web-access.json`) | `mia/athena/app/client/next.config.js:22-27` |
| `mia-lan-gateway` | 3001 | Marks LAN requests so the client enforces login | none | `mia/deploy/systemd/mia-lan-gateway.service.in` |
| `mia-insight-data` | 8004 | Kite option chain, instruments, minute snapshot recorder | `/var/lib/mia/insight-data/snapshots.db` 5 MB/session, `archive/YYYY-MM-DD/` ~2 MB | `mia/insight_data/api.py:45-49` |
| `mia-insight` / `-reference` | 4173 / 4174 | Node dashboards (Kite-built / remote server) | none | unit files |
| `aiad-api` / `aiad-web` | 8766 / 3100 | AI gateway + UI, advisory only | `/var/lib/aiad/AIAD` 138 MB | `deploy/systemd/aiad-*.service.in` |
| Ollama | 11434 | Local models (Windows app or WSL) | models | `scripts/install-suite.sh:137-161` |

| Timer | When (IST) | Does | Persistent |
|---|---|---|---|
| `marketmind-watchdog` | every 60 s | health GET x9, bounded restarts, incident files | n/a |
| `mia-recorder` | Mon–Fri 08:50 → 15:35 | polls the inbox, writes `replay_lab/data/live_sessions/<day>/session_log.jsonl` | **false**, no `Restart=` |
| `mia-insight-archive` | 15:50, 20:00 | exports snapshots + minute bars with sha256 manifest | true |
| `mia-batches` | 16:00, 16:20, 17:05, 20:00, boot+5 min | 8 jobs in `mia/config/batches.yaml` (catalogue, universe, market_events, minute_history, insight_archive, backtest_fetch, scoreboard, backtest_run) | true |
| `mia-insight-compare` | 09:20 … 15:15 | remote vs Kite comparison report | false |
| `aiad-warm` / `aiad-cool` | 08:55 / 16:00 | load / unload the local model | true / – |
| `aiad-knowledge-intake` | every 2 min, 24×7 | pulls Orchestrator evidence into AIAD | – |
| `aiad-reference-daily` | 16:30 | Liquide vs MIA comparison | true |
| Windows task "MarketMind Evening Study" | 16:15 | session export → study import → report → commit/push | only while the user is signed in |

**Who drives what.** Ideas: Orchestrator worker every 300 s plus pass duration (`ideas/service.py:321-336`). NIFTY
decisions: **the browser** (`orchestrator/dashboard/dashboard.js:419-421` → `api.py:976-995`). Tracker: 2 s polls of
Orchestrator quotes (`trade_tracker/api.py:41-56`). UIs: polling at 2 s, 5 s, 15 s, 30 s and 60 s (21 timers in the
Next client, 12 in the static dashboard). One SSE stream exists (`api.py:302-306`) and is used only for decisions.

**Machines.** R-075 makes the RTX 5070 Ti the single live machine. `deploy/live-machines.txt` is used only by the
study task. Nothing in a service knows whether it is the live or the dev install, so a dev machine can still log in
to Kite and invalidate the live session (one session per API key, T-207).

---

## 2. Failure-mode analysis

Columns: **Detected** by the system · **Heals** without a person · **Told** = the user is actively told (not "a pill
changed colour on a page that may be closed") · **Evidence** kept for the post-market review.

### 2.1 External dependencies and platform

| # | Failure | What happens today | Detected | Heals | Told | Evidence | Mark |
|---|---|---|---|---|---|---|---|
| F1 | Kite token expired / invalidated by another login | Ideas worker catches every exception into an in-memory string and sleeps 300 s (`ideas/service.py:334-336`); snapshots stop; batches stop without retry (`batch_scheduler/runner.py:184-188`) | Yes: `/health` → `zerodha: expired` (`api.py:644-661`); watchdog advisory once per hour 08:00–15:45 (`scripts/watchdog.sh:107-110`) | No (daily login is manual by design). After login the runbook still asks for `systemctl restart mia-insight-data` (`docs/OPERATIONS.md:64`) | No: an incident file and a pill | Weak: study shows "Kite/token Operations events today: none" — the transition is not an event | **GAP P1** |
| F2 | Kite login from the dev machine during the session | Live token dies; same as F1 | Only as F1 | No | No | No record of *which* machine logged in | **GAP P1** |
| F3 | Kite rate limit (HTTP 429) | Four independent clients, each with a private limiter: Orchestrator `RateLimiter(2.0)` (`ideas/service.py:70`), insight_data 0.35 s (`insight_data/kite.py:21`), batch fetchers, Athena. A 429 raises `ProviderError` (`providers.py:214-215`); one symbol's error aborts the whole 5-minute pass because the `try` wraps the pass (`ideas/service.py:329-335`) | No (not counted, not an event) | Partly (next pass) | No | Journal only: `#minute: HTTPStatusError` for every symbol in the 5 Oct batch | **GAP P1** |
| F4 | NSE / niftyindices download fails | `market_events` FAILED → incident + Batch page (T-216); missing ban list fails closed (`8684152`); universe falls back to the cached scan (`ideas/service.py:100-104`) | Yes | Retries on the next timer run | Incident file, Batch page | Yes | OK (P2: User-Agent decision open) |
| F5 | Ollama / AIAD down | Advisory only (R-069); MIA unaffected. `aiad-api` failed 13× and `aiad-web` 19× on the live machine on 5 Oct | Yes (watchdog) | Yes, 3 restarts/h then gives up | Incident file | Yes | OK for MIA; **GAP P2** (crash loop not diagnosed) |
| F6 | WSL VM stops / PC reboots / Windows update | Services start with `multi-user.target`; the keep-alive is a *logon* task (`mia/bootstrap.ps1:126`). `Persistent=true` timers catch up; `mia-recorder.timer` does not. In-memory state is lost: `ForecastEngine` state machine, candle buffers, level tracker (`api.py:98-101`) — never rehydrated | **No**: the watchdog lives inside the VM it would have to restart | No until the user signs in and clicks | No | Gap in every record with no marker | **GAP P1** |
| F7 | Disk full | Watchdog files an advisory below 3 GB (`watchdog.sh:114-115`) and does nothing else. `df /` inside WSL reports the 1 TB *virtual* disk (942 G "free" on dev), not the Windows drive holding the VHDX, so the check cannot fire for the real case. Orchestrator DB grows without bound (§3) | No (wrong measurement) | No | No | SQLite write errors would kill unsupervised workers (F12) | **GAP P1** |
| F8 | Clock / timezone | Stored times are UTC ISO (good). `date.today()` in system TZ at `orchestrator/api.py:1301`, `orchestrator/watch_market.py:11`, `trade_tracker/storage.py:402`. WSL2 clock can lag after host sleep; the Tracker's 60 s quote-age guard then mislabels quotes | No clock check in watchdog or verify | No | No | No | **GAP P2** |
| F9 | SQLite lock / busy | WAL + `busy_timeout=30000` everywhere (good). But: four separate `connect()` helpers (`orchestrator/storage.py:28`, `orchestrator/inbox.py:57`, `orchestrator/ideas/store.py:60`, `trade_tracker/storage.py:31`), a new connection per call; one write transaction per telemetry event in the *decision* database (`operations.py:49-52`, 42 k events on the live session); read-then-write in deferred transactions (`inbox.py:235-250`) which fail immediately with a stale-snapshot BUSY that `busy_timeout` does not cover | No | No — see F12 | No | Traceback only if uvicorn prints it | **GAP P0** (with F12) |
| F10 | Network loss | Providers → DISCONNECTED; Tracker → `DATA_DEGRADED`, never a false stop/target (`trade_tracker/lifecycle.py:65-69`, good); minute option-chain snapshots are simply missing and can never be re-fetched | Partly (`/health` degraded) | Loops resume | No | Snapshot gap has no explicit marker row | **GAP P2** |
| F11 | Batch job failure | Incident + Batch page + retry (T-216, good). Remaining: `replay_universe` reported SUCCESS with 0 files (study finding 4) — no post-condition; job output is only in the journal; `recovery_sessions: 5` means a longer outage is never back-filled; a corrupt `state.json` is silently treated as empty (`runner.py:90-97`) | Yes for non-zero exit | Yes | Incident file | Journal (rotates) | **GAP P1** (post-conditions; data is unrepeatable after ~4 Nov) |

### 2.2 Services

| # | Failure | What happens today | Detected | Heals | Told | Evidence | Mark |
|---|---|---|---|---|---|---|---|
| F12 | A background worker inside the Orchestrator dies | `deliver_outbox`, `forward_approved`, `deliver_equity_handoffs`, `deliver_handoffs` have no catch-all (`api.py:119-224`); `operations.batch()` catches only `httpx.HTTPError, OSError` (`operations.py:116-122`) — a `sqlite3.OperationalError` ends the task for good. Tasks are created and never checked (`api.py:235-243`). `/health` returns a hard-coded `"orchestrator": "healthy"` (`api.py:589`, `:680`) | **No** | **No** | No | "Task exception was never retrieved" at best | **GAP P0** |
| F13 | No browser tab on the Orchestrator dashboard | No `POST /refresh` → no provider refresh, no analysis, no decision, no decision evidence, no SSE. Two tabs → two interleaved cycles (no single-flight lock in `api.py:976-995`) | No | No | No | Hole in `decisions` with no marker | **GAP P0** |
| F14 | Orchestrator process crash / hang | systemd `Restart=on-failure` after 5 s; watchdog restarts after 3 failed minutes, budget 3/h (`watchdog.sh:11-12, 57-70`). Outboxes are durable; idea re-simulation is idempotent by event id. **While it is down every other service loses its logs** (telemetry queue 1000, then dropped: `market_observability/client.py:40, 62-65`) | Yes (process / HTTP) | Yes | Incident file | Incident keeps 150 journal lines, deleted after 30 days (`watchdog.sh:126`) | **GAP P1** |
| F15 | Tracker worker stuck | Loops have catch-alls (good, `trade_tracker/api.py:25-56`), but `/api/tracker/status` is a constant (`api.py:146-148`), so a stuck poll looks healthy to the watchdog and to `/health` | No | No | No | Warnings lose their fields (§3.1) | **GAP P1** |
| F16 | Athena returns 500s all session | 209 `ResponseValidationError` + 11 `SettingsResponse` errors on 5 Oct (study finding 5); `/health` stays 200 | No (nobody watches the error rate) | No | No | Journal tracebacks only | **GAP P1** |
| F17 | Ideas pass slow or failing | A pass re-fetches 15m / 5m / 1m history for every watch and F&O symbol at 2 req/s (`ideas/service.py:186-216, 262-286`); cadence is "pass duration + 300 s", so an entry can be seen many minutes late; failure is one in-memory string | No (`last_intraday_pass` age is not a health input) | Next pass | No | None | **GAP P1** |
| F18 | `mia-recorder`, `mia-lan-gateway`, the timers themselves | Not in the watchdog list (`watchdog.sh:74-84`); recorder has no `Restart=` and a non-persistent timer | No | No | No | – | **GAP P2** |
| F19 | Watchdog itself stops | Only `status.json` goes stale; nothing reads its age | No | No | No | – | **GAP P2** |
| F20 | Update during the session | Asked-first rule in the launcher; `update` checks out a new commit in the tree that holds the live DB and token, then restarts everything | n/a | Rollback on failed verify (good) | Console | `/var/log/mia-deploy.log` | **GAP P1** (state inside the checkout, §4.4) |

**Pattern.** Detection is built around "does the process answer HTTP 200". The real failures of 5 Oct were of a
different kind — a healthy process doing the wrong thing or nothing (F12, F13, F15, F16, F17) — and telling the user
means writing a Markdown file under `/var/log`. Both are structural, not tuning.

---

## 3. Logs and evidence: what exists, what is lost

### 3.1 What is logged where

| Stream | Where | Content | Retention today | Verdict |
|---|---|---|---|---|
| Service stdout/stderr | journald | systemd start/stop lines, uvicorn tracebacks, batch job output, watchdog lines. **Not** the applications' own log messages | `SystemMaxUse=500M`, `MaxRetentionSec=30day` (`/etc/systemd/journald.conf.d/mia.conf`, written only when the file is absent: `mia/scripts/bootstrap-wsl.sh:335-338`). Measured on dev: **408 MB used after 2.6 days**, 39 files; 118,711 lines on 3 Oct, ~17,000 on a normal day. A second storm like 3 Oct pushes a session out in days, not 30 | **GAP P0** |
| Application logs (`logging.*`) | Operations events | `configure()` removes every root handler and installs `CentralHandler` (`market_observability/client.py:111-114`), which stores only level, logger name, `athena_fields` and the exception *class* (`client.py:94-100`). The message text, its `%s` arguments and the traceback are discarded. Calls such as `_log.warning("link_create_failed event_id=%s error=%s", …)` (`ideas/router.py:477`) or `extra={'error_class': …}` (`trade_tracker/api.py:37-38`) reach the database as an anonymous `application_log` row | – | **GAP P0** — the single most damaging finding for R-077 |
| Operations events | `operational_events` in `orchestrator.sqlite3` | one row per HTTP request of every service (`client.py:199-204`), batch events, prune events. Live session: ATHENA 17,812 · ORCHESTRATOR 16,188 · TRACKER 5,284 · CLIENT 3,246 | **deleted after 14 days**, on every 60 s probe, no archive (`operations.py:112-113`). Dev: 362,478 rows, 199 MB + 31 MB of indexes | **GAP P0** |
| Telemetry transport | HTTP POST per event to :8001 | queue of 1000, then silently dropped; nothing is written while the Orchestrator is down or restarting | – | **GAP P1** |
| Decisions + evidence | `decisions`, `decision_evidence` (immutable triggers, `storage.py:96-104`) | full evidence per refresh, ~97 KB per row (325 MB for 3,334 rows) | never deleted, never archived → unbounded | Evidence OK; growth **GAP P1** |
| Indicator / breadth / regime snapshots | Orchestrator DB | pruned to the newest N rows on every save (`storage.py:458, 493, 523`) — 200 rows each on dev | hours | P2 (also inside decision evidence) |
| Ideas, idea events, inbox + history, links | Orchestrator DB | append-only events, `void_reason`, `history_json` | never deleted | OK |
| Risk-gate verdict shown on a card | nowhere | computed when the inbox is read (`ideas/router.py:323-384`), not stored; stored only inside an override note | – | **GAP P1** (study finding 8) |
| Tracker lifecycle, personal trades | `tracker.sqlite3` | positions, events, outbox outcome | never deleted | OK |
| Option-chain minute snapshots | `snapshots.db` → `archive/<day>/*.jsonl.gz` + sha256 manifest | NIFTY + BANKNIFTY | DB 7 days, archive kept; pruning refuses unarchived days | **OK** — the model for everything else |
| 1-minute bars, backtest data | `replay_lab/data/` (inside the checkout) 358 MB + 508 MB | – | kept | OK, wrong place |
| "Recorder" | `replay_lab/data/live_sessions/<day>/session_log.jsonl` | a poll of the inbox; duplicates `received_at` vs `event_at` already in the inbox table | kept | Redundant — delete (§4.7) |
| Watchdog incidents | `/var/log/marketmind/incidents/*.md` | summary + 150 redacted journal lines | **deleted after 30 days** (`watchdog.sh:126`) | **GAP P1** |
| Verify reports | `/var/log/marketmind/verify/*.md` (50 files on dev in 2 days) | – | never rotated | P3 |
| Session bundle | `marketmind session export` (`scripts/session_transfer.py`) | backup-API copies of the *whole* Orchestrator + Tracker DBs, day journal, incidents, verify, insight archive, batch state | manual, or the 16:15 Windows task on the live machine while the user is signed in | Right idea; three defects below |
| Client-side events | `CLIENT` rows in Operations | page/action correlation ids | 14 days | as Operations |
| Config in force | nowhere | YAML is re-read from disk on each use (`load_params`, `risk_gate.load_config`, `monitor.load_monitoring`) | – | **GAP P1** |

Session-bundle defects: (a) it copies the complete Orchestrator database every day — 634 MB today and growing by the
evidence table — so the daily bundle grows without limit; (b) it runs at 16:15, **before** `minute_history` (16:15),
`backtest_fetch` (16:30) and `scoreboard` (17:00), which is exactly why the 5 Oct study says "67 entered ideas, 0
labelled"; (c) it lives only inside the WSL virtual disk unless someone copies it — one corrupted VHDX loses
everything, including data that cannot be fetched again after the Kite subscription ends (~4 Nov).

### 3.2 What is gone after N days (today's settings)

| After | Lost |
|---|---|
| minutes (restart) | forecast state machine, in-memory idea-worker error, telemetry still queued |
| the same day | every application log message and traceback detail (never stored); risk-gate verdicts shown to the user |
| ~3–12 days (size cap; 3 days at the 3 Oct rate) | journald: service starts/stops, uvicorn tracebacks, batch job output, watchdog lines |
| 14 days | all Operations events: request timings, batch events, client actions |
| 30 days | incident reports; journald at the latest |
| never deleted, never copied off the VM | decisions, ideas, inbox, tracker, archives |

### 3.3 Retention design (decision ADR-3, ADR-4)

**Principle.** journald is the lossless primary log. SQLite holds indexed *facts*. A nightly **session bundle** is the
permanent post-market record, written inside WSL and copied to a Windows drive.

1. **Structured logs to stdout.** `market_observability.configure()` keeps a `StreamHandler` that prints one JSON
   line per record: `ts, level, service, logger, event, message, fields, exc (type + traceback), request_id`. The
   existing `sanitize()` runs on message and traceback. `CentralHandler` stays but becomes an *index* fed from the
   same record. Uvicorn access logs stay off (the middleware already measures requests).
2. **journald** (enforced on every install and update, not only when the file is missing):
   `Storage=persistent`, `SystemMaxUse=4G`, `SystemKeepFree=10G`, `MaxRetentionSec=120day`, `MaxFileSec=1day`,
   `RateLimitIntervalSec=30s`, `RateLimitBurst=50000`. Watchdog prints one line per run only when something changed;
   `aiad-knowledge-intake` logs at WARNING and runs every 2 min in the session window, every 30 min outside it
   (those two units wrote 6,390 of the day's 16,834 lines on dev).
3. **Operations events** move to their own file `/var/lib/mia/ops/ops.sqlite3` (decision writes no longer share a
   WAL with telemetry), written in batches (≤ 200 rows or 1 s per transaction). Successful `http_request` rows are
   kept as one-minute aggregates per service + path (count, p50, p95, max, 4xx, 5xx); individual rows are kept for
   errors, for requests slower than 1 s and for every write request. Hot retention 35 days — and a day is deleted
   only after its bundle is verified (the rule `insight_data` already uses).
4. **Session bundle** — a systemd unit `mia-session-bundle.timer`, Mon–Fri 17:30 IST, `Persistent=true`, ordered
   after `mia-batches`; a second run at 20:15 completes late batch output. Target
   `/var/lib/marketmind/sessions/YYYY-MM-DD/`:

   | File | Source | Est. size/day (zstd) |
   |---|---|---|
   | `journal.jsonl.zst` | `journalctl --since <day> --until <day+1> -o json` for `mia-*`, `aiad-*`, `marketmind-*`, `ollama` | 1–5 MB |
   | `ops_events.jsonl.zst` | that day's Operations rows (full, before aggregation) | 3–6 MB |
   | `decisions.jsonl.zst`, `decision_evidence.jsonl.zst` | that day's rows only | 5–10 MB |
   | `ideas.jsonl.zst`, `idea_events.jsonl.zst`, `inbox.jsonl.zst`, `links.jsonl.zst` | rows opened or changed that day, voided ones included | < 1 MB |
   | `tracker.sqlite3` | backup-API copy (small) | < 1 MB |
   | `insight/` | hard links to the existing verified archive | 2–4 MB |
   | `minute_bars.jsonl.zst` | already produced by the insight archive | ~1 MB |
   | `config/` | every `mia/config/*` file + redacted `key=<set/unset>` list of env files + `config_hash` | < 0.1 MB |
   | `platform.json` | hostname, role, deployed commit, per-unit `NRestarts` and active-since, timer last runs, disk, clock offset | – |
   | `incidents/`, `verify/`, `batch_state.json`, `notes/` | copies | < 1 MB |
   | `manifest.json` | sha256 + size + row counts + "not found" list (as `session_transfer.py` does today) | – |

   About 15–30 MB per session, 4–7 GB per year. No personal quantities are added that the databases do not already
   hold; the bundle stays on the user's machines exactly like today's export.
5. **Off-VM copy.** The same unit copies the day folder to `MIA_ARCHIVE_MIRROR` (default
   `/mnt/d/MarketMind-archive/sessions/`), re-verifies the checksums there and records the result in
   `platform.json` and as an Operations event. A missing or failed mirror is an incident on the next morning's
   pre-open check.
6. **Hot-store pruning after a verified bundle**: `decision_evidence` older than 35 days is deleted through an
   explicit, logged maintenance command that drops and recreates the immutability trigger inside one transaction
   and records the count; `VACUUM` weekly on Saturday. Immutability is preserved by the bundle checksum, not by
   keeping 100 KB rows hot for ever.
7. **Incidents and verify reports** are kept 400 days; they are small.
8. `marketmind session export` becomes "tar the bundle folder(s)". One format for the nightly record, the study on
   another machine and the dashboard's "session outcomes" (T-236).

**A complete post-market record** therefore needs, per session: every log line with its message; every decision with
evidence; every idea event including voided ones; every inbox transition with the gate verdicts and quotes that were
shown at that moment (new, ADR-9); tracker events; market data as seen (chain snapshots, bars, VIX, breadth);
platform timeline (starts, restarts, deploys, Kite state changes, gaps); config in force; user notes. The rows
marked GAP in §3.1 are the parts of that record that are missing today.

---

## 4. Structural problems

### 4.1 The decision cycle belongs to the browser (P0)
`POST /api/orchestrator/refresh` is called only from `dashboard.js:420`. A decision-support system whose evidence
depends on a tab staying open is not self-reliant, and "accuracy" numbers computed from such a record are biased by
when the user was looking. The idea worker already shows the right pattern (server-side loop).

### 4.2 Logging is a lossy side channel through the busiest service (P0)
Covered in §3. Structurally: the Operations collector lives inside the Orchestrator, in the Orchestrator's decision
database, fed over HTTP, one transaction per event. The service that must stay most stable is the log sink for
everybody else, and when it is down the others go blind.

### 4.3 Four Kite clients, one credential file (P1)
`SERVICE_RESPONSIBILITIES.md` says Athena owns the Kite session. In the code the Orchestrator
(`orchestrator/config.py:111-122`), insight_data (`insight_data/kite.py:32-50`) and the batch tools read
`athena/app/ai/.env.local` themselves and call `api.kite.trade` directly, each with its own limiter and its own idea
of "expired". Consequences: no global rate budget (F3), four places to change when Kite changes, the token file sits
inside the git checkout, and the 5-minute idea pass re-downloads history for ~235 symbols instead of keeping bars
from a stream.

### 4.4 Runtime state inside the code tree (P1)
Defaults place `orchestrator.sqlite3` (`orchestrator/config.py:104-108`), `tracker.sqlite3`
(`trade_tracker/api.py:17`), `news.db`, `replay_lab/data/`, the batch state (`config/batches.yaml: state_file`) and
the Kite session file under `/opt/marketmind/mia/…` — the directory that `mia update` runs `git checkout --detach`
in (`mia/scripts/app.sh:109-123`) and that `preclean-deployed.sh` cleans. Today `.gitignore` protects them. One
wrong `git clean -fdx` during a repair is the end of the record. The env overrides exist (`ORCHESTRATOR_DB_PATH`,
`TRACKER_DB_PATH`, `ATHENA_KITE_ENV_FILE`, `MIA_MINUTE_HISTORY_DIR`, `BATCH_SCHEDULER_STATE`); they are not used.

### 4.5 State scattered, one file overloaded
Seven stores (Orchestrator DB with 26 tables, tracker DB, `news.db` with portfolio and fills, `snapshots.db`,
`replay.sqlite3`, batch `state.json`, AIAD store) plus watchdog state files, recorder JSONL and
`web-access.json`. The Orchestrator file mixes four different lifetimes: immutable decision evidence, the approval
workflow, a 222,591-row daily-bar cache (`idea_daily_bars`) and telemetry. No schema version (`user_version` is 0);
migrations are `ALTER TABLE` checks at start-up scattered over `inbox.py:77-95` and `ideas/store.py:72-113`.

### 4.6 Read paths that write
`GET /api/orchestrator/inbox` runs the lapse sweep (`ideas/router.py:284`); `GET /api/orchestrator/decision`
creates a decision when none exists (`api.py:1173`); `/health` fans out to three services with 3 s timeouts on every
call (`api.py:592-637`) and is polled by the watchdog and both UIs. Reads must be free of side effects so that
polling frequency never changes state. The sweeper task now exists (`api.py:183-201`); the write in the GET is
left over.

### 4.7 Duplicates and services doing each other's jobs

| Duplicate / misplaced | Evidence | Decision |
|---|---|---|
| Personal-trade verdict in Python **and** JS | `trade_tracker/personal_trades.py:149-189` vs `athena/app/client/lib/personal-trades.js:274-312` | Server only (T-229 §2.7); delete the JS rule |
| Two "recorders" | `mia-recorder` (inbox poller) vs the snapshot recorder in insight_data | Delete `mia-recorder`; lag = `received_at − event_at`, already in the inbox |
| Two session checks | `mia doctor` (`mia/scripts/app.sh`) vs `marketmind health/verify` | One command: `marketmind` |
| Orchestrator imports the Notifier's private formatter | `orchestrator/inbox.py:276` (`telegram_bot.api._format_message`) | Move the formatter to `market_contracts` |
| Orchestrator renders UI | 3,736 lines of static dashboard under `orchestrator/dashboard/`, served by 12 routes in `api.py:432-570` | UI leaves the Orchestrator (§4.9) |
| Athena still carries decision logic | `technical_decision_service.py`, `signal_calibration_service.py`, `backtest_service.py`, `position_intelligence.py`, `ticker_intelligence_service.py` (3,312 lines) | Freeze; list for removal once the pages that call them are retired |
| Three Insight processes | `:8004` data, `:4173` Node UI over it, `:4174` Node proxy to the remote server | Keep `:8004`; retire both Node servers after T-145 |
| Tracker reads positions from Athena while everyone else reads Kite directly | `personal_trades.py` → `/broker/kite/positions` | Correct direction; make it the rule (ADR-6) |
| Four SQLite connection helpers | §F9 | One helper in `market_contracts` |

### 4.8 Config sprawl and no record of the config in force
- Files: 13 in `mia/config/` (`backtest, batches, costs, ideas, indicators, instruments, market_events, risk,
  selection, strategies, validation` `.yaml`, `market_calendar.json`, `release_approval.json.example`);
  `/etc/mia/{mia.conf, marketmind.conf, orchestrator.env, athena.env, web-access.env, web-access.json}`;
  `/etc/aiad/aiad.env`; `athena/app/ai/.env.local`; `Environment=` lines in 20 unit files; `%USERPROFILE%\.wslconfig`;
  `deploy/live-machines.txt`.
- Environment variables read by code: 51 in Orchestrator/Tracker/insight/batch/replay/notifier, 44 in Athena, 25 in
  the client. `/etc/mia/orchestrator.env` is shared by four units.
- YAML is read from disk at use time, so an edit takes effect mid-session with no restart, no event and no trace on
  the decisions made before and after it. `ideas` stamps `config_version` / `algorithm_version` on a scan
  (`ideas/service.py:158`); approvals, risk verdicts and personal-trade levels carry nothing.

### 4.9 Two UIs — the path to ONE application (R-081)

Today: a Next.js app (`:3000`, 19 pages) and a static dashboard served by the Orchestrator (`:8001`), which the Next
app shows inside an `<iframe>` (`athena/app/client/app/orchestrator/page.jsx:19-27`); Insight is another iframe; AIAD
is a third origin. The launcher opens several tabs. Different origins mean different polling loops, different caches,
different error handling, CORS allow-lists (`api.py:274-277`) and two implementations of the same card.

**Target (one recommendation).**

```
Browser / phone ──> mia-client :3000  (the only origin a person opens; login for LAN)
                      ├─ UI: one shell, one "Desk" route that stays open all day
                      └─ BFF: /mia-backend/* (exists) + one SSE stream /mia-backend/orchestrator/api/stream
mia-orchestrator :8001   decisions · ideas · gates · inbox · monitor read model · scheduler   (API only, no HTML)
mia-tracker      :8002   lifecycle · personal trades · risk-day                               (API only)
mia-marketdata   :8004   the only Kite market-data client: quotes, history, chain, ticker, snapshots, rate budget
mia-athena       :8000   Kite login + account (positions/holdings) · news · portfolio         (API only)
aiad             :8766   advisory; reached from the shell as a panel, never required
ops              journald + ops.sqlite3 + nightly session bundle + watchdog (in WSL) + host watchdog (Windows)
```

The Desk has fixed regions that never reorder: system strip (Kite, data age, services, last decision, incidents) ·
Active trades · Approved-waiting · Approval queue · Alerts feed · one large chart. It is fed by the monitor read
model that T-229 already built (`GET /api/orchestrator/monitor`, with a version hash) and patches rows in place.

**Migration, in order (each step ships alone and is reversible):**
1. **One origin.** The launcher opens only `http://localhost:3000`. The Orchestrator dashboard is reachable only
   through `/orchestrator-ui` (the rewrite exists, `next.config.js:27`). CORS allow-lists on `:8001`/`:8002` are
   removed once nothing calls them cross-origin. *(S)*
2. **One status source.** `GET /api/system/status` on the Orchestrator (cheap, cached 5 s, no fan-out per request)
   = workers' heartbeats + Kite state + data ages + open incidents + watchdog age. Both UIs' pills and the watchdog
   read it. *(S, part of P0-4)*
3. **One stream.** Extend the existing SSE (`api.py:302-306`) to publish `monitor`, `inbox`, `status` and
   `decision` version changes; the client re-fetches only what changed. Polling stays as the fallback at 30 s. *(M)*
4. **Desk in the shell.** Build the Desk as native Next components on the monitor read model: Active trades →
   Approved-waiting → Queue → Alerts → chart (this is T-229 batch 3 plus T-233, done once instead of twice). The
   static dashboard is **frozen** from this point: bug fixes only. *(L)*
5. **Port what is left** of the static dashboard that the user still uses (replay view, operations tab, release
   panel) as shell routes; delete `orchestrator/dashboard/*` and its 12 routes file by file as each is replaced
   (T-072 becomes this). *(M)*
6. **Retire** `mia-insight` (:4173) and `mia-insight-reference` (:4174) after T-145 closes; the F&O page reads
   `:8004` through the BFF. AIAD's pages are linked from the shell and its status shown in the system strip; AIAD
   stays a separate process. *(S)*
7. Remove dead pages from the shell after the PMO's keep/cut list. *(S)*

**Delete list.** `mia-recorder.{service,timer}` + `replay_lab/tools/live_session_recorder.py` (after the inbox lag
query replaces it) · `client/lib/personal-trades.js` verdict block · `orchestrator/dashboard/*` (step 5) ·
`mia-insight`, `mia-insight-reference`, `mia/Project insight/`, `mia/insight-reference/` (step 6) · the write in
`GET /inbox` · `athena/app/app_factory_current.patch`, `logging_config_current.patch`, the stray `athena/app/ai/=2.0`
file · the pre-systemd log files `orchestrator/data/{athena,frontend,runtime}.std*.log` · `mia/scripts/app.sh`
commands duplicated by `marketmind.sh` · `telegram_bot` import from `orchestrator/inbox.py` · Athena decision-era
services once no page calls them.

### 4.10 Polling versus events
Tracker polls Orchestrator quotes every 2 s per tracked trade; the dashboard polls trade alarms every 2 s and quotes
every 5 s; AIAD polls the Orchestrator every 2 min around the clock; the ideas worker polls Kite history. Every one
of these produces an `http_request` telemetry row. With the single market-data service holding one Kite WebSocket
(ADR-6) and one SSE stream to the UI (step 3), the remaining polls are health checks.

---

## 5. Data integrity and correctness in the decision path

Path: scan → intraday pass (re-simulation) → `save_ideas` → inbox `PENDING_APPROVAL` → sweep/lapse → approve →
link / equity handoff → Tracker → events back to the inbox (ALERT_ONLY) → forward (off).

| # | Risk | Evidence | Sev |
|---|---|---|---|
| D1 | **State by re-simulation.** Each pass rebuilds every idea from bars and overwrites the idea row (`INSERT OR REPLACE`, `ideas/store.py:158`) while events are append-only. When a later pass sees different bars, the idea row and its event history disagree. This is the family of the premature-expiry defect: 35 `ACTIVATED` recorded after `IDEA_EXPIRED` on 5 Oct, and BREAKOUT / PULLBACK / INTRADAY_BREAKDOWN with targets and stops but **zero** `ACTIVATED` events (study findings 1–2). Voiding (`store.py:102-113`) repairs the symptom | P1 |
| D2 | **Bar time versus wall time.** `event.at` is the bar's time; the pass that discovers it may run minutes later (F17). The inbox stores both (`event_at`, `received_at`) but lapse rules, "time left" and the scoreboard must use the same one. An "entry now" that is 6 minutes old is not an entry signal | P1 |
| D3 | **Approval is not atomic and not fully recorded.** `approve` does check-lapse → gate evaluation → `decide` → equity handoff → link creation as separate transactions (`ideas/router.py:417-481`); a failed link "stands" with a log line that is discarded (§3.1). The record of the approval holds a note, not the risk verdict, backtest verdict, quote, config hash or the code commit the user decided on | P1 |
| D4 | **`decide` can overwrite a concurrent transition.** `SELECT` then `UPDATE … WHERE event_id=?` with no status predicate and no `BEGIN IMMEDIATE` (`inbox.py:235-250`), racing the 60 s sweeper and a second tab. In WAL mode this surfaces as an immediate "database is locked" (HTTP 500) rather than silent damage, but it is luck, not design. `_transition` does it correctly (`inbox.py:118-123`) | P1 |
| D5 | **Stale approvals are forwarded when the switch is turned on.** `pending_forward` selects every `APPROVED` live row whose forward status is NULL or `FORWARDING_DISABLED`, with no age limit (`inbox.py:253-258`), and `forward_approved` re-reads them every 3 s (`api.py:142-163`). The first time Telegram forwarding is enabled, every approval ever made is sent, 20 per 3 s | **P0 before Telegram is ever enabled**, P2 until then |
| D6 | **Decisions depend on the viewer** (F13): gaps and double cycles in `decisions`; any hit-rate over the table is conditioned on the tab being open | P0 |
| D7 | **In-memory forecast state.** `ForecastEngine` (`NO_SETUP → … → ENTRY_TRIGGERED`) is created in `create_app` (`api.py:99`) and never restored from `forecasts`; a restart mid-setup resets the state machine and can re-trigger or miss an entry | P1 |
| D8 | **Risk gate verdict is not reproducible.** Computed at read time from live quotes and the Tracker's day state; not stored (study finding 8). In `enforce` it is recomputed at approval, so the user can approve against a different verdict than the card showed | P1 |
| D9 | **The gate blocks everything, so the gate teaches nothing.** 244 `UNPROVEN_FAMILY` + 43 `VIX_UNAVAILABLE` holds in shadow; reward:risk 0.5–1.14 against a 1.5 minimum (T-217). Every approval in `enforce` would be an override; overrides become routine. This is a product decision (T-217, T-225 D1–D4) that must be taken before either gate is switched to enforce | P1 (decision) |
| D10 | **Idempotency is good where it was designed**: stable event ids, `INSERT OR IGNORE` for telemetry, conflict detection on inbox content (`inbox.py:156-160`), durable outboxes with per-event attempts in the Tracker (`trade_tracker/outbox.py`). Gap: `deliver_outbox` drops an event whose id conflicts after one warning (`api.py:134-136`) | P2 |
| D11 | **Index plan** is an approvable `PENDING_APPROVAL` item unless the backtest gate is in `enforce` (`ideas/service.py:303-319`): a "watch, not an entry" with Approve/Reject (T-234). The information-only status is tied to the wrong switch | P1 |
| D12 | **Local-date helpers** (`date.today()`, F8) and three definitions of "today's session" (`risk.py:156`, `trade_tracker/api.py:137`, `ideas/service.py:79-90`) | P2 |
| D13 | **Kite as source of truth for contracts** (R-068) is respected (contract facts worker, fail closed), but the instrument catalogue is cached per process; Orchestrator and insight_data can hold different dumps for the same day | P2 |

---

## 6. Security posture — open risks only

| # | Risk | Evidence | Sev |
|---|---|---|---|
| S1 | Phone access is plain HTTP: the session cookie and every page are readable on the Wi-Fi, and the phone can **approve** | `docs/OPERATIONS.md:281` | P1 — phone sessions read-only until TLS (self-signed) is in place |
| S2 | Lockout is global: 5 wrong passcodes from any device pause login for every device | `docs/OPERATIONS.md:274-275` | P2 |
| S3 | Every local process is trusted: `:8001`/`:8002` accept unauthenticated writes from loopback, including `inbox/events`, `approve`, `ban-list` and telemetry | `ideas/router.py:400-481`, `operations.py:127-141` | P2 (single-user PC); becomes P1 the day anything listens beyond loopback |
| S4 | Kite secret and daily token in a file inside the code tree, read by four services | §4.3, §4.4 | P1 |
| S5 | Kite secret exposure history: T-083 / T-147 in review, rotation T-113 blocked on them | board | P1 — rotate as soon as the next login verifies the fix |
| S6 | No machine-role guard: the dev machine can log in to Kite | §1.2 | P1 |
| S7 | Incident files are world-readable (`chmod 644`, `watchdog.sh:49`) and depend on a regex redactor | `watchdog.sh:24-26` | P2 |
| S8 | Operator not in group `mia` (T-228): post-market analysis needs root for every read | board | P2 — decide: add the operator to `mia`, read-only via setgid dirs |
| S9 | Cloud CLIs on the analysis machine receive evidence text; redaction is by key name | `market_observability/client.py:16` | P2 — keep `AIAD_ANALYSIS_PROVIDERS=local` on the live machine during the session |

No order-placing call exists anywhere in `mia/` or `aiad/` (grep for `place_order|modify_order|cancel_order|/orders/regular`
returns only prohibitions and tests); `app/api/orders/route.js` is a read-only GET proxy.

---

## 7. Decisions

Format: **ADR-n: decision** — reason — consequence. These are final for T-232 unless the user overrules.

**ADR-1: The Orchestrator owns its clock.** A supervised `decision_scheduler` task runs provider refresh → analysis →
decision every 30 s in market sessions (60 s pre-open, off otherwise), single-flight. `POST /refresh` becomes "run
now" and joins the running cycle. — Evidence must not depend on a browser. — The dashboard's 30 s timer only reads;
a gap in `decisions` now always means a fault and is recorded as one.

**ADR-2: Every long-running loop runs under one supervisor.** A small `supervise(name, coro, max_silence)` helper
catches every exception, logs it with traceback, restarts with back-off and records a heartbeat. `/health/live` is
constant and cheap; `/health/ready` is false when any heartbeat is older than its `max_silence`, when the database
is not writable, or when telemetry was dropped. The watchdog restarts on *ready*, not on "HTTP 200". Units get
`Restart=always`. — F12/F15/F17 are invisible today. — A stuck worker is healed in ≤ 3 minutes and leaves an
incident.

**ADR-3: journald is the lossless log; nothing is discarded at the source.** JSON lines with message and traceback
to stdout from every Python service; the Operations database is an index, in its own file, written in batches.
journald limits as in §3.3. — Today the message text is destroyed. — Post-market analysis can grep one stream; the
Orchestrator stops being the single point of failure for everyone's logs.

**ADR-4: One nightly session bundle is the permanent record, mirrored off the VM.** As §3.3; hot stores are pruned
only after a verified bundle. `session export`, the study and T-236 all read the bundle. — Three retention clocks
(3–30 days, 14 days, never) and no off-VM copy. — Bounded databases, complete history, a restore test becomes
possible.

**ADR-5: Runtime state and secrets leave the checkout.** `/var/lib/mia/{orchestrator,tracker,athena,replay,batch,ops}`
and `/var/lib/mia/secrets/kite.env` (600 `mia`), set through the existing environment variables by the installer;
a one-time migration moves the files with services stopped and leaves no copy in `/opt`. — `git` operations run
where the only copy of the record lives. — `/opt/marketmind` becomes disposable; "re-clone" is a safe repair.

**ADR-6: One Kite market-data client.** `mia-insight-data` is renamed `mia-marketdata` and becomes the only process
that calls Kite for quotes, history, instruments and chains, with one token bucket per Kite endpoint class, a
429 back-off, a shared instrument dump and — next — one WebSocket ticker that maintains 1-minute bars. The
Orchestrator, Tracker and batches call it over loopback. Athena keeps OAuth and account calls only and is the only
writer of the secret. — Four clients, four limiters, four notions of "expired". — Rate limits become one number;
the idea pass stops being a bulk download; Kite state changes are one event stream.

**ADR-7: One application = one origin, one shell, one read model.** The Next.js client is the only thing a person
opens; the Orchestrator and Tracker are APIs; the static dashboard is frozen now and deleted panel by panel
(§4.9). No new feature is built in two UIs from today. — R-081, and every UI defect of 5 Oct was fixed or will be
fixed twice. — T-229 batch 3, T-233, T-234 and T-236 are built once, in the shell.

**ADR-8: Three backend processes for the trading core, no more.** Orchestrator (decide), Tracker (watch), Market
data (observe). Athena stays as the account/news service. The Notifier stays deferred and, when built, is a
delivery adapter with no rules. AIAD stays separate and optional. No merge of Orchestrator and Tracker: the Tracker
must keep watching positions while the Orchestrator restarts. — The boundaries in `SERVICE_RESPONSIBILITIES.md`
are right; the code drifted from them. — That file is rewritten to match this review and becomes a release-gate
check (import-boundary test).

**ADR-9: An approval is one transaction that records what the user saw.** `BEGIN IMMEDIATE`; status predicate on
every transition; the row stores risk verdict, backtest verdict, quote and its age, config hash, code commit and
link id; the equity handoff is written to its outbox in the same transaction. Gate verdicts are stored when
computed for a pending item and refreshed on change, not recomputed per read. — D3, D4, D8. — The post-market
question "what did I approve, against what?" has an answer.

**ADR-10: Ideas keep state; passes are incremental.** An idea row is written once and then changed only by
appended events; the pass evaluates new closed bars against stored state instead of re-deriving the whole session.
Every event stores `bar_time` and `detected_at`; lapse and "time left" use `detected_at`, outcome measurement uses
`bar_time`. — D1, D2 and the RC5 class of defects. — Replay and live share the engine but live no longer rewrites
history.

**ADR-11: Config is versioned per session.** At session start (and on any change) the Orchestrator hashes every
config file, stores a `config_snapshot` row and stamps the hash on decisions, idea events, gate verdicts and
approvals; a mid-session change is an Operations event and a banner. — §4.8. — "Which rules produced this trade"
is answerable; T-187 promotions have a recorded before/after.

**ADR-12: Machine role is explicit.** `/etc/mia/mia.conf` gets `MIA_ROLE=live|dev`. On `dev`, Athena refuses the
Kite login unless forced with a visible warning, and the study/publish tasks are not installed; on `live`, updates
are refused 09:00–15:35 IST without `--force`. — R-075 is a policy today. — One accidental click on the laptop can
no longer end the live session.

**ADR-13: The user is told, not just recorded.** One system strip in the shell (from `/api/system/status`) with an
audible alarm in market hours for: Kite expired, worker not ready, data older than its budget, incident opened,
disk low, clock off. A Windows-side task checks every 2 minutes in market hours that WSL and `/health/ready`
answer, restarts the VM's target when they do not, and raises a Windows notification. Telegram stays off; operational
alerts are not trade alerts and never go through the approval inbox. — Incidents are files nobody reads. — "Self-
healing" includes the VM, and "told" means a sound.

**ADR-14: T-225 backtest gate — design accepted, enforce stays off.** Shadow for ≥ 20 labelled sessions; D2, D3,
D4 as recommended in the design; the gate cache is read once per pass, never per request. The `INDEX_PLAN`
information-only status is decoupled from the gate mode and switched on now (T-234). No gate is moved to enforce
while it would hold or block every idea (D9) — first T-217.

**ADR-15: T-229 monitoring design — accepted as the single read model.** `GET /monitor` is the contract for the
Desk; verdicts, ordering keys and "closing" grace are computed on the server only; both the frozen dashboard and the
shell consume it; the lapse sweep runs only in the supervised task.

**ADR-16: One SQLite access layer and numbered migrations.** One `connect()` in `market_contracts` (WAL,
`busy_timeout`, `foreign_keys`, `synchronous=NORMAL`), a long-lived connection per thread, `BEGIN IMMEDIATE` for
every read-modify-write, `PRAGMA user_version` migrations run once at start-up with a pre-migration backup. — Four
helpers, ad-hoc `ALTER TABLE`. — Lock behaviour is the same everywhere and testable.

---

## 8. Prioritised work list

Size: S ≤ 1 day · M 2–4 days · L ≥ 1 week. Nothing here changes a trading rule. Order inside a priority is the
build order. All P0 items are robustness (R-077) and precede UI work.

### P0 — before the next session that is used as evidence

| # | Work | Size | Acceptance |
|---|---|---|---|
| P0-1 | **Log messages are kept** (ADR-3, part 1): JSON stdout handler with message + traceback; `CentralHandler` also stores `message`; `extra=` fields are captured | S | A forced `_log.warning("x id=%s", 7)` in each service appears in `journalctl -u <unit>` with the text and in Operations with `message`; no credential-looking value in either (existing sanitiser test extended) |
| P0-2 | **journald limits enforced on install and update** (§3.3-2); quiet watchdog and intake | S | `journalctl --disk-usage` cap 4 G on both machines after `Update`; watchdog writes ≤ 1 line/min when healthy; `systemd-analyze cat-config systemd/journald.conf` shows the values |
| P0-3 | **Supervised workers + real readiness** (ADR-2): supervisor helper for all loops in Orchestrator, Tracker, insight_data; `/health/live`, `/health/ready`; Tracker status real; watchdog uses ready; `Restart=always` | M | Test: raising `sqlite3.OperationalError` inside each loop → loop is running again within its back-off and an ERROR event with traceback exists; killing a loop's heartbeat makes `/health/ready` 503 and the watchdog restarts the unit within 3 min with an incident |
| P0-4 | **Server-side decision scheduler** (ADR-1), single-flight | M | With no browser open for 30 minutes of a (replayed) session, `decisions` has a row every 30 s ± 5 s; two tabs produce no extra rows; `POST /refresh` during a cycle returns that cycle's decision |
| P0-5 | **Nightly session bundle + Windows mirror** (ADR-4), ordered after batches; Evening Study moved to after the bundle | M | For a session: bundle folder exists with a manifest whose checksums verify in both locations; `marketmind session verify <day>` exits 0; deleting the WSL copy and restoring from the mirror reproduces identical checksums; the study report is generated from the bundle and its scoreboard is labelled |
| P0-6 | **Stop deleting Operations events before they are bundled**; move them to `ops.sqlite3`, batch writes, aggregate successful requests | M | Decision DB receives no telemetry writes (WAL growth during a session attributable to decisions/ideas only); events older than 35 days are deleted only when the day's bundle is verified; p95 of `POST /api/operations/events` handling does not appear in decision-cycle latency |
| P0-7 | **Forward guard** (D5): never forward an approval older than a configured age or from a previous session; turning forwarding on forwards nothing retroactively | S | Test: 50 old `APPROVED` rows + switch on → 0 posts; rows marked `NOT_FORWARDED (stale)`. Telegram stays off |

### P1 — this sprint, robustness first

| # | Work | Size | Acceptance |
|---|---|---|---|
| P1-1 | **State and secrets out of the checkout** (ADR-5) with a migration script and rollback | M | `git -C /opt/marketmind status --ignored` lists no database, token or data file; services run from `/var/lib/mia`; `rm -rf /opt/marketmind && re-clone && install` loses no record (rehearsed on dev) |
| P1-2 | **System status + user alarm + host watchdog** (ADR-13) | M | Expiring the Kite token on dev in a simulated session produces a sound and a banner within 60 s; stopping the WSL VM during market hours brings services back within 5 min without a click and leaves an incident |
| P1-3 | **Kite state and data-gap events**: every transition (valid → expired → valid, which host logged in), every missed snapshot minute and every skipped pass is an Operations event and a row in the bundle's platform timeline | S | Study report section "Kite / data" lists the transitions and gaps with times instead of "none" |
| P1-4 | **Approval transaction and record** (ADR-9), `BEGIN IMMEDIATE`, stored gate verdicts | M | Concurrency test: sweeper + two approvers on one item → exactly one terminal state, no 500; the approved row carries verdicts, quote age, config hash, commit |
| P1-5 | **Machine role guard** (ADR-12) | S | On a `dev` install the Kite login button warns and refuses by default; `Update` refuses 09:00–15:35 on `live` |
| P1-6 | **Per-symbol isolation and 429 back-off in the ideas pass**; pass duration, symbols failed and last-pass age exported to status | S | One symbol returning 429/500 does not stop the pass; the pass records `failed_symbols`; `/health/ready` is false when the last pass is older than 2 intervals in a live session |
| P1-7 | **Single Kite market-data client, phase 1** (ADR-6): Orchestrator, Tracker quotes and batch tools call `:8004`; one token bucket; one instrument dump | L | `grep -rn "api.kite.trade"` hits only `insight_data/` and Athena's auth/account modules; total Kite requests/min during a pass is below the configured budget (measured in Operations) |
| P1-8 | **Config snapshot per session** (ADR-11) | S | Editing `risk.yaml` mid-session creates an event and a banner; decisions before/after carry different hashes; the bundle contains the files |
| P1-9 | **Batch post-conditions**: each job declares its expected output (files newer than start, row counts > 0); SUCCESS without output is FAILED; job stdout/stderr saved to `…/batch/<job>/<session>.log`; `recovery_sessions` 20 | S | Reproducing the 5 Oct `replay_universe` case yields FAILED with reason "0 files written" and an incident |
| P1-10 | **Athena error-rate alert and the 209 validation errors**: 5xx rate per service in status; fix the response model | S | No `ResponseValidationError` in a session journal; a forced 5xx burst raises a warning within 2 min |
| P1-11 | **Index plan is information-only now** (ADR-14, T-234), independent of gate mode | S | The 09:30 plan row has status `INFO_ONLY`, no approve/reject in either UI |
| P1-12 | **Incremental idea state** (ADR-10) with `bar_time` + `detected_at` | L | On a replayed 5 Oct session: 0 voided expiries, every outcome event has a prior `ACTIVATED` for families that require entry, idea rows are never rewritten after creation (trigger test) |
| P1-13 | **One origin + frozen static dashboard** (ADR-7 steps 1–2) | S | Launcher opens one tab; `:8001/dashboard` reachable only via `/orchestrator-ui`; board rule recorded: no feature work in `orchestrator/dashboard/` |
| P1-14 | **Forecast state rehydration or explicit reset marker** (D7) | S | Restart mid-setup: state restored from the last `forecasts` row of the session, or a `FORECAST_RESET_BY_RESTART` event and NO_TRADE until re-established |
| P1-15 | **Rotate the Kite secret** (T-113) after the verified login; phone sessions read-only until TLS (S1) | S | New secret in place; approve/reject return 403 for gateway sessions |
| P1-16 | **Disk check that measures the real disk** (F7): Windows free space of the VHDX drive via the host watchdog; DB sizes and growth/day in status | S | Status shows host free GB and per-store size; warning at < 20 GB, incident at < 10 GB |

### P2 — next sprint

| # | Work | Size | Acceptance |
|---|---|---|---|
| P2-1 | Desk in the shell (ADR-7 steps 3–4): SSE stream, Active trades, queue, alerts, large chart (absorbs T-229 batch 3, T-233, T-236) | L | The user completes a session without opening `/orchestrator-ui`; layout regions never reorder (Playwright position test) |
| P2-2 | Delete list of §4.9 executed step by step (T-072 re-scoped) | M | Units, files and routes gone; release gate green; `verify` green |
| P2-3 | One SQLite layer + numbered migrations (ADR-16) | M | One `connect()`; `user_version` > 0 in every DB; migration test from a copy of the current live DB |
| P2-4 | Hot-store pruning after verified bundles; weekly `VACUUM` | S | Orchestrator DB stays under 1 GB with 35 hot days |
| P2-5 | Market-data phase 2: Kite WebSocket ticker → 1-minute bars; ideas pass reads bars locally | L | Idea detection latency (`detected_at − bar_time`) p95 < 90 s over a session |
| P2-6 | Clock check (F8) and one `session_date()` helper | S | Status shows offset vs Kite `Date` header; warning > 2 s; no `date.today()` in services (lint) |
| P2-7 | Watchdog covers `mia-lan-gateway`, timers' last-run age and its own age (read by the host watchdog) | S | Stopping any timer raises an incident within its period + 5 min |
| P2-8 | `SERVICE_RESPONSIBILITIES.md` rewritten to this review + import-boundary test in the release gate | S | Test fails on `orchestrator` importing `telegram_bot` or `athena` |
| P2-9 | AIAD crash loops diagnosed (13 + 19 failures on 5 Oct); intake cadence by session window | M | Zero unplanned AIAD restarts in a session |
| P2-10 | TLS for phone access (self-signed, pinned on the phone), per-device lockout | M | Phone approves over HTTPS; a wrong passcode on one device does not lock another |
| P2-11 | Operator read access decision (T-228): operator in group `mia`, setgid directories | S | Study commands run without root |

### P3 — later
Retire Athena's decision-era services after the PMO page cut · verify-report rotation · Notifier formatter in
`market_contracts` · restore drill from the Windows mirror once a month as a timer with a report.

---

## 9. What must not be done

- Do not move either gate to `enforce` to "make the system safer" while it holds or blocks every idea; that trains
  routine overrides.
- Do not add a third UI surface, a second log sink or a fifth Kite client to work around any item above.
- Do not enable Telegram forwarding before P0-7, P1-4 and P1-12 are done and verified on a replayed session.
- Do not tune thresholds from the 5 Oct session: its decision record depends on tab state (D6), its idea events
  include 35 voided expiries (D1) and its scoreboard is unlabelled.
