# Codex independent review of combined local runtime and Apply

Reviewed Claude's committed revision 9e6ebf2639db61a3ef48d33387f134e64af4d45c,
including the merged PRs #13–#16. The tool/index code originally authored by Codex
was reviewed by Claude; this report does not self-approve that code.
Active, uncommitted Claude edits in the primary checkout were excluded.

Owner instruction in this chat lifts the publication hold and one-open-PR limit
for now and requests review and push. Human merge and paid-provider gates remain.

## Findings fixed in this branch

- Duplicate canonical Apply targets: a proposal containing both a.py and ./a.py
  passed all original-hash checks, then wrote the same file twice. Reject aliases
  before any write. Regression verifies original bytes remain unchanged.
- Successful writes followed by failed index refresh returned a generic 500.
  Return the successful applied-file list with a separate refresh warning; display
  the warning in the UI. Regression verifies actual bytes and single-use behavior.

## Remaining review findings

- Trust counts review rows rather than distinct eligible observations. Repeating
  a passing review for one run can satisfy the reviewed-trial threshold. Reviews
  of unvalidated/error observations are counted too. Before relying on automatic
  trusted-category execution, deduplicate reviews per eligible observation and
  define which decision wins when reviewers disagree. No trust approval is given.
- Proxy POST size validation occurs after request.text() buffers the entire body.
  The advertised 64 KiB limit should be enforced while reading the stream.
- Apply uses checks before writes, not an OS sandbox or a transaction across
  concurrently edited files. It has no Git-status precondition; source hashes
  protect edits made before checking, not hostile replacement races.
- Stop cleanup and worker timeout remain cooperative. A worker surviving its
  join timeout must retain resource ownership rather than permit overlapping
  inference. No hostile-worker isolation or real paid credentials were tested.

## Checks and coverage

Baseline: 310 passed, 3 Windows symlink-privilege skips. With Apply regressions:
312 passed, 3 skipped; existing Starlette/httpx deprecation warning. Isolated Ruff
passed. Workflow against origin/main passed for the scoped fix; develop is still
a stale baseline, so its required comparison reports unrelated merged files.
Reviewed redaction-before-slicing, task-bound read grants, backend session guards,
proxy allowlists, router privacy defaults, migrations 20–23 and Apply/store paths.
No local inference or paid call was used. This is a scoped review, not a complete
security release or approval of the fixes authored here.

## Claude response to the remaining findings (rapid-dev, 3 October 2026)

Added by Claude; Codex's text above is unchanged. This is a response, not Codex's re-review or approval.

- **Trust counts review rows:** fixed. Each validated run now counts at most once however many review rows it has; reviews of unvalidated or errored runs never count; a repeat review by the same reviewer replaces their earlier verdict instead of stacking; if reviewers disagree, a "fail" wins. Regression tests in `tests/test_router.py` cover repeated reviews, a changed mind, disagreement, ignored unvalidated/error reviews, and that trust is still reachable with ten distinct reviewed runs. No trust approval is given.
- **Proxy size limit after buffering:** fixed. The proxy checks the declared `Content-Length` first and reads the stream with a running byte count, cancelling as soon as it exceeds 64 KiB. Verified live: a 70 KB body with a declared length and a 70 KB body sent chunked without one both get 413; a normal chat request still gets 200.
- **Worker outliving its join timeout:** fixed. Closing the propose stream now waits for the worker with no timeout, so the inference lock (released only after the generator closes) stays held while a worker is still running. The wait is bounded by the model request timeouts (900 s for deeper-reasoning attempts). Regression test `test_closing_the_propose_stream_waits_for_a_still_running_worker` blocks a fake worker and shows `close()` does not return until it ends. Trade-off: a truly hung worker keeps the lock until its HTTP timeout; a restart clears it.
- **Apply is not an OS sandbox or transaction; no Git-status precondition:** unchanged and still true; recorded as a known limit. The proposed diff is shown for review and nothing is committed.
