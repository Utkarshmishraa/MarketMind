# App pages and AI system review, 30 Oct 2026

Analysis only. No code, board or config was changed. The live stack was resting, so this review comes from the code,
configs, tests, the board, earlier reviews and the last perf probe (`local-data/perf-probe/latest.json`, 30 Oct 12:39 UTC
= 18:09 IST, live app). Where a figure was measured, the source is named. Where something is my inference, it says so.

Owner request (30 Oct): Desk, Charts, Trades and Dashboard are in good shape. Find the other screens that need a revamp
and more structure, make the AI faster and more reliable, and bring back a chat where the trader can ask about a share
or the market, answered from news and everything else the system gathers.

---

## 1. Page inventory

### 1.1 The real list (`mia/web/app/*/page.jsx`, `mia/web/lib/front-door-routes.json`)

| Route | What it is | Menu place (`components/shell/nav.js`) |
|---|---|---|
| `/` | redirect to `/dashboard` (`app/page.jsx`) | n/a |
| `/dashboard` | Dashboard (out of scope: owner says it is in good shape) | Dashboard |
| `/orchestrator` | Desk (out of scope) | Desk |
| `/personal-trades` | Trades (out of scope) | Trades › Today, History |
| `/portfolio` | Holdings | Trades › Holdings |
| `/market-insight` | Options (NIFTY, BANKNIFTY tabs) | Options |
| `/chart` | Charts (out of scope) | Charts |
| `/news` | News: India, World (`?tab=world`), Knowledge (`?tab=knowledge`) | News |
| `/backtesting` | Backtest: Idea families, Tuning (`?tab=alert-review`), Test a day (`?tab=test-day`), Run a test (`?tab=run`) | Backtest |
| `/paper-ledger` | Backtest › Paper; `?view=day-review` is the Day review | Backtest › Paper |
| `/system` | System: Health, Checks, Kite, Jobs, Storage, AI (`?tab=ai`), plus a hidden Accounts view (`?view=accounts`) | System |
| `/development` | Dev board (this PC only) | System › Dev board |
| `/kite-callback` | Kite login return page (utility) | none |
| `/ui-fixture` | component check page for tests, fixture data only, not linked | none |

Redirects (not pages): `/insight` → `/market-insight` (`app/insight/page.jsx`); `/ai` → `/system?tab=ai`;
`/ai/news` → `/news`; **`/chat` → `/news?tab=knowledge`** (T-1225); `/settings`, `/session`, `/batches`, `/audit`,
`/ledger-maintenance` → `/system`; `/fno`, `/signals`, `/analysis` → `/dashboard`; `/holdings` → `/portfolio`.

Note: AIAD's README says "every AI screen is a page of the MIA web app under `/ai`", but `/ai` today is only a
redirect to System › AI. There is no `/ai/*` page at all.

### 1.2 Speed of each page (last perf probe, live app, 30 Oct 18:09 IST)

| Page | First content | Settled (budget 3 000 ms) | Reads over 400 ms |
|---|---|---|---|
| /backtesting | 3 697 ms | **3 676 ms (over)** | `families` 3 559 ms |
| /system | 925 ms | 1 465 ms | `data-collection` 640 ms |
| /portfolio | 344 ms | 1 402 ms | none |
| /news | 344 ms | 1 220 ms | none (the news read was 700-900 ms on 29-30 Oct, T-2299 / T-2388, fix merged a1da3f0a3) |
| /market-insight | 222 ms | 258 ms | none (was 5.1-5.5 s on 26-27 Oct, T-2020 still TODO) |
| /dashboard (reference) | 663 ms | 1 426 ms | `today` 868 ms |

Earlier: Backtest 7.9 s, Dev board 6.1 s, System 5.3 s on 25 Oct (T-1928, P1 TODO). Paper ledger read 505-908 ms
(T-2171 TODO). The Development page and Paper ledger are not in the probe list.

### 1.3 Review of each page other than Desk, Charts, Trades and Dashboard

Rating: 5 = ready, 4 = small polish, 3 = works but needs restructuring, 2 = needs a revamp, 1 = broken or misleading.

#### Options (`/market-insight`) — 3 / 5
- **Job for a trader:** "Where is the option money sitting on NIFTY / BANKNIFTY right now, and is it easy to trade?"
- **Shows:** `components/market-insight/InsightScreen.jsx`: up to 10 cards (OI by strike, change in OI today, what this
  means, max pain, near-the-money signals, liquidity and cost, index today, rules/reference, tools) and 10 drawers
  (`model.js` DRAWERS: OI timeline, OI table, build-up lab, smart OI, price vs OI, option chart, ATM ±2 matrix, index
  chart, full chain, confluence). Reads: market-data `oi/analytics`, `option-chain`, `atm-signals`, `confluence`.
