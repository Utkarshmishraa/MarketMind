# SecretBroker and CloudGateway design (AI-030)

Status: PROPOSED by Claude, 3 October 2026. Needs independent review (Codex, then project owner) before any implementation (AI-031, AI-035). Design only; no code, no credentials. This design does not enable paid providers: `paid_credentials` and `paid_execution` stay blocked until the release gates in section 9 pass with evidence.

## 1. What actually needs protecting, and the key insight

Assets: access to Claude/Codex (subscription sessions, API keys, tokens), private source and attachments, the user's other accounts on the machine.

Key insight: **any process running as the same Windows user can read that user's secrets.** That includes Windows Credential Manager/DPAPI entries and the auth files that provider tools keep under the user profile. So "store it in Credential Manager" or "launch the provider CLI in another process" is not a boundary by itself if untrusted project code (tests, builds, npm scripts) also runs as that user. Environment allowlisting (`security/env.py`) removes accidental leakage, not deliberate reads.

Therefore the boundary has to separate **where credentials live and are used** from **where untrusted code executes**:

```
Windows host, user session (trusted)          Isolated execution environment (untrusted)
  AIAD core (API/CLI/router)  ---- typed ---->   ToolRunner EXECUTION worker
  CloudGateway + SecretBroker  tool requests     runs project tests/builds only
  credentials/provider sessions                  no credentials, no host files, no Windows interop
```

Local models, the API/UI, repository content, plugins and every tool worker receive only opaque provider names (`provider:claude`), never credentials.

## 2. Verified facts on the development host (not assumptions)

Observed read-only on 3 October 2026:
- WSL: one distro, `Ubuntu-22.04`, WSL2, `systemd=true`, default config. Windows drives are mounted (3 `drvfs` mounts) and interop is on by default. **A default WSL distro can read `/mnt/c/Users/...` and launch Windows executables, so it is not an isolation boundary.**
- `claude` and `codex` are not on PATH in the shells used here, and Docker is not installed. No claim is made about how these providers can be called non-interactively; see section 8.
- Credentials were not read, listed or touched in producing this design.

## 3. Isolation options (decision and what must be proven)

| Option | Boundary | Cost | Verdict |
| --- | --- | --- | --- |
| A. Dedicated WSL2 distro for EXECUTION workers: `[interop] enabled=false`, `[automount] enabled=false`, workspace copied/synced in, no Windows PATH, separate Linux user | WSL VM boundary; no Windows credential access if interop and automount are off | Low: no admin account, uses WSL already installed | **Recommended primary** |
| B. Separate low-privilege Windows account for workers (`CreateProcessWithLogonW`) | Different user profile and DPAPI/credential scope | Needs admin setup, password handling for that account | Fallback for native-Windows tooling |
| C. Restricted token / AppContainer / job object on same user | Reduces some access; whether it blocks DPAPI/Credential Manager must be tested, not assumed | Medium, easy to get wrong | Defense in depth only, never the sole boundary |
| D. Plain same-user subprocess with env allowlist | None against deliberate reads | Trivial | Allowed only for READ_ONLY operations that execute no project code |

**Decision (proposed):** EXECUTION operations run only in option A (or B). Until the isolation test in section 9 passes on a given machine, the EXECUTION category stays denied (as already specified in `CODEX_HANDOFF_001`), and no real credential is enabled on that machine. The test, not the design, is what lets a machine through.

## 4. Where credentials live

- Provider credentials are held and used **only by the CloudGateway process on the Windows host side**, never inside the isolated execution environment, never in `.env`, the repo, the SQLite store, logs, the browser or model context.
- Storage: Windows Credential Manager through a thin wrapper (per-user, OS-backed). If a provider's supported client already manages its own login, AIAD does not copy or read that session; the gateway only invokes the client. On WSL/Linux hosts use the OS keyring/secret service. Plaintext files are not an accepted store; environment variables are allowed only for CI/dev and are subject to the same gateway-only rule.
- `SecretBroker` API is by reference: `resolve(provider_ref) -> CredentialHandle` usable only inside the gateway process; the handle is non-serializable, redacts in `repr`, and is not returned over IPC.

## 5. CloudGateway and IPC contract

