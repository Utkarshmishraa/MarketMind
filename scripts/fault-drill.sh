#!/usr/bin/env bash
# Fault drills (T-224): kill -9 / stop / freeze each required service, DB write-lock on a COPY, Kite-invalid mock.
# Refuses in market hours and on a live machine unless --i-know (never in market hours on a live machine).
#   wsl -u root -- bash scripts/fault-drill.sh [--dry-run] [--only kill9,stop,freeze,db-lock,kite] [--i-know]
# Report: /var/log/marketmind/drills/drill-<time>.md. The maintenance flag is NOT set: the drills test the real healing.
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
exec python3 "$SUITE_DIR/scripts/fault_drill.py" "$@"
