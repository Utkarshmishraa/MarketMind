#!/usr/bin/env bash
# Best-effort install of the signal engine's optional packages (R-084, design D3). Called by bootstrap-wsl.sh.
#
# NEVER FATAL: this script always exits 0, so it can neither fail an Update nor trigger the rollback in
# `mia update` / `marketmind update` (a non-zero bootstrap would). A failed install only prints a warning; the
# engine then reports DISABLED "MISSING_PACKAGE: ..." and the rest of the platform is unaffected.
#   * packages come from requirements/signal-engine.optional.txt, NOT from runtime.lock.txt;
#   * the lock is passed as a constraint (-c), so a conflict makes this install fail instead of moving a locked pin;
#   * the stamp .venv/.optional-hash is written only after a successful install AND import check, so every update
#     retries a failed install (and skips a satisfied one without touching the network).
# Usage: install-signal-engine-optional.sh APP_DIR [MIA_USER] [LOG]
# Test hooks: SE_NO_RUNUSER=1 (run as the current user), SE_PIP=/path/to/pip, SE_PYTHON=/path/to/python, SE_PIP_TIMEOUT.
set -uo pipefail

APP_DIR="${1:-/opt/mia}"
MIA_USER="${2:-mia}"
LOG="${3:-/dev/null}"
OPT="$APP_DIR/requirements/signal-engine.optional.txt"
LOCK="$APP_DIR/requirements/runtime.lock.txt"
PIP="${SE_PIP:-$APP_DIR/.venv/bin/pip}"
PY="${SE_PYTHON:-$APP_DIR/.venv/bin/python}"
# The stamp lives in the venv being installed into (default $APP_DIR/.venv), so SE_PIP can provision another venv,
# e.g. the release gate's (T-867, from the repo checkout):
#   SE_NO_RUNUSER=1 SE_PIP=/opt/marketmind/mia/.venv/bin/pip SE_PYTHON=/opt/marketmind/mia/.venv/bin/python \
#     bash mia/scripts/install-signal-engine-optional.sh "$PWD/mia"
STAMP="$(dirname "$(dirname "$PIP")")/.optional-hash"

say() { printf '       %s\n' "$*"; printf '%s\n' "$*" >>"$LOG" 2>/dev/null || true; }
warn() { printf '\033[33m[WARN]\033[0m %s\n' "$*"; printf '[WARN] %s\n' "$*" >>"$LOG" 2>/dev/null || true; }
run() {
  if [ -n "${SE_NO_RUNUSER:-}" ]; then "$@"; else runuser -u "$MIA_USER" -- env HOME="/var/lib/$MIA_USER" "$@"; fi
}

if [ ! -f "$OPT" ] || [ ! -f "$LOCK" ]; then say "Signal engine optional packages: requirement files not present, skipped."; exit 0; fi
if [ ! -x "$PIP" ]; then warn "Signal engine optional packages skipped: $PIP not found (engine will report DISABLED)."; exit 0; fi

want="$(cat "$OPT" "$LOCK" 2>/dev/null | sha256sum | cut -d' ' -f1)"
if [ -n "$want" ] && [ "$(cat "$STAMP" 2>/dev/null || true)" = "$want" ]; then
  say "Signal engine optional packages already installed."
  exit 0
fi

say "Installing signal engine optional packages (best effort, constrained by the lock)"
if run timeout "${SE_PIP_TIMEOUT:-900}" "$PIP" install --quiet --disable-pip-version-check --retries 1 --timeout 20 \
     -c "$LOCK" -r "$OPT" >>"$LOG" 2>&1; then
  if run "$PY" -c "import pyarrow, polars, duckdb, numba" >>"$LOG" 2>&1; then
    printf '%s\n' "$want" | run tee "$STAMP" >/dev/null 2>&1 || true
    say "Signal engine packages installed (pyarrow, polars, duckdb, numba)."
  else
    warn "Signal engine packages installed but do not import; the engine will report DISABLED until fixed (see $LOG)."
  fi
else
  warn "Signal engine optional packages could not be installed (offline or conflict, see $LOG). The platform is unaffected; the engine reports DISABLED MISSING_PACKAGE. Retry: sudo mia update <ref> or sudo -u $MIA_USER $PIP install -c $LOCK -r $OPT"
fi
exit 0
