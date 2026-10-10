#!/usr/bin/env bash
# The first argument is an immutable task archive; no runtime source is edited.
set -euo pipefail
app="$1"; shift
source "$(dirname "$0")/nm-cache.sh"
nm="$(nm_for "$app" /opt/marketmind/mia/athena/app/client/node_modules)"
test -n "$nm" && test -x "$nm/.bin/vitest"
# Dependency links individually leave Vitest's .vite cache inside this archive.
mkdir -p "$app/node_modules"
for entry in "$nm"/* "$nm"/.bin; do
  name="$(basename "$entry")"
  test -e "$app/node_modules/$name" || test -L "$app/node_modules/$name" || ln -s "$entry" "$app/node_modules/$name"
done
cd "$app"
exec timeout 600 ./node_modules/.bin/vitest run "$@"
