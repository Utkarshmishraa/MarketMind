#!/usr/bin/env bash
# Morning go/no-go on the live machine (T-255). Read-only: prints GO / NO-GO with reasons, logs the result,
# exits 0 GO, 1 NO-GO, 2 not armed (not the live machine). Thresholds: deploy/ops.conf.
#   wsl -u root -- marketmind go-no-go [--any-machine] [--json]      (Desktop icon: Morning Check)
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
exec python3 "$SUITE_DIR/scripts/go_no_go.py" "$@"
