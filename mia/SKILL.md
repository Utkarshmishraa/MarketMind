# MIA Shared Skills

> **All agents (Claude Code, Codex, Copilot) must read and apply these skills.**
> Reference this file from every coding session before making changes.

---

## SKILL: peer-code-review

**Trigger**: Before marking any task as DONE or IN REVIEW; after another agent's changes.

### Purpose
Cross-agent review to catch boundary violations, safety issues and broken tests before any change is considered complete.

### Steps
1. Read `SERVICE_RESPONSIBILITIES.md` for the boundary matrix.
2. Read `docs/PROJECT_TRACKER.md` for task ownership and current state.
3. Check the diff (or changed files) against the checklist below.
4. Report result as **APPROVED**, **APPROVED WITH NOTES**, or **BLOCKED — REASON**.

### Safety checklist (block on any failure)
- No `place_order`, `modify_order`, `cancel_order` calls anywhere in changed files
- No hardcoded credentials, API keys, or tokens
- Live data does not flow into demo/mock/replay paths
- Orchestrator does not import Athena Python packages directly
- Dashboard JS does not call broker APIs
- Telegram/Notifier bot does not make trading decisions

### Service boundary checklist (flag violations)
| Service | Allowed to… | NOT allowed to… |
|---------|-------------|-----------------|
| Athena API (:8000) | Own Kite session, market feed, portfolio | Make candle decisions for Orchestrator, expose tokens to browser |
| Orchestrator (:8001) | Pipeline, regime, forecast, risk, decisions, approval inbox | Place orders, call Athena DB directly, import Athena packages |
| Project Insight (:4173) + Insight data (:8004) | Serve Kite-built market data read-only (T-143) | Place orders, take credentials, count as independent of Kite |
| Insight original (:4174) | Serve the frozen reference UI for comparison | Be developed |
| Trade Tracker (:8002) | Receive decision tokens, record lifecycle | Trade, approve signals |
| Notifier (:8003) | Deliver Telegram events | Approve signals, hold credentials in logs |
| Dashboard JS | Poll Orchestrator API, display data | Call broker APIs, store sensitive data in localStorage |

### Logging rule
All operational logs route through `market_observability.client`. No new per-service file loggers.

### SQLite rule
All SQLite connections must use WAL mode + `busy_timeout=30000` (use `wealth_db.connect_db()` or `orchestrator.storage.Repository.connect()`).

---

## SKILL: mia-context-load

**Trigger**: Start of every session that touches more than one service.

### Files to read before editing
1. `AGENTS.md` — checkout policy, ownership, collaboration rules
2. `SERVICE_RESPONSIBILITIES.md` — canonical boundary matrix
3. `docs/PROJECT_TRACKER.md` — live task state and requirements register
4. `docs/COLLABORATION.md` — hand-off protocol between Claude and Codex

### Port map (never change without explicit user instruction)
```
Athena API     :8000   (Claude owns)
Orchestrator   :8001   (Claude owns)
Trade Tracker  :8002   (Claude owns)
Notifier       :8003   (Claude owns, deferred)
Athena Client  :3000   (Codex owns)
Project Insight :4173  (Kite data via :8004, T-143)
Insight data    :8004  (Claude owns, read-only Kite market data)
Insight orig.   :4174  (frozen reference for comparison)
```

### Ownership lanes
| Claude (Claude Code) | Codex |
|---------------------|-------|
| Architecture & contracts | Athena UI refinements |
| Orchestrator / risk / approval pipeline | Dashboard heatmap & market data |
| AI / RAG / chat | News, portfolio, settings |
| Replay / backtesting | Batch jobs |
| Insight API integration | Launcher operations |
| Trade Tracker | Daily reports & diagnostics |

---

## SKILL: safe-edit-preflight

**Trigger**: Before every code change.

### Steps
1. Run `git branch --show-current` — must be `enable-notification`
2. Run `git status` — if there are changes from another agent, stop and report
3. Confirm target files are in your ownership lane (see above)
4. Grep changed files for `place_order|modify_order|cancel_order` — must be zero hits
5. Record task as IN PROGRESS in `docs/PROJECT_TRACKER.md` before first edit
6. Run affected tests after editing; report any failure honestly

---

## SKILL: screenshot-intake

**Trigger**: When user shares trade screenshots (during or after market hours).

### Steps
1. Save the screenshot to `evidence/daily_trades/YYYY-MM-DD/` with a descriptive filename
2. Compute SHA-256 of the file and append to `evidence/README.md` index
3. Extract structured trade details: symbol, type (entry/exit), price, target, stop, return %, timestamp
4. Append the structured record to `evidence/daily_trades/YYYY-MM-DD/index.json`
5. Tag the record with `capture_uncertainty: true` if time or price is ambiguous
6. Never use screenshots as the sole evidence for a trading rule — they are comparison data, not verified executions

### Format for index.json entry
```json
{
  "file": "screenshot_filename.png",
  "sha256_prefix": "abcd1234",
  "symbol": "NIFTY",
  "type": "EXIT",
  "event": "TARGET_HIT",
  "entry_price": 24500,
  "target": 24700,
  "stop": 24400,
  "return_pct": 0.82,
  "timestamp_ist": "2026-10-03T10:15:00+05:30",
  "capture_uncertainty": false,
  "notes": ""
}
```

---

## SKILL: task-update

**Trigger**: After completing any task, or when task state changes.

### Steps
1. Open `docs/PROJECT_TRACKER.md`
2. Find your task by ID (T-NNN or RV-NNN)
3. Update status: TODO → IN PROGRESS → IN REVIEW → DONE
4. Add a one-line completion note with date
5. If you discovered a new requirement, add it to the Requirements Register (R-NNN) before closing the task
6. If you found a bug or inconsistency in another agent's work, open a review flag (F-NNN) — do not silently fix it

---

*This file is the canonical skill reference. `.claude/agents/` contains Claude Code–native versions of these same skills for slash-command invocation.*
