#!/usr/bin/env bash
# T-4049 (owner 17 Nov 2026: "gate is always failing check and fix it should be caught before hand"; seven gate runs
# that day failed on tests outside the author's targeted set, 6-16 minutes each): THE pre-gate check of a branch.
# It runs the release gate itself, scripts/impact-gate.sh (the guard manifest, the syntax of the changed files, the
# change-impact selection of scripts/hotfix_plan.py impact with its always-run lists, the web type and CSS checks, one
# time limit per test), on a git archive of <commit> in /var/tmp, against the base the gate compares with (what runs
# live: local-data/deploy-smoke/last-good.txt), so it fails on exactly what the gate would fail on, before the gate.
# It takes one heavy-run slot (scripts/heavy-run.sh: it waits for a backtest or for memory like every test run).
# It writes no gate evidence: its log is local-data/precheck-logs/<sha8>/precheck-<sha8>.log, never read by a deploy.
#
#   bash scripts/impact-precheck.sh <commit> [--base <commit>] [--repo <main checkout, WSL path>]
#        --repo: the checkout whose git holds the commit (a Windows worktree's commits live in the main checkout's .git;
#        never run git from WSL inside a worktree folder, known problem 19). scripts/mm.ps1 impact passes it.
# Ends "PRECHECK PASSED <sha8> ..." (exit 0) or "PRECHECK FAILED <sha8>: ..." (exit 1); 2 = setup, 75 = not started
# (the heavy-work lock refused it).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMIT="${1:-}"; [ "$#" -gt 0 ] && shift
BASE=""; GITREPO="$HERE"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --base) BASE="${2:-}"; shift 2 ;;
    --repo) GITREPO="${2:-}"; shift 2 ;;
    *) echo "impact-precheck.sh: unknown argument '$1'"; exit 2 ;;
  esac
done
[ -n "$COMMIT" ] || { echo "usage: impact-precheck.sh <commit> [--base <commit>] [--repo <checkout>]"; exit 2; }
export PATH=/opt/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR="${TMPDIR:-/dev/shm}"
SHA="$(git -c safe.directory='*' -C "$GITREPO" rev-parse --verify --quiet "$COMMIT^{commit}")" \
  || { echo "impact-precheck.sh: unknown commit $COMMIT in $GITREPO"; exit 2; }
sha8="${SHA:0:8}"
source "$HERE/scripts/heavy-run.sh"
heavy_run_acquire 1 "change-impact precheck $sha8"
[ "$?" = 75 ] && { echo "PRECHECK NOT RUN $sha8: the shared heavy-work lock refused it (see the REFUSED line); run it again later"; exit 75; }
out="$GITREPO/local-data/precheck-logs/$sha8"; mkdir -p "$out" || exit 2
log="$out/precheck-$sha8.log"
t0=$(date +%s)
# the gate's own runner; IMPACT_GIT_REPO: its git and last-good.txt are the main checkout's (the commit's archive is
# what runs, so the selection, the guards and the tests are the commit's own)
IMPACT_GIT_REPO="$GITREPO" bash "$HERE/scripts/impact-gate.sh" "$SHA" ${BASE:+--base "$BASE"} 2>&1 | tee "$log"
rc="${PIPESTATUS[0]}"
secs=$(( $(date +%s) - t0 ))
against="$(sed -n 's/^Change-impact gate for [0-9a-f]* against \([0-9a-f]*\).*/\1/p' "$log" | head -1)"
echo "Not run here (as in the gate): the full suite (the nightly report, mm nightly); the deploy's image build and its" \
  "post-deploy check. Playwright: as the [OFF] line above says (off through deploy/ops.conf PLAYWRIGHT_OFF_UNTIL)."
if [ "$rc" = 0 ]; then
  echo "PRECHECK PASSED $sha8 (the change-impact selection since ${against:-?}, $((secs / 60))m $((secs % 60))s; log $log)"; exit 0
fi
why="$(sed -n 's/^RELEASE GATE FAILED for [0-9a-f]*: \(.*\) — do not deploy\./\1/p' "$log" | tail -1)"
[ -n "$why" ] || why="the gate runner stopped (exit $rc)"
echo "PRECHECK FAILED $sha8: $why ($((secs / 60))m $((secs % 60))s; log $log)"
exit 1
