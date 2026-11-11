#!/usr/bin/env bash
# The first argument is an immutable task archive; no runtime source is edited.
set -euo pipefail
app="$1"; shift
# owner, 11 Nov 2026: one heavy-run slot and the shared heavy-work lock (scripts/heavy-run.sh): no Vitest run beside a
# backtest in the jobs container or on a VM short of memory; it waits, then refuses with one line (exit 75)
source "$(dirname "$0")/heavy-run.sh"
rc=0; heavy_run_acquire 1 "targeted vitest ($app)" || rc=$?
[ "$rc" = 75 ] && exit 75
source "$(dirname "$0")/nm-cache.sh"
nm="$(nm_for "$app" "${CLIENT_NM:-}")"
test -n "$nm" && test -x "$nm/.bin/vitest"
# Dependency links individually leave Vitest's .vite cache inside this archive.
mkdir -p "$app/node_modules"
for entry in "$nm"/* "$nm"/.bin; do
  name="$(basename "$entry")"
  test -e "$app/node_modules/$name" || test -L "$app/node_modules/$name" || ln -s "$entry" "$app/node_modules/$name"
done
cd "$app"
exec timeout 600 ./node_modules/.bin/vitest run "$@"
