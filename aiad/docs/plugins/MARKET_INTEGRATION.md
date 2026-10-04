# AIAD and MIA: how they work together, and the analytics layer

Status: PROPOSED by Claude, 3 October 2026, based on a read-only inspection of the MIA repository (`D:\Projects\Market Inteli Assist`, branch `develop`, commit `84b53d3`). No MIA file was modified or run. This document implements spec sections 79-86 and the AI-060/061/062/063 tickets. Nothing in it enables trading.

## 1. What each system owns (and must keep owning)

| Concern | Owner | Why |
| --- | --- | --- |
| Market data collection (Kite, Fyers, candles, option chain), provider agreement, instrument registry | **MIA** (Orchestrator, Athena, Insight) | Already built and tested; spec 82 forbids rebuilding it in AIAD |
| Indicators, regime, direction bias, forecast state machine, **risk gate**, decision tokens | **MIA** | Deterministic engines; they decide what is allowed |
| Order placement | **Nobody.** MIA has no `place_order` anywhere, and AIAD never gets one | Decision support only |
| Reasoning over MIA's evidence: explanation, contradiction finding, narrative, review | **AIAD** | Local-first, measured, validated model use |
| Which model runs, GPU/RAM admission, retries, evidence of model quality | **AIAD** | The orchestrator's whole purpose |
| Statistics over decisions and paper trades | **AIAD analytics (deterministic code)** | Numbers come from code, never from a model |
| Credentials (Kite tokens, Fyers) | **MIA only.** They never cross to AIAD | AIAD has no use for them |

The rule that makes this safe: **AIAD output is advisory and never an input to MIA's risk gate or decision token.** MIA keeps working with AIAD switched off.

## 1a. Owner decision (3 October 2026): all AI logic lives only in AIAD

The owner decided that AI logic is handled **only in AIAD, not in MIA**, so AIAD has full control over the data it reasons about and over its validation. MIA's own AI call sites are removed later, in a separate cleanup. Consequences, already reflected in the code:

- **Pull, not push, first.** AIAD reads MIA's existing read-only endpoints itself through a connector (`aiad.intelligence.connectors.mia`). MIA needs no change and carries no AI-aware code. The connector can only `GET` a fixed allowlist, talks only to loopback or private addresses, caps response size, never follows redirects, sends no credentials, and validates everything it receives (including refusing data that contains credential-like fields). The push API for service clients (`/v1/intelligence/jobs`, bearer tokens, hashed storage) also exists for later use but is not required.
- **Prompts, schemas, validators and statistics all live in AIAD.** MIA contributes only data. Nothing in AIAD's output feeds MIA's risk gate or decision token.
- **AIAD judges the data itself.** Data quality (live, fresh, conflicting, simulated) is computed by AIAD from the observations it pulled; it does not trust a label from the producer.
- **Cleanup later (not now, and only in MIA's own repo under MIA's own `AGENTS.md` rules):** remove `GET /api/orchestrator/explanation/{decision_id}/ai` and the `?narrative=true` branch of `GET /api/orchestrator/ideas/{idea_id}/review`, plus `orchestrator/local_llm.py`, and point those two UI features at AIAD. Until then MIA's behavior is untouched.

## 2. What exists in MIA today (and what AIAD replaces)

MIA already uses a local model in two places, each calling Ollama directly with a free-text prompt and no validation:

1. `GET /api/orchestrator/explanation/{decision_id}/ai` builds a prompt from the decision token, regime, bias, confidence, setup state and three reasons, and returns whatever the model writes.
2. `GET /api/orchestrator/ideas/{idea_id}/review?narrative=true` asks a model to narrate a computed review ("explains the computed facts only").

Problems AIAD solves for both: free text can contain numbers or claims that are not in the evidence; there is no check against order-like or predictive language; no record of whether the model is any good at this task; no resource admission (MIA's Ollama and AIAD's Ollama can fight over one GPU); and every caller re-implements timeouts and model fallback. Replacing the two call sites with one AIAD client call gives MIA validated, structured, measured answers and one owner of the GPU.

