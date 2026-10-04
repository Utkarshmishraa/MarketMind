# Mandatory development workflow

## Authority and evidence

The master specification defines the product. AGENTS.md defines common execution rules; CLAUDE.md points to the same rules. This workflow defines tickets/gates; skills provide procedures only. Nested instructions may tighten scope, never silently relax it. Explicit human direction can amend policy but must be recorded and cannot override platform constraints.

The pre-existing untracked `docs/CLAUDE_REVIEW.md` has been preserved. It reports Claude review and acceptance in another chat. Its author and quoted human acceptance are not independently verified in this chat. GATES.json therefore keeps those gates pending verification rather than inventing acceptance or rejecting the artifact. Verify original review/human evidence and exact approved document versions before updating gates. No need to request an approval again when trusted evidence already establishes it.

## Execution record

CHANGE_RECORD.json covers the current diff. Required fields: ticket, kind (documentation/governance/implementation), owner, phase, dependencies, allowed_paths, validation_commands, reviewer, review_status, skills and notes. Scopes are explicit repository-relative prefixes/exact files; no whole-repository wildcard. One record may not hide unrelated tickets. Split work by ticket or use a separately reviewed scope amendment.

READY requires dependencies and appropriate gates; IN_PROGRESS requires single owner and write scope; REVIEW requires actual diff and validation artifacts; DONE requires acceptance criteria and required reviewer decision. Reviews identify commit/artifact hashes and expire when material content changes. Never conflate design approval, implementation acceptance, Qwen onboarding and paid-provider release.

Gate order: architecture/user acceptance → Phase 1; Claude onboarding + safe local runtime → Qwen trials/Phase 2; credential isolation/adversarial gate → any real paid credential; gateway authorization/budget gate → paid execution; separate accepted domain contract → market adapters. Documentation/governance maintenance does not authorize product implementation.

## Git and reviews

Feature branch → checks → PR to develop → owner review/merge. Main receives separately authorized release PRs. Agent instructions/governance/security/skills/workflows need owner review. Claude review is also required for architecture/security changes and onboarding; Qwen outputs need reviewer evidence until category trust permits otherwise. No fabricated agent identity substitutes for GitHub review.

GitHub should require PRs, at least one owner approval, CODEOWNERS review, stale-review dismissal, approval after the latest push, resolved conversations and required `Workflow gate / governance` check on develop/main. Disallow force push/deletion and remove agent/admin bypasses. Agents should have feature-branch/PR access without protected-branch bypass rights. These server settings have NOT been enabled by writing files; repository owner must enable and verify them before claiming enforcement.

Local hooks are convenience checks and can be skipped; CI is effective only when required by branch protection. JSON approvals and reviewer strings are process records, not cryptographic identity verification. Required trusted human GitHub reviews enforce their provenance. Repository administrators can change controls; no Markdown policy makes bypass impossible.

## Validation and handoff

Run workflow checker against origin/develop and ticket-specific tests/lint/typecheck/build as applicable. Record output and material limits; never forge success. CI runs the workflow checker from the PR base, so changing the checker in a PR does not silently remove existing checks. Only when the base has no checker, initial bootstrap uses the proposed checker and reports this limitation explicitly; owner review establishes its first trusted baseline. Protect workflows with required owner review because workflow files themselves remain editable in PRs.

Handoff: ticket, owner, contracts, exact write scope, dependencies/gates, validation commands/results, diff revision, security conditions, deviations and known issues. STOP/cancel must be respected. Report permission/approval blocks precisely and continue unaffected authorized work.
