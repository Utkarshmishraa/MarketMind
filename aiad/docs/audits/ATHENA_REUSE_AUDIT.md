# Athena reuse audit

Date: 3 October 2026. Source: local `D:\Projects\athena`. Static inspection only; Athena was not imported, started, modified, or tested. Existing tests are evidence of coverage intent, not evidence of a passing run. No secrets or data stores were opened.

## Findings

Paths below are relative to Athena. No candidate presently qualifies for REUSE_AS_IS: extraction, independent tests, or security changes are needed.

| Candidate and evidence | Classification | Recommendation |
| --- | --- | --- |
| `app/ai/src/services/ollama_client.py`: `generate`, `generate_json`, `/api/tags`, `/api/ps`, `_record_telemetry`, `_record_usage` | EXTRACT_AND_GENERALIZE | Retain endpoint and timing concepts, rework transport into injected instance configuration. Remove market prompts, import-time default resolution, repository-relative JSON stores, implicit startup, and fixed GPU-layer/residency defaults. Preserve typed errors instead of empty-string/offline fallbacks. JSON mode still requires schema validation. |
| `app/ai/src/services/hardware.py`: `detect_gpu`, `gpu_utilization`, `GpuSampler`, `AI_RUNTIME = configure_ai_runtime()` | REIMPLEMENT | Reads only the first NVIDIA device, mutates environment and probes at import, sets GPU layers to 99, and selects fixed Qwen names from total VRAM. New detector must report CPU/RAM, all GPUs, free resources, runtime environment, provenance, and unknown values without side effects. Sampling pattern is useful but subprocess polling every 0.2 seconds should be measured. |
| `app/ai/src/services/ai_runtime_manager.py`: profile candidates, `resolve_model`, `runtime_report` | REIMPLEMENT | Fixed model lists and market task profiles; may return a preferred name even when absent. No empirical task trust or memory admission. Use verified inventory and category evidence. |
| `app/ai/src/services/ai_orchestrator/{orchestrator,registry,intents}.py` | REIMPLEMENT | Existing registry dispatches Athena market/finance intents; it is not a measured local-model capability registry. Retain simple dispatch as a design idea, with domain-neutral schemas. |
| `app/ai/src/services/ai_orchestrator/skills/*.py` | DO_NOT_REUSE | News, holdings, allocation, and portfolio behavior belongs in Athena. Later adapters can normalize inputs without importing Athena into the core. |
| `app/ai/src/services/rag_repository.py`: shared wealth DB import, hashes, chunking, FTS flags, retry/backoff | EXTRACT_AND_GENERALIZE | Reuse incremental hashing, bounded DB waits, and FTS fallback ideas. Rebuild repository-specific schemas and source references. Current text normalization lowercases/collapses whitespace and is unsuitable for exact code snippets; preserve raw source and hash bytes. Its 64-dimensional vector setting does not establish a suitable code embedding system. |
| `app/ai/src/services/wealth_db.py`: `connect_db`, `apply_preferred_sqlite_pragmas` | EXTRACT_AND_GENERALIZE | Small connection factory and bounded busy-timeout/WAL fallback patterns are useful. Remove wealth/news paths and schema globals; migrations and lifecycle belong to AIAD. Test Windows locking and filesystem fallback. |
| `app/ai/src/services/platform_service.py` | EXTRACT_AND_GENERALIZE | Inject data root rather than `parents[4]`; separate pure resolution from directory creation. Use orchestrator-owned OS app-data storage, not an attached repo. WSL/Windows paths need explicit handling. |
| `app/ai/src/app_factory.py`: lifespan/preload; `controllers/news_controller.py`, `controllers/prices_controller.py`: StreamingResponse | REIMPLEMENT | Use FastAPI lifecycle/SSE concepts, but not Athena services, global settings, or market events. A task event stream must have cancellation and replay IDs. SSE here does not prove token streaming from Ollama. |
| Core settings and logging | REIMPLEMENT | Athena configuration combines market and runtime concerns. AIAD requires restrictive policy composition, redaction before all sinks, and safe diagnostics. Logging alone is not a credential boundary. |
| `app/ai/src/services/mcp_sse_client.py` | DO_NOT_REUSE | MCP is deferred; no immediate requirement justifies extraction. |
| Zerodha, market persistence, indicator and signal services | DO_NOT_REUSE | Host applications own these functions and trading controls. Core must have no broker credential or execution dependency. |
| `tests/test_gpu_telemetry.py`, `test_ai_runtime_manager.py`, `test_ai_orchestrator_contracts.py`, `test_rag_repository*.py`, `test_db_path_resolution.py` | EXTRACT_AND_GENERALIZE | Translate useful fixtures/assertions into isolated AIAD tests. Tests import app services and may trigger side effects; do not copy entire harness. Existing GPU usage test passes a model list but asserts a single-model string, which needs review before reuse. |

