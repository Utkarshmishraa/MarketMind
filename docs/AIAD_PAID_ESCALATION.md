# AIAD paid-AI escalation by capability — design (T-116)

Status: **DESIGN ONLY**, proposed by Claude on 5 Oct 2026 for review (Codex, then the user). No code in this
ticket calls a paid API, stores a credential or changes a provider setting. It builds on
`aiad/docs/security/SECRETBROKER_DESIGN.md` (AI-030), `aiad/docs/security/PROVIDER_TRANSPORT.md`,
`aiad/docs/CORE_CONTRACTS.md` (EscalationPackage) and the AIAD board items AI-030 to AI-038.

## 1. Goal and non-goals

Goal: when a **capability** (for example `market/explain_decision`, `market/answer_question`, `text/generate`,
a coding task) cannot be answered well enough by local models, AIAD can offer to ask Claude or Codex — with the
smallest evidence package that answers the question, with the user's explicit approval of *that* package, within
a token budget, and with a full audit trail.

Non-goals: no automatic paid calls; no trading decisions or approvals by any model; no credential in AIAD's
database, logs, browser, environment of untrusted processes or model context; no repository-wide uploads;
no new provider beyond Claude and Codex.

## 2. Where we are today (facts, 5 Oct 2026)

- `aiad/src/aiad/providers/cli_agents.py` already calls the **unmodified** `claude` and `codex` CLIs on machines
  that opt in through `AIAD_ANALYSIS_PROVIDERS` (user decision 4 Oct: the RTX 5070 Ti analysis machine only;
  goal local-only). Only prompts built from validated, credential-free evidence are sent; each answer is labelled
  with its provider (`model_path[].location = "cloud"`). There is **no per-request approval** on that path: the
  machine-level opt-in is the approval. Local shadow answers (`AIAD_LOCAL_SHADOW=1`) are stored for comparison.
- The RTX 2060 machine runs `AIAD_ANALYSIS_PROVIDERS=local` (cloud off).
- The router (`core/router.py`) already knows an escalation provider per category and blocks with
  "paid provider not enabled" — it never calls one.
- `GATES.json`: `paid_credentials` and `paid_execution` are blocked. SecretBroker/CloudGateway are not built.

This design keeps the existing opt-in path working unchanged and adds the approved-escalation path next to it.
Section 9 proposes how the two converge.

## 3. Flow

```
host or UI request (capability)
   │
   ▼
Local first: router + admission → local attempts (bounded, validated)
   │ fails validation / refused by admission / capability marked "needs stronger model"
   ▼
EscalationPlanner (AIAD core, no network)
   ├─ builds a compact EvidencePackage (section 4) from what the local attempt already had
   ├─ estimates tokens, checks the budget (section 6), picks provider by capability (section 5)
   └─ stores the package immutably (hash) → status AWAITING_APPROVAL
   │
   ▼
User sees the exact redacted package in the AIAD UI (Requests → "Escalation") and approves or declines
   │ approval = one-use, bound to package hash + provider + token ceiling + expiry
   ▼
CloudGateway (separate process) ── SecretBroker (by reference only) ── Claude / Codex provider
   │ re-checks hash, approval, redaction, size, budget (atomic reservation), privacy mode
   ▼
Answer → validated by the same capability validator as local answers → labelled provider/model/location=cloud
   │
   ▼
Request log + escalation audit (section 8); result returned to the host as advisory, like any other
```

Hosts (MIA) never see or choose providers. A host request never waits for a human: if escalation is needed and
not pre-approved, the host gets the local `unavailable` result with `escalation: {state: "AWAITING_APPROVAL",
package_id}`; a later approval produces a new, separately logged result the host can fetch.

## 4. Compact evidence package (EvidencePackage)

Built from the *already validated* context of the request (it passed `check_context`), never from raw stores:

| Field | Content |
|---|---|
| `capability`, `task`, `precise_question` | what is asked, in one or two sentences |
| `expected`, `observed` | what a good answer must contain; why local failed (validator errors, admission reason) |
| `evidence` | the minimal fields the capability's prompt uses (for markets: the same evidence `market.build_evidence` makes, already trimmed by `market.compact`); for coding: relevant snippets with path and line range, never whole files by default |
| `attempts` | local models tried, outcomes, failure types (no prompts) |
| `limits` | max input tokens, max output tokens, deadline |
| `manifest` | list of every included item with source, byte size and SHA-256; package hash = hash of the manifest + content |
| `policy_version`, `created_at`, `expires_at` | |

Rules: redaction (`security/redact.py`) and the credential filter (`intelligence/safety.py`, kept strict) run
again on the final package; anything rejected is dropped and listed in the manifest as "withheld". The
compressor from T-118 (`knowledge/compressor.py`) may shrink retrieved passages but is never applied to numbers
the answer must cite. Size target: ≤ 4,000 input tokens for market capabilities, ≤ 12,000 for coding; above the
ceiling the planner re-retrieves more precisely, compresses, or asks the user to narrow the question — it never
silently truncates evidence the validator needs.

## 5. Provider by capability

| Capability family | Default | Why | Fallback |
|---|---|---|---|
| `market/*` explanations and questions | Claude | reasoning over evidence, careful wording | Codex |
| `text/generate` (host summaries) | Claude | prose quality | Codex |
| coding: multi-file, refactor, test generation, compiler errors | Codex | implementation | Claude |
| architecture, security review | Claude | design and threat reasoning | — (no fallback: ask the user) |