- Separate process, launched by the user/AIAD core, same Windows identity as the broker. Core talks to it over a local named pipe (Windows) or Unix socket with a per-launch random token and peer check; loopback TCP only as a fallback, never exposed beyond 127.0.0.1.
- The gateway accepts **only** an approved escalation: `{package_id, manifest_hash, provider, approval_id}`. It loads the package from AIAD-owned storage (not from the request body), recomputes the manifest hash, and refuses on mismatch.
- Gateway rechecks, independent of the core: sensitive-file policy, redaction (`[REDACTED]`), maximum context tokens, daily request/token budgets (atomic reservation before the call, reconciliation after), privacy mode (LOCAL_ONLY blocks everything; ASK_BEFORE_CLOUD requires a valid one-use approval).
- Returns: provider result, actual usage, normalized errors. Never credentials, headers, cookies or raw provider debug output.
- Audit metadata only (provider, timestamps, token counts, package hash, approval id, outcome); no prompt bodies by default.
- Timeouts, bounded retries, and cancellation propagate to the provider call; a cancelled call reports what actually stopped.

## 6. Approval integrity (ASK_BEFORE_CLOUD)

`EscalationPackage` is immutable once shown to the user. `CloudApproval` binds: package hash, project, task, provider, exact byte/token scope, policy version, expiry, one-use nonce. Any edit to snippets, provider or scope invalidates the approval. Replay of a used approval fails. The UI/CLI shows the redacted manifest the gateway will actually send.

## 7. Threat to control to test (summary; full table in `THREAT_MODEL.md`)

| Threat | Control | Adversarial test required before keys |
| --- | --- | --- |
| Hostile build/test reads credentials | Option A/B isolation; gateway on host side only | From the isolated environment: cannot read Credential Manager, user profile files, provider session files, SSH keys, or reach Windows executables; `/mnt/c` absent |
| Hostile build prints environment | Allowlisted env plus nothing sensitive present in the worker at all | Worker environment dump contains no secrets (none exist there) |
| Repo/model asks for credentials or policy change | No credential-retrieval tool exists; policy is immutable backend state | Prompt-injected file cannot cause a grant, a provider call, or a privacy-mode change |
| Package swap/replay | Manifest hash + one-use approval | Edited package and reused approval both rejected |
| Sensitive file reaches cloud | Gateway recheck | `.env`, `*.pem`, renamed/nested/symlinked variants blocked |
| Secrets in errors/logs | Redaction at every sink; normalized errors | Planted secrets absent from logs, diagnostics, UI payloads |
| Local Ollama silently routes to cloud | Model allowlist plus loopback/egress checks (already in discovery) | Cloud-tagged model refused in LOCAL_ONLY |
| Budget bypass by concurrency | Atomic reservation | Parallel calls cannot exceed the daily limit |

## 8. Open questions that must be answered with evidence (not decided here)

1. **Provider transport.** How Claude and Codex may be called non-interactively (official API with keys, or a supported CLI/SDK session) and whether that fits the user's plan and the providers' terms. Verify from official documentation and a harmless test; do not assume that installed desktop apps are callable backends. The answer decides what the broker stores. Owner: AI-036/037.
2. **Isolation proof on this machine.** Configure a dedicated WSL distro as in option A and run the section 9 test. The default `Ubuntu-22.04` distro is not acceptable for EXECUTION until reconfigured or replaced.
3. **Workspace transfer.** Copy or sync a project into the worker and return a diff, instead of mounting the Windows tree. Needs a design that preserves line endings and file modes and rejects symlink/junction escapes (ties to Stream A `PathScope`).
4. **Same-user fallback.** If neither A nor B is available on some machine, EXECUTION stays denied there and cloud stays limited to context-only escalation with approved packages and no project execution on that host.

## 9. Release gates (all required, with recorded evidence)

Gate G1, before enabling any real credential: the isolation test (section 7 first row) passes on the target machine; adversarial tests above pass; `SecretBroker` handle cannot be serialized or logged; a reviewer other than the implementer signs off.
Gate G2, before any paid execution: approval integrity tests, budget reservation tests, provider-specific timeout/cancel tests, redacted-manifest verification, and a dry run against a stub provider.
Both gates are recorded in `docs/governance/GATES.json` by the project owner; this document does not change them.

## 10. Ticket impact

- AI-031 SecretBroker implementation: scope `gateway/` or `src/aiad/gateway/`, credential-free first (stub provider), real credentials only after G1.
- AI-032/034: EXECUTION workers target the isolated environment; READ_ONLY stays in-process.
- AI-035 CloudGateway: implements sections 5 and 6 against a stub provider first.
- AI-036/037: resolve open question 1 before writing adapters.