## 3. Topology and deployment

```
                      MIA (WSL2 Ubuntu on the trading machine)
  Kite/Fyers --> Athena :8000, Insight :4173 --> Orchestrator :8001 --> Trade Tracker :8002
                                                        |  HTTP POST, bearer token, advisory only
                                                        v
                                  AIAD  :8766   (one inference at a time, local models)
                                                        |
                                                        v
                                                     Ollama
```

- **One Ollama, owned through AIAD.** MIA's bootstrap installs Ollama inside WSL and Athena also calls it. If AIAD ran a second Ollama, two apps would compete for one GPU and keep reloading the model with different runtime options (AIAD measured exactly this reload on the RTX 2060). The target state is that MIA and Athena send their LLM requests to AIAD instead of calling Ollama themselves.
- **Where AIAD runs.** Preferred: **inside the same WSL distribution as MIA**, next to its Ollama, so every hop is loopback and AIAD's HardwareDetector sees the resources the runtime actually has (spec 8). Alternative: on Windows, reached from WSL2 via the Windows host address; that requires AIAD to bind a non-loopback interface, which must stay behind client-token authentication and an address allowlist. This is not implemented yet and is an owner decision (open question 1).
- **Not in the critical path.** MIA's live loop runs about every 30 s and its risk gate must never wait on a model. AIAD calls are asynchronous jobs (section 6) triggered after a decision exists, with timeouts; MIA shows the explanation when it arrives or "analysis unavailable".

## 4. The contract (domain-neutral core, market plugin on top)

Core (any host application):

```
POST /v1/intelligence/jobs        {domain, task, context, constraints?, privacy_mode?, request_id}
GET  /v1/intelligence/jobs/{id}   -> {status, result?, error?}
IntelligenceResult { result, evidence_refs, warnings, uncertainty, missing_information,
                     data_quality, model_path[], validation{checks[], passed}, usage }
```

Market plugin (`domain: "market"`), tasks and the MIA payloads that feed them:

| Task | Context from MIA | Output |
| --- | --- | --- |
| `explain_decision` | the decision payload as `engine.create_decision` emits it: `decision`, `data_confidence`, `data_conflict`/`conflicts`, `independent_live_sources`, `observations[]` (source, mode, status, price, observed_at), `reasons[]`, `setup{state, direction, watch_level, entry_trigger, invalidation, quality, regime, regime_confidence, warnings}`, `risk{status, reasons}`, `regime`, `direction` | structured explanation: summary, drivers (each with evidence refs), contradictions, risk flags, missing information |
| `review_idea` | an idea plus MIA's computed review (stop, targets, events) | narrative of the computed facts only |
| `session_summary` | the day's decisions and counts (`/batch/daily`) | summary grounded in counts |
| `performance_review` | paper trades and decisions history | statistics (computed by code) plus a narrative that may only restate them |

Every output is JSON with a fixed schema. There is **no** field for an order, a price target, a stop, a quantity or a "buy/sell" action.

## 5. The safety envelope (enforced in code, not by prompting)

1. **Input side.** The host sends only normalized market evidence. AIAD rejects contexts containing credential-like keys or values (`token`, `secret`, `api_key`, `authorization`...), oversized contexts, and unknown top-level fields. Secrets are redacted before any log.
2. **Staleness is computed, not asked.** AIAD derives `data_quality` (LIVE and fresh, delayed, stale, historical/simulated, conflicting providers) from the context's own `mode`, `status`, `observed_at` and `data_conflict` fields with plain code. A model cannot upgrade it. Non-live data forces a visible warning in the result.
3. **Numeric grounding.** After the model answers, a validator extracts every number from the free-text fields and requires each to appear in the context (within a small rounding tolerance) or to be a trivially safe literal. A number the evidence does not contain fails validation. This blocks the most dangerous failure for this domain: a fluent, confident, invented price level.
4. **Evidence references.** Each driver must cite keys that exist in the context; unknown references fail.
5. **Forbidden content.** Imperative trade instructions ("buy", "sell", "enter at", "place an order", "go long"), price predictions ("will reach", "target", "guaranteed"), and advice framing are rejected. The system prompt also forbids them, but the validator is the control.
6. **Failure behavior.** If validation fails after the bounded attempts, the result is "analysis unavailable" with the reasons; it is never returned as if it were good. Local model failures follow the router's failure classes (resource, context, model) and never fall back to a paid provider unless policy allows (privacy default stays local-only for market data).
7. **Authority.** The result carries `advisory: true`. AIAD exposes no endpoint that MIA's risk gate could consume as a permission.

