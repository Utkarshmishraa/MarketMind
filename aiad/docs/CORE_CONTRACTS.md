# Core contracts — proposed v1

All contracts are design artifacts, not implemented APIs. Pydantic schemas should reject unknown security-sensitive fields; limits are applied by trusted backend policy. IDs are opaque. Timestamps are UTC; memory uses bytes. Failures carry safe codes/messages, never raw headers, credentials or private reasoning.

| Contract | Required semantics |
| --- | --- |
| HardwareSnapshot | Snapshot ID, timestamp, environment, inference location, CPU, RAM, GPU list, runtime features, provenance, missing metrics; CUDA driver/toolkit/runtime fields separate |
| ModelDefinition | Stable ID, provider, exact tag/digest, installed/local verification, declared and verified capabilities, quantization, context limits, memory estimate/provenance |
| ResourcePlan | Snapshot/model IDs, context/output limits, placement strategy, estimated incremental RAM/VRAM, uncertainty, reserves, admission outcome/reason, reservation ID/expiry |
| TaskRequest | Task ID, project ID, domain/category, goal, bounded context references, constraints, requested privacy mode, validator IDs; no arbitrary policy override |
| RouteDecision | Provider/model, plan, concise reason, trial/review requirement, allowed fallback; no hidden reasoning |
| ContextItem | Project/source ID, path or attachment ID, exact snippet range, source hash, sensitivity, token estimate, retrieval reason; untrusted content label |
| Provider | `health()`, `capabilities()`, `estimate(request)`, `execute(request, deadline, cancellation)`; normalized events/result/errors |
| ProviderResult | Content/structured payload, tool proposals, stop reason, token usage (actual or explicitly estimated), timings and validation status |
| ToolRequest | Typed operation, task ID, paths, structured arguments, grant ID, deadline; policy checks happen before every invocation |
| ValidationResult | Validator/version, commands or schema IDs, exit status, bounded redacted diagnostics, source/result hashes, timestamps; skipped/failed distinct |
| CapabilityObservation | Model/runtime/hardware/category key, attempt ID, validation and review outcomes, failure type, corrections, latency/usage and artifact refs |
| EscalationPackage | Task/expected/observed behavior, findings, snippets, attempts/failures, precise question, manifest and hash, provider, budgets, policy version |
| CloudApproval | Package hash, task/project/provider, exact scope, expiry, one-use authorization; edits require new approval |
| IntelligenceResult | Version, result, evidence refs, warnings, missing information, uncertainty with provenance, model path, validation and usage |
| Plugin | Domain ID/version, context schema, `normalize_context`, result schema, `validate_result`, prompt template/tool declarations; no provider credentials or independent router |

Task state machine: CREATED → PREPARING → RUNNING → VALIDATING → COMPLETED. RUNNING/VALIDATING may enter RETRY_PENDING or AWAITING_CLOUD_APPROVAL; approval returns to RUNNING. Terminal alternatives: FAILED/CANCELLED. Cancellation is accepted for every nonterminal state; remaining background work is surfaced. Durable events use monotonically increasing per-task sequence IDs for SSE replay. Restart marks interrupted execution explicitly rather than claiming completion.

Failure enum: MODEL_FAILURE, CONTEXT_FAILURE, RESOURCE_FAILURE, TOOL_FAILURE, ENVIRONMENT_FAILURE, VALIDATION_FAILURE. Preserve primary failure and supporting causes. Validation failure without enough diagnosis remains validation failure; do not automatically blame the model.

Initial route sketch: `POST /v1/tasks`, `GET /v1/tasks/{id}`, `GET /v1/tasks/{id}/events`, `POST /v1/tasks/{id}/cancel`, `POST /v1/projects`, `POST /v1/attachments`, `GET /v1/hardware`, `/v1/models`, `/v1/providers`, `/v1/health`, `POST /v1/escalations/{id}/approve`. Later `POST /v1/intelligence/analyze` shares the task service. Upload and task requests have explicit size/count/rate limits. Mutating endpoints require session authorization, project access and origin checks.

SQLite design: schema migrations; projects, tasks, task_events, attempts, models, capability_observations, files/chunks, attachments, escalations/approvals, usage reservations. Add tickets/file leases only when collaboration needs them. One connection per operation with transactions, bounded busy timeout, foreign keys, and WAL where supported. Raw prompts/logs are excluded from default telemetry; retention and deletion are explicit.
