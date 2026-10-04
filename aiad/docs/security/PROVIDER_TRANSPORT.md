# Provider transport: Claude (subscription first) and Codex

Status: PROPOSED by Claude, 3 October 2026. Answers open question 1 of [SECRETBROKER_DESIGN.md](SECRETBROKER_DESIGN.md). Documentation of verified facts and required steps; **no provider adapter is implemented and no credential is enabled in AIAD.** `paid_credentials` and `paid_execution` remain blocked in `docs/governance/GATES.json`. Terms below are summarized from the sources linked; this is not legal advice, and where wording leaves room for interpretation it is flagged.

## 1. Claude via the owner's subscription

### What the official terms say (primary source)

From Anthropic's [Claude Code legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance), retrieved 3 October 2026:

- OAuth sign-in is "intended exclusively for purchasers of Claude Free, Pro, Max, Team, and Enterprise subscription plans" for ordinary use of Claude Code and other native Anthropic applications.
- Developers building products or services that use Claude, including via the Agent SDK, "should use API key authentication". Anthropic does not permit third-party developers to route requests through Free/Pro/Max credentials on behalf of their users, and developers "may not collect, store, or intermediate Claude.ai credentials or session tokens"; sign-in must complete through Anthropic's own flow.
- The page does not restrict "an end user from signing in to the unmodified Claude Code binary with their own Claude subscription".
- Plan usage limits "assume ordinary, individual usage".

### Interpretation for AIAD (flagged, not settled)

AIAD is a single-owner local tool. The least risky reading: AIAD may invoke the **unmodified** `claude` binary that the **owner has signed in themselves**, for the owner's own work, and AIAD must never read, copy, store, forward or log the subscription token or session. That keeps AIAD outside "collect, store, or intermediate". Residual ambiguity: whether an orchestrator that schedules many automated `claude -p` calls on a subscription is still "ordinary, individual usage" or an "intermediary". Heavy, automated, or multi-user use, or any wish to ship AIAD to others, requires API-key auth (Claude Console) instead. **The owner should decide on this with Anthropic's terms in hand (or ask Anthropic via their contact page); AIAD will default to low-volume, owner-approved escalations only.**

### Verified CLI facts (bundled Claude Code 2.1.286, `--help` read locally)

- The Claude desktop app bundles the CLI; it is not on PATH. **The desktop app is an MSIX package, so its AppData is redirected.** Processes started by the app see it at `%APPDATA%\Claude\claude-code\<version>\<build>\claude.exe`, but an ordinary terminal does not (that folder does not exist for it, verified on this host). The real location is `%LOCALAPPDATA%\Packages\Claude_<publisher-hash>\LocalCache\Roaming\Claude\claude-code\<version>\<build>\claude.exe`. The path changes with versions, so AIAD must discover it (including the package folder), not hard-code it, and must treat a missing CLI as an actionable error. The same redirection means a CLI login made by the app and one made in a terminal may live in different stores.
- Non-interactive: `-p/--print`, `--output-format json|stream-json`, `--json-schema`, `--no-session-persistence`, `--system-prompt`, `--model`, `--max-budget-usd` (API calls only), `--tools ""` to disable all tools.
- `--restricted`: removes code-running tools and WebFetch, ignores user/project settings, confines file tools to the working directories. Suited to advisory escalation with no project execution.
- **`--bare` cannot be used with a subscription**: it reads only `ANTHROPIC_API_KEY`/`apiKeyHelper` and never OAuth or keychain.
- `-p` skips the workspace trust dialog, so it must only run in a directory the gateway controls (an empty or package-only working directory), never in an arbitrary project folder.
- `claude auth` and `claude setup-token` manage authentication. `setup-token` creates a long-lived token for non-interactive use; its handling is credential-sensitive and must go through the SecretBroker design, not around it.

### Recommended call shape (for AI-037, after gate G1)

Run from a gateway-controlled empty working directory, with an allowlisted environment (no `ANTHROPIC_API_KEY`, no inherited session tokens), `-p <prompt from the approved package> --output-format json --no-session-persistence --restricted --tools "" --strict-mcp-config --disable-slash-commands --model <configured>`; parse the single JSON result (`is_error`, `result`, `usage`, `total_cost_usd`, `duration_ms`); bound with a timeout and kill the process tree on cancel.

### Spike result (actual)

A single synthetic prompt ("Reply with exactly the single word: OK"; no repo context, empty working directory, minimal environment) was run through the unmodified CLI on 3 October 2026. Observed:

- The call completed in about 1 second with exit code 1 and a well-formed JSON result: `type=result`, `is_error=true`, `result="Not logged in · Please run /login"`, zero tokens, zero cost.
- Therefore mechanics are confirmed (binary discovery, flags accepted, JSON shape, exit code semantics, no network needed to report the auth state), but **no model call was made** because the standalone CLI has no login of its own. The desktop app supplies authentication to its own session through the process environment; that is not available to a separately launched CLI and was deliberately not copied across. Copying a session token into another process would be exactly the credential intermediation the terms prohibit and would defeat the isolation design.
- Environment finding: the AIAD child-environment allowlist (`security/env.py`) is too narrow for this client (it also needs `APPDATA`, `LOCALAPPDATA`, `USERPROFILE`/`HOME`), so the gateway needs its own named env profile, still allowlisted and still without credential variables.

