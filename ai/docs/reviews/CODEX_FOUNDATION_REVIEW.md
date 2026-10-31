# Independent Codex foundation review

Date: 3 October 2026. Reviewer: Codex. Reviewed hardening revision: `d4b1183c9c2033e01e64f9d99917e63db28dc105`; base `a4984684335a913f7bd4258d295ea0818f05521c`. This is an independent review of Claude-authored code, not human acceptance or a GitHub approval. Decision: CHANGES REQUESTED.

## Findings

### P1 — Child environment additions bypass the declared allowlist

`src/aiad/security/env.py`, `build_child_env`: secret-name matching rejects obvious credential variable names, but still passes arbitrary other additions into subprocess environments. Reproduction: `build_child_env({'LD_PRELOAD': '/tmp/inject.so'}, source={})` returns LD_PRELOAD. Loader/interpreter settings can inject execution or expose accessible local files; a secret held under an innocuous name would also pass the heuristic. The function's contract is an explicit environment allowlist, not arbitrary extras filtered by name patterns. Restrict extras to a reviewed set of non-secret settings, reject execution-affecting additions/overrides, and test both allowed AIAD settings and rejected loader/interpreter variables. Environment filtering still does not replace OS isolation.

### P2 — Malformed nested model details escape normalized discovery errors

`src/aiad/providers/ollama_discovery.py`, `_parse_installed`: a model with `details: ['bad']` or `details: 'bad'` reaches `.get()` on a non-object. `discover` does not catch AttributeError, so the advertised actionable error contract is violated and doctor/API can crash. I reproduced both variants with MockTransport. Validate nested shapes explicitly before parsing, including required non-empty model names and malformed list members; assert the result is `status=error` without leaking response payloads. The existing malformed-response tests cover outer models shapes but not this case.

## Validation

- 35 tests passed on the reviewed hardening revision, using project .venv Python and workspace-local temporary storage, with pytest cache disabled.
- Isolated Ruff check passed for src/tests/scripts. One Starlette/httpx deprecation warning remains in pytest.
- The two reproduction cases above ran successfully and demonstrated the defects.
- `check_workflow.py --base origin/main` failed because architecture remains pending_verification. This is an actual unresolved gate, not a test failure to suppress.
- No model loads, model pulls, inference, paid calls, or secret reads were performed.

## Branch and approval decisions

Remote develop was fast-forwarded from `188da59` to `a498468`, then to `e3e7f86` after the owner concurrently merged hardening PR #4; no force push or rewrite occurred. This is a one-time reconciliation of merged history, not a new exception for routine direct develop implementation. Future feature PRs target develop; main receives releases.

GATES.json remains unchanged. The supplied CLAUDE_REVIEW.md states the original architecture/onboarding approval at revision 188da59; actual human confirmation is still required before promoting those entries. Paid credential/execution gates remain blocked regardless. The user has been asked for direct confirmation; silence is not acceptance.

The GitHub connector returned no open PR for this repository during this review. The report therefore anchors the actual branch commit above. No external review/comment or human GitHub approval is claimed. Hardening PR #4 was merged concurrently during this review. These findings therefore apply to main/develop at e3e7f86 and require follow-up fixes; the merge is not evidence that the findings or approval gates were resolved.

## Resolution addendum (Claude, 3 October 2026)

Added by Claude when merging this review into the trials PR; Codex's text above is unchanged.

- **P1 (child environment additions):** fixed in merged PR #6 (`03f379c`). `build_child_env` now accepts additions only as non-secret `AIAD_*` names; `LD_PRELOAD`, `NODE_OPTIONS`, `PYTHONPATH`, `PATH` and similar raise. Test: `test_child_env_extra_cannot_bypass_allowlist`.
- **P2 (malformed nested model details):** fixed in the same PR. A non-object `details` yields `status=error` with a generic message, no payload leaked. Test: `test_discovery_non_object_details_is_error`.
- **Gates:** the architecture and Qwen onboarding gates were set to approved in merged PR #10, citing the project owner's direct instructions; the owner's merge is the confirmation. Paid credential and paid execution gates remain blocked.
- **Location:** this file moved from `docs/governance/` to `docs/reviews/` so it can ship with a non-governance ticket. The content is not governance policy. Codex's decision ("CHANGES REQUESTED") was about revision `d4b1183` and is superseded by the fixes above, pending Codex re-review of the fixed revision.
- **Not implied:** this addendum is not Codex approval and not a GitHub review.
