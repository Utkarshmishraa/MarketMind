# Claude Code and Codex collaboration

## Current branch policy — owner decision, 12 Oct 2026

Only two shared Git branches are maintained: `main` and `develop`. A working tree
is the local files in a checkout; it is not a third branch. Codex and Claude work
sequentially in the same clean checkout of `develop`, coordinate before touching
the same files, and commit each verified unit directly to `develop` with explicit
paths. Do not create per-agent, per-ticket, release, backup, or testing branches.

`develop` is the integration and local verification branch. Once its accumulated
changes pass the complete release checks, open one pull request with `develop` as
the head and `main` as the base. Use a merge commit so `develop` can fast-forward
to `main` after the owner merges. The owner reviews and merges; MarketMind Update
fetches and deploys only `origin/main`. After merge, remove only temporary remote
branches whose PR is merged and whose commits are confirmed reachable from
`main` or `develop`; keep `main` and `develop`.

The worktree coordinator described below is historical and is not the current
workflow. Do not use its `init`, `claim`, `start`, `integrate`, `freeze`, or
`publish` commands for new work because they create per-task and release branches.
Existing worktrees and refs are preserved until each one's commits and uncommitted
files have been audited and either integrated or explicitly parked.

## Historical worktree-coordinator design (reference only)

This older workflow implemented the owner's two-agent mandate. Claude Code and Codex
are equal contributors. There is no third AI, new dashboard, database service,
paid orchestration service, or model download. Production services are untouched.

## Architecture and trust boundary

`scripts/collaboration.py` uses Python's standard library, Git native worktrees,
SQLite WAL transactions and OS process locks. Every worktree resolves the same
ignored `.collaboration/tasks.sqlite3` beside the primary checkout. The durable
store contains immutable task scope, acceptance, dependencies, reserved contracts,
assignment, lease, attempts, heartbeat, checkpoint SHA, validation, failures and
completion evidence. JSON exports and `docs/BOARD.md` are views/history, not locks
or the coordination source of truth. Preserve the store across restarts.

Run coordinators on **Windows**, consistently. WSL is a test executor only. The
store refuses a different OS host because Windows and Linux file locks cannot
safely be mixed. Each developer writes only its own `.worktrees/<agent>-<task>-<attempt>`.
Windows native worktree pointers are not Linux Git paths. The WSL validation
bridge creates a disposable Linux Git repo backed by read-only object alternates,
at the original exact SHA. It neither rewrites worktree pointers nor exports Git
directory overrides into fixture subprocesses.
The integration checkout has one OS lock. Kernel locks release on process death;
leftover lock files do not need deletion. Git commits and SQLite state are joined
by durable integration intents, reconciled on restart using task/SHA trailers.

These are coordination guarantees, not an OS security sandbox. Both current
clients share an OS user and owner GitHub identity; local hooks cannot distinguish
them from the owner or prevent a privileged process bypassing local rules.
GitHub reports branch protection unavailable on this private repository's current
plan (403). **Keep the repository private.** Before calling main protected,
enable a supported plan and separate least-privilege publishing credentials from
the owner's reviewer/deployment credentials. No repository settings are changed
by this implementation. The owner can inspect and merge a draft manually, but an
independent native GitHub approval requires a different PR author identity.

## Setup and operation

Use a Windows Python 3.10+ executable, Git, authenticated `gh`, and the already
installed/authenticated `claude` and `codex` CLIs on PATH. Existing subscriptions
are used; no API key is copied. Tests/builds require the existing Ubuntu-22.04
dependencies. CLI evidence is JSON; raw provider conversation is not persisted,
to avoid collecting private tool output. Structured evidence and exit failures
remain in the store; validation and supervisor logs are local and ignored.

From the repository, with the installed Python executable substituted for `python`:

```powershell
python scripts/collaboration.py init demo-20261011 --base origin/develop
python scripts/collaboration.py import-board docs/BOARD.md
python scripts/collaboration.py status
python scripts/collaboration.py export
```

Import is idempotent and puts historical rows in BACKLOG with original status
retained. It never converts old DONE/IN REVIEW work into runnable tasks. An owner
approved task is made executable only with explicit scopes, tests and criteria:

```powershell
python scripts/collaboration.py add T-example demo-20261011 --description "Describe the defect" --acceptance "Observable expected outcome" --scope path/to/code path/to/test --tests path/to/test.py --areas ops
# Or plan an imported BACKLOG row with the same named scopes/tests:
python scripts/collaboration.py plan T-123 demo-20261011 --scope path/to/code path/to/test --tests path/to/test.py --areas ops
```