### Spike round 2: API key, run by the owner (actual)

The owner ran a user-side script (hidden key prompt; key held only in memory and one child process, never written to disk, never shown to Claude) against the unmodified bundled CLI with `--bare` (API-key-only mode), `--restricted`, no tools, no session persistence, a $0.05 spend cap, model Haiku 4.5, one synthetic prompt, empty working directory. Observed:

- The CLI was found only at the MSIX package path, confirming the redirection finding above.
- Exit code 1, `is_error=true`, `result="Credit balance is too low"`, 725 ms, zero tokens, zero cost.
- This shows the request reached Anthropic's API and was refused on **billing**, not authentication. **No model call has succeeded yet.** The Anthropic API (Console) bills separately from a Claude subscription, so the owner must add API credit before this route works.
- The `--bare` flag and API-key environment injection behaved as designed: the key is supplied only to the child process, which matches the gateway design (key never in AIAD's own environment or files).

Remaining to confirm the happy path: add API credit, rerun the same script, expect `is_error=false` and a one-word result with token counts and cost.

### Steps required to try the subscription (owner action first)

1. **Owner signs in the CLI through Anthropic's own flow** in a normal terminal, using the bundled binary (for example `claude auth login` or `/login` in an interactive `claude` session). AIAD cannot and must not do this for the owner. This creates the CLI's own credential store in the owner's profile.
2. Owner confirms the interpretation in "Interpretation for AIAD" and the intended usage volume.
3. Owner tells Claude to rerun the one-prompt spike. Expected: `is_error=false`, a one-word result, token usage, and a cost field (informational on subscriptions).
4. Only then plan AI-037, and only behind G1 and G2 in the SecretBroker design. Note for G1: the CLI's stored login is a same-user secret; project code must never run as the same user on that machine (isolated EXECUTION per section 3 of the design).

## 2. Codex: what needs to be done

Sources: OpenAI Codex docs, [authentication](https://learn.chatgpt.com/docs/auth) and [non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode.md) (the old developers.openai.com URLs redirect there), retrieved 3 October 2026.

Verified facts:
- Two sign-in paths: ChatGPT sign-in (browser OAuth) or an API key. For programmatic/CI use the docs **explicitly recommend API keys**; ChatGPT-login automation is described as requiring Enterprise workspace provisioning and explicit access-token permissions.
- Credentials are cached in `~/.codex/auth.json` or the OS credential store, chosen by `cli_auth_credentials_store` (`file`, `keyring`, `auto`, `ephemeral`). The docs say to treat `auth.json` like a password.
- Non-interactive: `codex exec "<prompt>"` or `codex exec -` (stdin as prompt); final message on stdout, progress on stderr; `--json` event stream; `--output-schema` for structured output; `-o <path>`; `--ephemeral`; `--ignore-user-config`; `--ignore-rules`. Default sandbox is read-only; `workspace-write` and `danger-full-access` are escalations. It requires a Git repository unless `--skip-git-repo-check`.
- On this machine `%USERPROFILE%\.codex` exists (the Codex app/CLI has been used) but no `codex` command is on PATH, so the transport shape was not exercised. Contents of `.codex` were not read.

Work required (all AI-036, after G1/G2, none started):

1. **Decide auth for Codex.** Because OpenAI recommends API keys for automation and restricts subscription-login automation, assume **API key** (pay-per-use) unless the owner verifies that personal ChatGPT-plan automation is permitted for their plan. This has a billing consequence the owner must accept explicitly. Record the decision.
2. **Locate or install the Codex CLI** (owner decision; AIAD never installs executables on its own). Pin a version; discover the path like the Claude binary.
3. **Isolation first.** `~/.codex/auth.json` or the OS keyring is same-user readable, so Codex must be run only by the CloudGateway, and project code must never share that user (SECRETBROKER_DESIGN section 3). Prefer `ephemeral` credential storage plus a key injected by the gateway per call, or keyring accessible only to the gateway identity; whichever is chosen must pass the G1 isolation test.
4. **Call shape:** `codex exec - --json --output-schema <schema> --ephemeral --ignore-user-config --sandbox read-only` from a gateway-controlled working directory containing only the approved package (it must be a Git repo or use `--skip-git-repo-check` in that controlled directory). Never `danger-full-access`. Escalation returns advice or a patch for AIAD to validate; Codex never edits the user's repository directly.
5. **Adapter contract tests** against a stub: JSON event parsing, timeout and cancel (kill process tree), error normalization, usage accounting, redaction of any echoed content.
6. **Budget and approvals:** same CloudApproval/budget path as Claude; separate provider ledger.

## 3. Immediate next steps and ownership

| Step | Owner | Blocks |
| --- | --- | --- |
| Sign the Claude CLI in via Anthropic's flow; confirm usage interpretation | Project owner | Claude spike round 2 |
| Rerun the one-prompt spike | Claude | needs the sign-in above |
| Review SECRETBROKER_DESIGN and this document | Codex, then owner | AI-031/035/036/037 |
| Choose Codex auth (API key vs verified plan) and CLI installation | Project owner | AI-036 |
| Configure a dedicated isolated WSL distro and run the isolation test | Codex implements, Claude reviews | G1 |
| Add a named gateway env profile (allowlist, no credentials) | Codex (AI-032 follow-up) | AI-035 |
