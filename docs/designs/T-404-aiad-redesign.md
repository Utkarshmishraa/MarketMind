# T-404: AIAD web app redesign (aiad/apps/web, :3100)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/aiad/` (`Main`, `Phone`, `States`, `Teaching`). Uses the T-393 design system (dark by
default, light complete). DEMO data.

## 0. Summary

1. **Every answer names who answered and where.** The answer carries "Answered by qwen3:14b · LOCAL" or "claude-cli ·
   CLOUD (opted in on this PC)", plus the attempt path ("qwen3:14b (timed out) → claude-cli"). Today only the
   Requests table shows it. Market says "Explain with local AI" even when a cloud CLI answers, and its model badge
   shows the first attempt, not the model that answered.
2. **Grouped navigation instead of seven flat tabs:**
   - Ask: Chat (local), Knowledge search.
   - Market (from MIA): Explain a decision, Ask about the desk, Trade analytics.
   - Work: Repository proposals.
   - Operations: Requests, Run history, Models and routing, Storage and retention.
3. **Honest labels:**
   - "validated" becomes "format checks passed (schema, citations present): not a factual verification".
   - "TRUSTED FOR CATEGORY" becomes "evidence level: N validated runs in category X".
   - The win rate in trade analytics appears only beside its n and break-even (R-087).
   - Market answers end with "nothing here is a recommendation".
4. **The same design system as MarketMind:** tokens, IBM Plex, dark default, the status words. Today AIAD has its own
   light-first `globals.css`.
5. **This PC only, and honest about it.** The phone and the home Wi-Fi get an explanatory page, not a dead link.
   Status polls pause while the tab is hidden; today they run every 10 s regardless.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | Provider label missing or wrong outside Requests; "local AI" wording even when the cloud CLI answers | inventory 8 Oct (`runner.py:332-340`, Market tab copy) |
| P2 | Certainty-sounding badges: "validated", "checked", "TRUSTED FOR CATEGORY", "LIVE FRESH" | inventory |
| P3 | Win rate and profit factor tiles in Market analytics | inventory; R-087 |
| P4 | A separate visual system (light default, its own tokens) | `aiad/apps/web/app/globals.css` |
| P5 | Status and trust polled every 10 s, also while hidden | inventory |
| P6 | Not reachable from a phone; MIA's `/chat` dead-ends there | `17-ui-audit-athena.md:18` |
| P7 | README says "Three tabs" and port 3000 (stale) | inventory |

## 2. Layout

```
┌ strip: AIAD · "local first · explains evidence, never decides" · Ollama model + VRAM · cloud CLIs off/opted in ┐
├ Sections ──────────────────┬ Content ───────────────────────────────────────────────────────────────────────────┤
│ ASK                        │ Chat: messages, each answer "Answered by <model> · LOCAL/CLOUD · tok/s · s"       │
│  Chat (local)              │ Explain a decision: MIA decision card → Explain → answer with provider + attempts │
│  Knowledge search          │   + "format checks passed: not a factual verification" + missing information     │
│ MARKET (FROM MIA)          │ Requests: time · client · capability · Answered by · seconds · attempts · status  │
│  Explain · Ask · Analytics │ Models and routing: model · where · state · evidence level                         │
│ WORK  Repository proposals │                                                                                    │
│ OPERATIONS  Requests …     │                                                                                    │
└────────────────────────────┴────────────────────────────────────────────────────────────────────────────────────┘
```

Phone: "AIAD runs on the desk PC only" page.

## 3. Data and performance

Status and trust are polled every 10 s but **paused while hidden**. Requests every 15 s and the market desk every
60 s are also paused while hidden. Answers stream as today. The proxy allowlist and loopback-only binding are kept.

## 4. States

Backend down (the start command is shown; MIA is unaffected, R-069), no model loaded, VRAM admission refused (with
numbers), cloud escalation (labelled), phone this-PC-only. See `States.dc.html`.

## 5. Teaching

"why?" on the provider label explains local-first routing, the opt-in (`AIAD_ANALYSIS_PROVIDERS`) and that only
evidence is sent, never credentials. The glossary covers local vs cloud, evidence level, format checks vs
verification, and retrieval relevance vs factual confidence.

## 6. Honest wording

| Today | Instead |
|---|---|
| "Explain with local AI", "The local model is analyzing…" (also when the cloud answers) | "Explain this decision", with "Answered by <model> · LOCAL / CLOUD" on the result |
| model badge = first attempt | the answering model + the attempt path |
| "validated", "checked" | "format checks passed: not a factual verification" |
| "TRUSTED FOR CATEGORY" | "evidence level: N validated runs" |
| Win rate / Profit factor tiles | expectancy with interval and n; win rate beside break-even; link to Personal trades → Performance |

## 7. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Header (title, tagline, MIA and All systems links, Ollama/model/VRAM badges) | strip |
| Tabs Chat, Repository, Market, Knowledge, Requests, History, Overview | grouped sections (Overview splits into Models and routing, Storage and retention) |
| Chat (model select, route badge, New chat, suggestions, messages, Send/Stop) | Chat (local), provider label per answer |
| Repository (project, task, Propose, diff, Copy, Apply with confirm) | Repository proposals (Apply keeps its confirm) |
| Market: Trade desk, MIA card with Explain, Trade analytics | Ask about the desk, Explain a decision, Trade analytics |
| Knowledge (metrics, caveat, search, results with citations) | Knowledge search |
| Requests (filters, table, detail) | Requests (Answered by column kept and made primary) |
| History (filters, outcome badges, table) | Run history |
| Overview: hardware, local models, admission, storage and retention, routing explorer, evidence and trust, applications | Models and routing; Storage and retention |
| Footer ("this page only displays what the backend decides…") | footer |

## 8. Trader's checklist

AI never approves, sizes or executes. Every answer names its model and location. Explanations cite MIA evidence with
its age (for example "Insight 4 min, stale"). No certainty wording. Market-hours moments do not apply: AIAD is advisory,
and MIA works without it.

## 9. Open questions (5)

1. Should AIAD adopt the MarketMind token file now, or keep its own until a later release?
2. Should the cloud escalation ask before sending (privacy mode ASK_BEFORE_CLOUD by default)?
3. Should "Explain a decision" be reachable from the desk case file (this PC only)?
4. Keep Repository proposals in AIAD, or move them out of the trading tool entirely?
5. Should trade analytics be removed from AIAD (it duplicates Personal trades → Performance)?

## 10. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-404.1 | Provider label on every answer + attempt path | `aiad/apps/web/app/*` market and chat components | the label matches `runner.py` location | vitest/tsc |
| T-404.2 | Honest badges (format checks, evidence level) | web components | grep finds no "validated"/"TRUSTED" badge text | tsc + grep |
| T-404.3 | Grouped navigation with URL state | `app/page.tsx` | deep links per section | tsc |
| T-404.4 | Design-system tokens, dark default | `app/globals.css` | contrast 4.5:1 in both themes | axe |
| T-404.5 | Hidden-tab pause on all polls *Codex* | web hooks | zero polls while hidden | vitest |
| T-404.6 | Analytics wording per R-087 | market analytics component | no win rate without n and break-even | tsc + grep |
| T-404.7 | README update *Codex* | `aiad/apps/web/README.md` | sections and port 3100 | review |
