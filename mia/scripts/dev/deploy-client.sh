#!/usr/bin/env bash
# Rebuild the web client from this checkout and swap it into the running mia-client service
# (legacy machine layout: the service serves ~/mia-client-build). Keeps the previous build for rollback.
# Run inside WSL from the repository:  bash scripts/dev/deploy-client.sh
set -euo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
build_dir="$(systemctl show mia-client -p WorkingDirectory --value)"
[ -n "$build_dir" ] || { echo "mia-client service not found"; exit 1; }
if git -C "$build_dir" rev-parse --is-inside-work-tree >/dev/null 2>&1 && [ "$build_dir" != "$repo/athena/app/client" ]; then
  echo "This machine uses the standard layout: the client is served from a release checkout ($build_dir)."
  echo "Commit and push, then deploy with:  sudo mia update develop   (or: sudo marketmind update)"
  exit 2
fi
node_bin="$(command -v node)"
if [ "$build_dir" != "$repo/athena/app/client" ]; then
  echo "Syncing client sources -> $build_dir"
  rsync -a --delete --exclude node_modules --exclude '.next*' --exclude test-results --exclude playwright-report \
    "$repo/athena/app/client/" "$build_dir/"
fi
cd "$build_dir"
cmp -s package-lock.json node_modules/.package-lock.json 2>/dev/null || npm ci --no-audit --no-fund --loglevel=error
echo "Building (the running site stays up meanwhile)..."
# Generated route types of the live build would reference pages that were since removed.
rm -rf .next-new .next/types
NEXT_TELEMETRY_DISABLED=1 NEXT_DIST_DIR=.next-new "$node_bin" node_modules/next/dist/bin/next build
[ -f .next-new/BUILD_ID ] || { echo "Build failed; nothing changed."; exit 1; }
rm -rf .next-prev; [ -d .next ] && mv .next .next-prev; mv .next-new .next
restart() {
  if [ "$(id -u)" -eq 0 ] || sudo -n true 2>/dev/null; then sudo systemctl restart mia-client
  elif [ -t 0 ]; then echo "Restarting mia-client (sudo password)..."; sudo systemctl restart mia-client
  else echo "Build swapped in. Restart needed: wsl -u root -- systemctl restart mia-client"; exit 2; fi
}
restart
for _ in $(seq 1 30); do
  [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:3000/dashboard)" = 200 ] && { echo "Deployed build $(cat .next/BUILD_ID)"; exit 0; }
  sleep 2
done
echo "New build did not come up; rolling back to the previous build."
mv .next .next-failed && mv .next-prev .next && restart
exit 1
