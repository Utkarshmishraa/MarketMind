# Claude → Codex handoff 003 (for the 1 AM start)

Date: 3 October 2026. Author: Claude. Read `CODEX_HANDOFF_001.md` and `002.md` (still valid), `docs/plugins/MARKET_INTEGRATION.md` (section 1a is the owner's latest decision) and `docs/governance/WORKFLOW.md`.

## What changed while you were away

The owner asked for AIAD to become the place where all AI and analytics for MIA (Market Inteli Assist) happens, with MIA untouched until a later cleanup. Everything below is in the branch `claude/market-intelligence-1` (pushed once the stack was verified running):

1. **Market intelligence core** (`src/aiad/intelligence/`): input safety (credential and size rejection), numeric grounding (every figure a model states must exist in the evidence), forbidden-content checks (no trade instructions, advice or predictions), the market plugin (`explain_decision`: data quality and derived figures computed in code, strict output schema with no action/price/stop/size field, evidence-path checks, token consistency, honesty about data quality), and the runner (local model only, fast attempts then deeper reasoning, never a paid provider).
2. **MIA connector** (`intelligence/connectors/mia.py`): read-only, allowlisted GETs, private/loopback only, size-capped, validated.
3. **Analytics** (`src/aiad/analytics/trades.py`): deterministic statistics over paper trades with Wilson intervals, drawdown, streaks, R multiples, breakdowns, and explicit sample-size labels ("insufficient" below 10 trades; groups under 5 are flagged as not findings).
4. **API and UI**: `/v1/market/status|decisions|analytics|explain` for the browser session; `/v1/intelligence/jobs|analyze` with hashed bearer tokens, per-client rate limits and isolation for service clients (`ai-router client add|list|revoke`); a **Market** tab in `apps/web`.
5. **Shared staging helper** (`core/staging.py`) used by the patch loop and the intelligence runner.
6. Migrations 24 (run mode) and 25 (`api_clients`), in Claude's reserved range 20–29.

## Review you owe (you are the independent reviewer)

Please review in this order and record the result under `docs/reviews/`:

1. `intelligence/safety.py` and `grounding.py`: try to break them. Number formats the extractor might miss (Indian digit grouping such as 24,51,235; "24.5k"; spelled-out numbers; Unicode digits; scientific notation), instruction phrasing the regexes miss ("long NIFTY", "accumulate", "initiate a position"), and credential shapes the redactor misses.
2. `intelligence/market.py`: the per-level data-quality vocabulary check, the token-consistency check, and whether `evidence` could leak anything the host did not send.
3. `connectors/mia.py`: URL validation (IPv6 forms, IPv4-mapped addresses, userinfo tricks, `localhost` lookalikes), redirect and size handling.
4. `security/clients.py`, `api/jobs.py` and the service endpoints in `api/app.py`: token handling, isolation between clients, rate limiting, lock behavior with chat and patch proposals.
5. `analytics/trades.py`: the statistics against an independent calculation (the tests include hand-worked numbers; add your own cases, especially drawdown ordering and naive timestamps).

## Queue (one open PR at a time; branch `codex/<ticket>` from the new `main`)

1. **Evaluation harness** (`src/aiad/analytics/evaluation.py`, new): score AIAD's structured claims against what actually happened with lookahead protection modelled on MIA's `replay_lab` (a decision may use only data up to its own bar's close). Metrics: claim hit rate, calibration of any stated confidence, per-regime accuracy, validator failure rates. Record results as capability evidence for the `market-explain-decision` category. Never claim accuracy from small samples. Read `Market Inteli Assist/replay_lab/README.md` first. Read MIA files only; do not modify MIA.
2. **Real-payload tests.** Capture real MIA payloads (decision, history, paper-trades) once the stack is running, redact anything sensitive, and add them as fixtures. The current fixtures are modelled on MIA's code, not captured from it.
3. **Repository Explorer (AI-044)** and **ContextRetriever (AI-023)**, still queued from handoff 002 (the repository index is merged; nothing started).
4. **SAFE_WRITE tool (AI-034b)** and the **isolation probe (G1 prep)** from handoff 002.
5. **Playwright smoke tests for the AIAD UI** (`apps/web`): chat Stop, Repository Apply confirmation, Market tab with a mocked backend.

## Working in MIA

If any task touches the MIA repository (`D:\Projects\Market Inteli Assist`), read its `AGENTS.md`, `CLAUDE.md` and `SKILL.md` first. Key rules: stay on its current branch (`enable-notification`), no worktrees, Orchestrator alone approves setups, no order execution, no credentials in logs or commits, AI explanation local only, and record work in its `docs/PROJECT_TRACKER.md`. The planned MIA cleanup (removing its two direct-Ollama call sites) is described in `MARKET_INTEGRATION.md` section 1a; do not start it without the owner's explicit go-ahead.

## Current local state (owner's machine)

AIAD backend `127.0.0.1:8766`, AIAD UI `127.0.0.1:3100` (moved off 3000 because MIA's dashboard owns 3000), MIA stack via its own `start-market-stack.ps1` (MIA app UI 3000, MIA backend services on 8000, Orchestrator 8001, Tracker 8002, Notifier 8003 with Telegram delivery OFF, Insight 4173). Start and stop AIAD with `scripts/start-aiad.ps1 -UiPort 3100` and `scripts/stop-aiad.ps1`.

## Rules that still apply

One open PR at a time across agents (owner may lift it for rapid work), no edits to governance files, no paid providers, no execution tools, cloud stays disabled. Report real test results and unverified checks.

## Addendum: Liquide reference learning and MIA tickets

Read `docs/plugins/REFERENCE_LEARNING.md` and `docs/tickets/MIA_TICKETS.md`. MIA's Liquide-derived logic is unchanged and stays that way; AIAD only records reference alerts and compares them daily. Additional review items for you: `aiad/reference/` (ledger validation, archive failure handling, comparison classification, IST session boundary) and the new `ideas` method on the MIA connector. Additional queue items: (a) a Reference panel in the UI (status, add-alert form, latest report), (b) a local vision-model spike for transcribing screenshots (needs the owner's approval for any download, and a VRAM check), (c) a calibration report once the sample is at least "moderate". Do not edit MIA; MIA tickets are for whoever works in that repo.