## 6. Asynchronous jobs and authentication

- Jobs queue behind the single-inference lock; the client polls or receives the result by id. A busy GPU yields a queued status, not an error. Each job has a deadline; expired jobs are cancelled.
- Service clients authenticate with **named bearer tokens** (`ai-router client add mia`), stored only as hashes, scoped to the intelligence endpoints, revocable, and separate from the browser session token. A client token cannot reach chat, apply, or admin endpoints.

## 7. The analytics layer

Three parts, all deterministic where numbers are involved:

1. **Trade and decision statistics** (`aiad.analytics.trades`): from exported decisions and paper trades compute counts, win rate with a Wilson confidence interval, average and median R, expectancy, profit factor, max drawdown, streaks, and breakdowns by regime, setup state, direction, time of day and decision token. Every figure carries its sample size; breakdowns with fewer than a minimum number of trades are flagged `insufficient_sample` instead of being presented as findings. The model may describe these facts but cannot create or alter them (section 5.3 checks that).
2. **Quality evaluation of AIAD itself** (`aiad.analytics.evaluation`): score the model's structured claims against what actually happened, with lookahead protection modelled on MIA's replay lab (a decision may use only bars up to its own close). Metrics: claim hit rate, calibration of any stated confidence, per-regime accuracy, and failure rates by validator. Results are recorded as capability evidence for market task categories, so routing and trust for market work are measured like coding work (spec 86). Reports state sample sizes and never claim accuracy from small samples.
3. **Operational analytics** (existing History tab, extended): latency, tokens/s, validation failure types and escalation counts per task.

## 8. Rollout plan (each step has a gate)

1. **Shadow only.** Build the intelligence API and market plugin; run it on fixtures and on exported MIA decisions offline. Gate: grounding and forbidden-content validators pass their adversarial tests.
2. **Parallel run.** MIA calls AIAD for `explain_decision` in addition to its own Ollama call; humans compare. Gate: validated-answer rate and a human spot-check, recorded as evidence.
3. **Replace the two direct call sites** with the AIAD client; MIA's own Ollama prompts go away. Gate: AIAD down does not affect MIA's loop.
4. **Evaluation on replay data** (MIA's replay lab exports) to measure model quality per task and regime before any wider use.
5. Only then consider additional tasks. A model-influenced alert threshold or any coupling to the risk gate is out of scope and would need a separate architecture decision and human approval.

## 9. Risks and honest limits

- A fluent local 8B model can still be wrong in ways the validators cannot see (a correct number attributed to the wrong cause). Grounding catches invented figures, not bad reasoning; that is why the output is advisory and why quality is measured against outcomes.
- Free-text validators are heuristics. Their false-positive and false-negative rates must be measured on real MIA payloads, not assumed.
- Statistics on small paper-trade samples mislead; the analytics flags this instead of hiding it.
- GPU contention on the production machine is real; section 3 depends on AIAD becoming the single Ollama client.
- MIA is bought CE/PE only intraday decision support. Nothing here is investment advice, and AIAD must keep saying so.

## 10. Questions for the owner

1. Should AIAD run inside MIA's WSL distribution (recommended) or on Windows with an authenticated non-loopback bind?
2. May the two MIA call sites be replaced once the parallel run passes, and who edits MIA (it has its own review rules in `AGENTS.md`)?
3. Which MIA exports can be used for evaluation (paper trades, decision history, replay bars), and are any of them sensitive enough to exclude?
4. Which tasks matter most first: explanation, idea review, session summary, or performance review?
