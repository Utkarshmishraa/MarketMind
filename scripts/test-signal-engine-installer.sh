#!/usr/bin/env bash
# Proves the signal engine's optional-package step can never fail an Update (R-084). No network, no root, no /opt.
#   bash scripts/test-signal-engine-installer.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="$HERE/mia/scripts/install-signal-engine-optional.sh"
BOOT="$HERE/mia/scripts/bootstrap-wsl.sh"
FAILED=0
ok() { printf 'PASS  %s\n' "$1"; }
bad() { printf 'FAIL  %s\n' "$1"; FAILED=1; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkapp() {  # mkapp NAME PIP_EXIT PY_EXIT
  local d="$TMP/$1"; mkdir -p "$d/requirements" "$d/.venv/bin"
  printf 'pyarrow==1\n' > "$d/requirements/signal-engine.optional.txt"
  printf 'numpy==2\n' > "$d/requirements/runtime.lock.txt"
  printf '#!/bin/sh\necho "$@" >> "%s/pip-calls"\nexit %s\n' "$d" "$2" > "$d/.venv/bin/pip"
  printf '#!/bin/sh\nexit %s\n' "$3" > "$d/.venv/bin/python"
  chmod +x "$d/.venv/bin/pip" "$d/.venv/bin/python"
  echo "$d"
}
run() { SE_NO_RUNUSER=1 bash "$HELPER" "$1" mia "$1/log"; }

check "helper and bootstrap pass bash -n" 'bash -n "$HELPER" && bash -n "$BOOT"'
check "bootstrap calls the helper guarded by ||" 'grep -q "install-signal-engine-optional.sh.*|| warn" "$BOOT"'
check "bootstrap enables the collector outside UNITS with a warning fallback" 'grep -q "mia-collector.service.*" "$BOOT" && grep -q "could not be installed; the platform is unaffected" "$BOOT"'
check "UNITS (health wait) does not list the collector" '! grep -E "^UNITS=.*mia-collector" "$BOOT"'
check "runtime.lock.txt is not touched by the helper" '! grep -q "runtime.lock.txt\"* *>" "$HELPER" && ! grep -q "lock-hash" "$HELPER"'

A="$(mkapp failpip 1 0)"; run "$A" >"$TMP/out1" 2>&1; rc=$?
check "pip failure exits 0 (cannot roll back an update)" '[ "$rc" -eq 0 ]'
check "pip failure warns and writes no stamp" 'grep -q WARN "$TMP/out1" && [ ! -f "$A/.venv/.optional-hash" ]'
check "pip is constrained by the lock" 'grep -q -- "-c $A/requirements/runtime.lock.txt" "$A/pip-calls"'

A="$(mkapp ok 0 0)"; run "$A" >"$TMP/out2" 2>&1; rc=$?
check "success exits 0 and writes the stamp" '[ "$rc" -eq 0 ] && [ -s "$A/.venv/.optional-hash" ]'
run "$A" >"$TMP/out3" 2>&1
check "second run skips pip" '[ "$(wc -l < "$A/pip-calls")" -eq 1 ]'

A="$(mkapp srcapp 0 0)"; V="$(mkapp othervenv 0 0)/.venv"
SE_PIP="$V/bin/pip" SE_PYTHON="$V/bin/python" SE_NO_RUNUSER=1 bash "$HELPER" "$A" mia "$A/log" >"$TMP/out8" 2>&1; rc=$?
check "SE_PIP provisions another venv (T-867: the gate venv) and stamps that venv" '[ "$rc" -eq 0 ] && [ -s "$V/.optional-hash" ] && [ ! -f "$A/.venv/.optional-hash" ]'

A="$(mkapp badimport 0 1)"; run "$A" >"$TMP/out4" 2>&1; rc=$?
check "installed-but-unimportable exits 0 without a stamp" '[ "$rc" -eq 0 ] && [ ! -f "$A/.venv/.optional-hash" ] && grep -q "do not import" "$TMP/out4"'

A="$(mkapp nopip 0 0)"; rm "$A/.venv/bin/pip"; run "$A" >"$TMP/out5" 2>&1; rc=$?
check "missing pip exits 0" '[ "$rc" -eq 0 ]'

A="$TMP/noreq"; mkdir -p "$A"; run "$A" >"$TMP/out6" 2>&1; rc=$?
check "missing requirement file exits 0" '[ "$rc" -eq 0 ]'

A="$(mkapp hang 0 0)"; printf '#!/bin/sh\nsleep 30\n' > "$A/.venv/bin/pip"
SE_PIP_TIMEOUT=1 SE_NO_RUNUSER=1 bash "$HELPER" "$A" mia "$A/log" >"$TMP/out7" 2>&1; rc=$?
check "a hanging pip is cut off by the timeout and still exits 0" '[ "$rc" -eq 0 ] && grep -q WARN "$TMP/out7"'

exit "$FAILED"
