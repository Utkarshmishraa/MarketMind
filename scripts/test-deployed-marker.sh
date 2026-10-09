#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export MM_DEPLOY_MARKER_PATH="$tmp/.deployed"
source "$repo/scripts/deployed-marker.sh"
write_deployed_marker abcdef1234567890 PASS
grep -qx 'sha=abcdef1234567890' "$MM_DEPLOY_MARKER_PATH"
grep -Eq '^deployed_at=.+$' "$MM_DEPLOY_MARKER_PATH"
grep -qx 'gate_result=PASS' "$MM_DEPLOY_MARKER_PATH"
read_deployed_marker | grep -qx 'gate_result=PASS'
grep -Fq 'write_deployed_marker "$sha" PASS' "$repo/scripts/promote-main.sh"
grep -Fq "echo 'Deployment marker:'; read_deployed_marker" "$repo/scripts/marketmind.sh"
echo 'T-581 deployed marker test PASSED'
