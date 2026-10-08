# AI content labels: audit and change (8 Oct 2026)

Request (user, 8 Oct ~22:20): "can we tag on the UI which details are coming from the AI model?"
Follow-ups (~22:30, ~22:32): the chip text is just **"AI"** (no model, provider or "(local)"); the tooltip is just
**"AI-written — please verify."**; no fallback text. Status: implemented by a Claude agent, **IN REVIEW** (needs the
user's acceptance on the live machine).

## Rule

- One chip per app, placed next to every block a language model wrote: AIAD web `apps/web/lib/ai.tsx` (`AiChip`),
  MIA client `components/ui/AiChip.jsx`, Orchestrator desk `desk-format.js` (`MIA_FMT.aiChip`, `AI_CHIP`).
- Visible text "AI" (a word, not colour only), info tone with an outline, focusable (`tabIndex 0`), `title` and
  `aria-label` carry the tooltip.
- Computed values never carry it: rules, indicators, risk maths, statistics, validation checks, retrieval results,
  router previews, the deterministic idea review, guard/withheld reasons and error text.
- The model name is no longer printed next to the AI text. It stays in the payloads and in AIAD's Requests log
  ("Answered by" column and the attempt list), which is a log, not AI text.

## Surfaces where AI text reaches a screen

| # | Surface | File:line (after the change) | What is shown | Labelled before | Model/provider in payload | Now |
|---|---|---|---|---|---|---|
| 1 | AIAD Trade desk answer | `aiad/apps/web/components/TradeDesk.tsx:232` | grounded answer about ideas/decisions (`result.text`) | partly: winning model badge, no "AI" word | yes, `model_path[].model_id/location` | chip "AI"; model badge removed |
| 2 | AIAD Market: decision explanation | `aiad/apps/web/components/Market.tsx:211` | summary, drivers, contradictions, risk flags, uncertainty | partly: badge of `model_path[0]` (first attempt, not the winner) | yes, `model_path` | chip "AI"; model badge removed |
| 3 | AIAD Chat | `aiad/apps/web/components/Chat.tsx:172` | assistant bubbles | "Local model" heading only | yes, `route`/`done` events (`model`) | chip "AI" on bubbles with text; meta line (speed, tokens) unchanged |
| 4 | AIAD Repository: proposed patch | `aiad/apps/web/components/Repository.tsx:237` | model-written explanation and diff | partly: `route.model_id` badge | yes, `route.model_id` | chip "AI" on a valid proposal; model badge removed |
| 5 | AIAD Requests: detail "Answer" | `aiad/apps/web/components/Requests.tsx:180` | stored answer JSON | no (the log rows name the model) | yes, `model`, `model_path` | chip "AI" when the stored result is `ok` |
| 6 | Orchestrator desk: "Explain with local AI" on an idea | `mia/orchestrator/dashboard/ideas-view.js:856` | `narrative` from AIAD | partly: `narrative_model` line, which always said "local" even when a CLI provider answered | yes, `narrative_model` (`ideas/router.py:280`) | chip "AI"; the model line is no longer rendered |

Unlabelled before (no "AI" word next to the text): **6 of 6** (four showed a model name, one only "Local model", one nothing).

## AI fields with no screen today (checked, nothing to label)

| Source | Field | Consumer |
|---|---|---|
| Athena `ai_orchestrator/skills/news_consolidate.py:13` | `summary` (`/news/consolidated`) | `lib/api-client.js getConsolidatedNews`, not called by any page |
| Athena `skills/news_deep_dive.py:13` | `aiSummary` (`/stocks/{t}/deep-dive`) | `getStockDeepDive`, not called by any page |
| Athena `skills/portfolio_analysis.py:67` | `holdingInsights[].aiCommentary` | `getZerodhaPortfolioAnalysis`, not called by any page |
| Athena `skills/finance_forecast_explain.py:12`, `finance_allocation_explain.py:11` | `explanation` | finance pages do not render it |
| Orchestrator `api.py:1553` `/explanation/{id}/ai` (`model`, `provider: "AIAD"`) and `/ai-validations` | explanation, validations | API only; no dashboard caller |

If any of these gets a screen, it must use the app's AI chip.

## Checked and correctly without the chip

- Market insight "AI top picks" were already renamed to rule matches (`AtmSignalsTable.jsx:11`, `SignalRadarTab.jsx:12`).
- Athena news `aiPreview` / `aiAnalysis` are deterministic (`market_feed.py:766` `model: "NOT_RUN"`, `:1046` `model: None`);
  `NewsCard.jsx` is not mounted.
- Research lab and the research drawer/panel show retrieval only (`grounded_research.py:92`: "No LLM-generated figures").
- Stock decision panel `envelope.explanation` is rule text (`technical_decision_service.py:439`).
- AIAD Market analytics ("Computed by code ... never by a model"), Overview, Knowledge, History, Storage, Registry, Admission.

## Tests

- AIAD: `aiad/tests/test_web_ai_labels.py` (source checks: shared chip text/tooltip, chip at each of the 5 surfaces,
  model badges gone, non-AI components and analytics without it). The web app has no JS runner; `tsc --noEmit` and a
  `renderToStaticMarkup` of `AiChip` were run once in a scratch copy against the installed modules.
- MIA client: `tests/ai-chip.test.jsx` (render; DaySummary and NewsCard without it).
- Orchestrator: `mia/tests/test_ai_chip.js` (fake document; narrative has the chip, review lines and the error do not).