Use `--dependencies T-previous`, `--contracts tracker-summary-v1`, `--priority 0`,
and optional `--assigned claude|codex`. Default assignment is either available
developer. Critical trading/config/deployment scopes require an explicit owner
approval reference with `--approval`. Path traversal, secret files and runtime
state are rejected. A task ID cannot be silently redefined; create a revision.

Interactive developers can `claim codex --task T-example`, then `start ID LEASE`;
`adopt ID LEASE NATIVE_WORKTREE` preserves an existing clean task branch. Send
`heartbeat ID LEASE` regularly, and `checkpoint ID LEASE --evidence "..."` after
explicit-path commits. An old lease cannot write state after takeover.

For supported CLI execution, run one bounded `worker claude` and `worker codex`,
or `supervise CYCLE --rounds 120 --interval 30` in a separate Windows terminal.
The deterministic supervisor starts only these two providers; it is not another
AI. No daemon, scheduled task, or provider session is automatically installed or
activated. It starts work only from the approved queue, and is quiet when empty.
Use the existing Codex CLI noninteractive execution and explicit session resume;
Claude uses print mode with structured output and file tools only, no Bash or
MCP servers. The supervisor owns commits and tests. Provider permission/usage
denials are failures, never bypassed. Do not run interactive and managed workers
for the same task at once.

## Recovery and safe failover

Lifecycle: BACKLOG → READY → CLAIMED → IN_PROGRESS → VALIDATING → COMPLETED →
INTEGRATED, with BLOCKED, FAILED, REASSIGNABLE and terminal SUPERSEDED states.
Atomic claiming checks priority, explicit assignment, integrated dependencies,
file-prefix overlap and
shared contract reservations. Unrelated work can proceed while a provider fails.

Heartbeat expiration alone never steals a task. `recover --age 300` verifies both
supervisor and provider PIDs are stopped on the same host before releasing a
managed lease. A live slow process remains owner. Interactive sessions require
`--confirm-interactive-stopped`, only after the operator actually stops them.
Dirty worktrees become BLOCKED and are preserved exactly; no stash/reset/clean.
Clean stopped work is REASSIGNABLE from its checkpoint, preserving original base
and history. Cross-provider takeover does not reuse the other provider's session.
`retry ID` requires stopped processes, clean scope-compliant work, and records the
attempt. `supersede ID --by NEW --reason ...` retires an inactive failed, blocked,
or reassignable task only after its replacement is INTEGRATED. Any extant task
worktree must be clean and scope-compliant; dirty work is preserved, never
discarded. If its recorded worktree path is already absent, the checkpoint and
branch remain in the audit record and the task can be superseded safely. The event
records the replacement SHA and reason, and superseded work is excluded from
claims. Provider unavailability has a five-minute cooldown; a
proven stopped clean checkpoint is released for the other agent. Both unavailable
means no token-consuming retry storm. Partial dirty work requires explicit
completion in its preserved checkout before retry; it is never integrated.

On integration conflict, only this coordinator's own incomplete merge is aborted.
Both task branches remain; the conflicted task becomes BLOCKED with evidence.
An ambiguous external integration HEAD or MERGE_HEAD is preserved and refused.
Inspect it and resolve explicitly; never delete locks or reset the release tree
to conceal a failure. Database corruption/missing checkpoints require operator
recovery from backups, not reconstructing ownership from chat memory.

## Validation and the single release PR

Fast validation reuses `dev-gate.sh` for exact-SHA syntax and runs the specified
regression in an immutable archive. Python regression paths use the existing WSL
venv; supported client unit paths use Vitest and the existing lock-hash dependency
cache. Unsupported targeted runners fail rather than skip. For UI browser tests,
the affected client stage includes the existing mocked Playwright/visual suite.
Affected validation reuses `precheck.sh client|python|ops|all`; it includes the
existing builds and contract/service tests. Both must PASS on the current clean
task HEAD before COMPLETED. SHA changes invalidate that evidence.

```powershell
python scripts/collaboration.py validate ID LEASE fast
python scripts/collaboration.py validate ID LEASE service
python scripts/collaboration.py complete ID LEASE --evidence "Commands, results and acceptance evidence"
python scripts/collaboration.py integrate CYCLE
python scripts/collaboration.py freeze CYCLE
python scripts/collaboration.py validate-release CYCLE --background
python scripts/collaboration.py report CYCLE
python scripts/collaboration.py publish CYCLE
```