- **Problems:**
  - Dense: 10 cards plus 10 drawers plus a glossary and a tour. Several drawers answer the same question in different
    shapes (OI timeline vs OI table vs full chain; build-up lab vs smart OI trends).
  - Only two index tabs. FINNIFTY, MIDCPNIFTY and SENSEX hide behind "Charts, tables, other indices", although the
    Dashboard already reads all four NSE indices' OI (perf probe) and the owner asked for segment-generic screens.
  - Stock options are not here at all; a trader who gets a stock option idea cannot see that stock's chain.
  - "What this means" is fixed code text; there is no plain summary that ties OI, max pain and the index trend together.
  - Confluence is labelled "uncalibrated" on screen; fine for honesty, but it should be folded or hidden until
    calibrated rather than be one of the first tables.
  - Has an urgency order (`mia/config/ui/order.json` "options"). Good.
- **Speed:** fine now (258 ms settled); T-2020 still open from 26-27 Oct.

#### News (`/news`, India / World) — 2 / 5
- **Job:** "What happened that moves my stocks, my ideas or the index today?"
- **Shows:** `components/ai/news/NewsBoard.tsx`: 6 KPIs (today, linked stocks, newest, India effect, outlets, feed),
  story rows 8 per card, the two newest India-effect stories pinned, search/window/NSE filter in the first card, symbol
  chips that open the Contract quick view. Reads `GET /api/news` (AIAD news store through the server).
- **Problems:**
  - It is a news archive, not evidence. The owner said so on 19 Oct ("it's a trading platform not news platform (but it
    should use news as evidence)", T-1067, TODO). Nothing ranks a story by whether it touches an open position, a held
    holding, a live idea, or an F&O stock.
  - No urgency order (no "news" entry in `mia/config/ui/order.json`), so a result or ban-list story about a stock you
    hold looks the same as a world headline.
  - AI summaries are written only after the close (`aiad/src/aiad/news/summaries.py`, T-2151), so stories read in
    session have no summary.
  - No way to ask a question about what you read. The old chat link (`/chat`) now dead-ends on the Knowledge tab.
- **Speed:** news read 700-900 ms on 29-30 Oct (T-2299, T-2388; fix merged, waiting live check).

#### News › Knowledge (`/news?tab=knowledge`) — 2 / 5
- **Job (stated):** "What the local AI knows, when it last learned, how often its answers pass."
- **Shows:** `components/ai/AiScreens.tsx` + `ai-screens.ts` `knowledgeKpis` / `knowledgeCards`: documents, added today,
  last update, answers that pass, explaining ideas, your ratings; cards "What it has read", "Knowledge index",
  "Answers and their sources", "Checked answers by task", "Where its answers appear", "When the AI is off".
- **Problems:**
  - It is an AI admin view placed in the trader's News page. "Checked answers by task", "Answers that pass" and "When
    the AI is off" also appear on System › AI (`systemAiCards`): one purpose, two places.
  - A trader cannot search the library here (the server has `GET /knowledge/search` and AIAD
    `/v1/knowledge/search`, but no screen uses them except the Dashboard research drawer).
  - It is where `/chat` lands, so a person looking for the chat finds statistics.

#### Backtest › Idea families (`/backtesting`) — 3 / 5
- **Job:** "Which idea families make money after costs, on how many trades, and how close is each to being certified?"
- **Shows:** `components/backtesting/BacktestScreens.jsx` + `backtest-screens.js`: KPIs (families, made money, lost
  money, trades tested, results through, paper results), one card per family and side with newest wins/stops and chart
  links; T-2432 "closest to certified" list.
- **Problems:**
  - Slowest page in the app: `families` read 3.5-8.3 s on the first read after the night run (T-2361, T-2362,
    probe 3 559 ms tonight). The page shows nothing until it answers.
  - No urgency order; a family that is one check away from certification looks like any other.
  - Words still technical in places (family codes, layers, "holdout"); T-2380 covers some raw codes.

#### Backtest › Tuning, Test a day, Run a test — 2 / 5
- **Tuning** (`BacktestAlertReview.jsx`, `AlertReviewSections.jsx`): replay of alert flaws and tuning candidates.
- **Test a day** (`BacktestTestDayRuns.jsx`): its own menu tooltip says "not wired yet" (`nav.js` line 40) while the
  ticket (T-1392) is IN REVIEW. A menu item that admits it does not work should not be in the menu.
