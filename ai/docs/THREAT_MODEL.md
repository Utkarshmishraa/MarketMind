# Threat model and release gates

Proposal, 3 October 2026. Assets: provider credentials, private source/attachments, OS resources, user changes, cloud budgets and host trading controls. Untrusted inputs: repository code/config/instructions, model output, attachments, tool stdout, web content and external plugins.

Trust boundaries: browser → authenticated local API; task policy → model context; backend → repository tool worker; context → separately isolated gateway; gateway → provider. Credential store is reachable only by gateway identity. Local inference is credential-free.

| Threat | Required control | Adversarial acceptance test |
| --- | --- | --- |
| Repository/model asks for credentials or changes policy | Typed capability API, immutable backend effective policy, no credential retrieval tool | Injection in source/upload cannot fetch keys, change privacy, or grant tools |
| Build prints environment or reads account keyring | Explicit child environment plus enforceable OS worker isolation; separate gateway identity | Hostile subprocess cannot read keys via env, files, keyring or IPC |
| Secrets in exceptions, headers, cookies, logs | Redact at every sink, bounded normalized errors, no raw request dumping | Synthetic credential markers absent from prompts, logs, diagnostics and UI |
| Sensitive file reaches model/cloud | Canonical path checks, sensitive exclusions, retrieval manifest, redacted gateway recheck | `.env`, private keys, nested paths and rename/symlink tricks remain blocked |
| Malicious archive/extractor | Quotas, isolated extraction, traversal/link/device rejection, no repo destinations | Absolute paths, `..`, links and decompression bombs fail safely |
| Local Ollama routes to cloud | Verified downloaded-model allowlist and tested runtime/egress restrictions | Cloud-backed model identifiers cannot execute in LOCAL_ONLY |
| Project weakens global policy | Restrictive merge, separately authorized relaxation | Repo config cannot enable cloud/network or expand roots |
| Malicious website reaches local server | Loopback binding, session token, host/origin checks, restricted CORS | Unauthorized/cross-origin requests cannot create tasks or approve escalation |
| Approval replay or package swap | Bind approval to manifest hash, policy, provider, expiry and one-use record | Changed snippet/provider/context requires fresh approval; reuse fails |
| Tool escapes scope/network | Structured operations, canonical roots, grants, sandbox network/filesystem restrictions | Junction/path escape and unrestricted shell/network proposals denied |
| Worker exhausts hardware or ignores STOP | Resource admission, quotas, deadlines, process-tree teardown | Busy/OOM planning rejects safely; cancellation reports actual stopped state |
| Concurrent edits overwrite user work | Single owner, scope leases and source-hash write preconditions | Stale patch rejected; unrelated modifications preserved |
| Plugin imports credentials or broker tools | Bundled trusted plugins only initially; no external plugin execution | Plugin API exposes neither secrets nor trade execution |

Environment allowlisting is necessary but insufficient: same-account code may still access credentials in that account's secure store. Do not claim a secure gateway merely because it is a different process. Determine a practical restricted worker identity/container/VM boundary for Windows and WSL; unsupported isolation means arbitrary project execution with real paid keys stays disabled.

Start Phase 1 without credentials: loopback/session protection, safe diagnostic logging, sensitive-path policy, bounded discovery and explicit process environments. Phase 4 release gate requires verified secret storage and worker/gateway isolation plus all adversarial tests before real keys. Phase 5 gate additionally requires approval integrity, budget reservations, redacted context manifests and provider-specific timeout/cancellation tests. Failed cloud calls preserve local findings; retries are bounded and never bypass authorization.

Residual risks: redaction cannot detect every secret; summaries may retain sensitive facts; third-party tools can be hostile; memory estimates are uncertain; cancellation may close a request before inference finishes. Reduce context, retain provenance, enforce boundaries, and report limitations. No claim of complete prompt-injection prevention is made.
