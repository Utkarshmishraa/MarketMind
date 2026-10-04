#!/usr/bin/env bash
# T-202: make the deployed clone (/opt/marketmind) updatable when its only "changes" are generated files or
# file-mode flips. Run as root before `marketmind update` (Update-MarketMind does this automatically):
#
#   wsl -d Ubuntu-22.04 -u root -- bash /mnt/<checkout>/scripts/preclean-deployed.sh
#
# - core.fileMode false: the installer chmods scripts, so mode flips are never real edits.
# - aiad/build: build output that older commits still tracked; every install rewrites it.
# Real source edits are left alone, so `mia update` still refuses them and names the files.
set -u
APP=/opt/marketmind
[ -d "$APP/.git" ] || { echo "preclean: $APP is not a git clone; nothing to do"; exit 0; }
owner="$(stat -c %U "$APP")"
as_owner() { if [ "$owner" = root ]; then "$@"; else runuser -u "$owner" -- "$@"; fi; }
as_owner git -C "$APP" config core.fileMode false
as_owner git -C "$APP" checkout --quiet -- ':(top)aiad/build' 2>/dev/null || true
left="$(as_owner git -C "$APP" status --short --untracked-files=no)"
if [ -n "$left" ]; then
  echo "preclean: real local changes remain in $APP (update will refuse until they are resolved):"
  echo "$left" | head -10
else
  echo "preclean: $APP is clean for update"
fi