- **Run a test** (`components/ResearchWorkspace.jsx`): the old **daily engine** — "gross % per trade · no costs, no
  lots · NO EDGE CLAIM POSSIBLE · data: cached Kite daily candles, else Yahoo Finance". This is a second backtest engine
  next to the nightly family backtest, uses a non-Kite fallback source and cannot support any decision. It fails the
  owner's "one purpose, one component" and "retire means delete" rules. My strategies (T-1245) also lives here.
- **Overlap:** Tuning (alert review) and Paper › Day review and the Desk's Review views (Today, Why no alert, Alert
  history: `components/desk/ReviewSections.jsx`) all look back at alerts from different angles.

#### Backtest › Paper (`/paper-ledger`, `?view=day-review`, Outside calls) — 3 / 5
- **Job:** "How did today's ideas do on paper; which worked, which did not; how do outside calls compare?"
- **Shows:** `components/paper-ledger/PaperLedger.jsx` (score cards), `OutsideCalls.jsx` (T-2218/T-2433 paste a
  third-party call, compare per week or month), `backtesting/DayReview.jsx` (one card per idea with Worked / Did not
  work / Right to skip marks).
- **Problems:** three tools on one tab with a hidden view; Day review is not a header tab ("the 1366 px header is
  full"), so it is hard to find; the paper-ledger read is over budget (T-2171, up to 908 ms). Labels are honest
  (PAPER / SIMULATED / OUTSIDE CALL).

#### Holdings (`/portfolio`) — 2 / 5
- **Job:** "What do I hold for the long term, what is it worth now, and does anything need a look?"
- **Shows:** `components/portfolio/PortfolioPage.jsx` (1 411 lines): Kite holdings, cash and margin, imported list,
  insights, portfolio summary; a row opens `components/StockAnalysisModal.jsx` (991 lines).
- **Problems:**
  - Not on the design system: 133 inline `style={{...}}` blocks in the page and 198 in the modal; the other pages use
    `PageLayout` + card specs.
  - `StockAnalysisModal` draws its own candle chart, RSI, MACD and volume (`components/holdings/*`): a second chart
    stack next to Charts and the Contract quick view.
  - Holding labels such as "ROTATE OUT: Exit and redeploy into a stronger idea" (`mia/server/src/services/
    position_intelligence.py:737`) read as advice from an uncertified rule engine. Under the house rules these should be
    "rule check" words with the evidence, not instructions.
  - Holdings import exists here and on System › Accounts (`system/AccountsView.jsx`).
  - Hydration flake at 1280x720 (T-1933).
  - No urgency order.

#### System › Health / Checks / Kite / Jobs / Storage (`/system`) — 3 / 5
- **Job:** "Is everything running, is Kite logged in, did the night jobs run, is storage fine?"
- **Shows:** Health is native (`system/SystemHealth.jsx` + `system-screens.js`: overall, Kite login good until, nightly
  jobs, incidents, Kite API use, data; one card per service). Checks, Kite and Jobs are the old Session, Settings and
  BatchWorkspace pages wrapped (`system/SystemViews.jsx`). Storage is native (T-1516). Accounts is a hidden view.
- **Problems:** two layouts inside one page; the Kite login is on Health, on the Kite tab and on Accounts; "every
  setting with its search" is on Health and on the Kite tab; the `data-collection` read is 640 ms. Has an urgency order.
  Was 5.3 s settled on 25 Oct (T-1928); 1.47 s tonight.

#### System › AI (`/system?tab=ai`, `/ai` redirects here) — 3 / 5
- **Job:** "Is the AI on, how fast does it answer, does it pass its checks?"
- **Shows:** `components/ai/AiScreens.tsx` `SystemAi`: Start AI, AI state, answer time p50 / p95, errors 24 h, answers
  that pass, GPU memory free; cards Model and GPU, Queue, What it does, Checked answers by task, AI jobs, Where each
  task runs.
- **Problems:** admin-only; words like "admission" and "Where each task runs" are internal; overlaps News › Knowledge;
  it is the only "AI" place in the menu, and it has nothing a trader can use (no ask box).

#### Development (`/development`, this PC only) — 2 / 5
- Owner on 30 Oct: "too complex to understand right now", "no pending list?" (comment in
  `components/DevelopmentBoard.jsx`). 6.1 s on 25 Oct (T-1928). Not trader-facing; it matters for the owner handover
  (KT tickets T-2302..T-2306). T-987 (make it "come alive") is BLOCKED.

#### Kite callback (`/kite-callback`) — 4 / 5
- Utility page; completes the login with the server-saved secret (T-083). Fine.

#### UI fixture (`/ui-fixture`) — not rated
- Test-only page with fixture data, not linked. Keep it out of the menu (it is).

### 1.4 Duplicates and overlaps (one purpose, one component)

| Purpose | Where it lives now | Suggested single home |
|---|---|---|
| Look at one stock | Contract quick view (`chart/ContractQuickView.jsx`), Dashboard research drawer (`dashboard/ResearchDrawer.jsx`), Holdings stock modal (`StockAnalysisModal.jsx`, own chart stack) | Contract quick view, with an "Ask about this" button into the new Ask page |
| AI health and pass rates | System › AI and News › Knowledge | System › AI |
| Look back at alerts | Desk Review (Today, Why no alert, Alert history), Backtest › Tuning, Paper › Day review | Desk Review for today; one Backtest "Review" tab for past days |
| Backtesting | nightly family backtest (Idea families) and the old daily engine (Run a test, yfinance fallback) | Idea families only; delete the daily engine |
| Kite login and settings | System Health, System › Kite, System › Accounts | System › Kite |
| Holdings import | Holdings and System › Accounts | Holdings |
| "Research on a stock" answer | Dashboard drawer uses `/api/knowledge/ask` (server `services/grounded_research.py`), Desk uses AIAD `market/answer_question` | one Ask path through AIAD (section 3) |

One labelling defect found: the Dashboard research drawer puts the AI label (`AiLabel`) next to `research.answer`, but
the server's `grounded_research.ask` writes that answer from fixed sentences in code (no model is called), for example
"Relevant source evidence is shown below...". The label says a model answered when none did.

---

## 2. The AI system today

### 2.1 Map

| Part | Where | What it does |
|---|---|---|
| Service | Docker service `ai` (`deploy/docker/compose.yaml` ~line 738-793), AIAD API on :8766 inside the stack | backend only since T-1225; started on demand (`scripts/mm.ps1 ai on`, System › Start AI) |
| Model runtime | Ollama on the Windows host GPU (`AIAD_OLLAMA_URL=http://host.docker.internal:11434`) | one local Qwen model (qwen3:8b noted live in T-1195; earlier qwen3.5:9b-q8_0 and qwen3:14b) |
| Providers | `aiad/src/aiad/providers/` | local Ollama; Claude/Codex CLIs only when `AIAD_ANALYSIS_PROVIDERS` opts in. Live: `AIAD_ANALYSIS_PROVIDERS: local` |
| Capabilities | `aiad/src/aiad/intelligence/runner.py` `SUPPORTED` | `market/explain_decision`, `market/answer_question` (Desk explain, ask, debrief), `text/generate` |
| Grounding and safety | `intelligence/trade_desk.py` (`answer_checks`, `grounding_check`, `card_state_check`), `intelligence/safety.py`, `intelligence/text.py` | every figure in the answer must be in the evidence; trade/advice words withheld; the Orchestrator adds a second wording guard (`orchestrator/desk_ai_router.py` `_GUARD`) and the web a third (`lib/desk-logic/desk-ai.js` `GUARD`) |
| Knowledge library (RAG) | `aiad/src/aiad/knowledge/store.py` | SQLite FTS5 (bm25) + 64-slot hashed word vectors (not semantic embeddings), ~26 k documents (library.py docstring) |
| Library in answers | `intelligence/library.py` (T-2143) | up to 3 documents x 220 characters, only when the evidence names one stock or index |
| News intake | `aiad/src/aiad/news/` (collector, store, job, summaries) | AIAD writes the news store; summaries after close only (T-2151) |
| Job queue | `aiad/src/aiad/api/jobs.py` | priority heap, one inference at a time |
| Callers | Orchestrator `orchestrator/aiad_text.py` + `desk_ai_router.py` (Desk explain / ask / debrief); server `services/ai_gateway.py` | POST `/v1/intelligence/analyze?wait=N` |
| Model warm | `aiad/src/aiad/core/warm.py`, `api/model_warm.py` | warm at session start by the host watchdog; idle keep-alive 30 min (T-2206), then unload |
| Ops record | `intelligence/request_log.py`, `api/operations_summary.py` → System › AI | request rows, p50 / p95, pass rate, queue, GPU |

### 2.2 What happened to the old chat

- T-1225 (DONE 22 Oct) deleted AIAD's own web app (`aiad/apps/web`) and the `ai-web` service. Its plan said "Chat,
  Requests, Knowledge search become MIA cards/tabs via server adapters". The Requests and Knowledge parts became
  System › AI and News › Knowledge. **The chat was never rebuilt in MIA.**
- `/chat` redirects to `/news?tab=knowledge` (`lib/front-door-routes.json`).
- Left in AIAD with no caller (they need the old browser session token, `guard` in `api/app.py:148`, which nothing in
  MIA sends): `POST /v1/chat` (general local chat with token streaming, `core/chat.py` `stream_chat`, 40 messages,
  8 000 characters each), `POST /v1/market/ask` and `/v1/market/explain` (stage streaming over AIAD's own MIA connector),
  `GET /v1/market/desk`, `/v1/propose`, `/v1/apply`. They are dead code under the "retire means delete" rule, but
  `stream_chat` and the SSE helpers (`api/sse.py`, `thread_events`) are the parts to reuse for the new chat.

### 2.3 Why it is slow

| # | Cause | Evidence |
|---|---|---|
| S1 | **No answer streaming.** Every model call is a single non-streaming request (`providers/ollama_provider.py` `chat(... stream=False)`); the Orchestrator waits for the whole answer through `POST /v1/intelligence/analyze?wait=…` (`orchestrator/aiad_text.py:33-55`). The reader sees nothing until the last token. `chat_stream` exists but only the dead `/v1/chat` uses it. | code |
| S2 | **Cold model after 30 idle minutes.** T-2206 unloads the model after the idle keep-alive; the next question pays the full load (several seconds for an 8-9 B model; my estimate, not measured tonight). | `core/warm.py` docstring |
| S3 | **Retries multiply the wait.** Up to 2 fast attempts plus 1 "think" attempt (`runner.py` `DEFAULT_FAST_ATTEMPTS = 2`, `DEFAULT_THINK_ATTEMPTS = 1`), each with a 180-300 s timeout; a grounding failure sends the whole prompt again with a repair note. | `runner.py:209-216`, `:313-317` |
| S4 | **Per-request discovery.** Every request runs `snapshot()` (an `nvidia-smi` subprocess and a 0.2 s CPU sample, `hardware/detector.py:194`) and `discover()` (Ollama tag list and model metadata) before the model is even asked. | `runner.py:150-158`, `:268-276` |
| S5 | **One GPU, one request.** The Desk holds one lock (`desk_ai_router.py` `lock`, 25 s wait then "busy"); AIAD runs one inference at a time. Auto-explanations and pre-generation (`PREGEN_IDS_MAX = 8`) compete with a person's question (a reader's ask is put first, but a running generation is not stopped). | `desk_ai_router.py:262-263, 388-391` |
| S6 | **Large prompts.** Desk evidence up to 9 500 characters inside a 12 000-character prompt (`trade_desk.py` `EVIDENCE_CHARS`, `PROMPT_CHARS`), mostly JSON with field names. | code |
| Measured | Desk explain p95 **17 s** live 24 Oct against a 500 ms read budget (comment in `desk_ai_router.py:43`); qwen3:14b mean 38.8 tok/s, qwen3.5:9b-q8_0 49 tok/s (`docs/reviews/2026-10/ai-resource-panel-2026-10-08.md`, live checklist 19 Oct). Tonight's p50 / p95 could not be read (stack resting); System › AI shows them live. | docs |

### 2.4 Why it is unreliable

| # | Cause | Evidence |
|---|---|---|
| R1 | **Answers thrown away after 120 s.** AIAD caps the analyze wait at 120 s (`api/app.py:777` `min(120.0, ...)`), but the Orchestrator asks with `wait=150` for desk answers (`aiad_text.py:95`). After 120 s AIAD returns 202, the Orchestrator reports "AIAD still working; try again shortly" and never collects the job, which keeps the GPU busy and its answer is lost. | code |
| R2 | **A CPU spike refuses the AI.** The planner rejects a local run when one 0.2 s CPU sample is above 85 % (`hardware/planner.py:209`), although the model runs on the GPU of the Windows host. In session the decisions service is busy (T-2402: the ideas fast pass takes 63 s on a 60 s cycle), so an answer can be refused for CPU that the model does not use. Inference from code; worth one live measurement. | code |
| R3 | **Strict number check withholds good answers.** Any figure not found in the evidence fails the answer ("use only figures from the evidence; these are not in it: 2026", T-515). That is the right rule, but dates, times and rounded numbers trip it, and the desk then shows "AI answer withheld". | `desk-ai.js` comment, T-508, T-1292 |
| R4 | **Library is thin and keyword-only.** 3 documents x 220 characters, only when the evidence names a stock; hashed vectors give no meaning match ("results" will not find "earnings"). Questions about the market as a whole get no library at all. | `intelligence/library.py`, `knowledge/store.py:113` |
| R5 | **Three wording guards in three languages** (AIAD Python, Orchestrator Python, web JS). They can drift; one answer can pass one and fail another. | `safety.py`, `desk_ai_router.py _GUARD`, `desk-ai.js GUARD` |
| R6 | **AI off is the normal state.** Started on demand and unloaded after idle; callers handle "off" (T-1195), but any chat needs a fast, visible "starting the AI" path. | T-1172, T-1195 |

---

## 3. Design: "Ask MarketMind" (the chatbox)

### 3.1 What the trader gets
A page **`/ai/ask`** (menu item "Ask", shortcut `a`) and an "Ask about this" button on the Contract quick view, News
stories, Desk cards and Holdings rows. Type "How is TATAMOTORS doing today and is there news?", "Why is NIFTY weak?",
"What does the 24500 PE look like?", "Which of my positions have news today?". The answer:
1. **Facts card first, in under a second, no AI:** price and change with its time and source, day range, the
   MarketMind levels and regime, any live idea and its checks, the family backtest line, ban-list / result-day flags,
   and the newest 5 stories, each with its time. Missing items say "not available" and why.
2. **A short written answer below, streamed sentence by sentence,** labelled "Local AI (qwen3:8b) · explanation only ·
   not advice", that uses only those facts and the stories, with numbered citations ([1] price 14:32 Kite, [2] news
   14:05 Economic Times).