## Migration decision

Build clean contracts first. Extract only small helpers after dependency and test review; record source provenance and licensing before copying code. Never add Athena as an AIAD dependency. Keep existing Athena inference operational until a separately authorized adapter migration. No live health or capability claim can be made from source inspection.

## Audit limitations

This is a focused reuse audit covering runtime, orchestration, retrieval, persistence, transport, and relevant test entry points; it is not a complete security audit of Athena. Retry/timeout patterns exist, but safe agent-tool execution, SecretBroker, CloudGateway, measured capability trust, and WSL resource admission were not established by the inspected implementations. Chroma directory configuration exists; that does not establish a tested embedding retrieval pipeline.

## Second pass: what the owner asked to leverage (Claude, 3 October 2026)

The owner noted that most AI code already lives in Athena and asked whether it can be leveraged. Re-inspected read-only (no Athena file was modified, run, or imported), focused on what AIAD is building now.

**Finding.** Athena's generic AI layer is thin and static: an Ollama client, a hard-coded profile-to-model table (`ai_runtime_manager.py`), a 14-line intent dispatcher (`ai_orchestrator/`), and a hardware helper. There is no capability evidence store, trust model, router, agent loop or retrieval-for-code. The large modules (ticker intelligence ~3.4k lines, position intelligence, portfolio, news, regime, calibration) are market-domain logic. They belong on Athena's side as the consumer of AIAD's future API (AI-063/064), not inside the orchestrator. This confirms the original audit: no REUSE_AS_IS.

**Extracted and generalized (ideas, not code):**

| Athena source | What AIAD took | How it differs |
| --- | --- | --- |
| `hardware.GpuSampler` | `hardware/sampler.py`: peak VRAM and utilization measured during a run, stored in observations | Uses AIAD's bounded, env-isolated runner; 0.5 s default interval (Athena polls every 0.2 s, spawning `nvidia-smi` each time); unknown stays NULL; sampling failure never breaks a run |
| `ollama_client._build_options` / `preload_model` | Optional `runtime_options` passthrough (`num_gpu`, `num_ctx`, `num_batch`, `num_thread`, `keep_alive`) | Whitelisted keys only; off by default |
| `ollama_client._record_usage` | Already covered by `capability_observations` (per run, in SQLite) | Not a global JSON snapshot behind a lock |

**Explained a measured problem.** Athena sends `num_gpu`, `num_ctx` and `num_batch` on every request. AIAD's first runs sent none of them, so Ollama reloaded the shared model with different placement (100% to 70% in VRAM on the RTX 2060). To share one resident model without forcing reloads, both applications must send identical runtime options, or use separate model instances. AIAD now supports passing those options; matching Athena's exact values is a configuration decision for the owner, not something AIAD guesses.

**Deliberately not reused:** `_start_ollama_if_needed` (AIAD never starts Ollama), the global usage snapshot, and fixed `qwen3:8b`-first candidate lists (model choice is driven by installed inventory and earned evidence).

**Where Athena benefits from AIAD instead (future, separately authorized):** replacing the static runtime manager with AIAD's measured routing, and consuming the reasoning API through the market plugin. No Athena change was made or proposed in this PR.