Integration accepts only clean, completed, scope-compliant branches with both
exact-SHA validations. It rejects task merges and all out-of-scope intermediate
commits, including reverted ones. It creates traceable merge commits in one
`codex/release/<cycle>` branch. A frozen candidate cannot take new integrations;
developers may still commit independent tasks, which remain queued. Full checks
run in a background process using the existing release gate, forcing full mode,
bounded two-slot parallelism and rejecting skip/advisory verdicts. A separate
heavy-validation lock prevents concurrent builds consuming this machine's memory.
Fast checks and ops-only validation use a separate single-writer lightweight lock
so full regression cannot stall them; affected client/Python builds remain behind
the heavy lock. This adds at most one lightweight check alongside full regression.
An identical successful SHA/level is reused; a changed SHA must be validated.

`publish` creates/reuses **one draft PR to main**, never a task PR, force-push,
main merge or deployment. It refuses another open main PR. The report includes
task/agent/source SHAs, validation timings, missing checks, risks and rollback
steps. Draft publication is not approval; keep it draft until full validation is
green. Only the owner approves the frozen SHA. Any ref movement invalidates review.
Before a PR exists, `revise CYCLE --reason "..."` can reopen an idle candidate
for validated corrections, preserving the superseded SHA and reason in the audit
store. It refuses an active heavy validation, published PR or owner rejection.
After publication, `revise CYCLE --reason "..." --approval "owner authorization reference"`
can reopen the same unchanged open draft PR. It verifies the remote head, branch,
base and draft state, preserves the previous frozen SHA and authorization, and
requires fresh validation and owner review of the replacement. Closed, merged,
review-ready or externally changed PRs remain blocked. Never silently rewrite a
reviewed candidate. Windows validation settings are passed through
Linux `env`, since arbitrary Windows environment variables do not reach WSL.
After the owner merges, `rollover OLD NEXT` verifies the merged PR's exact frozen
head and fetched main ancestry, then creates the next isolated release cycle.
Production remains a separate explicit owner action via OPERATIONS section 4,
followed by deployed SHA/health checks and rollback to the previous deployed SHA
on failure. This tool has no main-merge or deployment command.

`reject CYCLE --approval "owner rejection reference"` preserves the candidate
and blocks further publication/acceptance. Close its draft PR manually; after
agreeing revised scope, initialize a new cycle from the preserved candidate and
add explicitly approved correction tasks. Rejection cannot silently become green.

## Controlled failure coverage

`tests/ops/test_collaboration.py` covers independent worktrees; duplicate claims;
file and contract conflicts; both providers becoming unavailable; same-provider
resume and cross-provider takeover; coordinator restarts; integration crashes;
failed fast/full validation; freeze/new commit behavior; existing-PR reuse; GitHub
outages; stale lock files; and owner rejection. `collaboration-smoke.py` checks
native Windows locks, liveness, durable lease and clean takeover. A temporary
deployment-marker fixture rehearses failed-candidate rejection and previous-SHA
rollback acknowledgment; it does **not** assert a real production service rollback.
Live deployment/health/rollback and protected-main enforcement remain owner-run
acceptance checks requiring separate authorization and GitHub permissions.

## Performance evidence and limitations

The audit found reusable exact-SHA archives, lock-hash npm caching, parallel
bounded release stages and serial timing-sensitive tests. Repeated client builds,
browser suites and all-service regression explain the reported long gate; the
repository already has parallel optimization, so this change does not invent
another build framework or claim a measured 25-minute baseline. Actual task/full
timings are recorded per subject/SHA/level in SQLite and the release report.
The initial 25 disposable-repository recovery tests took 2.47 seconds in WSL.
The expanded 35 cases passed in 3.22 seconds; the affected operations suite had
524 passed and 8 platform skips in 103.38 seconds. Native Windows smoke passed six
checks, including the locked-byte contention defect found only on Windows.
The corrected frozen candidate bba332ff completed strict full regression in
798.969 seconds including wrapper overhead (gate: 13m 16s), with two parallel
slots. It failed client browser/visual checks; both builds, all 1,311 client unit
tests and backend suites passed. An initial differently configured run took
467.75 seconds and was rejected for advisory/skip results and UI failures. These
are not comparable before/after measurements. Existing failures remain blockers,
not waived gates; no historical full-gate speedup is claimed.

The real initial task's exact-SHA fast checks took 5.5 seconds and its ops
precheck took 26.5 seconds (524 passed, 9 platform skips). Follow-up coverage has
41 passing cases, including a regression demonstrated failing before the separate
lightweight lane was implemented. Review reports retain measurements for each
candidate; queue wait time is not included in a stage's execution time.

References: [Codex noninteractive mode](https://learn.chatgpt.com/docs/non-interactive-mode),
[Claude headless execution](https://code.claude.com/docs/en/headless),
[GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches).