3. Three suggested follow-ups (deterministic, from the facts that exist).

### 3.2 Flow

```
Web /ai/ask ──POST /mia-backend/server/ai/ask (SSE)──> server (relay, adds the AIAD client token, strips
                                                         personal data for anyone who is not the owner)
     ──POST /v1/ask (SSE)──> AIAD
          1. resolve the subject (symbol / index / option contract / "market" / "my positions"), deterministic
          2. evidence pack: GET decisions /api/orchestrator/ask/evidence?subject=… (one new read-only MIA route
             that fans out in parallel with 1.5 s timeouts and returns what it has, each item with source + time)
          3. library: library.retrieve(...) with the subject and the question words (more documents, longer excerpts)
          4. event "facts" (sent at once) → event "sources"
          5. model: chat_stream on the warm local model; sentences buffered, each checked by the one output guard
             and the figure check before it is sent (event "sentence"); a failed sentence stops the answer and the
             reader sees "the rest was withheld: it used figures not in the evidence"
          6. event "done" with provider, model, seconds, tokens, validation; request_log row
```

### 3.3 Reuse exactly, and what is new

| Reuse as is | New |
|---|---|
| `aiad/src/aiad/intelligence/trade_desk.py`: `DeskContext`, `build_prompt`/`fit_evidence` (prompt budget by whole sections), `answer_checks` (grounding + card state), `plain_field_names`, `to_ist` | `aiad/src/aiad/intelligence/ask.py`: capability `market/ask` (subject resolution, evidence pack contract, follow-up context, sentence-level validation) |
| `aiad/src/aiad/intelligence/library.py` `retrieve` + `knowledge/store.py` `search_knowledge` | `library.retrieve` gains `subject` and `query` arguments and a "market" subject (index + macro stories); LIBRARY_DOCS 3 → 6 and EXCERPT_CHARS 220 → 400 for Ask only |
| `intelligence/safety.py` (`check_context`, `forbidden_content`, `describe_violation`) and `market.neutral_sides`, `market.word_rule` | the guard becomes the ONE guard: Orchestrator and web stop keeping their own copies (they call AIAD's verdict) |
| `providers/ollama_provider.py` `chat_stream` and `api/sse.py` `stream_sync_events` / `thread_events` (today only used by the dead `/v1/chat` and `/v1/market/ask`) | `POST /v1/ask` (service-client token, capability `market/ask`, SSE events facts / sources / sentence / done / error) |
| `orchestrator/explain.py` `idea_evidence`, `compact_decision`; `desk_ai_router.py` `quote_now`, `personal_safe` and `personal_summary_router` (owner only) | `orchestrator/ask_evidence_router.py`: `GET /api/orchestrator/ask/evidence?subject=` (deterministic, read-only, no AI; reused by the facts card and by the Contract quick view) |
| `orchestrator/nifty_context.py` (levels: OI walls, max pain, previous day), `market_context.py`, `family_evidence.py`, `ban_list.py`, `instruments.py` | `mia/web/app/ai/ask/page.jsx` + `components/ai/ask/*` (page on `PageLayout`, facts card, answer, sources, history list) |
| `aiad/src/aiad/api/model_warm.py` (start the model when the Ask page opens and the AI is idle) | conversation store in AIAD's SQLite (data dir, 30-day retention, owner-only), browser keeps only the conversation id |
| `request_log` and `operations_summary` (Ask appears on System › AI with its own p50 / p95 / pass rate) | delete AIAD `/v1/chat`, `/v1/market/ask`, `/v1/market/explain`, `/v1/market/desk`, `/v1/propose`, `/v1/apply` and their tests once Ask ships (retire means delete) |

### 3.4 Guardrails
- Decision support only. No order code, no broker write; the evidence route is GET only.
- The model never says buy, sell, enter, exit, size or "should". The answer describes; MarketMind's own rule checks
  (from the idea's checks) are quoted as rule results, labelled as such. Withheld text is never shown.
- Every figure must be in the evidence pack; dates and times in the pack are written in the same format the model is
  told to use, so the figure check stops tripping on them (R3).
- Every answer names its provider and model; replay or stale data is labelled in the facts card and in the prompt.
- "My positions" and P&L only for the owner: the server relay strips them for any other role, as
  `lib/owner-private.mjs` does today. Nothing credential-like enters the evidence pack (no tokens, no account ids).
- History is kept on the machine (AIAD database), not in browser storage, because answers can contain the owner's
  positions (`mia/AGENTS.md`: no sensitive data in localStorage).
- Cloud providers (Claude / Codex CLIs) only if the owner opts in (section 4, decision D3); never by default.

### 3.5 Speed targets
- Facts card: under 1 s (parallel reads, 15-60 s cache, no model).
- First sentence of the answer: under 3 s with a warm model; with a cold model the page says "Starting the local AI
  (about N s)" and shows the facts meanwhile.
- Whole answer: under 15 s for 120-180 words. One validation retry at most; then the facts card stands alone.

---

## 4. Prioritised plan

| # | Improvement | What the trader gets | Size | Files / areas | Depends on | Risk | Priority |
|---|---|---|---|---|---|---|---|
| 1 | **Ask MarketMind** (section 3) | Ask about any share, index, option or the market; facts in 1 s, a cited, labelled answer streamed in seconds | L | AIAD `intelligence/ask.py`, `api/app.py` (`/v1/ask`), `intelligence/library.py`; Orchestrator new `ask_evidence_router.py`; server relay; web `app/ai/ask`, `components/ai/ask/*`, `nav.js`, `front-door-routes.json` (`/ai` and `/chat` point to Ask) | 2, 3; owner decisions D1-D3 | Medium: new streaming path through the proxy; guard must hold sentence by sentence | **P1** |
| 2 | **AI speed fixes** | Desk explanations and answers arrive faster and are not lost | M | `aiad_text.py` (wait ≤ AIAD cap, then poll the job instead of dropping it), `api/app.py` analyze cap, `runner.py` (cache `snapshot()`/`discover()` 30 s; one retry, think only on request), `hardware/planner.py` (CPU gate on a 3-sample average, not one 0.2 s sample) | none | Low | **P1** |
| 3 | **Facts card / evidence route without AI** | The same one-stock facts in the quick view, Ask, News and Holdings, always available even when the AI is off | M | `orchestrator/ask_evidence_router.py`, `chart/ContractQuickView.jsx` | none | Low | **P1** |
| 4 | **News as evidence** (T-1067 direction) | News sorted by what touches your positions, holdings and live ideas first (act / watch / info), in-session summaries for those stories, "Ask about this" on each | M | `components/ai/news/*`, `mia/config/ui/order.json` (news), AIAD `news/summaries.py` (summarise linked stories in session, off-peak GPU slots), retention per T-1067 | 1 for the Ask button | Low-medium (GPU time in session) | **P1** |
| 5 | **Backtest restructure** | One Backtest page: "Close to certified" first, families with plain results, Paper and Review as tabs; the old daily engine and the unfinished Test-a-day tab out of the menu | M | `components/backtesting/*`, `ResearchWorkspace.jsx` (delete daily engine + its server route and tests), `nav.js`, families read speed (T-2361/T-2362: precompute after the night run) | owner decision D4 | Medium (deleting a tool) | **P1** |
| 6 | **Holdings revamp** | Holdings on the same card layout as Trades; one stock view (quick view) instead of the 991-line modal; "rule check" words instead of "ROTATE OUT: exit and redeploy" | L | `components/portfolio/*`, delete `StockAnalysisModal.jsx` + `components/holdings/*` charts, server `position_intelligence.py` labels | 3 | Medium (large page) | **P2** |
| 7 | **Options page tidy** | All five indices as tabs (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX), stock option chains, a plain "what the option market says" summary first; 10 drawers cut to 5 | M | `components/market-insight/*`, `nav.js` PAGE_TABS | none | Low | **P2** |
| 8 | **One AI admin place** | System › AI keeps model, speed and checks; News › Knowledge becomes "Library search" for traders (search box, results with dates and sources) | S | `components/ai/AiScreens.tsx`, `ai-screens.ts`, `nav.js` | none | Low | **P2** |
| 9 | **Fix the research drawer label** | The Dashboard drawer no longer claims an AI answer that code wrote; later it calls Ask | S | `components/dashboard/ResearchDrawer.jsx` | none | Low | **P2** |
| 10 | **System tabs native** | Checks, Kite and Jobs on the same layout as Health; Kite login and settings in one place; Accounts visible | M | `components/system/*`, `components/session/*`, `components/settings/*`, `BatchWorkspace` | none | Low-medium | **P3** |
| 11 | **One output guard** | The same answer is judged the same way everywhere | S | delete `_GUARD` in `desk_ai_router.py` and `GUARD` in `desk-ai.js` after AIAD returns its verdict on every answer | 2 | Low (guard tests must stay) | **P2** |
| 12 | **Delete the dead AIAD UI endpoints** | Less code that can break | S | `aiad/src/aiad/api/app.py` (`/v1/chat`, `/v1/market/*`, `/v1/propose`, `/v1/apply`), `core/chat.py` parts not reused, their tests | 1 shipped | Low | **P3** |
| 13 | **Better library search** | "results" finds "earnings"; questions about the whole market get news too | M | `knowledge/store.py` (a small local embedding model in Ollama, e.g. an embedding model of a few hundred MB, beside FTS5) | owner decision D5 | Medium (GPU memory, re-index 26 k documents off-market) | **P3** |
| 14 | **Development board simple view** | The owner sees "needs you / doing now / to do / done" only | S | `components/DevelopmentBoard.jsx`, `lib/dev-board-view.js` | KT tickets | Low | **P3** |

### Owner decisions needed (multiple choice, recommendation first)

- **D1. Where does Ask live in the menu?**
  (a) **Its own menu item "Ask" (`/ai/ask`), plus "Ask about this" buttons on other pages** (recommended);
  (b) a floating chat button on every page; (c) a tab under News.
- **D2. How should the answer appear?**
  (a) **Facts first at once, then the AI answer sentence by sentence, each sentence checked before it shows**
  (recommended); (b) wait for the full checked answer, then show it (simpler, slower); (c) stream raw text and check at
  the end (fastest, but unchecked words would flash on screen; not recommended).
- **D3. Which model answers?**
  (a) **Local Qwen only (today's qwen3:8b), kept warm while the Ask page is open in session** (recommended);
  (b) local first, Claude CLI as fallback when local fails, evidence only (needs `AIAD_ANALYSIS_PROVIDERS` opt-in);
  (c) a larger local model (14 B) for better wording, slower answers.
- **D4. The old daily backtest engine ("Run a test", Yahoo fallback, no costs):**
  (a) **delete it; keep My strategies on the Idea families tab** (recommended); (b) keep it hidden for research;
  (c) keep it as is.
- **D5. Better library search with a local embedding model:**
  (a) **later, after Ask ships and its answers are measured** (recommended); (b) now, together with Ask; (c) never,
  keep keyword search.

---

## 5. Notes for whoever builds this
- Every change follows the ticket-first workflow; the guard tests in `tests/ops/architecture` and the safety tests (no
  order path, read-only Kite, no secrets) must keep passing. New AI features go to AIAD; MIA adds only the
  deterministic evidence route and the page.
- Tests: Ask's subject resolution, evidence pack shape (missing items say why), sentence guard (a forbidden sentence is
  never sent), owner-only stripping, the 120 s wait fix (an answer after the cap is collected, not lost), all on mocked
  data with a fixed clock.
- Live check for DONE: ask three questions on the live app in session (a stock, an index, "my positions"), record the
  first-sentence and total times and the provider label.
