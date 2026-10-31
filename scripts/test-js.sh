#!/usr/bin/env bash
# Desk / dashboard node tests (core/tests/*.js) from WSL: run through scripts/mm.ps1 test-js.
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
cd "$(dirname "$0")/../core" && node --test tests/*.js 2>&1 | grep -E "^# (pass|fail)|^not ok"
exit "${PIPESTATUS[0]}"
