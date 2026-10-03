# Test committee — full-application test day (Sunday 4 Oct 2026, before the live session Mon 5 Oct)

Ten agents each own one area end to end; an orchestrator agent consolidates. Every agent works against the
running WSL install (`http://127.0.0.1:3000`, `:3100`) and the checkouts in this repository.

## Ground rules (every agent)

- **No broker writes, ever**: no `place_order`/`modify_order`/`cancel_order`, no Kite login changes, no
  approval of live trades, Telegram forwarding stays off, trading mode stays SHADOW.
- Read-only on code and data unless the charter says otherwise; only agent 1 injects faults.
- Never print or copy secrets. Never delete data. Fixture data must be labelled SIMULATED.
- Evidence: write `evidence/testing/2026-10-04/<NN>-<area>.md` with a table
  `| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |`, then a findings list with
  severity (P0 blocks Monday · P1 fix this week · P2 later), reproduction steps and the suspected file.
- Report facts, not intentions: a check that could not run is BLOCKED with the reason, never PASS.

## The ten areas

| # | Area | Owns | Core checks |
|---|---|---|---|
| 1 | **Platform & self-healing** | install, systemd, watchdog, launcher | `marketmind health`; reboot WSL (`wsl --shutdown`) → stack returns; drill in RUNBOOK (kill/stop/freeze) → restart + incident + AI analysis; restart budget stops flapping; launcher on a clean clone |
| 2 | **Market data & broker session** | Kite quotes, Insight feed | Kite status valid/expired path; quote freshness + STALE markers (header pill, tiles, index strip, Orchestrator price •); Insight `NSE_LIVE` vs DELAYED off-market; no fabricated timestamps |
| 3 | **Decision pipeline & risk gates** | Orchestrator engine | SHADOW mode; release gates block ALERT; provider-agreement/conflict → NO_TRADE; ban list blocks banned symbols; bought CE/PE only; zero order paths (grep) |
| 4 | **Ideas, staged alerts & approval inbox** | `orchestrator/ideas`, inbox | intraday + staged passes produce WATCH/TRIGGER/exit lifecycle; F&O vs Stocks separation; approve/reject recorded only; forwarding OFF; replay/test mode labelled and never forwarded |
| 5 | **Trade Tracker** | `trade_tracker` | option + equity lifecycle transitions (target/stop/time), stale-quote guard, outbox delivery, restart persistence |
| 6 | **Dashboard UI** | `athena/app/client` dashboard | Playwright fixture specs (desktop + mobile) 12/12; live: heatmap all members no pagination, top-10 movers, header stats + hover, trades dialog, stale markers; screenshots |
| 7 | **Other MIA pages & Orchestrator UI** | news, chart, replay, research lab, portfolio, settings, batches, development, Orchestrator dashboard | every route renders on 127.0.0.1 with no page errors; compact headers/icons; Orchestrator top bar, monitor lanes, replay chart; AI/Data tabs gone, AIAD link works |
| 8 | **AIAD** | `aiad` | `pytest`, `python scripts/check_workflow.py --base origin/develop`; chat with local model; Market tab via MIA connector; reference ledger; AI incident-analysis path (`scripts/ai-diagnose.sh` on a sample report) |
| 9 | **Replay, backtest & Liquide benchmark** | `replay_lab`, backtests, AIAD reference ledger | replay of 29 Sep–1 Oct sessions reproduces recorded events; compare with Liquide screenshots (timing lag, symbol overlap, target/stop outcomes); see `LIQUIDE_PLAN.md` |
| 10 | **Security & data integrity** | whole system | secrets scan (tracked + history), CORS/CSRF on mutating routes, SSRF in research ingest, loopback-only bindings, file modes (`.env.local` 600), SQLite integrity (`PRAGMA integrity_check`) + backup copy, redaction in logs/incidents |

## Orchestration (agent 11 — consolidation)

1. Wait for all ten evidence files; reject any PASS without evidence.
2. Merge findings into one table sorted by severity; de-duplicate across areas; name an owner per finding
   (MIA tracker `docs/PROJECT_TRACKER.md` T-ids, AIAD tickets).
3. Produce `evidence/testing/2026-10-04/00-SUMMARY.md` with **GO / GO-WITH-CONDITIONS / NO-GO** for Monday,
   the conditions, and the pre-open checklist (Kite login, `marketmind health`, SHADOW, forwarding off).

## How to launch the committee (Claude Code, from the MarketMind folder)

> "Run the test committee in docs/TESTING_COMMITTEE.md: start ten agents in parallel, one per area, each
> with its charter and the ground rules; when all report, run the consolidation step."

Automated suites the agents use:

```bash
# inside WSL
marketmind health
cd /mnt/<drive>/.../MarketMind/mia && /opt/mia/.venv/bin/python -m pytest orchestrator/tests -q
cd athena/app/ai && /opt/mia/.venv/bin/python -m pytest tests -q          # 5 known failures: F-020, F-026, F-027
cd ../client && UI_QA_BASE_URL=http://127.0.0.1:3000 npx playwright test -c playwright.verification.config.ts
```