Configured per machine (not per request from a host): `AIAD_ESCALATION_PROVIDERS` maps capability families to an
ordered provider list; absent = escalation disabled. Every answer carries `provider`, `model`, `location=cloud`.

## 6. Token budget

- Per-request ceiling (input + output) set in the package; the approval shows it in tokens and, where the provider
  reports it, in money.
- Daily and monthly ceilings per provider (`AIAD_CLOUD_DAILY_TOKENS`, `AIAD_CLOUD_MONTHLY_TOKENS`, request counts).
- **Atomic reservation** in SQLite before the call (`UPDATE … WHERE used + reserved + ask <= limit`), reconciled
  with actual usage after the call; a failed or cancelled call releases the unused part. Parallel requests cannot
  overrun the budget.
- Subscription CLIs report usage but bill per plan: their limits ("usage limit reached") are treated as
  `RATE_LIMITED` (as `cli_agents.py` does today) and recorded; AIAD never retries in a loop.
- Overview shows budget used/left per provider next to the storage card.

## 7. Approval (explicit, per request)

- Default privacy mode `ASK_BEFORE_CLOUD`: every escalation needs one approval. `LOCAL_ONLY` (per machine or per
  capability) blocks escalation entirely; the planner only records that a package *would* have been offered.
- The approval screen shows: capability, question, provider, the exact redacted package (expandable), manifest,
  withheld items, token ceiling, budget left, and the local attempts that failed. Buttons: Approve once / Decline.
- `CloudApproval` = {package hash, provider, token ceiling, expiry (default 15 min), nonce, approver (local UI
  session)}; one use; any change to the package or provider invalidates it; replay fails.
- Approvals come only from the AIAD UI's own session (loopback, session token, same-origin POST). Service clients
  (MIA) cannot approve, and no text in a request, repository or model output can approve.
- No standing "always allow" in this phase. If the user later wants it, it is a separate, recorded decision per
  capability with its own budget (see section 9).

## 8. SecretBroker, CloudGateway, providers, audit

- **SecretBroker / CloudGateway:** as in `SECRETBROKER_DESIGN.md`: separate gateway process; credentials resolved
  by reference only; gateway loads the package from AIAD storage by id, recomputes the hash, rechecks policy,
  redaction, size and budget, then calls the provider. The gateway never returns credentials, headers or raw
  provider debug output.
- **Claude provider:** unmodified `claude` CLI with the owner's own login (subscription) or an API key held only
  by the gateway, per `PROVIDER_TRANSPORT.md`: `-p … --output-format json --no-session-persistence --restricted
  --tools ""`, empty working directory, allowlisted environment, timeout, process-tree kill on cancel.
- **Codex provider:** unmodified `codex exec --sandbox read-only -` from an empty directory (as `cli_agents.py`),
  no repository mounted; coding escalations receive snippets from the package, not a checkout.
- **Audit** (new table `cloud_escalations`, migrations from the Claude range): package id and hash, capability,
  provider, approval id, approver, timestamps, reserved/actual tokens, outcome, validator result, and a pointer to
  the request-log row. Package content is kept under the request-detail retention (T-159) like other evidence;
  the audit summary is kept permanently. No prompt bodies in operational logs.

## 9. Converging with today's opt-in CLI path

The current `AIAD_ANALYSIS_PROVIDERS=claude,codex,local` path on the RTX 5070 Ti is a **machine-level standing
approval** for market evidence. Proposal (needs the user's decision, not assumed here):

1. Keep it as is until the gateway exists; label it clearly in the UI ("cloud answers allowed on this machine").
2. When the gateway lands, move those calls behind it: same providers, same prompts, but with budget reservation,
   package hashing and the audit row. The standing approval becomes an explicit, recorded per-capability policy
   (`market/explain_decision: standing, ≤ N requests/day`) that the user can switch off in the UI.
3. Use the local-shadow comparison (`marketmind ai compare`, T-122) to retire cloud per capability once local
   agreement is good enough — the stated goal is local-only.

## 10. Build order (tickets, each small)

1. EvidencePackage builder + hashing + `cloud_escalations` table, **no provider** (stub only) — testable offline.
2. Approval API/UI (one-use, hash-bound) against the stub; adversarial tests: edited package, replay, wrong
   provider, expired approval, approval from a service token, prompt-injected "approve" text.
3. Budget reservation + reconciliation with concurrency tests.
4. CloudGateway process + SecretBroker by reference, still stub provider (G1 evidence: isolation test).
5. Claude/Codex adapters behind the gateway (G2: timeout/cancel/redaction/dry run), then migrate `cli_agents.py`.

Gates G1/G2 from `SECRETBROKER_DESIGN.md` §9 apply unchanged; they are recorded by the user in
`aiad/docs/governance/GATES.json`, never by an agent.

## 11. Open questions for the user

1. Is the per-request approval required on the RTX 5070 Ti as well, or does the standing market opt-in stay?
2. Daily/monthly ceilings per provider (tokens or requests)?
3. Subscription CLI vs API key for Claude (terms note in `PROVIDER_TRANSPORT.md` §1).
4. Who may approve from a phone (MIA's UI cannot approve by design; the AIAD UI is loopback-only)?
