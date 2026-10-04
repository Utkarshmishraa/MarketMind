# Phase 0 — AI / Model / Runtime Audit

Date: 2026-08-03 · Status: In Progress

This audit records the current local-AI runtime posture without changing
application behavior. Findings are limited to code paths visible in the working
tree.

---

## 1. Findings

### A-01 — Ollama is local-first with soft offline fallback, but not health-gated

**Severity:** Medium

`app/ai/src/services/ollama_client.py` treats Ollama as an optional local
dependency. `generate()` and `generate_json()` return empty/fallback payloads when
the server is unavailable, which preserves app usability but also means the
runtime can silently degrade if the model server is down.

**Evidence:**

- `is_available()` probes `GET /api/tags` with a short timeout.
- `generate()` and `generate_json()` swallow transport/HTTP failures and return
  `""` or `{}`.
- `summarise_news()` emits a static fallback summary when Ollama is offline.

**Runtime impact:**

- Users keep a usable UI when Ollama is down.
- The system can hide model unavailability unless the caller inspects a separate
  status surface.

**Confidence:** High

**Type:** Observed from source

**Status:** Confirmed

**Follow-up:** expose a first-class runtime health field in the AI status API so
the UI can distinguish `offline fallback` from `model returned empty text`.

### A-02 — Model selection is task-aware, but the installed-model cache can go stale

**Severity:** Medium

`app/ai/src/services/ai_runtime_manager.py` selects models by task/profile and
falls back to candidate names when nothing is installed. However,
`list_installed_models()` is cached with `lru_cache(maxsize=1)`, so the installed
model list does not automatically refresh after new local models are pulled unless
the process restarts.

**Evidence:**

- `resolve_model()` prefers installed models when available.
- `list_installed_models()` is memoized at process scope.
- `runtime_report()` and `ollama_client._DEFAULT_MODEL` depend on that cached
model inventory.

**Runtime impact:**

- Newly installed models may not be selected until restart.
- Runtime reports can lag behind actual local model availability.

**Confidence:** High

**Type:** Observed from source

**Status:** Confirmed

**Follow-up:** add an explicit cache refresh path or a short TTL for model
inventory so runtime selection reflects new installs without restart.

### A-03 — GPU detection is basic and may misclassify non-NVIDIA systems as CPU-only

**Severity:** Low

`app/ai/src/services/hardware.py` uses `nvidia-smi` as the sole GPU detector.
This is sufficient for NVIDIA/CUDA hosts, but it does not detect ROCm, Intel, or
Apple acceleration backends and therefore reports `cpu` for those systems.

**Evidence:**

- `detect_gpu()` returns available only when `nvidia-smi` is found.
- `get_capabilities()` maps that result directly into `recommendedExecution`.
- The AI runtime docs and config assume CUDA-first operation.

**Runtime impact:**

- On supported non-NVIDIA systems, the product reports CPU-only capability even
if a different accelerator is present.
- The report is accurate for the current NVIDIA-centric deployment contract but
is not portable across alternative hardware.

**Confidence:** Medium

**Type:** Inferred from the hardware probe implementation

**Status:** Confirmed

**Follow-up:** keep the current behavior for this deployment contract, but record
the accelerator limitation explicitly in runtime status/docs so it is not mistaken
for full hardware discovery.

---

## 2. Positive controls preserved

- Ollama calls are guarded with timeouts and offline-safe fallbacks.
- GPU telemetry is sampled around generations and persisted for later inspection.
- The AI orchestrator routes work through a capability registry instead of ad-hoc
LLM calls scattered across services.
- The runtime retains a clear local-first contract with no cloud AI API usage in
the inspected path.

---

## 3. Next checks

1. Audit the AI status endpoint and client consumption path to ensure offline
fallback vs live-model success is surfaced distinctly.
2. Measure whether the cached model inventory needs invalidation on model pulls.
3. Expand this audit with a small runtime matrix: CUDA present, CUDA absent, and
Ollama absent.