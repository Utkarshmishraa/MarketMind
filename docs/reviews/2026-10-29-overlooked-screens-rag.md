# Overlooked screens and RAG: old data, root causes, fixes (29 Oct 2026)

Owner, 29 Oct: "AI and News, Storage, Jobs, Kite pages still hold old data; these are the most overlooked screens, and
RAG is not visible and not used to give better analysis; find the root cause and fix." Tickets: T-2142 (screens),
T-2143 (RAG); follow-ups T-2147 to T-2151.

Evidence: GET reads through the live front door (http://127.0.0.1:4000, 29 Oct 03:20-03:30 IST, off-market) and the
pages in Chrome. Nothing was written to the live stack.

## 1. Screens: every old or wrong value, its root cause, what changed

| Screen | What was old or wrong (live) | Root cause | Fix (owner) |
|---|---|---|---|
| System > Jobs | "Market news collection": IDLE, never run | The row read the server's in-process news scheduler, which never starts since AIAD writes the news (T-1159) | AIAD lists its own news job from its run records (`aiad-news`, `news_runs`); the server lists its row only when it is the writer (AIAD `operations_summary.news_job`, server `development_workspace.batch_snapshot`) |
| System > Jobs | "Daily reference comparison (Liquide vs MIA)": NO_RUNS, "one report at 16:30 IST" | Its only scheduler was a Windows task of the frozen AIAD checkout (`aiad/scripts/run-daily-reference.ps1`); nothing starts it in Docker | Says NOT_SCHEDULED and how to run it (AIAD `jobs_view`). Schedule or retire: owner decision T-2150 |
| System > Jobs | "Daily decision report": no recorded reports for weeks | Only a POST to `/api/orchestrator/batch/daily` wrote it; nothing has called it since the WSL timers were retired. It summarised the old NIFTY decision engine, which T-2144 (owner 29 Oct) retires | Row and its read removed from the Jobs page (`BatchWorkspace.jsx`, `useSystem`, `api-client`); the endpoint and AIAD's intake of it go with T-2144 |
| System > Jobs | "Publish MIA data to AIAD knowledge": IDLE, never run | Process-memory status of a manual button job; it republishes the server's news.db, read-only since 22 Oct | Not changed: T-2149 (retire or move to AIAD) |
| System > AI | "What it does": empty card | Read the server's in-memory usage counter ("since the server started"), empty after every server restart, while AIAD keeps a 7-day record (1,929 requests live) | The board's `helped` read is deleted; the card reads `ai.requests.by_task` in plain words (`ops_board.py`, `ai-screens.ts`) |
| System > AI | "AI jobs": `OK · 02:56 IST` with no date | Time only, so a run days ago reads as today | Date and time in IST, "never run" when none |
| System > AI | Knowledge source types shown as raw ids (market_news, orchestrator_decision) | No plain words for them | Plain words added |
| System > AI | No index state, no sources | See part 2 | Cards "Knowledge index" and "Answers and their sources" |
| System > Kite | "login time not reported by the MarketMind server" | The server sends `connectedSince` (T-839); the Kite tab's model never read it (the Health card did) | Shows "logged in 28 Oct 2026, 07:47 am IST" (`components/settings/model.js`) |
| News | Feed itself is current (fetched 03:11 IST, newest story 03:04 IST, 24 of 24 sources) | - | No change |
| News | Every story's AI preview is `NOT_RUN` (the computed preview, labelled) | The news summary task has no caller since the news writer moved to AIAD | T-2151 |
| Storage | Nightly snapshot FAILED 28 Oct 07:01, last good 27 Oct 04:30 | A real failure (Docker "context canceled"), not a stale display; likely the snapshot vs the night rest / morning start | T-2147 |
| Storage | Sizes measured 22:44 IST (every 6 h) | By design, shown with its as-of time | No change |
| Health (seen on the way) | Data collection: 8 Kite-history layers "Unknown gaps, recent sessions not in the record yet" | The coverage record was written at 17:03 IST, before the chain's history jobs finished | T-2148 |

## 2. RAG: how it works, why it was not used, what changed

**How retrieval works.** AIAD's knowledge store (`aiad/src/aiad/knowledge/store.py`, `knowledge.sqlite3`): each
document is chunked (800 characters), indexed in SQLite FTS5 (BM25) and given a 64-slot hashed token vector, all at
ingest, on the CPU; there is no learned embedding model and no GPU step. Live 29 Oct: 25,816 documents, 31,008 chunks:
news (AIAD news job, 9,024; plus 14,343 from the old server copy) and MIA decision evidence and idea reviews (AIAD
intake, 2,449). Not in it: research documents, session reports (the daily report store is empty), the trade journal.

**Root cause: not used.** No answer task read it. Desk explain, ask and debrief go to AIAD `market/answer_question`,
and decision explanations to `market/explain_decision`; both sent the model only MIA's evidence. Only the server's
research chat (`grounded_research.py`, `company_research_service.py`) searched the store.

**Root cause: not visible.** The pages showed document counts only: no index state, no refresh (none existed), and no
answer said what it read.

**What changed (T-2143).**
- Desk answers use the library: for a question about one stock or index, AIAD retrieves up to 3 related library
  documents (news and notes; MIA's own records are already in the evidence; never a story dated after now), newest
  first, and sends them as a labelled `library` section ("background only, not MIA's evidence"). Their figures count
  for the grounding check because they were sent. The result names every document sent (`sources`: title, date,
  source) and says when the library was not used and why (`retrieval`). (`aiad/intelligence/library.py`, `runner.py`)
- The Desk shows them: the explanation and the answers to questions end with "Sources the AI read from the knowledge
  library" (title, IST date, kind, outlet), under the provider label (`orchestrator/aiad_text.py`,
  `desk_ai_router.py`, `web/lib/desk-logic/desk-ai.js`).
- The index refreshes after the close: chain job `knowledge_refresh` (`batch_scheduler.aiad_intake --refresh` ->
  AIAD `POST /v1/knowledge/refresh`): FTS repair (chunks missing after a locked write, orphans), FTS optimise, expired
  cached searches, one recorded run. CPU only, so no GPU fallback is needed; it runs in the chain, never in the session.
- The AI page shows the index state ("Knowledge index": documents, passages, newest document, last added, last
  refresh, engine) and "Answers and their sources" (Desk answers in 7 days, how many used the library, the newest
  answers' sources with dates). Jobs lists "Knowledge index refresh".

Measured (synthetic SIMULATED store, WSL, 20,000 documents / 40,000 chunks): refresh 0.13 s; one desk retrieval
40-42 ms; index state 27 ms (served from AIAD's 15 s background cache).

Not done here: decision explanations (`market/explain_decision`) still use the decision's own evidence only;
research documents, session reports and the trade journal are not published to the library (AI_MIGRATION_PLAN
phase 3).

## 3. Not verified live

Nothing is deployed (no deploy in this task). Live check after the next release: System > AI shows both new cards;
a Desk explanation of a stock with news lists its sources; after the next chain, Jobs shows "Knowledge index refresh"
OK and the AI page "Last index refresh" has that time.
