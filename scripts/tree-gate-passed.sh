#!/bin/sh
# T-2312 (T-2308 review: a gated develop commit ran its guards again on the push): did a release gate already pass for
# this commit's TREE? scripts/run-gate.sh ends every gate log with EXIT=<code> and TREE=<git rev-parse <sha>^{tree}>;
# a log with the "RELEASE GATE PASSED for <sha>" line, EXIT=0 and this tree tested exactly these files (a rebase or the
# develop -> main merge of the same content keeps its evidence, as the deploy accepts it: DeployEvidence.ps1).
#   sh scripts/tree-gate-passed.sh <commit>     -> prints the log and exits 0, or exits 1
# The logs are the main checkout's local-data/gate-logs (a worktree has none of its own). .githooks/pre-push calls it.
sha="${1:-}"
[ -n "$sha" ] || { echo "usage: tree-gate-passed.sh <commit>" >&2; exit 2; }
tree=$(git rev-parse -q --verify "$sha^{tree}" 2>/dev/null) || exit 1
common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || exit 1
logs="${MM_GATE_LOGS:-$(dirname "$common")/local-data/gate-logs}"
for f in "$logs"/*/gate-*.log; do
  [ -f "$f" ] || continue
  body=$(tr -d '\r' <"$f")
  printf '%s\n' "$body" | grep -qx "TREE=$tree" || continue
  printf '%s\n' "$body" | grep -qx 'EXIT=0' || continue
  printf '%s\n' "$body" | grep -qE '^RELEASE GATE PASSED for [0-9a-f]{7,40}' || continue
  printf '%s\n' "$body" | grep -qE '^RELEASE GATE FAILED' && continue
  echo "$f"
  exit 0
done
exit 1
